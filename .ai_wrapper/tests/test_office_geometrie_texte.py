"""La remontee d'heritage OOXML, et le piege du « DEFAUT CODE ».

Le test qui compte le plus ici n'est pas celui qui verifie une valeur : c'est
`test_le_module_n_appelle_jamais_les_marges_de_python_pptx`. **91 440 EMU n'a
pas l'air d'une erreur** -- c'est une marge plausible, du bon ordre de grandeur,
et c'est exactement celle que python-pptx rend sans avoir consulte le masque. Un
test qui compare la valeur obtenue passerait donc dans les deux cas : celui ou
on a lu le fichier, et celui ou on a recopie une constante.

D'ou l'introspection : on verifie qu'on **n'a pas appele** l'accesseur, ce qui
est verifiable, plutot que d'esperer distinguer deux nombres identiques.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from lxml import etree
from pptx import Presentation
from pptx.util import Emu

import aiw
from aiw.office.geometrie_texte import (
    boite_de_forme,
    chaine_d_heritage,
    resoudre_attribut,
    resoudre_autofit,
    resoudre_marges,
    styles_de_corps,
)
from aiw.office.ns import qn
from aiw.typo.budget import MARGES_DEFAUT_EMU

# --------------------------------------------------- le test qui garde le piege


def test_le_module_n_appelle_jamais_les_marges_de_python_pptx() -> None:
    """Le « DEFAUT CODE », rendu impossible par introspection plutot que par
    consigne.

    `TextFrame.margin_left` rend 91 440 sans avoir consulte le masque. Sur une
    charte qui declare `lIns="0"`, il repondra quand meme 91 440 : le budget
    sera faux de 0,2 pouce et **aucun `None` n'aura prevenu**.

    Ce test echoue le jour ou quelqu'un ecrit `cadre.margin_left` « parce que
    c'est plus simple ». C'est voulu : c'est plus simple, et c'est faux.
    """
    source = Path(aiw.__file__).parent / "office" / "geometrie_texte.py"
    arbre = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))

    interdits = {"margin_left", "margin_right", "margin_top", "margin_bottom"}
    fautifs = [
        noeud.attr
        for noeud in ast.walk(arbre)
        if isinstance(noeud, ast.Attribute) and noeud.attr in interdits
    ]
    assert not fautifs, (
        "ces accesseurs rendent un defaut code sans consulter le masque : "
        f"{sorted(set(fautifs))}. Lis l'attribut dans le XML."
    )


def test_le_module_ne_recopie_pas_la_constante_de_python_pptx() -> None:
    """91 440 ne doit pas etre ecrit en dur ici non plus.

    La valeur existe -- elle vit dans `MARGES_DEFAUT_EMU`, avec le commentaire
    qui dit qu'elle est un defaut **de prose** et non du schema. La recopier
    ailleurs la detacherait de cette explication.
    """
    source = Path(aiw.__file__).parent / "office" / "geometrie_texte.py"
    arbre = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    nombres = [
        noeud.value
        for noeud in ast.walk(arbre)
        if isinstance(noeud, ast.Constant) and isinstance(noeud.value, int)
    ]
    assert 91440 not in nombres and 45720 not in nombres


# ------------------------------------------------------------ fabrique de cadres


def _body_pr(**attributs: str) -> etree._Element:
    """Un `a:bodyPr` isole, pour eprouver la remontee sans fabriquer un .pptx."""
    noeud = etree.Element(qn("a:bodyPr"))
    for nom, valeur in attributs.items():
        noeud.set(nom, valeur)
    return noeud


# ------------------------------------------------------------ resoudre_marges


def test_des_marges_lues_sont_declarees_lues() -> None:
    marges, origine = resoudre_marges([_body_pr(lIns="0", rIns="0")])
    assert origine == "lues"
    assert marges["gauche"] == 0
    assert marges["droite"] == 0


def test_le_zero_d_une_charte_survit() -> None:
    """Le cas qui distingue ce module de `TextFrame.margin_*`.

    Beaucoup de chartes posent `lIns="0"` pour coller le texte au filet.
    python-pptx repond 91 440 ; ici on doit lire 0.
    """
    marges, origine = resoudre_marges([_body_pr(lIns="0")])
    assert marges["gauche"] == 0, "un zero lu dans le fichier doit rester zero"
    assert origine == "lues"


def test_une_marge_absente_est_completee_mais_l_origine_reste_lue() -> None:
    """Une charte qui pose `lIns` sans poser `rIns` est le cas courant."""
    marges, origine = resoudre_marges([_body_pr(lIns="12700")])
    assert marges["gauche"] == 12700
    assert marges["droite"] == MARGES_DEFAUT_EMU["droite"]
    assert origine == "lues", "le fichier a parle : ce n'est pas un defaut integral"


def test_aucune_marge_declaree_rend_le_defaut_annonce_comme_tel() -> None:
    marges, origine = resoudre_marges([_body_pr()])
    assert marges == MARGES_DEFAUT_EMU
    assert origine == "defaut_declare", "rendre un defaut est permis, le deguiser non"


def test_rien_a_consulter_rend_inconnues_et_non_un_defaut() -> None:
    """Le troisieme cas, que python-pptx ne distingue pas.

    Sans aucun `a:bodyPr` a lire, on ne sait pas -- et `inconnues` fait partir
    le budget en `indisponible` au lieu de le calculer sur une supposition.
    """
    _, origine = resoudre_marges([])
    assert origine == "inconnues"


def test_la_diapositive_gagne_sur_la_mise_en_page() -> None:
    """L'ordre de la chaine **est** la regle d'heritage."""
    marges, _ = resoudre_marges([_body_pr(lIns="1000"), _body_pr(lIns="9999")])
    assert marges["gauche"] == 1000


def test_la_mise_en_page_sert_quand_la_diapositive_se_tait() -> None:
    marges, origine = resoudre_marges([_body_pr(), _body_pr(lIns="777")])
    assert marges["gauche"] == 777
    assert origine == "lues"


def test_une_valeur_illisible_est_ignoree_et_non_devinee() -> None:
    marges, _ = resoudre_marges([_body_pr(lIns="beaucoup"), _body_pr(lIns="500")])
    assert marges["gauche"] == 500


# --------------------------------------------------- attributs et ajustement


def test_l_enroulement_et_l_ancrage_remontent() -> None:
    chaine = [_body_pr(), _body_pr(wrap="none", anchor="ctr")]
    assert resoudre_attribut(chaine, "wrap") == "none"
    assert resoudre_attribut(chaine, "anchor") == "ctr"


def test_un_attribut_absent_rend_none_et_non_un_defaut() -> None:
    assert resoudre_attribut([_body_pr()], "anchor") is None


@pytest.mark.parametrize(
    ("balise", "attendu"),
    [
        ("a:noAutofit", "aucun"),
        ("a:spAutoFit", "forme_s_adapte"),
        ("a:normAutofit", "texte_se_reduit"),
    ],
)
def test_l_ajustement_est_traduit_en_consequence(balise: str, attendu: str) -> None:
    noeud = _body_pr()
    etree.SubElement(noeud, qn(balise))
    assert resoudre_autofit([noeud]) == attendu


def test_aucun_ajustement_declare_rend_none() -> None:
    assert resoudre_autofit([_body_pr()]) is None


# ------------------------------------------------------------ sur un vrai .pptx


def test_une_zone_de_texte_neuve_ne_renvoie_pas_a_la_ligne(tmp_path: Path) -> None:
    """Fait mesure, et contre-intuitif : `add_textbox` ecrit `wrap="none"`.

    Le budget d'un tel cadre n'est pas « n lignes de largeur W » mais « une
    ligne de largeur illimitee », et la forme s'etend au lieu de deborder --
    jusqu'a recouvrir ses voisines, ce qui ne se voit qu'a la projection.
    """
    presentation = Presentation()
    diapositive = presentation.slides.add_slide(presentation.slide_layouts[6])
    forme = diapositive.shapes.add_textbox(Emu(914400), Emu(914400), Emu(2743200), Emu(914400))

    boite = boite_de_forme(forme)
    assert boite is not None
    assert boite.renvoi_a_la_ligne is False
    assert boite.ajustement_automatique == "forme_s_adapte"
    assert "recouvrir ses voisines" in boite.consequence_du_depassement


def test_une_forme_sans_geometrie_rend_none(tmp_path: Path) -> None:
    class Creuse:
        width = None
        height = None
        element = None

    assert boite_de_forme(Creuse()) is None


def test_la_chaine_d_heritage_ignore_les_parents_muets() -> None:
    class Sans:
        element = None

    assert chaine_d_heritage(Sans(), Sans(), Sans()) == []


def test_les_styles_de_corps_du_masque_sont_lus() -> None:
    """Les deux contre-intuitions du barème, verifiees sur le masque livre."""
    presentation = Presentation()
    niveaux = styles_de_corps(presentation.slide_masters[0])
    assert niveaux, "le masque de reference porte bien un bodyStyle"

    premier = niveaux[0]
    assert premier["corps_points"] is not None
    # `indent` negatif : la premiere ligne part plus a gauche que les suivantes,
    # donc elle est plus large.
    assert premier["retrait_premiere_ligne_emu"] is not None
    assert premier["retrait_premiere_ligne_emu"] <= premier["retrait_emu"]

    if len(niveaux) >= 3:
        # Le corps decroit avec le niveau : c'est ce qui fait que le budget en
        # signes, lui, **augmente**.
        assert niveaux[2]["corps_points"] < premier["corps_points"]


def test_un_objet_sans_masque_rend_une_liste_vide() -> None:
    class Sans:
        element = None

    assert styles_de_corps(Sans()) == []
