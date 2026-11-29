#!/usr/bin/env python3
"""
*** CE FICHIER N'A JAMAIS ÉTÉ EXÉCUTÉ. ***

Tests d'intégration du nettoyage (`cleanup.py`) et des tâches (`jobs.py`) du
module « Bilan thermique ». Nécessite une vraie base Postgres dont les
migrations sont appliquées jusqu'à 0006 (tables `tb_*`) et qui porte la table
`pyabcd.usergroup`. Écrit sans connexion réelle : à relire avant la première
exécution.

Convention du dépôt pour les tests qui ont BESOIN d'une base réelle — script
autonome, `check` / `failures` / `sys.exit(1)`, bootstrap Django (cf.
`endpoints/groups/test_group_add_integration.py`).

**Aucun résidu.** Chaque scénario s'exécute dans une transaction annulée à la
fin (`_scenario`) : études, liens, groupe de test, et même la table d'inputs
créée pour lui (le DDL est transactionnel sous Postgres) disparaissent avec
elle. Seule la séquence de `usergroup.id` avance, ce qui est sans conséquence.
C'est aussi ce qui permet d'appeler `purge_orphans` sur une base réelle : s'il
y trouve de vrais orphelins, leur suppression est annulée comme le reste.

Les threads ne sont jamais démarrés : `jobs.launch` les programme par
`transaction.on_commit`, et une transaction annulée ne joue pas ses rappels.
L'exécution d'une tâche est testée par `jobs.execute`, synchrone.

Exécution, depuis `backend/` :
    python pyabcd/thermal_balance/test_cleanup_integration.py
"""
import io
import os
import sys
import traceback
from datetime import timedelta

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from django.core.management import call_command  # noqa: E402
from django.db import connection, transaction  # noqa: E402
from django.utils import timezone  # noqa: E402

from pyabcd.api.v1.Database import BDD_schema_cache as schema_cache  # noqa: E402
from pyabcd.api.v1.Database.BDD import database  # noqa: E402
from pyabcd.models import (  # noqa: E402
    ThermalBuilding, ThermalEnvironment, ThermalJob, ThermalResult,
    ThermalStudy, ThermalStudyBat, ThermalWeather,
)
from pyabcd.thermal_balance import cleanup, jobs  # noqa: E402

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def check_close(desc, expected, actual, tol=1e-9):
    if actual is None or abs(expected - actual) > tol:
        failures.append(f"{desc}: attendu {expected!r} à {tol} près, obtenu {actual!r}")


class _Rollback(Exception):
    """Fait annuler la transaction d'un scénario, une fois ses vérifications faites."""


class _Boom(Exception):
    """Simule l'échec d'une suppression d'inputs après le nettoyage."""


def _scenario(fn):
    """Joue `fn` dans une transaction annulée à la fin : aucun résidu en base."""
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
        # Le DAO a pu mémoriser l'existence d'une table que l'annulation vient
        # de faire disparaître.
        schema_cache.clear_all()


# ===========================================================================
# Jeux de données
# ===========================================================================

def _unknown_group_id(offset=0):
    """Un id de groupe qui n'existe pas dans `usergroup`."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT COALESCE(MAX(id), 0) FROM pyabcd.usergroup")
        return cursor.fetchone()[0] + 100000 + offset


def _make_group(coordinates):
    """Crée un groupe et sa table d'inputs, réduite aux colonnes que lit le nettoyage.

    `coordinates` : une paire (latitude, longitude) par ligne, None pour une
    ligne sans coordonnées. Rend (group_id, tablename, [bat_id, ...]).
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO pyabcd.usergroup (name, emails, calculation, tablename) "
            "VALUES (%s, '', '', '') RETURNING id",
            ["IntegrationTestThermalCleanup"],
        )
        group_id = cursor.fetchone()[0]
        tablename = f"tbtest{group_id}"
        cursor.execute("UPDATE pyabcd.usergroup SET tablename = %s WHERE id = %s", [tablename, group_id])
        cursor.execute(
            f"CREATE TABLE pyabcd.{tablename}inputs ("
            f"id serial PRIMARY KEY, latitude double precision, longitude double precision)"
        )
        bat_ids = []
        for point in coordinates:
            latitude, longitude = point if point is not None else (None, None)
            cursor.execute(
                f"INSERT INTO pyabcd.{tablename}inputs (latitude, longitude) VALUES (%s, %s) RETURNING id",
                [latitude, longitude],
            )
            bat_ids.append(cursor.fetchone()[0])
    return group_id, tablename, bat_ids


def _make_study(group_id, id_site, id_batiment, bat_ids, latitude=None, longitude=None):
    """Une étude complète : liens, environnement, bâtiment, météo, résultat, tâche."""
    study = ThermalStudy.objects.create(
        group_id=group_id, id_site=id_site, id_batiment=id_batiment,
        latitude=latitude, longitude=longitude, created_by="integration.test@cerema.fr",
    )
    for bat_id in bat_ids:
        ThermalStudyBat.objects.create(study=study, group_id=group_id, bat_id=bat_id)
    ThermalEnvironment.objects.create(study=study)
    ThermalBuilding.objects.create(study=study)
    ThermalWeather.objects.create(study=study)
    ThermalResult.objects.create(study=study)
    ThermalJob.objects.create(study=study, kind="test", status=ThermalJob.DONE)
    return study


def _children_count(study_id):
    """Nombre de lignes de chaque table fille encore rattachées à une étude."""
    return {
        'liens': ThermalStudyBat.objects.filter(study_id=study_id).count(),
        'environnement': ThermalEnvironment.objects.filter(study_id=study_id).count(),
        'batiment': ThermalBuilding.objects.filter(study_id=study_id).count(),
        'meteo': ThermalWeather.objects.filter(study_id=study_id).count(),
        'resultat': ThermalResult.objects.filter(study_id=study_id).count(),
        'taches': ThermalJob.objects.filter(study_id=study_id).count(),
    }


NO_CHILDREN = {'liens': 0, 'environnement': 0, 'batiment': 0, 'meteo': 0, 'resultat': 0, 'taches': 0}


def _links(study_id):
    return sorted(ThermalStudyBat.objects.filter(study_id=study_id).values_list('bat_id', flat=True))


# ===========================================================================
# on_bats_deleted — D9
# ===========================================================================

def test_suppression_partielle_etude_conservee_a_revoir():
    """Une partie des lignes d'une étude est supprimée : elle est conservée,
    ses liens retirés, ses coordonnées recalculées, elle et ses résultats
    marqués à revoir."""
    group_id, _tablename, (r1, r2, r3) = _make_group([(48.0, 2.0), (48.2, 2.2), (48.4, 2.4)])
    study = _make_study(group_id, "S1", "B1", [r1, r2, r3], latitude=48.2, longitude=2.2)

    summary = cleanup.on_bats_deleted(group_id, [r1])

    check("partielle : compte rendu", {'studies_deleted': 0, 'studies_updated': 1}, summary)
    check("partielle : étude conservée", True, ThermalStudy.objects.filter(pk=study.pk).exists())
    check("partielle : liens restants", [r2, r3], _links(study.pk))
    study.refresh_from_db()
    check("partielle : étude à revoir", True, study.needs_review)
    check("partielle : motif renseigné", True, bool(study.review_reason))
    # Moyenne des deux lignes restantes : (48.2 + 48.4) / 2 et (2.2 + 2.4) / 2.
    check_close("partielle : latitude moyenne recalculée", 48.3, study.latitude)
    check_close("partielle : longitude moyenne recalculée", 2.3, study.longitude)
    check("partielle : résultat marqué périmé", True, ThermalResult.objects.get(study=study).stale)
    check("partielle : tables filles intactes hors liens",
          {'liens': 2, 'environnement': 1, 'batiment': 1, 'meteo': 1, 'resultat': 1, 'taches': 1},
          _children_count(study.pk))


def test_suppression_partielle_ligne_sans_coordonnees_exclue():
    """La moyenne ignore une ligne sans coordonnées au lieu de la compter pour zéro."""
    group_id, _tablename, (r1, r2, r3) = _make_group([(48.0, 2.0), (48.4, 2.4), None])
    study = _make_study(group_id, "S1", "B1", [r1, r2, r3], latitude=48.2, longitude=2.2)

    cleanup.on_bats_deleted(group_id, [r1])

    study.refresh_from_db()
    check_close("sans coordonnées : latitude = seule ligne géolocalisée restante", 48.4, study.latitude)
    check_close("sans coordonnées : longitude = seule ligne géolocalisée restante", 2.4, study.longitude)


def test_suppression_totale_etude_et_tables_filles_supprimees():
    """Toutes les lignes d'une étude sont supprimées : elle disparaît avec
    tout ce qui en dépend. Une suppression visant un autre groupe n'y touche pas."""
    group_id, _tablename, (r1, r2) = _make_group([(48.0, 2.0), (48.2, 2.2)])
    study = _make_study(group_id, "S1", "B1", [r1, r2], latitude=48.1, longitude=2.1)
    other = _make_study(group_id, "S1", "B2", [], latitude=48.1, longitude=2.1)

    # Mêmes ids de ligne, autre groupe : rien ne doit bouger.
    summary = cleanup.on_bats_deleted(_unknown_group_id(), [r1, r2])
    check("autre groupe : compte rendu", {'studies_deleted': 0, 'studies_updated': 0}, summary)
    check("autre groupe : liens intacts", [r1, r2], _links(study.pk))

    summary = cleanup.on_bats_deleted(group_id, [r1, r2])

    check("totale : compte rendu", {'studies_deleted': 1, 'studies_updated': 0}, summary)
    check("totale : étude supprimée", False, ThermalStudy.objects.filter(pk=study.pk).exists())
    check("totale : tables filles vides", NO_CHILDREN, _children_count(study.pk))
    check("totale : l'autre étude du groupe est intacte", True, ThermalStudy.objects.filter(pk=other.pk).exists())
    check("totale : l'autre étude n'est pas à revoir", False, ThermalStudy.objects.get(pk=other.pk).needs_review)


def test_suppression_sans_etude_ne_fait_rien():
    """Le cas courant : les lignes supprimées n'appartiennent à aucune étude."""
    summary = cleanup.on_bats_deleted(_unknown_group_id(), [1, 2, 3])
    check("sans étude : compte rendu", {'studies_deleted': 0, 'studies_updated': 0}, summary)
    check("liste vide : compte rendu", {'studies_deleted': 0, 'studies_updated': 0},
          cleanup.on_bats_deleted(_unknown_group_id(), []))


# ===========================================================================
# on_group_deleted
# ===========================================================================

def test_suppression_du_groupe():
    """Plus aucune étude du groupe ; celles des autres groupes sont intactes."""
    group_a, group_b = _unknown_group_id(1), _unknown_group_id(2)
    a1 = _make_study(group_a, "S1", "B1", [11, 12])
    a2 = _make_study(group_a, "S1", "B2", [13])
    b1 = _make_study(group_b, "S1", "B1", [11, 12])

    summary = cleanup.on_group_deleted(group_a)

    check("groupe : compte rendu", {'studies_deleted': 2, 'studies_updated': 0}, summary)
    check("groupe : plus aucune étude du groupe", 0, ThermalStudy.objects.filter(group_id=group_a).count())
    check("groupe : plus aucun lien du groupe", 0, ThermalStudyBat.objects.filter(group_id=group_a).count())
    check("groupe : tables filles de a1 vides", NO_CHILDREN, _children_count(a1.pk))
    check("groupe : tables filles de a2 vides", NO_CHILDREN, _children_count(a2.pk))
    check("groupe : étude de l'autre groupe intacte", True, ThermalStudy.objects.filter(pk=b1.pk).exists())
    check("groupe : tables filles de l'autre groupe intactes",
          {'liens': 2, 'environnement': 1, 'batiment': 1, 'meteo': 1, 'resultat': 1, 'taches': 1},
          _children_count(b1.pk))


# ===========================================================================
# purge_orphans
# ===========================================================================

def test_purge_orphans():
    """Groupe disparu : étude supprimée. Ligne d'inputs disparue : lien retiré,
    et D9 pour l'étude. Le reste n'est pas touché."""
    group_id, _tablename, (r1, r2) = _make_group([(48.0, 2.0), (48.2, 2.2)])
    gone1, gone2 = r2 + 100000, r2 + 100001  # ids absents de la table d'inputs

    intact = _make_study(group_id, "S1", "B1", [r1, r2], latitude=48.1, longitude=2.1)
    partial = _make_study(group_id, "S1", "B2", [r1, gone1], latitude=48.1, longitude=2.1)
    emptied = _make_study(group_id, "S1", "B3", [gone1, gone2])
    lost_group = _make_study(_unknown_group_id(), "S1", "B1", [1, 2])

    summary = cleanup.purge_orphans()

    # La base réelle peut porter d'autres orphelins : bornes inférieures seulement.
    check("purge : au moins deux études supprimées", True, summary['studies_deleted'] >= 2)
    check("purge : au moins une étude modifiée", True, summary['studies_updated'] >= 1)
    check("purge : au moins trois liens retirés", True, summary['links_removed'] >= 3)

    check("purge : étude d'un groupe disparu supprimée", False, ThermalStudy.objects.filter(pk=lost_group.pk).exists())
    check("purge : ses tables filles sont vides", NO_CHILDREN, _children_count(lost_group.pk))
    check("purge : étude sans plus aucune ligne supprimée", False, ThermalStudy.objects.filter(pk=emptied.pk).exists())

    check("purge : étude partiellement orpheline conservée", True, ThermalStudy.objects.filter(pk=partial.pk).exists())
    check("purge : son lien mort est retiré", [r1], _links(partial.pk))
    partial.refresh_from_db()
    check("purge : elle passe à revoir", True, partial.needs_review)
    check_close("purge : sa latitude est celle de la ligne restante", 48.0, partial.latitude)

    intact.refresh_from_db()
    check("purge : étude saine intacte", [r1, r2], _links(intact.pk))
    check("purge : étude saine pas à revoir", False, intact.needs_review)


def test_purge_orphans_table_d_inputs_supprimee():
    """Tables du groupe supprimées hors des endpoints (`delete-tables-by-prefix`) :
    toutes les lignes ont disparu, donc les études du groupe aussi."""
    group_id, tablename, (r1, r2) = _make_group([(48.0, 2.0), (48.2, 2.2)])
    study = _make_study(group_id, "S1", "B1", [r1, r2])
    with connection.cursor() as cursor:
        cursor.execute(f"DROP TABLE pyabcd.{tablename}inputs")

    cleanup.purge_orphans()

    check("table supprimée : étude supprimée", False, ThermalStudy.objects.filter(pk=study.pk).exists())


def test_commande_tb_purge_orphans():
    """La commande (lot 7) : `--dry-run` compte sans rien écrire, puis la purge
    réelle supprime l'étude d'un groupe disparu."""
    lost_group = _make_study(_unknown_group_id(), "S1", "B1", [1, 2])

    out = io.StringIO()
    call_command('tb_purge_orphans', '--dry-run', stdout=out)
    check("commande : la simulation le dit", True, out.getvalue().startswith("Simulation"))
    check("commande : la simulation ne supprime rien", True, ThermalStudy.objects.filter(pk=lost_group.pk).exists())
    check("commande : ni ses tables filles", 2, _children_count(lost_group.pk)['liens'])

    out = io.StringIO()
    call_command('tb_purge_orphans', stdout=out)
    check("commande : la purge supprime l'étude orpheline", False,
          ThermalStudy.objects.filter(pk=lost_group.pk).exists())
    check("commande : et ses tables filles", NO_CHILDREN, _children_count(lost_group.pk))
    check("commande : les comptes sont écrits", True, "études supprimées :" in out.getvalue())


# ===========================================================================
# Transaction du nettoyage (to_do § 9, point 12)
# ===========================================================================

def test_echec_apres_nettoyage_tout_est_annule():
    """Le DAO `database()` et l'ORM partagent la même transaction : si la
    suppression des lignes d'inputs échoue après le nettoyage, les études
    retrouvent leur état — et les lignes déjà supprimées aussi."""
    group_id, tablename, bat_ids = _make_group([(48.0, 2.0), (48.2, 2.2)])
    study = _make_study(group_id, "S1", "B1", bat_ids)

    try:
        with transaction.atomic():
            cleanup.on_bats_deleted(group_id, bat_ids)
            database(f"{tablename}inputs").remove().delete_rows_where([["id", "IN", tuple(bat_ids)]])
            check("avant l'échec : étude supprimée", False, ThermalStudy.objects.filter(pk=study.pk).exists())
            raise _Boom()
    except _Boom:
        pass

    check("après l'échec : étude restaurée", True, ThermalStudy.objects.filter(pk=study.pk).exists())
    check("après l'échec : liens restaurés", sorted(bat_ids), _links(study.pk))
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT COUNT(*) FROM pyabcd.{tablename}inputs")
        check("après l'échec : lignes d'inputs restaurées", len(bat_ids), cursor.fetchone()[0])


# ===========================================================================
# jobs.execute — état d'une tâche, étude supprimée en cours de calcul
# ===========================================================================

def _pending_job(study):
    return ThermalJob.objects.create(study=study, kind="calcul", created_by="integration.test@cerema.fr")


def test_tache_reussie():
    study = _make_study(_unknown_group_id(), "S1", "B1", [1])
    job = _pending_job(study)
    seen = {}

    def work(handle, facteur, bonus=0):
        handle.progress(40, "à mi-chemin")
        seen['mid'] = ThermalJob.objects.get(pk=job.pk)
        seen['args'] = (facteur, bonus)

    jobs.execute(job.pk, work, args=(2,), kwargs={'bonus': 5})

    check("réussie : arguments transmis", (2, 5), seen.get('args'))
    check("réussie : état intermédiaire", (ThermalJob.RUNNING, 40, "à mi-chemin"),
          (seen['mid'].status, seen['mid'].progress, seen['mid'].message))
    job.refresh_from_db()
    check("réussie : état final", (ThermalJob.DONE, 100), (job.status, job.progress))


def test_tache_en_echec_message_long_enregistre_en_entier():
    """Défaut du module d'origine : un message de plus de 500 caractères faisait
    échouer l'écriture de l'échec, et la tâche restait « en cours »."""
    study = _make_study(_unknown_group_id(), "S1", "B1", [1])
    job = _pending_job(study)
    long_message = "x" * 2000

    def work(handle):
        raise ValueError(long_message)

    jobs.execute(job.pk, work)

    job.refresh_from_db()
    check("échec : état", ThermalJob.ERROR, job.status)
    check("échec : message entier", long_message, job.message)


def test_etude_supprimee_pendant_le_calcul_avancement():
    """L'étude disparaît en cours de calcul : au premier point d'avancement,
    la tâche s'arrête sans erreur et n'écrit rien."""
    study = _make_study(_unknown_group_id(), "S1", "B1", [1])
    job = _pending_job(study)
    reached = {'after': False}

    def work(handle):
        ThermalStudy.objects.filter(pk=study.pk).delete()
        handle.progress(50)
        reached['after'] = True

    jobs.execute(job.pk, work)  # ne doit rien lever

    check("supprimée (avancement) : le calcul s'arrête là", False, reached['after'])
    check("supprimée (avancement) : plus de tâche", False, ThermalJob.objects.filter(pk=job.pk).exists())
    check("supprimée (avancement) : tables filles vides", NO_CHILDREN, _children_count(study.pk))


def test_etude_supprimee_pendant_le_calcul_ecriture_du_resultat():
    """`ensure_study` avant d'écrire un résultat : l'étude n'existe plus,
    le résultat est abandonné sans erreur."""
    study = _make_study(_unknown_group_id(), "S1", "B1", [1])
    job = _pending_job(study)
    written = {'result': False}

    def work(handle):
        ThermalStudy.objects.filter(pk=study.pk).delete()
        handle.ensure_study()
        written['result'] = True

    jobs.execute(job.pk, work)

    check("supprimée (résultat) : rien n'est écrit", False, written['result'])
    check("supprimée (résultat) : aucun résultat en base", 0, ThermalResult.objects.filter(study_id=study.pk).count())


def test_etude_supprimee_puis_exception_non_rapportee():
    """Une exception levée parce que l'étude vient de disparaître n'est pas une
    erreur de calcul : rien ne remonte, rien n'est écrit."""
    study = _make_study(_unknown_group_id(), "S1", "B1", [1])
    job = _pending_job(study)

    def work(handle):
        ThermalStudy.objects.filter(pk=study.pk).delete()
        raise RuntimeError("écriture impossible : l'étude n'existe plus")

    jobs.execute(job.pk, work)

    check("supprimée (exception) : plus de tâche", False, ThermalJob.objects.filter(pk=job.pk).exists())


def test_tache_introuvable_au_demarrage():
    """L'étude a été supprimée entre le lancement et le démarrage du thread."""
    called = {'work': False}

    def work(handle):
        called['work'] = True

    jobs.execute(-1, work)
    check("introuvable : la fonction n'est pas appelée", False, called['work'])


# ===========================================================================
# jobs.launch — un seul calcul à la fois, ancienneté
# ===========================================================================

def test_verrou_un_seul_calcul_a_la_fois():
    # Une tâche réellement en cours sur cette base fausserait le scénario :
    # elle est close ici, et l'annulation de la transaction la rétablit.
    ThermalJob.objects.filter(status__in=jobs.ACTIVE_STATUSES).update(status=ThermalJob.DONE)
    study = _make_study(_unknown_group_id(), "S1", "B1", [1])
    other = _make_study(_unknown_group_id(), "S1", "B2", [2])

    first = jobs.launch(study, "environnement", lambda handle: None, created_by="a@cerema.fr")
    check("verrou : première tâche en attente", ThermalJob.PENDING, first.status)
    check("verrou : auteur enregistré", "a@cerema.fr", first.created_by)
    check("verrou : elle tient le verrou", first.pk, getattr(jobs.active_job(), 'pk', None))

    # Le verrou vaut pour tout le pod, pas pour une étude.
    refused = None
    try:
        jobs.launch(other, "calcul", lambda handle: None)
    except jobs.JobBusy as exc:
        refused = exc
    check("verrou : second lancement refusé", True, refused is not None)
    if refused is not None:
        check("verrou : le refus nomme la tâche en cours", first.pk, refused.job.pk)
    check("verrou : aucune tâche créée par le refus", 0, ThermalJob.objects.filter(study=other, kind="calcul").count())

    # Tâche muette depuis plus longtemps que le délai : perdue, elle ne bloque plus.
    silent_since = timezone.now() - timedelta(minutes=jobs.STALE_AFTER_MINUTES + 1)
    ThermalJob.objects.filter(pk=first.pk).update(status=ThermalJob.RUNNING, updated_at=silent_since)
    first.refresh_from_db()
    check("ancienneté : tâche reconnue perdue", True, jobs.is_stale(first))
    check("ancienneté : la lecture la rend en erreur", ThermalJob.ERROR, jobs.describe(first)['status'])
    check("ancienneté : la lecture ne réécrit rien", ThermalJob.RUNNING, ThermalJob.objects.get(pk=first.pk).status)
    check("ancienneté : elle ne tient plus le verrou", None, jobs.active_job())

    second = jobs.launch(other, "calcul", lambda handle: None)
    check("ancienneté : le lancement suivant passe", ThermalJob.PENDING, second.status)
    first.refresh_from_db()
    check("ancienneté : la tâche perdue est close en erreur", ThermalJob.ERROR, first.status)
    check("ancienneté : avec son motif", jobs.STALE_MESSAGE, first.message)


SCENARIOS = [
    test_suppression_partielle_etude_conservee_a_revoir,
    test_suppression_partielle_ligne_sans_coordonnees_exclue,
    test_suppression_totale_etude_et_tables_filles_supprimees,
    test_suppression_sans_etude_ne_fait_rien,
    test_suppression_du_groupe,
    test_purge_orphans,
    test_purge_orphans_table_d_inputs_supprimee,
    test_commande_tb_purge_orphans,
    test_echec_apres_nettoyage_tout_est_annule,
    test_tache_reussie,
    test_tache_en_echec_message_long_enregistre_en_entier,
    test_etude_supprimee_pendant_le_calcul_avancement,
    test_etude_supprimee_pendant_le_calcul_ecriture_du_resultat,
    test_etude_supprimee_puis_exception_non_rapportee,
    test_tache_introuvable_au_demarrage,
    test_verrou_un_seul_calcul_a_la_fois,
]


if __name__ == "__main__":
    for scenario in SCENARIOS:
        _scenario(scenario)

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for failure in failures:
            print(f"  - {failure}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
