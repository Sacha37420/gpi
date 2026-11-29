"""Mesurer le texte d'une diapositive : avec quelle police, a quel corps, et ce qui deborde.

Le paquet `aiw.typo` sait mesurer une chaine dans une boite ; il ne sait pas
d'ou viennent la police, le corps, le retrait et l'interligne d'un paragraphe
de diapositive. Ce module fait le raccord, et c'est lui qui rend le budget de
`pptx_inspect(niveau='mises_en_page')` et les debordements d'un plan **reels**
au lieu d'annonces :

- la **police** vient du theme -- celle des titres pour `titleStyle`, celle du
  corps ailleurs -- sauf si un niveau en declare une en propre ;
- le **fichier** de cette police se cherche sur la machine
  (`catalogue_partage`), **jamais** une police de remplacement : absente, la
  mesure bascule en regime `estime`, et le dit ;
- le **corps**, le retrait, l'interligne et l'espace avant de chaque niveau se
  remontent de la forme au masque (`geometrie_texte.resoudre_niveaux`).

Un debordement est un **constat**, jamais un refus : le regime `estime`
surestime les largeurs, et refuser sur une estimation interdirait d'ecrire ce
qui tient peut-etre. Le constat voyage avec son regime et son incertitude,
jusque dans la fenetre de validation.
"""

from __future__ import annotations

from typing import Any

from lxml import etree

from ..typo.budget import Mesureur, Paragraphe, depassements_de_paragraphes
from ..typo.catalogue import catalogue_partage
from .geometrie_texte import STYLE_DU_MASQUE, boite_de_forme, resoudre_niveaux
from .ns import qn
from .slides import placeholder_type

#: Relation d'un masque vers son theme. Lue dans python-pptx
#: (`pptx.opc.constants.RELATIONSHIP_TYPE.THEME`), jamais ecrite de memoire.
_RELATION_THEME = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"


def polices_du_theme(masque: Any) -> dict[str, str | None]:
    """Les polices latines du theme d'un masque : titres (`majorFont`), corps (`minorFont`).

    `None` pour une police que le theme ne nomme pas. Rien n'est suppose : une
    police de theme absente fait passer la mesure en regime `estime`.
    """
    polices: dict[str, str | None] = {"titres": None, "corps": None}
    try:
        partie = masque.part.part_related_by(_RELATION_THEME)
        racine = etree.fromstring(partie.blob)
    except (AttributeError, KeyError, etree.XMLSyntaxError):
        return polices
    jeu = racine.find(f"{qn('a:themeElements')}/{qn('a:fontScheme')}")
    if jeu is None:
        return polices
    for balise, cle in (("a:majorFont", "titres"), ("a:minorFont", "corps")):
        latin = jeu.find(f"{qn(balise)}/{qn('a:latin')}")
        if latin is not None and latin.get("typeface"):
            polices[cle] = str(latin.get("typeface"))
    return polices


class Mesureurs:
    """Un `Mesureur` par police, construits une fois pour un document.

    Le catalogue des polices de la machine est partage par le processus ; la
    resolution d'une famille, elle, se garde ici pour la duree d'une lecture.
    Les polices du theme se lisent **par masque** : une presentation a deux
    masques peut porter deux themes.
    """

    def __init__(self) -> None:
        self._themes: dict[str, dict[str, str | None]] = {}
        self._par_police: dict[str, Mesureur] = {}

    def pour(
        self, type_d_espace: str, police_declaree: str | None, masque: Any
    ) -> Mesureur:
        """Le mesureur d'un niveau : sa police propre, sinon celle du theme."""
        nom = self._police(type_d_espace, police_declaree, masque)
        if nom not in self._par_police:
            police = catalogue_partage().police(nom) if nom else None
            self._par_police[nom] = Mesureur(nom or "(police non nommee)", police)
        return self._par_police[nom]

    def _theme(self, masque: Any) -> dict[str, str | None]:
        cle = str(getattr(getattr(masque, "part", None), "partname", id(masque)))
        if cle not in self._themes:
            self._themes[cle] = polices_du_theme(masque)
        return self._themes[cle]

    def _police(self, type_d_espace: str, declaree: str | None, masque: Any) -> str:
        theme = self._theme(masque)
        # `+mj-lt` / `+mn-lt` renvoient au theme : ce n'est pas un nom de police.
        if declaree == "+mj-lt":
            return theme["titres"] or ""
        if declaree == "+mn-lt":
            return theme["corps"] or ""
        if declaree and not declaree.startswith("+"):
            return declaree
        titre = STYLE_DU_MASQUE.get(type_d_espace) == "p:titleStyle"
        return (theme["titres"] if titre else theme["corps"]) or ""


def debordements_de_forme(
    forme: Any,
    *,
    masque: Any,
    mise_en_page: Any = None,
    mesureurs: Mesureurs,
    ou: str,
) -> dict[str, Any]:
    """Ce qui deborde d'une forme de texte, avec le regime qui l'a mesure.

    Rend toujours un dictionnaire : `debordements` (liste, vide si tout tient),
    `regime`, et `non_calcule` quand la geometrie ou le corps ne se resolvent
    pas -- un « rien ne deborde » sur une forme qu'on n'a pas pu mesurer serait
    une affirmation sans source.
    """
    if not getattr(forme, "has_text_frame", False):
        return {"debordements": [], "regime": None, "non_calcule": "forme sans texte"}
    type_d_espace = placeholder_type(forme)
    boite = boite_de_forme(forme, mise_en_page=mise_en_page, masque=masque)
    if boite is None:
        return {
            "debordements": [],
            "regime": "indisponible",
            "non_calcule": "geometrie ou marges du cadre non resolvables",
        }
    niveaux = resoudre_niveaux(forme, type_d_espace, masque)
    paragraphes: list[Paragraphe] = []
    mesureur: Mesureur | None = None
    for paragraphe in forme.text_frame.paragraphs:
        rang = max(0, min(int(paragraphe.level or 0), 8))
        niveau = niveaux[rang]
        corps = _corps_du_paragraphe(paragraphe) or niveau["corps_points"]
        if corps is None:
            return {
                "debordements": [],
                "regime": "indisponible",
                "non_calcule": (
                    f"corps du niveau {rang} non resolu : ni la forme, ni la mise en page, "
                    "ni le masque ne le declarent"
                ),
            }
        mesureur = mesureur or mesureurs.pour(type_d_espace, niveau["police"], masque)
        facteur, _ = mesureur.facteur_hauteur_de_ligne()
        interligne = niveau["interligne"]
        if niveau["hauteur_de_ligne_points"]:
            # Un interligne exact, en points, se ramene au multiple du corps.
            interligne = niveau["hauteur_de_ligne_points"] / (corps * facteur)
        paragraphes.append(
            Paragraphe(
                texte=paragraphe.text,
                corps_points=corps,
                retrait_emu=int(niveau["retrait_emu"] or 0),
                niveau=rang,
                interligne=interligne,
                espace_avant_points=niveau["espace_avant_points"],
            )
        )
    if mesureur is None:
        return {"debordements": [], "regime": None, "non_calcule": "cadre vide"}
    trouves = depassements_de_paragraphes(paragraphes, boite, mesureur, ou=ou)
    for trouve in trouves:
        trouve["consequence"] = boite.consequence_du_depassement
    return {
        "debordements": trouves,
        "regime": mesureur.regime.nom,
        "police": mesureur.police_demandee,
        "non_calcule": None,
    }


def _corps_du_paragraphe(paragraphe: Any) -> float | None:
    """Un corps pose en propre sur le premier segment, s'il y en a un."""
    for segment in paragraphe.runs:
        taille = segment.font.size
        if taille is not None:
            return taille.pt
    return None


def resume_de_debordement(trouve: dict[str, Any]) -> str:
    """Une ligne lisible dans une fenetre de validation : ou, combien, selon quoi."""
    depasse = trouve.get("depassement_pct")
    regime = trouve.get("regime")
    incertitude = trouve.get("incertitude_relative_pct")
    if trouve["lignes_posees"] <= trouve["lignes_tenables"]:
        # Un mot plus large que le cadre : il ne se coupe pas, il deborde.
        quoi = f"« {trouve['texte'][:40]} » est plus large que le cadre"
    else:
        quoi = f"{trouve['lignes_posees']} ligne(s) pour {trouve['lignes_tenables']} tenables"
    return (
        f"{trouve['ou']} : {quoi}"
        + (f", {depasse} % de trop" if depasse is not None else "")
        + f" (regime {regime}"
        + (f", +/- {incertitude} %" if incertitude is not None else "")
        + f"). {trouve.get('consequence', '')}".rstrip()
    )


__all__ = [
    "Mesureurs",
    "debordements_de_forme",
    "polices_du_theme",
    "resume_de_debordement",
]
