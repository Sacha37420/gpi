#!/usr/bin/env python3
"""
*** CE FICHIER N'A JAMAIS ÉTÉ EXÉCUTÉ. ***

Tests d'intégration de l'orchestration du parc (lot 9) : lecture des inputs du
groupe, combinaisons présentes, valeurs par bâtiment (sections divergentes),
configuration enregistrée, exclusion mutuelle avec les tâches d'étude, arrêt
demandé, pipeline dont chaque bâtiment échoue proprement (lignes sans
coordonnées : la génération refuse avant tout appel réseau), nettoyage.

Nécessite une vraie base Postgres migrée jusqu'à 0009 (tables `tb_*`, dont
`tb_parc_config` et `tb_parc_run`), la table `pyabcd.usergroup` et le
catalogue `pyabcd.inputs`. Écrit sans connexion réelle : à relire avant la
première exécution. **Aucun appel réseau** : les scénarios sont construits
pour que le pipeline échoue avant (bâtiments non géolocalisés).

**Aucun résidu** : chaque scénario s'exécute dans une transaction annulée à la
fin (`_scenario`, même convention que `test_cleanup_integration.py`). Les
threads ne démarrent jamais (`transaction.on_commit` d'une transaction
annulée) ; l'exécution d'un passage est testée par `parc.execute_run`,
synchrone.

Exécution, depuis `backend/` :
    python pyabcd/thermal_balance/test_parc_integration.py
"""
import json
import os
import sys
import traceback

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from django.db import connection, transaction  # noqa: E402

from pyabcd.api.v1.Database import BDD_schema_cache as schema_cache  # noqa: E402
from pyabcd.api.v1.Utils.Text import simplify  # noqa: E402
from pyabcd.models import (  # noqa: E402
    ThermalJob, ThermalParcConfig, ThermalParcRun, ThermalStudy,
)
from pyabcd.thermal_balance import cleanup, jobs, parc, services  # noqa: E402

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def check_true(desc, actual):
    if not actual:
        failures.append(f"{desc}: attendu vrai, obtenu {actual!r}")


class _Rollback(Exception):
    """Fait annuler la transaction d'un scénario, une fois ses vérifications faites."""


def _scenario(fn):
    print(f"--- {fn.__name__} ---")
    try:
        with transaction.atomic():
            fn()
            raise _Rollback()
    except _Rollback:
        pass
    except Exception:
        failures.append(f"{fn.__name__} : exception inattendue\n{traceback.format_exc()}")
    finally:
        schema_cache.clear_all()


# ===========================================================================
# Jeux de données
# ===========================================================================

COL_SITE = simplify("Id Site")
COL_BAT = simplify("Id Batiment")
COL_SECTION = simplify("Id Section")
COL_LAT = simplify("_latitude_")
COL_LON = simplify("_longitude_")
COL_USAGE = simplify("Usage principal")
COL_SURFACE = simplify("Surface chauffee")
# Au catalogue du kind, mais SANS colonne dans la table d'inputs : comme dans
# le Tableau de données, l'input est proposé et se lit vide partout.
COL_ANNEE = simplify("Annee construction")


def _fake_kind_id():
    with connection.cursor() as cursor:
        cursor.execute("SELECT COALESCE(MAX(kind_id), 0) FROM pyabcd.inputs")
        return cursor.fetchone()[0] + 100000


def _next_inputs_id():
    """`pyabcd.inputs` est chargée par SQL : son `id` n'a pas forcément de
    valeur par défaut, on le fournit."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM pyabcd.inputs")
        return cursor.fetchone()[0]


def _make_group(rows):
    """Groupe de test complet : ligne `usergroup` (avec un kind factice),
    catalogue d'inputs du kind (« Usage principal », à choix ; « Surface
    chauffée », float — D14 étendue), table d'inputs.

    `rows` : [(id_site, id_batiment, id_section, usage, surface)], sans
    coordonnées — c'est ce qui fait refuser la génération avant tout appel
    réseau. Rend group_id.
    """
    kind_id = _fake_kind_id()
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO pyabcd.usergroup (name, emails, calculation, tablename) "
            "VALUES (%s, '', %s, '') RETURNING id",
            ["IntegrationTestThermalParc", json.dumps([kind_id])],
        )
        group_id = cursor.fetchone()[0]
        tablename = f"tbparctest{group_id}"
        cursor.execute("UPDATE pyabcd.usergroup SET tablename = %s WHERE id = %s", [tablename, group_id])
        base_id = _next_inputs_id()
        cursor.execute(
            "INSERT INTO pyabcd.inputs (id, kind_id, excel_simple_name, name, type, help, possible_values) "
            "VALUES (%s, %s, '', %s, %s, '', ''), (%s, %s, '', %s, %s, '', ''), "
            "(%s, %s, '', %s, %s, '', '')",
            [base_id, kind_id, "Usage principal", "Bureau/Logement",
             base_id + 1, kind_id, "Surface chauffee", "float",
             base_id + 2, kind_id, "Annee construction", "int"],
        )
        cursor.execute(
            f"CREATE TABLE pyabcd.{tablename}inputs ("
            f"id serial PRIMARY KEY, {COL_SITE} text, {COL_BAT} text, {COL_SECTION} text, "
            f"{COL_LAT} double precision, {COL_LON} double precision, "
            f"{COL_USAGE} text, {COL_SURFACE} double precision)"
        )
        for id_site, id_batiment, id_section, usage, surface in rows:
            cursor.execute(
                f"INSERT INTO pyabcd.{tablename}inputs "
                f"({COL_SITE}, {COL_BAT}, {COL_SECTION}, {COL_USAGE}, {COL_SURFACE}) "
                f"VALUES (%s, %s, %s, %s, %s)",
                [id_site, id_batiment, id_section, usage, surface],
            )
    return group_id


def _models():
    """Un vitrage et une paroi opaque du vrai catalogue (migration 0007)."""
    catalogue = services.wall_catalogue()
    glazing = next(mid for mid, m in catalogue.items() if m['is_glazing'])
    opaque = [mid for mid, m in catalogue.items() if not m['is_glazing']]
    return catalogue, glazing, opaque


def _saved_config(group_id, mapping=None):
    catalogue, glazing, opaque = _models()
    available = {c['col']: c for c in parc.input_columns(group_id)}
    config = parc.validate_config({
        'mapping': mapping or {},
        'weather': {'source': 'pvgis-tmy'},
        'defaults': {
            'glazing_pct': 20, 'glazing_model_id': glazing, 'wall_model_id': opaque[0],
            'roof_model_id': opaque[min(1, len(opaque) - 1)],
            'floor_model_id': opaque[min(2, len(opaque) - 1)],
            'heating_setpoint_c': 19, 'cooling_setpoint_c': 26, 'radius_m': 50,
        },
    }, available, catalogue)
    return ThermalParcConfig.objects.create(
        group_id=group_id, mapping=config['mapping'], weather=config['weather'],
        defaults=config['defaults'],
    )


# ===========================================================================
# Scénarios
# ===========================================================================

def scenario_inputs_et_combinaisons():
    group_id = _make_group([
        ('S1', 'B1', 'SEC1', 'Bureau', 350),
        ('S1', 'B1', 'SEC2', 'Logement', 1200),       # usage divergent avec SEC1
        ('S1', 'B2', 'SEC1', 'Bureau', None),         # surface absente
        ('S1_POT', 'B9_POT', 'SEC1_POT', 'Bureau', 10),   # scénario : écarté partout
    ])
    columns = parc.input_columns(group_id)
    check("input_columns : trois colonnes du catalogue, colonne absente comprise",
          [COL_USAGE, COL_SURFACE, COL_ANNEE], [c['col'] for c in columns])
    check("input_columns : discrète à choix, numériques, présence des colonnes",
          [(True, False, ['Bureau', 'Logement'], True), (False, True, None, True),
           (True, True, None, False)],
          [(c['discrete'], c['numeric'], c['choices'], c['present']) for c in columns])

    # Colonne absente de la table (comme au Tableau de données, qui l'affiche
    # vide) : lecture en valeur manquante, jamais un refus ; le défaut d'input
    # la rend mappable quand même.
    annee_values = parc.read_building_values(group_id, [COL_ANNEE])
    check("colonne absente : valeur manquante partout", [None],
          annee_values[('S1', 'B1')][COL_ANNEE])
    combos, _t = parc.distinct_combos(
        group_id, [{'col': COL_ANNEE, 'thresholds': [1948.0], 'default': None}])
    check("colonne absente sans défaut : lignes irrésolubles",
          [(None, '∅')], sorted({(c['key'], c['values'][0]) for c in combos}))
    combos, _t = parc.distinct_combos(
        group_id, [{'col': COL_ANNEE, 'thresholds': [1948.0], 'default': 1960}])
    check("colonne absente avec défaut d'input : classée par le défaut",
          [('["1"]', '≥ 1948')], sorted({(c['key'], c['values'][0]) for c in combos}))

    usage_spec = {'col': COL_USAGE, 'thresholds': None, 'default': None}
    combos, truncated = parc.distinct_combos(group_id, [usage_spec])
    check("distinct_combos : non tronqué", False, truncated)
    check("distinct_combos : combinaisons présentes (potentielles exclues)",
          [{'key': '["Bureau"]', 'values': ['Bureau'], 'count': 2},
           {'key': '["Logement"]', 'values': ['Logement'], 'count': 1}], combos)

    # D14 étendue : un numérique entre par ses classes de seuils ; une valeur
    # absente sans défaut d'input rend une ligne irrésoluble (key None).
    surface_spec = {'col': COL_SURFACE, 'thresholds': [500.0, 2000.0], 'default': None}
    combos, _truncated = parc.distinct_combos(group_id, [surface_spec])
    check("distinct_combos : classes de seuils",
          sorted([(c['key'], c['values'][0], c['count']) for c in combos]),
          sorted([('["0"]', '< 500', 1), ('["1"]', '500 – 2000', 1), (None, '∅', 1)]))
    # Avec un défaut d'input, la ligne sans surface rejoint la classe du défaut.
    combos, _truncated = parc.distinct_combos(
        group_id, [{'col': COL_SURFACE, 'thresholds': [500.0, 2000.0], 'default': 800}])
    check("distinct_combos : défaut d'input substitué",
          sorted([(c['key'], c['count']) for c in combos]),
          sorted([('["0"]', 1), ('["1"]', 2)]))

    values = parc.read_building_values(group_id, [COL_USAGE, COL_SURFACE])
    check("valeurs : B1, sections distinctes listées", ['Bureau', 'Logement'],
          sorted(values[('S1', 'B1')][COL_USAGE]))
    check("valeurs : B2 unanime", ['Bureau'], values[('S1', 'B2')][COL_USAGE])
    check("valeurs : B2 sans surface", [None], values[('S1', 'B2')][COL_SURFACE])

    # Repli de `calculation` (corrigé le 2026-10-06) : un groupe sans liste de
    # kinds exploitable voit l'union de TOUS les kinds, restreinte aux
    # colonnes réelles de sa table — jamais « aucun input exploitable ».
    with connection.cursor() as cursor:
        cursor.execute("UPDATE pyabcd.usergroup SET calculation = '' WHERE id = %s", [group_id])
    cols = {c['col'] for c in parc.input_columns(group_id)}
    check_true("calculation vide : les colonnes du groupe restent exploitables",
               {COL_USAGE, COL_SURFACE} <= cols)
    with connection.cursor() as cursor:
        cursor.execute("UPDATE pyabcd.usergroup SET calculation = 'pas du json' WHERE id = %s", [group_id])
    cols = {c['col'] for c in parc.input_columns(group_id)}
    check_true("calculation illisible : même repli", {COL_USAGE, COL_SURFACE} <= cols)


def scenario_exclusion_mutuelle():
    group_id = _make_group([('S1', 'B1', 'SEC1', 'Bureau', None)])
    _saved_config(group_id)
    study = ThermalStudy.objects.create(group_id=group_id, id_site='S1', id_batiment='B1')

    # Une tâche d'étude active bloque le lancement d'un passage de parc…
    job = ThermalJob.objects.create(study=study, kind='run', status=ThermalJob.RUNNING)
    try:
        parc.start_run(group_id, 'completer')
        failures.append("start_run : JobBusy attendu (tâche d'étude active)")
    except jobs.JobBusy:
        pass
    job.delete()

    # … et un passage actif bloque les tâches d'étude ET un second passage.
    ThermalParcRun.objects.create(group_id=group_id, status=ThermalParcRun.RUNNING)
    try:
        jobs.launch(study, 'run', lambda handle: None)
        failures.append("jobs.launch : JobBusy attendu (passage de parc actif)")
    except jobs.JobBusy as exc:
        check("JobBusy : le passage se présente comme « parc »", 'parc', exc.job.kind)
    try:
        parc.start_run(group_id, 'completer')
        failures.append("start_run : JobBusy attendu (passage déjà actif)")
    except jobs.JobBusy:
        pass

    run = parc.request_stop(group_id)
    check_true("request_stop : arrêt demandé", run is not None and run.stop_requested)


def scenario_pipeline_sans_coordonnees():
    """Deux bâtiments sans coordonnées : la génération refuse (ServiceError)
    avant tout appel réseau ; chaque erreur est consignée, le parc va au bout."""
    group_id = _make_group([
        ('S1', 'B1', 'SEC1', 'Bureau', 350),
        ('S1', 'B2', 'SEC1', 'Logement', 1200),
    ])
    _saved_config(group_id, mapping={
        'heating_setpoint_c': {'inputs': [COL_USAGE],
                               'table': {'["Bureau"]': 20}, 'default': 19},
        # D14 étendue : un numérique par seuils, avec défaut d'input.
        'c_vol_j_m3k': {'inputs': [{'col': COL_SURFACE, 'thresholds': [500, 2000], 'default': 800}],
                        'table': {'["0"]': 1300, '["1"]': 1500}, 'default': 1200},
    })
    run = ThermalParcRun.objects.create(group_id=group_id, mode=ThermalParcRun.MODE_COMPLETE)
    parc.execute_run(run.pk)
    run.refresh_from_db()
    check("pipeline : passage terminé (les erreurs n'arrêtent pas le parc)",
          ThermalParcRun.DONE, run.status)
    report = run.report
    check("pipeline : deux bâtiments au rapport", 2, len(report['buildings']))
    check("pipeline : deux erreurs comptées", {'erreur': 2}, report['summary']['counts'])
    for entry in report['buildings']:
        check(f"pipeline : {entry['id_batiment']} en erreur", 'erreur', entry['status'])
        check_true(f"pipeline : {entry['id_batiment']} motif géolocalisation",
                   'géolocalisée' in (entry['error'] or ''))
    # Les études ont été créées (l'ouverture précède la génération) : c'est le
    # comportement voulu, la page les montre « à compléter ».
    check("pipeline : études créées", 2, ThermalStudy.objects.filter(group_id=group_id).count())


def scenario_arret_avant_le_premier_batiment():
    group_id = _make_group([('S1', 'B1', 'SEC1', 'Bureau', None), ('S1', 'B2', 'SEC1', 'Bureau', None)])
    _saved_config(group_id)
    run = ThermalParcRun.objects.create(group_id=group_id, mode=ThermalParcRun.MODE_COMPLETE,
                                        stop_requested=True)
    parc.execute_run(run.pk)
    run.refresh_from_db()
    check("arrêt : passage terminé", ThermalParcRun.DONE, run.status)
    check("arrêt : rien n'a été traité", {'non_traite': 2}, run.report['summary']['counts'])
    check("arrêt : dit au résumé", True, run.report['summary']['stopped'])
    check("arrêt : aucune étude créée", 0, ThermalStudy.objects.filter(group_id=group_id).count())


def scenario_nettoyage():
    group_id = _make_group([('S1', 'B1', 'SEC1', 'Bureau', None)])
    _saved_config(group_id)
    ThermalParcRun.objects.create(group_id=group_id, status=ThermalParcRun.DONE)
    cleanup.on_group_deleted(group_id)
    check("nettoyage : configuration supprimée", 0,
          ThermalParcConfig.objects.filter(group_id=group_id).count())
    check("nettoyage : passages supprimés", 0,
          ThermalParcRun.objects.filter(group_id=group_id).count())


if __name__ == '__main__':
    for scenario in (
        scenario_inputs_et_combinaisons,
        scenario_exclusion_mutuelle,
        scenario_pipeline_sans_coordonnees,
        scenario_arret_avant_le_premier_batiment,
        scenario_nettoyage,
    ):
        _scenario(scenario)
    if failures:
        print(f"\n{len(failures)} ÉCHEC(S) :")
        for failure in failures:
            print(f"  - {failure}")
        sys.exit(1)
    print("\nTous les scénarios d'intégration du parc sont passés.")
