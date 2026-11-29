"""PowerPoint : mises en page, groupes, espaces reserves, figures, modeles.

Ce que ces tests protegent tient a une particularite du format : **une
diapositive herite presque tout de sa mise en page**, et python-pptx ne resout
pas cet heritage. Un espace reserve vide n'a ni position, ni taille, ni police
propres ; les chercher par leur rang d'affichage donne un resultat qui marche
sur le modele par defaut et part de travers ailleurs.
"""

from __future__ import annotations

import base64
from pathlib import Path

import pytest
from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.enum.chart import XL_CHART_TYPE
from pptx.util import Inches, Pt

from aiw.config import Config
from aiw.controllers.powerpoint import PowerPointController
from aiw.errors import DocumentError
from aiw.office.slides import body_candidates, find_title, walk_shapes
from aiw.office.template import TEMPLATE_DIRNAME
from aiw.office.verify import assert_conform
from aiw.security import WorkspaceGuard

_MINI_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@pytest.fixture
def pptx(config: Config, guard: WorkspaceGuard) -> PowerPointController:
    return PowerPointController(config.powerpoint, guard)


@pytest.fixture
def deck(workspace: Path) -> str:
    (workspace / "pixel.png").write_bytes(_MINI_PNG)
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Ouverture"
    slide.placeholders[1].text_frame.text = "Un point"
    slide.shapes.add_picture(str(workspace / "pixel.png"), Inches(1), Inches(4), Inches(1))
    donnees = CategoryChartData()
    donnees.categories = ["a", "b"]
    donnees.add_series("mesure", (1.0, 2.0))
    slide.shapes.add_chart(
        XL_CHART_TYPE.COLUMN_CLUSTERED, Inches(4), Inches(4), Inches(3), Inches(2), donnees
    )
    prs.slides.add_slide(prs.slide_layouts[3])
    prs.save(str(workspace / "deck.pptx"))
    return "deck.pptx"


@pytest.fixture
def groupe(workspace: Path) -> str:
    """Une diapositive dont deux zones de texte vivent dans un groupe."""
    from pptx.util import Emu

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    tree = slide.shapes._spTree
    gabarit = (
        '<p:grpSp xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
        ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        "<p:nvGrpSpPr><p:cNvPr id=\"90\" name=\"Groupe\"/><p:cNvGrpSpPr/><p:nvPr/>"
        "</p:nvGrpSpPr>"
        "<p:grpSpPr><a:xfrm><a:off x='0' y='0'/><a:ext cx='5000000' cy='2000000'/>"
        "<a:chOff x='0' y='0'/><a:chExt cx='5000000' cy='2000000'/></a:xfrm></p:grpSpPr>"
        "</p:grpSp>"
    )
    from lxml import etree

    grp = etree.fromstring(gabarit)
    tree.append(grp)
    prs.save(str(workspace / "groupe.pptx"))

    # Deux zones de texte deplacees dans le groupe : c'est la configuration que
    # produit PowerPoint quand on groupe deux blocs.
    prs = Presentation(str(workspace / "groupe.pptx"))
    slide = prs.slides[0]
    for texte in ("Dans le groupe A", "Dans le groupe B"):
        boite = slide.shapes.add_textbox(Emu(0), Emu(0), Emu(2000000), Emu(500000))
        boite.text_frame.text = texte
        cible = [s for s in slide.shapes._spTree if s.tag.endswith("}grpSp")][0]
        cible.append(boite._element)
    prs.save(str(workspace / "groupe.pptx"))
    return "groupe.pptx"


def _editer(pptx: PowerPointController, path: str, operation: str, params: dict) -> dict:
    return pptx.apply_edit(pptx.preview_edit(path, operation, params))


def _paquet(pptx: PowerPointController, path: str, operation: str, params: dict) -> dict:
    return pptx.apply_package_edit(pptx.preview_package_edit(path, operation, params))


# ------------------------------------------------------- mises en page


def test_le_catalogue_donne_les_espaces_reserves_avec_leur_idx(
    pptx: PowerPointController, deck: str
) -> None:
    masques = pptx.layouts(deck)["masques"]
    assert len(masques) == 1
    noms = {m["nom"]: m for m in masques[0]["mises_en_page"]}
    assert "Two Content" in noms
    assert noms["Two Content"]["corps_disponibles"] == [1, 2]


def test_une_mise_en_page_sans_corps_est_signalee(
    pptx: PowerPointController, deck: str
) -> None:
    warnings = pptx.layouts(deck)["warnings"]
    assert any("aucun espace reserve au corps" in w for w in warnings)


def test_les_mises_en_page_a_plusieurs_corps_sont_signalees(
    pptx: PowerPointController, deck: str
) -> None:
    """Sans ce signal, le second corps est inatteignable et rien ne le dit."""
    warnings = pptx.layouts(deck)["warnings"]
    assert any("plusieurs corps" in w for w in warnings)


def test_le_corps_se_trouve_par_son_type_et_non_par_son_index(
    pptx: PowerPointController, workspace: Path
) -> None:
    """« Image avec legende » : l'index 1 est l'image, le corps est en 2."""
    prs = Presentation()
    layout = prs.slide_layouts[8]
    candidats = body_candidates(layout)
    from aiw.office.slides import placeholder_index, placeholder_type

    assert [placeholder_index(c) for c in candidats] == [2]
    assert placeholder_type(candidats[0]) == "BODY"


def test_le_titre_se_trouve_par_son_type(pptx: PowerPointController, workspace: Path) -> None:
    """Une diapositive de garde porte un `ctrTitle`, pas un `title`."""
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[0])
    titre = find_title(slide)
    assert titre is not None
    from aiw.office.slides import placeholder_type

    assert placeholder_type(titre) == "CENTER_TITLE"


# ------------------------------------------------------------- groupes


def test_la_lecture_descend_dans_les_groupes(
    pptx: PowerPointController, groupe: str
) -> None:
    formes = pptx.read(groupe)["slides"][0]["shapes"]
    textes = [f["text"] for f in formes if f["text"]]
    assert "Dans le groupe A" in textes
    assert "Dans le groupe B" in textes


def test_une_forme_de_groupe_porte_un_chemin_et_non_un_entier(
    pptx: PowerPointController, groupe: str
) -> None:
    formes = pptx.read(groupe)["slides"][0]["shapes"]
    imbriquees = [f for f in formes if isinstance(f["index"], str)]
    assert imbriquees
    assert all("." in f["index"] for f in imbriquees)


def test_la_lecture_previent_que_les_groupes_echappent_a_set_text(
    pptx: PowerPointController, groupe: str
) -> None:
    """L'avertissement doit **nommer le geste** qui ne les atteint pas.

    Il citait `pptx_set_text` ; la consolidation a fait de ce geste l'operation
    `poser_texte` du plan. Un avertissement qui renvoie vers un nom disparu
    est lu au moment ou l'agent est deja bloque : c'est la que ca coute le plus.
    """
    warnings = pptx.read(groupe)["warnings"]
    assert any("groupe" in w and "poser_texte" in w for w in warnings)


def test_l_apercu_montre_une_modification_faite_dans_un_groupe(
    pptx: PowerPointController, groupe: str
) -> None:
    """Sinon l'utilisateur valide un « aucune modification visible » qui est faux."""
    preview = pptx.preview_edit(
        groupe, "replace_text", {"search": "groupe A", "replace": "groupe Z"}
    )
    assert "groupe Z" in preview.body


def test_le_remplacement_de_texte_atteint_les_groupes(
    pptx: PowerPointController, groupe: str
) -> None:
    resultat = _editer(
        pptx, groupe, "replace_text", {"search": "Dans le groupe", "replace": "Repris"}
    )
    assert resultat["result"]["occurrences"] == 2


def test_le_remplacement_de_texte_atteint_les_notes(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    _editer(pptx, deck, "set_notes", {"slide_index": 0, "text": "Rappel : citer la source"})
    resultat = _editer(
        pptx, deck, "replace_text", {"search": "citer la source", "replace": "citer l_auteur"}
    )
    assert resultat["result"]["occurrences"] == 1


# --------------------------------------------------- espaces reserves


def test_un_espace_reserve_se_remplit_par_son_idx(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    _editer(
        pptx,
        deck,
        "set_placeholder",
        {"slide_index": 1, "ph_idx": 2, "lines": ["Second contenu"]},
    )
    assert_conform(workspace / deck)
    prs = Presentation(str(workspace / deck))
    textes = [
        s.text_frame.text
        for _c, s in walk_shapes(prs.slides[1], where="x")
        if getattr(s, "has_text_frame", False)
    ]
    assert "Second contenu" in textes


def test_les_niveaux_de_puce_sont_ecrits(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    """Ecrire un corps par bloc met tout au premier rang : la hierarchie se perd."""
    _editer(
        pptx,
        deck,
        "set_placeholder",
        {
            "slide_index": 0,
            "ph_idx": 1,
            "lines": ["Premier rang", {"texte": "Second rang", "niveau": 1}],
        },
    )
    prs = Presentation(str(workspace / deck))
    cadre = prs.slides[0].placeholders[1].text_frame
    assert [p.level for p in cadre.paragraphs] == [0, 1]


def test_un_idx_absent_liste_ceux_qui_existent(pptx: PowerPointController, deck: str) -> None:
    with pytest.raises(DocumentError, match="Elle en porte"):
        pptx.preview_edit(
            deck, "set_placeholder", {"slide_index": 0, "ph_idx": 42, "lines": ["x"]}
        )


def test_un_idx_prevu_mais_non_clone_est_explique(
    pptx: PowerPointController, deck: str
) -> None:
    """La diapositive 1 vient d'une mise en page a deux corps, dont un seul clone."""
    with pytest.raises(DocumentError, match="mise en page"):
        pptx.preview_edit(
            deck, "set_placeholder", {"slide_index": 1, "ph_idx": 9, "lines": ["x"]}
        )


# -------------------------------------------------------------- contenu


def test_un_tableau_s_ajoute_et_annonce_son_style(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    preview = pptx.preview_edit(
        deck, "add_table", {"slide_index": 0, "rows": [["a", "b"], ["1", "2"]]}
    )
    assert any("style du modele n'est pas applique" in str(v) for _, v in preview.details)
    pptx.apply_edit(preview)
    assert_conform(workspace / deck)


def test_les_notes_se_lisent_apres_avoir_ete_ecrites(
    pptx: PowerPointController, deck: str
) -> None:
    _editer(pptx, deck, "set_notes", {"slide_index": 0, "text": "Ligne 1\nLigne 2"})
    assert pptx.read(deck)["slides"][0]["notes"] == "Ligne 1\nLigne 2"


def test_deplacer_une_diapositive_montre_l_ordre_avant_et_apres(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    preview = pptx.preview_edit(deck, "move_slide", {"slide_index": 1, "vers": 0})
    assert "avant :" in preview.body and "apres :" in preview.body
    pptx.apply_edit(preview)
    assert_conform(workspace / deck)
    assert pptx.describe(deck)["slides_overview"][1]["title"] == "Ouverture"


def test_deplacer_une_diapositive_ne_change_que_l_ordre(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    avant = len(Presentation(str(workspace / deck)).slides)
    _editer(pptx, deck, "move_slide", {"slide_index": 0, "vers": 1})
    assert len(Presentation(str(workspace / deck)).slides) == avant


def test_deplacer_vers_la_meme_position_est_refuse(
    pptx: PowerPointController, deck: str
) -> None:
    with pytest.raises(DocumentError, match="deja a cette position"):
        pptx.preview_edit(deck, "move_slide", {"slide_index": 0, "vers": 0})


# -------------------------------------------------------------- figures


def test_l_inventaire_trouve_l_image_et_le_graphique(
    pptx: PowerPointController, deck: str
) -> None:
    par_type = pptx.figures(deck)["par_type"]
    assert par_type["image"] >= 1
    assert par_type["graphique"] == 1


def test_un_graphique_natif_s_insere_dans_une_diapositive(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    _paquet(
        pptx,
        deck,
        "add_chart",
        {
            "slide_index": 1,
            "type": "lignes",
            "categories": ["a", "b", "c"],
            "series": [{"nom": "serie", "valeurs": [1, 2, 3]}],
            "titre": "Suivi",
        },
    )
    assert_conform(workspace / deck)
    assert pptx.figures(deck)["par_type"]["graphique"] == 2


def test_une_figure_de_document_word_entre_dans_une_diapositive(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    from docx import Document
    from docx.shared import Inches as DInches

    doc = Document()
    doc.add_picture(str(workspace / "pixel.png"), width=DInches(2))
    doc.save(str(workspace / "rapport.docx"))

    resultat = _paquet(
        pptx,
        deck,
        "figure_copy",
        {"slide_index": 1, "source": "rapport.docx", "figure": 0},
    )
    assert resultat["result"]["type"] == "image"
    assert_conform(workspace / deck)
    # `p:nvPr` est obligatoire en PresentationML et absent de DrawingML : sans
    # lui, python-pptx leve des qu'il touche aux proprietes de la forme.
    prs = Presentation(str(workspace / deck))
    for _c, forme in walk_shapes(prs.slides[1], where="x"):
        if forme.shape_type is not None and hasattr(forme, "image"):
            assert forme.name


def test_l_extraction_ecrit_les_figures_annoncees(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    preview = pptx.preview_figure_extract(deck, [0], ".")
    resultat = pptx.apply_figure_extract(preview)
    assert resultat["total"] == 1
    assert (workspace / resultat["fichiers"][0]["fichier"]).exists()


# -------------------------------------------------------------- modeles


def test_un_modele_garde_les_masques_et_jette_les_diapositives(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    pptx.apply_template_capture(pptx.preview_template_capture(deck, "charte"))
    fichier = workspace / TEMPLATE_DIRNAME / "charte.pptx"
    assert fichier.exists()
    modele = Presentation(str(fichier))
    assert len(modele.slides) == 0
    assert len(modele.slide_layouts) == 11


def test_une_presentation_nait_du_modele(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    pptx.apply_template_capture(pptx.preview_template_capture(deck, "charte"))
    pptx.apply_create_from_template(
        pptx.preview_create_from_template("neuve.pptx", "charte", "Ouverture")
    )
    prs = Presentation(str(workspace / "neuve.pptx"))
    assert len(prs.slides) == 1
    assert find_title(prs.slides[0]).text_frame.text == "Ouverture"


def test_le_modele_capture_reste_utilisable(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    """Un modele qu'on ne peut pas rouvrir et completer ne sert a rien."""
    pptx.apply_template_capture(pptx.preview_template_capture(deck, "charte"))
    fichier = workspace / TEMPLATE_DIRNAME / "charte.pptx"
    prs = Presentation(str(fichier))
    slide = prs.slides.add_slide(prs.slide_layouts[1])
    slide.shapes.title.text = "Essai"
    prs.save(str(workspace / "essai.pptx"))
    assert Presentation(str(workspace / "essai.pptx")).slides[0].shapes.title.text == "Essai"


def test_partir_d_un_modele_inconnu_oriente_vers_la_liste(
    pptx: PowerPointController,
) -> None:
    with pytest.raises(DocumentError, match="pptx_templates"):
        pptx.preview_create_from_template("neuve.pptx", "absent")


# ---------------------------------------------------------- robustesse


def test_une_forme_non_geree_leve_une_erreur_lisible(
    pptx: PowerPointController, workspace: Path
) -> None:
    """Une annotation a l'encre fait lever un AttributeError nu a l'iteration."""
    from lxml import etree

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    encre = etree.fromstring(
        '<p:contentPart xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
        ' r:id="rId99"/>'
    )
    slide.shapes._spTree.append(encre)
    prs.save(str(workspace / "encre.pptx"))

    with pytest.raises(DocumentError, match="ne sait pas lire"):
        pptx.read("encre.pptx")


def test_une_forme_sans_geometrie_reconnue_ne_fait_pas_planter_la_lecture(
    pptx: PowerPointController, workspace: Path
) -> None:
    """`<p:sp>` sans prstGeom/custGeom/txBox : `.shape_type` leve `NotImplementedError`
    cote python-pptx, ce qui ne doit pas remonter tel quel a l'agent."""
    from lxml import etree

    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    exotique = etree.fromstring(
        '<p:sp xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"'
        ' xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
        '<p:nvSpPr><p:cNvPr id="55" name="Forme sans geometrie"/>'
        "<p:cNvSpPr/><p:nvPr/></p:nvSpPr>"
        "<p:spPr><a:xfrm><a:off x=\"0\" y=\"0\"/><a:ext cx=\"100\" cy=\"100\"/></a:xfrm></p:spPr>"
        "</p:sp>"
    )
    slide.shapes._spTree.append(exotique)
    prs.save(str(workspace / "exotique.pptx"))

    pptx.describe("exotique.pptx")  # ne doit pas lever

    lecture = pptx.read("exotique.pptx")
    formes = lecture["slides"][0]["shapes"]
    assert formes[-1]["kind"] == "inconnu"


def test_le_texte_d_un_espace_reserve_survit_a_une_mise_en_forme(
    pptx: PowerPointController, deck: str, workspace: Path
) -> None:
    prs = Presentation(str(workspace / deck))
    cadre = prs.slides[0].placeholders[1].text_frame
    cadre.paragraphs[0].runs[0].font.size = Pt(18)
    prs.save(str(workspace / deck))
    assert "Un point" in pptx.read(deck)["slides"][0]["shapes"][1]["text"]
