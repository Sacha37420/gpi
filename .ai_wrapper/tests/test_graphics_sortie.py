"""La page, le SVG, la lignee et la sortie : ce qui porte les trois familles.

Ce que ces tests garantissent, et qui ne doit jamais regresser :

* une figure **porte sa provenance dans son propre dessin**, et pas seulement
  dans un manifeste a cote -- un PNG pose dans un diaporama perd le second ;
* un texte venu de l'agent est **echappe**, toujours, y compris dans un attribut ;
* la disposition **estime** les largeurs et le dit ; elle ne pretend jamais
  mesurer sans moteur de rendu ;
* deux appels identiques rendent le **meme octet** ;
* l'export ouvre **une seule fenetre** pour toutes ses sorties, refuse ce qui
  echouerait apres validation, ecrit ses deux manifestes, et **ne purge pas**
  l'execution ;
* la page s'ouvre **sans reseau** : aucune ressource externe.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from aiw.config import GraphicsConfig
from aiw.controllers.graphics import GraphicsController
from aiw.errors import FigureError, PathOutsideWorkspace
from aiw.graphics import card, store
from aiw.graphics.export import manifest_markdown, sidecars
from aiw.graphics.lineage import (
    SOURCE_FICHIER,
    SOURCE_LITTERALE,
    Lineage,
    check_exportable,
    literal_summary,
    sources_block,
)
from aiw.graphics.page import page as build_page
from aiw.graphics.svg import Toile, couper, echapper, largeur_texte
from aiw.graphics.svg import document as svg_document
from aiw.graphics.svg import texte as svg_texte
from aiw.graphics.theme import CLAIR, SOMBRE, bloc_style, couleur_serie
from aiw.graphics.theme import resolve as resolve_theme
from aiw.palettes import OKABE_ITO
from aiw.security import ScratchGuard, WorkspaceGuard
from aiw.security.scratch import GRAPHICS_SCRATCH_HINT, GRAPHICS_SCRATCH_ZONE

# ------------------------------------------------------------------- fixtures


@pytest.fixture
def figures(tmp_path: Path, workspace: Path) -> ScratchGuard:
    return ScratchGuard(
        tmp_path / "etat-aiw" / "graphics",
        workspace,
        zone=GRAPHICS_SCRATCH_ZONE,
        hint=GRAPHICS_SCRATCH_HINT,
    )


@pytest.fixture
def controller(figures: ScratchGuard, guard: WorkspaceGuard) -> GraphicsController:
    return GraphicsController(GraphicsConfig(), guard, figures)


@pytest.fixture
def carte(controller: GraphicsController) -> dict[str, object]:
    """Une figure reelle dans le temporaire, produite par la chaine complete."""
    return controller.build_theme_card()


# ---------------------------------------------------------------------- theme


def test_auto_suit_le_lecteur_mais_pas_dans_une_image() -> None:
    """Un PNG est fige : `prefers-color-scheme` n'a plus de sens une fois capture."""
    palette, suit = resolve_theme("auto")
    assert palette is CLAIR and suit is True

    palette, suit = resolve_theme("auto", pour_image=True)
    assert palette is CLAIR and suit is False


def test_un_theme_demande_n_est_pas_retourne_sous_le_nez_du_lecteur() -> None:
    """Un choix explicite de l'utilisateur ne se reprend pas par media query."""
    palette, suit = resolve_theme("sombre")
    assert palette is SOMBRE and suit is False
    assert "prefers-color-scheme" not in bloc_style(palette, suit)


def test_le_mode_auto_emet_les_deux_jeux_de_jetons() -> None:
    style = bloc_style(*resolve_theme("auto"))
    assert "prefers-color-scheme: dark" in style
    assert CLAIR.texte in style and SOMBRE.texte in style


def test_theme_inconnu_refuse() -> None:
    with pytest.raises(ValueError, match="theme inconnu"):
        resolve_theme("neon")


def test_les_series_gardent_la_couleur_du_reste_du_depot() -> None:
    """Une serie qui change de couleur entre deux figures se lit comme deux series."""
    assert [couleur_serie(i) for i in range(len(OKABE_ITO))] == list(OKABE_ITO)
    assert couleur_serie(len(OKABE_ITO)) == OKABE_ITO[0]


# ------------------------------------------------------------------------ SVG


@pytest.mark.parametrize(
    ("brut", "attendu"),
    [
        ("a & b", "a &amp; b"),
        ("<script>", "&lt;script&gt;"),
        ('gui"llemets', "gui&quot;llemets"),
        ("l'apostrophe", "l&apos;apostrophe"),
    ],
)
def test_tout_texte_est_echappe(brut: str, attendu: str) -> None:
    """Un libelle contenant `&` produirait sinon un document repare en silence."""
    assert echapper(brut) == attendu


def test_un_libelle_hostile_n_ouvre_aucune_balise() -> None:
    """Le libelle reste du texte : aucune balise, aucun attribut vivant.

    Le mot `onload` subsiste dans le document, et c'est normal -- il y est comme
    contenu affiche, pas comme attribut. Ce qui compte est qu'aucun `<` du
    libelle n'ait survecu : sans balise ouvrante, il n'y a rien a quoi accrocher
    un gestionnaire.
    """
    fragment = svg_texte(0, 0, '<tspan onload="x">boum</tspan>', taille=12)
    interieur = fragment.split(">", 1)[1]
    assert "<" not in interieur.replace("</text>", "")
    assert "&lt;tspan" in fragment


def test_la_largeur_est_estimee_et_surestimee() -> None:
    """Une boite trop large laisse un blanc, une boite trop etroite fait deborder.

    Seule la seconde erreur se voit : la metrique surestime donc, toujours.
    """
    assert largeur_texte("MMMM", 10) > largeur_texte("iiii", 10) * 2
    # Une chaine vide n'a pas de largeur ; une chaine quelconque en a une.
    assert largeur_texte("", 10) == 0
    assert largeur_texte("aaaaaaaaaa", 10) > 10 * 10 * 0.5


def test_les_caracteres_inconnus_ont_une_chasse_large() -> None:
    """Accentues et symboles : mieux vaut trop large que du texte qui deborde."""
    assert largeur_texte("éàü", 10) > 0


def test_couper_ne_tranche_jamais_un_mot() -> None:
    """Une cesure au milieu d'un identifiant technique le rend meconnaissable."""
    lignes = couper("identifiant_tres_long_insecable", 20, 12)
    assert lignes == ["identifiant_tres_long_insecable"]


def test_couper_fusionne_plutot_que_d_amputer() -> None:
    """Un libelle ampute se lit comme un libelle complet : c'est pire que trop long."""
    texte = " ".join(f"mot{i}" for i in range(40))
    lignes = couper(texte, 60, 12, lignes_max=3)
    assert len(lignes) == 3
    assert "mot39" in lignes[-1]


def test_le_debordement_est_note_sans_etre_corrige(toile_courte: Toile) -> None:
    toile_courte.verifier_largeur("titre", "un titre beaucoup trop long pour la boite", 20, 40)
    assert len(toile_courte.debordements) == 1
    assert toile_courte.debordements[0].to_dict()["largeur_disponible"] == 40


@pytest.fixture
def toile_courte() -> Toile:
    return Toile(largeur=200, hauteur=100)


def test_le_document_porte_son_accessibilite_et_ses_sources(toile_courte: Toile) -> None:
    """Trois choses non optionnelles : le titre, la description, le bloc sources."""
    document = svg_document(
        toile_courte,
        titre="Titre",
        texte_de_remplacement="Ce que la figure montre.",
        palette=CLAIR,
        suit_le_lecteur=False,
        sources=["Source : donnees.csv"],
    )
    assert "<title>Titre</title>" in document
    assert "<desc>Ce que la figure montre.</desc>" in document
    assert 'role="img"' in document
    assert "Source : donnees.csv" in document
    # Le bloc sources agrandit le document : il n'est pas pose par-dessus le dessin.
    hauteur = float(re.search(r'height="([\d.]+)"', document).group(1))
    assert hauteur > toile_courte.hauteur


def test_les_nombres_sont_arrondis_pour_rester_reproductibles(toile_courte: Toile) -> None:
    """Deux executions identiques doivent rendre le meme octet, jusqu'au dernier chiffre."""
    toile_courte.ajouter(svg_texte(1 / 3, 2 / 3, "x", taille=12))
    document = "".join(toile_courte.elements)
    assert "0.333" in document
    assert "0.3333" not in document


# --------------------------------------------------------------------- lignee


def test_le_bloc_sources_n_est_jamais_vide() -> None:
    """Une figure sans source le dit : c'est plus honnete que le silence."""
    lignes = sources_block(Lineage())
    assert lignes and "redige par l'agent" in lignes[0]


def test_les_valeurs_saisies_sont_comptees_et_dites() -> None:
    lignee = Lineage()
    lignee.add_source(SOURCE_LITTERALE, "series fournies par l'utilisateur")
    lignee.add_literal("serie 'debit'", [1, 2, 3], origine="utilisateur")
    assert "3 valeurs" not in " ".join(sources_block(lignee))
    assert "1 valeur(s) saisie(s)" in " ".join(sources_block(lignee))
    resume = literal_summary(lignee)
    assert resume["count"] == 1
    assert "origine : utilisateur" in resume["entries"][0]


def test_une_longue_serie_est_abregee_sans_mentir_sur_sa_taille() -> None:
    lignee = Lineage()
    lignee.add_literal("serie", list(range(200)), origine="utilisateur")
    entree = literal_summary(lignee)["entries"][0]
    assert "200 valeurs" in entree


def test_une_figure_sans_lignee_n_est_pas_exportable() -> None:
    """Une figure arrivee la sans lignee signale un chemin qui a contourne les fabriques."""
    with pytest.raises(FigureError, match="aucune lignee"):
        check_exportable(Lineage(), "orpheline")


# ----------------------------------------------------------------------- page


def test_la_page_ne_joint_aucune_ressource_externe() -> None:
    """Elle doit s'ouvrir dans six mois, hors ligne, et rendre la meme chose."""
    lignee = Lineage()
    lignee.add_source(SOURCE_FICHIER, "donnees.csv", detail="colonne debit")
    html = build_page(
        titre="Titre",
        sous_titre="sous-titre",
        corps="<svg></svg>",
        texte_de_remplacement="alt",
        palette=CLAIR,
        suit_le_lecteur=True,
        lineage=lignee,
    )
    assert "http://" not in html
    assert "https://" not in html
    assert "//fonts." not in html
    assert "<script" not in html


def test_la_page_porte_le_bloc_sources_comme_la_figure() -> None:
    """Les deux ne font pas doublon : la page se lit en ligne, l'image voyage."""
    lignee = Lineage()
    lignee.add_source(SOURCE_FICHIER, "donnees.csv")
    html = build_page(
        titre="T",
        sous_titre="",
        corps="<svg></svg>",
        texte_de_remplacement="alt",
        palette=CLAIR,
        suit_le_lecteur=False,
        lineage=lignee,
    )
    assert "donnees.csv" in html
    assert "<strong>Sources</strong>" in html


def test_le_titre_de_page_est_echappe() -> None:
    html = build_page(
        titre="<script>alert(1)</script>",
        sous_titre="",
        corps="",
        texte_de_remplacement="alt",
        palette=CLAIR,
        suit_le_lecteur=False,
        lineage=Lineage(),
    )
    assert "<script>alert" not in html


# ------------------------------------------------------------- ecriture figure


def test_la_carte_de_controle_traverse_toute_la_chaine(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    """Fin du lot : theme, SVG, page et ecriture tiennent ensemble."""
    run_id = str(carte["run_id"])
    chemins = controller._paths(run_id, "carte_de_controle")
    assert chemins.svg.exists() and chemins.html.exists() and chemins.meta.exists()
    assert "<svg" in chemins.svg.read_text(encoding="utf-8")
    assert carte["famille"] == "controle"
    assert carte["rendue"] is False


def test_la_carte_previent_qu_elle_ne_represente_rien(carte: dict[str, object]) -> None:
    """Une figure de controle posee dans un document serait un faux resultat."""
    assert any("aucune donnee" in a for a in carte["warnings"])  # type: ignore[union-attr]


def test_deux_ecritures_identiques_rendent_le_meme_octet(
    controller: GraphicsController,
) -> None:
    """La reference d'une figure est son SVG, et il doit se comparer."""
    premier = controller.build_theme_card(figure_id="a")
    second = controller.build_theme_card(run_id=str(premier["run_id"]), figure_id="b")
    run_id = str(premier["run_id"])
    svg_a = controller._paths(run_id, "a").svg.read_bytes()
    svg_b = controller._paths(run_id, "b").svg.read_bytes()
    assert svg_a == svg_b
    assert second["figure_id"] == "b"


def test_l_inventaire_et_la_description_disent_la_meme_chose(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    run_id = str(carte["run_id"])
    liste = controller.list_figures(run_id)
    assert liste["figure_count"] == 1
    detail = controller.describe_figure(run_id, "carte_de_controle")
    assert detail["figure_id"] == liste["figures"][0]["figure_id"]
    assert detail["literals"]["count"] == 0
    assert detail["lineage"]["sources"]


def test_une_figure_inconnue_est_refusee_en_nommant_l_inventaire(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    with pytest.raises(FigureError, match="figure_list"):
        controller.describe_figure(str(carte["run_id"]), "inexistante")


def test_l_identifiant_de_figure_est_normalise(controller: GraphicsController) -> None:
    """Le nom d'origine n'a pas a devenir un nom de fichier."""
    assert store.normalize_figure_id("Débit (m3/h) — 2026") == "debit_m3_h_2026"


# ------------------------------------------------------------------- export


def test_l_export_ecrit_le_fichier_et_ses_deux_manifestes(
    controller: GraphicsController, carte: dict[str, object], workspace: Path
) -> None:
    apercu = controller.preview_export(
        str(carte["run_id"]), [{"figure_id": "carte_de_controle", "path": "sorties/carte.svg"}]
    )
    resultat = controller.apply_export(apercu)

    cible = workspace / "sorties" / "carte.svg"
    assert cible.exists()
    for chemin in sidecars(cible).values():
        assert chemin.exists()
    assert resultat["files"][0]["path"].endswith("carte.svg")
    assert len(resultat["files"][0]["manifeste"]) == 2


def test_le_manifeste_dit_quand_tout_est_redige(
    controller: GraphicsController, carte: dict[str, object], workspace: Path
) -> None:
    """Un logigramme entierement redige le dit noir sur blanc : c'est plus honnete."""
    apercu = controller.preview_export(
        str(carte["run_id"]), [{"figure_id": "carte_de_controle", "path": "carte.svg"}]
    )
    controller.apply_export(apercu)
    manifeste = (workspace / "carte.svg.sources.md").read_text(encoding="utf-8")
    assert "redige par l'agent" in manifeste
    assert "Aucune." in manifeste


def test_les_manifestes_de_deux_formats_ne_s_ecrasent_pas(
    controller: GraphicsController, carte: dict[str, object], workspace: Path
) -> None:
    """`carte.sources.md` pour les deux effacerait le premier sans le dire."""
    noms = {chemin.name for chemin in sidecars(Path("carte.svg")).values()}
    noms |= {chemin.name for chemin in sidecars(Path("carte.html")).values()}
    assert len(noms) == 4


def test_quatre_fichiers_une_seule_fenetre(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    """Quatre fenetres successives se valident sans etre lues."""
    run_id = str(carte["run_id"])
    controller.build_theme_card(run_id=run_id, figure_id="b")
    apercu = controller.preview_export(
        run_id,
        [
            {"figure_id": "carte_de_controle", "path": "a.svg"},
            {"figure_id": "carte_de_controle", "path": "a.html"},
            {"figure_id": "b", "path": "b.svg"},
            {"figure_id": "b", "path": "b.json"},
        ],
    )
    # Un seul apercu, donc une seule fenetre, et il porte les quatre fichiers.
    assert len(apercu.payload["outputs"]) == 4
    assert apercu.details[1] == ("Fichiers", "4")


def test_la_fenetre_affiche_la_reserve_de_chaque_format(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    """Un format qui n'avoue pas sa perte la fait decouvrir apres coup."""
    apercu = controller.preview_export(
        str(carte["run_id"]), [{"figure_id": "carte_de_controle", "path": "carte.svg"}]
    )
    texte = " ".join(valeur for _, valeur in apercu.details)
    assert "REFUSENT le SVG" in texte


def test_la_fenetre_annonce_que_le_temporaire_survit(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    """Divergence assumee avec la cartographie : elle se dit avant, pas apres."""
    apercu = controller.preview_export(
        str(carte["run_id"]), [{"figure_id": "carte_de_controle", "path": "carte.svg"}]
    )
    texte = " ".join(valeur for _, valeur in apercu.details)
    assert "conserve" in texte


def test_l_export_ne_purge_pas_l_execution(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    run_id = str(carte["run_id"])
    apercu = controller.preview_export(
        run_id, [{"figure_id": "carte_de_controle", "path": "carte.svg"}]
    )
    resultat = controller.apply_export(apercu)
    assert resultat["scratch"]["purge"] is False
    assert controller.list_figures(run_id)["figure_count"] == 1


def test_un_png_sans_rendu_est_refuse_avant_la_fenetre(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    """Refuser apres validation ferait approuver une ecriture qui echoue."""
    with pytest.raises(FigureError, match="figure_render"):
        controller.preview_export(
            str(carte["run_id"]), [{"figure_id": "carte_de_controle", "path": "carte.png"}]
        )


def test_un_format_hors_catalogue_est_refuse(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    with pytest.raises(FigureError, match="Format de sortie"):
        controller.preview_export(
            str(carte["run_id"]), [{"figure_id": "carte_de_controle", "path": "carte.webp"}]
        )


def test_une_sortie_sans_figure_est_refusee_en_la_nommant(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    with pytest.raises(FigureError, match="sortie 2"):
        controller.preview_export(
            str(carte["run_id"]),
            [
                {"figure_id": "carte_de_controle", "path": "a.svg"},
                {"path": "b.svg"},
            ],
        )


def test_une_sortie_hors_du_dossier_autorise_est_refusee(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    with pytest.raises(PathOutsideWorkspace):
        controller.preview_export(
            str(carte["run_id"]),
            [{"figure_id": "carte_de_controle", "path": "../ailleurs.svg"}],
        )


def test_un_fichier_modifie_entre_apercu_et_application_annule_l_ecriture(
    controller: GraphicsController, carte: dict[str, object], workspace: Path
) -> None:
    """L'utilisateur a valide un apercu ; il n'a pas valide ce qui l'a remplace."""
    cible = workspace / "carte.svg"
    cible.write_text("ancien", encoding="utf-8")
    apercu = controller.preview_export(
        str(carte["run_id"]), [{"figure_id": "carte_de_controle", "path": "carte.svg"}]
    )
    cible.write_text("modifie entre temps", encoding="utf-8")
    with pytest.raises(FigureError, match="a change depuis l'apercu"):
        controller.apply_export(apercu)
    assert cible.read_text(encoding="utf-8") == "modifie entre temps"


def test_le_fichier_existant_est_sauvegarde(
    controller: GraphicsController, carte: dict[str, object], workspace: Path
) -> None:
    cible = workspace / "carte.svg"
    cible.write_text("ancien", encoding="utf-8")
    apercu = controller.preview_export(
        str(carte["run_id"]), [{"figure_id": "carte_de_controle", "path": "carte.svg"}]
    )
    resultat = controller.apply_export(apercu)
    assert resultat["files"][0]["backup"]


def test_le_manifeste_json_est_relisible(
    controller: GraphicsController, carte: dict[str, object], workspace: Path
) -> None:
    apercu = controller.preview_export(
        str(carte["run_id"]), [{"figure_id": "carte_de_controle", "path": "carte.svg"}]
    )
    controller.apply_export(apercu)
    charge = json.loads((workspace / "carte.svg.sources.json").read_text(encoding="utf-8"))
    assert charge["figure_id"] == "carte_de_controle"
    assert charge["lineage"]["sources"]
    assert charge["texte_de_remplacement"]


def test_le_manifeste_markdown_liste_les_etapes() -> None:
    lignee = Lineage()
    lignee.add_source(SOURCE_FICHIER, "donnees.csv")
    lignee.add_step("figure_chart", parametres={"type": "lignes"})
    rendu = manifest_markdown({"figure_id": "f", "titre": "T"}, lignee, "sorties/f.png")
    assert "`figure_chart`" in rendu
    assert "type = lignes" in rendu
    assert "pas desactivable" in rendu


# ------------------------------------------------------------- carte de controle


def test_la_carte_n_est_pas_un_outil_mcp() -> None:
    """Elle ne represente aucune donnee : l'exposer inviterait a la poser quelque part.

    Elle sert a eprouver la chaine -- theme, SVG, page, ecriture, export -- avant
    qu'une famille de figures soit livree, et a rien d'autre.
    """
    outils = (Path(card.__file__).parent.parent / "tools" / "graphics_tools.py").read_text(
        encoding="utf-8"
    )
    assert "build_theme_card" not in outils
    assert "carte_de_controle" not in outils


def test_la_carte_signale_ses_debordements_comme_estimes() -> None:
    """Sans moteur de rendu, la disposition estime -- et elle le dit."""
    _, rapport, _, _ = card.build("Titre", theme="clair")
    assert rapport["regime_de_mesure"] == "estime"
    assert isinstance(rapport["debordements"], list)
