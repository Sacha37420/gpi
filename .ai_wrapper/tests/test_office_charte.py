"""Fond, emplacements de pied et `p:hf`.

Deux tests portent plus que les autres :

- `test_le_fond_pose_passe_la_garde_d_ordre` **confronte le geste de ce lot a la
  garde ecrite par ce meme lot**. Une garde jamais opposee au geste qu'elle doit
  couvrir est une garde qu'on croit avoir ; ce depot en a fait la demonstration
  plusieurs fois ;
- `test_ecrire_dans_un_emplacement_masque_nomme_le_reglage` garde le piege du
  contenu present dans le fichier et invisible a l'ecran.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from lxml import etree
from pptx import Presentation

from aiw.office.charte import (
    EMPLACEMENTS,
    decrire_fond,
    lire_hf,
    poser_fond_theme,
    poser_hf,
    refus_d_emplacement_masque,
    retirer_fond,
)
from aiw.office.ns import qn
from aiw.office.schema import CSLD_SEQUENCE, is_ordered
from aiw.office.verify import verify_file

# ------------------------------------------------------------------- le fond


def _csld() -> etree._Element:
    """Un `p:cSld` realiste : un `p:spTree`, et rien d'autre."""
    csld = etree.Element(qn("p:cSld"))
    etree.SubElement(csld, qn("p:spTree"))
    return csld


def test_le_fond_est_le_premier_enfant() -> None:
    """`p:bg` avant `p:spTree`, sinon PowerPoint repare en silence."""
    csld = _csld()
    poser_fond_theme(csld, "accent1")
    enfants = [etree.QName(e).localname for e in csld]
    assert enfants[0] == "bg"
    assert is_ordered(csld, CSLD_SEQUENCE)


def test_le_fond_suit_le_theme_et_non_une_valeur_figee() -> None:
    """Une couleur de theme se pose par son role : un changement de charte
    l'emporte avec lui. Une valeur hexadecimale figerait."""
    csld = _csld()
    poser_fond_theme(csld, "accent2")
    assert csld.find(f".//{qn('a:schemeClr')}").get("val") == "accent2"
    assert csld.find(f".//{qn('a:srgbClr')}") is None


def test_reposer_un_fond_ne_l_empile_pas() -> None:
    csld = _csld()
    poser_fond_theme(csld, "accent1")
    poser_fond_theme(csld, "accent3")
    assert len(csld.findall(qn("p:bg"))) == 1
    assert csld.find(f".//{qn('a:schemeClr')}").get("val") == "accent3"
    assert is_ordered(csld, CSLD_SEQUENCE)


def test_un_role_vide_est_refuse() -> None:
    with pytest.raises(ValueError, match="role de theme"):
        poser_fond_theme(_csld(), "  ")


def test_retirer_le_fond_rend_la_diapositive_a_sa_mise_en_page() -> None:
    csld = _csld()
    poser_fond_theme(csld, "accent1")
    assert retirer_fond(csld) is True
    assert csld.find(qn("p:bg")) is None
    assert retirer_fond(csld) is False, "retirer deux fois n'est pas une erreur"


def test_le_fond_se_decrit_par_son_role() -> None:
    csld = _csld()
    assert decrire_fond(csld) is None
    poser_fond_theme(csld, "accent4")
    decrit = decrire_fond(csld)
    assert decrit == {"nature": "couleur unie", "reference": "theme:accent4"}


# ------------------------- le geste de ce lot, confronte a la garde de ce lot


def test_le_fond_pose_passe_la_garde_d_ordre(tmp_path: Path) -> None:
    """**Le geste de ce lot, oppose a la garde ecrite par ce meme lot.**

    Ecrire le fond, puis relancer `office_verify` : une garde qu'on n'a jamais
    confrontee a son propre geste est une garde qu'on croit avoir.
    """
    chemin = tmp_path / "fond.pptx"
    presentation = Presentation()
    diapositive = presentation.slides.add_slide(presentation.slide_layouts[6])
    csld = diapositive.element.find(qn("p:cSld"))
    poser_fond_theme(csld, "accent1")
    presentation.save(str(chemin))

    rapport = verify_file(chemin)
    mal_places = [
        i for i in rapport["erreurs"] if i.get("code") == "enfant_mal_place"
    ]
    assert not mal_places, f"le fond pose par ce lot doit etre conforme : {mal_places}"
    assert rapport["conforme"]


def test_un_fond_appondu_naivement_est_signale(tmp_path: Path) -> None:
    """Le contre-exemple, pour montrer que la garde mord bien sur ce geste-la.

    Si ce test passait sans erreur, le precedent ne prouverait rien.
    """
    chemin = tmp_path / "naif.pptx"
    presentation = Presentation()
    diapositive = presentation.slides.add_slide(presentation.slide_layouts[6])
    csld = diapositive.element.find(qn("p:cSld"))
    poser_fond_theme(csld, "accent1")
    # Le geste interdit : deplacer le fond en dernier, comme le ferait un
    # `append` naif sur une partie qui porte deja un `p:spTree`.
    fond = csld.find(qn("p:bg"))
    csld.remove(fond)
    csld.append(fond)
    presentation.save(str(chemin))

    rapport = verify_file(chemin, reopen=False)
    assert not rapport["conforme"]
    assert any(i.get("code") == "enfant_mal_place" for i in rapport["erreurs"])


# --------------------------------------------------------------------- p:hf


def test_l_absence_de_hf_veut_dire_tout_visible() -> None:
    """Le texte de la norme : un attribut absent vaut `true`.

    Lire « pas de `p:hf` » comme « rien n'est visible » inverserait le sens.
    """
    presentation = Presentation()
    mise_en_page = presentation.slide_layouts[1]
    etat = lire_hf(mise_en_page.element)
    assert etat == dict.fromkeys(EMPLACEMENTS, True)


def test_masquer_un_emplacement_ecrit_zero() -> None:
    presentation = Presentation()
    racine = presentation.slide_layouts[1].element
    poser_hf(racine, {"numero": False})
    assert lire_hf(racine)["numero"] is False
    assert racine.find(qn("p:hf")).get("sldNum") == "0"


def test_reactiver_retire_l_attribut_plutot_que_d_ecrire_un() -> None:
    """Le defaut du schema est deja `true` : un fichier qui ne dit rien se
    relit plus simplement qu'un fichier qui redit le defaut."""
    presentation = Presentation()
    racine = presentation.slide_layouts[1].element
    poser_hf(racine, {"pied": False})
    poser_hf(racine, {"pied": True})
    assert racine.find(qn("p:hf")).get("ftr") is None
    assert lire_hf(racine)["pied"] is True


def test_le_hf_est_pose_a_sa_place_de_schema() -> None:
    from aiw.office.schema import SLDLAYOUT_SEQUENCE

    presentation = Presentation()
    racine = presentation.slide_layouts[1].element
    poser_hf(racine, {"date": False})
    assert is_ordered(racine, SLDLAYOUT_SEQUENCE)


def test_un_hf_sur_une_diapositive_est_refuse() -> None:
    """Le schema ne l'admet pas : la visibilite est une propriete de la mise en
    page, pas de la diapositive."""
    presentation = Presentation()
    diapositive = presentation.slides.add_slide(presentation.slide_layouts[1])
    with pytest.raises(ValueError, match="ne se pose pas"):
        poser_hf(diapositive.element, {"pied": False})


def test_un_emplacement_inconnu_est_refuse_en_listant() -> None:
    presentation = Presentation()
    with pytest.raises(ValueError, match="Emplacement inconnu"):
        poser_hf(presentation.slide_layouts[1].element, {"bandeau": False})


# ------------------------------------------- le refus qui nomme le reglage


def test_ecrire_dans_un_emplacement_masque_nomme_le_reglage() -> None:
    """Le pire des deux mondes : present dans le fichier, invisible a l'ecran.

    Rien ne le signale ni a l'ecriture ni a la relecture. Le refus doit donc
    nommer **le reglage a changer**, comme le fait deja le cote Word pour
    `premiere_page_differente` -- « ca ne s'affichera pas » sans dire quoi
    changer laisse l'agent deviner, et il devinera mal.
    """
    presentation = Presentation()
    racine = presentation.slide_layouts[1].element
    poser_hf(racine, {"numero": False})

    motif = refus_d_emplacement_masque(racine, "numero", ou="la mise en page 1")
    assert motif is not None
    assert "p:hf/@sldNum" in motif, "le refus doit nommer l'attribut exact"
    assert "la mise en page 1" in motif, "et ou le changer"
    assert "invisible a l'ecran" in motif


def test_aucun_refus_quand_l_emplacement_est_visible() -> None:
    presentation = Presentation()
    racine = presentation.slide_layouts[1].element
    assert refus_d_emplacement_masque(racine, "pied", ou="la mise en page 1") is None


def test_un_emplacement_inconnu_se_signale_aussi() -> None:
    presentation = Presentation()
    motif = refus_d_emplacement_masque(
        presentation.slide_layouts[1].element, "bandeau", ou="la mise en page 1"
    )
    assert motif is not None and "inconnu" in motif


# -------------------------------------------------------------------- le logo


def _png_minimal() -> bytes:
    """Un PNG 2x1 valide, fabrique par le test. Aucun fichier exterieur."""
    import struct
    import zlib

    largeur, hauteur = 2, 1
    brut = b"\x00" + b"\xff\x00\x00" + b"\x00\xff\x00"

    def bloc(tag: bytes, donnees: bytes) -> bytes:
        return (
            struct.pack(">I", len(donnees))
            + tag
            + donnees
            + struct.pack(">I", zlib.crc32(tag + donnees) & 0xFFFFFFFF)
        )

    entete = struct.pack(">IIBBBBB", largeur, hauteur, 8, 2, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + bloc(b"IHDR", entete)
        + bloc(b"IDAT", zlib.compress(brut))
        + bloc(b"IEND", b"")
    )


def _paquet(tmp_path: Path):
    from aiw.office.package import OoxmlPackage

    chemin = tmp_path / "base.pptx"
    Presentation().save(str(chemin))
    return OoxmlPackage.open(chemin), chemin


def test_le_logo_se_pose_sur_le_masque(tmp_path: Path) -> None:
    """Sur le masque, pas sur trente diapositives : ce qui est pose en haut se
    maintient, ce qui est pose en bas fige."""
    from aiw.office.charte import poser_logo

    pkg, chemin = _paquet(tmp_path)
    partie = "ppt/slideMasters/slideMaster1.xml"
    poser_logo(
        pkg,
        partie,
        _png_minimal(),
        ".png",
        x_emu=100000,
        y_emu=100000,
        cx_emu=914400,
        cy_emu=457200,
        shape_id=99,
        texte_de_remplacement="Logo de l'etablissement",
    )
    pkg.save(chemin)

    rapport = verify_file(chemin)
    assert rapport["conforme"], f"logo non conforme : {rapport['erreurs']}"

    relu = Presentation(str(chemin))
    noms = [f.name for f in relu.slide_masters[0].shapes]
    assert "Logo" in noms


def test_le_logo_exige_un_texte_de_remplacement(tmp_path: Path) -> None:
    """Sans lui, la figure est muette pour un lecteur d'ecran."""
    from aiw.office.charte import poser_logo

    pkg, _ = _paquet(tmp_path)
    with pytest.raises(ValueError, match="texte_de_remplacement"):
        poser_logo(
            pkg,
            "ppt/slideMasters/slideMaster1.xml",
            _png_minimal(),
            ".png",
            x_emu=0,
            y_emu=0,
            cx_emu=914400,
            cy_emu=457200,
            shape_id=99,
            texte_de_remplacement="   ",
        )


def test_le_logo_porte_son_texte_de_remplacement(tmp_path: Path) -> None:
    from aiw.office.charte import poser_logo

    pkg, chemin = _paquet(tmp_path)
    pic = poser_logo(
        pkg,
        "ppt/slideMasters/slideMaster1.xml",
        _png_minimal(),
        ".png",
        x_emu=0,
        y_emu=0,
        cx_emu=914400,
        cy_emu=457200,
        shape_id=99,
        texte_de_remplacement="Logo du Cerema",
    )
    cnv = pic.find(f".//{qn('p:cNvPr')}")
    assert cnv.get("descr") == "Logo du Cerema"
    # `p:nvPr` absent est silencieux a l'ecriture et ne sort que bien plus tard.
    assert pic.find(f".//{qn('p:nvPr')}") is not None


def test_deux_logos_ne_se_recouvrent_pas(tmp_path: Path) -> None:
    """Chaque media prend un nom libre : on ne reecrit jamais une partie."""
    from aiw.office.charte import poser_logo

    pkg, _ = _paquet(tmp_path)
    for identifiant in (98, 99):
        poser_logo(
            pkg,
            "ppt/slideMasters/slideMaster1.xml",
            _png_minimal(),
            ".png",
            x_emu=0,
            y_emu=0,
            cx_emu=914400,
            cy_emu=457200,
            shape_id=identifiant,
            texte_de_remplacement="Logo",
        )
    medias = [n for n in pkg.partnames() if n.startswith("ppt/media/aiw_logo")]
    assert len(medias) == 2


# ------------------------------------------------- l'interdit de la deformation


def test_un_rapport_respecte_ne_produit_aucun_refus() -> None:
    from aiw.office.charte import verifier_rapport

    # 200x100 px, soit 2,0 ; demande 2 x 1 pouce, soit 2,0 aussi.
    assert verifier_rapport(200, 100, 1828800, 914400) is None


def test_une_deformation_est_refusee_en_nommant_les_deux_rapports() -> None:
    """Un logo etire est le defaut de charte le plus visible et le moins signale."""
    from aiw.office.charte import verifier_rapport

    motif = verifier_rapport(1200, 400, 3657600, 1828800)  # 3,0 contre 2,0
    assert motif is not None
    assert "3.000" in motif and "2.000" in motif
    assert "%" in motif, "le pourcentage de deformation doit figurer"
    assert "Corrige" in motif, "un refus sans correction laisse chercher"
    assert "deformation_acceptee" in motif


def test_sans_rapport_source_il_n_y_a_rien_a_comparer() -> None:
    """Un metafichier dont on ne lit pas la taille : le dire vaut mieux que de
    laisser croire qu'un controle a eu lieu."""
    from aiw.office.charte import verifier_rapport

    assert verifier_rapport(0, 0, 914400, 914400) is None


def test_la_tolerance_absorbe_un_arrondi_de_pouces() -> None:
    """Un rapport calcule depuis des pouces arrondis ne retombe jamais
    exactement sur celui de la source."""
    from aiw.office.charte import verifier_rapport

    # 3,000 contre 2,995 : sous le pour cent, donc pas de refus.
    assert verifier_rapport(1200, 400, 3657600, 1221600) is None
