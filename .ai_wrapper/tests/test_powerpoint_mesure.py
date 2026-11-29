"""Le texte mesure pour de vrai : budget a la lecture, debordements a l'ecriture.

Avant ce lot, la couche `aiw.typo` etait complete et **inerte** : aucun outil
ne construisait de mesureur, `pptx_inspect(niveau='mises_en_page')` ne rendait
donc aucun budget, et un titre de trois lignes s'ecrivait sans un mot. Ces tests
passent par le controleur reel, sur le modele par defaut de python-pptx.

Les polices de la machine peuvent manquer (integration continue) : les tests
n'exigent jamais le regime `exact`, ils exigent qu'un regime soit **dit**.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pptx import Presentation

from aiw.office.geometrie_texte import resoudre_niveaux
from aiw.office.slides import placeholder_type


@pytest.fixture
def deck(workspace: Path) -> Path:
    chemin = workspace / "deck.pptx"
    presentation = Presentation()
    presentation.slides.add_slide(presentation.slide_layouts[1])
    presentation.save(str(chemin))
    return chemin


@pytest.fixture
def controleur(runtime):
    return runtime.powerpoint()


def _emplacements(lecture: dict) -> list[dict]:
    return [
        espace
        for masque in lecture["masques"]
        for mise_en_page in masque["mises_en_page"]
        for espace in mise_en_page["espaces_reserves"]
    ]


# ------------------------------------------------------------------ lecture


def test_la_lecture_des_mises_en_page_rend_enfin_un_budget(controleur, deck: Path) -> None:
    textuels = [e for e in _emplacements(controleur.layouts(deck.name)) if e["accepte_du_texte"]]
    assert textuels
    assert all("budget" in e for e in textuels), "chaque emplacement textuel a son budget"
    regimes = {e["budget"]["regime"] for e in textuels}
    assert regimes <= {"exact", "estime", "indisponible"}


def test_un_titre_est_mesure_au_corps_d_un_titre(controleur, deck: Path) -> None:
    """Le defaut corrige : le budget lisait `bodyStyle` pour tous les emplacements,
    et mesurait donc un titre au corps d'une puce (32 pt au lieu de 44)."""
    lecture = controleur.layouts(deck.name)
    par_mise_en_page = {
        mise_en_page["nom"]: {
            e["type"]: e.get("budget", {}) for e in mise_en_page["espaces_reserves"]
        }
        for mise_en_page in lecture["masques"][0]["mises_en_page"]
    }
    titre = par_mise_en_page["Title and Content"]["TITLE"]
    assert titre["corps_points"] == 44.0
    assert "titleStyle" in titre["corps_origine"]
    # Une mise en page qui impose son propre corps gagne sur le masque, et
    # l'origine le dit : c'est l'heritage remonte, pas un defaut.
    section = par_mise_en_page["Section Header"]["TITLE"]
    assert section["corps_points"] == 40.0
    assert section["corps_origine"].startswith("slideLayout")


def test_la_lecture_rend_le_contraste_et_l_echelle_de_chaque_masque(
    controleur, deck: Path
) -> None:
    masque = controleur.layouts(deck.name)["masques"][0]
    assert masque["contraste"]["fond_hex"] == "#FFFFFF"
    assert masque["contraste"]["textes"]["corps"]["etat"] == "conforme"
    assert masque["echelle_typographique"]["titre"] == 44.0
    assert masque["style_global"] is None, "le modele par defaut n'est d'aucun style"


def test_les_niveaux_remontent_l_interligne_et_l_espace_avant(deck: Path) -> None:
    """Ignorer les 20 % d'espace avant et l'interligne du masque ferait
    sous-estimer la hauteur d'un corps a puces -- le sens ou rien ne se voit."""
    presentation = Presentation(str(deck))
    corps = presentation.slides[0].placeholders[1]
    niveau = resoudre_niveaux(corps, placeholder_type(corps), presentation.slide_masters[0])[0]
    assert niveau["corps_points"] == 32.0
    assert niveau["espace_avant_points"] > 0
    assert "slideMaster1.xml" in niveau["origines"]["corps_points"]


# ------------------------------------------------------------------ ecriture


def test_un_titre_trop_long_deborde_et_le_plan_le_dit_avant_la_fenetre(
    controleur, deck: Path
) -> None:
    titre = "Anticiper les episodes de secheresse et de canicule sur le parc bati " * 4
    reponse = controleur.plan_add(
        deck.name, [{"operation": "add_slide", "layout": 1, "title": titre}]
    )
    assert reponse["debordements"], "un titre de quatre phrases ne tient pas en 44 pt"
    premier = reponse["debordements"][0]
    assert premier["etape"] == 1
    assert premier["lignes_posees"] > premier["lignes_tenables"]
    assert premier["regime"] in ("exact", "estime")
    assert "a_faire" in reponse

    apercu = controleur.preview_plan(reponse["plan_id"])
    assert "DEBORDEMENTS MESURES" in apercu.body


def test_un_texte_court_ne_deborde_pas(controleur, deck: Path) -> None:
    reponse = controleur.plan_add(
        deck.name,
        [{"operation": "add_slide", "layout": 1, "title": "Bilan", "body": ["Un point"]}],
    )
    assert "debordements" not in reponse


def test_un_debordement_ne_bloque_jamais_l_ecriture(controleur, deck: Path) -> None:
    """Un constat : en regime `estime`, refuser interdirait ce qui tient peut-etre."""
    corps = [f"Point numero {i} avec une phrase assez longue pour peser" for i in range(14)]
    reponse = controleur.plan_add(
        deck.name, [{"operation": "add_slide", "layout": 1, "title": "T", "body": corps}]
    )
    assert reponse["debordements"]
    controleur.apply_plan(controleur.preview_plan(reponse["plan_id"]))
    assert len(Presentation(str(deck)).slides) == 2
