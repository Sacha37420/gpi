"""Les graphiques de donnees : d'ou viennent les nombres, et ce que les axes disent.

Ce que ces tests garantissent, et qui ne doit jamais regresser :

* une serie entre par un **fichier designe** ou **declaree saisie**, jamais
  autrement -- un litteral sans `origine` est refuse ;
* un nom de colonne inconnu est refuse **en listant les vrais** ;
* un trou reste un trou : ni zero, ni interpolation, et il est compte ;
* aucun echantillonnage : au-dela du plafond, refus **avec le compte reel** ;
* une base d'axe tronquee sur des barres est refusee sans mention expresse, et
  la mention s'inscrit sur la figure ;
* une echelle logarithmique sur des valeurs nulles est refusee en les nommant ;
* le module **ne calcule rien** -- verifie au socle, rappele ici par l'absence de
  tout parametre d'ajustement.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from aiw.config import GraphicsConfig
from aiw.controllers.graphics import AVAILABLE_FAMILIES, GraphicsController
from aiw.errors import FigureError, SeriesError
from aiw.graphics import charts, data
from aiw.security import ScratchGuard, WorkspaceGuard
from aiw.security.scratch import GRAPHICS_SCRATCH_HINT, GRAPHICS_SCRATCH_ZONE

#: Seuls les graphiques dependent de plotly ; les deux autres familles sont
#: dessinees par la passerelle et tournent sans lui.
plotly_requis = pytest.mark.skipif(
    importlib.util.find_spec("plotly") is None,
    reason='plotly absent : pip install -e ".[graphics]"',
)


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
def releve(workspace: Path) -> Path:
    """Un CSV a la francaise : point-virgule, virgule decimale, trous delibere s."""
    chemin = workspace / "releve.csv"
    chemin.write_text(
        "mois;temperature;debit;commentaire\n"
        "janvier;3,4;120;RAS\n"
        "fevrier;4,1;;capteur hors service\n"
        "mars;8,9;145;RAS\n"
        "avril;n/a;160;sonde deposee\n"
        "mai;15,2;172;RAS\n",
        encoding="utf-8",
    )
    return chemin


def _serie(colonne: str, role: str = "valeur") -> dict[str, object]:
    return {
        "nom": colonne,
        "role": role,
        "du_fichier": {"chemin": "releve.csv", "colonne": colonne},
    }


# -------------------------------------------------------------------- lecture


def test_les_colonnes_sont_rendues_sans_leurs_valeurs(
    controller: GraphicsController, releve: Path
) -> None:
    """Un outil qui recracherait les valeurs inviterait a les recopier en litteraux."""
    resultat = controller.describe_data("releve.csv")
    assert resultat["lignes"] == 5
    noms = [colonne["nom"] for colonne in resultat["colonnes"]]
    assert noms == ["mois", "temperature", "debit", "commentaire"]

    rendu = str(resultat)
    for valeur in ("3,4", "120", "capteur hors service", "15,2"):
        assert valeur not in rendu, f"la valeur {valeur!r} ne doit pas etre rendue"


def test_la_nature_et_les_manquantes_sont_comptees(
    controller: GraphicsController, releve: Path
) -> None:
    par_nom = {c["nom"]: c for c in controller.describe_data("releve.csv")["colonnes"]}
    assert par_nom["temperature"]["nature"] == "numerique"
    assert par_nom["commentaire"]["nature"] == "texte"
    # `n/a` et la cellule vide comptent comme absences, pas comme texte.
    assert par_nom["temperature"]["manquantes"] == 1
    assert par_nom["debit"]["manquantes"] == 1


def test_le_separateur_et_l_encodage_sont_dits(
    controller: GraphicsController, releve: Path
) -> None:
    """Devines et tus, ils transformeraient une lecture fausse en lecture credible."""
    lecture = controller.describe_data("releve.csv")["lecture"]
    assert lecture["separateur"] == ";"
    assert lecture["encodage"] == "utf-8-sig"


def test_un_fichier_windows_est_lu_et_signale(
    controller: GraphicsController, workspace: Path
) -> None:
    chemin = workspace / "cp1252.csv"
    chemin.write_bytes("mois;debit\njanvier;3\n".encode("cp1252"))
    resultat = controller.describe_data("cp1252.csv")
    assert resultat["lecture"]["encodage"] in ("utf-8-sig", "cp1252")


def test_une_colonne_inconnue_liste_les_vraies(
    controller: GraphicsController, releve: Path
) -> None:
    """Jamais de rapprochement au plus proche : `debit_m3` n'est pas `debit`."""
    table = controller._lire_table("releve.csv")
    with pytest.raises(SeriesError) as refus:
        table.colonne("debit_m3")
    assert "temperature" in refus.value.message
    assert "debit" in refus.value.message


def test_un_fichier_hors_du_dossier_autorise_est_refuse(
    controller: GraphicsController, outside: Path
) -> None:
    with pytest.raises(Exception, match="path_outside_workspace|hors"):
        controller.describe_data(str(outside / "secret.txt"))


def test_le_fichier_source_n_est_jamais_modifie(
    controller: GraphicsController, releve: Path
) -> None:
    avant = releve.read_bytes()
    controller.describe_data("releve.csv")
    assert releve.read_bytes() == avant


# --------------------------------------------------------------------- series


def test_un_litteral_sans_origine_est_refuse() -> None:
    """Le pendant exact de l'emprise litterale cartographique."""
    with pytest.raises(SeriesError) as refus:
        data.check_series(
            [{"nom": "x", "litteral": [1, 2, 3]}],
            lire_table=None,
            max_series=12,
            max_points=100,
        )
    assert "origine" in refus.value.message
    assert "utilisateur" in refus.value.message


def test_un_litteral_declare_passe_et_reste_compte() -> None:
    series = data.check_series(
        [{"nom": "x", "litteral": [1, 2, 3], "origine": "utilisateur"}],
        lire_table=None,
        max_series=12,
        max_points=100,
    )
    assert series[0].origine == "litteral"
    assert "3 valeurs saisies par l'agent" in series[0].reference


def test_une_serie_ne_peut_pas_etre_les_deux_a_la_fois() -> None:
    with pytest.raises(SeriesError, match="soit"):
        data.check_series(
            [
                {
                    "nom": "x",
                    "litteral": [1],
                    "origine": "utilisateur",
                    "du_fichier": {"chemin": "a.csv", "colonne": "b"},
                }
            ],
            lire_table=None,
            max_series=12,
            max_points=100,
        )


def test_le_plafond_de_points_refuse_avec_le_compte_reel() -> None:
    """Le module n'echantillonne pas : une decimation silencieuse fausse la lecture."""
    with pytest.raises(SeriesError) as refus:
        data.check_series(
            [{"nom": "x", "litteral": list(range(50)), "origine": "utilisateur"}],
            lire_table=None,
            max_series=12,
            max_points=20,
        )
    assert "50 points" in refus.value.message
    assert "plafond de 20" in refus.value.message
    assert "n'echantillonne pas" in refus.value.message


def test_deux_abscisses_sont_refusees() -> None:
    with pytest.raises(SeriesError, match="qu'un axe des abscisses"):
        data.check_series(
            [
                {"nom": "a", "role": "abscisse", "litteral": [1], "origine": "utilisateur"},
                {"nom": "b", "role": "abscisse", "litteral": [1], "origine": "utilisateur"},
            ],
            lire_table=None,
            max_series=12,
            max_points=100,
        )


def test_des_series_de_longueurs_differentes_sont_refusees() -> None:
    """Office completerait par du vide et la courbe s'arreterait sans le dire."""
    with pytest.raises(SeriesError) as refus:
        data.check_series(
            [
                {"nom": "a", "litteral": [1, 2, 3], "origine": "utilisateur"},
                {"nom": "b", "litteral": [1, 2], "origine": "utilisateur"},
            ],
            lire_table=None,
            max_series=12,
            max_points=100,
        )
    assert "a : 3" in refus.value.message and "b : 2" in refus.value.message


def test_un_trou_reste_un_trou(controller: GraphicsController, releve: Path) -> None:
    """Ni zero, ni interpolation : la courbe s'interrompt, et le compte le dit."""
    series = data.check_series(
        [_serie("debit")],
        lire_table=controller._lire_table,
        max_series=12,
        max_points=1000,
    )
    assert series[0].valeurs == [120.0, None, 145.0, 160.0, 172.0]
    assert series[0].manquantes == 1
    assert any("manquante" in a for a in series[0].warnings)


def test_la_virgule_decimale_est_lue(controller: GraphicsController, releve: Path) -> None:
    series = data.check_series(
        [_serie("temperature")],
        lire_table=controller._lire_table,
        max_series=12,
        max_points=1000,
    )
    assert series[0].valeurs[0] == pytest.approx(3.4)
    assert series[0].valeurs[3] is None  # `n/a`


def test_une_colonne_de_texte_signale_ses_valeurs_non_convertibles(
    controller: GraphicsController, releve: Path
) -> None:
    series = data.check_series(
        [_serie("commentaire")],
        lire_table=controller._lire_table,
        max_series=12,
        max_points=1000,
    )
    assert any("non convertible" in a for a in series[0].warnings)


# ----------------------------------------------------------------------- axes


def test_un_reglage_d_axe_inconnu_est_refuse() -> None:
    """Un reglage silencieusement perdu se lit comme un reglage applique."""
    with pytest.raises(FigureError) as refus:
        charts.check_axes({"y": {"echelle": "log"}})
    assert "echelle" in refus.value.message
    assert "base_non_nulle" in refus.value.message


def test_un_axe_inconnu_est_refuse() -> None:
    with pytest.raises(FigureError, match="Axe inconnu"):
        charts.check_axes({"z": {}})


def test_la_base_tronquee_est_muette_sur_une_courbe() -> None:
    """Une courbe se lit par sa pente : tronquer son axe est legitime."""
    assert charts.check_base("lignes", {"y": {"base_non_nulle": True}}) == ""


def test_la_base_tronquee_s_inscrit_sur_des_barres() -> None:
    """Le mensonge graphique le plus courant, et le moins visible."""
    mention = charts.check_base("histogramme", {"y": {"base_non_nulle": True}})
    assert "tronque" in mention
    assert "pas proportionnelles" in mention


def test_le_log_sur_des_valeurs_nulles_est_refuse_en_les_nommant() -> None:
    series = data.check_series(
        [{"nom": "debit", "litteral": [1, 0, 3], "origine": "utilisateur"}],
        lire_table=None,
        max_series=12,
        max_points=100,
    )
    with pytest.raises(FigureError) as refus:
        charts.check_log({"y": {"log": True}}, series)
    assert "debit (1 valeur(s) <= 0)" in refus.value.message


def test_un_camembert_a_deux_series_est_refuse() -> None:
    series = data.check_series(
        [
            {"nom": "a", "litteral": [1, 2], "origine": "utilisateur"},
            {"nom": "b", "litteral": [3, 4], "origine": "utilisateur"},
        ],
        lire_table=None,
        max_series=12,
        max_points=100,
    )
    with pytest.raises(FigureError, match="une seule serie"):
        charts.check_compatibilite("secteurs", series)


def test_un_camembert_a_valeurs_negatives_est_refuse() -> None:
    """Une part de tout ne peut pas etre negative."""
    series = data.check_series(
        [{"nom": "a", "litteral": [1, -2], "origine": "utilisateur"}],
        lire_table=None,
        max_series=12,
        max_points=100,
    )
    with pytest.raises(SeriesError, match="negatives"):
        charts.check_compatibilite("secteurs", series)


# ------------------------------------------------------------------- la figure


@plotly_requis
def test_un_graphique_traverse_toute_la_chaine(
    controller: GraphicsController, releve: Path
) -> None:
    resultat = controller.build_chart(
        run_id="",
        figure_id="debits",
        type_de_graphique="lignes",
        titre="Debit mensuel",
        texte_de_remplacement="Courbe du debit mensuel, de janvier a mai.",
        series=[_serie("mois", role="abscisse"), _serie("debit")],
        axes={"y": {"titre": "debit", "unite": "m3/h"}},
    )
    run_id = resultat["run_id"]
    chemins = controller._paths(run_id, "debits")
    assert chemins.html.exists() and chemins.json.exists()
    assert chemins.svg.exists() is False  # un graphique n'est pas un dessin de la passerelle
    assert resultat["rapport"]["valeurs_manquantes"] == 1
    assert resultat["rapport"]["abscisse"] == "mois"
    assert resultat["famille"] == "graphique"


@plotly_requis
def test_le_texte_de_remplacement_est_obligatoire(
    controller: GraphicsController, releve: Path
) -> None:
    """Sans lui, la figure est muette pour un lecteur d'ecran."""
    with pytest.raises(FigureError, match="texte_de_remplacement"):
        controller.build_chart(
            run_id="",
            figure_id="x",
            type_de_graphique="lignes",
            titre="T",
            texte_de_remplacement="   ",
            series=[_serie("debit")],
        )


@plotly_requis
def test_la_page_d_un_graphique_ne_charge_aucune_ressource_externe(
    controller: GraphicsController, releve: Path
) -> None:
    """plotly.js est integre : la page doit s'ouvrir sans reseau.

    Le controle porte sur ce que la page **charge**, pas sur ce qu'elle contient.
    Le source de plotly.js cite des URL -- dont un service de fonds de carte dans
    sa configuration par defaut -- sans les joindre : chercher une chaine dans le
    texte confondrait les deux. Ce qui compte est qu'aucune balise ne pointe
    dehors.
    """
    resultat = controller.build_chart(
        run_id="",
        figure_id="debits",
        type_de_graphique="lignes",
        titre="T",
        texte_de_remplacement="alt",
        series=[_serie("debit")],
    )
    html = controller._paths(resultat["run_id"], "debits").html.read_text(encoding="utf-8")
    # La coquille est ce que `page.py` ecrit : entete, style, pied de sources.
    # Le corps est le fragment plotly, dont le source cite des URL sans les
    # joindre -- c'est le rendu qui tranche cela, pas une recherche de chaine.
    debut = html.index("<figure")
    fin = html.index("</figure>")
    coquille = html[:debut] + html[fin:]
    assert "http" not in coquille
    assert len(coquille) < 4_000, "la coquille doit rester petite et relisible"


@plotly_requis
def test_les_sources_sont_gravees_dans_la_figure(
    controller: GraphicsController, releve: Path
) -> None:
    """Un PNG capture le cadre : sans annotation, l'image perdrait sa provenance."""
    resultat = controller.build_chart(
        run_id="",
        figure_id="debits",
        type_de_graphique="lignes",
        titre="T",
        texte_de_remplacement="alt",
        series=[_serie("debit")],
    )
    figure = controller._paths(resultat["run_id"], "debits").json.read_text(encoding="utf-8")
    assert "releve.csv" in figure
    assert "colonne debit" in figure


@plotly_requis
def test_un_litteral_est_compte_et_inscrit(controller: GraphicsController) -> None:
    resultat = controller.build_chart(
        run_id="",
        figure_id="saisie",
        type_de_graphique="histogramme",
        titre="T",
        texte_de_remplacement="alt",
        series=[{"nom": "part", "litteral": [10, 20, 30], "origine": "utilisateur"}],
    )
    assert resultat["literals"]["count"] == 1
    assert "origine : utilisateur" in resultat["literals"]["entries"][0]
    figure = controller._paths(resultat["run_id"], "saisie").json.read_text(encoding="utf-8")
    assert "valeurs saisies par l'agent" in figure


@plotly_requis
def test_le_graphique_rappelle_que_l_office_a_mieux(
    controller: GraphicsController, releve: Path
) -> None:
    """Une image dans un .docx perd les donnees et la modifiabilite du graphique natif."""
    resultat = controller.build_chart(
        run_id="",
        figure_id="debits",
        type_de_graphique="lignes",
        titre="T",
        texte_de_remplacement="alt",
        series=[_serie("debit")],
    )
    assert resultat["rapport"]["equivalent_ooxml"] == "lignes"
    assert any("word_add_chart" in a for a in resultat["warnings"])


@plotly_requis
def test_un_type_sans_equivalent_office_ne_le_pretend_pas(
    controller: GraphicsController, releve: Path
) -> None:
    resultat = controller.build_chart(
        run_id="",
        figure_id="cascade",
        type_de_graphique="cascade",
        titre="T",
        texte_de_remplacement="alt",
        series=[_serie("debit")],
    )
    assert resultat["rapport"]["equivalent_ooxml"] == ""
    assert not any("word_add_chart" in a for a in resultat["warnings"])


def test_la_famille_graphique_est_annoncee(controller: GraphicsController) -> None:
    """Un outil annonce mais absent fait inventer un appel ; l'inverse le fait rater."""
    assert "graphique" in AVAILABLE_FAMILIES
    etat = controller.status()
    assert etat["families"]["livrees"] == list(AVAILABLE_FAMILIES)
    assert etat["families"]["graphiques"] is True
    assert "figure_chart" in etat["available_tools"]
    assert "figure_data_describe" in etat["available_tools"]
