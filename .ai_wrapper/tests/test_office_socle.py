"""Socle OOXML : emballage, verification de coherence, registre de provenance.

Ces trois-la sont les garde-fous d'ensemble. Ils ne testent pas une
fonctionnalite mais une **propriete** que toute la famille Office doit conserver :
un document produit reste ouvrable, et aucun identifiant n'entre sans provenance.
"""

from __future__ import annotations

import base64
import zipfile
from pathlib import Path

import pytest
from docx import Document
from lxml import etree

from aiw.errors import DocumentError
from aiw.office import provenance
from aiw.office.charts import build_chart_package, validate
from aiw.office.ns import qn
from aiw.office.package import OoxmlPackage, Relationship, _relative
from aiw.office.verify import assert_conform, verify_file, verify_package

_MINI_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
    "+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


@pytest.fixture
def docx_path(tmp_path: Path) -> Path:
    image = tmp_path / "pixel.png"
    image.write_bytes(_MINI_PNG)
    doc = Document()
    doc.add_heading("Titre", 1)
    doc.add_paragraph("Un paragraphe.")
    doc.add_picture(str(image))
    doc.sections[0].header.paragraphs[0].text = "En-tete"
    target = tmp_path / "source.docx"
    doc.save(str(target))
    return target


# ------------------------------------------------------------------ emballage


def test_aller_retour_ne_perd_aucune_partie(docx_path: Path, tmp_path: Path) -> None:
    pkg = OoxmlPackage.open(docx_path)
    copie = tmp_path / "copie.docx"
    pkg.save(copie)
    relu = OoxmlPackage.open(copie)
    assert set(relu.parts) == set(pkg.parts)
    Document(str(copie))


def test_partie_principale_vient_de_la_relation_du_paquet(docx_path: Path) -> None:
    assert OoxmlPackage.open(docx_path).main_partname() == "word/document.xml"


def test_type_de_contenu_distingue_default_et_override(docx_path: Path) -> None:
    pkg = OoxmlPackage.open(docx_path)
    kind, mime = pkg.content_type_kind("word/media/image1.png")
    assert (kind, mime) == ("default", "image/png")
    kind, mime = pkg.content_type_kind("word/document.xml")
    assert kind == "override"
    assert mime.endswith("document.main+xml")


def test_copie_de_graphe_emmene_les_parties_liees(docx_path: Path, tmp_path: Path) -> None:
    """Un graphique tient dans quatre parties : la copie doit les emmener toutes."""
    source, chart_part, _ = build_chart_package(
        kind="histogramme",
        categories=["a", "b"],
        series=[{"nom": "s", "valeurs": [1, 2]}],
        width_emu=914400,
        height_emu=914400,
    )
    cible = OoxmlPackage.open(docx_path)
    copie = cible.copy_part_graph(source, chart_part, root="word")

    assert copie.startswith("word/charts/")
    assert cible.content_type(copie).endswith("chart+xml")
    # Le classeur embarque a suivi, et son type de contenu avec lui.
    classeurs = [p for p in cible.partnames() if p.endswith(".xlsx")]
    assert classeurs, "le classeur des donnees du graphique n'a pas ete copie"
    assert cible.content_type(classeurs[0]).endswith("spreadsheetml.sheet")
    # Les relations de la copie visent les copies, pas les parties d'origine.
    for rel in cible.rels(copie).values():
        if not rel.external and rel.partname:
            assert cible.has(rel.partname)


def test_copie_ne_reutilise_pas_un_nom_de_partie(docx_path: Path) -> None:
    pkg = OoxmlPackage.open(docx_path)
    autre = OoxmlPackage.open(docx_path)
    premier = pkg.copy_part_graph(autre, "word/media/image1.png", root="word")
    second = pkg.copy_part_graph(autre, "word/media/image1.png", root="word")
    assert premier != "word/media/image1.png"
    assert premier != second


def test_cible_relative_est_ecrite_depuis_le_dossier_de_la_source() -> None:
    assert _relative("word/media/image1.png", "word") == "media/image1.png"
    assert _relative("word/media/image1.png", "word/charts") == "../media/image1.png"
    assert _relative("word/document.xml", "") == "word/document.xml"


def test_identifiant_de_relation_ne_recycle_pas(docx_path: Path) -> None:
    pkg = OoxmlPackage.open(docx_path)
    main = pkg.main_partname()
    existants = set(pkg.rels(main))
    nouveau = pkg.add_rel(main, "http://exemple/rel", "word/media/image1.png")
    assert nouveau not in existants


def test_archive_non_office_est_refusee_avec_une_explication(tmp_path: Path) -> None:
    faux = tmp_path / "faux.docx"
    with zipfile.ZipFile(faux, "w") as archive:
        archive.writestr("lisezmoi.txt", "pas un document")
    with pytest.raises(DocumentError, match="Content_Types"):
        OoxmlPackage.open(faux)


def test_fichier_binaire_ancien_format_est_refuse(tmp_path: Path) -> None:
    faux = tmp_path / "ancien.docx"
    faux.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 64)
    with pytest.raises(DocumentError, match="ancien format binaire"):
        OoxmlPackage.open(faux)


# ---------------------------------------------------- verification de coherence


def test_document_sain_est_conforme(docx_path: Path) -> None:
    rapport = verify_file(docx_path)
    assert rapport["conforme"], rapport["erreurs"]
    assert_conform(docx_path)


def test_relation_pendante_est_detectee(docx_path: Path, tmp_path: Path) -> None:
    """Le defaut le plus courant apres une transplantation ratee."""
    pkg = OoxmlPackage.open(docx_path)
    main = pkg.main_partname()
    root = pkg.xml(main)
    for node in root.iter():
        if node.get(qn("r:embed")):
            node.set(qn("r:embed"), "rId9999")
            break
    pkg.set_xml(main, root)
    casse = tmp_path / "casse.docx"
    pkg.save(casse)

    codes = [i["code"] for i in verify_file(casse)["erreurs"]]
    assert "relation_pendante" in codes


def test_partie_absente_est_detectee(docx_path: Path, tmp_path: Path) -> None:
    pkg = OoxmlPackage.open(docx_path)
    pkg.parts.pop("word/media/image1.png")
    casse = tmp_path / "sans-media.docx"
    pkg.save(casse)
    codes = [i["code"] for i in verify_file(casse)["erreurs"]]
    assert "partie_absente" in codes


def test_sectpr_mal_place_est_detecte(docx_path: Path, tmp_path: Path) -> None:
    """Word ne signale pas ce desordre : il perd la mise en page, en silence."""
    pkg = OoxmlPackage.open(docx_path)
    main = pkg.main_partname()
    root = pkg.xml(main)
    body = root.find(qn("w:body"))
    sect = body.find(qn("w:sectPr"))
    body.remove(sect)
    body.insert(0, sect)
    pkg.set_xml(main, root)
    casse = tmp_path / "sectpr.docx"
    pkg.save(casse)
    codes = [i["code"] for i in verify_file(casse)["erreurs"]]
    assert "sectpr_mal_place" in codes


def test_identifiant_de_dessin_duplique_est_detecte(docx_path: Path, tmp_path: Path) -> None:
    pkg = OoxmlPackage.open(docx_path)
    main = pkg.main_partname()
    root = pkg.xml(main)
    drawings = list(root.iter(qn("w:drawing")))
    assert drawings, "le document d'essai doit contenir un dessin"
    parent = drawings[0].getparent()
    parent.append(etree.fromstring(etree.tostring(drawings[0])))
    pkg.set_xml(main, root)
    casse = tmp_path / "double.docx"
    pkg.save(casse)
    codes = [i["code"] for i in verify_file(casse)["erreurs"]]
    assert "identifiant_de_dessin_duplique" in codes


def test_media_non_affiche_est_une_reserve_pas_une_erreur(docx_path: Path) -> None:
    """Un media porte mais jamais affiche alourdit le fichier sans le casser."""
    pkg = OoxmlPackage.open(docx_path)
    main = pkg.main_partname()
    pkg.add_rel(
        main,
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image",
        "word/media/image1.png",
    )
    issues = verify_package(pkg)
    assert any(i.code == "figure_orpheline" and i.severity == "reserve" for i in issues)
    assert not [i for i in issues if i.severity == "erreur"]


# ---------------------------------------------------------------- provenance


def test_aucun_identifiant_ooxml_sans_provenance() -> None:
    """Le garde-fou central : rien ne s'ecrit qui n'ait ete lu quelque part.

    Un URI d'extension ou un GUID invente ne provoque aucune erreur -- Office
    ouvre le document en supprimant l'element concerne. Ce test est donc le seul
    endroit ou la faute devient visible.
    """
    racine = Path(__file__).resolve().parents[1] / "src" / "aiw"
    manquants = provenance.undeclared(provenance.scanned_paths(racine))
    assert not manquants, (
        "Identifiants employes sans provenance declaree :\n  "
        + "\n  ".join(f"{ou} -> {ident}" for ident, ou in manquants)
        + "\nDeclare-les dans aiw/office/provenance.py en nommant ou tu les as lus, "
        "ou retire-les."
    )


def test_le_registre_ne_contient_que_des_provenances_verifiables() -> None:
    for identifier, entry in provenance.REGISTRY.items():
        assert entry.nature == "lu", f"{identifier} n'est pas declare comme lu"
        assert entry.origine.strip(), f"{identifier} n'a pas d'origine"
        assert entry.usage.strip(), f"{identifier} n'a pas d'usage declare"


def test_les_prefixes_normalises_ne_couvrent_pas_les_extensions_microsoft() -> None:
    """Sinon la regle de prefixe laisserait passer n'importe quelle extension."""
    assert not provenance.is_normalized("http://schemas.microsoft.com/office/inconnu")
    assert provenance.is_normalized(
        "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    )


def test_ce_qui_n_est_pas_implemente_est_documente_avec_sa_raison() -> None:
    for sujet, raison in provenance.NOT_IMPLEMENTED.items():
        assert len(raison) > 80, f"{sujet} : la raison donnee est trop courte pour servir"


# -------------------------------------------------------------------- graphiques


def test_serie_plus_courte_que_les_categories_est_refusee() -> None:
    """Office completerait par du vide, sans le dire : le refus est ici."""
    with pytest.raises(DocumentError, match="1 valeur"):
        validate("histogramme", ["a", "b"], [{"nom": "s", "valeurs": [1]}])


def test_valeur_non_numerique_est_refusee() -> None:
    with pytest.raises(DocumentError, match="non numerique"):
        validate("lignes", ["a"], [{"nom": "s", "valeurs": ["beaucoup"]}])


def test_secteurs_signale_les_series_ignorees() -> None:
    reserves = validate(
        "secteurs",
        ["a", "b"],
        [{"nom": "s1", "valeurs": [1, 2]}, {"nom": "s2", "valeurs": [3, 4]}],
    )
    assert any("une serie" in r for r in reserves)


def test_nuage_refuse_des_abscisses_textuelles() -> None:
    with pytest.raises(DocumentError, match="abscisses numeriques"):
        validate("nuage", ["janvier"], [{"nom": "s", "valeurs": [1]}])


def test_valeurs_manquantes_sont_signalees() -> None:
    reserves = validate("lignes", ["a", "b"], [{"nom": "s", "valeurs": [1, None]}])
    assert any("manquante" in r for r in reserves)


def test_type_de_graphique_inconnu_liste_les_valeurs_possibles() -> None:
    with pytest.raises(DocumentError, match="histogramme"):
        validate("camembert", ["a"], [{"nom": "s", "valeurs": [1]}])


def test_relationship_dataclass_distingue_interne_et_externe() -> None:
    interne = Relationship(id="rId1", reltype="t", target="media/a.png", partname="word/media/a.png")
    externe = Relationship(id="rId2", reltype="t", target="https://exemple", mode="External")
    assert not interne.external
    assert externe.external
