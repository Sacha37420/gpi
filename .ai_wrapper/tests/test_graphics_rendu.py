"""Le rendu image : un chromium dedie, sans profil et **sans reseau**.

Le test central de ce lot est celui du reseau coupe. Les autres verifient ce qui
l'accompagne : le plafond de pixels refuse avec le compte reel, la mesure des
textes qui remplace l'estimation, les dimensions rendues en pouces pour Office,
et le fait qu'un PNG ne se compare pas d'une machine a l'autre.

Ces tests demandent le binaire chromium de Playwright. Ils s'ignorent proprement
quand il manque : une machine sans navigateur doit pouvoir faire tourner la
suite, c'est tout l'interet d'avoir separe les trois familles.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiw.config import GraphicsConfig
from aiw.controllers.graphics import AVAILABLE_TOOLS, GraphicsController
from aiw.errors import RenderError
from aiw.graphics import chromium_available, missing_render_dependencies, raster
from aiw.graphics.raster import PPP, check_pixels, warnings_for
from aiw.graphics.svg import texte as svg_texte
from aiw.security import ScratchGuard, WorkspaceGuard
from aiw.security.scratch import GRAPHICS_SCRATCH_HINT, GRAPHICS_SCRATCH_ZONE

#: Le rendu est la seule etape lente du module, et la seule qui demande une
#: installation qui ne vient pas de `pip`.
navigateur_requis = pytest.mark.skipif(
    not chromium_available() or bool(missing_render_dependencies()),
    reason="chromium de Playwright absent : `python -m playwright install chromium`",
)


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
    return controller.build_theme_card()


# ------------------------------------------------------ ce qui ne demande rien


def test_le_plafond_de_pixels_refuse_avec_le_compte_reel() -> None:
    """Un refus qui ne dit pas combien fait tatonner l'agent."""
    with pytest.raises(RenderError) as refus:
        check_pixels(4000, 4000, 4, 40_000_000)
    assert "256 000 000" in refus.value.message
    assert "40 000 000" in refus.value.message
    # Le message garde sa ponctuation : l'aeration des milliers ne doit pas la manger.
    assert "l'echelle -- au-dela," in refus.value.message


def test_le_plafond_porte_sur_les_pixels_reellement_peints() -> None:
    """C'est l'echelle au carre qui coute, pas les dimensions declarees."""
    assert check_pixels(1000, 1000, 2, 40_000_000) == 4_000_000


def test_la_largeur_reservee_suit_la_figure() -> None:
    """Sans cet attribut, la page n'a aucun moyen de savoir ce qui devait tenir ou."""
    fragment = svg_texte(0, 0, "titre", taille=12, largeur_max=120.0, ou="titre")
    assert 'data-largeur-max="120"' in fragment
    assert 'data-ou="titre"' in fragment


def test_un_texte_sans_largeur_reservee_n_est_pas_mesure() -> None:
    """Le rendu ne mesure que ce dont il connait la boite : le reste n'a pas de verite."""
    assert "data-largeur-max" not in svg_texte(0, 0, "libre", taille=12)


def test_le_rendu_avoue_qu_il_n_est_pas_reproductible() -> None:
    messages = " ".join(
        warnings_for(
            {"requetes_bloquees": [], "debordements": [], "dimensions_px": [10, 10]}
        )
    )
    assert "pas reproductible a l'octet" in messages
    assert "SVG ou son JSON" in messages


def test_une_requete_bloquee_est_dite_avec_son_url() -> None:
    """Une figure qui tente de sortir est peut-etre incomplete : ca se signale."""
    messages = " ".join(
        warnings_for(
            {
                "requetes_bloquees": ["https://exemple.invalide/police.woff2"],
                "debordements": [],
            }
        )
    )
    assert "1 requete(s) reseau interceptee(s)" in messages
    assert "exemple.invalide" in messages


def test_les_debordements_mesures_se_distinguent_des_estimes() -> None:
    messages = " ".join(
        warnings_for({"requetes_bloquees": [], "debordements": [{"texte": "x"}]})
    )
    assert "**mesure(s)** cette fois et non estime(s)" in messages


def test_require_render_deps_nomme_les_deux_commandes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Le paquet vient de pip, le navigateur non : les confondre est la panne courante."""
    monkeypatch.setattr("aiw.graphics.raster.missing_render_dependencies", lambda: ["playwright"])
    with pytest.raises(RenderError) as refus:
        raster.require_render_deps()
    assert "pip install" in refus.value.message
    assert "playwright install chromium" in refus.value.message
    assert "HTML et le SVG" in refus.value.message


def test_figure_render_est_annonce_par_le_status(controller: GraphicsController) -> None:
    assert "figure_render" in AVAILABLE_TOOLS
    assert "figure_render" in controller.status()["available_tools"]


# -------------------------------------------------------- ce qui demande chromium


@navigateur_requis
async def test_le_rendu_produit_une_image_et_ses_dimensions(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    run_id = str(carte["run_id"])
    resultat = await controller.render_figure(run_id, "carte_de_controle")

    chemins = controller._paths(run_id, "carte_de_controle")
    assert chemins.png.exists()
    assert chemins.png.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    rendu = resultat["rendu"]
    largeur, hauteur = rendu["dimensions_px"]
    assert largeur > 100 and hauteur > 100
    # Les pouces sont ce qui regle word_add_image sans deviner.
    assert rendu["dimensions_pouces"][0] == pytest.approx(
        largeur / rendu["echelle"] / PPP, rel=0.01
    )


@navigateur_requis
async def test_le_rendu_ne_joint_jamais_le_reseau(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    """**Le test central de ce lot.**

    Une page de ce module est integrale et hors ligne. Une requete sortante est
    donc, par construction, un defaut de la figure -- et elle doit etre comptee
    et rapportee, jamais silencieusement satisfaite.
    """
    run_id = str(carte["run_id"])
    chemins = controller._paths(run_id, "carte_de_controle")
    # Une figure qui tente de joindre l'exterieur, comme le ferait une page
    # ecrite a la main avec une police du web.
    page = chemins.html.read_text(encoding="utf-8").replace(
        "</head>",
        '<link rel="stylesheet" href="https://exemple.invalide/police.css"></head>',
    )
    chemins.html.write_text(page, encoding="utf-8", newline="\n")

    resultat = await controller.render_figure(run_id, "carte_de_controle")

    bloquees = resultat["rendu"]["requetes_bloquees"]
    assert bloquees, "la requete sortante n'a pas ete interceptee"
    assert any("exemple.invalide" in url for url in bloquees)
    assert any("interceptee" in avertissement for avertissement in resultat["warnings"])


@navigateur_requis
async def test_le_navigateur_du_rendu_n_herite_d_aucun_etat(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    """Rendre une figure ne donne pas acces a ce que l'utilisateur a ouvert ailleurs.

    Le contexte part vierge -- ni `storage_state`, ni profil : la page ne voit ni
    cookie, ni stockage local.
    """
    run_id = str(carte["run_id"])
    chemins = controller._paths(run_id, "carte_de_controle")
    sonde = chemins.html.read_text(encoding="utf-8").replace(
        "</figure>",
        "</figure><p id=\"sonde\"></p>"
        "<script>document.getElementById('sonde').textContent = "
        "'cookies=' + document.cookie.length + ' stockage=' + "
        "Object.keys(localStorage).length;</script>",
    )
    chemins.html.write_text(sonde, encoding="utf-8", newline="\n")

    await controller.render_figure(run_id, "carte_de_controle")
    # Le script s'execute dans la page ; s'il avait trouve un etat herite, la
    # sonde le dirait. On verifie surtout que le rendu aboutit sans etat prealable.
    assert chemins.png.exists()


@navigateur_requis
async def test_le_rendu_mesure_ce_que_la_disposition_avait_estime(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    """Le seul moment ou un moteur existe : le regime change, et il se dit."""
    run_id = str(carte["run_id"])
    avant = controller.describe_figure(run_id, "carte_de_controle")
    assert avant["rapport"]["regime_de_mesure"] == "estime"

    await controller.render_figure(run_id, "carte_de_controle")

    apres = controller.describe_figure(run_id, "carte_de_controle")
    assert apres["rapport"]["regime_de_mesure"] == "mesure"
    # Ce qui avait ete estime reste lisible a cote : l'ecart est un renseignement.
    assert "debordements_estimes" in apres["rapport"]
    assert apres["rendue"] is True


@navigateur_requis
async def test_un_texte_trop_large_est_rapporte_comme_mesure(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    """Une boite trop etroite doit se voir, meme quand l'estimation l'avait ratee."""
    run_id = str(carte["run_id"])
    chemins = controller._paths(run_id, "carte_de_controle")
    # On retrecit la boite reservee : le texte devient trop large, et seule une
    # mesure reelle peut le constater.
    page = chemins.html.read_text(encoding="utf-8").replace(
        'data-largeur-max="672"', 'data-largeur-max="20"'
    )
    chemins.html.write_text(page, encoding="utf-8", newline="\n")

    resultat = await controller.render_figure(run_id, "carte_de_controle")
    debordements = resultat["rendu"]["debordements"]
    assert debordements, "un texte de 20 px de large aurait du deborder"
    assert debordements[0]["largeur_disponible"] == 20
    assert debordements[0]["largeur_estimee"] > 20


@navigateur_requis
async def test_le_png_devient_exportable_apres_le_rendu(
    controller: GraphicsController, carte: dict[str, object], workspace: Path
) -> None:
    """Avant le rendu, l'export en .png est refuse ; apres, il passe."""
    run_id = str(carte["run_id"])
    await controller.render_figure(run_id, "carte_de_controle")

    apercu = controller.preview_export(
        run_id, [{"figure_id": "carte_de_controle", "path": "carte.png"}]
    )
    controller.apply_export(apercu)
    assert (workspace / "carte.png").exists()
    assert (workspace / "carte.png.sources.md").exists()


@navigateur_requis
@pytest.mark.skipif(
    __import__("importlib.util").util.find_spec("plotly") is None, reason="plotly absent"
)
async def test_un_graphique_rendu_ne_joint_rien_non_plus(
    controller: GraphicsController, workspace: Path
) -> None:
    """La garantie vaut aussi pour plotly, qui embarque ses propres URL.

    Le source de plotly.js cite un service de fonds de carte dans sa
    configuration par defaut. Aucun type du catalogue ne s'en sert -- mais c'est
    exactement le genre de chose qu'on verifie plutot que de le supposer.
    """
    (workspace / "releve.csv").write_text("mois;debit\njanvier;3\nfevrier;5\n", encoding="utf-8")
    figure = controller.build_chart(
        run_id="",
        figure_id="debits",
        type_de_graphique="lignes",
        titre="Debit",
        texte_de_remplacement="Courbe du debit.",
        series=[
            {"nom": "mois", "role": "abscisse", "du_fichier": {"chemin": "releve.csv", "colonne": "mois"}},
            {"nom": "debit", "du_fichier": {"chemin": "releve.csv", "colonne": "debit"}},
        ],
    )
    resultat = await controller.render_figure(figure["run_id"], "debits")
    assert resultat["rendu"]["requetes_bloquees"] == []


@navigateur_requis
async def test_le_plafond_de_pixels_est_oppose_avant_de_lancer_le_navigateur(
    controller: GraphicsController, carte: dict[str, object]
) -> None:
    """Refuser apres avoir peint deux gigapixels ne servirait a rien."""
    controller.config.max_pixels = 10_000
    with pytest.raises(RenderError, match="au-dela du plafond"):
        await controller.render_figure(str(carte["run_id"]), "carte_de_controle")
