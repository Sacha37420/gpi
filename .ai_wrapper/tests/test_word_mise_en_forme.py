"""Mise en forme d'un document Word : styles, mise en page, en-tetes et pieds.

Le fil directeur de ces tests : **le format impose des ordres et des exclusions
qui ne se signalent pas**. Un `w:pPr` dont le `w:jc` precede le `w:spacing`, une
police posee a cote de la police de theme qu'elle remplace, un en-tete de pages
paires sans le reglage qui l'affiche -- rien de tout cela ne leve d'erreur.
Le document s'enregistre, se relit, et se degrade a l'ouverture dans Word.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from docx import Document
from docx.oxml.ns import qn as wqn

from aiw.config import Config
from aiw.controllers.word import WordController
from aiw.errors import DocumentError
from aiw.office.ns import qn
from aiw.office.package import OoxmlPackage
from aiw.office.schema import (
    PPR_SEQUENCE,
    RPR_SEQUENCE,
    SECTPR_SEQUENCE,
    STYLE_SEQUENCE,
    is_ordered,
)
from aiw.office.styles import read_styles
from aiw.office.verify import assert_conform
from aiw.security import WorkspaceGuard


@pytest.fixture
def word(config: Config, guard: WorkspaceGuard) -> WordController:
    return WordController(config.word, guard)


@pytest.fixture
def note(workspace: Path) -> str:
    doc = Document()
    doc.add_heading("Titre", 1)
    doc.add_paragraph("Un paragraphe.")
    doc.add_paragraph("Un autre.")
    doc.save(str(workspace / "note.docx"))
    return "note.docx"


def _style(word: WordController, path: str, **params) -> dict:
    return word.apply_package_edit(word.preview_package_edit(path, "style_define", params))


def _page(word: WordController, path: str, **params) -> dict:
    return word.apply_edit(word.preview_edit(path, "section_setup", params))


def _entete(word: WordController, path: str, **params) -> dict:
    return word.apply_edit(word.preview_edit(path, "header_footer", params))


# ------------------------------------------------------- sequences du schema


def test_les_sequences_correspondent_a_celles_de_la_bibliotheque() -> None:
    """Le garde-fou des tables elles-memes.

    Les quatre sequences sont recopiees des sources de python-docx, qui
    transcrivent le `xsd:sequence` d'ISO 29500. Si la bibliotheque change, la
    divergence doit se voir ici -- pas six mois plus tard, dans un document qui
    s'ouvre mal.
    """
    import ast
    import pathlib

    import docx

    base = pathlib.Path(docx.__file__).parent / "oxml"
    cibles = {
        "CT_Style": (base / "styles.py", STYLE_SEQUENCE),
        "CT_RPr": (base / "text/font.py", RPR_SEQUENCE),
        "CT_PPr": (base / "text/parfmt.py", PPR_SEQUENCE),
        "CT_SectPr": (base / "section.py", SECTPR_SEQUENCE[2:]),
    }
    for classe, (chemin, attendue) in cibles.items():
        arbre = ast.parse(chemin.read_text(encoding="utf-8"))
        trouvee = None
        for node in ast.walk(arbre):
            if isinstance(node, ast.ClassDef) and node.name == classe:
                for stmt in node.body:
                    if (
                        isinstance(stmt, ast.Assign)
                        and getattr(stmt.targets[0], "id", "") == "_tag_seq"
                    ):
                        trouvee = tuple(ast.literal_eval(stmt.value))
        assert trouvee == tuple(attendue), f"{classe} a diverge de python-docx"


# ----------------------------------------------------------------- styles


def test_un_style_cree_est_relu_par_word(word: WordController, note: str, workspace: Path) -> None:
    resultat = _style(
        word,
        note,
        nom="Chapeau",
        type="paragraphe",
        base_sur="Normal",
        police={"nom": "Georgia", "taille_pt": 13.5, "italique": True, "couleur": "1F4E79"},
        paragraphe={"alignement": "justifie", "espace_apres_pt": 12},
    )
    assert resultat["result"]["cree"] is True
    assert_conform(workspace / note)
    doc = Document(str(workspace / note))
    doc.add_paragraph("Essai", style="Chapeau")
    doc.save(str(workspace / note))
    assert Document(str(workspace / note)).paragraphs[-1].style.name == "Chapeau"


def test_le_style_ecrit_respecte_l_ordre_du_schema(
    word: WordController, note: str, workspace: Path
) -> None:
    """Le defaut le plus couteux : Word repare, et la reparation retire le style."""
    _style(
        word,
        note,
        nom="Encadre",
        police={"nom": "Georgia", "taille_pt": 12, "gras": True, "souligne": True,
                "couleur": "FF0000", "majuscules": True},
        paragraphe={"alignement": "justifie", "espace_avant_pt": 6, "espace_apres_pt": 6,
                    "retrait_gauche_cm": 1.0, "saut_de_page_avant": True,
                    "solidaire_du_suivant": True, "niveau_plan": 1, "trame": "EEEEEE"},
    )
    pkg = OoxmlPackage.open(workspace / note)
    root = pkg.xml("word/styles.xml")
    cible = next(
        n for n in root.findall(qn("w:style")) if n.get(qn("w:styleId")) == "Encadre"
    )
    assert is_ordered(cible, STYLE_SEQUENCE)
    assert is_ordered(cible.find(qn("w:rPr")), RPR_SEQUENCE)
    assert is_ordered(cible.find(qn("w:pPr")), PPR_SEQUENCE)


def test_ecrire_une_police_efface_la_police_du_theme(
    word: WordController, note: str, workspace: Path
) -> None:
    """Sinon les deux coexistent, et c'est le theme qui gagne sans le dire."""
    _style(word, note, nom="Heading 1", type="paragraphe", police={"nom": "Georgia"})
    pkg = OoxmlPackage.open(workspace / note)
    catalogue = {s["id"]: s for s in read_styles(pkg)["styles"]}
    police = catalogue["Heading1"]["defini"]["police"]
    assert police.get("nom") == "Georgia"
    assert "police_du_theme" not in police


def test_ecrire_une_couleur_efface_la_couleur_du_theme(
    word: WordController, note: str, workspace: Path
) -> None:
    _style(word, note, nom="Heading 1", type="paragraphe", police={"couleur": "FF0000"})
    pkg = OoxmlPackage.open(workspace / note)
    catalogue = {s["id"]: s for s in read_styles(pkg)["styles"]}
    police = catalogue["Heading1"]["defini"]["police"]
    assert police["couleur"] == "#FF0000"
    assert "couleur_du_theme" not in police


def test_une_couleur_de_theme_est_refusee_a_l_ecriture(
    word: WordController, note: str
) -> None:
    """La nuance qu'Office applique n'est pas calculable ici : la deviner serait faux."""
    with pytest.raises(DocumentError, match="theme"):
        word.preview_package_edit(
            note, "style_define", {"nom": "X", "police": {"couleur": "theme:accent1"}}
        )


def test_souligne_eteint_reste_eteint(word: WordController, note: str, workspace: Path) -> None:
    """« aucun » est une chaine non vide, donc vraie : le piege classique."""
    _style(word, note, nom="SansSouligne", police={"souligne": False})
    pkg = OoxmlPackage.open(workspace / note)
    catalogue = {s["nom"]: s for s in read_styles(pkg)["styles"]}
    assert catalogue["SansSouligne"]["defini"]["police"]["souligne"] is False


def test_un_style_relu_se_reecrit_sans_lever(
    word: WordController, note: str, workspace: Path
) -> None:
    """L'invariant qui rend l'apercu honnete : lire et reecrire doivent parler pareil."""
    _style(
        word,
        note,
        nom="AllerRetour",
        police={"nom": "Arial", "taille_pt": 11, "gras": False},
        paragraphe={"alignement": "gauche", "interligne": 1.5, "espace_apres_pt": 6},
    )
    pkg = OoxmlPackage.open(workspace / note)
    defini = {s["nom"]: s for s in read_styles(pkg)["styles"]}["AllerRetour"]["defini"]
    assert isinstance(defini["paragraphe"]["interligne"], (int, float))
    _style(
        word,
        note,
        nom="AllerRetour",
        police=defini["police"],
        paragraphe={
            k: v for k, v in defini["paragraphe"].items() if k != "interligne_unite"
        },
    )


def test_modifier_un_style_existant_est_signale(word: WordController, note: str) -> None:
    _style(word, note, nom="Marque", police={"gras": True})
    preview = word.preview_package_edit(
        note, "style_define", {"nom": "Marque", "police": {"italique": True}}
    )
    assert any("existait deja" in str(v) for _, v in preview.details)


def test_un_style_de_type_different_est_refuse(word: WordController, note: str) -> None:
    """Poser un `w:pPr` sur un style de caractere ne leve rien : Word le repare."""
    with pytest.raises(DocumentError, match="caractere"):
        word.preview_package_edit(
            note,
            "style_define",
            {"nom": "Autre", "id": "Strong", "type": "paragraphe", "police": {"gras": True}},
        )


def test_un_style_de_caractere_n_herite_pas_de_proprietes_de_paragraphe(
    word: WordController, note: str, workspace: Path
) -> None:
    pkg = OoxmlPackage.open(workspace / note)
    catalogue = {s["id"]: s for s in read_styles(pkg)["styles"]}
    assert catalogue["Strong"]["type"] == "caractere"
    assert catalogue["Strong"]["effectif"]["paragraphe"] == {}


def test_l_effectif_ne_melange_pas_police_et_police_du_theme(
    word: WordController, note: str, workspace: Path
) -> None:
    pkg = OoxmlPackage.open(workspace / note)
    for style in read_styles(pkg)["styles"]:
        police = style["effectif"]["police"]
        assert not ("nom" in police and "police_du_theme" in police), style["id"]


def test_le_catalogue_distingue_defini_et_effectif(
    word: WordController, note: str
) -> None:
    # La vue liste porte un apercu ; le detail se demande par le nom.
    liste = word.styles(note)["styles"]
    assert all("apercu" in s and "defini" not in s for s in liste)

    titre = word.styles(note, nom="Heading 1")["styles"][0]
    # L'effectif contient au moins tout ce que le style declare, et remonte en
    # plus la chaine `basedOn` puis les valeurs par defaut du document.
    for cle, valeur in titre["defini"]["police"].items():
        assert titre["effectif"]["police"][cle] == valeur
    normal = word.styles(note, nom="Normal")["styles"][0]
    assert normal["defini"]["paragraphe"] != normal["effectif"]["paragraphe"], (
        "Normal ne declare pas d'espacement, mais en herite des valeurs par defaut"
    )


def test_un_style_inconnu_propose_les_noms_approchants(
    word: WordController, note: str
) -> None:
    with pytest.raises(DocumentError, match="Heading"):
        word.styles(note, nom="Head")


def test_le_catalogue_dit_combien_de_styles_il_ecarte(
    word: WordController, note: str
) -> None:
    """Un filtre silencieux ferait conclure que le style cherche n'existe pas."""
    resultat = word.styles(note)
    assert resultat["total_styles"] > resultat["styles_listes"]
    assert any("ne sont pas listes" in w for w in resultat["warnings"])


def test_les_styles_du_document_sont_marques_comme_employes(
    word: WordController, note: str
) -> None:
    employes = {s["nom"] for s in word.styles(note)["styles"] if s["employe_dans_le_corps"]}
    assert "Heading 1" in employes


# ------------------------------------------------------------- mise en page


def test_le_format_et_l_orientation_se_combinent(
    word: WordController, note: str, workspace: Path
) -> None:
    _page(word, note, format="A4", orientation="paysage")
    section = Document(str(workspace / note)).sections[0]
    assert int(section.page_width) > int(section.page_height)
    assert word.sections(note)["sections"][0]["format"] == "A4"


def test_un_format_et_des_dimensions_explicites_se_refusent(
    word: WordController, note: str
) -> None:
    """Le second l'emporterait en silence, et l'apercu montrerait deux formats."""
    with pytest.raises(DocumentError, match="contredisent"):
        word.preview_edit(
            note, "section_setup", {"format": "A4", "largeur_cm": 10, "hauteur_cm": 15}
        )


def test_la_mise_en_page_respecte_l_ordre_du_schema(
    word: WordController, note: str, workspace: Path
) -> None:
    """`w:cols` vient avant `w:titlePg` et `w:docGrid` : appondu, il sort du schema."""
    _page(word, note, colonnes=2, premiere_page_differente=True, numerotation_depart=1)
    doc = Document(str(workspace / note))
    assert is_ordered(doc.sections[0]._sectPr, SECTPR_SEQUENCE)
    assert_conform(workspace / note)


def test_changer_le_nombre_de_colonnes_ne_laisse_pas_de_largeur_residuelle(
    word: WordController, note: str, workspace: Path
) -> None:
    _page(word, note, colonnes=2)
    _page(word, note, colonnes=3)
    doc = Document(str(workspace / note))
    cols = doc.sections[0]._sectPr.find(wqn("w:cols"))
    assert cols.get(wqn("w:num")) == "3"
    assert cols.findall(wqn("w:col")) == []


def test_la_numerotation_des_pages_se_regle_par_section(
    word: WordController, note: str
) -> None:
    _page(word, note, numerotation_depart=1, numerotation_format="lowerRoman")
    numerotation = word.sections(note)["sections"][0]["numerotation_des_pages"]
    assert numerotation["depart"] == 1
    assert numerotation["format_brut"] == "lowerRoman"


def test_desactiver_la_premiere_page_distincte_nettoie_sa_reference(
    word: WordController, note: str, workspace: Path
) -> None:
    """Sinon le document declare un en-tete qu'il n'affiche jamais."""
    _page(word, note, premiere_page_differente=True)
    _entete(word, note, emplacement="en_tete_premiere_page", centre="Garde")
    _page(word, note, premiere_page_differente=False)
    sectpr = Document(str(workspace / note)).sections[0]._sectPr
    types = [n.get(wqn("w:type")) for n in sectpr.findall(wqn("w:headerReference"))]
    assert "first" not in types


def test_une_marge_negative_est_refusee_avec_sa_raison(
    word: WordController, note: str
) -> None:
    with pytest.raises(DocumentError, match="deborder"):
        word.preview_edit(note, "section_setup", {"marge_haut_cm": -1})


# ------------------------------------------------------- en-tetes et pieds


def test_un_pied_pose_de_vrais_champs(word: WordController, note: str, workspace: Path) -> None:
    """Ecrire « 1 » donnerait « 1 » sur les deux cents pages."""
    resultat = _entete(word, note, emplacement="pied", gauche="Rapport", droite="page {PAGE} / {PAGES}")
    assert set(resultat["result"]["champs"]) == {"PAGE", "NUMPAGES"}
    pied = Document(str(workspace / note)).sections[0].footer
    codes = [n.text.strip() for n in pied._element.iter(wqn("w:instrText"))]
    assert "PAGE" in codes and "NUMPAGES" in codes
    assert_conform(workspace / note)


def test_le_code_de_champ_date_ne_porte_pas_d_antislash_parasite(
    word: WordController, note: str, workspace: Path
) -> None:
    """Une chaine brute Python laisse l'antislash, et il ressort imprime."""
    _entete(word, note, emplacement="pied", centre="{DATE}")
    pied = Document(str(workspace / note)).sections[0].footer
    codes = [n.text for n in pied._element.iter(wqn("w:instrText"))]
    assert any('DATE \\@ "dd/MM/yyyy"' in c for c in codes)
    assert not any('\\"' in c for c in codes)


def test_chaque_champ_porte_une_valeur_en_cache(
    word: WordController, note: str, workspace: Path
) -> None:
    """Une visionneuse qui ne recalcule pas afficherait sinon un pied vide."""
    _entete(word, note, emplacement="pied", centre="{TITRE}")
    pied = Document(str(workspace / note)).sections[0].footer
    assert pied.paragraphs[0].text.strip() != ""


def test_les_zones_se_placent_sur_trois_taquets(
    word: WordController, note: str, workspace: Path
) -> None:
    """Une zone droite seule demande deux tabulations, pas une."""
    _entete(word, note, emplacement="pied", gauche="G", droite="D")
    texte = Document(str(workspace / note)).sections[0].footer.paragraphs[0].text
    assert texte == "G\t\tD"


def test_les_taquets_du_style_sont_effaces(
    word: WordController, note: str, workspace: Path
) -> None:
    """Ils s'ajoutent au lieu de remplacer : la zone droite s'arreterait au centre."""
    resultat = _entete(word, note, emplacement="pied", gauche="G", droite="D", style="Footer")
    assert resultat["result"]["taquets_herites_effaces"] > 0
    pied = Document(str(workspace / note)).sections[0].footer
    tabs = pied.paragraphs[0]._p.find(wqn("w:pPr")).find(wqn("w:tabs"))
    assert any(t.get(wqn("w:val")) == "clear" for t in tabs)


def test_l_en_tete_ecrit_respecte_l_ordre_du_schema(
    word: WordController, note: str, workspace: Path
) -> None:
    _entete(word, note, emplacement="en_tete", gauche="A", droite="B", style="Header")
    doc = Document(str(workspace / note))
    ppr = doc.sections[0].header.paragraphs[0]._p.find(wqn("w:pPr"))
    assert is_ordered(ppr, PPR_SEQUENCE)


def test_les_champs_sont_detectes_zone_par_zone(word: WordController, note: str) -> None:
    """Concatener les trois zones inventerait un champ a leur jointure."""
    resultat = _entete(word, note, emplacement="pied", gauche="{PAG", centre="E}")
    assert resultat["result"]["champs"] == []


def test_un_en_tete_de_pages_paires_sans_le_reglage_est_refuse(
    word: WordController, note: str
) -> None:
    """Le contenu existerait dans le fichier et serait invisible a l'ecran."""
    with pytest.raises(DocumentError, match="pages paires"):
        word.preview_edit(
            note,
            "header_footer",
            {"emplacement": "pied_pages_paires", "centre": "pair"},
        )


def test_le_reglage_des_pages_paires_debloque_l_ecriture(
    word: WordController, note: str, workspace: Path
) -> None:
    _page(word, note, pages_paires_differentes=True)
    assert Document(str(workspace / note)).settings.odd_and_even_pages_header_footer
    _entete(word, note, emplacement="pied_pages_paires", gauche="{PAGE}")
    assert_conform(workspace / note)


def test_un_en_tete_de_premiere_page_sans_le_reglage_est_refuse(
    word: WordController, note: str
) -> None:
    with pytest.raises(DocumentError, match="premiere page"):
        word.preview_edit(
            note, "header_footer", {"emplacement": "en_tete_premiere_page", "centre": "X"}
        )


def test_un_en_tete_a_logo_n_est_pas_efface_sans_le_dire(
    word: WordController, note: str, workspace: Path
) -> None:
    """Le cas d'un modele d'entreprise : le logo vit dans l'en-tete."""
    import base64

    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
        "+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    (workspace / "logo.png").write_bytes(png)
    doc = Document(str(workspace / note))
    doc.sections[0].header.paragraphs[0].add_run().add_picture(str(workspace / "logo.png"))
    doc.save(str(workspace / note))

    with pytest.raises(DocumentError, match="ecraser"):
        word.preview_edit(note, "header_footer", {"emplacement": "en_tete", "centre": "Titre"})

    resultat = _entete(word, note, emplacement="en_tete", centre="Titre", ecraser=True)
    assert resultat["result"]["contenu_supprime"]["figures"] == 1


def test_le_remplacement_de_texte_traverse_les_en_tetes(
    word: WordController, note: str, workspace: Path
) -> None:
    """C'est le geste qui permet d'editer un modele sans detruire son logo."""
    doc = Document(str(workspace / note))
    doc.sections[0].header.paragraphs[0].text = "SOCIETE X - 2025"
    doc.save(str(workspace / note))

    resultat = word.apply_edit(
        word.preview_edit(
            note, "replace_text", {"search": "2025", "replace": "2026", "match_case": True}
        )
    )
    assert resultat["result"]["occurrences"] == 1
    entete = Document(str(workspace / note)).sections[0].header
    assert "2026" in entete.paragraphs[0].text


def test_les_emplacements_lies_ne_comptent_pas_deux_fois(
    word: WordController, note: str, workspace: Path
) -> None:
    """Un emplacement herite renverrait les memes occurrences que son parent."""
    doc = Document(str(workspace / note))
    doc.sections[0].footer.paragraphs[0].text = "cible"
    doc.save(str(workspace / note))
    resultat = word.apply_edit(
        word.preview_edit(note, "replace_text", {"search": "cible", "replace": "vue"})
    )
    assert resultat["result"]["occurrences"] == 1


# ----------------------------------------------------- mise en forme directe


def test_la_mise_en_forme_directe_previent_de_son_cout(
    word: WordController, note: str
) -> None:
    preview = word.preview_edit(
        note, "format_paragraph", {"index": 1, "police": {"gras": True}}
    )
    assert any("word_style_define" in str(v) for _, v in preview.details)


def test_l_apercu_d_une_mise_en_forme_n_est_pas_vide(
    word: WordController, note: str
) -> None:
    """Aucun texte ne change : un diff vide ferait valider a l'aveugle."""
    preview = word.preview_edit(
        note, "format_paragraph", {"index": 1, "paragraphe": {"alignement": "centre"}}
    )
    assert "Alignement" in preview.body
    assert preview.body != "Aucune modification visible du texte."


def test_appliquer_un_style_nomme_est_sans_reserve(
    word: WordController, note: str, workspace: Path
) -> None:
    word.apply_edit(word.preview_edit(note, "format_paragraph", {"index": 2, "style": "Quote"}))
    assert Document(str(workspace / note)).paragraphs[2].style.name == "Quote"


def test_un_style_inconnu_oriente_vers_le_catalogue(word: WordController, note: str) -> None:
    with pytest.raises(DocumentError, match="word_styles"):
        word.preview_edit(note, "format_paragraph", {"index": 1, "style": "Inexistant"})


def test_une_mise_en_forme_vide_est_refusee(word: WordController, note: str) -> None:
    with pytest.raises(DocumentError, match="Aucune mise en forme"):
        word.preview_edit(note, "format_paragraph", {"index": 1})
