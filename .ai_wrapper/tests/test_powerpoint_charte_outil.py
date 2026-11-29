"""Les gestes de charte exposes : `pptx_charte`, et surtout **ses apercus**.

L'autovalidation etant active sur ce poste, aucune fenetre ne s'ouvre
reellement : la ligne d'apercu est **la seule description que l'utilisateur
aura du geste**. « Poser un logo » ne vaut donc rien ; sur quelle partie, a
quelle taille et avec quel texte de remplacement, oui.

C'est pourquoi la moitie des tests d'ici portent sur le **contenu de l'apercu**
et non sur l'effet dans le fichier.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pptx import Presentation
from tests.test_office_charte import _png_minimal

from aiw.errors import DocumentError
from aiw.office.verify import verify_file


@pytest.fixture
def deck(workspace: Path) -> Path:
    chemin = workspace / "deck.pptx"
    presentation = Presentation()
    presentation.slides.add_slide(presentation.slide_layouts[6])
    presentation.save(str(chemin))
    return chemin


@pytest.fixture
def controleur(runtime):
    return runtime.powerpoint()


def _apercu(controleur, deck: Path, operation: str, params: dict):
    return controleur.preview_package_edit(deck.name, operation, params)


# ------------------------------------------------------------------- le fond


def test_l_apercu_du_fond_montre_l_avant_et_l_apres(controleur, deck: Path) -> None:
    """L'effet, pas l'intention : ce que l'utilisateur lit doit se verifier.

    Fait mesure au passage, et contre-intuitif : **le masque de reference porte
    deja un fond explicite** (`theme:bg1`). L'apercu montre donc un remplacement,
    pas une pose sur du vide -- et c'est bien ce qu'il faut montrer.
    """
    apercu = _apercu(controleur, deck, "set_background", {"role_de_theme": "accent1"})
    assert "avant : couleur unie theme:bg1" in apercu.body
    assert "apres : couleur unie theme:accent1" in apercu.body
    assert any(nom == "Partie" for nom, _ in apercu.details)


def test_l_apercu_dit_quand_il_n_y_avait_aucun_fond(controleur, deck: Path) -> None:
    """Une diapositive, elle, n'en porte pas : l'apercu le dit en clair."""
    apercu = _apercu(
        controleur,
        deck,
        "set_background",
        {"etage": "diapositive", "index": 0, "role_de_theme": "accent1"},
    )
    assert "avant : aucun fond propre (herite de l'etage superieur)" in apercu.body


def test_le_fond_est_pose_sur_le_masque_par_defaut(controleur, deck: Path) -> None:
    """Ce qui est pose en haut se maintient.

    `accent3` et non `accent2` : sur le theme par defaut, le texte noir tombe a
    4,4995:1 sur `accent2`, sous le seuil -- ce fond est desormais refuse.
    """
    apercu = _apercu(controleur, deck, "set_background", {"role_de_theme": "accent3"})
    partie = dict(apercu.details)["Partie"]
    assert partie.startswith("ppt/slideMasters/")

    controleur.apply_package_edit(apercu)
    rapport = verify_file(deck)
    assert rapport["conforme"], rapport["erreurs"]

    relu = Presentation(str(deck))
    # Le masque porte le fond ; la diapositive n'en porte pas de propre.
    from aiw.office.charte import decrire_fond
    from aiw.office.ns import qn

    masque = relu.slide_masters[0].element.find(qn("p:cSld"))
    diapositive = relu.slides[0].element.find(qn("p:cSld"))
    assert decrire_fond(masque) == {
        "nature": "couleur unie",
        "reference": "theme:accent3",
    }
    assert decrire_fond(diapositive) is None


# --------------------------------------------------------------- le contraste


def test_un_fond_illisible_est_refuse_avant_la_fenetre(controleur, deck: Path) -> None:
    """La passerelle pose ce fond : sous le seuil, c'est un refus -- et le refus
    dit par quoi le remplacer, calcule sur les memes couleurs."""
    with pytest.raises(DocumentError) as refus:
        _apercu(controleur, deck, "set_background", {"role_de_theme": "accent2"})
    message = refus.value.message
    # Tronque, jamais arrondi : 4,4995 ne s'affiche pas « 4,50 » a cote d'un seuil de 4,5.
    assert "4.49:1" in message
    assert message.count("Contraste insuffisant") == 1, "titres et corps : un seul motif"
    assert "bg1 (21.00:1)" in message and "accent3" in message
    # Rien n'a ete ecrit : le refus vient de l'apercu.
    from aiw.office.charte import decrire_fond
    from aiw.office.ns import qn

    masque = Presentation(str(deck)).slide_masters[0].element.find(qn("p:cSld"))
    assert decrire_fond(masque)["reference"] == "theme:bg1"


def test_un_fond_lisible_montre_son_contraste(controleur, deck: Path) -> None:
    apercu = _apercu(controleur, deck, "set_background", {"role_de_theme": "accent3"})
    details = dict(apercu.details)
    assert "conforme" in details["Contraste titres"]
    assert "#000000 sur #9BBB59" in details["Contraste corps"]


def test_retirer_un_fond_ne_refuse_jamais_ce_qu_il_revele(controleur, deck: Path) -> None:
    """Ce qu'on retrouve en retirant son fond vient du modele : constat seulement."""
    apercu = _apercu(controleur, deck, "set_background", {"role_de_theme": None})
    assert any(nom.startswith("Contraste") for nom, _ in apercu.details)


# ------------------------------------------------------------ le style global


def test_le_style_global_pose_l_echelle_sur_le_masque(controleur, deck: Path) -> None:
    """Titre et quatre niveaux, a l'echelle de la hauteur du deck, et relus
    ensuite par la reconnaissance -- sans marque cachee."""
    apercu = _apercu(controleur, deck, "set_text_scale", {"cle": "institutionnel"})
    details = dict(apercu.details)
    assert details["Style"] == "institutionnel (institutionnel)"
    assert details["corps_0"].endswith("-> 24 pt")  # 4,45 % de 7,5 pouces
    assert details["titre"].endswith("-> 37.5 pt")
    assert "sous_titre" not in details, "sans emplacement dans le masque : non pose"

    controleur.apply_package_edit(apercu)
    assert verify_file(deck)["conforme"]
    lu = controleur.styles_globaux(deck.name)
    assert lu["masques"][0]["style_reconnu"] == "institutionnel"
    assert lu["masques"][0]["echelle_actuelle"]["corps_0"] == 24.0


def test_le_style_global_ne_se_pose_que_sur_le_masque(controleur, deck: Path) -> None:
    with pytest.raises(DocumentError, match="sur le masque"):
        _apercu(
            controleur,
            deck,
            "set_text_scale",
            {"cle": "atelier", "etage": "diapositive", "index": 0},
        )


def test_le_style_global_nomme_ce_qui_ne_suivra_pas(controleur, deck: Path) -> None:
    """La mise en page « Titre » du modele par defaut impose son sous-titre :
    l'echelle du masque ne l'atteindra pas, et l'apercu le dit."""
    apercu = _apercu(controleur, deck, "set_text_scale", {"cle": "dix_vingt_trente"})
    details = dict(apercu.details)
    assert "Ne suivront pas" in details
    assert "Regle du style" in details
    # Le plancher du style est tenu : aucun niveau sous 30 points.
    assert all(
        float(valeur.split("-> ")[1].split(" pt")[0]) >= 30
        for role, valeur in apercu.details
        if role.startswith("corps_") or role == "titre"
    )


def test_un_fond_sur_une_diapositive_avertit_qu_il_fige(controleur, deck: Path) -> None:
    """Le geste reste possible -- c'est parfois voulu -- mais il se dit."""
    apercu = _apercu(
        controleur,
        deck,
        "set_background",
        {"etage": "diapositive", "index": 0, "role_de_theme": "accent3"},
    )
    attention = dict(apercu.details).get("Attention", "")
    assert "fige" in attention
    assert "masque" in attention


def test_retirer_un_fond_absent_est_refuse(controleur, deck: Path) -> None:
    """Un geste sans effet se refuse plutot que de rendre « rien a faire ».

    La diapositive est la partie qui n'en porte pas : le masque, lui, porte un
    `theme:bg1` explicite, et l'y retirer est un geste reel.
    """
    with pytest.raises(DocumentError, match="aucun fond propre"):
        _apercu(
            controleur,
            deck,
            "set_background",
            {"etage": "diapositive", "index": 0, "role_de_theme": None},
        )


def test_retirer_le_fond_du_masque_fonctionne(controleur, deck: Path) -> None:
    """Le contre-exemple : la ou il y en a un, le retrait a bien lieu."""
    apercu = _apercu(controleur, deck, "set_background", {"role_de_theme": None})
    assert "apres : aucun fond propre" in apercu.body


def test_un_etage_inconnu_est_refuse_en_listant(controleur, deck: Path) -> None:
    with pytest.raises(DocumentError, match="masque, mise_en_page, diapositive"):
        _apercu(
            controleur, deck, "set_background", {"etage": "bandeau", "role_de_theme": "accent1"}
        )


def test_un_index_hors_limites_donne_le_compte_reel(controleur, deck: Path) -> None:
    with pytest.raises(DocumentError, match="index valides"):
        _apercu(
            controleur,
            deck,
            "set_background",
            {"etage": "masque", "index": 9, "role_de_theme": "accent1"},
        )


# ------------------------------------------------------------------- le logo


def test_l_apercu_du_logo_dit_tout_ce_qui_compte(
    controleur, deck: Path, workspace: Path
) -> None:
    """**Le test le plus important de ce fichier.**

    Aucune fenetre ne s'ouvre : cette ligne est la seule description du geste.
    Elle doit donc porter la partie visee, la taille reelle et le texte de
    remplacement -- « poser le logo » ne se verifie pas.
    """
    (workspace / "logo.png").write_bytes(_png_minimal())
    apercu = _apercu(
        controleur,
        deck,
        "set_logo",
        {
            "image_path": "logo.png",
            "texte_de_remplacement": "Logo de l'etablissement",
            "largeur_pouces": 2.0,
        },
    )
    details = dict(apercu.details)
    assert details["Partie"].startswith("ppt/slideMasters/")
    assert "2 x 1 px" in details["Source"]
    assert "2.00 x 1.00 pouces" in details["Taille posee"]
    assert details["Texte de remplacement"] == "Logo de l'etablissement"
    assert "Logo de l'etablissement" in apercu.body


def test_un_logo_pose_reste_conforme(controleur, deck: Path, workspace: Path) -> None:
    (workspace / "logo.png").write_bytes(_png_minimal())
    apercu = _apercu(
        controleur,
        deck,
        "set_logo",
        {"image_path": "logo.png", "texte_de_remplacement": "Logo", "largeur_pouces": 1.0},
    )
    controleur.apply_package_edit(apercu)
    rapport = verify_file(deck)
    assert rapport["conforme"], rapport["erreurs"]
    assert "Logo" in [f.name for f in Presentation(str(deck)).slide_masters[0].shapes]


def test_un_logo_deforme_est_refuse_en_nommant_les_deux_rapports(
    controleur, deck: Path, workspace: Path
) -> None:
    """Un logo etire est le defaut de charte le plus visible et le moins signale."""
    (workspace / "logo.png").write_bytes(_png_minimal())  # 2x1, rapport 2,0
    with pytest.raises(DocumentError, match="deformation"):
        _apercu(
            controleur,
            deck,
            "set_logo",
            {
                "image_path": "logo.png",
                "texte_de_remplacement": "Logo",
                "largeur_pouces": 2.0,
                "hauteur_pouces": 2.0,  # rapport 1,0 au lieu de 2,0
            },
        )


def test_la_deformation_acceptee_inscrit_la_mention(
    controleur, deck: Path, workspace: Path
) -> None:
    """Le parametre n'annule pas le calcul : il inscrit la mention."""
    (workspace / "logo.png").write_bytes(_png_minimal())
    apercu = _apercu(
        controleur,
        deck,
        "set_logo",
        {
            "image_path": "logo.png",
            "texte_de_remplacement": "Logo",
            "largeur_pouces": 2.0,
            "hauteur_pouces": 2.0,
            "deformation_acceptee": True,
        },
    )
    assert "Deformation acceptee" in dict(apercu.details)


def test_un_logo_sans_texte_de_remplacement_est_refuse(
    controleur, deck: Path, workspace: Path
) -> None:
    (workspace / "logo.png").write_bytes(_png_minimal())
    with pytest.raises(DocumentError, match="texte_de_remplacement"):
        _apercu(
            controleur,
            deck,
            "set_logo",
            {"image_path": "logo.png", "texte_de_remplacement": "  "},
        )


# ---------------------------------------------------------- les emplacements


def test_l_apercu_des_emplacements_montre_le_changement(controleur, deck: Path) -> None:
    apercu = _apercu(
        controleur, deck, "set_hf", {"etage": "mise_en_page", "visibilite": {"numero": False}}
    )
    assert "numero" in apercu.body
    assert "visible -> masque" in apercu.body


def test_regler_les_emplacements_sur_une_diapositive_est_refuse(
    controleur, deck: Path
) -> None:
    """Le schema ne l'admet pas : c'est une propriete de la mise en page."""
    with pytest.raises(DocumentError, match="pas de la diapositive"):
        _apercu(
            controleur,
            deck,
            "set_hf",
            {"etage": "diapositive", "index": 0, "visibilite": {"pied": False}},
        )


def test_une_visibilite_vide_est_refusee(controleur, deck: Path) -> None:
    with pytest.raises(DocumentError, match="objet non vide"):
        _apercu(controleur, deck, "set_hf", {"etage": "mise_en_page", "visibilite": {}})


def test_les_emplacements_restent_conformes(controleur, deck: Path) -> None:
    apercu = _apercu(
        controleur, deck, "set_hf", {"etage": "mise_en_page", "visibilite": {"pied": False}}
    )
    controleur.apply_package_edit(apercu)
    rapport = verify_file(deck)
    assert rapport["conforme"], rapport["erreurs"]
