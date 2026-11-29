from rest_framework.decorators import api_view, parser_classes
from drf_yasg.utils import swagger_auto_schema
from drf_yasg import openapi
from rest_framework.parsers import JSONParser
from rest_framework import status
from django.http import JsonResponse
from ...Database.BDD import database
from ...Utils.autorized import autorization
from ...Utils.Text import simplify
from ...Utils.references import get_table_name


def _get_or_create_bat_id(bdd_inputs, id_site, id_bat, id_sec):
    # Recherche avec les valeurs du fichier (correspondance partielle si niveaux absents)
    lookup = [[simplify("id_site"), "=", id_site]]
    if id_bat:
        lookup.append([simplify("id_batiment"), "=", id_bat])
    if id_sec:
        lookup.append([simplify("id_section"),  "=", id_sec])

    rows = bdd_inputs.get_rows_where(lookup)
    if rows:
        return rows[0]["id"], False

    # Enregistrement absent : créer avec fallback sur les niveaux manquants
    #   id_batiment absent → id_site
    #   id_section   absente → id_batiment (éventuellement issu du fallback ci-dessus)
    eff_bat = id_bat or id_site
    eff_sec = id_sec or eff_bat

    bdd_inputs.add_row({
        simplify("id_site"):     id_site,
        simplify("id_batiment"): eff_bat,
        simplify("id_section"):  eff_sec,
    })

    creation_lookup = [
        [simplify("id_site"),     "=", id_site],
        [simplify("id_batiment"), "=", eff_bat],
        [simplify("id_section"),  "=", eff_sec],
    ]
    rows = bdd_inputs.get_rows_where(creation_lookup)
    if not rows:
        raise Exception("Entité créée mais non retrouvée")
    return rows[0]["id"], True


def _meter_lookup_sql(bdd_meters, bat_id, meter_type, meter_ref, is_exterior):
    """
    Recherche d'un compteur par SQL explicite, et non par get_rows_where.

    La référence de compteur est VIDE dans le cas courant — une colonne mappée
    sans « Réf. compteur » —, et get_rows_where (BDD_get.py) traduit toute
    valeur vide en `colonne = NULL`, comparaison qui n'est jamais vraie en SQL.
    La recherche échouait donc systématiquement pour ces compteurs : le
    compteur était inséré, immédiatement redemandé, toujours pas trouvé, et
    `_get_or_create_meter` levait « Compteur créé mais non retrouvé » —
    l'entité entière passait en échec, aucun relevé n'était inséré, et chaque
    reprise ajoutait un compteur de plus.

    COALESCE range le NULL et la chaîne vide dans le même cas, ce qui retrouve
    aussi les compteurs déjà créés avant ce correctif. ORDER BY id rend le
    choix déterministe là où des doublons ont pu s'accumuler.
    """
    sql = (
        f"SELECT id FROM {bdd_meters.table_scheme}.{bdd_meters.table_name}"
        " WHERE bat_id = %s AND meter_type = %s"
        "   AND COALESCE(meter_ref, '') = %s AND is_exterior = %s"
        " ORDER BY id LIMIT 1"
    )
    return sql, [bat_id, meter_type, meter_ref, is_exterior]


def _find_meter(bdd_meters, bat_id, meter_type, meter_ref, is_exterior):
    if not bdd_meters.check().exist():
        return None
    sql, params = _meter_lookup_sql(bdd_meters, bat_id, meter_type, meter_ref, is_exterior)
    rows = bdd_meters.executeall(sql, params)
    return rows[0][0] if rows else None


def _get_or_create_meter(bdd_meters, bat_id, level, meter_type, meter_ref='', is_exterior=False):
    meter_ref = meter_ref or ''
    meter_id = _find_meter(bdd_meters, bat_id, meter_type, meter_ref, is_exterior)
    if meter_id is not None:
        return meter_id, False

    bdd_meters.add_row({
        "bat_id": bat_id, "level": level,
        "meter_type": meter_type, "meter_ref": meter_ref, "is_exterior": is_exterior,
    })
    meter_id = _find_meter(bdd_meters, bat_id, meter_type, meter_ref, is_exterior)
    if meter_id is None:
        raise Exception("Compteur créé mais non retrouvé")
    return meter_id, True


@swagger_auto_schema(
    method='post',
    request_body=openapi.Schema(
        type=openapi.TYPE_OBJECT,
        required=['session_id', 'group_id', 'entity'],
        properties={
            'session_id': openapi.Schema(type=openapi.TYPE_STRING),
            'group_id': openapi.Schema(type=openapi.TYPE_INTEGER),
            'entity': openapi.Schema(
                type=openapi.TYPE_OBJECT,
                properties={
                    'id_site': openapi.Schema(type=openapi.TYPE_STRING),
                    'id_batiment': openapi.Schema(type=openapi.TYPE_STRING),
                    'id_section': openapi.Schema(type=openapi.TYPE_STRING),
                }
            ),
        }
    ),
    responses={200: openapi.Response('Traitement réussi'), 400: openapi.Response('Erreur')},
    tags=['Performances Réelles'],
)
@api_view(["POST"])
@parser_classes([JSONParser])
def rp_import_process(request):
    session_id = request.data.get("session_id")
    group_id = request.data.get("group_id")
    entity = request.data.get("entity", {})

    if not session_id or not group_id or not entity:
        return JsonResponse({"error": "Paramètres requis (session_id, group_id, entity)"}, status=status.HTTP_400_BAD_REQUEST)

    A = autorization(request.user.get("email"))
    if not A.group(int(group_id)):
        return JsonResponse({"error": "Utilisateur non autorisé"}, status=status.HTTP_401_UNAUTHORIZED)
    # Import de relevés : saisie de donnée, réservée au rôle CONTRIBUTEUR.
    if not A.contributeur():
        return JsonResponse({"error": "Accès refusé : rôle CONTRIBUTEUR requis"}, status=status.HTTP_403_FORBIDDEN)

    id_site = entity.get("id_site", "")
    id_bat = entity.get("id_batiment", "")
    id_sec = entity.get("id_section", "")
    entity_key = f"{id_site}|{id_bat}|{id_sec}"

    if id_sec:
        level = "section"
    elif id_bat:
        level = "batiment"
    else:
        level = "site"

    try:
        temp_table_name = f"temp_rp_import_{session_id.replace('-', '_')}"
        temp_db = database(temp_table_name)
        temp_rows = temp_db.get_rows_where([
            ["session_id", "=", session_id],
            ["entity_key", "=", entity_key],
            ["group_id", "=", int(group_id)],
        ])
    except Exception as e:
        return JsonResponse({"error": f"Session introuvable: {str(e)}"}, status=status.HTTP_404_NOT_FOUND)

    if not temp_rows:
        # L'entité a déjà été traitée et supprimée de la table temp lors d'un run précédent
        return JsonResponse({
            'ok': True,
            'already_processed': True,
            'entity': entity,
            'bat_created': False,
            'meters_created': 0,
            'readings_inserted': 0,
            'readings_updated': 0,
            'readings_skipped': 0,
        }, status=status.HTTP_200_OK)

    try:
        inputs_table = get_table_name(group_id=int(group_id), table_type="inputs")
        meters_table = get_table_name(group_id=int(group_id), table_type="meters")
        readings_table = get_table_name(group_id=int(group_id), table_type="readings")
        bdd_inputs = database(inputs_table)
        bdd_meters = database(meters_table)
        bdd_readings = database(readings_table)
    except Exception as e:
        return JsonResponse({"error": f"Erreur database: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    try:
        bat_id, bat_created = _get_or_create_bat_id(bdd_inputs, id_site, id_bat, id_sec)
    except Exception as e:
        return JsonResponse({"error": f"Erreur entité bâtiment: {str(e)}"}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

    # Group temp rows by (meter_type, meter_ref) so multiple sensors of the same
    # type with distinct refs are kept as separate meters.
    by_meter: dict = {}
    for row in temp_rows:
        key = (row.get("meter_type", ""), row.get("meter_ref") or '')
        by_meter.setdefault(key, []).append(row)

    meters_created = 0
    readings_inserted = 0
    readings_updated = 0
    readings_skipped = 0
    meter_errors: list = []

    for (meter_type, meter_ref), type_rows in by_meter.items():
        is_exterior = bool(type_rows[0].get("is_exterior", False))
        try:
            meter_id, meter_created = _get_or_create_meter(
                bdd_meters, bat_id, level, meter_type, meter_ref, is_exterior
            )
        except Exception as e:
            meter_errors.append(f"Compteur {meter_type!r} ref={meter_ref!r} : {e}")
            readings_skipped += len(type_rows)
            continue
        if meter_created:
            meters_created += 1

        # Collecter les relevés valides
        valid = []
        for row in type_rows:
            dt_str = row.get("dt", "")
            value  = row.get("value")
            if value is None:
                readings_skipped += 1
            else:
                valid.append((dt_str, float(value)))

        if not valid:
            continue

        # Créer la table readings si elle n'existe pas encore
        if not bdd_readings.check().exist():
            bdd_readings.add_row({"meter_id": meter_id, "dt": valid[0][0], "value": valid[0][1]})
            readings_inserted += 1
            valid = valid[1:]

        if not valid:
            continue

        BATCH = 5000
        tbl     = f"{bdd_readings.table_scheme}.{bdd_readings.table_name}"
        tbl_tmp = f"{temp_db.table_scheme}.{temp_db.table_name}"

        for i in range(0, len(valid), BATCH):
            batch     = valid[i:i + BATCH]
            batch_dts = [dt for dt, _ in batch]

            # Trouver les horodatages déjà présents dans ce lot
            ph_in = ', '.join(['%s'] * len(batch_dts))
            rows_ex = bdd_readings.executeall(
                f"SELECT id, dt FROM {tbl}"
                f" WHERE meter_id = %s AND dt IN ({ph_in})",
                [meter_id] + batch_dts,
            )
            existing_by_dt = {str(ex_dt): ex_id for ex_id, ex_dt in rows_ex}

            to_insert = [(dt, val) for dt, val in batch if dt not in existing_by_dt]
            to_update = [(dt, val) for dt, val in batch if dt in existing_by_dt]

            # INSERT en masse
            if to_insert:
                ph_ins = ', '.join(['(%s, %s, %s)'] * len(to_insert))
                params = [p for dt, val in to_insert for p in (meter_id, dt, val)]
                bdd_readings.execute(
                    f"INSERT INTO {tbl} (meter_id, dt, value) VALUES {ph_ins}",
                    params,
                )
            readings_inserted += len(to_insert)

            # Mises à jour (rares — réimport d'un fichier déjà chargé)
            for dt, val in to_update:
                bdd_readings.update_row(existing_by_dt[dt], {"value": val})
            readings_updated += len(to_update)

            # Supprimer les lignes traitées de la table temporaire
            try:
                ph_del = ', '.join(['%s'] * len(batch_dts))
                temp_db.execute(
                    f"DELETE FROM {tbl_tmp}"
                    f" WHERE session_id = %s AND entity_key = %s"
                    f"   AND meter_type = %s AND meter_ref = %s AND dt IN ({ph_del})",
                    [session_id, entity_key, meter_type, meter_ref] + batch_dts,
                )
            except Exception:
                pass  # La suppression globale de fin d'entité sert de filet

    # Supprimer les lignes de cette entité de la table temporaire si tout s'est bien passé.
    # En cas d'erreurs sur certains compteurs, on conserve les lignes pour permettre
    # un diagnostic ou une reprise manuelle.
    if not meter_errors:
        try:
            temp_db.delete_rows_where([
                ["session_id", "=", session_id],
                ["entity_key", "=", entity_key],
            ])
        except Exception:
            pass  # L'échec de nettoyage ne doit pas faire échouer le process

    response = {
        'ok': len(meter_errors) == 0,
        'entity': entity,
        'bat_created': bat_created,
        'meters_created': meters_created,
        'readings_inserted': readings_inserted,
        'readings_updated': readings_updated,
        'readings_skipped': readings_skipped,
    }
    if meter_errors:
        response['warnings'] = meter_errors
    return JsonResponse(response, status=status.HTTP_200_OK)
