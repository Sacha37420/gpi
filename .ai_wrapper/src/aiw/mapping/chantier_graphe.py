"""Le graphe d'un chantier, pour la fenêtre de validation (arbitrage n°4).

**Ce que ce module fait, et rien de plus** : transformer la structure
canonique d'un chantier (`chantier._structure_canonique()` — la même donnée
qui alimente `corps_chantier()` et l'empreinte) en une disposition de boîtes et
de flèches déjà positionnées, prête à être peinte par un moteur Tk qui ne sait
rien de la cartographie (`aiw.approval.dialog_proc`).

**Pourquoi l'empreinte du graphe est automatiquement celle de la structure**
(§4.3, condition n°3 : « l'empreinte couvre ce qui est affiché ») : cette
fonction est **pure et déterministe**, elle ne prend aucune entrée que la
structure déjà fingerprintée par `chantier.empreinte_structure()`. Rien ici ne
provient de l'agent en dehors de ce que le chantier a déjà déclaré et exécuté
— pas une coordonnée, pas un choix de disposition : `assigner_rangs()`,
`ordonner()` et `positionner()` (repris tels quels d'`aiw.graphics.flow`, le
moteur déjà validé pour les logigrammes) calculent tout. Un même `structure`
produit donc toujours le même graphe, octet pour octet.

**Pourquoi `aiw.graphics.flow` et pas une disposition réinventée** : c'est la
voie que le dossier A a documentée et que la décision de l'utilisateur retient
explicitement (synthèse §6bis, arbitrage n°4) — réutiliser le moteur de
disposition d'un logigramme, jamais fabriquer des coordonnées à la main ni
passer par un rendu PNG/Playwright ou par du SVG affiché tel quel. Le tracé des
arêtes, lui, n'est pas repris : `flow._dessiner_arete()` mélange géométrie et
dessin SVG, et un chantier n'a **jamais** d'arête `retour` (chaque étape ne
référence que des noms déjà déclarés — `Chantier.__post_init__` l'impose) : la
route en coude qu'il calcule pour ce cas-là (aucune marge de retour à river)
tient en quatre points, reproduits ici directement plutôt que d'exiger une
extraction dans un fichier hors du périmètre de ce lot.

**Défaillance = graphe absent, jamais une exception qui remonte.** La
condition n°1 (le texte fait toujours foi) exige qu'un problème de disposition
— un chantier avec plus de noeuds que `GraphicsConfig.max_noeuds` le permet,
une donnée inattendue — n'empêche jamais l'ouverture de la fenêtre : seul son
volet graphique disparaît. `graphe_depuis_structure()` ne lève donc rien ;
toute défaillance interne redescend en `None`.
"""

from __future__ import annotations

from typing import Any

from ..config import GraphicsConfig
from ..errors import AiwError
from ..graphics import flow

#: Identifiant du noeud de sortie. Distinct de `sortie["layer_id"]`, qui
#: désigne déjà une source ou une étape : les deux partageant le même nom,
#: `flow.check_graphe` refuserait un identifiant en double.
_ID_SORTIE = "__sortie__"


def graphe_depuis_structure(structure: dict[str, Any]) -> dict[str, Any] | None:
    """Dispositions calculées d'un chantier, ou `None` si le dessin échoue.

    Ne lève jamais : voir la note de tête du module.
    """
    try:
        return _construire(structure)
    except (AiwError, LookupError, ValueError, TypeError):
        return None


def _construire(structure: dict[str, Any]) -> dict[str, Any]:
    noeuds_bruts: list[dict[str, Any]] = []
    for source in structure["sources"]:
        noeuds_bruts.append(
            {"id": source["nom"], "type": "debut", "libelle": _libelle_source(source)}
        )
    for etape in structure["etapes"]:
        noeuds_bruts.append(
            {"id": etape["nom_sortie"], "type": "action", "libelle": _libelle_etape(etape)}
        )
    sortie = structure["sortie"]
    noeuds_bruts.append(
        {
            "id": _ID_SORTIE,
            "type": "fin",
            "libelle": f"{sortie['display_path']} — {sortie['format']}",
        }
    )

    aretes_brutes: list[dict[str, Any]] = []
    for etape in structure["etapes"]:
        for entree in etape["entrees"]:
            aretes_brutes.append({"de": entree, "vers": etape["nom_sortie"]})
    aretes_brutes.append({"de": sortie["layer_id"], "vers": _ID_SORTIE})

    config = GraphicsConfig()
    noeuds, aretes = flow.check_graphe(
        noeuds_bruts,
        aretes_brutes,
        max_noeuds=config.max_noeuds,
        max_aretes=config.max_aretes,
    )
    flow.assigner_rangs(noeuds, aretes)
    flow.ordonner(noeuds, aretes)
    largeur, hauteur, _bandes = flow.positionner(noeuds, sens="haut_bas", lignes_de=lignes_bornees)
    par_id = {noeud.identifiant: noeud for noeud in noeuds}

    return {
        "largeur": largeur,
        "hauteur": hauteur,
        "noeuds": [
            {
                "id": noeud.identifiant,
                "forme": noeud.forme,
                "lignes": list(noeud.lignes),
                "x": noeud.x,
                "y": noeud.y,
                "largeur": noeud.largeur,
                "hauteur": noeud.hauteur,
            }
            for noeud in noeuds
        ],
        "aretes": [
            {
                "libelle": arete.libelle,
                "points": _route(par_id[arete.de], par_id[arete.vers]),
            }
            for arete in aretes
        ],
    }


def _route(depart: Any, arrivee: Any) -> list[list[float]]:
    """Route en coude entre deux noeuds empilés verticalement.

    Reprend la formule du cas non-`retour` d'`aiw.graphics.flow._dessiner_arete`
    — un chantier n'en a jamais d'autre (pas de cycle, pas de couloir) : voir la
    note de tête du module.
    """
    depuis_y = depart.y + depart.hauteur
    vers_y = arrivee.y
    milieu = (depuis_y + vers_y) / 2
    return [
        [depart.centre_x, depuis_y],
        [depart.centre_x, milieu],
        [arrivee.centre_x, milieu],
        [arrivee.centre_x, vers_y],
    ]


# ------------------------------------------------------------------ libellés
#
# Un libellé de boîte est un **résumé** : l'opération, ce qu'elle a réellement
# appliqué, combien d'entités en sortent, et un « [!] » quand le texte porte
# une valeur déclarée ou un avertissement à lire. Le détail complet est dans
# `corps_chantier()`, qui fait foi (condition n°1) : mettre le `report` entier
# dans une boîte de 190 px donnait des libellés de 300 caractères, recollés
# dans la dernière ligne et débordant sur la boîte suivante.

#: Largeur utile d'une ligne dans une boîte, et nombre de lignes au plus.
_LARGEUR_UTILE = flow.LARGEUR_NOEUD - 24
_LIGNES_MAX = 4
#: Coupures admises à l'intérieur d'un mot trop large (un nom de fichier).
_COUPURES_MOT = ("_", ".", "-", "/")


def _valeur_courte(valeur: Any) -> str:
    if isinstance(valeur, float) and valeur.is_integer():
        return str(int(valeur))
    if isinstance(valeur, (list, tuple)):
        return ", ".join(_valeur_courte(v) for v in valeur)
    return str(valeur)


def _marques(litteraux: list[Any], avertissements: list[Any]) -> str:
    morceaux = []
    if litteraux:
        morceaux.append(f"[!] {len(litteraux)} valeur(s) déclarée(s)")
    if avertissements:
        morceaux.append(f"{len(avertissements)} avertissement(s)")
    return " — " + ", ".join(morceaux) if morceaux else ""


def _libelle_source(source: dict[str, Any]) -> str:
    n = source.get("n_entites")
    compte = f" — {n} entités" if isinstance(n, int) else f" ({source['type']})"
    return (
        f"{source['display_path']}{compte}"
        f"{_marques(source.get('litteraux') or [], source.get('avertissements') or [])}"
    )


def _libelle_etape(etape: dict[str, Any]) -> str:
    appliques = etape.get("applied") or {}
    parametres = ", ".join(
        f"{cle} = {_valeur_courte(v)}" for cle, v in appliques.items() if v is not None
    )
    n = (etape.get("report") or {}).get("n_features")
    compte = f" — {n} entités" if isinstance(n, int) else ""
    # L'essentiel d'abord : si l'ellipse doit couper, c'est la queue des
    # paramètres qui part, jamais le compte ni le « [!] ».
    return (
        f"{etape['operation']}"
        + compte
        + _marques(etape.get("literals") or [], etape.get("warnings") or [])
        + (f" — {parametres}" if parametres else "")
    )


def lignes_bornees(libelle: str) -> list[str]:
    """Des lignes qui tiennent **toutes** dans la boîte, `_LIGNES_MAX` au plus.

    Les mots se placent entiers tant qu'ils tiennent ; un mot plus large que
    la boîte (un nom de fichier sans espace) se coupe après `_ . - /`, puis au
    caractère s'il le faut. Au-delà de `_LIGNES_MAX`, la dernière ligne se
    termine par « … » : le graphe est un résumé, le texte fait foi.
    """
    from ..graphics import svg as svg_tools
    from ..graphics.theme import TAILLE_TEXTE

    def tient(texte: str) -> bool:
        return svg_tools.largeur_texte(texte, TAILLE_TEXTE) <= _LARGEUR_UTILE

    # (morceau, colle) : `colle` = suite d'un mot coupé, rattachée sans espace.
    morceaux: list[tuple[str, bool]] = []
    for mot in libelle.split():
        for indice, piece in enumerate(_fractionner(mot, tient)):
            morceaux.append((piece, indice > 0))

    lignes: list[str] = []
    courante = ""
    for piece, colle in morceaux:
        essai = (courante + piece if colle else f"{courante} {piece}") if courante else piece
        if courante and not tient(essai):
            lignes.append(courante)
            courante = piece
        else:
            courante = essai
    if courante:
        lignes.append(courante)

    if len(lignes) > _LIGNES_MAX:
        lignes = lignes[:_LIGNES_MAX]
        derniere = lignes[-1]
        while derniere and not tient(derniere + " …"):
            derniere = derniere[:-1]
        lignes[-1] = derniere.rstrip() + " …"
    return lignes or [""]


def _fractionner(mot: str, tient: Any) -> list[str]:
    """Un mot trop large, découpé en morceaux qui tiennent chacun dans la boîte."""
    if tient(mot):
        return [mot]
    # D'abord aux coupures naturelles, en gardant le séparateur en fin de morceau.
    elements: list[str] = []
    courant = ""
    for caractere in mot:
        courant += caractere
        if caractere in _COUPURES_MOT:
            elements.append(courant)
            courant = ""
    if courant:
        elements.append(courant)

    morceaux: list[str] = []
    courant = ""
    for element in elements:
        if tient(courant + element):
            courant += element
            continue
        if courant:
            morceaux.append(courant)
            courant = ""
        if tient(element):
            courant = element
            continue
        # Un élément seul trop large : coupe au caractère.
        for caractere in element:
            if courant and not tient(courant + caractere):
                morceaux.append(courant)
                courant = ""
            courant += caractere
    if courant:
        morceaux.append(courant)
    return morceaux


__all__ = ["graphe_depuis_structure", "lignes_bornees"]
