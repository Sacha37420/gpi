# -*- coding: utf-8 -*-
"""
Les gestes du paramétrage cartographique, faits par l'assistant : règles des
fonds (`$.regles`, `$.regles_defaut_retirees`) et données affichées sur les
bâtiments (`$.donnees_batiments`).

**Pourquoi des gestes et non une génération.** Le reste du template de page
carte est produit d'un bloc par l'assistant de templates (`agent.proposer`),
contraint par un schéma qui ferme les noms de champs. Ces blocs-ci lui restent
fermés : ils nomment un fond, un attribut, une donnée d'entrée, des valeurs
lues et écrites, et rien dans un schéma de génération ne fermerait tout cela
à la fois. L'assistant les règle donc par des **gestes nommés** — ceux de
l'éditeur : poser une règle, la retirer, retirer une règle par défaut pour ce
groupe, afficher une donnée, changer ses couleurs, ranger les catégories… —
que ce module applique au template en vérifiant chacun contre ce qui existe.

**Ce que l'assistant ne fournit jamais.** Le type d'une donnée (il vient de sa
méthode), l'identifiant d'une règle, la nature d'une donnée quand elle est sans
ambiguïté : ils sont posés ici. Un nom inconnu est refusé, jamais remplacé par
le plus proche — le refus cite les noms approchants, c'est tout.

**Les valeurs par défaut ne sont pas modifiables ici.** Ce module reçoit le
template d'un groupe et rend un template de ce groupe ; les défauts ne lui sont
donnés qu'en lecture (`Catalogue`). Retirer une valeur par défaut, la rétablir
ou la personnaliser sont des gestes *de groupe* : ils écrivent dans le template
du groupe (`regles_defaut_retirees`, `defaut_retirees`, une copie dans ses
règles ou ses données), jamais dans les défauts eux-mêmes.

**Chaque geste vit seul.** Un geste refusé l'est avec son motif, et les autres
s'appliquent : l'assistant doit pouvoir dire ce qui n'a pas pris sans perdre ce
qui a pris. Les gestes s'appliquent dans l'ordre donné.

Les fonctions de proposition (`correspondances_proposees`,
`representation_proposee_regle`, `donnee_proposee`…) sont des **copies** de
celles du frontend (`regles-carto.ts`, `donnees-batiments.ts`,
`correspondance-valeurs.ts`) : ce paquet est pur, et l'assistant doit proposer
ce que l'éditeur proposerait. Toute modification de l'un se reporte sur
l'autre.

Module pur, comme tout `display/` : ni base, ni requête.
"""
import copy
import math
import re
import unicodedata
from dataclasses import dataclass, field

from .donnees_batiments import modes_possibles, verifier_donnees
from .regles_carto import (
    cle_de_regle, entrees_de_la_liste, mode_attendu, nom_provisoire, nombre_de, regles_effectives,
    retrait_de, valeurs_du_type, verifier_regles,
)

#: La catégorie des données qui n'en nomment aucune. Toujours en dernier.
AUTRES = "Autres"

#: Seuil sous lequel une valeur n'est pas rapprochée d'une possibilité
#: (`SEUIL_VALEUR` de `correspondance-valeurs.ts`).
SEUIL_VALEUR = 0.2

#: Les seuils d'un indicateur qui n'en a pas, quand on choisit d'en poser.
SEUILS_PAR_DEFAUT = [1.5, 2.5, 3.5]

#: Gestes acceptés en un appel. Au-delà, une demande se découpe.
MAX_GESTES = 50

#: Les clés de chaque représentation : une clé d'un autre mode est refusée.
CLES_REPRESENTATION = {
    "liste": ("mode", "ordre", "hors_echelle"),
    "numerique": ("mode", "min", "max", "inverse"),
    "seuils": ("mode", "seuils", "sens"),
}

GESTES_REGLES = ("poser", "retirer", "retirer_defaut", "retablir_defaut")
GESTES_DONNEES = (
    "afficher", "retirer", "retirer_defaut", "retablir_defaut", "ordonner",
    "ordonner_categories", "renommer_categorie", "supprimer_categorie",
)


@dataclass
class Catalogue:
    """Ce qui existe, en lecture seule. Lu par l'appelant, qui a la base."""

    #: nom du fond → `{"type": "geojson" | "wfs", "attributs": {nom: profil} | None}`.
    #: `None` : le fond n'a pas de profil, ses attributs ne sont pas connus.
    fonds: dict = field(default_factory=dict)
    #: nom → type, pour les données d'entrée du groupe (ce qu'une règle écrit).
    entrees: dict = field(default_factory=dict)
    #: Les règles par défaut de tous les fonds (`map_regles_defaut.lire_regles_defaut`).
    regles_defaut: list = field(default_factory=list)
    #: Les méthodes du groupe (`map_donnees.catalogue_du_groupe`).
    methodes: list = field(default_factory=list)
    #: Les données affichées par défaut (`map_donnees.lire_donnees_defaut`).
    donnees_defaut: list = field(default_factory=list)


@dataclass
class Bilan:
    """Ce qu'une série de gestes a donné. `template` est une copie : l'entrée n'est pas touchée."""

    template: dict
    changements: list = field(default_factory=list)
    refus: list = field(default_factory=list)
    avertissements: list = field(default_factory=list)


class Refus(Exception):
    """Un geste qui ne s'applique pas. Le message est lu par l'assistant, puis par l'utilisateur."""


# ── Petits outils ────────────────────────────────────────────────────────────


def _texte(valeur):
    return valeur.strip() if isinstance(valeur, str) else ""


def _liste_courte(valeurs, n=12):
    valeurs = [str(v) for v in valeurs]
    if not valeurs:
        return "aucun"
    return ", ".join(f"« {v} »" for v in valeurs[:n]) + ("…" if len(valeurs) > n else "")


def _approchants(nom, candidats, n=5):
    """Les noms qui ressemblent à `nom`, pour un refus qui aide sans choisir."""
    simple = simplifier_nom(nom)
    if not simple:
        return []
    notes = sorted(
        ((score_de_correspondance(simple, simplifier_nom(c)), c) for c in candidats),
        key=lambda paire: -paire[0],
    )
    return [c for score, c in notes[:n] if score >= SEUIL_VALEUR]


def _suggestion(nom, candidats):
    proches = _approchants(nom, candidats)
    return f" (noms approchants : {_liste_courte(proches)})" if proches else ""


def _sans_chemin(message, chemin):
    """Un message du gardien, sans le chemin de la donnée isolée qu'il a vérifiée."""
    for prefixe in (f"{chemin}.", f"{chemin} : "):
        if message.startswith(prefixe):
            return message[len(prefixe):]
    return message


def libelle_type(type_donnee):
    """Le type d'une donnée, dit en clair."""
    if type_donnee == "int":
        return "nombre entier"
    if type_donnee == "float":
        return "nombre décimal"
    possibilites = valeurs_du_type(type_donnee)
    if possibilites:
        return f"liste : {', '.join(possibilites[:8])}{'…' if len(possibilites) > 8 else ''}"
    return "texte"


def nombre_js(nombre):
    """`String(nombre)` en JavaScript : l'écriture canonique qu'écrit la page carte."""
    nombre = float(nombre)
    if nombre.is_integer() and abs(nombre) < 1e21:
        return str(int(nombre))
    return repr(nombre)


# ── Correspondance des valeurs (copie de `correspondance-valeurs.ts`) ────────


def simplifier_nom(nom):
    """Minuscules, sans accents ni caractères spéciaux (`simplifierNom`).

    La décomposition NFD sépare les accents de leur lettre ; le filtre qui suit
    ne garde que `[a-zA-Z0-9]`, ce qui les retire avec le reste.
    """
    return re.sub(r"[^a-zA-Z0-9]", "", unicodedata.normalize("NFD", str(nom))).lower()


def correspondance_exacte(valeur, candidats):
    """Verbatim, puis insensible à la casse et aux espaces — mais pas aux symboles."""
    if valeur in candidats:
        return valeur
    souple = re.sub(r"\s+", "", valeur.lower())
    return next((c for c in candidats if re.sub(r"\s+", "", c.lower()) == souple), None)


def score_de_correspondance(a, b):
    """0 = aucune ressemblance, 3 = égalité ; entre les deux, Jaccard sur bigrammes."""
    if a == b:
        return 3
    if a in b or b in a:
        return 2

    def bigrammes(texte):
        return {texte[i:i + 2] for i in range(len(texte) - 1)}

    premiers, seconds = bigrammes(a), bigrammes(b)
    union = premiers | seconds
    return len(premiers & seconds) / len(union) if union else 0


def meilleure_possibilite(valeur, possibilites):
    """La possibilité que désigne une valeur, ou `""` si aucune n'est assez proche."""
    exacte = correspondance_exacte(valeur, possibilites)
    if exacte:
        return exacte
    simple = simplifier_nom(valeur)
    meilleure, meilleur_score = "", 0
    for possibilite in possibilites:
        score = score_de_correspondance(simple, simplifier_nom(possibilite))
        if score > meilleur_score:
            meilleur_score, meilleure = score, possibilite
    return meilleure if meilleur_score >= SEUIL_VALEUR else ""


# ── Règles : ce que l'éditeur propose (copie de `regles-carto.ts`) ───────────


def nature_de_cible(type_cible):
    if type_cible == "int":
        return "entier"
    if type_cible == "float":
        return "reel"
    if valeurs_du_type(type_cible):
        return "liste"
    return "texte"


def correspondances_proposees(distinctes, type_cible):
    """Les correspondances proposées pour les valeurs distinctes d'un attribut.

    Liste : chaque valeur vers la possibilité la plus proche, ignorée si aucune
    ne l'est. Nombre : les valeurs qui n'en sont pas (ou pas entières) ignorées.
    Texte : rien à traduire.
    """
    nature = nature_de_cible(type_cible)
    if nature == "liste":
        possibilites = valeurs_du_type(type_cible)
        return [{"lue": lue, "ecrite": meilleure_possibilite(lue, possibilites) or None} for lue in distinctes]
    if nature in ("entier", "reel"):
        proposees = []
        for lue in distinctes:
            nombre = nombre_de(lue)
            if nombre is None or (nature == "entier" and not float(nombre).is_integer()):
                proposees.append({"lue": lue, "ecrite": None})
        return proposees
    return []


def bornes_proposees(profil, correspondances):
    """Min et max de la carte, élargis aux nombres que les correspondances écrivent.

    Les valeurs distinctes plutôt que min/max du profil quand on les a toutes :
    une valeur ignorée (-999 pour « sans donnée ») ne doit pas écraser l'échelle.
    """
    ignorees = {c.get("lue") for c in correspondances if c.get("ecrite") is None}
    nombres = []
    if profil and profil.get("distinctes_completes"):
        for lue, _n in profil.get("distinctes") or []:
            if lue in ignorees:
                continue
            nombre = nombre_de(lue)
            if nombre is not None:
                nombres.append(nombre)
    else:
        for cle in ("min", "max"):
            if profil and isinstance(profil.get(cle), (int, float)) and not isinstance(profil.get(cle), bool):
                nombres.append(profil[cle])
    for correspondance in correspondances:
        ecrite = correspondance.get("ecrite")
        nombre = None if ecrite is None else nombre_de(ecrite)
        if nombre is not None:
            nombres.append(nombre)
    if not nombres:
        return {"min": 0, "max": 4}
    return {"min": min(nombres), "max": max(nombres)}


def _tri_naturel(texte):
    """Approximation de `localeCompare('fr', {numeric: true})` : les nombres par valeur."""
    return [(0, int(morceau), "") if morceau.isdigit() else (1, 0, morceau.casefold())
            for morceau in re.findall(r"\d+|\D+", texte)]


def representation_proposee_regle(type_cible, profil, correspondances):
    """En liste : les possibilités dans l'ordre du type, ou les valeurs écrites
    triées pour une donnée texte. En nombre : les bornes de toute la carte."""
    if mode_attendu(type_cible) == "numerique":
        return {"mode": "numerique", **bornes_proposees(profil, correspondances), "inverse": False}
    possibilites = valeurs_du_type(type_cible)
    if possibilites:
        return {"mode": "liste", "ordre": list(possibilites), "hors_echelle": []}
    declarees = {c.get("lue"): c.get("ecrite") for c in correspondances}
    ecrites = []
    for lue, _n in (profil or {}).get("distinctes") or []:
        ecrite = declarees[lue] if lue in declarees else lue
        if ecrite is not None and ecrite not in ecrites:
            ecrites.append(ecrite)
    return {"mode": "liste", "ordre": sorted(ecrites, key=_tri_naturel), "hors_echelle": []}


def valeur_ecrite(regle, lue):
    """Ce que la règle écrit pour une valeur lue. Rend `(valeur, None)` ou `(None, motif)`.

    Copie de `valeurEcrite` : une correspondance déclarée l'emporte ; à défaut,
    la possibilité de même nom pour une liste (jamais de rapprochement approché
    au moment d'écrire), le nombre pour un nombre, la valeur pour un texte.
    """
    if lue is None or not str(lue).strip():
        return None, "aucune valeur"
    type_cible = regle.get("type_cible") or ""
    cible = regle.get("cible") or "?"
    nature = nature_de_cible(type_cible)
    declaree = next((c for c in regle.get("correspondances") or [] if c.get("lue") == lue), None)
    if declaree is not None:
        if declaree.get("ecrite") is None:
            return None, f"« {lue} » ignorée par la règle"
        return _conforme(declaree["ecrite"], nature, type_cible, cible)
    if nature == "liste":
        possibilite = correspondance_exacte(lue, valeurs_du_type(type_cible))
        if possibilite is None:
            return None, f"« {lue} » ne correspond à aucune possibilité de « {cible} »"
        return possibilite, None
    if nature in ("entier", "reel"):
        return _conforme(lue, nature, type_cible, cible)
    return lue, None


def _conforme(valeur, nature, type_cible, cible):
    if nature == "liste":
        if valeur in valeurs_du_type(type_cible):
            return valeur, None
        return None, f"« {valeur} » n'est pas une possibilité de « {cible} »"
    if nature in ("entier", "reel"):
        nombre = nombre_de(valeur)
        if nombre is None:
            return None, f"« {valeur} » n'est pas un nombre"
        if nature == "entier" and not float(nombre).is_integer():
            return None, f"« {valeur} » n'est pas entier, et « {cible} » attend un entier"
        return nombre_js(nombre), None
    return valeur, None


def nouvel_identifiant_regle(existants):
    """`regle-N`, comme l'éditeur : stable d'un enregistrement à l'autre."""
    existants = [e for e in existants if isinstance(e, str)]
    n = len(existants) + 1
    while f"regle-{n}" in existants:
        n += 1
    return f"regle-{n}"


def cle_regle(regle):
    """`(fond, donnée écrite)`, ou `(fond, "@" + nom)` pour une règle qui n'écrit rien."""
    return cle_de_regle(regle)


def representation_proposee_affichage(profil, correspondances):
    """Pour une règle qui n'écrit rien : l'échelle d'un attribut numérique, sinon
    ses valeurs rangées. Aucun type de donnée ne l'impose — c'est l'attribut qui
    le dit."""
    profil = profil if isinstance(profil, dict) else {}
    presents = profil.get("presents") or 0
    numeriques = profil.get("numeriques") or 0
    if presents and numeriques >= 0.9 * presents:
        return {"mode": "numerique", **bornes_proposees(profil, correspondances), "inverse": False}
    return representation_proposee_regle("", profil, correspondances)


def etat_regle_defaut(defaut, regles, retirees):
    """`appliquee`, `remplacee` (le groupe a sa règle sur ce couple) ou `retiree`."""
    cle = cle_regle(defaut)
    if any(cle_regle(r) == cle for r in regles):
        return "remplacee"
    if any(cle_regle(r) == cle for r in retirees):
        return "retiree"
    return "appliquee"


# ── Données affichées : ce que l'éditeur propose (copie de `donnees-batiments.ts`)


def seuils_de_la_methode(meta):
    """Les seuils de la méthode d'un indicateur, s'il y en a trois lisibles."""
    seuils = (meta or {}).get("seuils")
    if not isinstance(seuils, list) or len(seuils) != 3:
        return None
    try:
        nombres = [float(s) for s in seuils]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(n) for n in nombres):
        return None
    return {"mode": "seuils", "seuils": nombres, "sens": "indirect" if meta.get("sens") == "indirect" else "direct"}


def representation_proposee_donnee(type_donnee, meta=None):
    """Liste : ses possibilités dans l'ordre du type. Nombre : une échelle de 1 à 4,
    inversée pour un indicateur « indirect »."""
    possibilites = valeurs_du_type(type_donnee)
    if possibilites:
        return {"mode": "liste", "ordre": list(possibilites), "hors_echelle": []}
    if type_donnee in ("float", "int"):
        return {"mode": "numerique", "min": 1, "max": 4, "inverse": (meta or {}).get("sens") == "indirect"}
    return None


def donnee_proposee(element, nature, methode):
    """Une donnée qu'on rend affichable, telle que l'éditeur la propose."""
    nom_methode = methode.get("nom") or ""
    if nature == "indicateur":
        titres = element.get("titres") if isinstance(element.get("titres"), list) else []
        premier = _texte(titres[0]) if titres else ""
        return {"nom": element["name"], "nature": nature, "type": element.get("type") or "",
                "categorie": premier or nom_methode}
    donnee = {"nom": element["name"], "nature": nature, "type": element.get("type") or "",
              "categorie": nom_methode}
    representation = representation_proposee_donnee(donnee["type"])
    if representation:
        donnee["representation"] = representation
    return donnee


def libelle_donnee(donnee):
    return _texte(donnee.get("libelle")) or donnee.get("nom") or ""


def categorie_de(donnee):
    return _texte(donnee.get("categorie")) or AUTRES


def donnees_effectives(bloc, defauts):
    """Les données du groupe, puis les données par défaut qu'il n'a ni redéfinies ni retirées."""
    bloc = bloc if isinstance(bloc, dict) else {}
    propres = [dict(d, origine="groupe") for d in bloc.get("donnees") or [] if isinstance(d, dict)]
    noms = {d.get("nom") for d in propres}
    retirees = set(n for n in bloc.get("defaut_retirees") or [] if isinstance(n, str))
    heritees = [dict(d, origine="defaut") for d in defauts or []
                if isinstance(d, dict) and d.get("nom") not in noms and d.get("nom") not in retirees]
    return propres + heritees


def etat_donnee_defaut(defaut, bloc):
    bloc = bloc if isinstance(bloc, dict) else {}
    if any(isinstance(d, dict) and d.get("nom") == defaut.get("nom") for d in bloc.get("donnees") or []):
        return "remplacee"
    if defaut.get("nom") in (bloc.get("defaut_retirees") or []):
        return "retiree"
    return "appliquee"


def categories_effectives(bloc, donnees):
    """Les catégories déclarées, puis celles que nomment les données, « Autres » en dernier."""
    ordre = []

    def ajouter(nom):
        if nom and nom != AUTRES and nom not in ordre:
            ordre.append(nom)

    for categorie in (bloc or {}).get("categories") or []:
        if isinstance(categorie, dict):
            ajouter(_texte(categorie.get("nom")))
    for donnee in donnees:
        ajouter(categorie_de(donnee))
    return ordre + [AUTRES]


def donnees_disponibles(donnees, kind_id, entrees, indicateurs):
    """Ce que la page carte propose pour une méthode (`kind_id < 0` : toutes méthodes)."""
    noms = set(indicateurs) if kind_id < 0 else set(entrees) | set(indicateurs)
    return [d for d in donnees if d.get("nom") in noms and modes_possibles(d.get("type") or "")]


# ── Gestes sur les règles ────────────────────────────────────────────────────


def appliquer_gestes_regles(template, gestes, catalogue):
    """Applique des gestes aux règles d'un template de page carte. Rend un `Bilan`."""
    nouveau = copy.deepcopy(template) if isinstance(template, dict) else {}
    regles = [r for r in nouveau.get("regles") or [] if isinstance(r, dict)]
    retirees = [r for r in nouveau.get("regles_defaut_retirees") or [] if isinstance(r, dict)]
    croises_avant = set(_avertissements_croises(regles))
    bilan = Bilan(template=nouveau)

    faire = {
        "poser": _poser_regle,
        "retirer": _retirer_regle,
        "retirer_defaut": _retirer_regle_defaut,
        "retablir_defaut": _retablir_regle_defaut,
    }
    for rang, geste in enumerate((gestes or [])[:MAX_GESTES]):
        nature = geste.get("geste") if isinstance(geste, dict) else None
        try:
            if nature not in faire:
                raise Refus(f"geste inconnu « {nature} » ; gestes possibles : {', '.join(GESTES_REGLES)}")
            changement, avertissements = faire[nature](geste, regles, retirees, catalogue)
        except Refus as refus:
            bilan.refus.append({"geste": rang, "motif": str(refus)})
            continue
        bilan.changements.append(changement)
        bilan.avertissements += avertissements

    if len(gestes or []) > MAX_GESTES:
        bilan.refus.append({"geste": MAX_GESTES, "motif": f"plus de {MAX_GESTES} gestes : la suite n'a pas été lue"})

    if bilan.changements:
        nouveau["regles"] = regles
        if retirees or "regles_defaut_retirees" in nouveau:
            nouveau["regles_defaut_retirees"] = retirees
        bilan.avertissements += [a for a in _avertissements_croises(regles) if a not in croises_avant]
    return bilan


def _avertissements_croises(regles):
    """Ce que le gardien dit de l'ensemble des règles (une donnée écrite par plusieurs fonds)."""
    _, avertissements = verifier_regles({"regles": regles})
    return [a for a in avertissements if a.startswith("$.regles : ")]


def _regle_de_cle(regles, cle):
    return next((r for r in regles if isinstance(r, dict) and cle_regle(r) == cle), None)


def _cle_du_geste(geste):
    """La règle qu'un geste désigne : `(fond, donnée)`, ou `(fond, @nom)` pour une
    règle qui n'écrit rien."""
    source, cible, nom = (_texte(geste.get(cle)) for cle in ("source", "cible", "nom"))
    if not source:
        raise Refus("un geste sur une règle nomme son fond (« source »)")
    if cible:
        return (source, cible)
    if not nom:
        raise Refus("une règle qui n'écrit aucune donnée se désigne par son nom : donnez « cible » ou « nom »")
    return (source, "@" + nom)


def _libelle_cle(cle):
    source, partie = cle
    return f"{source} (carte « {partie[1:]} »)" if partie.startswith("@") else f"{source} → {partie}"


def _poser_regle(geste, regles, retirees, catalogue):
    source = _texte(geste.get("source"))
    cible = _texte(geste.get("cible"))
    nom = _texte(geste.get("nom"))
    if not source:
        raise Refus("un geste sur une règle nomme son fond (« source »)")
    fond = catalogue.fonds.get(source)
    if fond is None:
        raise Refus(f"« {source} » n'est pas un fond enregistré{_suggestion(source, catalogue.fonds)}")
    if cible and cible not in catalogue.entrees:
        raise Refus(
            f"« {cible} » n'est pas une donnée d'entrée de ce groupe — une règle écrit une donnée "
            f"d'entrée, jamais un indicateur{_suggestion(cible, catalogue.entrees)}"
        )
    # Sans donnée écrite, la règle ne fait qu'afficher et colorer le fond.
    type_cible = catalogue.entrees[cible] if cible else ""

    # La règle visée, par sa clé : la donnée écrite, ou — pour une règle qui
    # n'écrit rien — son nom, à défaut son attribut.
    attribut_demande = _texte(geste.get("attribut"))
    cle = (source, cible) if cible else (source, "@" + (nom or attribut_demande))
    existante = _regle_de_cle(regles, cle)
    defaut = _regle_de_cle(catalogue.regles_defaut, cle)
    base = existante or defaut

    attribut = attribut_demande or _texte((base or {}).get("attribut"))
    if not attribut:
        raise Refus("aucun attribut : nommez l'attribut du fond qui est lu sous chaque bâtiment")
    avertissements = []
    attributs = fond.get("attributs")
    if attributs is None:
        avertissements.append(
            f"« {source} » n'a pas de profil : l'attribut « {attribut} » n'a pas pu être vérifié, "
            "ni ses valeurs analysées"
        )
    elif attribut not in attributs:
        raise Refus(
            f"« {source} » n'a pas d'attribut « {attribut} » ; ses attributs : {_liste_courte(attributs)}"
        )
    profil = (attributs or {}).get(attribut)
    if isinstance(profil, dict) and profil.get("a_lire"):
        avertissements.append(
            f"les valeurs de « {attribut} » n'ont pas pu être lues sur le service : correspondances "
            "et échelle sont proposées sans elles"
        )
        profil = None

    # On ne repart de la règle en place (ou par défaut) que si elle lit le même
    # attribut pour une donnée du même type : sinon ses correspondances ne
    # valent plus, comme dans l'éditeur quand on change de donnée.
    reprise = (base is not None and base.get("attribut") == attribut
               and (base.get("type_cible") or "") == type_cible)
    if "correspondances" in geste:
        correspondances = _correspondances_du_geste(geste.get("correspondances"))
    elif reprise:
        correspondances = copy.deepcopy(base.get("correspondances") or [])
    else:
        distinctes = [lue for lue, _n in (profil or {}).get("distinctes") or []]
        correspondances = correspondances_proposees(distinctes, type_cible)

    # Une donnée écrite impose son mode ; sans elle, c'est l'attribut qui le
    # propose, et le geste peut choisir l'autre.
    modes = (mode_attendu(type_cible),) if cible else ("liste", "numerique")
    demandee = geste.get("representation") or {}
    precedente = base.get("representation") if reprise else None
    if isinstance(precedente, dict) and precedente.get("mode") in modes:
        depart = copy.deepcopy(precedente)
    elif cible:
        depart = representation_proposee_regle(type_cible, profil, correspondances)
    else:
        depart = representation_proposee_affichage(profil, correspondances)
    mode_voulu = demandee.get("mode") or _mode_implicite(demandee)
    if not cible and mode_voulu in modes and mode_voulu != depart.get("mode"):
        depart = ({"mode": "numerique", **bornes_proposees(profil, correspondances), "inverse": False}
                  if mode_voulu == "numerique" else representation_proposee_regle("", profil, correspondances))
    representation = _representation_demandee(demandee, depart, modes, cible or source, type_cible)

    # Le nom de la carte dans la liste. Pour une règle qui écrit, « nom » le
    # fixe ; pour une règle qui n'écrit rien, « nom » la désigne, et
    # « nouveau_nom » la renomme.
    if _texte(geste.get("nouveau_nom")):
        nom_final = _texte(geste.get("nouveau_nom"))
    elif nom:
        nom_final = nom
    else:
        nom_final = _texte((base or {}).get("nom"))
    autres = [r for r in regles if r is not existante]
    if nom_final and any(_texte(r.get("nom")) == nom_final for r in autres):
        raise Refus(f"« {nom_final} » est déjà le nom d'une autre carte de ce groupe")

    identifiant = existante.get("id") if existante and isinstance(existante.get("id"), str) else None
    regle = {
        "id": identifiant or nouvel_identifiant_regle([r.get("id") for r in regles]),
        **({"nom": nom_final} if nom_final else {}),
        "source": source,
        "attribut": attribut,
        "cible": cible,
        "type_cible": type_cible,
        "correspondances": correspondances,
        "representation": representation,
    }
    if any(cle_regle(r) == cle_regle(regle) for r in autres):
        raise Refus(f"ce groupe a déjà une règle {_libelle_cle(cle_regle(regle))}")
    erreurs, avert = verifier_regles({"regles": [regle]})
    if erreurs:
        raise Refus(" ; ".join(_sans_chemin(e, "$.regles[0]") for e in erreurs))
    avertissements += [_sans_chemin(a, "$.regles[0]") for a in avert]
    avertissements += _lues_absentes(correspondances, profil, attribut)

    if existante is not None:
        regles[regles.index(existante)] = regle
        quoi = "Règle modifiée"
    else:
        regles.append(regle)
        quoi = "Règle personnalisée (elle remplace la règle par défaut pour ce groupe)" if defaut else "Règle ajoutée"
    if defaut is not None:
        _oter_retrait(retirees, cle)
    affiche = f"« {nom_final} »" if nom_final else "sans nom (un nom provisoire lui est donné)"
    return (f"{quoi} : carte {affiche} — {source} › {attribut} → {cible or 'aucune donnée (affichage seul)'}",
            avertissements)


def _correspondances_du_geste(brutes):
    correspondances = []
    for brute in brutes if isinstance(brutes, list) else []:
        if not isinstance(brute, dict) or brute.get("lue") is None:
            continue
        ecrite = brute.get("ecrite")
        correspondances.append({"lue": str(brute["lue"]), "ecrite": None if ecrite is None else str(ecrite)})
    return correspondances


def _lues_absentes(correspondances, profil, attribut):
    if not profil or not profil.get("distinctes_completes"):
        return []
    connues = {lue for lue, _n in profil.get("distinctes") or []}
    absentes = [c["lue"] for c in correspondances if c.get("lue") not in connues]
    if not absentes:
        return []
    return [f"{_liste_courte(absentes, 5)} : pas des valeurs de « {attribut} » sur ce fond ; "
            "ces correspondances resteront sans effet"]


def _oter_retrait(retirees, cle):
    retirees[:] = [r for r in retirees if cle_regle(r) != cle]


def _retirer_regle(geste, regles, retirees, catalogue):
    cle = _cle_du_geste(geste)
    existante = _regle_de_cle(regles, cle)
    defaut = _regle_de_cle(catalogue.regles_defaut, cle)
    if existante is None:
        if defaut is not None:
            raise Refus(
                f"« {_libelle_cle(cle)} » est une règle par défaut, pas une règle de ce groupe : pour "
                "qu'elle ne s'applique plus ici, retirez-la pour ce groupe (« retirer_defaut »)"
            )
        raise Refus(f"ce groupe n'a pas de règle {_libelle_cle(cle)}")
    regles.remove(existante)
    avertissements = []
    if defaut is not None and etat_regle_defaut(defaut, regles, retirees) == "appliquee":
        avertissements.append(
            f"la règle par défaut « {_libelle_cle(cle)} » s'appliquera de nouveau à ce groupe ; "
            "retirez-la aussi (« retirer_defaut ») si elle ne doit plus apparaître"
        )
    return f"Règle retirée : {_libelle_cle(cle)} (attribut {existante.get('attribut') or '?'})", avertissements


def _retirer_regle_defaut(geste, regles, retirees, catalogue):
    cle = _cle_du_geste(geste)
    defaut = _regle_de_cle(catalogue.regles_defaut, cle)
    if defaut is None:
        raise Refus(f"aucune règle par défaut {_libelle_cle(cle)}")
    etat = etat_regle_defaut(defaut, regles, retirees)
    if etat == "remplacee":
        raise Refus(
            "ce groupe a sa propre règle pour cette clé, et c'est elle qui vaut ; retirez-la d'abord "
            "(« retirer ») si la carte ne doit plus apparaître"
        )
    if etat == "retiree":
        raise Refus(f"« {_libelle_cle(cle)} » est déjà retirée pour ce groupe")
    retirees.append(retrait_de(defaut))
    return (f"Règle par défaut retirée pour ce groupe : {_libelle_cle(cle)} "
            "(elle vaut toujours pour les autres groupes)"), []


def _retablir_regle_defaut(geste, regles, retirees, catalogue):
    cle = _cle_du_geste(geste)
    if not any(cle_regle(r) == cle for r in retirees):
        raise Refus(f"« {_libelle_cle(cle)} » n'est pas retirée pour ce groupe")
    _oter_retrait(retirees, cle)
    avertissements = []
    if _regle_de_cle(catalogue.regles_defaut, cle) is None:
        avertissements.append("cette règle par défaut n'existe plus : le retrait était sans objet")
    return f"Règle par défaut rétablie pour ce groupe : {_libelle_cle(cle)}", avertissements


# ── Représentation demandée par un geste ─────────────────────────────────────


def _mode_implicite(demandee):
    if "seuils" in demandee or "sens" in demandee:
        return "seuils"
    if any(cle in demandee for cle in ("min", "max", "inverse")):
        return "numerique"
    if "ordre" in demandee or "hors_echelle" in demandee:
        return "liste"
    return None


def _representation_demandee(demandee, depart, modes, nom, type_donnee):
    """La représentation de départ, complétée par ce que le geste demande.

    Un geste peut ne donner qu'une partie : `{"inverse": true}` inverse
    l'échelle en place, `{"ordre": [...]}` réordonne sans toucher au reste —
    sauf à sortir de « hors échelle » ce qui vient d'être placé sur l'échelle.
    """
    if not demandee:
        return depart
    mode = demandee.get("mode") or _mode_implicite(demandee) or (depart or {}).get("mode")
    if mode not in modes:
        attendus = " ou ".join(f"« {m} »" for m in modes)
        raise Refus(f"« {nom} » ({libelle_type(type_donnee)}) se représente en {attendus}, pas en « {mode} »")
    etrangeres = [cle for cle in demandee if cle not in CLES_REPRESENTATION[mode]]
    if etrangeres:
        raise Refus(f"{_liste_courte(etrangeres)} ne valent pas pour une représentation « {mode} »")
    resultat = copy.deepcopy(depart) if (depart or {}).get("mode") == mode else _depart_du_mode(mode, depart)
    for cle, valeur in demandee.items():
        if cle != "mode":
            resultat[cle] = copy.deepcopy(valeur)
    resultat["mode"] = mode
    if mode == "liste":
        if "ordre" in demandee and "hors_echelle" not in demandee:
            resultat["hors_echelle"] = [v for v in resultat.get("hors_echelle") or [] if v not in demandee["ordre"]]
        elif "hors_echelle" in demandee and "ordre" not in demandee:
            resultat["ordre"] = [v for v in resultat.get("ordre") or [] if v not in demandee["hors_echelle"]]
    manquantes = [cle for cle in CLES_REPRESENTATION[mode] if cle not in resultat]
    if manquantes:
        raise Refus(f"représentation « {mode} » incomplète : il manque {_liste_courte(manquantes)}")
    return {cle: resultat[cle] for cle in CLES_REPRESENTATION[mode]}


def _depart_du_mode(mode, depart):
    """Un point de départ quand le geste change de mode sans tout donner."""
    if mode == "numerique":
        return {"mode": "numerique", "min": 1, "max": 4, "inverse": False}
    if mode == "liste":
        return {"mode": "liste", "ordre": [], "hors_echelle": []}
    return {"mode": "seuils", "seuils": list(SEUILS_PAR_DEFAUT), "sens": "direct"}


# ── Gestes sur les données affichées ─────────────────────────────────────────


class _EtatDonnees:
    def __init__(self, bloc):
        bloc = bloc if isinstance(bloc, dict) else {}
        self.donnees = [d for d in bloc.get("donnees") or [] if isinstance(d, dict)]
        self.categories = [{"nom": _texte(c.get("nom"))} for c in bloc.get("categories") or []
                           if isinstance(c, dict) and _texte(c.get("nom"))]
        self.retirees = [n for n in bloc.get("defaut_retirees") or [] if isinstance(n, str)]

    def bloc(self):
        return {"categories": self.categories, "donnees": self.donnees, "defaut_retirees": self.retirees}

    def donnee(self, nom):
        return next((d for d in self.donnees if d.get("nom") == nom), None)

    def declarees(self):
        return [c["nom"] for c in self.categories]


def appliquer_gestes_donnees(template, gestes, catalogue):
    """Applique des gestes aux données affichées d'un template de page carte. Rend un `Bilan`."""
    nouveau = copy.deepcopy(template) if isinstance(template, dict) else {}
    etat = _EtatDonnees(nouveau.get("donnees_batiments"))
    bilan = Bilan(template=nouveau)

    faire = {
        "afficher": _afficher,
        "retirer": _retirer_donnee,
        "retirer_defaut": _retirer_donnee_defaut,
        "retablir_defaut": _retablir_donnee_defaut,
        "ordonner": _ordonner_donnees,
        "ordonner_categories": _ordonner_categories,
        "renommer_categorie": _renommer_categorie,
        "supprimer_categorie": _supprimer_categorie,
    }
    for rang, geste in enumerate((gestes or [])[:MAX_GESTES]):
        nature = geste.get("geste") if isinstance(geste, dict) else None
        try:
            if nature not in faire:
                raise Refus(f"geste inconnu « {nature} » ; gestes possibles : {', '.join(GESTES_DONNEES)}")
            changement, avertissements = faire[nature](geste, etat, catalogue)
        except Refus as refus:
            bilan.refus.append({"geste": rang, "motif": str(refus)})
            continue
        bilan.changements.append(changement)
        bilan.avertissements += avertissements

    if len(gestes or []) > MAX_GESTES:
        bilan.refus.append({"geste": MAX_GESTES, "motif": f"plus de {MAX_GESTES} gestes : la suite n'a pas été lue"})

    if bilan.changements:
        nouveau["donnees_batiments"] = etat.bloc()
    return bilan


def _elements_du_catalogue(methodes, nom):
    """`[(nature, élément, méthode)]` pour un nom, indicateurs d'abord, dans l'ordre des méthodes."""
    trouves = []
    for methode in methodes or []:
        for indicateur in methode.get("indicateurs") or []:
            if indicateur.get("name") == nom:
                trouves.append(("indicateur", indicateur, methode))
        for entree in methode.get("entrees") or []:
            if entree.get("name") == nom:
                trouves.append(("entree", entree, methode))
    return trouves


def _noms_du_catalogue(methodes):
    noms = []
    for methode in methodes or []:
        for element in (methode.get("indicateurs") or []) + (methode.get("entrees") or []):
            if element.get("name") and element["name"] not in noms:
                noms.append(element["name"])
    return noms


def _nom(geste):
    nom = _texte(geste.get("nom"))
    if not nom:
        raise Refus("ce geste nomme la donnée visée (« nom »)")
    return nom


def _defaut(catalogue, nom):
    return next((d for d in catalogue.donnees_defaut if isinstance(d, dict) and d.get("nom") == nom), None)


def _afficher(geste, etat, catalogue):
    nom = _nom(geste)
    trouves = _elements_du_catalogue(catalogue.methodes, nom)
    if not trouves:
        raise Refus(
            f"« {nom} » n'est dans aucune méthode de ce groupe{_suggestion(nom, _noms_du_catalogue(catalogue.methodes))}"
        )
    nature = geste.get("nature")
    if nature:
        trouves = [t for t in trouves if t[0] == nature]
        if not trouves:
            raise Refus(f"« {nom} » n'est pas {'un indicateur' if nature == 'indicateur' else 'une entrée'} "
                        "des méthodes de ce groupe")
    elif len({t[0] for t in trouves}) > 1:
        raise Refus(f"« {nom} » est à la fois une entrée et un indicateur : précisez « nature »")
    nature, element, methode = trouves[0]
    type_donnee = element.get("type") or ""
    modes = modes_possibles(type_donnee)
    if not modes:
        raise Refus(
            f"« {nom} » est un texte : seuls un nombre ou une liste de possibilités colorent les "
            "bâtiments — un texte se lit dans les bulles"
        )

    existante = etat.donnee(nom)
    defaut = _defaut(catalogue, nom)
    if existante is not None:
        donnee = copy.deepcopy(existante)
    elif defaut is not None:
        donnee = copy.deepcopy(defaut)
    else:
        donnee = donnee_proposee(element, nature, methode)
    donnee.update(nom=nom, nature=nature, type=type_donnee)
    avertissements = []
    actuelle = donnee.get("representation")
    if isinstance(actuelle, dict) and actuelle.get("mode") not in modes:
        donnee.pop("representation", None)
        avertissements.append(f"la représentation de « {nom} » ne convenait plus à son type : elle est reproposée")

    if "categorie" in geste:
        categorie = _texte(geste.get("categorie"))
        if categorie and categorie != AUTRES:
            donnee["categorie"] = categorie
        else:
            donnee.pop("categorie", None)
    if "libelle" in geste:
        libelle = _texte(geste.get("libelle"))
        if libelle and libelle != nom:
            donnee["libelle"] = libelle
        else:
            donnee.pop("libelle", None)
    if geste.get("representation"):
        _representation_donnee(geste["representation"], donnee, element, modes)

    if nature == "entree" and not donnee.get("representation"):
        # Une entrée n'a pas de seuils de méthode à suivre : sa représentation
        # est toujours écrite, comme le fait l'éditeur.
        proposee = representation_proposee_donnee(type_donnee)
        if proposee:
            donnee["representation"] = proposee

    erreurs, avert = verifier_donnees({"donnees_batiments": {"donnees": [donnee]}})
    chemin = "$.donnees_batiments.donnees[0]"
    if erreurs:
        raise Refus(" ; ".join(_sans_chemin(e, chemin) for e in erreurs))
    avertissements += [_sans_chemin(a, chemin) for a in avert]

    if existante is not None:
        etat.donnees[etat.donnees.index(existante)] = donnee
        quoi = "Donnée modifiée"
    else:
        etat.donnees.append(donnee)
        quoi = ("Donnée personnalisée (elle remplace la valeur par défaut pour ce groupe)"
                if defaut is not None else "Donnée affichée")
    if defaut is not None and nom in etat.retirees:
        etat.retirees.remove(nom)
    return f"{quoi} : « {libelle_donnee(donnee)} » ({_resume_donnee(donnee)})", avertissements


def _representation_donnee(demandee, donnee, meta, modes):
    """Applique la représentation demandée. `methode` : suivre les seuils de la méthode."""
    nom = donnee["nom"]
    actuelle = donnee.get("representation")
    mode = demandee.get("mode") or _mode_implicite(demandee) or (actuelle or {}).get("mode")
    if mode == "methode":
        if donnee["nature"] != "indicateur" or "seuils" not in modes:
            raise Refus(f"« {nom} » n'a pas de seuils de méthode à suivre : seul un indicateur numérique en a")
        if len(demandee) > 1:
            raise Refus("« methode » suit les seuils de la méthode : il ne prend pas d'autre réglage")
        donnee.pop("representation", None)
        return
    if mode is None:
        # Indicateur qui suit sa méthode, et geste vide : rien à changer.
        return
    if mode not in modes:
        attendus = " ou ".join(f"« {m} »" for m in modes)
        raise Refus(f"« {nom} » ({libelle_type(donnee['type'])}) se représente en {attendus}, pas en « {mode} »")
    if isinstance(actuelle, dict) and actuelle.get("mode") == mode:
        depart = actuelle
    elif mode == "seuils":
        # On part des seuils de la méthode : c'est ce qu'on surcharge.
        depart = seuils_de_la_methode(meta) or {
            "mode": "seuils", "seuils": list(SEUILS_PAR_DEFAUT),
            "sens": "indirect" if (meta or {}).get("sens") == "indirect" else "direct",
        }
    elif mode == "numerique":
        depart = {"mode": "numerique", "min": 1, "max": 4, "inverse": (meta or {}).get("sens") == "indirect"}
    else:
        depart = representation_proposee_donnee(donnee["type"]) or _depart_du_mode(mode, None)
    donnee["representation"] = _representation_demandee(
        dict(demandee, mode=mode), depart, modes, nom, donnee["type"]
    )


def _resume_couleurs(donnee):
    representation = donnee.get("representation")
    if not representation:
        return "seuils de la méthode"
    if representation.get("mode") == "seuils":
        return f"seuils {representation.get('seuils')}, sens {representation.get('sens')}"
    if representation.get("mode") == "numerique":
        return (f"échelle {representation.get('min')} → {representation.get('max')}"
                + (" inversée" if representation.get("inverse") else ""))
    return f"liste de {len(representation.get('ordre') or [])} valeur(s) sur l'échelle"


def _resume_donnee(donnee):
    return f"catégorie {categorie_de(donnee)}, couleurs : {_resume_couleurs(donnee)}"


def _retirer_donnee(geste, etat, catalogue):
    nom = _nom(geste)
    existante = etat.donnee(nom)
    defaut = _defaut(catalogue, nom)
    if existante is None:
        if defaut is not None:
            raise Refus(
                f"« {nom} » est une valeur par défaut, pas une donnée de ce groupe : pour ne plus "
                "l'afficher ici, retirez-la pour ce groupe (« retirer_defaut »)"
            )
        raise Refus(f"ce groupe n'affiche pas « {nom} »")
    etat.donnees.remove(existante)
    avertissements = []
    if defaut is not None and nom not in etat.retirees:
        avertissements.append(
            f"la valeur par défaut « {libelle_donnee(defaut)} » s'affichera de nouveau pour ce groupe ; "
            "retirez-la aussi (« retirer_defaut ») si elle ne doit plus apparaître"
        )
    return f"Donnée retirée de la liste : « {libelle_donnee(existante)} »", avertissements


def _retirer_donnee_defaut(geste, etat, catalogue):
    nom = _nom(geste)
    defaut = _defaut(catalogue, nom)
    if defaut is None:
        raise Refus(f"« {nom} » n'est pas une valeur par défaut")
    if etat.donnee(nom) is not None:
        raise Refus(
            f"ce groupe affiche « {nom} » avec son propre réglage, et c'est lui qui vaut ; retirez-le "
            "d'abord (« retirer ») si la donnée ne doit plus apparaître"
        )
    if nom in etat.retirees:
        raise Refus(f"« {nom} » est déjà retirée pour ce groupe")
    etat.retirees.append(nom)
    return (f"Valeur par défaut retirée pour ce groupe : « {libelle_donnee(defaut)} » "
            "(elle vaut toujours pour les autres groupes)"), []


def _retablir_donnee_defaut(geste, etat, catalogue):
    nom = _nom(geste)
    if nom not in etat.retirees:
        raise Refus(f"« {nom} » n'est pas retirée pour ce groupe")
    etat.retirees.remove(nom)
    avertissements = []
    if _defaut(catalogue, nom) is None:
        avertissements.append("cette valeur par défaut n'existe plus : le retrait était sans objet")
    return f"Valeur par défaut rétablie pour ce groupe : « {nom} »", avertissements


def _ordonner_donnees(geste, etat, catalogue):
    """Les données nommées prennent cet ordre, aux places qu'elles occupaient."""
    noms = [_texte(n) for n in geste.get("noms") or [] if _texte(n)]
    if not noms:
        raise Refus("« ordonner » prend la liste des données dans l'ordre voulu (« noms »)")
    if len(set(noms)) != len(noms):
        raise Refus("une donnée y figure deux fois")
    inconnues = [n for n in noms if etat.donnee(n) is None]
    if inconnues:
        raise Refus(
            f"{_liste_courte(inconnues)} : pas des données de ce groupe ; une valeur par défaut se "
            "range en la personnalisant d'abord (« afficher »)"
        )
    places = sorted(etat.donnees.index(etat.donnee(n)) for n in noms)
    ordonnees = [etat.donnee(n) for n in noms]
    for place, donnee in zip(places, ordonnees):
        etat.donnees[place] = donnee
    return f"Ordre des données : {', '.join(libelle_donnee(d) for d in ordonnees)}", []


def _ordonner_categories(geste, etat, catalogue):
    noms = []
    for brut in geste.get("categories") or []:
        nom = _texte(brut)
        if nom and nom != AUTRES and nom not in noms:
            noms.append(nom)
    if not noms:
        raise Refus("« ordonner_categories » prend la liste des catégories dans l'ordre voulu (« categories »)")
    oubliees = [c for c in etat.declarees() if c not in noms]
    etat.categories = [{"nom": nom} for nom in noms]
    avertissements = []
    if oubliees:
        avertissements.append(
            f"{_liste_courte(oubliees)} ne sont plus déclarées : si des données les portent encore, "
            "elles viennent après les catégories déclarées"
        )
    return f"Ordre des catégories : {', '.join(noms)}, puis {AUTRES}", avertissements


def _categories_visibles(etat, catalogue):
    bloc = etat.bloc()
    return categories_effectives(bloc, donnees_effectives(bloc, catalogue.donnees_defaut))


def _renommer_categorie(geste, etat, catalogue):
    """Renomme pour ce groupe : sa déclaration et ses données. Une donnée par défaut
    garde la catégorie de son auteur, comme dans l'éditeur."""
    ancien = _texte(geste.get("ancien"))
    nouveau = _texte(geste.get("nouveau"))
    if not ancien or not nouveau:
        raise Refus("« renommer_categorie » prend « ancien » et « nouveau »")
    if nouveau == AUTRES or ancien == AUTRES:
        raise Refus(f"« {AUTRES} » est la catégorie des données sans catégorie : elle ne se renomme pas")
    if ancien not in _categories_visibles(etat, catalogue):
        raise Refus(f"« {ancien} » n'est pas une catégorie de la liste ; catégories : "
                    f"{_liste_courte(_categories_visibles(etat, catalogue))}")
    if nouveau == ancien:
        raise Refus("le nouveau nom est l'ancien")
    declarees = etat.declarees()
    if ancien in declarees:
        etat.categories = [{"nom": nouveau if c == ancien else c} for c in declarees]
    elif nouveau not in declarees:
        etat.categories.append({"nom": nouveau})
    # Deux catégories du même nom après renommage : on n'en garde qu'une déclaration.
    etat.categories = [{"nom": n} for n in dict.fromkeys(c["nom"] for c in etat.categories)]
    for donnee in etat.donnees:
        if categorie_de(donnee) == ancien:
            donnee["categorie"] = nouveau
    avertissements = []
    if any(categorie_de(d) == ancien and d.get("origine") == "defaut"
           for d in donnees_effectives(etat.bloc(), catalogue.donnees_defaut)):
        avertissements.append(
            f"des valeurs par défaut portent « {ancien} » : elles la gardent, et la catégorie reste "
            "visible sous son ancien nom ; personnalisez-les pour les déplacer"
        )
    return f"Catégorie renommée : « {ancien} » → « {nouveau} »", avertissements


def _supprimer_categorie(geste, etat, catalogue):
    nom = _texte(geste.get("nom"))
    if not nom or nom == AUTRES:
        raise Refus(f"« supprimer_categorie » nomme une catégorie autre que « {AUTRES} » (« nom »)")
    declaree = nom in etat.declarees()
    portees = [d for d in etat.donnees if categorie_de(d) == nom]
    if not declaree and not portees:
        raise Refus(f"ni ce groupe ni ses données ne déclarent « {nom} »")
    for donnee in portees:
        donnee.pop("categorie", None)
    etat.categories = [c for c in etat.categories if c["nom"] != nom]
    avertissements = []
    if any(categorie_de(d) == nom and d.get("origine") == "defaut"
           for d in donnees_effectives(etat.bloc(), catalogue.donnees_defaut)):
        avertissements.append(
            f"des valeurs par défaut portent « {nom} » : la catégorie reste visible pour elles"
        )
    deplacees = f" ; {len(portees)} donnée(s) passent dans « {AUTRES} »" if portees else ""
    return f"Catégorie supprimée : « {nom} »{deplacees}", avertissements


# ── Lectures, pour répondre aux questions ────────────────────────────────────


def manques_de_regle(regle, catalogue):
    """Pourquoi « Appliquer » ignorerait cette règle pour ce groupe. Vide : elle s'applique."""
    manques = []
    source, cible = _texte(regle.get("source")), _texte(regle.get("cible"))
    if not source:
        manques.append("aucun fond choisi")
    elif source not in catalogue.fonds:
        manques.append(f"le fond « {source} » n'existe plus")
    if not _texte(regle.get("attribut")):
        manques.append("aucun attribut choisi")
    if not cible:
        # Une règle qui n'écrit rien n'a pas de donnée à vérifier : elle affiche.
        return manques
    type_cible = regle.get("type_cible") or ""
    if (regle.get("representation") or {}).get("mode") != mode_attendu(type_cible):
        manques.append("la représentation ne correspond pas au type de la donnée")
    if catalogue.entrees:
        if cible not in catalogue.entrees:
            manques.append(f"« {cible} » n'existe pas dans ce groupe")
        elif catalogue.entrees[cible] != type_cible:
            manques.append(f"le type de « {cible} » a changé depuis le réglage : la règle est à reprendre")
    return manques


def vue_regles(template, catalogue):
    """Les cartes de la liste de ce groupe — une par règle —, et les règles par
    défaut avec leur état.

    `carte` est le nom sous lequel la règle apparaît dans la liste de la page
    carte : le sien, sinon le nom provisoire que la liste lui donne.
    """
    template = template if isinstance(template, dict) else {}
    regles = [r for r in template.get("regles") or [] if isinstance(r, dict)]
    retirees = [r for r in template.get("regles_defaut_retirees") or [] if isinstance(r, dict)]
    effectives = regles_effectives(regles, catalogue.regles_defaut, retirees)
    noms = {id(e["regle"]): e["nom"] for e in entrees_de_la_liste(effectives)}

    def nom_de(regle):
        return noms.get(id(regle)) or _texte(regle.get("nom")) or nom_provisoire(regle, effectives)

    du_groupe = [_resume_regle(r, catalogue, nom_de(r),
                               remplace=_regle_de_cle(catalogue.regles_defaut, cle_regle(r)) is not None)
                 for r in regles]
    par_defaut = []
    for defaut in catalogue.regles_defaut:
        if not isinstance(defaut, dict):
            continue
        resume = _resume_regle(defaut, catalogue, nom_de(defaut))
        resume["etat"] = etat_regle_defaut(defaut, regles, retirees)
        par_defaut.append(resume)
    return {"regles_du_groupe": du_groupe, "regles_par_defaut": par_defaut,
            "retraits": [dict(r) for r in retirees]}


def _resume_regle(regle, catalogue, carte, remplace=False):
    resume = {
        "carte": carte,
        "nom_choisi": bool(_texte(regle.get("nom"))),
        "source": regle.get("source"),
        "attribut": regle.get("attribut"),
        "cible": regle.get("cible") or None,
        "type_cible": libelle_type(regle.get("type_cible") or ""),
        "correspondances": len(regle.get("correspondances") or []),
        "ignorees": sum(1 for c in regle.get("correspondances") or [] if c.get("ecrite") is None),
        "representation": regle.get("representation"),
        "manques": manques_de_regle(regle, catalogue),
    }
    if remplace:
        resume["remplace_une_regle_par_defaut"] = True
    return resume


def analyse_attribut(profil, type_cible=None, regle=None, *, max_valeurs=80):
    """Les valeurs d'un attribut, et ce qu'une règle vers `type_cible` en écrirait."""
    profil = profil if isinstance(profil, dict) else {}
    distinctes = profil.get("distinctes") or []
    analyse = {
        "presents": profil.get("presents"),
        "absents": profil.get("absents"),
        "min": profil.get("min"),
        "max": profil.get("max"),
        "valeurs_distinctes": len(distinctes),
        "liste_complete": bool(profil.get("distinctes_completes")),
    }
    if not type_cible:
        analyse["valeurs"] = [{"lue": lue, "n": n} for lue, n in distinctes[:max_valeurs]]
        analyse["tronque"] = len(distinctes) > max_valeurs
        return analyse

    lues = [lue for lue, _n in distinctes]
    proposees = correspondances_proposees(lues, type_cible)
    suggestion = {c["lue"]: c["ecrite"] for c in proposees}
    regle = regle or {"type_cible": type_cible, "cible": "?", "correspondances": []}
    valeurs = []
    for lue, n in distinctes[:max_valeurs]:
        ecrite, motif = valeur_ecrite(regle, lue)
        ligne = {"lue": lue, "n": n, "ecrite": ecrite}
        if motif:
            ligne["ignoree"] = motif
        if lue in suggestion:
            ligne["proposee"] = suggestion[lue]
        valeurs.append(ligne)
    analyse.update(
        type_cible=libelle_type(type_cible),
        possibilites=valeurs_du_type(type_cible),
        valeurs=valeurs,
        tronque=len(distinctes) > max_valeurs,
        representation_proposee=representation_proposee_regle(type_cible, profil, proposees),
    )
    return analyse


def vue_donnees(template, catalogue):
    """Ce que la liste « paramètre affiché » propose à ce groupe, et d'où chaque donnée vient."""
    bloc = (template or {}).get("donnees_batiments") if isinstance(template, dict) else None
    bloc = bloc if isinstance(bloc, dict) else {}
    effectives = donnees_effectives(bloc, catalogue.donnees_defaut)
    types = {}
    for methode in catalogue.methodes:
        for element in (methode.get("indicateurs") or []) + (methode.get("entrees") or []):
            types.setdefault(element.get("name"), element.get("type") or "")
    categories = categories_effectives(bloc, effectives)
    par_categorie = []
    for categorie in categories:
        donnees = [_resume_affichee(d, types if catalogue.methodes else None)
                   for d in effectives if categorie_de(d) == categorie]
        if donnees:
            par_categorie.append({"categorie": categorie, "donnees": donnees})
    defauts = []
    for defaut in catalogue.donnees_defaut:
        if isinstance(defaut, dict):
            defauts.append({"nom": defaut.get("nom"), "libelle": libelle_donnee(defaut),
                            "etat": etat_donnee_defaut(defaut, bloc)})
    apercu = {}
    if catalogue.methodes and effectives:
        finaux = [i["name"] for m in catalogue.methodes for i in m.get("indicateurs") or [] if i.get("final")]
        apercu["toutes méthodes"] = len(donnees_disponibles(effectives, -1, [], finaux))
        for methode in catalogue.methodes:
            n = len(donnees_disponibles(
                effectives, methode.get("id", 0),
                [e.get("name") for e in methode.get("entrees") or []],
                [i.get("name") for i in methode.get("indicateurs") or []],
            ))
            if n:
                apercu[methode.get("nom")] = n
    return {
        "reglee": bool(bloc.get("donnees") or bloc.get("defaut_retirees") or bloc.get("categories")),
        "categories_declarees": [c.get("nom") for c in bloc.get("categories") or [] if isinstance(c, dict)],
        "par_categorie": par_categorie,
        "valeurs_par_defaut": defauts,
        "proposees_par_methode": apercu,
    }


def _resume_affichee(donnee, types):
    resume = {
        "nom": donnee.get("nom"),
        "nature": donnee.get("nature"),
        "origine": donnee.get("origine"),
        "couleurs": _resume_couleurs(donnee),
    }
    if _texte(donnee.get("libelle")):
        resume["libelle"] = donnee["libelle"]
    manques = []
    if types is not None:
        actuel = types.get(donnee.get("nom"))
        if actuel is None:
            manques.append("n'est dans aucune méthode du groupe")
        elif actuel != donnee.get("type"):
            manques.append("son type a changé depuis le réglage : sa représentation est à reprendre")
    if manques:
        resume["manques"] = manques
    return resume
