"""Les recettes : un travail valide, enregistre, rejoue sans agent.

Ce que ces tests tiennent :

- **tout chemin d'une recette est relatif au dossier autorise** : un chemin
  absolu passe par l'agent est ramene au relatif a l'enregistrement, et une
  recette qui en porte un est refusee a la lecture, avant tout calcul ;
- une recette n'est ecrite **qu'apres la validation**, dans le meme geste que
  le resultat ; un refus n'ecrit ni l'un ni l'autre ;
- un echec d'enregistrement de la recette **ne defait pas** le travail ;
- rejouer **reconstruit** le plan et repasse par la fenetre -- par l'outil MCP
  comme par la ligne de commande, qui ont des codes de sortie distincts ;
- chaque erreur dit ce qui est en cause : fichier, forme, parametre, ou la
  cause de la famille quand le plan ne se reconstruit plus.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from pptx import Presentation

from aiw import cli
from aiw.analysis import INSTALL_COMMAND, dependencies_available
from aiw.approval.gate import DenyAllGate
from aiw.config import Config
from aiw.errors import ConfigError, PathOutsideWorkspace
from aiw.recettes import format as fmt
from aiw.runtime import Runtime
from aiw.security import WorkspaceGuard
from aiw.server import build_server

RECETTE_DECK = "recettes/deck.powerpoint.recette.json"


# ======================================================================= outils


async def _appeler(runtime: Runtime, outil: str, arguments: dict[str, Any]) -> dict[str, Any]:
    resultat = await build_server(runtime).call_tool(outil, arguments)
    contenu = getattr(resultat, "content", None) or resultat[0]  # type: ignore[index]
    return json.loads(contenu[0].text)


def _notes(deck: Path) -> str:
    diapositive = Presentation(str(deck)).slides[0]
    if not diapositive.has_notes_slide:
        return ""
    return diapositive.notes_slide.notes_text_frame.text


def _poser_notes(deck: Path, texte: str) -> None:
    presentation = Presentation(str(deck))
    presentation.slides[0].notes_slide.notes_text_frame.text = texte
    presentation.save(str(deck))


@pytest.fixture
def deck(workspace: Path) -> Path:
    chemin = workspace / "deck.pptx"
    presentation = Presentation()
    presentation.slides.add_slide(presentation.slide_layouts[1]).shapes.title.text = "Titre"
    presentation.save(str(chemin))
    return chemin


def _recette_deck(texte: str = "Temoin", path: str = "deck.pptx") -> dict[str, Any]:
    return {
        "format": fmt.FORMAT,
        "version": fmt.VERSION,
        "famille": "powerpoint",
        "declaration": {
            "path": path,
            "etapes": [{"operation": "ecrire_notes", "slide_index": 0, "text": texte}],
        },
    }


def _deposer(workspace: Path, recette: dict[str, Any], chemin: str = RECETTE_DECK) -> str:
    fichier = workspace / chemin
    fichier.parent.mkdir(parents=True, exist_ok=True)
    fichier.write_text(json.dumps(recette), encoding="utf-8")
    return chemin


async def _jouer_plan(runtime: Runtime, path: str, texte: str = "Temoin") -> dict[str, Any]:
    ajout = await _appeler(
        runtime,
        "pptx_plan_add",
        {"path": path, "etapes": [{"operation": "ecrire_notes", "slide_index": 0, "text": texte}]},
    )
    return await _appeler(runtime, "pptx_plan_run", {"plan_id": ajout["plan_id"]})


def _runtime_sous(gate: Any, config: Config, tmp_path: Path, monkeypatch) -> Runtime:  # type: ignore[no-untyped-def]
    monkeypatch.setenv("AIW_HOME", str(tmp_path / "aiw-home"))
    monkeypatch.setenv("AIW_CONFIG", str(tmp_path / "aiw-home" / "config.json"))
    return Runtime(config=config, gate=gate)


# ============================================================ chemins relatifs


@pytest.mark.parametrize(
    "chemin",
    ["C:\\donnees\\a.csv", "C:a.csv", "/etc/passwd", "\\\\serveur\\partage\\a.csv"],
)
def test_un_chemin_absolu_est_refuse(chemin: str) -> None:
    with pytest.raises(fmt.RecetteError, match="absolu"):
        fmt.verifier_relatif(chemin, "sources[0].chemin")


@pytest.mark.parametrize(
    ("chemin", "motif"),
    [("../hors.csv", r"\.\."), ("a/../../b.csv", r"\.\."), ("~/a.csv", "profil"),
     ("https://exemple.org/a.csv", "URL"), ("", "relatif"), ("   ", "relatif")],
)
def test_un_chemin_qui_sort_est_refuse(chemin: str, motif: str) -> None:
    with pytest.raises(fmt.RecetteError, match=motif):
        fmt.verifier_relatif(chemin, "sortie.chemin")


def test_un_chemin_relatif_est_ecrit_avec_des_barres_obliques() -> None:
    assert fmt.verifier_relatif("donnees\\mars\\a.csv", "x") == "donnees/mars/a.csv"
    assert fmt.verifier_relatif("rapport.html", "x") == "rapport.html"


def test_la_normalisation_ramene_un_absolu_du_dossier_au_relatif(
    guard: WorkspaceGuard, workspace: Path
) -> None:
    declaration = {
        "sources": [{"nom": "m", "chemin": str(workspace / "sous-dossier" / "a.csv")}],
        "etapes": [],
        "sortie": {"rapport": {"chemin": str(workspace / "r.html"), "display_path": "r"}},
    }
    normalisee = fmt.normaliser(guard, "analyse", declaration)
    assert normalisee["sources"][0]["chemin"] == "sous-dossier/a.csv"
    assert normalisee["sortie"]["rapport"]["chemin"] == "r.html"
    # L'original n'est pas touche : c'est une copie.
    assert declaration["sources"][0]["chemin"] == str(workspace / "sous-dossier" / "a.csv")


def test_la_normalisation_refuse_un_chemin_hors_du_dossier_avec_son_code(
    guard: WorkspaceGuard, outside: Path
) -> None:
    declaration = {"path": str(outside / "x.pptx"), "etapes": []}
    with pytest.raises(PathOutsideWorkspace, match=r"^path : "):
        fmt.normaliser(guard, "powerpoint", declaration)


def test_la_normalisation_couvre_les_images_d_un_plan_powerpoint(
    guard: WorkspaceGuard, workspace: Path
) -> None:
    declaration = {
        "path": "deck.pptx",
        "etapes": [{"operation": "ajouter_image", "image_path": str(workspace / "logo.png")}],
    }
    assert fmt.normaliser(guard, "powerpoint", declaration)["etapes"][0]["image_path"] == "logo.png"


def test_le_dossier_des_recettes_doit_etre_relatif() -> None:
    for dossier in ("C:\\recettes", "/recettes", "../recettes", "~/recettes", ""):
        config = Config()
        config.recettes.dossier = dossier
        with pytest.raises(ConfigError, match="recettes.dossier"):
            config.validate()
    config = Config()
    config.recettes.dossier = "travaux/recettes"
    config.validate()


# ================================================================= forme lue


@pytest.mark.parametrize(
    ("modification", "motif"),
    [
        ({"format": "autre"}, "n'est pas une recette aiw"),
        ({"version": 99}, "version 99"),
        ({"famille": "excel"}, "famille 'excel' inconnue"),
        ({"declaration": []}, "'declaration' doit etre un objet"),
        ({"declaration": {"path": "deck.pptx"}}, "n'a pas etapes"),
        ({"declaration": {"path": "deck.pptx", "etapes": [], "x": 1}}, "inconnue"),
        ({"declaration": {"path": "C:\\deck.pptx", "etapes": []}}, "path.*absolu"),
        ({"controle": [1]}, "'controle' doit etre un objet"),
    ],
)
def test_une_recette_malformee_est_refusee_en_disant_pourquoi(
    modification: dict[str, Any], motif: str
) -> None:
    with pytest.raises(fmt.RecetteError, match=motif):
        fmt.depuis_dict({**_recette_deck(), **modification})


def test_un_json_invalide_donne_sa_ligne(guard: WorkspaceGuard, workspace: Path) -> None:
    fichier = workspace / "recettes" / "casse.powerpoint.recette.json"
    fichier.parent.mkdir()
    fichier.write_text('{\n  "format": "aiw-recette",\n  oups\n}', encoding="utf-8")
    with pytest.raises(fmt.RecetteError, match="ligne 3"):
        fmt.lire(guard, "recettes/casse.powerpoint.recette.json")


def test_le_fichier_de_recette_se_designe_en_relatif(
    guard: WorkspaceGuard, workspace: Path
) -> None:
    _deposer(workspace, _recette_deck())
    assert fmt.lire(guard, RECETTE_DECK).famille == "powerpoint"
    with pytest.raises(fmt.RecetteError, match="absolu"):
        fmt.lire(guard, str(workspace / RECETTE_DECK))
    with pytest.raises(fmt.RecetteError, match=r"\.recette\.json"):
        fmt.lire(guard, "notes.txt")
    with pytest.raises(fmt.RecetteError, match="n'existe pas"):
        fmt.lire(guard, "recettes/absente.analyse.recette.json")


def test_une_source_inconnue_liste_les_sources_remplacables() -> None:
    recette = fmt.Recette(
        famille="analyse",
        declaration={
            "sources": [{"nom": "releves", "chemin": "mars.csv", "display_path": "mars.csv"}],
            "etapes": [],
            "sortie": {"rapport": {"chemin": "r.html", "display_path": "r.html"}},
        },
    )
    with pytest.raises(fmt.RecetteError, match="Sources remplacables : releves"):
        fmt.parametrer(recette, sources={"mesures": "avril.csv"})
    declaration = fmt.parametrer(recette, sources={"releves": "avril.csv"}, sortie="avril.html")
    assert declaration["sources"][0] == {
        "nom": "releves", "chemin": "avril.csv", "display_path": "avril.csv"
    }
    assert declaration["sortie"]["rapport"]["chemin"] == "avril.html"
    # La recette elle-meme n'est pas modifiee.
    assert recette.declaration["sources"][0]["chemin"] == "mars.csv"
    with pytest.raises(fmt.RecetteError, match="extension"):
        fmt.parametrer(recette, sortie="avril.csv")
    with pytest.raises(fmt.RecetteError, match="absolu"):
        fmt.parametrer(recette, sources={"releves": "D:\\avril.csv"})


# ======================================================== enregistrement (pptx)


async def test_un_plan_joue_ecrit_sa_recette_en_relatif(
    runtime: Runtime, deck: Path, workspace: Path
) -> None:
    # Un chemin absolu, que le gardien accepte : la recette doit le ramener au relatif.
    resultat = await _jouer_plan(runtime, str(deck))
    assert _notes(deck) == "Temoin"
    assert resultat["recette"]["enregistree"] is True
    assert resultat["recette"]["chemin"] == RECETTE_DECK
    assert resultat["recette"]["rejouer"] == f"aiw recette rejouer {RECETTE_DECK}"

    brut = json.loads((workspace / RECETTE_DECK).read_text(encoding="utf-8"))
    assert brut["format"] == "aiw-recette" and brut["famille"] == "powerpoint"
    assert brut["declaration"]["path"] == "deck.pptx"
    assert brut["declaration"]["etapes"][0]["operation"] == "ecrire_notes"
    assert brut["origine"] == "pptx_plan_run"
    assert workspace.name not in json.dumps(brut), "un chemin absolu a fui dans la recette"
    assert len(runtime.declarations()) == 0


async def test_la_fenetre_annonce_la_recette(runtime: Runtime, deck: Path) -> None:
    vues: list[Any] = []
    approuver = runtime.gate.require

    async def espion(request):  # type: ignore[no-untyped-def]
        vues.append(request)
        return await approuver(request)

    runtime.gate.require = espion  # type: ignore[method-assign]
    await _jouer_plan(runtime, deck.name)
    lignes = dict(vues[-1].details)
    assert RECETTE_DECK in lignes["Recette"]


async def test_une_seconde_execution_sauvegarde_l_ancienne_recette(
    runtime: Runtime, deck: Path, workspace: Path
) -> None:
    await _jouer_plan(runtime, deck.name, "Un")
    resultat = await _jouer_plan(runtime, deck.name, "Deux")
    assert resultat["recette"]["backup"].startswith(".aiw-backups/")
    assert (workspace / resultat["recette"]["backup"]).is_file()
    brut = json.loads((workspace / RECETTE_DECK).read_text(encoding="utf-8"))
    assert brut["declaration"]["etapes"][0]["text"] == "Deux"


async def test_un_refus_n_ecrit_ni_le_travail_ni_la_recette(
    config: Config, tmp_path: Path, workspace: Path, deck: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    runtime = _runtime_sous(DenyAllGate(), config, tmp_path, monkeypatch)
    with pytest.raises(Exception, match="approval_denied"):
        await _jouer_plan(runtime, deck.name)
    assert _notes(deck) == ""
    assert not (workspace / "recettes").exists()
    assert len(runtime.declarations()) == 0


async def test_un_echec_d_enregistrement_ne_defait_pas_le_travail(
    runtime: Runtime, deck: Path, workspace: Path
) -> None:
    # Un fichier a la place du dossier : la recette ne peut pas s'y ecrire.
    (workspace / "recettes").write_text("occupe", encoding="utf-8")
    resultat = await _jouer_plan(runtime, deck.name)
    assert resultat["ok"] is True
    assert _notes(deck) == "Temoin"
    assert resultat["recette"]["enregistree"] is False
    assert resultat["recette"]["erreur"]
    assert "seule sa recette manque" in resultat["recette"]["a_faire"]


async def test_l_enregistrement_se_coupe_dans_la_configuration(
    runtime: Runtime, deck: Path, workspace: Path
) -> None:
    runtime.config.recettes.enregistrer = False
    resultat = await _jouer_plan(runtime, deck.name)
    assert "recette" not in resultat
    assert not (workspace / "recettes").exists()


async def test_un_changement_de_dossier_oublie_les_declarations(
    runtime: Runtime, deck: Path, tmp_path: Path
) -> None:
    await _appeler(
        runtime,
        "pptx_plan_add",
        {"path": deck.name, "etapes": [{"operation": "ecrire_notes", "slide_index": 0, "text": "x"}]},
    )
    assert len(runtime.declarations()) == 1
    autre = tmp_path / "autre"
    autre.mkdir()
    runtime.set_workspace(autre)
    assert len(runtime.declarations()) == 0


# ================================================================== rejouer


async def test_rejouer_reconstruit_et_ecrit(
    runtime: Runtime, deck: Path, workspace: Path
) -> None:
    await _jouer_plan(runtime, deck.name)
    _poser_notes(deck, "Modifie a la main")

    resultat = await _appeler(runtime, "recette_rejouer", {"chemin": RECETTE_DECK})
    assert _notes(deck) == "Temoin"
    assert resultat["recette"] == {
        "chemin": RECETTE_DECK, "rejouee": True, "famille": "powerpoint", "ecarts": []
    }
    assert "approval" in resultat
    # Le rejeu n'ecrit pas de nouvelle recette.
    assert not list((workspace / ".aiw-backups").glob("*.recette.json"))


async def test_rejouer_ailleurs(runtime: Runtime, deck: Path, workspace: Path) -> None:
    copie = workspace / "copie.pptx"
    copie.write_bytes(deck.read_bytes())
    _deposer(workspace, _recette_deck("Sur la copie"))
    await _appeler(
        runtime, "recette_rejouer", {"chemin": RECETTE_DECK, "sortie": "copie.pptx"}
    )
    assert _notes(copie) == "Sur la copie"
    assert _notes(deck) == ""


async def test_un_refus_au_rejeu_abandonne_le_plan(
    config: Config, tmp_path: Path, workspace: Path, deck: Path, monkeypatch
) -> None:  # type: ignore[no-untyped-def]
    runtime = _runtime_sous(DenyAllGate(), config, tmp_path, monkeypatch)
    _deposer(workspace, _recette_deck())
    with pytest.raises(Exception, match="approval_denied"):
        await _appeler(runtime, "recette_rejouer", {"chemin": RECETTE_DECK})
    assert _notes(deck) == ""
    assert runtime.powerpoint().plans.identifiants == []


async def test_un_plan_qui_ne_se_reconstruit_plus_dit_la_cause_de_la_famille(
    runtime: Runtime, deck: Path, workspace: Path
) -> None:
    recette = _recette_deck()
    recette["declaration"]["etapes"][0]["slide_index"] = 7
    _deposer(workspace, recette)
    with pytest.raises(Exception, match=r"recette_error.*document_error") as refus:
        await _appeler(runtime, "recette_rejouer", {"chemin": RECETTE_DECK})
    assert "n'a pas pu etre reconstruite" in str(refus.value)
    assert runtime.powerpoint().plans.identifiants == []


async def test_une_etape_retouchee_a_la_main_repasse_par_le_schema(
    runtime: Runtime, deck: Path, workspace: Path
) -> None:
    recette = _recette_deck()
    recette["declaration"]["etapes"][0]["operation"] = "effacer_tout"
    _deposer(workspace, recette)
    with pytest.raises(Exception, match="Etapes PowerPoint invalides"):
        await _appeler(runtime, "recette_rejouer", {"chemin": RECETTE_DECK})


async def test_lister_montre_les_recettes_lisibles_et_les_autres(
    runtime: Runtime, deck: Path, workspace: Path
) -> None:
    rendu = await _appeler(runtime, "recette_lister", {})
    assert rendu["recettes"] == [] and "note" in rendu

    await _jouer_plan(runtime, deck.name)
    (workspace / "recettes" / "casse.analyse.recette.json").write_text("{", encoding="utf-8")
    rendu = await _appeler(runtime, "recette_lister", {})
    par_chemin = {r["chemin"]: r for r in rendu["recettes"]}
    assert par_chemin[RECETTE_DECK]["lisible"] is True
    assert par_chemin[RECETTE_DECK]["sortie"] == "deck.pptx"
    assert par_chemin["recettes/casse.analyse.recette.json"]["lisible"] is False
    assert "JSON invalide" in par_chemin["recettes/casse.analyse.recette.json"]["erreur"]


# ======================================================== ligne de commande


@pytest.fixture
def ligne_de_commande(monkeypatch):  # type: ignore[no-untyped-def]
    """`aiw` avec le runtime du test : dossier autorise et portail compris."""

    def brancher(runtime: Runtime) -> None:
        monkeypatch.setattr(cli, "Runtime", lambda: runtime)

    return brancher


def test_la_ligne_de_commande_rejoue_sans_agent(
    runtime: Runtime, deck: Path, workspace: Path, ligne_de_commande, capsys
) -> None:  # type: ignore[no-untyped-def]
    ligne_de_commande(runtime)
    _deposer(workspace, _recette_deck("Par la ligne de commande"))

    assert cli.main(["recette", "lister"]) == 0
    assert RECETTE_DECK in capsys.readouterr().out

    assert cli.main(["recette", "montrer", RECETTE_DECK]) == 0
    assert "powerpoint" in capsys.readouterr().out

    assert cli.main(["recette", "rejouer", RECETTE_DECK]) == 0
    assert "Ecrit : deck.pptx" in capsys.readouterr().out
    assert _notes(deck) == "Par la ligne de commande"
    journal = [e for e in runtime.audit.tail(10) if e.get("tool") == "cli:recette_rejouer"]
    assert journal and journal[-1]["status"] == "ok"


def test_la_ligne_de_commande_a_des_codes_de_sortie_distincts(
    config: Config, tmp_path: Path, workspace: Path, deck: Path, monkeypatch, capsys
) -> None:  # type: ignore[no-untyped-def]
    runtime = _runtime_sous(DenyAllGate(), config, tmp_path, monkeypatch)
    monkeypatch.setattr(cli, "Runtime", lambda: runtime)
    _deposer(workspace, _recette_deck())

    assert cli.main(["recette", "rejouer", RECETTE_DECK]) == cli.SORTIE_REFUSEE
    assert "rien n'a ete ecrit" in capsys.readouterr().out

    assert cli.main(["recette", "rejouer", str(workspace / RECETTE_DECK)]) == 2
    assert "recette_error" in capsys.readouterr().out

    assert cli.main(["recette", "rejouer", RECETTE_DECK, "--source", "sans-egal"]) == 2
    assert "NOM=CHEMIN" in capsys.readouterr().out

    assert cli.main(["recette", "rejouer", RECETTE_DECK, "--source", "x=a.csv"]) == 2
    assert "Sources remplacables : aucune" in capsys.readouterr().out
    assert _notes(deck) == ""


# ================================================================== analyse

avec_analyse = pytest.mark.skipif(
    not dependencies_available(), reason=f"extra `analysis` absent : {INSTALL_COMMAND}"
)


def _ecrire_essai(chemin: Path, pente: float = 2.0, n: int = 80) -> None:
    import numpy as np

    rng = np.random.default_rng(20260930)
    x = rng.uniform(1.0, 10.0, n)
    y = pente * x + 0.1 * rng.normal(size=n)
    lignes = ["x;y"] + [f"{a:.6f};{b:.6f}" for a, b in zip(x, y, strict=True)]
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text("\n".join(lignes) + "\n", encoding="utf-8")


@avec_analyse
async def test_un_plan_d_analyse_se_rejoue_sur_d_autres_donnees(
    runtime: Runtime, workspace: Path
) -> None:
    runtime.config.analysis.max_terms = 1
    runtime.config.analysis.cv_folds = 2
    runtime.config.analysis.cv_repeats = 1
    mars = workspace / "donnees" / "mars.csv"
    _ecrire_essai(mars)
    construit = await _appeler(
        runtime,
        "analysis_plan_construire",
        {
            "sources": [
                {"nom": "releves", "chemin": str(mars), "display_path": "mars", "spec": {}}
            ],
            "etapes": [
                {
                    "nom_sortie": "modele",
                    "domaine": "regression",
                    "operation": "regress",
                    "entrees": ["releves"],
                    "params": {"target": "y", "functions": ["id"]},
                }
            ],
            "sortie": {"rapport": {"chemin": "rapports/mars.html", "display_path": "mars"}},
        },
    )
    resultat = await _appeler(
        runtime,
        "analysis_plan_executer",
        {"plan_id": construit["plan_id"], "empreinte": construit["empreinte"]},
    )
    chemin_recette = "recettes/mars.analyse.recette.json"
    assert resultat["recette"]["chemin"] == chemin_recette
    brut = json.loads((workspace / chemin_recette).read_text(encoding="utf-8"))
    assert brut["declaration"]["sources"][0]["chemin"] == "donnees/mars.csv"
    assert brut["declaration"]["sortie"]["rapport"]["chemin"] == "rapports/mars.html"
    assert brut["controle"]["empreinte"] == construit["empreinte"]
    assert brut["controle"]["sources"][0]["empreinte"]

    # Rejeu sur le mois suivant, vers un autre rapport.
    _ecrire_essai(workspace / "donnees" / "avril.csv", pente=3.0)
    rejeu = await _appeler(
        runtime,
        "recette_rejouer",
        {
            "chemin": chemin_recette,
            "sources": {"releves": "donnees/avril.csv"},
            "sortie": "rapports/avril.html",
        },
    )
    assert (workspace / "rapports" / "avril.html").is_file()
    assert rejeu["recette"]["ecarts"] == [
        "source 'releves' remplacee : donnees/mars.csv -> donnees/avril.csv"
    ]

    # Rejeu sur une source modifiee en place : c'est dit, pas refuse.
    _ecrire_essai(mars, pente=5.0)
    rejeu = await _appeler(runtime, "recette_rejouer", {"chemin": chemin_recette})
    assert rejeu["recette"]["ecarts"] == [
        "source 'releves' modifiee depuis la recette (donnees/mars.csv)"
    ]
    assert len(runtime.analysis_plans()) == 0


@avec_analyse
async def test_une_source_disparue_est_une_erreur_de_reconstruction(
    runtime: Runtime, workspace: Path
) -> None:
    _deposer(
        workspace,
        {
            "format": fmt.FORMAT,
            "version": fmt.VERSION,
            "famille": "analyse",
            "declaration": {
                "sources": [{"nom": "r", "chemin": "absent.csv", "display_path": "absent"}],
                "etapes": [
                    {
                        "nom_sortie": "modele",
                        "domaine": "regression",
                        "operation": "regress",
                        "entrees": ["r"],
                        "params": {"target": "y", "functions": ["id"]},
                    }
                ],
                "sortie": {"rapport": {"chemin": "r.html", "display_path": "r"}},
            },
        },
        "recettes/r.analyse.recette.json",
    )
    with pytest.raises(Exception, match="n'a pas pu etre reconstruite") as refus:
        await _appeler(runtime, "recette_rejouer", {"chemin": "recettes/r.analyse.recette.json"})
    assert "absent.csv" in str(refus.value)
    assert not (workspace / "r.html").exists()
