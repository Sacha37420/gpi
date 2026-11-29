"""Logigrammes : une grammaire fermee, et une disposition **calculee**.

Il n'existe aucun parametre de coordonnee. C'est l'interdit cartographique
applique au dessin : un agent qui place ses boites a la main produit des
chevauchements que rien ne signale, et un schema illisible ressemble exactement
a un schema lisible tant qu'on ne l'ouvre pas.

La chaine de disposition, dans l'ordre :

1. **rangs** par plus long chemin sur le sous-graphe acyclique ;
2. **ordre** a l'interieur d'un rang, par barycentre itere -- une reduction de
   croisements suffisante, pas un Sugiyama complet. Quand des couloirs sont
   declares, c'est le couloir qui decide de la colonne : une responsabilite ne se
   deplace pas pour faire joli ;
3. **noeuds fictifs** pour les aretes qui sautent un rang, sans quoi elles
   traverseraient les boites ;
4. **routage orthogonal**, les aretes `retour` renvoyees sur la marge.

Trois refus qui ne se contournent pas, et une raison pour chacun :

* une arete qui **remonte sans etre declaree `retour`** : le cycle est nomme. Un
  logigramme qui boucle est normal ; un logigramme qui boucle sans le dire est
  un dessin dont la disposition part en vrille sans explication ;
* une **decision dont les branches ne portent pas de libelle** : deviner laquelle
  est « oui » est exactement ce que ce module ne fait pas ;
* un **identifiant inconnu** dans une arete : les identifiants reels sont listes.

Le reste est rapporte sans bloquer : decision a une seule sortie, noeud
inatteignable, noeud sans issue. Ce sont des defauts de redaction, pas des
impossibilites de dessin.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ..errors import FigureError
from . import svg as svg_tools
from .spec import check_flow_direction, check_flow_shape
from .theme import MARGE, TAILLE_NOTE, TAILLE_TEXTE, TAILLE_TITRE, couleur_serie

#: Geometrie d'une boite. Fixe plutot que proportionnelle au texte : des boites
#: de largeurs differentes sur un meme rang se lisent comme une hierarchie qui
#: n'existe pas.
LARGEUR_NOEUD = 190.0
HAUTEUR_MIN = 54.0
INTERLIGNE = 17.0
ESPACE_X = 46.0
ESPACE_Y = 58.0

#: Largeur de la marge droite ou passent les retours. Une arete de retour qui
#: traverserait le schema serait illisible ; sur le cote, elle se suit.
MARGE_RETOURS = 34.0

#: Au-dela, la reduction de croisements ne gagne plus rien de mesurable.
_PASSES_BARYCENTRE = 6


@dataclass
class Noeud:
    """Un noeud place. `fictif` marque les relais d'aretes longues."""

    identifiant: str
    forme: str
    libelle: str
    couloir: str = ""
    rang: int = 0
    ordre: int = 0
    x: float = 0.0
    y: float = 0.0
    largeur: float = LARGEUR_NOEUD
    hauteur: float = HAUTEUR_MIN
    lignes: list[str] = field(default_factory=list)
    fictif: bool = False

    @property
    def centre_x(self) -> float:
        return self.x + self.largeur / 2

    @property
    def centre_y(self) -> float:
        return self.y + self.hauteur / 2


@dataclass
class Arete:
    de: str
    vers: str
    libelle: str = ""
    retour: bool = False


# ------------------------------------------------------------------ validation


def check_graphe(noeuds: Any, aretes: Any, *, max_noeuds: int, max_aretes: int) -> tuple[
    list[Noeud], list[Arete]
]:
    """Valide la grammaire et rend les structures. Aucun dessin ici."""
    if not isinstance(noeuds, list) or not noeuds:
        raise FigureError(
            "`noeuds` doit etre une liste d'au moins un noeud : "
            "[{'id': ..., 'type': 'action', 'libelle': ...}]."
        )
    if len(noeuds) > max_noeuds:
        raise FigureError(
            f"{len(noeuds)} noeuds demandes, au-dela du plafond de {max_noeuds}. "
            "Un logigramme de cette taille ne se lit plus : decoupe-le en "
            "sous-processus."
        )
    if not isinstance(aretes, list):
        raise FigureError("`aretes` doit etre une liste.")
    if len(aretes) > max_aretes:
        raise FigureError(
            f"{len(aretes)} aretes demandees, au-dela du plafond de {max_aretes}."
        )

    construits: list[Noeud] = []
    vus: set[str] = set()
    for rang, brut in enumerate(noeuds, start=1):
        if not isinstance(brut, dict):
            raise FigureError(f"Le noeud {rang} n'est pas un objet.")
        identifiant = str(brut.get("id") or "").strip()
        if not identifiant:
            raise FigureError(f"Le noeud {rang} n'a pas d'identifiant (`id`).")
        if identifiant in vus:
            raise FigureError(
                f"Identifiant de noeud en double : {identifiant!r}. Une arete ne saurait "
                "pas lequel des deux elle designe."
            )
        vus.add(identifiant)
        libelle = str(brut.get("libelle") or "").strip()
        if not libelle:
            raise FigureError(f"Le noeud {identifiant!r} n'a pas de libelle.")
        construits.append(
            Noeud(
                identifiant=identifiant,
                forme=check_flow_shape(brut.get("type")),
                libelle=libelle,
                couloir=str(brut.get("couloir") or "").strip(),
            )
        )

    liens: list[Arete] = []
    for rang, brut in enumerate(aretes, start=1):
        if not isinstance(brut, dict):
            raise FigureError(f"L'arete {rang} n'est pas un objet.")
        de = str(brut.get("de") or "").strip()
        vers = str(brut.get("vers") or "").strip()
        for role, valeur in (("de", de), ("vers", vers)):
            if valeur not in vus:
                raise FigureError(
                    f"L'arete {rang} designe un noeud inconnu en `{role}` : {valeur!r}. "
                    f"Identifiants reels : {', '.join(sorted(vus))}."
                )
        liens.append(
            Arete(
                de=de,
                vers=vers,
                libelle=str(brut.get("libelle") or "").strip(),
                retour=bool(brut.get("retour")),
            )
        )

    _check_decisions(construits, liens)
    return construits, liens


def _check_decisions(noeuds: list[Noeud], aretes: list[Arete]) -> None:
    """Une branche de decision sans libelle est illisible, et ne se devine pas."""
    par_id = {noeud.identifiant: noeud for noeud in noeuds}
    manquantes: list[str] = []
    for arete in aretes:
        depart = par_id[arete.de]
        if depart.forme == "decision" and not arete.libelle:
            manquantes.append(f"{arete.de} -> {arete.vers}")
    if manquantes:
        raise FigureError(
            "Branche(s) de decision sans libelle : "
            f"{', '.join(manquantes)}. Une branche « oui / non » sans etiquette est "
            "illisible, et deviner laquelle est laquelle n'est pas le role de ce "
            "module. Donne un `libelle` a chaque arete partant d'une decision."
        )


# --------------------------------------------------------------------- rangs


def assigner_rangs(noeuds: list[Noeud], aretes: list[Arete]) -> list[str]:
    """Rangs par plus long chemin, et **refus** d'un cycle non declare.

    Les aretes `retour` sont retirees du graphe avant le calcul : c'est
    precisement ce que leur declaration signifie. Ce qui boucle malgre elles est
    un cycle que l'agent n'a pas vu, et il vaut mieux le lui nommer que de
    produire une disposition arbitraire.
    """
    par_id = {noeud.identifiant: noeud for noeud in noeuds}
    avant: dict[str, list[str]] = {noeud.identifiant: [] for noeud in noeuds}
    apres: dict[str, list[str]] = {noeud.identifiant: [] for noeud in noeuds}
    for arete in aretes:
        if arete.retour:
            continue
        avant[arete.vers].append(arete.de)
        apres[arete.de].append(arete.vers)

    # Tri topologique (Kahn). Ce qui reste a la fin appartient a un cycle.
    restants = {identifiant: len(sources) for identifiant, sources in avant.items()}
    file = [identifiant for identifiant, compte in restants.items() if compte == 0]
    ordre: list[str] = []
    while file:
        courant = file.pop(0)
        ordre.append(courant)
        for suivant in apres[courant]:
            restants[suivant] -= 1
            if restants[suivant] == 0:
                file.append(suivant)

    if len(ordre) < len(noeuds):
        cycle = sorted(set(par_id) - set(ordre))
        raise FigureError(
            f"Cycle non declare entre : {', '.join(cycle)}. Un logigramme qui boucle est "
            "normal, mais l'arete qui revient en arriere doit porter `'retour': true` : "
            "sans cela la disposition n'a pas d'ordre a suivre. Marque l'arete de "
            "retour et relance."
        )

    for identifiant in ordre:
        sources = avant[identifiant]
        par_id[identifiant].rang = (
            0 if not sources else max(par_id[source].rang for source in sources) + 1
        )
    return ordre


# --------------------------------------------------------------------- ordre


def ordonner(noeuds: list[Noeud], aretes: list[Arete]) -> None:
    """Ordre a l'interieur de chaque rang.

    Deux regimes, et le premier prime : **quand des couloirs sont declares, c'est
    le couloir qui decide de la colonne**. Une responsabilite ne se deplace pas
    pour reduire des croisements -- ce serait un schema plus joli et faux.
    """
    couloirs = _couloirs(noeuds)
    par_rang: dict[int, list[Noeud]] = {}
    for noeud in noeuds:
        par_rang.setdefault(noeud.rang, []).append(noeud)

    if couloirs:
        for rang in par_rang.values():
            rang.sort(key=lambda n: (couloirs.index(n.couloir), n.identifiant))
            for position, noeud in enumerate(rang):
                noeud.ordre = couloirs.index(noeud.couloir)
                _ = position
        return

    for rang in par_rang.values():
        for position, noeud in enumerate(rang):
            noeud.ordre = position

    voisins = _voisinage(aretes)
    for passe in range(_PASSES_BARYCENTRE):
        rangs = sorted(par_rang)
        if passe % 2:
            rangs.reverse()
        for rang in rangs:
            groupe = par_rang[rang]
            positions = {n.identifiant: n.ordre for n in noeuds}
            groupe.sort(key=lambda n: _barycentre(n, voisins, positions))
            for position, noeud in enumerate(groupe):
                noeud.ordre = position


def _couloirs(noeuds: list[Noeud]) -> list[str]:
    """Couloirs declares, dans leur ordre d'apparition. Vide si aucun."""
    ordre: list[str] = []
    for noeud in noeuds:
        if noeud.couloir and noeud.couloir not in ordre:
            ordre.append(noeud.couloir)
    if not ordre:
        return []
    # Un noeud sans couloir dans un schema qui en declare : il lui en faut un,
    # sinon sa colonne serait choisie au hasard.
    sans = [n.identifiant for n in noeuds if not n.couloir]
    if sans:
        raise FigureError(
            f"Des couloirs sont declares, mais ces noeuds n'en ont pas : {', '.join(sans)}. "
            "Dans un logigramme de responsabilite, chaque etape appartient a quelqu'un."
        )
    return ordre


def _voisinage(aretes: list[Arete]) -> dict[str, list[str]]:
    voisins: dict[str, list[str]] = {}
    for arete in aretes:
        if arete.retour:
            continue
        voisins.setdefault(arete.de, []).append(arete.vers)
        voisins.setdefault(arete.vers, []).append(arete.de)
    return voisins


def _barycentre(noeud: Noeud, voisins: dict[str, list[str]], positions: dict[str, int]) -> float:
    lies = [positions[v] for v in voisins.get(noeud.identifiant, []) if v in positions]
    return sum(lies) / len(lies) if lies else float(noeud.ordre)


# ------------------------------------------------------------------ positions


def positionner(
    noeuds: list[Noeud],
    sens: str,
    *,
    lignes_de: Callable[[str], list[str]] | None = None,
) -> tuple[float, float, dict[str, float]]:
    """Place les boites et rend les dimensions de la toile.

    Rend aussi la position de chaque couloir, pour dessiner ses bandes : sans
    elles, un logigramme de responsabilite n'est qu'un logigramme.

    `lignes_de` remplace la coupe par defaut (`svg.couper`), qui recolle dans
    la derniere ligne ce qui depasse `lignes_max` -- juste pour un logigramme,
    ou le rapport de figure signale le debordement ; pas pour un appelant dont
    le texte fait foi ailleurs et qui veut des lignes tenant dans la boite.
    """
    for noeud in noeuds:
        noeud.lignes = (
            lignes_de(noeud.libelle)
            if lignes_de is not None
            else svg_tools.couper(noeud.libelle, LARGEUR_NOEUD - 24, TAILLE_TEXTE)
        )
        noeud.hauteur = max(HAUTEUR_MIN, 24 + INTERLIGNE * len(noeud.lignes))
        if noeud.forme == "decision":
            noeud.hauteur += 16  # un losange perd de la place sur ses pointes

    par_rang: dict[int, list[Noeud]] = {}
    for noeud in noeuds:
        par_rang.setdefault(noeud.rang, []).append(noeud)
    for groupe in par_rang.values():
        groupe.sort(key=lambda n: n.ordre)

    colonnes = max((len(groupe) for groupe in par_rang.values()), default=1)
    couloirs = _couloirs(noeuds)
    if couloirs:
        colonnes = len(couloirs)

    pas_x = LARGEUR_NOEUD + ESPACE_X
    hauteurs_de_rang = {
        rang: max(noeud.hauteur for noeud in groupe) for rang, groupe in par_rang.items()
    }

    y = MARGE + (36 if couloirs else 0)
    positions_y: dict[int, float] = {}
    for rang in sorted(par_rang):
        positions_y[rang] = y
        y += hauteurs_de_rang[rang] + ESPACE_Y

    for rang, groupe in par_rang.items():
        for index, noeud in enumerate(groupe):
            colonne = couloirs.index(noeud.couloir) if couloirs else index
            decalage = 0.0 if couloirs else (colonnes - len(groupe)) * pas_x / 2
            noeud.x = MARGE + decalage + colonne * pas_x
            noeud.y = positions_y[rang] + (hauteurs_de_rang[rang] - noeud.hauteur) / 2

    largeur = MARGE * 2 + colonnes * pas_x - ESPACE_X + MARGE_RETOURS
    hauteur = y - ESPACE_Y + MARGE
    bandes = {
        couloir: MARGE + index * pas_x for index, couloir in enumerate(couloirs)
    }
    if sens == "gauche_droite":
        largeur, hauteur = _pivoter(noeuds, largeur, hauteur)
        bandes = {}
    return largeur, hauteur, bandes


def _pivoter(noeuds: list[Noeud], largeur: float, hauteur: float) -> tuple[float, float]:
    """Bascule la disposition de haut-bas en gauche-droite.

    Un quart de tour applique aux positions plutot qu'une seconde chaine de
    disposition : deux chaines finiraient par diverger, et une divergence de
    disposition ne se voit pas en relecture de code -- elle se voit sur un
    schema, six mois plus tard.
    """
    for noeud in noeuds:
        noeud.x, noeud.y = noeud.y, noeud.x
    return hauteur, largeur


# ------------------------------------------------------------------ rapport


def croisements(noeuds: list[Noeud], aretes: list[Arete]) -> int:
    """Croisements restants entre rangs consecutifs.

    Un compte, pas une promesse : le barycentre reduit, il ne supprime pas. Le
    rendre permet de dire « ce schema a trois croisements » plutot que de laisser
    croire qu'il n'en a aucun.
    """
    ordre = {noeud.identifiant: (noeud.rang, noeud.ordre) for noeud in noeuds}
    utiles = [
        arete
        for arete in aretes
        if not arete.retour and abs(ordre[arete.de][0] - ordre[arete.vers][0]) == 1
    ]
    total = 0
    for i, premiere in enumerate(utiles):
        for seconde in utiles[i + 1 :]:
            if ordre[premiere.de][0] != ordre[seconde.de][0]:
                continue
            a1, a2 = ordre[premiere.de][1], ordre[premiere.vers][1]
            b1, b2 = ordre[seconde.de][1], ordre[seconde.vers][1]
            if (a1 - b1) * (a2 - b2) < 0:
                total += 1
    return total


def defauts(noeuds: list[Noeud], aretes: list[Arete]) -> list[str]:
    """Ce qui cloche sans empecher de dessiner. Rapporte, jamais corrige."""
    par_id = {noeud.identifiant: noeud for noeud in noeuds}
    sortants: dict[str, int] = {noeud.identifiant: 0 for noeud in noeuds}
    entrants: dict[str, int] = {noeud.identifiant: 0 for noeud in noeuds}
    for arete in aretes:
        sortants[arete.de] += 1
        entrants[arete.vers] += 1

    messages: list[str] = []
    solitaires = [
        identifiant
        for identifiant, compte in sortants.items()
        if par_id[identifiant].forme == "decision" and compte < 2
    ]
    if solitaires:
        messages.append(
            f"Decision(s) a une seule issue : {', '.join(sorted(solitaires))}. Une "
            "decision sans alternative n'est pas une decision."
        )
    orphelins = [
        identifiant
        for identifiant, compte in entrants.items()
        if compte == 0 and par_id[identifiant].forme != "debut"
    ]
    if orphelins:
        messages.append(
            f"Noeud(s) sans entree et qui ne sont pas un debut : {', '.join(sorted(orphelins))}. "
            "Rien n'y mene : ils sont inatteignables."
        )
    impasses = [
        identifiant
        for identifiant, compte in sortants.items()
        if compte == 0 and par_id[identifiant].forme != "fin"
    ]
    if impasses:
        messages.append(
            f"Noeud(s) sans sortie et qui ne sont pas une fin : {', '.join(sorted(impasses))}. "
            "Le processus s'y arrete sans le dire."
        )
    return messages


# ------------------------------------------------------------------- dessin


def build(
    *,
    titre: str,
    noeuds_bruts: Any,
    aretes_brutes: Any,
    sens: str,
    max_noeuds: int,
    max_aretes: int,
) -> tuple[svg_tools.Toile, dict[str, Any], list[str]]:
    """Construit la toile du logigramme, son rapport et ses avertissements."""
    sens = check_flow_direction(sens)
    noeuds, aretes = check_graphe(
        noeuds_bruts, aretes_brutes, max_noeuds=max_noeuds, max_aretes=max_aretes
    )
    assigner_rangs(noeuds, aretes)
    ordonner(noeuds, aretes)
    largeur, hauteur, bandes = positionner(noeuds, sens)

    toile = svg_tools.Toile(largeur=largeur, hauteur=hauteur)
    toile.ajouter(
        svg_tools.texte(MARGE, MARGE - 6, titre, taille=TAILLE_TITRE, gras=True)
    )
    _dessiner_couloirs(toile, bandes, hauteur)
    par_id = {noeud.identifiant: noeud for noeud in noeuds}
    for arete in aretes:
        _dessiner_arete(toile, par_id[arete.de], par_id[arete.vers], arete, largeur)
    for noeud in noeuds:
        _dessiner_noeud(toile, noeud)

    rapport = {
        "noeuds": len(noeuds),
        "aretes": len(aretes),
        "rangs": max((noeud.rang for noeud in noeuds), default=0) + 1,
        "croisements": croisements(noeuds, aretes),
        "retours": sum(1 for arete in aretes if arete.retour),
        "couloirs": sorted(bandes),
        "sens": sens,
        "debordements": [d.to_dict() for d in toile.debordements],
        "regime_de_mesure": "estime",
    }
    return toile, rapport, defauts(noeuds, aretes)


def _dessiner_couloirs(toile: svg_tools.Toile, bandes: dict[str, float], hauteur: float) -> None:
    for index, (nom, x) in enumerate(sorted(bandes.items(), key=lambda paire: paire[1])):
        toile.ajouter(
            svg_tools.rect(
                x - ESPACE_X / 2,
                MARGE + 8,
                LARGEUR_NOEUD + ESPACE_X,
                hauteur - MARGE - 8,
                remplissage="var(--aiw-fond)" if index % 2 else "var(--aiw-trait-faible)",
                opacity=0.25,
                rx=4,
            )
        )
        toile.ajouter(
            svg_tools.texte(
                x + LARGEUR_NOEUD / 2,
                MARGE + 26,
                nom,
                taille=TAILLE_NOTE,
                ancrage="middle",
                gras=True,
                couleur="var(--aiw-texte-faible)",
                largeur_max=LARGEUR_NOEUD,
                ou=f"couloir {nom}",
            )
        )


def _dessiner_noeud(toile: svg_tools.Toile, noeud: Noeud) -> None:
    couleur = "var(--aiw-trait)"
    remplissage = "var(--aiw-fond-figure)"
    if noeud.forme in ("debut", "fin"):
        remplissage = couleur_serie(0 if noeud.forme == "debut" else 3)
        couleur = remplissage

    toile.ajouter(_forme(noeud, remplissage, couleur))
    depart = noeud.centre_y - (len(noeud.lignes) - 1) * INTERLIGNE / 2 + 4
    sombre = noeud.forme in ("debut", "fin")
    for index, ligne in enumerate(noeud.lignes):
        toile.ajouter(
            svg_tools.texte(
                noeud.centre_x,
                depart + index * INTERLIGNE,
                ligne,
                taille=TAILLE_TEXTE,
                ancrage="middle",
                couleur="#ffffff" if sombre else "var(--aiw-texte)",
                largeur_max=noeud.largeur - 20,
                ou=noeud.identifiant,
            )
        )
        toile.verifier_largeur(noeud.identifiant, ligne, TAILLE_TEXTE, noeud.largeur - 20)


def _forme(noeud: Noeud, remplissage: str, trait: str) -> str:
    """Le contour, selon le type. Chaque forme a un sens normalise en logigramme."""
    x, y, larg, h = noeud.x, noeud.y, noeud.largeur, noeud.hauteur
    commun: dict[str, object] = {"stroke": trait, "stroke-width": 1.6}

    if noeud.forme in ("debut", "fin"):
        return svg_tools.rect(x, y, larg, h, remplissage=remplissage, rx=h / 2, **commun)
    if noeud.forme == "decision":
        points = (
            f"M {x + larg / 2} {y} L {x + larg} {y + h / 2} "
            f"L {x + larg / 2} {y + h} L {x} {y + h / 2} Z"
        )
        return svg_tools.chemin(points, fill=remplissage, **commun)
    if noeud.forme == "entree_sortie":
        biais = 18.0
        points = (
            f"M {x + biais} {y} L {x + larg} {y} L {x + larg - biais} {y + h} L {x} {y + h} Z"
        )
        return svg_tools.chemin(points, fill=remplissage, **commun)
    if noeud.forme == "document":
        creux = 12.0
        points = (
            f"M {x} {y} L {x + larg} {y} L {x + larg} {y + h - creux} "
            f"Q {x + 3 * larg / 4} {y + h} {x + larg / 2} {y + h - creux / 2} "
            f"Q {x + larg / 4} {y + h - creux} {x} {y + h - creux / 2} Z"
        )
        return svg_tools.chemin(points, fill=remplissage, **commun)
    if noeud.forme == "connecteur":
        rayon = min(larg, h) / 2
        return svg_tools.chemin(
            f"M {noeud.centre_x - rayon} {noeud.centre_y} a {rayon} {rayon} 0 1 0 "
            f"{rayon * 2} 0 a {rayon} {rayon} 0 1 0 {-rayon * 2} 0 Z",
            fill=remplissage,
            **commun,
        )
    if noeud.forme == "sous_processus":
        barre = 10.0
        return "".join(
            [
                svg_tools.rect(x, y, larg, h, remplissage=remplissage, rx=3, **commun),
                svg_tools.ligne(x + barre, y, x + barre, y + h, **commun),
                svg_tools.ligne(x + larg - barre, y, x + larg - barre, y + h, **commun),
            ]
        )
    return svg_tools.rect(x, y, larg, h, remplissage=remplissage, rx=3, **commun)


def _dessiner_arete(
    toile: svg_tools.Toile, depart: Noeud, arrivee: Noeud, arete: Arete, largeur: float
) -> None:
    """Routage orthogonal. Les retours passent sur la marge droite."""
    style: dict[str, object] = {
        "stroke": "var(--aiw-trait)",
        "stroke-width": 1.4,
        "fill": "none",
    }
    if arete.retour:
        style["stroke-dasharray"] = "6 4"
        couloir = largeur - MARGE_RETOURS / 2
        chemin = (
            f"M {depart.x + depart.largeur} {depart.centre_y} "
            f"L {couloir} {depart.centre_y} "
            f"L {couloir} {arrivee.centre_y} "
            f"L {arrivee.x + arrivee.largeur} {arrivee.centre_y}"
        )
        milieu_x, milieu_y = couloir, (depart.centre_y + arrivee.centre_y) / 2
    else:
        depuis_y = depart.y + depart.hauteur
        vers_y = arrivee.y
        milieu = (depuis_y + vers_y) / 2
        chemin = (
            f"M {depart.centre_x} {depuis_y} L {depart.centre_x} {milieu} "
            f"L {arrivee.centre_x} {milieu} L {arrivee.centre_x} {vers_y}"
        )
        milieu_x, milieu_y = (depart.centre_x + arrivee.centre_x) / 2, milieu

    toile.ajouter(svg_tools.chemin(chemin, **style))
    toile.ajouter(_fleche(arrivee, arete.retour))
    if arete.libelle:
        toile.ajouter(
            svg_tools.texte(
                milieu_x + 6,
                milieu_y - 4,
                arete.libelle,
                taille=TAILLE_NOTE,
                couleur="var(--aiw-texte-faible)",
                largeur_max=ESPACE_X * 2,
                ou=f"{arete.de}->{arete.vers}",
            )
        )


def _fleche(arrivee: Noeud, retour: bool) -> str:
    """Pointe de fleche, orientee selon le cote d'arrivee."""
    taille = 5.0
    if retour:
        x, y = arrivee.x + arrivee.largeur, arrivee.centre_y
        points = f"M {x} {y} L {x + taille * 1.6} {y - taille} L {x + taille * 1.6} {y + taille} Z"
    else:
        x, y = arrivee.centre_x, arrivee.y
        points = f"M {x} {y} L {x - taille} {y - taille * 1.6} L {x + taille} {y - taille * 1.6} Z"
    return svg_tools.chemin(points, fill="var(--aiw-trait)")


__all__ = [
    "Arete",
    "Noeud",
    "assigner_rangs",
    "build",
    "check_graphe",
    "croisements",
    "defauts",
    "ordonner",
    "positionner",
]
