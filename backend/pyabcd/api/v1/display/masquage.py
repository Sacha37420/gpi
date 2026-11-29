# -*- coding: utf-8 -*-
"""
Masquage des champs du formulaire selon l'**origine** de leur valeur.

Quatrième réglage de groupe stocké en JSON dans `usergroup`, à côté des trois
templates (`template`, `globaltemplate`, `maptemplate`), et suivant la même
conduite : une colonne créée à la première écriture, un gardien qui refuse ce
qui ne se relit pas, et un défaut livré avec le code quand rien n'est réglé.

**Ce qu'il règle** : pour chaque origine de valeur (cf.
`enrichment.provenance`), ce que le formulaire de saisie fait d'un champ
**déjà rempli** — le montrer, le montrer sans permettre de le changer, ou le
cacher.

À quoi ça sert : une étude pré-remplit le parc depuis des fiches, puis
mobilise des agents pour compléter. Ces agents ne doivent voir que ce qui
reste à remplir, sans quoi ils relisent des centaines de champs déjà connus.

**Deux règles ne se règlent pas**, et c'est volontaire :

1. **Un champ vide est toujours visible.** C'est précisément celui qu'un agent
   doit remplir ; le masquer viderait le formulaire de sa raison d'être. Le
   réglage ne porte donc que sur les champs occupés.
2. **Une origine inconnue a sa propre entrée** (`inconnue`), visible par
   défaut. Toutes les valeurs écrites avant que les portes de saisie ne
   déclarent leur origine sont dans ce cas, et on ne les réattribuera pas
   après coup : deviner qu'une valeur vient d'un import parce que c'est
   probable serait exactement la latitude que le reste du dispositif interdit.
   Sans entrée explicite, le masquage serait incompréhensible sur un parc
   existant — l'essentiel y disparaîtrait ou y resterait sans règle lisible.

Forme attendue :

    {"origines": {"document": "cache", "import": "lecture_seule",
                  "manuelle": "visible", "inconnue": "visible"}}

L'imbrication sous `origines` n'est pas décorative : elle laisse la place à un
réglage ultérieur par champ sans changer la forme de ce qui est déjà
enregistré.
"""

import json

from ..enrichment import provenance as prov

#: Le champ et sa valeur s'affichent, modifiables — conduite d'aujourd'hui.
VISIBLE = "visible"
#: Le champ s'affiche avec sa valeur et sa provenance, mais ne se modifie pas.
#: C'est l'état utile pour une valeur lue par l'IA : un agent doit pouvoir la
#: contester sur citation sans pouvoir l'écraser par distraction.
LECTURE_SEULE = "lecture_seule"
#: Le champ ne s'affiche pas du tout.
CACHE = "cache"

ETATS = (VISIBLE, LECTURE_SEULE, CACHE)

#: Clé de réglage des valeurs dont la provenance n'est pas connue.
ORIGINE_INCONNUE = "inconnue"

#: Toutes les origines réglables, dont les deux projetées : une colonne
#: réservée est déjà en lecture seule dans le formulaire, mais un groupe peut
#: vouloir la cacher tout à fait.
ORIGINES = (
    prov.ORIGINE_MANUELLE,
    prov.ORIGINE_DOCUMENT,
    prov.ORIGINE_CARTOGRAPHIE,
    prov.ORIGINE_IMPORT,
    prov.ORIGINE_ENRICHISSEMENT,
    prov.ORIGINE_BILAN_THERMIQUE,
    prov.ORIGINE_PERFORMANCE_REELLE,
    ORIGINE_INCONNUE,
)

CLE_ORIGINES = "origines"


def defaut():
    """Réglage par défaut : tout est visible et modifiable.

    C'est la conduite d'avant ce module. Un groupe qui n'a rien réglé ne doit
    rien voir changer.
    """
    return {CLE_ORIGINES: {origine: VISIBLE for origine in ORIGINES}}


def lire(brut):
    """Réglage exploitable à partir de ce qui est en base, ou le défaut.

    Un réglage illisible retombe sur « tout visible » et non sur « tout
    caché » : montrer trop de champs fait perdre du temps, les cacher tous
    empêche de travailler. Le gardien est là pour qu'un réglage illisible
    n'entre pas en base ; ceci n'est que le filet.
    """
    if isinstance(brut, str):
        try:
            brut = json.loads(brut)
        except ValueError:
            return defaut()
    if not isinstance(brut, dict):
        return defaut()
    origines = brut.get(CLE_ORIGINES)
    if not isinstance(origines, dict):
        return defaut()

    regle = dict(defaut()[CLE_ORIGINES])
    for origine, etat in origines.items():
        if origine in ORIGINES and etat in ETATS:
            regle[origine] = etat
    return {CLE_ORIGINES: regle}


def etat(reglage, valeur, provenance_entree):
    """État d'un champ : `visible`, `lecture_seule` ou `cache`.

    `valeur` est ce qui occupe le champ, `provenance_entree` ce que
    `provenance.lire` en dit (ou `None` si on ne sait pas).
    """
    if valeur is None or str(valeur).strip() == "":
        return VISIBLE

    origine = (provenance_entree or {}).get("origine") or ORIGINE_INCONNUE
    if origine not in ORIGINES:
        # Une origine écrite par une version plus récente que celle-ci : on ne
        # la cache pas faute de savoir quoi en penser.
        return VISIBLE
    return lire(reglage)[CLE_ORIGINES][origine]


def verifier(brut):
    """`(erreurs, avertissements)` — même contrat que `display.guard`.

    Une erreur empêche l'enregistrement : le réglage ne se relirait pas. Un
    avertissement s'affiche à l'administrateur sans l'empêcher, parce qu'il
    porte sur une intention et non sur une forme.
    """
    erreurs = []
    avertissements = []

    if brut is None:
        return erreurs, avertissements
    if not isinstance(brut, dict):
        return ["$ : le réglage de masquage doit être un objet"], avertissements

    inconnues = [cle for cle in brut if cle != CLE_ORIGINES]
    if inconnues:
        avertissements.append(
            f"$ : clés ignorées, hors de ce que ce réglage connaît : "
            f"{', '.join(sorted(inconnues))}")

    origines = brut.get(CLE_ORIGINES)
    if origines is None:
        avertissements.append(
            f"$ : aucune entrée « {CLE_ORIGINES} » — tout restera visible")
        return erreurs, avertissements
    if not isinstance(origines, dict):
        return [f"$.{CLE_ORIGINES} : doit être un objet "
                f"{{origine: état}}"], avertissements

    for origine, valeur in origines.items():
        if origine not in ORIGINES:
            erreurs.append(
                f"$.{CLE_ORIGINES}.{origine} : origine inconnue, hors de "
                f"{sorted(ORIGINES)}")
            continue
        if valeur not in ETATS:
            erreurs.append(
                f"$.{CLE_ORIGINES}.{origine} : « {valeur} » n'est pas un état, "
                f"hors de {sorted(ETATS)}")

    if erreurs:
        return erreurs, avertissements

    regle = lire(brut)[CLE_ORIGINES]
    if regle.get(prov.ORIGINE_MANUELLE) in (LECTURE_SEULE, CACHE):
        avertissements.append(
            "$.origines.manuelle : cacher ou verrouiller ce qu'un agent a "
            "saisi lui-même est presque toujours une erreur — il ne pourra "
            "plus corriger sa propre saisie")
    if all(etat_regle == CACHE for etat_regle in regle.values()):
        avertissements.append(
            "$.origines : toutes les origines sont cachées — le formulaire "
            "n'affichera plus que les champs vides")
    if regle.get(ORIGINE_INCONNUE) == CACHE:
        avertissements.append(
            "$.origines.inconnue : les valeurs écrites avant que les portes "
            "de saisie ne déclarent leur origine sont toutes dans ce cas ; sur "
            "un parc ancien, c'est l'essentiel du parc qui disparaîtra du "
            "formulaire")

    return erreurs, avertissements
