"""Lire ce que les deux modules ont produit. **Aucune écriture.**

*** CE FICHIER N'A JAMAIS ÉTÉ EXÉCUTÉ. *** Il demande Django et une base, qui
ne sont pas réunis sur le poste où il a été écrit (cf. § 13 de
`to_dotransversalite.md`). Sa logique de décision vit dans les modules purs,
eux testés ; ce qui reste ici est de la lecture, à relire avant le premier
appel. Même convention, et mêmes raisons, que les `test_*_integration.py` du
module thermique.

Seul module de la transversalité qui touche la base, avec `projection`. Tout ce
qu'il sait faire est lire, et rendre les structures des modules purs —
`perimetres.Ligne`, `perimetres.Resultat`, `sondes.Sonde`, `sondes.LigneDH`.
C'est délibéré : la décision de quoi écrire et où appartient aux modules purs,
qui sont testés, et ce qui n'est pas testable ici doit rester le plus mince
possible.

**Un résultat à la fois.** `ThermalResult.triangle_flux` porte le maillage
complet : jusqu'à 200 000 triangles et leurs sommets, soit plusieurs mégaoctets
par étude. Les charger tous pour un parc de quatre-vingts bâtiments remplirait
la mémoire du serveur, qui est aussi celle qui sert les pages. Les résultats
sont donc lus **étude par étude** (`resultats_thermiques` est un générateur) :
la mémoire reste bornée par le plus gros bâtiment, et non par le parc.

**Lecture du parc par `django.db.connection`.** Même raison qu'en tête de
`thermal_balance/cleanup.py` : `BDDCheck.exist()` et `BDDGet.get_columns()`
avalent leurs erreurs et répondent « n'existe pas ». Ici, ce serait le mauvais
sens — une lecture ratée ferait VIDER les colonnes de tout un groupe, la
projection écrivant `None` partout où elle ne sait rien. Une lecture qui échoue
doit donc lever, et rien ne doit être écrit.

**Les lignes potentielles sont lues.** `sites.read_rows` les écarte, et c'est
juste pour lister des bâtiments à étudier ; la projection, elle, doit les
connaître — pour leur recopier les valeurs de leur bâtiment réel (décision du
2026-10-24) et pour vider celles qui n'ont plus de bâtiment.
"""

import logging

from django.db import connection

from ..Database.BDD import mainscheme
from . import consommations as cs
from . import lecture_thermique as lt
from . import perimetres as pm
from . import sondes as sd

logger = logging.getLogger("pyabcd.transversalite")


class LectureImpossible(RuntimeError):
    """Le parc ne se lit pas : rien ne doit être écrit.

    Levée plutôt que rendue vide, parce qu'une liste vide est indiscernable
    d'un groupe sans bâtiment — et que la projection, devant un groupe sans
    bâtiment, viderait légitimement toutes ses colonnes.
    """


def prefixe_du_groupe(group_id):
    """`usergroup.tablename` : le préfixe des tables du groupe, **sans** suffixe.

    Lu par `connection` et non par `get_table_name`, qui rend déjà le préfixe
    suivi du suffixe (`…inputs`) et rend `""` sur une erreur — à quoi ce module
    ajoutait un second suffixe, de sorte qu'aucune lecture n'aurait abouti.
    """
    with connection.cursor() as curseur:
        curseur.execute(f'SELECT tablename FROM {mainscheme}."usergroup" WHERE id = %s',
                        [group_id])
        ligne = curseur.fetchone()
    if not ligne or not ligne[0]:
        raise LectureImpossible(f"Le groupe {group_id} est inconnu ou n'a pas de tables.")
    return ligne[0]


def _colonnes_de(nom_table):
    """Les colonnes d'une table du schéma, vide si elle n'existe pas. Une
    erreur de lecture lève : elle n'est pas une absence."""
    with connection.cursor() as curseur:
        curseur.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s",
            [mainscheme.lower(), nom_table.lower()],
        )
        return {ligne[0] for ligne in curseur.fetchall()}


# ── Les lignes du parc ────────────────────────────────────────────────────────

def lignes_du_groupe(group_id):
    """Les lignes d'inputs d'un groupe, réduites à ce qui situe leur section.

    Rend `(tablename, [perimetres.Ligne])`. Lève `LectureImpossible` si la
    table ou les colonnes d'identifiant manquent : mieux vaut ne rien faire que
    projeter sur un parc qu'on ne sait pas lire.
    """
    tablename = prefixe_du_groupe(group_id)
    section, batiment, site = pm.colonnes_du_triplet()
    table = f'{mainscheme}."{tablename}inputs"'

    colonnes = _colonnes_de(f"{tablename}inputs")
    if not colonnes:
        raise LectureImpossible(
            f"La table « {tablename}inputs » n'existe pas ou n'a aucune colonne."
        )
    manquantes = [c for c in (site, batiment) if c not in colonnes]
    if manquantes:
        raise LectureImpossible(
            "La table d'inputs du groupe n'a pas de colonne "
            + " ni de colonne ".join(manquantes)
            + " : ses lignes ne peuvent pas être rattachées à un bâtiment."
        )

    champ_section = section if section in colonnes else 'NULL'
    with connection.cursor() as curseur:
        curseur.execute(
            f'SELECT id, {site}, {batiment}, {champ_section} FROM {table} ORDER BY id'
        )
        lignes = [
            pm.Ligne(id=brut[0], site=pm.identifiant(brut[1]),
                     batiment=pm.identifiant(brut[2]), section=pm.identifiant(brut[3]))
            for brut in curseur.fetchall()
        ]
    return tablename, lignes


# ── Bilan thermique ──────────────────────────────────────────────────────────

def resultats_thermiques(group_id, cles=None):
    """Générateur de `(clé du bâtiment, perimetres.Resultat)`, une étude à la fois.

    `cles` : restreint aux bâtiments donnés — c'est ce qu'emploie le crochet de
    fin de calcul, qui n'a qu'une étude à projeter. Sans `cles`, tout le groupe.

    Une étude sans résultat n'est pas rendue : la projection en déduit une
    couverture à zéro, ce qui est exactement ce qu'il faut dire.
    """
    from ....models import ThermalResult, ThermalStudy  # différé : voir __init__

    etudes = ThermalStudy.objects.filter(group_id=group_id).values_list(
        'id', 'id_site', 'id_batiment')
    if cles is not None:
        voulues = set(cles)
        etudes = [e for e in etudes if (e[1], e[2]) in voulues]

    for study_id, id_site, id_batiment in etudes:
        ligne = (ThermalResult.objects.defer('series', 'params')
                 .filter(study_id=study_id)
                 .values('indicators', 'triangle_flux', 'stale', 'computed_at')
                 .first())
        if ligne is None:
            continue
        calcule_le = ligne['computed_at'].isoformat() if ligne['computed_at'] else None
        valeurs = lt.valeurs_du_resultat(
            ligne['indicators'], ligne['triangle_flux'],
            perime=bool(ligne['stale']), calcule_le=calcule_le,
        )
        ecarts = lt.bouclage_des_familles(valeurs)
        if ecarts:
            # Un bouclage rompu ne bloque pas la projection — les totaux restent
            # justes — mais il signale qu'une famille de parois a échappé à la
            # répartition, et cela doit se voir dans le journal.
            logger.warning(
                "transversalité : les familles de flux ne bouclent pas pour "
                "l'étude %s (%s / %s) : %s", study_id, id_site, id_batiment, ecarts)
        yield (id_site, id_batiment), pm.Resultat(valeurs=valeurs, perime=bool(ligne['stale']))


# ── Performance réelle ───────────────────────────────────────────────────────

def _lignes_si_table(group_id, genre):
    """Les lignes d'une table de performance réelle, en dictionnaires, ou
    `None` si elle n'existe pas.

    `None` et non `[]` : une table absente signifie « ce groupe n'a jamais
    importé de relevés », ce qui n'est pas la même chose que « la table est
    vide ». Par `connection` et non par `BDDCheck.exist()`, qui avale ses
    erreurs et répondrait « absente » à une lecture ratée (cf. l'en-tête).
    """
    nom = f"{prefixe_du_groupe(group_id)}{genre}"
    if not _colonnes_de(nom):
        return None
    with connection.cursor() as curseur:
        curseur.execute(f'SELECT * FROM {mainscheme}."{nom}"')
        noms = [colonne[0] for colonne in curseur.description]
        return [dict(zip(noms, ligne)) for ligne in curseur.fetchall()]


def qualite_du_groupe(group_id):
    """Les lignes de `{groupe}quality_results`, au format de `sondes.LigneQualite`.

    `None` si la table n'existe pas : aucune sonde n'est alors recalée, comme
    dans `rp_degree_hours._filter_by_quality`.
    """
    lignes = _lignes_si_table(group_id, 'quality_results')
    if lignes is None:
        return None
    retenues = []
    for ligne in lignes:
        try:
            retenues.append(sd.LigneQualite(
                meter_id=int(ligne['meter_id']), year=int(ligne['year']),
                check_name=str(ligne['check_name']), is_valid=ligne.get('is_valid'),
            ))
        except (KeyError, TypeError, ValueError):
            continue
    return retenues


def sondes_du_groupe(group_id):
    """Les sondes de température d'un groupe, au format de `sondes.Sonde`.

    Les compteurs d'énergie et les sondes climatiques (DJU, DJF) sont écartés
    ici : `rp_degree_hours` ne calcule des degrés-heures que sur
    `meter_type == 'temperature'`, et le périmètre doit décrire la même chose
    que le calcul.
    """
    lignes = _lignes_si_table(group_id, 'meters')
    if lignes is None:
        return None
    return [
        sd.Sonde(
            meter_id=ligne['id'],
            bat_id=ligne.get('bat_id'),
            niveau=(ligne.get('level') or '').strip(),
            exterieure=sd.est_exterieure(ligne.get('is_exterior')),
        )
        for ligne in lignes
        if ligne.get('meter_type') == 'temperature'
    ]


def degres_heures_du_groupe(group_id):
    """Les lignes de `{groupe}degree_hours_results`, au format de `sondes.LigneDH`.

    Les lignes illisibles sont écartées une à une, et comptées dans le journal :
    une valeur non numérique laissée par une version antérieure ne doit pas
    empêcher de projeter les autres.
    """
    lignes = _lignes_si_table(group_id, 'degree_hours_results')
    if lignes is None:
        return None
    retenues, ecartees = [], 0
    for ligne in lignes:
        try:
            retenues.append(sd.LigneDH(
                meter_id=int(ligne['meter_id']),
                mode=str(ligne['mode']),
                t_ref=float(ligne['t_ref']),
                year_month=str(ligne['year_month']),
                dh=float(ligne['dh']),
                computed_at=str(ligne.get('computed_at') or ''),
            ))
        except (KeyError, TypeError, ValueError):
            ecartees += 1
    if ecartees:
        logger.warning("transversalité : %s ligne(s) de degrés-heures illisibles, écartées",
                       ecartees)
    return retenues


def compteurs_du_groupe(group_id):
    """Tous les compteurs d'un groupe, au format de `consommations.Compteur` :
    leur ligne d'inputs et leur niveau. Seuls ceux qui ont des résultats
    d'analyse compteront ; le niveau dit à quel périmètre ils appartiennent."""
    lignes = _lignes_si_table(group_id, 'meters')
    if lignes is None:
        return None
    return [
        cs.Compteur(meter_id=ligne['id'], bat_id=ligne.get('bat_id'),
                    niveau=(ligne.get('level') or '').strip())
        for ligne in lignes
    ]


def analyses_du_groupe(group_id):
    """Les lignes de `{groupe}analysis_results`, au format de
    `consommations.LigneAnalyse` — toutes : le choix du modèle appliqué en
    dernier, de l'année et du périmètre appartient à `consommations`, qui est
    testé. Les lignes illisibles sont écartées une à une, et comptées."""
    lignes = _lignes_si_table(group_id, 'analysis_results')
    if lignes is None:
        return None
    retenues, ecartees = [], 0
    for ligne in lignes:
        try:
            retenues.append(cs.LigneAnalyse(
                meter_id=int(ligne['meter_id']), bat_id=int(ligne['bat_id']),
                work_year=int(ligne['work_year']), work_month=int(ligne['work_month']),
                actual_kwh=float(ligne.get('actual_kwh') or 0.0),
                theoretical_kwh=float(ligne.get('theoretical_kwh') or 0.0),
                gain_kwh=float(ligne.get('gain_kwh') or 0.0),
                computed_at=str(ligne.get('computed_at') or ''),
                model_id=ligne.get('model_id'),
            ))
        except (KeyError, TypeError, ValueError):
            ecartees += 1
    if ecartees:
        logger.warning("transversalité : %s ligne(s) d'analyse illisibles, écartées", ecartees)
    return retenues


# ── L'état actuel des colonnes réservées ─────────────────────────────────────

def etat_des_colonnes(prefixe, colonnes_reservees, ids):
    """Ce que les colonnes réservées portent aujourd'hui, pour le planificateur.

    Rend `(types, lignes)` : `{colonne: type SQL}` pour celles qui existent
    (en majuscules, comme `catalogue.TYPE_SQL`), et `{id: {colonne: valeur}}`
    pour les lignes demandées. Une colonne absente n'apparaît nulle part : le
    planificateur la crée s'il a une valeur à y mettre.
    """
    nom = f"{prefixe}inputs"
    with connection.cursor() as curseur:
        curseur.execute(
            "SELECT column_name, data_type FROM information_schema.columns "
            "WHERE table_schema = %s AND table_name = %s",
            [mainscheme.lower(), nom.lower()],
        )
        types = {colonne: type_sql.upper() for colonne, type_sql in curseur.fetchall()
                 if colonne in colonnes_reservees}
    if not types or not ids:
        return types, {}
    champs = sorted(types)
    with connection.cursor() as curseur:
        curseur.execute(
            f'SELECT id, {", ".join(champs)} FROM {mainscheme}."{nom}" WHERE id = ANY(%s)',
            [list(ids)],
        )
        lignes = {brut[0]: dict(zip(champs, brut[1:])) for brut in curseur.fetchall()}
    return types, lignes


# ── Les kinds qui consomment des colonnes réservées ──────────────────────────

def kinds_du_groupe(group_id):
    """Les kinds du groupe (`usergroup.calculation`), ou `None` pour « tous ».

    Même convention que `calculateForce` : un champ vide ou illisible veut dire
    tous les kinds.
    """
    import json

    with connection.cursor() as curseur:
        curseur.execute(f'SELECT calculation FROM {mainscheme}."usergroup" WHERE id = %s',
                        [group_id])
        ligne = curseur.fetchone()
    brut = (ligne[0] if ligne else '') or ''
    try:
        kinds = [int(x) for x in json.loads(brut)] if brut else []
    except (TypeError, ValueError):
        logger.warning("transversalité : champ `calculation` du groupe %s illisible, "
                       "tous les kinds retenus", group_id)
        kinds = []
    return kinds or None


def kinds_lisant_un_nom_reserve(colonnes_reservees):
    """Les `kind_id` dont au moins un input porte un nom réservé.

    Sert à ne recalculer que ce que la projection a pu changer : un parc de
    quatre-vingts bâtiments et treize méthodes, recalculé en entier à chaque
    étude projetée, rendrait l'application inutilisable (cf. la page d'import,
    qui recalcule bâtiment par bâtiment depuis le navigateur). Par
    `connection` : une lecture ratée doit lever, pas répondre « aucun kind ».
    """
    from ..Utils.Text import simplify

    with connection.cursor() as curseur:
        curseur.execute(f'SELECT name, kind_id FROM {mainscheme}."inputs"')
        lignes = curseur.fetchall()
    retenus = {
        int(kind_id) for nom, kind_id in lignes
        if nom and kind_id is not None and simplify(nom.strip()) in colonnes_reservees
    }
    return sorted(retenus)
