"""Remonter l'heritage OOXML d'un cadre de texte -- ou dire qu'on n'a pas pu.

Une diapositive herite presque tout de sa mise en page, qui herite de son
masque. python-pptx resout cette chaine **pour la geometrie** (position, taille)
et pas pour le reste : un espace reserve vide n'a ni police, ni interligne, ni
ancrage en propre, et la bibliotheque rend `None`.

`None` est honnete. **Le danger est ailleurs, et il a un nom : le DEFAUT CODE.**

    >>> cadre.margin_left        # sur un espace reserve sans `lIns` propre
    91440

Ce nombre n'a pas ete lu dans le masque. Il n'a pas ete lu du tout : c'est une
constante ecrite en dur dans python-pptx (`pptx/oxml/text.py`), rendue **sans
jamais consulter la source**. Sur une charte dont le masque declare `lIns="0"`
-- ce que font beaucoup de chartes pour coller le texte au filet -- la
bibliotheque repondra quand meme 91 440, et le budget sera faux de 0,2 pouce
**sans qu'aucun `None` n'ait prevenu**.

C'est le pire des trois regimes, parce que c'est le seul qui ment poliment :

===============  ==========================================================
HERITE           python-pptx remonte la chaine et rend la bonne valeur.
ABSENT           il rend `None` : « je ne sais pas ». Honnete, exploitable.
**DEFAUT CODE**  il rend un nombre plausible, du bon ordre de grandeur,
                 qu'il n'a lu nulle part. Indetectable a la lecture.
===============  ==========================================================

D'ou ce module : il lit les attributs **dans le XML**, remonte la chaine
lui-meme, et rend toujours l'**origine** de ce qu'il a trouve. Rendre un defaut
est permis ; le faire passer pour une lecture ne l'est pas.

**Aucune fonction d'ici n'appelle `TextFrame.margin_*`**, et un test le verifie
par introspection plutot qu'en comparant une valeur -- 91 440 n'ayant pas l'air
d'une erreur, un test de valeur passerait.
"""

from __future__ import annotations

from typing import Any

from ..typo.budget import MARGES_DEFAUT_EMU, Boite
from .ns import qn

#: Nom de l'attribut `a:bodyPr` porteur de chaque marge.
ATTRIBUTS_DE_MARGE: dict[str, str] = {
    "gauche": "lIns",
    "droite": "rIns",
    "haute": "tIns",
    "basse": "bIns",
}

#: Valeurs d'`autofit`, telles que le schema les nomme, traduites en ce que la
#: consequence d'un depassement devient reellement.
_AUTOFIT = {
    "a:noAutofit": "aucun",
    "a:spAutoFit": "forme_s_adapte",
    "a:normAutofit": "texte_se_reduit",
}

_ANCRAGES = {"t": "haut", "ctr": "centre", "b": "bas"}


#: Racines de partie : on n'y cherche **jamais** un `a:bodyPr`. Le premier de
#: la partie est celui de n'importe quelle forme -- sur un masque, d'ordinaire
#: le titre -- et en heriter donnerait au corps les marges du titre.
_RACINES_DE_PARTIE = frozenset({qn("p:sld"), qn("p:sldLayout"), qn("p:sldMaster")})


def _body_pr(element: Any) -> Any | None:
    """Le `a:bodyPr` d'une forme, ou `None`. Lecture directe, sans accesseur."""
    if element is None or getattr(element, "tag", None) in _RACINES_DE_PARTIE:
        return None
    return element.find(f".//{qn('a:bodyPr')}")


def chaine_d_heritage(forme: Any, mise_en_page: Any = None, masque: Any = None) -> list[Any]:
    """Les `a:bodyPr` a consulter, du plus precis au plus general.

    L'ordre **est** la regle d'heritage : la forme, puis l'espace reserve de la
    mise en page dont elle herite, puis celui du masque -- suivis par
    `_base_placeholder`, qui apparie par `idx` puis par type comme PowerPoint.
    Le premier element qui porte l'attribut tranche ; si aucun ne le porte,
    c'est un defaut, et il se declare.

    `mise_en_page` et `masque` ne servent que s'ils designent des **formes** :
    une partie entiere n'est jamais fouillee (voir `_RACINES_DE_PARTIE`).
    """
    chaine = []
    courant: Any = forme
    for _ in range(3):  # forme, mise en page, masque : jamais plus profond
        if courant is None:
            break
        chaine.append(_body_pr(getattr(courant, "element", None)))
        try:
            courant = getattr(courant, "_base_placeholder", None)
        except (KeyError, AttributeError, ValueError):
            courant = None
    for parent in (mise_en_page, masque):
        if parent is None:
            continue
        chaine.append(_body_pr(getattr(parent, "element", None)))
    return [noeud for noeud in chaine if noeud is not None]


def resoudre_marges(chaine: list[Any]) -> tuple[dict[str, int], str]:
    """Les quatre marges internes, et **d'ou elles viennent**.

    Rend `("lues", ...)` des qu'au moins une marge a ete trouvee dans le
    fichier, `("defaut_declare", ...)` quand aucune ne l'a ete, et
    `("inconnues", ...)` quand il n'y a rien a consulter -- auquel cas le budget
    doit partir en `indisponible` plutot que de se calculer sur une supposition.

    **C'est ce troisieme cas qui distingue ce module de `TextFrame.margin_*`.**
    La bibliotheque, elle, rend 91 440 dans les trois.
    """
    if not chaine:
        return dict(MARGES_DEFAUT_EMU), "inconnues"

    marges: dict[str, int] = {}
    for cote, attribut in ATTRIBUTS_DE_MARGE.items():
        for noeud in chaine:
            valeur = noeud.get(attribut)
            if valeur is None:
                continue
            try:
                marges[cote] = int(valeur)
            except (TypeError, ValueError):
                continue
            break

    if not marges:
        return dict(MARGES_DEFAUT_EMU), "defaut_declare"

    # Melange : certaines marges lues, d'autres absentes. On complete par le
    # defaut de prose **et on declare `lues`** -- parce que le fichier a bien
    # parle, et qu'une charte qui pose `lIns=0` sans poser `rIns` est le cas
    # courant, pas une anomalie.
    complet = dict(MARGES_DEFAUT_EMU)
    complet.update(marges)
    return complet, "lues"


def resoudre_attribut(chaine: list[Any], nom: str) -> str | None:
    """La premiere valeur trouvee en remontant, ou `None` -- jamais un defaut."""
    for noeud in chaine:
        valeur = noeud.get(nom)
        if valeur is not None:
            return str(valeur)
    return None


def resoudre_autofit(chaine: list[Any]) -> str | None:
    """L'ajustement declare, traduit en consequence d'un depassement."""
    for noeud in chaine:
        for balise, valeur in _AUTOFIT.items():
            if noeud.find(qn(balise)) is not None:
                return valeur
    return None


def boite_de_forme(
    forme: Any,
    *,
    mise_en_page: Any = None,
    masque: Any = None,
) -> Boite | None:
    """La `Boite` d'une forme, marges remontees et **origine declaree**.

    Rend `None` quand la geometrie n'est pas resolvable -- ce qui fait partir le
    budget en `indisponible` avec son motif, au lieu de le calculer sur une
    largeur inventee.

    La position et la taille viennent de python-pptx, qui **les** resout
    correctement (regime HERITE). Tout le reste est lu ici.
    """
    largeur = getattr(forme, "width", None)
    hauteur = getattr(forme, "height", None)
    if not largeur or not hauteur:
        return None

    chaine = chaine_d_heritage(forme, mise_en_page, masque)
    marges, origine = resoudre_marges(chaine)
    if origine == "inconnues":
        return None

    enroulement = resoudre_attribut(chaine, "wrap")
    ancrage = resoudre_attribut(chaine, "anchor")
    return Boite(
        largeur_emu=int(largeur),
        hauteur_emu=int(hauteur),
        marges_emu=marges,
        marges_origine=origine,
        # `wrap="none"` change la **nature** du budget : le cadre ne renvoie pas
        # a la ligne, son budget est d'une seule ligne de largeur illimitee, et
        # c'est la forme qui s'etend. C'est ce qu'ecrit `add_textbox` par defaut.
        renvoi_a_la_ligne=None if enroulement is None else enroulement != "none",
        ancrage_vertical=_ANCRAGES.get(ancrage or ""),
        ajustement_automatique=resoudre_autofit(chaine),
    )


def styles_de_corps(masque: Any) -> list[dict[str, Any]]:
    """Les neuf niveaux de puce du masque : retrait, retrait de premiere ligne, corps.

    Deux contre-intuitions que ces nombres etablissent, et qu'il ne faut pas
    deduire :

    - **`indent` est negatif** : la premiere ligne est **plus large** que les
      suivantes, de l'ordre de 4 % au niveau 1. Fusionner les deux fausse le
      compte sur tout texte tenant en une ou deux lignes, c'est-a-dire sur tous
      les titres ;
    - **le budget d'une puce de niveau 3 est plus GRAND**, pas plus petit. Sa
      largeur utile baisse d'environ 10 %, mais son corps baisse de 25 % : elle
      tient donc environ 20 % de signes **en plus** par ligne. L'intuition va
      dans l'autre sens, et un budget deduit « a la baisse » serait faux **et
      conservateur** -- donc indetectable.
    """
    element = getattr(masque, "element", None)
    if element is None:
        return []
    corps = element.find(f".//{qn('p:txStyles')}/{qn('p:bodyStyle')}")
    if corps is None:
        return []

    niveaux: list[dict[str, Any]] = []
    for rang in range(9):
        noeud = corps.find(qn(f"a:lvl{rang + 1}pPr"))
        if noeud is None:
            continue
        marge = _entier(noeud.get("marL"))
        retrait = _entier(noeud.get("indent"))
        defaut = noeud.find(qn("a:defRPr"))
        taille = _entier(defaut.get("sz")) if defaut is not None else None
        niveaux.append(
            {
                "niveau": rang,
                "retrait_emu": marge,
                # `marL + indent` : le retrait **reel** de la premiere ligne.
                "retrait_premiere_ligne_emu": (
                    None if marge is None or retrait is None else marge + retrait
                ),
                # OOXML stocke les corps en centipoints (`sz="3200"` = 32 pt).
                # Le contrat ne les expose jamais ainsi.
                "corps_points": None if taille is None else taille / 100,
                "origine_des_valeurs": "masque",
            }
        )
    return niveaux


def _entier(valeur: Any) -> int | None:
    try:
        return int(valeur)
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------- niveaux de texte

#: Le style de texte du masque qui gouverne chaque type d'espace reserve. Un
#: titre herite de `p:titleStyle`, un corps de `p:bodyStyle` ; les emplacements
#: de pied et les formes libres de `p:otherStyle`. Confondre les deux premiers
#: donnerait a un titre le corps d'une puce -- l'erreur que faisait le budget
#: quand il lisait `bodyStyle` pour tous les emplacements.
STYLE_DU_MASQUE: dict[str, str] = {
    "TITLE": "p:titleStyle",
    "CENTER_TITLE": "p:titleStyle",
    "BODY": "p:bodyStyle",
    "OBJECT": "p:bodyStyle",
    "SUBTITLE": "p:bodyStyle",
}

#: Ce qu'une propriete de niveau devient quand toute la chaine est muette. Ce
#: sont des defauts **declares** -- l'origine le dit -- et non des lectures.
_DEFAUTS_DE_NIVEAU: dict[str, Any] = {
    "retrait_emu": 0,
    "interligne": 1.0,
    "hauteur_de_ligne_points": None,
}


def _txbody(forme: Any) -> Any | None:
    element = getattr(forme, "element", None)
    return None if element is None else element.find(qn("p:txBody"))


def chaine_de_styles(forme: Any, type_d_espace: str, masque: Any) -> list[tuple[Any, str]]:
    """Les listes de styles a consulter, de la plus precise a la plus generale.

    Forme, puis l'espace reserve de la mise en page qu'elle herite, puis celui
    du masque, puis le style de texte du masque, puis le style par defaut de la
    presentation. Chaque entree porte le nom de la partie d'ou elle vient :
    c'est ce qui permet de dire « 28 pt, lu dans slideLayout2 » plutot que
    « 28 pt ».
    """
    chaine: list[tuple[Any, str]] = []
    courant: Any = forme
    for _ in range(3):  # forme, mise en page, masque : jamais plus profond
        if courant is None:
            break
        corps = _txbody(courant)
        liste = corps.find(qn("a:lstStyle")) if corps is not None else None
        if liste is not None and len(liste):
            chaine.append((liste, _partie(courant)))
        try:
            courant = getattr(courant, "_base_placeholder", None)
        except (KeyError, AttributeError, ValueError):
            courant = None

    element = getattr(masque, "element", None)
    if element is not None:
        styles = element.find(qn("p:txStyles"))
        nom = STYLE_DU_MASQUE.get(type_d_espace, "p:otherStyle")
        noeud = styles.find(qn(nom)) if styles is not None else None
        if noeud is not None:
            chaine.append((noeud, f"{_partie(masque)} ({nom[2:]})"))

    presentation = _element_de_presentation(masque)
    if presentation is not None:
        defaut = presentation.find(qn("p:defaultTextStyle"))
        if defaut is not None:
            chaine.append((defaut, "presentation (defaultTextStyle)"))
    return chaine


def _partie(objet: Any) -> str:
    """Nom court de la partie qui porte `objet` : `slideLayout2.xml`, etc."""
    try:
        return str(objet.part.partname).rsplit("/", 1)[-1]
    except AttributeError:
        return "?"


def _element_de_presentation(masque: Any) -> Any | None:
    try:
        return masque.part.package.presentation_part._element
    except AttributeError:
        return None


def _mesure_d_espacement(noeud: Any) -> tuple[float | None, str | None]:
    """Un `a:spcBef`/`a:lnSpc` en points, ou en proportion, et sa nature.

    `spcPts` est en centiemes de point ; `spcPct` en millemes de pourcent --
    `90000` vaut 90 %. Rendre l'un pour l'autre fausserait la hauteur d'un
    facteur cent sans lever la moindre erreur.
    """
    if noeud is None:
        return None, None
    points = noeud.find(qn("a:spcPts"))
    if points is not None and _entier(points.get("val")) is not None:
        return _entier(points.get("val")) / 100, "points"
    proportion = noeud.find(qn("a:spcPct"))
    if proportion is not None and _entier(proportion.get("val")) is not None:
        return _entier(proportion.get("val")) / 100_000, "proportion"
    return None, None


def _lire_niveau(liste: Any, rang: int) -> dict[str, Any]:
    """Ce qu'un `a:lvlNpPr` declare en propre -- et rien d'autre."""
    noeud = liste.find(qn(f"a:lvl{rang + 1}pPr"))
    if noeud is None:
        return {}
    lu: dict[str, Any] = {}
    if _entier(noeud.get("marL")) is not None:
        lu["retrait_emu"] = _entier(noeud.get("marL"))
    if _entier(noeud.get("indent")) is not None:
        lu["indent_emu"] = _entier(noeud.get("indent"))
    defaut = noeud.find(qn("a:defRPr"))
    if defaut is not None:
        if _entier(defaut.get("sz")) is not None:
            # OOXML stocke les corps en centipoints (`sz="3200"` = 32 pt).
            lu["corps_points"] = _entier(defaut.get("sz")) / 100
        latin = defaut.find(qn("a:latin"))
        if latin is not None and latin.get("typeface"):
            lu["police"] = str(latin.get("typeface"))
    valeur, nature = _mesure_d_espacement(noeud.find(qn("a:lnSpc")))
    if nature == "proportion":
        lu["interligne"] = valeur
    elif nature == "points":
        lu["hauteur_de_ligne_points"] = valeur
    valeur, nature = _mesure_d_espacement(noeud.find(qn("a:spcBef")))
    if nature is not None:
        lu["espace_avant"] = (valeur, nature)
    return lu


def resoudre_niveaux(forme: Any, type_d_espace: str, masque: Any) -> list[dict[str, Any]]:
    """Les neuf niveaux de texte d'une forme, heritage remonte, **origine dite**.

    Pour chaque niveau et chaque propriete, la premiere entree de la chaine
    qui la porte tranche. Une propriete que personne ne declare prend un
    defaut **declare comme tel** dans `origines` ; un corps que personne ne
    declare reste `None` -- un budget calcule sur un corps suppose serait un
    chiffre sans source.
    """
    chaine = chaine_de_styles(forme, type_d_espace, masque)
    niveaux: list[dict[str, Any]] = []
    for rang in range(9):
        resolu: dict[str, Any] = {"niveau": rang, "origines": {}}
        for liste, origine in chaine:
            for cle, valeur in _lire_niveau(liste, rang).items():
                if cle not in resolu:
                    resolu[cle] = valeur
                    resolu["origines"][cle] = origine
        for cle, defaut in _DEFAUTS_DE_NIVEAU.items():
            if cle not in resolu:
                resolu[cle] = defaut
                resolu["origines"].setdefault(cle, "defaut declare")
        resolu.setdefault("corps_points", None)
        resolu.setdefault("police", None)
        espace = resolu.pop("espace_avant", None)
        if "espace_avant" in resolu["origines"]:
            resolu["origines"]["espace_avant_points"] = resolu["origines"].pop("espace_avant")
        if espace is None:
            resolu["espace_avant_points"] = 0.0
            resolu["origines"]["espace_avant_points"] = "defaut declare"
        elif espace[1] == "points":
            resolu["espace_avant_points"] = espace[0]
        else:
            # `spcPct` d'un espacement se rapporte au corps du texte.
            corps = resolu["corps_points"] or 0.0
            resolu["espace_avant_points"] = round(espace[0] * corps, 2)
        niveaux.append(resolu)
    return niveaux


__all__ = [
    "ATTRIBUTS_DE_MARGE",
    "STYLE_DU_MASQUE",
    "boite_de_forme",
    "chaine_d_heritage",
    "chaine_de_styles",
    "resoudre_attribut",
    "resoudre_autofit",
    "resoudre_marges",
    "resoudre_niveaux",
    "styles_de_corps",
]
