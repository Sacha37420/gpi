"""Écrire dans le parc ce que les deux modules ont produit.

Un **planificateur pur** et un **exécutant mince**, dans cet ordre
d'importance. Le planificateur reçoit l'état actuel des colonnes réservées et
les valeurs voulues, et rend tout ce qu'il faut faire : colonnes à créer, et
leur type ; cellules à écrire ; provenance de chacune ; et ce qui sera écrasé
qui ne venait pas d'une projection. Il est testé. L'exécutant lit, appelle le
planificateur, puis applique le plan sans rien décider : c'est la seule partie
qui touche la base, et elle n'a **jamais été exécutée** (aucune base n'est
accessible là où ce code a été écrit — voir `extraction`).

**La projection prime sur ses colonnes.** Un nom réservé n'est jamais saisi :
une valeur trouvée sur une colonne réservée qui ne vient pas d'une projection
(saisie avant que les portes soient fermées, import de parc) est écrasée —
mais **dite** (`Plan.ecrasements`), pas effacée en silence. C'est l'inverse de
la doctrine de `enrichment.writeguard`, qui protège les saisies humaines, et
c'est pourquoi la projection ne passe pas par `WriteGuard.ecrire_lot` : la
porte refuse d'écrire une valeur vide, alors que vider est la moitié du travail
d'une projection, et elle refuse d'écraser une origine inconnue.

**Idempotente.** Seules les cellules qui changent sont écrites : rejouer une
projection sur un parc inchangé rend un plan vide, et ne déclenche aucun
recalcul.

**Les colonnes naissent à la demande** (§ 7.2 du cadrage, risque R6) : une
colonne absente n'est créée que si une ligne au moins a une valeur à y mettre —
et les colonnes de structure, toujours remplies, seulement avec une colonne de
données.
Vider une colonne qui n'existe pas n'a pas de sens, et créer les 126 d'un coup
élargirait tous les parcs pour rien.

**Chaque valeur est typée par le catalogue** avant d'être écrite.
`BDD_set.update_row` change le type d'une colonne existante selon le type
Python de la valeur (un `float` sur BIGINT la promeut en DOUBLE PRECISION) :
le type de la colonne doit donc être décidé ici, pas découvert là-bas.
"""

import logging
import math
from dataclasses import dataclass, field

from ..enrichment import provenance as prov
from . import catalogue as cat
from . import consommations as cs
from . import perimetres as pm
from . import sondes as sd

logger = logging.getLogger("pyabcd.transversalite")

ORIGINE_PAR_SOURCE = {
    cat.SOURCE_BT: prov.ORIGINE_BILAN_THERMIQUE,
    cat.SOURCE_PR: prov.ORIGINE_PERFORMANCE_REELLE,
}

ORIGINES_PROJETEES = frozenset(ORIGINE_PAR_SOURCE.values())

#: Colonnes que `perimetres` remplit sur toute ligne rangée, qu'un module ait
#: produit quelque chose ou non. Elles ne font pas naître de colonnes à elles
#: seules : un groupe sans étude ni mesure ne doit pas recevoir huit colonnes
#: de structure qui ne décrivent rien.
CLES_DE_STRUCTURE = frozenset({
    'sections_batiment', 'ligne_porteuse_batiment', 'ligne_porteuse_site',
    'batiments_calcules', 'batiments_attendus',
    'site__batiments_calcules', 'site__batiments_attendus',
})


# ── Assembler les deux modules ────────────────────────────────────────────────

def assembler(groupement, thermiques, pr_par_batiment, pr_par_site):
    """Les `Resultat` que `perimetres.valeurs_par_ligne` attend, depuis les deux
    sources. Rend `(resultats, resultats_site)`.

    `thermiques` : `{clé du bâtiment: Resultat}` lus par l'extraction.
    `pr_par_batiment`, `pr_par_site` : ce que rend
    `sondes.valeurs_de_performance`. Un bâtiment qui n'a que des mesures reçoit
    un `Resultat` marqué `bilan_thermique=False` : il n'est pas « calculé ».
    """
    resultats = {}
    for cle in groupement.batiments:
        thermique = thermiques.get(cle)
        mesures = pr_par_batiment.get(cle) or {}
        if thermique is None and not mesures:
            continue
        if thermique is None:
            resultats[cle] = pm.Resultat(valeurs=dict(mesures), bilan_thermique=False)
        else:
            resultats[cle] = pm.Resultat(valeurs={**thermique.valeurs, **mesures},
                                         perime=thermique.perime)
    resultats_site = {site: pm.Resultat(valeurs=dict(valeurs))
                      for site, valeurs in pr_par_site.items() if valeurs}
    return resultats, resultats_site


def fusionner(*par_perimetre):
    """`{périmètre: {clé: valeur}}` de plusieurs sources, réunis. Leurs clés de
    catalogue sont disjointes (degrés-heures, consommations)."""
    sortie = {}
    for source in par_perimetre:
        for perimetre, valeurs in source.items():
            sortie.setdefault(perimetre, {}).update(valeurs)
    return sortie


def restreindre(valeurs_par_ligne, groupement, sites=None):
    """Les lignes des sites donnés seulement, ou toutes si `sites` est `None`.

    Un site, et non un bâtiment, est la plus petite portée : les colonnes de
    site d'un bâtiment dépendent de tous ses voisins. Les lignes potentielles
    suivent leur bâtiment réel ; les lignes sans clé et les orphelines ne
    relèvent d'aucun site et ne sont écrites que par une projection complète.
    """
    if sites is None:
        return dict(valeurs_par_ligne)
    voulus = set(sites)
    ids = set()
    for site in voulus:
        for cle in groupement.sites.get(site, ()):
            ids.update(ligne.id for ligne in groupement.batiments[cle])
            ids.update(ligne.id for ligne in groupement.potentielles.get(cle, ()))
    return {id_: valeurs for id_, valeurs in valeurs_par_ligne.items() if id_ in ids}


# ── Le typage ─────────────────────────────────────────────────────────────────

def canonique(entree, valeur):
    """La valeur telle qu'elle doit être écrite, typée par le catalogue ; `None`
    pour une valeur absente ou vide. Lève `perimetres.ProjectionImpossible` si
    elle ne se convertit pas — c'est alors un défaut du module qui l'a produite.
    """
    if valeur is None or (isinstance(valeur, str) and not valeur.strip()):
        return None
    try:
        if entree.type_input == 'float':
            nombre = float(valeur)
            return nombre if math.isfinite(nombre) else None
        if entree.type_input == 'int':
            return int(round(float(valeur)))
    except (TypeError, ValueError) as exc:
        raise pm.ProjectionImpossible(
            f"« {entree.nom} » attend un {entree.type_input}, reçu {valeur!r}.") from exc
    return str(valeur).strip()


def _lue(entree, valeur):
    """Une valeur lue en base, ramenée à la forme de `canonique` quand c'est
    possible — une colonne née TEXT porte « 12.5 » là où on écrirait 12.5."""
    try:
        return canonique(entree, valeur)
    except pm.ProjectionImpossible:
        return str(valeur).strip()


def egales(entree, actuelle, voulue):
    """Deux valeurs décrivent-elles la même chose pour cette colonne ?"""
    a, b = _lue(entree, actuelle), canonique(entree, voulue)
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-12)
    return a == b


# ── Le plan ───────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Plan:
    """Tout ce qu'une projection fera, décidé avant qu'elle touche la base.

    `colonnes_a_creer` : `((colonne, type SQL), ...)`. `mises_a_jour` :
    `{id: {colonne: valeur}}`, cellules qui changent seulement.
    `provenances` : `{id: {colonne: entrée}}`, une par cellule écrite, vidage
    compris — une colonne projetée garde ainsi une origine connue même vide.
    `ecrasements` : `((id, colonne, valeur actuelle, origine), ...)` pour les
    valeurs qui ne venaient pas d'une projection. `types_divergents` :
    `((colonne, type actuel, type du catalogue), ...)` — signalés, jamais
    corrigés ici : un `ALTER` sur une colonne lue par trois moteurs ne se décide
    pas en passant.
    """

    colonnes_a_creer: tuple = ()
    mises_a_jour: dict = field(default_factory=dict)
    provenances: dict = field(default_factory=dict)
    ecrasements: tuple = ()
    types_divergents: tuple = ()

    @property
    def vide(self):
        return not self.colonnes_a_creer and not self.mises_a_jour

    def resume(self):
        return {
            'colonnes_creees': [colonne for colonne, _type in self.colonnes_a_creer],
            'lignes_ecrites': len(self.mises_a_jour),
            'valeurs_ecrites': sum(len(maj) for maj in self.mises_a_jour.values()),
            'ecrasements': len(self.ecrasements),
            'types_divergents': [list(t) for t in self.types_divergents],
        }


def _provenance_par_defaut(entree):
    return prov.entree(ORIGINE_PAR_SOURCE[entree.source], voie=prov.VOIE_PROJECTION,
                       libelle_source=entree.cle)


def plan_d_ecriture(colonnes_existantes, valeurs_par_ligne, lignes_actuelles=None,
                    provenances=None, catalogue=None, provenance_de=None):
    """Le plan d'une projection. **Pur.**

    `colonnes_existantes` : `{colonne: type SQL}` des colonnes réservées déjà
    présentes. `valeurs_par_ligne` : ce que rend
    `perimetres.valeurs_par_ligne` (éventuellement restreint).
    `lignes_actuelles` : `{id: {colonne: valeur}}` lu en base.
    `provenances` : `{id: {colonne: entrée}}` (`provenance.lire`).
    `provenance_de` : `entree -> dict`, pour figer la date dans les tests.
    """
    par_colonne = cat.par_colonne(catalogue)
    lignes_actuelles = lignes_actuelles or {}
    provenances = provenances or {}
    provenance_de = provenance_de or _provenance_par_defaut

    voulues = {
        id_: {colonne: canonique(par_colonne[colonne], valeur)
              for colonne, valeur in valeurs.items() if colonne in par_colonne}
        for id_, valeurs in valeurs_par_ligne.items()
    }

    a_creer = sorted(
        colonne for colonne in par_colonne
        if colonne not in colonnes_existantes
        and any(valeurs.get(colonne) is not None for valeurs in voulues.values())
    )
    # La structure ne naît qu'avec des données : il faut qu'une colonne de
    # données existe déjà ou soit créée par ce plan.
    def de_donnees(colonne):
        return colonne in par_colonne and par_colonne[colonne].cle not in CLES_DE_STRUCTURE
    if not any(de_donnees(c) for c in a_creer) and not any(de_donnees(c) for c in colonnes_existantes):
        a_creer = []
    presentes = set(colonnes_existantes) | set(a_creer)

    types_divergents = tuple(
        (colonne, type_actuel, par_colonne[colonne].type_sql)
        for colonne, type_actuel in sorted(colonnes_existantes.items())
        if colonne in par_colonne and type_actuel.upper() != par_colonne[colonne].type_sql
    )

    mises_a_jour, provenances_a_ecrire, ecrasements = {}, {}, []
    for id_, valeurs in sorted(voulues.items()):
        actuelle_ligne = lignes_actuelles.get(id_) or {}
        for colonne, valeur in valeurs.items():
            if colonne not in presentes:
                continue
            entree = par_colonne[colonne]
            actuelle = actuelle_ligne.get(colonne)
            if egales(entree, actuelle, valeur):
                continue
            mises_a_jour.setdefault(id_, {})[colonne] = valeur
            provenances_a_ecrire.setdefault(id_, {})[colonne] = provenance_de(entree)
            origine = prov.origine(provenances.get(id_), colonne)
            if _lue(entree, actuelle) is not None and origine not in ORIGINES_PROJETEES:
                ecrasements.append((id_, colonne, actuelle, origine))

    return Plan(
        colonnes_a_creer=tuple((colonne, par_colonne[colonne].type_sql) for colonne in a_creer),
        mises_a_jour=mises_a_jour,
        provenances=provenances_a_ecrire,
        ecrasements=tuple(ecrasements),
        types_divergents=types_divergents,
    )


def kinds_a_recalculer(kinds_reserves, kinds_du_groupe):
    """Les kinds à recalculer : ceux qui lisent un nom réservé **et** que le
    groupe emploie (`None` : tous). `calculateForce` calcule le kind qu'on lui
    nomme, que le groupe l'emploie ou non — d'où ce croisement."""
    if kinds_du_groupe is None:
        return sorted(kinds_reserves)
    return sorted(set(kinds_reserves) & set(kinds_du_groupe))


# ── L'exécutant ── JAMAIS EXÉCUTÉ (aucune base accessible) ───────────────────

def appliquer(prefixe, plan):
    """Applique un plan, sans rien décider. Colonnes d'abord, avec le type du
    catalogue — `update_row` en inventerait un d'après la valeur —, puis une
    ligne à la fois par `update_row` (le chemin de `enrichment.writeguard` ;
    pas `upsert_multiple_rows`, qui créerait les lignes manquantes), puis la
    provenance."""
    from ..Database.BDD import database

    table = database(f"{prefixe}inputs")
    for colonne, type_sql in plan.colonnes_a_creer:
        table.add_column(colonne, type_sql)
    for id_, maj in plan.mises_a_jour.items():
        table.update_row(id_, maj)
    prov.ecrire(prefixe, plan.provenances)


def projeter(group_id, sites=None, recalculer=True):
    """Projette un groupe — ou les seuls `sites` donnés — et rend le rapport.

    Lit tout ce qu'il faut (`extraction`), calcule ce qu'il faut écrire (les
    modules purs), écrit (`appliquer`), puis recalcule les seules lignes
    écrites, pour les seuls kinds qui lisent un nom réservé. Une lecture qui
    échoue lève `extraction.LectureImpossible` avant toute écriture.
    """
    from ..endpoints.calculations.calculation_calculate import calculateForce
    from . import extraction as ex

    prefixe, lignes = ex.lignes_du_groupe(group_id)
    groupement = pm.grouper(lignes)
    thermiques = dict(ex.resultats_thermiques(group_id))
    dh_bat, dh_site = sd.valeurs_de_performance(
        groupement, ex.sondes_du_groupe(group_id) or [],
        ex.degres_heures_du_groupe(group_id) or [], ex.qualite_du_groupe(group_id) or [])
    co_bat, co_site = cs.valeurs_de_consommation(
        groupement, ex.compteurs_du_groupe(group_id) or [], ex.analyses_du_groupe(group_id) or [])
    pr_bat, pr_site = fusionner(dh_bat, co_bat), fusionner(dh_site, co_site)
    resultats, resultats_site = assembler(groupement, thermiques, pr_bat, pr_site)
    valeurs = restreindre(pm.valeurs_par_ligne(groupement, resultats, resultats_site),
                          groupement, sites)

    types, actuelles = ex.etat_des_colonnes(prefixe, cat.colonnes(), list(valeurs))
    plan = plan_d_ecriture(types, valeurs, actuelles, prov.lire(prefixe, list(valeurs)))
    for id_, colonne, actuelle, origine in plan.ecrasements:
        logger.warning("transversalité : ligne %s, « %s » valait %r (origine %s) — écrasée par "
                       "la projection", id_, colonne, actuelle, origine or 'inconnue')
    rapport = {'groupe': group_id, 'sites': sorted(sites) if sites is not None else None,
               **plan.resume(), 'recalcul': None}
    if plan.vide:
        return rapport
    appliquer(prefixe, plan)

    if recalculer and plan.mises_a_jour:
        kinds = kinds_a_recalculer(ex.kinds_lisant_un_nom_reserve(cat.colonnes()),
                                   ex.kinds_du_groupe(group_id))
        # Troisième tamis (to_do_recalcul.md §7.2, piège 6) : parmi les kinds
        # qui lisent *un* nom réservé, ceux qui lisent un nom réservé
        # **réellement écrit par cette projection**. Une étude thermique qui ne
        # bouge que le besoin de chauffage ne recalcule plus les méthodes qui
        # ne lisent que des colonnes de performances réelles. L'union des
        # colonnes de toutes les lignes est volontaire : un kind de trop se
        # recalcule, un kind de moins laisse un indicateur périmé.
        colonnes = {colonne for maj in plan.mises_a_jour.values() for colonne in maj}
        try:
            from ..Excel import dependances_inverses as di
            kinds, reserves = di.kinds_touches(kinds, colonnes)
        except Exception as exc:  # noqa: BLE001 — une optimisation ne doit pas
            # empêcher un recalcul : dans le doute, on garde les kinds du tamis
            # précédent, qui est le comportement d'avant le 2026-11-19.
            logger.exception("transversalité : restriction aux colonnes écrites impossible, "
                             "tous les kinds lisant un nom réservé sont recalculés")
            reserves = [f"Restriction aux colonnes écrites impossible ({exc})"]
        for reserve in reserves:
            logger.warning("transversalité : recalcul élargi par précaution — %s", reserve)
        ids = sorted(plan.mises_a_jour)
        echecs = []
        for kind_id in kinds:
            ok, detail, _code = calculateForce(kind_id, ids, group_id)
            if not ok:
                echecs.append({'kind_id': kind_id, 'detail': detail})
        rapport['recalcul'] = {'kinds': kinds, 'lignes': len(ids), 'echecs': echecs,
                               'reserves': reserves}
    return rapport


def projeter_sans_echec(group_id, sites=None, recalculer=True, contexte=''):
    """`projeter`, pour les crochets : ne lève jamais. Rend
    `(rapport, avertissement)`, l'un des deux `None`.

    **Une projection qui échoue ne fait pas échouer ce qui l'a déclenchée** —
    le calcul est la donnée, la projection sa diffusion. L'échec est journalisé
    avec sa trace, et rendu en une phrase que l'appelant ajoute à ses
    avertissements.
    """
    try:
        return projeter(group_id, sites=sites, recalculer=recalculer), None
    except Exception as exc:  # noqa: BLE001 — voir ci-dessus
        logger.exception("transversalité : projection du groupe %s en échec (%s)", group_id,
                         contexte or 'à la demande')
        return None, ("Les colonnes réservées du parc n'ont pas été mises à jour "
                      f"(projection en échec : {exc or type(exc).__name__}).")
