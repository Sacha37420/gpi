"""Socle du module de figures : les deux interdits d'introspection, le temporaire, l'etat.

Ce que ces tests garantissent, et qui ne doit jamais regresser :

* **le module ne calcule rien** -- `aiw/graphics/` n'importe ni numpy, ni pandas,
  ni scipy, ni scikit-learn. C'est ce qui rend l'interdit n1 structurel plutot
  que declaratif : un module qui ne peut pas ajuster ne proposera pas d'ajuster ;
* **aucun outil `figure_*` n'offre de raccourci statistique** -- pas de
  parametre `tendance`, `lissage`, `regression`, et aucune serie qui entrerait
  sans son origine. Verifie sur les schemas JSON reellement enregistres, pas sur
  des docstrings ;
* le temporaire des figures est confine exactement comme les trois autres, et
  les quatre s'ignorent ;
* la passerelle demarre sans `plotly` et sans chromium, et `figure_status`
  repond quand meme en disant laquelle des trois familles manque ;
* `figure_status` n'annonce que des outils qui existent vraiment.
"""

from __future__ import annotations

import ast
import json
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import aiw
from aiw.config import (
    Config,
    GraphicsConfig,
    analysis_scratch_root,
    graphics_scratch_root,
    pdf_scratch_root,
)
from aiw.controllers.graphics import AVAILABLE_FAMILIES, AVAILABLE_TOOLS, GraphicsController
from aiw.errors import ConfigError, FeatureDisabled, FigureError, GraphicsError, PathOutsideWorkspace
from aiw.graphics import (
    CHART_DEPENDENCIES,
    CHROMIUM_INSTALL_COMMAND,
    INSTALL_COMMAND,
    RUN_ID_PATTERN,
    ScratchSpace,
    browsers_root,
    charts_available,
    chromium_status,
    require_chart_deps,
)
from aiw.graphics.scratch import validate_run_id
from aiw.graphics.spec import (
    CHART_TYPES,
    FLOW_SHAPES,
    OUTPUT_FORMATS,
    TIMELINE_SCALES,
    catalog_summary,
    check_chart_type,
    check_output_suffix,
)
from aiw.office.charts import CHART_TYPES as OOXML_CHART_TYPES
from aiw.runs import run_created_at
from aiw.runtime import Runtime
from aiw.security import ScratchGuard, WorkspaceGuard
from aiw.security.scratch import GRAPHICS_SCRATCH_HINT, GRAPHICS_SCRATCH_ZONE
from aiw.server import build_server

# ------------------------------------------- interdit n1 : le module ne calcule rien

#: Bibliotheques par lesquelles un calcul statistique entrerait dans le module.
#: Leur absence n'est pas une commodite : c'est le verrou de la regle qui prime
#: sur toutes les autres. Une tendance, un lissage ou un intervalle de confiance
#: tracee ici, sans passer par les chaines de calcul verifiees, ressemblerait
#: exactement a un resultat -- et viderait de son sens tout le module d'analyse.
CALCUL_INTERDIT = frozenset({"numpy", "pandas", "scipy", "sklearn", "statsmodels"})


def test_le_paquet_graphique_ne_peut_pas_calculer() -> None:
    """L'interdit n1, verrouille par une absence plutot que par une consigne.

    Ce test echoue le jour ou quelqu'un importe numpy « juste pour une moyenne ».
    C'est voulu : la moyenne en question serait le premier pas vers une droite de
    tendance, et la droite de tendance est precisement ce que le module d'analyse
    refuse de tracer sans ses reserves.
    """
    fautifs: list[str] = []
    for fichier in (Path(aiw.__file__).parent / "graphics").rglob("*.py"):
        arbre = ast.parse(fichier.read_text(encoding="utf-8"), filename=str(fichier))
        for noeud in ast.walk(arbre):  # imports differes compris : ils comptent aussi
            noms: list[str] = []
            if isinstance(noeud, ast.Import):
                noms = [alias.name for alias in noeud.names]
            elif isinstance(noeud, ast.ImportFrom) and noeud.module:
                noms = [noeud.module]
            for nom in noms:
                if nom.split(".")[0] in CALCUL_INTERDIT:
                    fautifs.append(f"{fichier.name}: {nom}")
    assert not fautifs, (
        "le module de figures ne calcule rien : ces imports lui en donneraient les "
        f"moyens -> {fautifs}"
    )


# --------------------------- interdit n2 : aucune serie sans origine, aucun raccourci

#: Noms de parametres par lesquels un calcul statistique se glisserait dans un
#: outil. Chacun produirait une courbe credible qu'aucune reserve
#: n'accompagnerait.
NOMS_INTERDITS = frozenset(
    {
        "tendance",
        "trend",
        "trendline",
        "lissage",
        "smoothing",
        "regression",
        "fit",
        "ajustement",
        "moyenne_mobile",
        "rolling",
        "prevision",
        "forecast",
        "r2",
        "correlation",
        "intervalle_de_confiance",
        "interpolation",
        "remplir_les_trous",
        "fillna",
        "echantillonner",
        "decimer",
    }
)

#: Seules structures autorisees a recevoir un objet ou une liste. Toute autre
#: forme libre serait une porte ouverte : un `dict` sans schema accepte
#: exactement ce que ce module refuse -- une serie sans origine declaree, ou une
#: specification plotly complete qui rouvrirait tous les interdits d'un coup.
STRUCTURES_AUTORISEES = frozenset(
    {"series", "noeuds", "aretes", "evenements", "axes", "outputs", "spec", "options"}
)


def _schema(outil: Any) -> dict[str, Any]:
    """Schema JSON d'un outil, quelle que soit la generation du SDK MCP."""
    schema = getattr(outil, "input_schema", None)
    if schema is None:
        schema = outil.inputSchema
    return schema


def _noms_de_champs(noeud: Any) -> Iterator[str]:
    """Tous les noms de champs du schema, imbrications et `$defs` compris."""
    if isinstance(noeud, dict):
        for cle, valeur in noeud.items():
            if cle == "properties" and isinstance(valeur, dict):
                yield from valeur
            yield from _noms_de_champs(valeur)
    elif isinstance(noeud, list):
        for element in noeud:
            yield from _noms_de_champs(element)


def _branches(prop: dict[str, Any]) -> list[dict[str, Any]]:
    """Variantes d'un schema de parametre, `anyOf` d'un type optionnel compris."""
    branches = [prop]
    for cle in ("anyOf", "oneOf", "allOf"):
        for variante in prop.get(cle) or []:
            if isinstance(variante, dict):
                branches.extend(_branches(variante))
    return branches


def _est_structure_libre(prop: dict[str, Any]) -> bool:
    """Vrai si le parametre accepte un objet ou une liste sans schema contraint."""
    for branche in _branches(prop):
        if branche.get("$ref"):
            continue
        type_ = branche.get("type")
        if type_ == "object":
            contraint = bool(branche.get("properties")) or isinstance(
                branche.get("additionalProperties"), dict
            )
            if not contraint:
                return True
        if type_ == "array":
            items = branche.get("items")
            if not isinstance(items, dict) or not (items.get("type") or items.get("$ref")):
                return True
            # Et on **descend**. Sans cette recursion, un `list[dict[str, Any]]`
            # passait la garde : ses `items` portent bien un `type`, mais cet
            # objet-la n'a ni `properties` ni `additionalProperties` typees --
            # c'est-a-dire exactement la structure libre que le test pretend
            # fermer, glissee d'un cran plus bas. La garde etait donc plus
            # faible que l'invariant que le README lui prete.
            if _est_structure_libre(items):
                return True
    return False


async def test_aucun_outil_figure_n_offre_de_raccourci_statistique(runtime: Runtime) -> None:
    """La moitie de la regle qui tient par la forme des outils.

    Une consigne en langage naturel se contourne ; une signature qui n'a pas le
    parametre, non. Ce test echoue le jour ou quelqu'un ajoute « juste pour
    depanner » une droite de tendance, un lissage, ou une structure libre par
    laquelle une specification plotly complete entrerait.
    """
    outils = [
        t for t in await build_server(runtime).list_tools() if t.name.startswith("figure_")
    ]
    assert outils, "aucun outil figure_* enregistre : ce test n'a rien verifie."

    fautes: list[str] = []
    for outil in outils:
        schema = _schema(outil)
        for nom in _noms_de_champs(schema):
            if nom.lower() in NOMS_INTERDITS:
                fautes.append(
                    f"{outil.name} : le champ '{nom}' ferait calculer une statistique a "
                    "ce module. Elle vient du module d'analyse, avec ses reserves."
                )
        for nom, prop in (schema.get("properties") or {}).items():
            if nom in STRUCTURES_AUTORISEES or not isinstance(prop, dict):
                continue
            if _est_structure_libre(prop):
                fautes.append(
                    f"{outil.name} : le parametre '{nom}' accepte un objet ou une liste "
                    "sans schema contraint ; une serie sans origine y passerait."
                )

    assert not fautes, "interdits du module de figures franchis :\n" + "\n".join(fautes)


async def test_aucun_outil_ne_fabrique_une_figure_depuis_une_specification_libre(
    runtime: Runtime,
) -> None:
    """`figure_from_json` ne doit jamais exister.

    C'est le pendant exact de `map_layer_from_json` : un parametre acceptant une
    specification plotly complete rouvrirait d'un coup les six premiers
    interdits, et c'est la porte par laquelle tout le reste s'effondre.
    """
    noms = {t.name for t in await build_server(runtime).list_tools()}
    interdits = {"figure_from_json", "figure_from_spec", "figure_raw", "figure_plotly"}
    assert not (noms & interdits)


# ----------------------------------------------------------------------- fixtures


@pytest.fixture
def figures_root(tmp_path: Path) -> Path:
    return tmp_path / "etat-aiw" / "graphics"


@pytest.fixture
def figures(figures_root: Path, workspace: Path) -> ScratchGuard:
    return ScratchGuard(
        figures_root, workspace, zone=GRAPHICS_SCRATCH_ZONE, hint=GRAPHICS_SCRATCH_HINT
    )


@pytest.fixture
def space(figures: ScratchGuard) -> ScratchSpace:
    return ScratchSpace(figures)


@pytest.fixture
def controller(figures: ScratchGuard, guard: WorkspaceGuard) -> GraphicsController:
    return GraphicsController(GraphicsConfig(), guard, figures)


# -------------------------------------------------------------------- confinement


def test_les_trois_temporaires_sont_des_zones_distinctes() -> None:
    """Aucune passerelle entre eux : ce qui change de mains passe par le dossier autorise."""
    racines = {
        analysis_scratch_root(),
        pdf_scratch_root(),
        graphics_scratch_root(),
    }
    assert len(racines) == 3


def test_racine_dans_le_dossier_autorise_refusee(workspace: Path) -> None:
    """Sinon une figure non validee atterrirait chez l'utilisateur."""
    with pytest.raises(ConfigError, match="dossier autorise"):
        ScratchGuard(workspace / "figures", workspace, zone=GRAPHICS_SCRATCH_ZONE)


def test_dossier_autorise_dans_la_racine_refuse(tmp_path: Path) -> None:
    """L'inverse est aussi dangereux : la purge emporterait ses fichiers."""
    racine = tmp_path / "englobant"
    atelier = racine / "atelier"
    atelier.mkdir(parents=True)
    with pytest.raises(ConfigError, match="purge"):
        ScratchGuard(racine, atelier, zone=GRAPHICS_SCRATCH_ZONE)


@pytest.mark.parametrize(
    "candidate",
    [
        "..",
        "../secret.txt",
        "run/../../ailleurs.svg",
        "~/.ssh/id_rsa",
        "~",
        "file:///etc/passwd",
        "https://exemple.invalide/figure.png",
        "\\\\serveur\\partage\\figure.svg",
        "//serveur/partage/figure.svg",
        "",
        "   ",
        "run\x00.png",
    ],
)
def test_evasions_refusees(figures: ScratchGuard, candidate: str) -> None:
    with pytest.raises(PathOutsideWorkspace):
        figures.resolve(candidate)


def test_le_message_parle_du_temporaire_des_figures(figures: ScratchGuard) -> None:
    """Quatre perimetres distincts : un refus doit dire lequel a ete franchi."""
    with pytest.raises(PathOutsideWorkspace) as exc:
        figures.resolve("../ailleurs.svg")
    assert "temporaire des figures" in exc.value.message
    assert "figure_status" in (exc.value.hint or "")
    assert "map_status" not in (exc.value.hint or "")


@pytest.mark.skipif(
    os.name == "nt", reason="la creation de liens symboliques demande des droits sous Windows"
)
def test_lien_symbolique_vers_l_exterieur_refuse(figures: ScratchGuard, outside: Path) -> None:
    (figures.root / "raccourci").symlink_to(outside)
    with pytest.raises(PathOutsideWorkspace):
        figures.resolve("raccourci/secret.txt")


def test_purge_refuse_la_racine(figures: ScratchGuard) -> None:
    with pytest.raises(PathOutsideWorkspace, match="racine"):
        figures.purge(figures.root)


def test_purge_refuse_une_chaine_brute(figures: ScratchGuard) -> None:
    with pytest.raises(PathOutsideWorkspace, match="resolve"):
        figures.purge("20260827-142233-a7f2")  # type: ignore[arg-type]


# ------------------------------------------------------------------- executions


def test_new_run_cree_un_dossier_identifiable(space: ScratchSpace) -> None:
    run_id = space.new_run()
    assert RUN_ID_PATTERN.match(run_id)
    assert (space.guard.root / run_id).is_dir()


def test_la_date_de_creation_se_lit_sur_l_identifiant(space: ScratchSpace) -> None:
    run_id = space.new_run()
    infos = space.list_runs()
    assert [info.run_id for info in infos] == [run_id]
    assert infos[0].created_at.startswith(run_created_at(run_id).strftime("%Y-%m-%d"))


@pytest.mark.parametrize(
    "candidate", ["../..", "..", "run", "", "   ", "20260827-142233", "20260827-142233-ZZZZ"]
)
def test_run_id_invalide_refuse(space: ScratchSpace, candidate: str) -> None:
    with pytest.raises(GraphicsError, match="run_id"):
        space.run_dir(candidate)
    with pytest.raises(GraphicsError, match="run_id"):
        space.purge_run(candidate)


def test_le_refus_nomme_le_module_de_figures(space: ScratchSpace) -> None:
    """Quatre modules ouvrent des executions : le message doit dire lequel refuse."""
    with pytest.raises(GraphicsError) as exc:
        space.run_dir("pas-un-run-id")
    assert "figures" in exc.value.message
    assert exc.value.code == "graphics_error"


def test_resolve_in_refuse_une_evasion_par_le_nom_relatif(space: ScratchSpace) -> None:
    run_id = space.new_run()
    with pytest.raises(PathOutsideWorkspace):
        space.resolve_in(run_id, "../../ailleurs.svg")


def test_purge_run_libere_la_place(space: ScratchSpace) -> None:
    run_id = space.new_run()
    space.resolve_in(run_id, "figure.svg").write_bytes(b"<svg/>")
    resultat = space.purge_run(run_id)
    assert resultat["removed"] is True
    assert resultat["freed_bytes"] == 6
    assert space.list_runs() == []


def test_purge_par_anciennete(space: ScratchSpace) -> None:
    recent = space.new_run()
    ancien = "20200101-000000-abcd"
    space.guard.resolve(ancien).mkdir()

    assert space.purge_older_than(60) == [ancien]
    assert [info.run_id for info in space.list_runs()] == [recent]


def test_validate_run_id_rend_la_forme_nettoyee() -> None:
    assert validate_run_id("  20260827-142233-a7f2  ") == "20260827-142233-a7f2"


# ------------------------------------------------------------------ dependances


def test_l_extra_est_nomme_par_sa_commande_exacte() -> None:
    """C'est cette commande que l'utilisateur va lancer : elle ne s'approxime pas."""
    assert INSTALL_COMMAND == 'pip install -e ".[graphics]"'
    assert CHROMIUM_INSTALL_COMMAND == "python -m playwright install chromium"


def test_seuls_les_graphiques_dependent_de_plotly() -> None:
    """Les deux autres familles sont dessinees ici : elles n'exigent rien."""
    assert [distribution for _, distribution in CHART_DEPENDENCIES] == ["plotly"]


def test_require_chart_deps_dit_ce_qui_marche_encore(monkeypatch: pytest.MonkeyPatch) -> None:
    """Refuser tout le module parce que plotly manque cacherait deux familles sur trois."""
    monkeypatch.setattr("aiw.graphics.missing_chart_dependencies", lambda: ["plotly"])
    with pytest.raises(FeatureDisabled) as exc:
        require_chart_deps()
    assert "plotly" in exc.value.message
    assert INSTALL_COMMAND in exc.value.message
    assert "logigrammes et les frises" in (exc.value.hint or "")


def test_require_chart_deps_passe_quand_plotly_est_la(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("aiw.graphics.missing_chart_dependencies", lambda: [])
    require_chart_deps()
    assert charts_available() is True


def test_la_sonde_chromium_ne_lance_aucun_navigateur() -> None:
    """Repondre « es-tu disponible ? » ne doit couter ni une seconde ni un processus."""
    etat = chromium_status()
    assert etat["registre"] == str(browsers_root())
    assert isinstance(etat["chromium"], bool)
    assert etat["install_command"] == CHROMIUM_INSTALL_COMMAND
    assert "sans lancer" in str(etat["sonde"])


def test_le_registre_suit_la_variable_de_playwright(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Cas courant en entreprise : le registre est deplace hors du profil."""
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "navigateurs"))
    assert browsers_root() == tmp_path / "navigateurs"


def test_un_registre_peuple_est_reconnu(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Une installation minimale ne pose que la coquille headless : elle suffit ici."""
    registre = tmp_path / "navigateurs"
    (registre / "chromium_headless_shell-1200").mkdir(parents=True)
    (registre / "ffmpeg-1011").mkdir()
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(registre))

    etat = chromium_status()
    assert etat["chromium"] is True
    assert etat["versions"] == ["chromium_headless_shell-1200"]


# ------------------------------------------------------------------- catalogue


def test_le_vocabulaire_des_types_est_celui_d_office() -> None:
    """Un « histogramme » doit designer la meme chose des deux cotes.

    Sinon l'agent apprend deux vocabulaires pour un seul objet, et se trompe de
    graphique une fois sur deux.
    """
    communs = {nom for nom, attrs in CHART_TYPES.items() if attrs["ooxml"]}
    assert communs == set(OOXML_CHART_TYPES)
    for nom in communs:
        assert CHART_TYPES[nom]["ooxml"] == nom


def test_un_type_hors_catalogue_est_refuse_avec_le_catalogue() -> None:
    """Jamais de rapprochement au plus proche : le refus liste ce qui existe."""
    with pytest.raises(FigureError) as exc:
        check_chart_type("sankey")
    assert "histogramme" in exc.value.message
    assert "ferme" in exc.value.message


def test_un_format_hors_catalogue_est_refuse_avec_les_formats() -> None:
    with pytest.raises(FigureError, match=r"\.png"):
        check_output_suffix(".webp")


def test_chaque_format_avoue_ce_qu_il_coute() -> None:
    """Un format qui n'avoue pas sa perte la fait decouvrir apres coup."""
    for suffixe, attributs in OUTPUT_FORMATS.items():
        assert attributs["reserve"], suffixe
    # Le SVG est le piege du lot : leger, vectoriel, parfait pour le web -- et
    # refuse a l'insertion par Word comme par PowerPoint.
    assert "REFUSENT" in OUTPUT_FORMATS[".svg"]["reserve"]
    assert OUTPUT_FORMATS[".png"]["office"] is True
    assert OUTPUT_FORMATS[".svg"]["office"] is False


def test_le_catalogue_dit_l_equivalent_natif_de_chaque_type() -> None:
    """Dans un document Office, un graphique natif vaut mieux qu'une image."""
    resume = catalog_summary()
    par_type = {entree["type"]: entree for entree in resume["graphiques"]}
    assert par_type["lignes"]["equivalent_ooxml"] == "lignes"
    assert par_type["cascade"]["equivalent_ooxml"] is None
    assert set(resume["logigramme"]["formes"][0]) == {"type", "quoi"}
    assert {e["nom"] for e in resume["frise"]["echelles"]} == set(TIMELINE_SCALES)


def test_une_decision_est_une_forme_du_catalogue() -> None:
    assert "decision" in FLOW_SHAPES
    assert "libelle" in FLOW_SHAPES["decision"]


# ----------------------------------------------------------------- configuration


def test_valeurs_par_defaut_presentes() -> None:
    graphics = Config().graphics
    assert graphics.enabled is True
    assert graphics.backup_before_write is True
    assert graphics.plotly_js == "inline"
    assert graphics.theme == "auto"


def test_aller_retour_disque(tmp_path: Path, workspace: Path) -> None:
    cfg = Config()
    cfg.set_workspace(workspace)
    cfg.graphics.max_points_par_serie = 1_234
    cible = tmp_path / "config.json"
    cfg.save(cible)
    assert Config.load(cible).graphics.max_points_par_serie == 1_234


@pytest.mark.parametrize(
    ("champ", "valeur", "motif"),
    [
        ("max_points_par_serie", 1, "max_points_par_serie"),
        ("max_series", 0, "max_series"),
        ("max_noeuds", 0, "max_noeuds"),
        ("max_aretes", 0, "max_aretes"),
        ("max_evenements", 0, "max_evenements"),
        ("largeur_px", 10, "largeur_px"),
        ("hauteur_px", 10, "hauteur_px"),
        ("echelle", 0, "echelle"),
        ("echelle", 9, "echelle"),
        ("max_pixels", 100, "max_pixels"),
        ("render_timeout_seconds", 0, "render_timeout_seconds"),
        ("plotly_js", "webgl", "plotly_js"),
        ("theme", "neon", "theme"),
    ],
)
def test_valeurs_invalides_refusees(champ: str, valeur: object, motif: str) -> None:
    """Les bornes absurdes se refusent au demarrage, pas apres la capture."""
    cfg = Config()
    setattr(cfg.graphics, champ, valeur)
    with pytest.raises(ConfigError, match=motif):
        cfg.validate()


def test_des_dimensions_par_defaut_hors_plafond_sont_refusees() -> None:
    """Sinon tout rendu echouerait, et la panne se decouvrirait au premier appel."""
    cfg = Config()
    cfg.graphics.largeur_px = 8000
    cfg.graphics.hauteur_px = 8000
    with pytest.raises(ConfigError, match="depassent deja"):
        cfg.validate()


def test_le_resume_annonce_le_temporaire() -> None:
    resume = Config().summary()["graphics"]
    assert resume["scratch_root"] == str(graphics_scratch_root())
    assert set(resume) >= {"enabled", "max_pixels", "theme", "plotly_js", "scratch_root"}


def test_le_temporaire_suit_aiw_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AIW_HOME", str(tmp_path / "ailleurs"))
    assert graphics_scratch_root() == tmp_path / "ailleurs" / "graphics"


# -------------------------------------------------------------------- controleur


def test_status_repond_meme_sans_plotly(
    controller: GraphicsController, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Deux familles sur trois marchent encore : l'etat doit le dire, pas le cacher."""
    monkeypatch.setattr(
        "aiw.controllers.graphics.missing_chart_dependencies", lambda: ["plotly"]
    )
    etat = controller.status()
    assert etat["families"]["graphiques"] is False
    assert etat["families"]["logigrammes"] is True
    assert etat["families"]["frises"] is True
    assert any("plotly" in avertissement for avertissement in etat["warnings"])


def test_status_dit_que_chromium_manque_sans_condamner_le_reste(
    controller: GraphicsController, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Le navigateur ne s'installe pas par pip : c'est la panne la plus courante."""
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "vide"))
    monkeypatch.setattr("aiw.controllers.graphics.missing_render_dependencies", lambda: [])
    etat = controller.status()
    assert etat["families"]["rendu_image"] is False
    assert any(CHROMIUM_INSTALL_COMMAND in a for a in etat["warnings"])
    assert any("HTML et le SVG" in a for a in etat["warnings"])


def test_status_rappelle_que_le_module_ne_calcule_rien(controller: GraphicsController) -> None:
    """La regle qui prime, rappelee la ou l'agent la lit en premier."""
    avertissements = " ".join(controller.status()["warnings"])
    assert "ne calcule RIEN" in avertissements
    assert "word_add_chart" in avertissements


def test_status_repond_meme_desactive(figures: ScratchGuard, guard: WorkspaceGuard) -> None:
    controleur = GraphicsController(GraphicsConfig(enabled=False), guard, figures)
    assert controleur.status()["enabled"] is False
    with pytest.raises(FeatureDisabled):
        controleur.list_scratch()
    with pytest.raises(FeatureDisabled):
        controleur.catalog()


def test_status_annonce_les_outils_reellement_disponibles(
    controller: GraphicsController,
) -> None:
    """Un outil annonce mais absent est exactement ce qui pousse a inventer un appel."""
    annonces = controller.status()["available_tools"]
    assert annonces == list(AVAILABLE_TOOLS)
    # Les familles non encore ecrites n'ont rien a faire dans cette liste :
    # les annoncer ferait proposer un appel qui echoue.
    non_livrees = {"figure_flow", "figure_timeline"} - set(AVAILABLE_TOOLS)
    assert not non_livrees & set(annonces)
    assert controller.status()["families"]["livrees"] == list(AVAILABLE_FAMILIES)


def test_status_annonce_que_l_export_ne_purge_pas(controller: GraphicsController) -> None:
    """Divergence assumee avec la cartographie : elle se dit, elle ne se decouvre pas."""
    assert controller.status()["scratch_purged_after_export"] is False


def test_list_et_purge_via_le_controleur(controller: GraphicsController) -> None:
    run_id = controller.scratch.new_run()
    figure = controller.scratch.resolve_in(run_id, "figures/f1.meta.json")
    figure.parent.mkdir(parents=True)
    figure.write_text("{}", encoding="utf-8")

    detail = controller.list_scratch(run_id)
    assert detail["files"] == [{"path": "figures/f1.meta.json", "size_bytes": 2}]

    controller.purge_scratch(run_id)
    assert controller.list_scratch()["runs"] == []


def test_les_reponses_du_socle_sont_bornees(
    figures: ScratchGuard, guard: WorkspaceGuard
) -> None:
    """Aucune reponse d'outil ne doit noyer le contexte de l'agent."""
    controleur = GraphicsController(GraphicsConfig(max_result_chars=1_200), guard, figures)
    for _ in range(60):
        controleur.scratch.new_run()

    liste = controleur.list_scratch()
    assert liste["truncated"] is True
    assert len(json.dumps(liste, ensure_ascii=False)) <= 1_200


# ----------------------------------------------------------------------- runtime


def test_le_controleur_est_invalide_au_changement_de_dossier(
    runtime: Runtime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AIW_CONFIG", str(tmp_path / "ailleurs" / "config.json"))
    premier = runtime.graphics()
    autre = tmp_path / "atelier-figures"
    autre.mkdir()
    runtime.set_workspace(autre)
    assert runtime.graphics() is not premier
    assert runtime.graphics_scratch_guard() is not premier.scratch.guard


def test_les_trois_gardiens_de_temporaire_sont_distincts(runtime: Runtime) -> None:
    gardiens = [
        runtime.scratch_guard(),
        runtime.pdf_scratch_guard(),
        runtime.graphics_scratch_guard(),
    ]
    assert len({id(g) for g in gardiens}) == 3
    assert len({g.root for g in gardiens}) == 3
    assert len({g.zone for g in gardiens}) == 3


def test_le_temporaire_est_hors_du_dossier_autorise(runtime: Runtime, workspace: Path) -> None:
    assert not str(runtime.graphics_scratch_guard().root).startswith(str(workspace))


def test_purge_au_demarrage_visite_aussi_les_figures(runtime: Runtime) -> None:
    space = ScratchSpace(runtime.graphics_scratch_guard())
    ancien = "20200101-000000-abcd"
    space.guard.resolve(ancien).mkdir()
    recent = space.new_run()

    assert ancien in runtime.purge_stale_scratch()
    assert [info.run_id for info in space.list_runs()] == [recent]


def test_purge_au_demarrage_ignoree_si_desactive(runtime: Runtime) -> None:
    runtime.config.graphics.enabled = False
    space = ScratchSpace(runtime.graphics_scratch_guard())
    space.guard.resolve("20200101-000000-abcd").mkdir()
    assert runtime.purge_stale_scratch() == []


async def test_shutdown_ne_purge_jamais_les_figures(runtime: Runtime) -> None:
    """Divergence assumee : un jeu de figures se produit en serie pour un document.

    L'arret du serveur ne dit rien de l'avancement d'un document en cours. C'est
    la retention qui reprend la place, et elle seule.
    """
    controleur = runtime.graphics()
    en_cours = controleur.scratch.new_run()
    await runtime.shutdown()
    assert [info.run_id for info in controleur.scratch.list_runs()] == [en_cours]


# ------------------------------------------------------------------- outils MCP


async def test_les_outils_de_figures_s_enregistrent(runtime: Runtime) -> None:
    tools = await build_server(runtime).list_tools()
    noms = {tool.name for tool in tools}
    assert {"figure_status", "figure_catalog"} <= noms
    assert all(tool.description for tool in tools), "chaque outil doit etre documente"


async def test_aucun_outil_figure_qui_n_existe_pas_n_est_enregistre(runtime: Runtime) -> None:
    """Le lot n'expose que ce qu'il a ecrit, et `figure_status` dit la meme chose."""
    tools = await build_server(runtime).list_tools()
    exposes = sorted(t.name for t in tools if t.name.startswith("figure_"))
    assert exposes == sorted(AVAILABLE_TOOLS)
    assert runtime.graphics().status()["available_tools"] == list(AVAILABLE_TOOLS)


async def test_les_sept_autres_familles_restent_enregistrees(runtime: Runtime) -> None:
    """Ajouter une famille ne doit rien retirer aux autres."""
    noms = {tool.name for tool in await build_server(runtime).list_tools()}
    assert {
        "workspace_status",
        "browser_navigate",
        "excel_read",
        "word_read",
        # Le representant de la famille PowerPoint. C'etait `pptx_read` avant que
        # la consolidation ne fonde les quatre lectures dans `pptx_inspect`.
        "pptx_inspect",
        "command_run",
        "analysis_status",
        "map_status",
        "pdf_status",
    } <= noms


async def test_appel_de_figure_status_sans_l_extra(runtime: Runtime) -> None:
    """Le seul outil qui doit repondre alors que rien n'est installe."""
    assert await build_server(runtime).call_tool("figure_status", {})


async def test_un_run_id_invalide_devient_un_message_exploitable(runtime: Runtime) -> None:
    server = build_server(runtime)
    with pytest.raises(Exception, match="graphics_error"):
        await server.call_tool("figure_scratch_purge", {"run_id": "../.."})


async def test_aucun_outil_du_socle_ne_touche_au_dossier_autorise(
    runtime: Runtime, workspace: Path
) -> None:
    """L'invariant de la famille : le calcul ecrit dans le temporaire, nulle part ailleurs."""
    avant = sorted(str(p.relative_to(workspace)) for p in workspace.rglob("*"))
    server = build_server(runtime)

    run_id = runtime.graphics().scratch.new_run()
    await server.call_tool("figure_status", {})
    await server.call_tool("figure_catalog", {})
    await server.call_tool("figure_scratch_list", {})
    await server.call_tool("figure_scratch_purge", {"run_id": run_id})

    assert sorted(str(p.relative_to(workspace)) for p in workspace.rglob("*")) == avant


def test_le_calcul_et_le_controleur_n_ouvrent_jamais_de_fenetre() -> None:
    """La validation s'intercale dans la couche MCP, a un seul endroit."""
    racine = Path(aiw.__file__).parent
    fichiers = [
        *sorted((racine / "graphics").rglob("*.py")),
        racine / "controllers" / "graphics.py",
    ]
    for fichier in fichiers:
        source = fichier.read_text(encoding="utf-8")
        assert "approve_preview" not in source, fichier.name
        assert "ApprovalRequest" not in source, fichier.name


def test_le_module_de_calcul_ignore_le_runtime_et_mcp() -> None:
    """`src/aiw/graphics/` ne connait ni Runtime, ni portail de validation, ni MCP."""
    interdits = {"mcp", "runtime", "approval", "mcp_compat"}
    fautifs: list[str] = []
    for fichier in (Path(aiw.__file__).parent / "graphics").rglob("*.py"):
        arbre = ast.parse(fichier.read_text(encoding="utf-8"), filename=str(fichier))
        for noeud in ast.walk(arbre):
            noms: list[str] = []
            if isinstance(noeud, ast.Import):
                noms = [alias.name for alias in noeud.names]
            elif isinstance(noeud, ast.ImportFrom) and noeud.module:
                noms = noeud.module.split(".")
            if interdits & set(noms):
                fautifs.append(f"{fichier.name}: {noms}")
    assert not fautifs, f"le calcul ne doit pas connaitre ces modules : {fautifs}"


# --------------------------------------------- cloisonnement des quatre temporaires


def _imports(fichier: Path) -> set[str]:
    """Premiers segments de tout ce qu'un fichier importe, relatif compris."""
    arbre = ast.parse(fichier.read_text(encoding="utf-8"), filename=str(fichier))
    noms: set[str] = set()
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Import):
            noms |= {alias.name.split(".")[0] for alias in noeud.names}
        elif isinstance(noeud, ast.ImportFrom) and noeud.module:
            noms |= set(noeud.module.split("."))
    return noms


def test_le_paquet_graphique_ne_nomme_la_racine_d_aucun_autre() -> None:
    """Une serie produite par une analyse rejoint une figure par le dossier autorise.

    Un import direct court-circuiterait ce passage, donc le regard de
    l'utilisateur sur une donnee qui change de mains.

    Exception unique et documentee : `mapping/chantier_graphe.py` importe
    `aiw.graphics.flow` pour son seul moteur de disposition pur
    (`assigner_rangs`, `ordonner`, `positionner`) -- decision de
    l'utilisateur (to_do_map_refonte.md, synthese §6bis, arbitrage n4),
    deja vraie avant le regroupement de `mapping_refonte/` dans `mapping/` :
    ce fichier vivait hors du perimetre scanne ici, ce test ne le voyait
    donc pas. Ce n'est pas un passage par un dossier temporaire partage --
    aucune racine `*_scratch_root` n'est nommee, dans aucun sens -- seules
    des fonctions de calcul geometrique le sont.
    """
    racine = Path(aiw.__file__).parent
    fautifs: list[str] = []
    autres = {"analysis", "mapping", "pdf"}
    racines = {
        "analysis_scratch_root",
        "mapping_scratch_root",
        "pdf_scratch_root",
    }
    exceptions_documentees = {("mapping", "chantier_graphe.py")}

    for fichier in (racine / "graphics").rglob("*.py"):
        importes = _imports(fichier)
        for paquet in autres & importes:
            fautifs.append(f"{fichier.name} importe le paquet {paquet}")
        source = fichier.read_text(encoding="utf-8")
        for nom in racines:
            if nom in source:
                fautifs.append(f"{fichier.name} nomme {nom}")

    for paquet in autres:
        for fichier in (racine / paquet).rglob("*.py"):
            if "graphics_scratch_root" in fichier.read_text(encoding="utf-8"):
                fautifs.append(f"{paquet}/{fichier.name} nomme la racine des figures")
            if (paquet, fichier.name) in exceptions_documentees:
                continue
            if "graphics" in _imports(fichier):
                fautifs.append(f"{paquet}/{fichier.name} importe le paquet graphique")

    assert not fautifs, f"les quatre temporaires doivent s'ignorer : {fautifs}"
