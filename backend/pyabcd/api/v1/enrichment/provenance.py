"""
Provenance des valeurs enrichies : table `{tablename}provenance`.

Cinquième table du groupe, à côté de `{tablename}inputs` /
`{tablename}indicators` / `{tablename}default` / `{tablename}errors`, et
suivant la même convention : clé primaire `id` partagée avec
`{tablename}inputs.id`, écrite par `upsert_multiple_rows`.

**Schéma : une seule colonne JSONB, `valeurs`**, qui porte un dictionnaire
`{colonne: provenance}`. Une colonne par champ aurait été ingérable — un parc
ouvre jusqu'à 372 champs — et le détail d'une provenance n'a pas vocation à
être requêté en SQL, seulement relu avec sa valeur.

Format d'une entrée :

    {"origine": "enrichissement", "source": "dpe_tertiaire",
     "voie": "projection"|"arbitrage"|"interpretation",
     "appariement": {...},               # cf. matching.Appariement.as_dict()
     "libelle_source": "annee_construction",
     "citation": "annee_construction : 1945",
     "page": None,                       # numéro de page d'un document lu
     "date": "2026-10-23"}

**Trois états à distinguer à la lecture**, et les confondre coûte cher :

- ligne ou clé absente : on ne sait **pas** d'où vient la valeur. Ce n'est pas
  « elle vient d'un enrichissement » : toutes les valeurs saisies avant
  l'existence de cette table sont dans ce cas.
- `origine = "enrichissement"` : écrite par un parcours, donc rafraîchissable
  par un parcours ultérieur.
- **toute autre origine** — `manuelle`, `document`, `cartographie`,
  `import`, et les deux origines projetées : jamais écrasée par un parcours.

C'est cette asymétrie qui rend le premier passage sûr : une valeur non vide
dont la provenance est inconnue est traitée comme humaine.

Conséquence à connaître : une valeur lue dans un document par l'IA porte
`origine = "document"`, et **n'est donc pas rafraîchie** par un enrichissement
ultérieur. C'est voulu — elle est prouvée par une citation du document de
l'utilisateur, ce qu'aucune valeur de référentiel national ne peut concurrencer
— mais cela veut dire qu'une erreur de lecture se corrige à la main, pas en
relançant un parcours.
"""

import json
import logging
from datetime import date

from ..Database.BDD import database

logger = logging.getLogger("pyabcd.enrichment")

TABLE_SUFFIX = "provenance"
COLONNE = "valeurs"

ORIGINE_MANUELLE = "manuelle"
ORIGINE_ENRICHISSEMENT = "enrichissement"
ORIGINE_DOCUMENT = "document"
#: Valeur lue dans une cartographie à la position du bâtiment (« appliquer »
#: depuis une carte) : la carte et l'attribut interrogés sont la source.
ORIGINE_CARTOGRAPHIE = "cartographie"
#: Valeur venue d'un classeur importé (`bataddxlsx`, `batprocessentity`).
ORIGINE_IMPORT = "import"
#: Valeurs projetées par la transversalité (`api/v1/transversalite/projection`)
#: sur les colonnes réservées : rafraîchies à chaque projection, jamais saisies.
ORIGINE_BILAN_THERMIQUE = "bilan_thermique"
ORIGINE_PERFORMANCE_REELLE = "performance_reelle"

VOIE_PROJECTION = "projection"
VOIE_ARBITRAGE = "arbitrage"
VOIE_INTERPRETATION = "interpretation"
#: Saisie humaine, mais par une porte non authentifiée : une clé d'accès
#: identifie un bâtiment, pas une personne.
VOIE_CLE_ACCES = "cle_acces"
#: Glissement d'un bâtiment sur la carte (`bat_set_position`) : saisie humaine
#: d'une position, et non lecture d'une cartographie.
VOIE_DEPLACEMENT_CARTE = "deplacement_carte"

#: Origines qu'une **porte de saisie** peut déclarer — formulaire, page
#: document, application d'une carte, import de classeur.
#:
#: `enrichissement` n'en fait pas partie, et c'est le point important :
#: l'accepter permettrait de faire passer une valeur humaine pour une valeur
#: rafraîchissable, donc de la faire écraser au parcours suivant par
#: `WriteGuard`. Les deux origines projetées n'en font pas partie non plus —
#: elles ne vivent que dans les colonnes réservées, que les portes de saisie
#: refusent déjà (`transversalite.catalogue.refus_d_ecriture`).
ORIGINES_DE_SAISIE = frozenset({
    ORIGINE_MANUELLE,
    ORIGINE_DOCUMENT,
    ORIGINE_CARTOGRAPHIE,
    ORIGINE_IMPORT,
})

#: Voie **déduite** de l'origine, jamais déclarée par l'appelant : le
#: vocabulaire des voies doit rester celui de ce module. Une lecture de
#: document est une interprétation — un modèle a lu un texte et en a tiré une
#: valeur. Les autres portes de saisie n'ont pas de voie : la valeur est prise
#: telle qu'elle est donnée.
VOIE_PAR_ORIGINE = {ORIGINE_DOCUMENT: VOIE_INTERPRETATION}


def table_name(group_basename):
    return f"{group_basename}{TABLE_SUFFIX}"


def entree(origine, *, source=None, voie=None, appariement=None,
           libelle_source=None, citation=None, page=None):
    """Construit une entrée de provenance, datée du jour."""
    return {
        "origine": origine,
        "source": source,
        "voie": voie,
        "appariement": appariement,
        "libelle_source": libelle_source,
        "citation": citation,
        "page": numero_de_page(page),
        "date": date.today().isoformat(),
    }


def numero_de_page(brut):
    """Numéro de page exploitable, ou `None`.

    Le numéro vient d'un corps de requête JSON : il peut arriver en chaîne,
    vide, ou absurde. Une page non lisible vaut mieux absente qu'inventée —
    elle sert à retrouver un fragment dans un document, et un numéro faux
    envoie le relecteur au mauvais endroit.

    Un booléen et un décimal non entier sont donc refusés plutôt que
    tronqués : `int(True)` vaut 1 et `int(3.7)` vaut 3, deux pages inventées.
    """
    if isinstance(brut, bool):
        return None
    if isinstance(brut, float) and not brut.is_integer():
        return None
    try:
        numero = int(brut)
    except (TypeError, ValueError):
        return None
    return numero if numero > 0 else None


def origine_de_saisie(declaree, defaut=ORIGINE_MANUELLE):
    """Origine retenue pour une écriture passant par une porte de saisie.

    Une origine absente, inconnue ou non déclarable retombe sur `defaut`,
    `manuelle` par défaut — l'étiquette la plus **protectrice**, puisque
    `WriteGuard` ne réécrit jamais une valeur manuelle. L'asymétrie est
    voulue : se tromper dans ce sens coûte un rafraîchissement manqué, se
    tromper dans l'autre coûte l'écrasement d'un travail humain.
    """
    # `str` : l'origine vient d'un corps JSON, qui peut y porter n'importe quel type.
    brut = str(declaree or "").strip().lower()
    return brut if brut in ORIGINES_DE_SAISIE else defaut


def entree_de_saisie(declaree, *, source=None, libelle_source=None,
                     citation=None, page=None, defaut=ORIGINE_MANUELLE):
    """Entrée de provenance pour une écriture venue d'une porte de saisie.

    L'appelant déclare d'où vient la valeur et ce qui la justifie ; l'origine
    est filtrée par `origine_de_saisie` et la voie déduite, de sorte qu'aucun
    corps de requête ne puisse introduire un vocabulaire que ce module ne
    connaît pas.
    """
    origine_retenue = origine_de_saisie(declaree, defaut)
    return entree(
        origine_retenue,
        source=_texte(source),
        voie=VOIE_PAR_ORIGINE.get(origine_retenue),
        libelle_source=_texte(libelle_source),
        citation=_texte(citation),
        page=page,
    )


def _texte(brut):
    """Texte non vide, ou `None` — une chaîne vide n'est pas une information."""
    if brut is None:
        return None
    nettoye = str(brut).strip()
    return nettoye or None


def lire(group_basename, bat_ids):
    """Provenances connues, sous la forme `{bat_id: {colonne: entree}}`.

    Un bâtiment sans ligne est absent du résultat ; une table inexistante rend
    un dictionnaire vide. Dans les deux cas, l'appelant doit traiter l'absence
    comme « origine inconnue », pas comme « aucune provenance ».
    """
    if not bat_ids:
        return {}
    DB = database(table_name(group_basename))
    try:
        lignes = DB.get_rows_from_attr("id", list(bat_ids))
    except Exception as exc:
        logger.info("provenance : table absente ou illisible (%s) — provenances inconnues", exc)
        return {}

    par_batiment = {}
    for ligne in lignes or []:
        brut = ligne.get(COLONNE)
        if isinstance(brut, str):
            try:
                brut = json.loads(brut)
            except ValueError:
                brut = None
        if isinstance(brut, dict):
            par_batiment[ligne["id"]] = brut
    return par_batiment


def ecrire(group_basename, par_batiment):
    """Fusionne et enregistre `{bat_id: {colonne: entree}}`.

    Fusion et non remplacement : un parcours qui n'écrit que trois champs ne
    doit pas effacer la provenance des autres.
    """
    if not par_batiment:
        return 0

    existantes = lire(group_basename, list(par_batiment))
    bat_ids = []
    updates = []
    for bat_id, nouvelles in par_batiment.items():
        fusionnee = dict(existantes.get(bat_id) or {})
        fusionnee.update(nouvelles)
        bat_ids.append(bat_id)
        updates.append({COLONNE: json.dumps(fusionnee, ensure_ascii=False)})

    # `set()` et non la façade : `database` relaie `update_row` et
    # `add_column`, mais **pas** `upsert_multiple_rows` — et sans `__getattr__`,
    # l'appeler directement lève une AttributeError au premier enregistrement
    # de provenance. Même forme que `calculation_errors_store.write_kind_errors`.
    DB = database(table_name(group_basename))
    DB.set().upsert_multiple_rows(
        rows_ids=bat_ids, updates=updates, column_types={COLONNE: "JSONB"}
    )
    return len(bat_ids)


def origine(provenances_du_batiment, colonne):
    """Origine connue d'une valeur, ou `None` si elle ne l'est pas."""
    entree_colonne = (provenances_du_batiment or {}).get(colonne)
    if not isinstance(entree_colonne, dict):
        return None
    return entree_colonne.get("origine")
