"""Purge des données temporaires que le serveur accumule entre deux releases.

**Quoi.** Dix catégories, chacune avec son seuil :

- `async_user_tasks` : tâches terminées (SUCCESS, FAILURE) depuis plus de
  `--taches-jours` ; tâches PENDING, STARTED ou PROGRESS muettes depuis plus
  de 2 jours — elles ne survivent pas au processus qui les exécute
  (`endpoints/async_dispatch/local_executor.py`), elles sont mortes ;
- `pyabcd.temp_files` : fichiers des tâches asynchrones créés il y a plus de
  `--fichiers-heures`, que le `finally` de `async_file_request_task.py` n'a
  pas pu effacer (file saturée, pod redémarré, course avec le commit) ;
- brouillons d'import abandonnés depuis plus de `--brouillons-jours` : table
  `temp_bat_import_<uuid>` et sa ligne `currentimports`, table
  `temp_rp_import_<uuid>` et sa ligne `rp_import_sessions` ;
- `tb_job` et `tb_parc_run` terminés (DONE, ERROR) depuis plus de
  `--historique-jours`, en gardant toujours le plus récent de chaque série :
  par étude **et par genre de tâche** pour `tb_job` (les pages relisent la
  dernière tâche de chaque genre, `tb_environment_get.py`, `tb_weather_get.py`,
  `tb_results_get.py`), par groupe pour `tb_parc_run` ;
- `carte_import_paquet` : accusés d'une carte qui n'existe plus (ni ligne de
  registre, ni table de features) ;
- sur disque, plus vieux que `--cache-jours` : cache des orthophotos
  (`thermal_balance/services.ORTHO_CACHE_DIR`, `*.tmp` orphelins compris),
  fragments de dépôt (`documents/chunked_upload.py`) et résumés d'import
  documentaire (`documents/rapport_import.py`).

**Pourquoi.** Rien de tout cela n'est jamais nettoyé autrement, ou seulement
à la prochaine activité du même genre. Sur Kubernetes, le disque du pod
repart à zéro à chaque release ; la base, elle, garde tout.

**Simulation par défaut** : la commande compte et liste, n'exécute que des
lectures. `--appliquer` supprime. Avant toute action, la sortie dit le mode,
la base visée (hôte, port, base, utilisateur, search_path — jamais le mot de
passe) et les répertoires examinés : les variables DB_* se surchargent pour
viser un autre environnement, il faut voir ce qu'on touche.

Chaque catégorie a sa transaction : un échec est rapporté, les autres
catégories continuent, et le code de sortie est non nul. Chaque brouillon a la
sienne, pour qu'une table verrouillée n'en bloque pas d'autres (attente de
verrou bornée à `regles.DELAI_ATTENTE_VERROU`).

**Ce qui n'est PAS purgé** :

- aucune donnée métier : parc, calculs, cartes, études, résultats ;
- les études du bilan thermique orphelines : c'est `tb_purge_orphans` ;
- une table `temp_*_import_*` sans ligne de registre : rien ne date une
  table, elle est listée pour une suppression à la main ;
- une ligne sans date lisible (anciennes lignes de `currentimports`) ;
- les accusés et features d'un import de carte jamais finalisé sur une carte
  qui existe encore : sans date, on ne les distingue pas d'un import en cours ;
- `django_session` (`manage.py clearsessions`), les clés d'accès expirées, les
  tables des groupes supprimés, les fichiers d'upload de Django.

Les règles de sélection sont des fonctions pures, dans
`pyabcd/management/purge_temporaires_regles.py`. Documentation :
`.doc/documentation_technique/10-release-et-donnees-temporaires.md`.

    venv/bin/python manage.py purge_temporaires
    venv/bin/python manage.py purge_temporaires --appliquer
"""
import argparse
import logging
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.utils import timezone
from psycopg2 import sql

from pyabcd.management import purge_temporaires_regles as regles

logger = logging.getLogger(__name__)

#: (dest, option, défaut, aide). Tous les seuils valent au moins 1 : un seuil
#: nul effacerait les fichiers et les tâches en cours.
SEUILS = (
    ('taches_jours', '--taches-jours', 30,
     "async_user_tasks terminées depuis plus de N jours (les actives muettes depuis 2 jours partent aussi)."),
    ('fichiers_heures', '--fichiers-heures', 24,
     "lignes de pyabcd.temp_files créées il y a plus de N heures."),
    ('brouillons_jours', '--brouillons-jours', 14,
     "brouillons d'import (temp_bat_import_*, temp_rp_import_* et leur registre) de plus de N jours."),
    ('historique_jours', '--historique-jours', 180,
     "tb_job et tb_parc_run terminés depuis plus de N jours, le plus récent de chaque série gardé."),
    ('cache_jours', '--cache-jours', 7,
     "fichiers des caches disque (orthophotos, fragments, rapports d'import) de plus de N jours."),
)

#: Libellés des comptes de `regles.Selection`. `{…}` : seuils du contexte.
LIBELLES_COMPTES = {
    'terminees': "terminées depuis plus de {taches_jours} j",
    'actives_mortes': "actives muettes depuis plus de {actives_jours} j",
    'conservees': "conservées",
    'statut_inconnu': "statut inconnu (conservées)",
    'sans_date': "sans date lisible (jamais supprimés)",
    'recents': "trop récents (conservés)",
    'autre_type': "autre type d'import (ignorés)",
    'nom_inattendu': "nom de table inattendu (ignorés)",
    'proteges': "table aussi référencée par un autre type d'import (conservée)",
    'orphelines': "tables sans ligne de registre, âge inconnu (listées, à supprimer à la main)",
    'plus_recent_garde': "plus récent de sa série (toujours gardé)",
    'actifs': "en attente ou en cours (jamais supprimés)",
    'carte_existante': "accusés d'un import non finalisé sur une carte existante (conservés)",
    'table_sans_registre': "table de carte présente hors registre (conservés)",
    'non_controles': "non contrôlés (conservés)",
    'liens': "liens symboliques (jamais suivis)",
    'autres': "autres entrées (ignorées)",
    'inconnus': "noms inattendus (ignorés)",
    'dossiers_atypiques': "dossiers au contenu inattendu (ignorés)",
}

#: `tb_job` : genre + étude ; `tb_parc_run` : groupe.
CHAMPS_HISTORIQUE = {
    'jobs': ('id', 'study_id', 'kind', 'status', 'created_at', 'updated_at'),
    'parc': ('id', 'group_id', 'status', 'created_at', 'updated_at'),
}


# ── Racines des caches disque : les constantes des modules qui les écrivent ────
# Imports différés : ces modules chargent l'application (modèles, endpoints).
# Une racine introuvable fait échouer sa seule catégorie.

def racine_ortho():
    from pyabcd.thermal_balance.services import ORTHO_CACHE_DIR
    return ORTHO_CACHE_DIR


def racine_fragments():
    # L'instance même qui écrit les fragments : son espace de noms (« albert »)
    # fixe le répertoire (`ChunkedUpload.chunk_dir`).
    from pyabcd.api.v1.endpoints.albert.albert_chunked_upload import UPLOADS
    return UPLOADS.chunk_dir


def racine_rapports():
    from pyabcd.api.v1.documents import rapport_import
    return rapport_import.racine()


#: Catégories disque, dans l'ordre d'affichage de l'en-tête.
LIBELLES_RACINES = (
    ('cache_ortho', "orthophotos"),
    ('fragments', "fragments de dépôt"),
    ('rapports', "résumés d'import"),
)


def _reglages_base():
    """`settings_dict` de la connexion par défaut, lu sans se connecter.
    Seul `regles.description_base` le lit, et jamais son mot de passe."""
    try:
        return dict(connection.settings_dict)
    except Exception:
        return {}


# ── Accès à la base ────────────────────────────────────────────────────────────

class Depot:
    """Lectures et suppressions. Une doublure le remplace dans les tests.

    Tables et colonnes passent par `psycopg2.sql.Identifier`, jamais par une
    chaîne formatée. Les dates écrites en TEXT sont relues en `::text` et
    interprétées par `regles.lire_date`, pas comparées en SQL : une valeur
    illisible y deviendrait une erreur, ici elle devient « sans date ».
    """

    schema = regles.SCHEMA

    def _table(self, table):
        return sql.Identifier(self.schema, table)

    def limiter_attente_verrous(self):
        """`lock_timeout` local à la transaction en cours (n'écrit aucune donnée)."""
        with connection.cursor() as curseur:
            curseur.execute("SELECT set_config('lock_timeout', %s, true)", [regles.DELAI_ATTENTE_VERROU])

    def colonnes(self, table):
        """Colonnes de `schema.table` ; ensemble vide si la table n'existe pas."""
        with connection.cursor() as curseur:
            curseur.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = %s AND table_name = %s",
                [self.schema, table],
            )
            return {ligne[0] for ligne in curseur.fetchall()}

    def tables_prefixees(self, prefixe):
        with connection.cursor() as curseur:
            curseur.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = %s AND tablename LIKE %s",
                [self.schema, regles.motif_like(prefixe)],
            )
            return [ligne[0] for ligne in curseur.fetchall()]

    def lire(self, table, voulues, presentes, textes=()):
        """Lignes de `table`, en dicts. Une colonne absente vaut None ; celles de
        `textes` sont lues en `::text`."""
        expressions = []
        for colonne in voulues:
            if colonne not in presentes:
                expressions.append(sql.SQL('NULL'))
            elif colonne in textes:
                expressions.append(sql.SQL('{}::text').format(sql.Identifier(colonne)))
            else:
                expressions.append(sql.Identifier(colonne))
        requete = sql.SQL('SELECT {} FROM {}').format(sql.SQL(', ').join(expressions), self._table(table))
        with connection.cursor() as curseur:
            curseur.execute(requete)
            return [dict(zip(voulues, ligne)) for ligne in curseur.fetchall()]

    def lire_fichiers_temporaires(self, presentes):
        """`temp_files` sans son contenu : id, nom, date, taille en octets."""
        nom = sql.Identifier('filename') if 'filename' in presentes else sql.SQL('NULL')
        taille = (
            sql.SQL('octet_length({})').format(sql.Identifier('content'))
            if 'content' in presentes else sql.SQL('NULL')
        )
        requete = sql.SQL('SELECT {}, {}, {}::text, {} FROM {}').format(
            sql.Identifier('id'), nom, sql.Identifier('created_at'), taille,
            self._table(regles.TABLE_FICHIERS),
        )
        with connection.cursor() as curseur:
            curseur.execute(requete)
            return [
                {'id': l[0], 'filename': l[1], 'created_at': l[2], 'taille': l[3]}
                for l in curseur.fetchall()
            ]

    def valeurs_distinctes(self, table, colonne):
        requete = sql.SQL('SELECT DISTINCT {c} FROM {t} WHERE {c} IS NOT NULL').format(
            c=sql.Identifier(colonne), t=self._table(table),
        )
        with connection.cursor() as curseur:
            curseur.execute(requete)
            return {ligne[0] for ligne in curseur.fetchall()}

    def compter_lignes(self, table):
        with connection.cursor() as curseur:
            curseur.execute(sql.SQL('SELECT COUNT(*) FROM {}').format(self._table(table)))
            return curseur.fetchone()[0]

    def supprimer_ids(self, table, ids):
        """DELETE par lots de `regles.TAILLE_LOT`. Rend le nombre de lignes supprimées."""
        requete = sql.SQL('DELETE FROM {} WHERE id = ANY(%s)').format(self._table(table))
        total = 0
        for lot in regles.par_lots(ids):
            with connection.cursor() as curseur:
                curseur.execute(requete, [lot])
                total += max(curseur.rowcount, 0)
        return total

    def supprimer_table_brouillon(self, table, motif):
        """DROP d'une table de brouillon. Le motif est revérifié ici, en dernier
        garde-fou : aucun autre nom n'atteint un DROP."""
        if not isinstance(table, str) or not motif.fullmatch(table):
            raise ValueError(f"table refusée : {table!r}")
        with connection.cursor() as curseur:
            curseur.execute(sql.SQL('DROP TABLE IF EXISTS {}').format(self._table(table)))

    # Historique du bilan thermique : modèles Django (search_path du projet).

    @staticmethod
    def _modele(genre):
        from pyabcd.models import ThermalJob, ThermalParcRun
        return {'jobs': ThermalJob, 'parc': ThermalParcRun}[genre]

    def historique_present(self, genre):
        return self._modele(genre)._meta.db_table in connection.introspection.table_names()

    def lire_historique(self, genre):
        return list(self._modele(genre).objects.order_by().values(*CHAMPS_HISTORIQUE[genre]))

    def supprimer_historique(self, genre, ids):
        """Supprime les lignes `ids` encore terminales : un statut revenu actif
        entre la lecture et la suppression protège sa ligne."""
        modele = self._modele(genre)
        terminaux = sorted(regles.STATUTS_HISTORIQUE_TERMINAUX)
        total = 0
        for lot in regles.par_lots(ids):
            total += modele.objects.filter(pk__in=lot, status__in=terminaux).delete()[0]
        return total


# ── Transactions ───────────────────────────────────────────────────────────────

@contextmanager
def _transaction(appliquer):
    """Une transaction par catégorie : son échec n'annule pas les autres.

    En simulation, elle est annulée en sortie. C'est une ceinture : la
    simulation n'exécute de toute façon que des lectures. `set_rollback` se
    pose en fin de bloc : posé avant, il interdirait toute requête.
    """
    with transaction.atomic():
        yield
        if not appliquer:
            transaction.set_rollback(True)


# ── Résultat d'une catégorie ───────────────────────────────────────────────────

@dataclass
class Contexte:
    appliquer: bool
    maintenant: datetime
    epoch: float
    taches_jours: int
    fichiers_heures: int
    brouillons_jours: int
    historique_jours: int
    cache_jours: int
    actives_jours: int = regles.JOURS_TACHE_ACTIVE_MORTE
    #: cle de catégorie disque -> (chemin, None) ou (None, exception), résolus une fois.
    racines: dict = field(default_factory=dict)


@dataclass
class Bilan:
    selection: regles.Selection
    supprimes: int = 0
    echecs: list = field(default_factory=list)    # (élément, message)

    @property
    def nombre(self):
        return len(self.selection.ids)


def _absente(table):
    selection = regles.Selection()
    selection.remarquer(f"table {table} absente : rien à faire")
    return Bilan(selection)


def _exiger(presentes, requises, table):
    manquantes = sorted(set(requises) - set(presentes))
    if manquantes:
        raise RuntimeError(f"colonnes absentes de {table} : {', '.join(manquantes)}")


def _message(exc):
    return f"{type(exc).__name__} : {exc}"


def _entier_positif(texte):
    if isinstance(texte, bool):
        raise argparse.ArgumentTypeError(f"entier attendu, reçu {texte!r}")
    try:
        valeur = int(texte)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(f"entier attendu, reçu {texte!r}")
    if valeur < 1:
        raise argparse.ArgumentTypeError(f"au moins 1, reçu {valeur}")
    return valeur


def _taille(octets):
    for unite, facteur in (('Go', 1024 ** 3), ('Mo', 1024 ** 2), ('ko', 1024)):
        if octets >= facteur:
            return f"{octets / facteur:.1f} {unite}"
    return f"{octets} o"


class Command(BaseCommand):
    help = (
        "Purge les données temporaires accumulées entre deux releases (tâches asynchrones, "
        "fichiers temporaires, brouillons d'import, historique des tâches du bilan thermique, "
        "accusés de cartes orphelins, caches disque). Simulation par défaut ; --appliquer supprime."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            '--appliquer', action='store_true',
            help="Supprime. Sans cette option : simulation, qui compte et liste sans rien écrire.",
        )
        for dest, option, defaut, aide in SEUILS:
            parser.add_argument(
                option, dest=dest, type=_entier_positif, default=defaut, metavar='N',
                help=f"{aide} Défaut : {defaut}.",
            )

    # ------------------------------------------------------------------

    def _categories(self):
        return (
            ('taches', "Tâches asynchrones (async_user_tasks)", self._taches),
            ('fichiers', "Fichiers des tâches asynchrones (pyabcd.temp_files)", self._fichiers),
            ('brouillons_bat', "Brouillons d'import de bâtiments (temp_bat_import_*, currentimports)",
             self._brouillons_bat),
            ('brouillons_rp', "Brouillons d'import de relevés (temp_rp_import_*, rp_import_sessions)",
             self._brouillons_rp),
            ('historique_jobs', "Tâches du bilan thermique (tb_job)", self._historique_jobs),
            ('historique_parc', "Passages du pipeline de parc (tb_parc_run)", self._historique_parc),
            ('accuses_cartes', "Accusés de paquets de cartes (carte_import_paquet)", self._accuses_cartes),
            ('cache_ortho', "Cache des orthophotos (disque)", self._cache_ortho),
            ('fragments', "Fragments de dépôt de documents (disque)", self._fragments),
            ('rapports', "Résumés d'import documentaire (disque)", self._rapports),
        )

    def _resoudre_racines(self):
        """Résout chaque racine disque une fois, pour l'en-tête et pour sa
        catégorie. Une racine introuvable n'empêche que sa catégorie."""
        resolveurs = {
            # Appels par nom, au moment de la résolution : les tests les remplacent.
            'cache_ortho': lambda: racine_ortho(),
            'fragments': lambda: racine_fragments(),
            'rapports': lambda: racine_rapports(),
        }
        racines = {}
        for cle, _libelle in LIBELLES_RACINES:
            try:
                racines[cle] = (resolveurs[cle](), None)
            except Exception as exc:
                logger.exception("purge_temporaires : racine %s introuvable", cle)
                racines[cle] = (None, exc)
        return racines

    @staticmethod
    def _racine(contexte, cle):
        chemin, erreur = contexte.racines[cle]
        if erreur is not None:
            raise RuntimeError(f"répertoire introuvable — {_message(erreur)}")
        return chemin

    def handle(self, *args, **options):
        seuils = {}
        for dest, option, defaut, _aide in SEUILS:
            try:
                # Revérifié ici : `call_command(…, taches_jours=0)` contourne argparse.
                seuils[dest] = _entier_positif(options.get(dest, defaut))
            except argparse.ArgumentTypeError as exc:
                raise CommandError(f"{option} : {exc}") from exc

        appliquer = bool(options.get('appliquer'))

        # Avant toute action : quel mode, quelle base, quels répertoires. Les
        # variables DB_* peuvent être surchargées pour viser un autre
        # environnement, et settings.py charge des .env avec override=True :
        # l'opérateur doit voir ce qu'il touche avant que rien ne soit touché.
        # Mode et base d'abord, avant même de résoudre les répertoires (qui
        # charge l'application) : ils s'affichent quoi qu'il arrive ensuite.
        mode = "APPLICATION" if appliquer else "SIMULATION — rien ne sera écrit"
        self.stdout.write(f"Purge des données temporaires — {mode}")
        self.stdout.write("Base visée : " + " · ".join(regles.description_base(_reglages_base())))

        contexte = Contexte(
            appliquer=appliquer,
            maintenant=regles.lire_date(timezone.now()),
            epoch=time.time(),
            racines=self._resoudre_racines(),
            **seuils,
        )
        depot = Depot()

        self.stdout.write("Répertoires examinés :")
        for cle, libelle in LIBELLES_RACINES:
            chemin, erreur = contexte.racines[cle]
            self.stdout.write(f"    {libelle} : {chemin if erreur is None else f'introuvable ({_message(erreur)})'}")
        self.stdout.write(
            f"Seuils : tâches {contexte.taches_jours} j (actives {contexte.actives_jours} j) · "
            f"fichiers {contexte.fichiers_heures} h · brouillons {contexte.brouillons_jours} j · "
            f"historique {contexte.historique_jours} j · caches {contexte.cache_jours} j"
        )

        echecs_categories, candidats, supprimes, echecs_elements = [], 0, 0, 0
        for cle, libelle, executer in self._categories():
            try:
                bilan = executer(depot, contexte)
            except Exception as exc:
                logger.exception("purge_temporaires : catégorie %s en échec", cle)
                echecs_categories.append(cle)
                self.stderr.write(f"{libelle} : ÉCHEC, rien n'a été supprimé — {_message(exc)}")
                continue
            self._afficher(libelle, bilan, contexte)
            candidats += bilan.nombre
            supprimes += bilan.supprimes
            echecs_elements += len(bilan.echecs)

        en_echec = ', '.join(echecs_categories) or 'aucune'
        if contexte.appliquer:
            self.stdout.write(
                f"Bilan : {supprimes} élément(s) supprimé(s) sur {candidats} · "
                f"éléments en échec : {echecs_elements} · catégories en échec : {en_echec}."
            )
        else:
            self.stdout.write(
                f"Simulation : {candidats} élément(s) à supprimer · catégories en échec : {en_echec}. "
                f"Rien n'a été écrit ; relancer avec --appliquer pour supprimer."
            )
        if echecs_categories or echecs_elements:
            raise CommandError(
                f"{len(echecs_categories)} catégorie(s) et {echecs_elements} élément(s) en échec : voir ci-dessus."
            )

    # ------------------------------------------------------------------

    def _afficher(self, libelle, bilan, contexte):
        selection = bilan.selection
        if contexte.appliquer:
            self.stdout.write(f"{libelle} : {bilan.supprimes} supprimé(s) sur {bilan.nombre}")
        else:
            self.stdout.write(f"{libelle} : {bilan.nombre} à supprimer")
        valeurs = vars(contexte)
        details = []
        for cle, nombre in selection.comptes.items():
            if cle == 'octets':
                if nombre:
                    details.append(f"volume : {_taille(nombre)}")
                continue
            details.append(f"{LIBELLES_COMPTES.get(cle, cle).format(**valeurs)} : {nombre}")
        if details:
            self.stdout.write("    " + " · ".join(details))
        if selection.libelles:
            self.stdout.write("    échantillon : " + regles.echantillon(selection.libelles))
        for cle, noms in selection.listes.items():
            self.stdout.write(
                f"    {LIBELLES_COMPTES.get(cle, cle).format(**valeurs)} — {regles.echantillon(noms)}"
            )
        for remarque in selection.remarques:
            self.stdout.write(f"    {remarque}")
        for element, message in bilan.echecs[:regles.TAILLE_ECHANTILLON]:
            self.stderr.write(f"    échec : {element} — {message}")
        if len(bilan.echecs) > regles.TAILLE_ECHANTILLON:
            self.stderr.write(f"    … et {len(bilan.echecs) - regles.TAILLE_ECHANTILLON} autre(s) échec(s)")

    # ── Base ───────────────────────────────────────────────────────────

    def _taches(self, depot, contexte):
        table = regles.TABLE_TACHES
        with _transaction(contexte.appliquer):
            depot.limiter_attente_verrous()
            presentes = depot.colonnes(table)
            if not presentes:
                return _absente(table)
            _exiger(presentes, {'id', 'status'}, table)
            lignes = depot.lire(
                table, ('id', 'task_id', 'status', 'created_at', 'updated_at'), presentes,
                textes=('created_at', 'updated_at'),
            )
            bilan = Bilan(regles.selectionner_taches(lignes, contexte.maintenant, contexte.taches_jours))
            if contexte.appliquer and bilan.selection.ids:
                bilan.supprimes = depot.supprimer_ids(table, bilan.selection.ids)
            return bilan

    def _fichiers(self, depot, contexte):
        table = regles.TABLE_FICHIERS
        with _transaction(contexte.appliquer):
            depot.limiter_attente_verrous()
            presentes = depot.colonnes(table)
            if not presentes:
                return _absente(table)
            _exiger(presentes, {'id', 'created_at'}, table)
            lignes = depot.lire_fichiers_temporaires(presentes)
            bilan = Bilan(regles.selectionner_fichiers_temporaires(
                lignes, contexte.maintenant, contexte.fichiers_heures,
            ))
            if contexte.appliquer and bilan.selection.ids:
                bilan.supprimes = depot.supprimer_ids(table, bilan.selection.ids)
            return bilan

    def _brouillons_bat(self, depot, contexte):
        registre_table = regles.TABLE_REGISTRE_BAT
        with _transaction(False):  # lecture seule ; chaque brouillon aura sa transaction
            depot.limiter_attente_verrous()
            tables = depot.tables_prefixees(regles.PREFIXE_BAT)
            presentes = depot.colonnes(registre_table)
            registre = []
            if presentes:
                _exiger(presentes, {'id', 'basename'}, registre_table)
                for ligne in depot.lire(
                    registre_table, ('id', 'basename', 'type', 'created_at'), presentes, textes=('created_at',),
                ):
                    registre.append({
                        'id': ligne['id'], 'table': ligne['basename'],
                        'type': ligne['type'], 'created_at': ligne['created_at'],
                    })
            selection = regles.selectionner_brouillons(
                registre, tables, contexte.maintenant, contexte.brouillons_jours,
                regles.MOTIF_TABLE_BAT, type_attendu=regles.TYPE_IMPORT_BAT,
            )
            if not presentes:
                selection.remarquer(f"registre {registre_table} absent")
        return self._effacer_brouillons(depot, contexte, selection, registre_table, regles.MOTIF_TABLE_BAT)

    def _brouillons_rp(self, depot, contexte):
        registre_table = regles.TABLE_REGISTRE_RP
        with _transaction(False):
            depot.limiter_attente_verrous()
            tables = depot.tables_prefixees(regles.PREFIXE_RP)
            presentes = depot.colonnes(registre_table)
            registre = []
            if presentes:
                _exiger(presentes, {'id'}, registre_table)
                if not presentes & {'session_id', 'temp_table'}:
                    raise RuntimeError(f"colonnes absentes de {registre_table} : session_id et temp_table")
                for ligne in depot.lire(
                    registre_table, ('id', 'session_id', 'temp_table', 'created_at'), presentes,
                    textes=('created_at',),
                ):
                    registre.append({
                        'id': ligne['id'],
                        'table': regles.nom_table_rp(ligne['session_id'], ligne['temp_table']),
                        'created_at': ligne['created_at'],
                    })
            selection = regles.selectionner_brouillons(
                registre, tables, contexte.maintenant, contexte.brouillons_jours, regles.MOTIF_TABLE_RP,
            )
            if not presentes:
                selection.remarquer(f"registre {registre_table} absent")
        return self._effacer_brouillons(depot, contexte, selection, registre_table, regles.MOTIF_TABLE_RP)

    def _effacer_brouillons(self, depot, contexte, selection, registre_table, motif):
        """Une transaction par brouillon : DROP puis ligne(s) de registre, ensemble.

        Une seule transaction pour tous tiendrait un verrou exclusif par table
        jusqu'au commit, et des centaines de DROP y dépasseraient
        `max_locks_per_transaction`.
        """
        bilan = Bilan(selection)
        if not contexte.appliquer:
            return bilan
        for brouillon in selection.ids:
            try:
                with transaction.atomic():
                    depot.limiter_attente_verrous()
                    depot.supprimer_table_brouillon(brouillon.table, motif)
                    depot.supprimer_ids(registre_table, list(brouillon.registre_ids))
            except Exception as exc:
                bilan.echecs.append((brouillon.table, _message(exc)))
            else:
                bilan.supprimes += 1
        return bilan

    def _historique_jobs(self, depot, contexte):
        return self._historique(
            depot, contexte, 'jobs', 'tb_job',
            cle=lambda l: (l['study_id'], l['kind']),
            libelle=lambda l: f"{l['id']} (étude {l['study_id']}, {l['kind']})",
        )

    def _historique_parc(self, depot, contexte):
        return self._historique(
            depot, contexte, 'parc', 'tb_parc_run',
            cle=lambda l: l['group_id'],
            libelle=lambda l: f"{l['id']} (groupe {l['group_id']})",
        )

    def _historique(self, depot, contexte, genre, table, cle, libelle):
        with _transaction(contexte.appliquer):
            depot.limiter_attente_verrous()
            if not depot.historique_present(genre):
                return _absente(table)
            lignes = depot.lire_historique(genre)
            bilan = Bilan(regles.selectionner_historique(
                lignes, contexte.maintenant, contexte.historique_jours, cle, libelle,
            ))
            if contexte.appliquer and bilan.selection.ids:
                bilan.supprimes = depot.supprimer_historique(genre, bilan.selection.ids)
            return bilan

    def _accuses_cartes(self, depot, contexte):
        table = regles.TABLE_ACCUSES
        registre_table = regles.TABLE_REGISTRE_CARTES
        with _transaction(contexte.appliquer):
            depot.limiter_attente_verrous()
            presentes = depot.colonnes(table)
            if not presentes:
                return _absente(table)
            _exiger(presentes, {'id', 'import_id', 'table_name'}, table)
            accuses = depot.lire(table, ('id', 'import_id', 'table_name'), presentes)
            registre_present = 'name_table' in depot.colonnes(registre_table)
            lignes_registre = depot.compter_lignes(registre_table) if registre_present else 0
            tables_registre = (
                depot.valeurs_distinctes(registre_table, 'name_table') if registre_present else set()
            )
            tables_existantes = set(depot.tables_prefixees(regles.PREFIXE_TABLE_CARTE))
            selection = regles.selectionner_accuses(
                accuses, registre_present, lignes_registre, tables_registre, tables_existantes,
            )
            if selection.comptes.get('carte_existante'):
                selection.remarquer(
                    "la table n'a pas de date : un import non finalisé ne se distingue pas d'un "
                    "import en cours, ses accusés et ses features restent"
                )
            bilan = Bilan(selection)
            if contexte.appliquer and selection.ids:
                bilan.supprimes = depot.supprimer_ids(table, selection.ids)
            return bilan

    # ── Disque ─────────────────────────────────────────────────────────

    def _cache_ortho(self, depot, contexte):
        return self._disque_plat(contexte, self._racine(contexte, 'cache_ortho'), regles.MOTIFS_ORTHO)

    def _fragments(self, depot, contexte):
        return self._disque_plat(contexte, self._racine(contexte, 'fragments'), regles.MOTIFS_FRAGMENTS)

    def _disque_plat(self, contexte, racine, motifs):
        limite = regles.limite_epoch(contexte.epoch, contexte.cache_jours)
        selection = regles.inventorier_fichiers(racine, motifs, limite)
        selection.remarquer(f"répertoire : {racine}")
        bilan = Bilan(selection)
        if contexte.appliquer and selection.ids:
            resultat = regles.supprimer_fichiers(racine, selection.ids, motifs, limite)
            bilan.supprimes = resultat.supprimes
            bilan.echecs = list(resultat.echecs)
            if resultat.rajeunis:
                selection.remarquer(f"{len(resultat.rajeunis)} fichier(s) modifié(s) depuis l'inventaire : laissé(s)")
        return bilan

    def _rapports(self, depot, contexte):
        racine = self._racine(contexte, 'rapports')
        limite = regles.limite_epoch(contexte.epoch, contexte.cache_jours)
        selection = regles.inventorier_rapports(racine, limite)
        selection.remarquer(f"répertoire : {racine}")
        bilan = Bilan(selection)
        if contexte.appliquer and selection.ids:
            resultat = regles.supprimer_rapports(racine, selection.ids, limite)
            bilan.supprimes = resultat.supprimes
            bilan.echecs = list(resultat.echecs)
            if resultat.rajeunis:
                selection.remarquer(f"{len(resultat.rajeunis)} dossier(s) modifié(s) depuis l'inventaire : laissé(s)")
        return bilan
