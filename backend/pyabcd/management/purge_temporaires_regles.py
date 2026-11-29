"""Règles de sélection de `manage.py purge_temporaires` — sans base ni Django.

La commande lit, ce module décide. Tout ce qui tranche « ceci part, cela
reste » est ici : seuils, lecture des dates écrites en texte, noms de tables
admis, noms de fichiers admis. C'est ce qui permet de l'éprouver sans base
(`test_purge_temporaires.py`), et de relire en un seul endroit ce qu'une
release a le droit d'effacer.

Les fonctions de disque (`inventorier_*`, `supprimer_*`) touchent le système
de fichiers, mais seulement sous la racine qu'on leur passe, sans jamais
suivre un lien symbolique : elles se testent sur un répertoire temporaire.

**Les noms recopiés ici sont ceux que le code produit**, et chacun cite sa
source. Les modules qui les définissent ne sont pas importés : la plupart
vivent sous `pyabcd.api.v1.endpoints`, dont l'`__init__` charge toute
l'application. Le test de cohérence (`test_purge_temporaires.py`) relit ces
sources et échoue si l'une d'elles change de convention.
"""
import os
import re
import stat
from dataclasses import dataclass, field
from datetime import date, datetime, time as heure, timedelta, timezone

# ── Noms produits par l'application ────────────────────────────────────────────

#: Schéma du DAO `database()` : `api/v1/Database/BDD.py` (`mainscheme`) et
#: `api/v1/Utils/temp_file_store.py` (`SCHEME`).
SCHEMA = 'pyabcd'

TABLE_TACHES = 'async_user_tasks'           # endpoints/async_dispatch/task_store.py (_TABLE)
TABLE_FICHIERS = 'temp_files'               # Utils/temp_file_store.py (TABLE)
TABLE_REGISTRE_BAT = 'currentimports'       # Utils/identifiants.py (user_import_base_name)
TABLE_REGISTRE_RP = 'rp_import_sessions'    # endpoints/real_performances/rp_import_session_store.py (SESSION_TABLE)
TABLE_ACCUSES = 'carte_import_paquet'       # endpoints/maps/map_registre.py (TABLE_RECUS)
TABLE_REGISTRE_CARTES = 'map'               # registre des cartes (database('map'))
PREFIXE_TABLE_CARTE = 'map_'                # map_add.py : f"map_{simplify(name)}"

#: Type des lignes de `currentimports` écrites par `bat_prepare_import.py`.
TYPE_IMPORT_BAT = 'bat_import'

#: `f"temp_bat_import_{session_id.replace('-', '_')}"` (bat_prepare_import.py),
#: idem `temp_rp_import_` (rp_import_prepare.py), où `session_id` vaut
#: `str(uuid.uuid4())` : 32 chiffres hexadécimaux minuscules en 8-4-4-4-12.
#: Rien d'autre n'est jamais supprimé par un DROP.
PREFIXE_BAT = 'temp_bat_import_'
PREFIXE_RP = 'temp_rp_import_'
_UUID_SOULIGNE = r'[0-9a-f]{8}_[0-9a-f]{4}_[0-9a-f]{4}_[0-9a-f]{4}_[0-9a-f]{12}'
MOTIF_TABLE_BAT = re.compile(PREFIXE_BAT + _UUID_SOULIGNE)
MOTIF_TABLE_RP = re.compile(PREFIXE_RP + _UUID_SOULIGNE)

# Fichiers (noms tels qu'écrits par le code ; tout autre nom est laissé en place).
#: `f'{key}.jpg'`, `key` = sha1 hexadécimal, et `f'{path}.{os.getpid()}.tmp'`
#: (thermal_balance/services.py, `orthophoto_bytes`).
MOTIFS_ORTHO = (
    re.compile(r'[0-9a-f]{40}\.jpg'),
    re.compile(r'[0-9a-f]{40}\.jpg\.[0-9]+\.tmp'),
)
#: `<sid>.session.json`, `<sid>_<i>.part`, `<sid>.session.json.<hex>.tmp`
#: (api/v1/documents/chunked_upload.py), `sid` = `uuid4().hex`.
MOTIFS_FRAGMENTS = (
    re.compile(r'[0-9a-f]{32}\.session\.json'),
    re.compile(r'[0-9a-f]{32}_[0-9]+\.part'),
    re.compile(r'[0-9a-f]{32}\.session\.json\.[0-9a-f]{32}\.tmp'),
)
#: `<import_id>/<uuid>.json` et `<uuid>.json.tmp` (api/v1/documents/rapport_import.py).
MOTIF_DOSSIER_RAPPORT = re.compile(r'[0-9a-f]{32}')
MOTIFS_FICHIER_RAPPORT = (
    re.compile(r'[0-9a-f]{32}\.json'),
    re.compile(r'[0-9a-f]{32}\.json\.tmp'),
)

# ── Seuils fixes ───────────────────────────────────────────────────────────────

#: Statuts de `async_user_tasks` (task_store.py, async_batch_request_task.py).
STATUTS_TACHE_TERMINAUX = frozenset({'SUCCESS', 'FAILURE'})
STATUTS_TACHE_ACTIFS = frozenset({'PENDING', 'STARTED', 'PROGRESS'})
#: Une tâche ne survit pas au processus qui l'exécute (local_executor.py) :
#: active et muette depuis deux jours, elle est morte.
JOURS_TACHE_ACTIVE_MORTE = 2

#: `ThermalJob` / `ThermalParcRun` : DONE et ERROR sont terminaux, PENDING et
#: RUNNING ne sont jamais supprimés.
STATUTS_HISTORIQUE_TERMINAUX = frozenset({'DONE', 'ERROR'})

#: Attente maximale d'un verrou par la purge : une table tenue par une requête
#: en cours fait échouer son élément, pas bloquer la release.
DELAI_ATTENTE_VERROU = '5s'

TAILLE_ECHANTILLON = 5
TAILLE_LOT = 1000


# ── Résultat d'une sélection ───────────────────────────────────────────────────

@dataclass
class Selection:
    """Ce qu'une catégorie supprimerait, et ce qu'elle laisse, compté.

    `ids` : ce que la suppression recevra ; `libelles` : ce que la sortie en
    montre, dans le même ordre. `comptes` : ce qui reste, par motif (clés
    stables, libellées par la commande). `listes` : noms montrés sans être
    supprimés. `remarques` : phrases libres (table absente, refus…).
    """
    ids: list = field(default_factory=list)
    libelles: list = field(default_factory=list)
    comptes: dict = field(default_factory=dict)
    listes: dict = field(default_factory=dict)
    remarques: list = field(default_factory=list)

    def ajouter(self, ident, libelle):
        self.ids.append(ident)
        self.libelles.append(str(libelle))

    def compter(self, cle, nombre=1):
        self.comptes[cle] = self.comptes.get(cle, 0) + nombre

    def lister(self, cle, libelle):
        """Garde un exemple de plus que l'échantillon affiché, pour savoir s'il
        faut écrire « … » : le nombre exact est dans `comptes`."""
        valeurs = self.listes.setdefault(cle, [])
        if len(valeurs) <= TAILLE_ECHANTILLON and libelle not in valeurs:
            valeurs.append(libelle)

    def remarquer(self, texte):
        self.remarques.append(texte)


def echantillon(libelles, taille=TAILLE_ECHANTILLON):
    """Les premiers libellés, et « … » s'il y en a d'autres."""
    libelles = list(libelles)
    texte = ', '.join(str(l) for l in libelles[:taille])
    return texte + (', …' if len(libelles) > taille else '')


def par_lots(elements, taille=TAILLE_LOT):
    """Découpe une suite en listes d'au plus `taille` éléments."""
    elements = list(elements)
    for debut in range(0, len(elements), taille):
        yield elements[debut:debut + taille]


_SEARCH_PATH = re.compile(r'search_path\s*=\s*(\S+)')
_NON_RENSEIGNE = '(non renseigné)'


def description_base(reglages):
    """La base visée, en libellés lisibles, tirée de `connection.settings_dict`.

    **Liste blanche** : hôte, port, base, utilisateur, et le `search_path`
    extrait de `OPTIONS['options']` (`-c search_path=…`, settings.py). Rien
    d'autre n'est lu — ni `PASSWORD`, ni le reste d'`OPTIONS`, qui peut porter
    d'autres paramètres de connexion.
    """
    reglages = reglages if isinstance(reglages, dict) else {}

    def valeur(cle):
        brut = reglages.get(cle)
        return str(brut) if brut not in (None, '') else _NON_RENSEIGNE

    options = reglages.get('OPTIONS')
    brut = options.get('options') if isinstance(options, dict) else None
    trouve = _SEARCH_PATH.search(brut) if isinstance(brut, str) else None
    return [
        f"hôte {valeur('HOST')}",
        f"port {valeur('PORT')}",
        f"base {valeur('NAME')}",
        f"utilisateur {valeur('USER')}",
        f"search_path {trouve.group(1)}" if trouve else "search_path non posé (défaut du serveur)",
        f"schéma des tables temporaires {SCHEMA}",
    ]


def motif_like(prefixe):
    """Motif LIKE qui ne reconnaît que `prefixe` au sens littéral.

    `_` et `%` sont des jokers de LIKE : sans échappement, `temp_bat_import_`
    reconnaîtrait aussi `tempXbatYimport…`. La regex stricte refiltre de
    toute façon chaque nom ; ce motif ne fait que réduire la lecture.
    """
    echappe = prefixe.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
    return echappe + '%'


# ── Dates ──────────────────────────────────────────────────────────────────────

_DECALAGE_COURT = re.compile(r'[+-][0-9]{2}$')


def lire_date(valeur):
    """Un instant UTC conscient de son fuseau, ou None si `valeur` n'en est pas un.

    Accepte un `datetime` (naïf = UTC, comme `task_store._is_stale`), une
    `date`, ou un texte ISO 8601 : `isoformat()` de Python avec ou sans
    fuseau, séparateur « T » ou espace, suffixe « Z », décalage court
    « +00 » (forme que rend PostgreSQL pour un `timestamptz::text`).
    Tout le reste — vide, None, texte illisible, booléen, nombre — rend None :
    une ligne sans date lisible n'est jamais supprimée.
    """
    if valeur is None or isinstance(valeur, bool):
        return None
    if isinstance(valeur, datetime):
        moment = valeur
    elif isinstance(valeur, date):
        moment = datetime.combine(valeur, heure.min)
    elif isinstance(valeur, str):
        texte = valeur.strip()
        if not texte:
            return None
        if texte[-1] in 'Zz':
            texte = texte[:-1] + '+00:00'
        elif _DECALAGE_COURT.search(texte) and len(texte) > 10:
            texte += ':00'
        try:
            moment = datetime.fromisoformat(texte)
        except ValueError:
            return None
    else:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    try:
        return moment.astimezone(timezone.utc)
    except (OverflowError, ValueError):
        # « 0001-01-01T00:00:00+01:00 » : hors des bornes de datetime une fois en UTC.
        return None


def derniere_activite(*valeurs):
    """La plus récente des dates lisibles parmi `valeurs`, ou None."""
    dates = [d for d in (lire_date(v) for v in valeurs) if d is not None]
    return max(dates) if dates else None


# ── Base : sélections ──────────────────────────────────────────────────────────

def selectionner_taches(lignes, maintenant, jours_terminees, jours_actives=JOURS_TACHE_ACTIVE_MORTE):
    """`async_user_tasks` : terminées depuis plus de `jours_terminees`, ou
    actives sans nouvelles depuis plus de `jours_actives`.

    L'âge est celui de la dernière activité (`updated_at`, à défaut
    `created_at`). Sans date lisible, ou d'un statut inconnu, une ligne reste.
    """
    limite_terminees = maintenant - timedelta(days=jours_terminees)
    limite_actives = maintenant - timedelta(days=jours_actives)
    selection = Selection()
    for ligne in lignes:
        statut = str(ligne.get('status') or '').strip().upper()
        moment = derniere_activite(ligne.get('updated_at'), ligne.get('created_at'))
        libelle = ligne.get('task_id') or ligne.get('id')
        if moment is None:
            selection.compter('sans_date')
            selection.lister('sans_date', str(libelle))
        elif statut in STATUTS_TACHE_TERMINAUX:
            if moment < limite_terminees:
                selection.ajouter(ligne['id'], libelle)
                selection.compter('terminees')
            else:
                selection.compter('conservees')
        elif statut in STATUTS_TACHE_ACTIFS:
            if moment < limite_actives:
                selection.ajouter(ligne['id'], libelle)
                selection.compter('actives_mortes')
            else:
                selection.compter('conservees')
        else:
            selection.compter('statut_inconnu')
    return selection


def selectionner_fichiers_temporaires(lignes, maintenant, heures):
    """`temp_files` : lignes créées il y a plus de `heures` heures.

    Une tâche de fichier dure au plus une dizaine de minutes (attente de la
    file puis délai de la requête, 300 s chacun) : au-delà, la ligne est une
    fuite. Volume compté en octets (`octets`).
    """
    limite = maintenant - timedelta(hours=heures)
    selection = Selection()
    for ligne in lignes:
        moment = lire_date(ligne.get('created_at'))
        if moment is None:
            selection.compter('sans_date')
            selection.lister('sans_date', str(ligne.get('id')))
        elif moment < limite:
            nom = ligne.get('filename')
            selection.ajouter(ligne['id'], f"{ligne['id']} ({nom})" if nom else ligne['id'])
            selection.compter('octets', int(ligne.get('taille') or 0))
        else:
            selection.compter('recents')
    return selection


@dataclass(frozen=True)
class Brouillon:
    """Un brouillon d'import à effacer : sa table, et ses lignes de registre."""
    table: str
    registre_ids: tuple
    table_existe: bool


def nom_table_rp(session_id, temp_table):
    """Nom de la table d'un brouillon de relevés, ou None s'il n'est pas sûr.

    `rp_import_sessions` porte le nom (`temp_table`) et la session dont il
    dérive (`rp_import_cleanup.py`). Les deux doivent désigner une seule et
    même table conforme au motif ; sinon on ne touche à rien.
    """
    candidats = set()
    if isinstance(temp_table, str) and MOTIF_TABLE_RP.fullmatch(temp_table):
        candidats.add(temp_table)
    if isinstance(session_id, str):
        derive = PREFIXE_RP + session_id.replace('-', '_')
        if MOTIF_TABLE_RP.fullmatch(derive):
            candidats.add(derive)
    return candidats.pop() if len(candidats) == 1 else None


def selectionner_brouillons(registre, tables, maintenant, jours, motif, type_attendu=None):
    """Brouillons d'import abandonnés : une table et ses lignes de registre.

    `registre` : dicts {id, table, created_at, type?} — `table` None quand le
    nom n'est pas sûr. `tables` : noms des tables présentes dans le schéma.

    Un brouillon part quand **toutes** ses lignes de registre sont datées et
    plus vieilles que `jours`. Une ligne sans date le protège. Une table sans
    aucune ligne de registre est listée, jamais supprimée : rien ne date une
    table PostgreSQL de façon fiable.
    """
    limite = maintenant - timedelta(days=jours)
    selection = Selection()
    tables_conformes = {t for t in tables if isinstance(t, str) and motif.fullmatch(t)}
    par_table = {}
    # Une table que cite aussi une ligne d'un autre type n'est pas à nous seuls.
    proteges = set()
    for ligne in registre:
        nom = ligne.get('table')
        nom_conforme = isinstance(nom, str) and bool(motif.fullmatch(nom))
        if type_attendu is not None and ligne.get('type') not in (None, type_attendu):
            selection.compter('autre_type')
            if nom_conforme:
                proteges.add(nom)
            continue
        if not nom_conforme:
            selection.compter('nom_inattendu')
            selection.lister('nom_inattendu', f"ligne {ligne.get('id')} ({nom!r})")
            continue
        par_table.setdefault(nom, []).append(ligne)

    for nom in sorted(par_table):
        lignes = par_table[nom]
        if nom in proteges:
            selection.compter('proteges')
            continue
        dates = [lire_date(l.get('created_at')) for l in lignes]
        if any(d is None for d in dates):
            selection.compter('sans_date')
            selection.lister('sans_date', nom)
        elif max(dates) >= limite:
            selection.compter('recents')
        else:
            existe = nom in tables_conformes
            ids = tuple(sorted(l['id'] for l in lignes))
            selection.ajouter(Brouillon(nom, ids, existe), nom if existe else f"{nom} (table déjà absente)")

    for nom in sorted(tables_conformes - set(par_table) - proteges):
        selection.compter('orphelines')
        selection.lister('orphelines', nom)
    return selection


def selectionner_historique(lignes, maintenant, jours, cle, libelle):
    """`tb_job` / `tb_parc_run` terminés depuis plus de `jours`.

    Le plus récent de chaque série (`cle(ligne)`, par `created_at` puis `id`)
    est toujours gardé, quel que soit son âge : c'est lui que les pages
    relisent (`tb_*_get.py`). PENDING et RUNNING ne partent jamais. L'âge est
    celui de la dernière activité.
    """
    limite = maintenant - timedelta(days=jours)
    plancher = datetime.min.replace(tzinfo=timezone.utc)
    plus_recent = {}
    for ligne in lignes:
        rang = (lire_date(ligne.get('created_at')) or plancher, ligne['id'])
        serie = cle(ligne)
        if serie not in plus_recent or rang > plus_recent[serie]:
            plus_recent[serie] = rang
    gardes = {rang[1] for rang in plus_recent.values()}

    selection = Selection()
    for ligne in sorted(lignes, key=lambda l: l['id']):
        if ligne['id'] in gardes:
            selection.compter('plus_recent_garde')
            continue
        statut = str(ligne.get('status') or '').strip().upper()
        if statut not in STATUTS_HISTORIQUE_TERMINAUX:
            selection.compter('actifs')
            continue
        moment = derniere_activite(ligne.get('updated_at'), ligne.get('created_at'))
        if moment is None:
            selection.compter('sans_date')
        elif moment < limite:
            selection.ajouter(ligne['id'], libelle(ligne))
        else:
            selection.compter('recents')
    return selection


def selectionner_accuses(accuses, registre_present, lignes_registre, tables_du_registre, tables_existantes):
    """`carte_import_paquet` : seuls partent les accusés d'une carte disparue.

    La table n'a pas de date : un import non finalisé ne se distingue pas
    d'un import en cours, et ses accusés restent. Une carte supprimée
    (`map_delete.py`, ou l'annulation d'un premier import) ne laisse ni ligne
    de registre ni table de features : ses accusés ne servent plus à rien.

    Refus de rien supprimer quand le registre est absent ou vide : ce serait
    déclarer orphelins tous les accusés sur la foi d'une lecture peut-être
    ratée (même prudence que `thermal_balance/cleanup.purge_orphans`).
    """
    selection = Selection()
    if not registre_present or not lignes_registre:
        if accuses:
            selection.compter('non_controles', len(accuses))
            selection.remarquer(
                "registre des cartes absent ou vide : aucun accusé n'est supprimé"
            )
        return selection
    for accuse in accuses:
        table = accuse.get('table_name')
        if not isinstance(table, str) or not table.startswith(PREFIXE_TABLE_CARTE):
            # Rien ne dit à quelle carte il se rapporte : on ne conclut pas.
            selection.compter('nom_inattendu')
        elif table in tables_du_registre:
            selection.compter('carte_existante')
            selection.lister('carte_existante', str(accuse.get('import_id')))
        elif table in tables_existantes:
            selection.compter('table_sans_registre')
        else:
            selection.ajouter(accuse['id'], f"{accuse.get('import_id')} → {table}")
    return selection


# ── Disque ─────────────────────────────────────────────────────────────────────

class RacineRefusee(Exception):
    """La racine n'est pas un répertoire ordinaire : rien n'est lu ni supprimé."""


def limite_epoch(maintenant_epoch, jours):
    return maintenant_epoch - jours * 86400


def verifier_racine(racine):
    """Rend `racine` si c'est un répertoire réel, None si elle n'existe pas.

    Lève `RacineRefusee` pour un chemin relatif, un lien symbolique ou autre
    chose qu'un répertoire : on ne suit jamais un lien, pas même la racine.
    """
    if not isinstance(racine, str) or not racine or not os.path.isabs(racine):
        raise RacineRefusee(f"racine non absolue : {racine!r}")
    if not os.path.lexists(racine):
        return None
    if os.path.islink(racine):
        raise RacineRefusee(f"{racine} est un lien symbolique")
    if not stat.S_ISDIR(os.lstat(racine).st_mode):
        raise RacineRefusee(f"{racine} n'est pas un répertoire")
    return racine


def _nom_admis(nom, motifs):
    return (
        isinstance(nom, str)
        and os.sep not in nom
        and not (os.altsep and os.altsep in nom)
        and nom not in ('.', '..')
        and any(m.fullmatch(nom) for m in motifs)
    )


def inventorier_fichiers(racine, motifs, limite):
    """Fichiers ordinaires de `racine` (un seul niveau) dont le nom est admis
    et la date de modification antérieure à `limite` (secondes epoch).

    Les liens, sous-répertoires et noms inattendus sont comptés et laissés.
    """
    selection = Selection()
    chemin = verifier_racine(racine)
    if chemin is None:
        selection.remarquer(f"{racine} absent")
        return selection
    with os.scandir(chemin) as entrees:
        for entree in sorted(entrees, key=lambda e: e.name):
            if entree.is_symlink():
                selection.compter('liens')
                selection.lister('liens', entree.name)
            elif not entree.is_file(follow_symlinks=False):
                selection.compter('autres')
                selection.lister('autres', entree.name)
            elif not _nom_admis(entree.name, motifs):
                selection.compter('inconnus')
                selection.lister('inconnus', entree.name)
            else:
                info = entree.stat(follow_symlinks=False)
                if info.st_mtime < limite:
                    selection.ajouter(entree.name, entree.name)
                    selection.compter('octets', info.st_size)
                else:
                    selection.compter('recents')
    return selection


@dataclass
class ResultatDisque:
    supprimes: int = 0
    echecs: list = field(default_factory=list)      # (nom, message)
    rajeunis: list = field(default_factory=list)    # modifiés depuis l'inventaire : laissés


def supprimer_fichiers(racine, noms, motifs, limite):
    """Supprime les fichiers `noms` de `racine`, en revérifiant chacun.

    Juste avant `unlink` : le nom est admis, l'entrée est un fichier
    ordinaire (`lstat`, jamais suivi) et toujours plus vieille que `limite`
    — un fichier réécrit depuis l'inventaire est laissé. `os.unlink` ne suit
    pas les liens : au pire, il retirerait le lien lui-même.
    """
    resultat = ResultatDisque()
    chemin_racine = verifier_racine(racine)
    if chemin_racine is None:
        return resultat
    for nom in noms:
        if not _nom_admis(nom, motifs):
            resultat.echecs.append((nom, "nom refusé"))
            continue
        chemin = os.path.join(chemin_racine, nom)
        try:
            info = os.lstat(chemin)
            if not stat.S_ISREG(info.st_mode):
                resultat.echecs.append((nom, "n'est plus un fichier ordinaire"))
                continue
            if info.st_mtime >= limite:
                resultat.rajeunis.append(nom)
                continue
            os.unlink(chemin)
            resultat.supprimes += 1
        except FileNotFoundError:
            continue
        except OSError as exc:
            resultat.echecs.append((nom, str(exc)))
    return resultat


def _contenu_rapport(chemin_dossier):
    """(fichiers [(nom, mtime)], anomalies [noms]) d'un dossier d'import."""
    fichiers, anomalies = [], []
    with os.scandir(chemin_dossier) as entrees:
        for entree in entrees:
            if (
                entree.is_symlink()
                or not entree.is_file(follow_symlinks=False)
                or not _nom_admis(entree.name, MOTIFS_FICHIER_RAPPORT)
            ):
                anomalies.append(entree.name)
            else:
                fichiers.append((entree.name, entree.stat(follow_symlinks=False).st_mtime))
    return sorted(fichiers), sorted(anomalies)


def _dossier_rapport_reel(chemin_racine, nom):
    """Chemin du dossier `nom` s'il est un vrai répertoire directement sous la racine.

    `lstat` ne suit pas les liens : un lien vers un répertoire rend S_IFLNK,
    pas S_IFDIR, et il est refusé. `nom` ne contient aucun séparateur
    (`_nom_admis`) : le chemin ne peut pas sortir de la racine.
    """
    if not _nom_admis(nom, (MOTIF_DOSSIER_RAPPORT,)):
        return None
    chemin = os.path.join(chemin_racine, nom)
    try:
        if not stat.S_ISDIR(os.lstat(chemin).st_mode):
            return None
    except FileNotFoundError:
        return None
    return chemin


def inventorier_rapports(racine, limite):
    """Dossiers `<import_id>/` dont le dossier et tous les fichiers sont
    antérieurs à `limite`. Un dossier au contenu inattendu (sous-dossier,
    lien, autre nom) est laissé en entier.
    """
    selection = Selection()
    chemin = verifier_racine(racine)
    if chemin is None:
        selection.remarquer(f"{racine} absent")
        return selection
    with os.scandir(chemin) as entrees:
        for entree in sorted(entrees, key=lambda e: e.name):
            if entree.is_symlink():
                selection.compter('liens')
                selection.lister('liens', entree.name)
                continue
            dossier = _dossier_rapport_reel(chemin, entree.name)
            if dossier is None:
                selection.compter('inconnus')
                selection.lister('inconnus', entree.name)
                continue
            fichiers, anomalies = _contenu_rapport(dossier)
            if anomalies:
                selection.compter('dossiers_atypiques')
                selection.lister('dossiers_atypiques', entree.name)
                continue
            plus_recent = max([entree.stat(follow_symlinks=False).st_mtime] + [m for _, m in fichiers])
            if plus_recent < limite:
                selection.ajouter(entree.name, f"{entree.name} ({len(fichiers)} fichier(s))")
            else:
                selection.compter('recents')
    return selection


def supprimer_rapports(racine, dossiers, limite):
    """Supprime chaque dossier d'import de `dossiers`, contenu revérifié.

    Contenu relu juste avant : un dossier devenu atypique ou rajeuni est
    laissé. `os.rmdir` échoue si un fichier est apparu entre-temps : l'échec
    est rapporté, rien d'autre n'est tenté.
    """
    resultat = ResultatDisque()
    chemin_racine = verifier_racine(racine)
    if chemin_racine is None:
        return resultat
    for nom in dossiers:
        dossier = _dossier_rapport_reel(chemin_racine, nom)
        if dossier is None:
            resultat.echecs.append((nom, "n'est plus un dossier d'import"))
            continue
        try:
            fichiers, anomalies = _contenu_rapport(dossier)
            if anomalies:
                resultat.echecs.append((nom, f"contenu inattendu : {echantillon(anomalies)}"))
                continue
            plus_recent = max([os.lstat(dossier).st_mtime] + [m for _, m in fichiers])
            if plus_recent >= limite:
                resultat.rajeunis.append(nom)
                continue
            for fichier, _mtime in fichiers:
                os.unlink(os.path.join(dossier, fichier))
            os.rmdir(dossier)
            resultat.supprimes += 1
        except OSError as exc:
            resultat.echecs.append((nom, str(exc)))
    return resultat
