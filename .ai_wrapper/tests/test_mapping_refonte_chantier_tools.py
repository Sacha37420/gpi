"""Les deux outils MCP du chantier (lot 5, seconde moitié) : `map_chantier_construire`
et `map_chantier_executer`.

Suit le même principe que `test_mapping_operations.py`/`test_mapping_export.py` pour
la famille `map_*` existante (to_do §3.4 : « chaque outil exposé est appelé par le
chemin MCP réel ») :

* les scénarios qui exigent un contenu détaillé (texte, graphe, empreinte) appellent
  `_construire_chantier()` directement -- le même code que le corps de l'outil exécute
  via `asyncio.to_thread` -- parce que `call_tool()` rend un `CallToolResult` du SDK
  MCP, pas un `dict` nu, et qu'aucun test existant de ce dépôt n'introspecte cet objet ;
* au moins un scénario par outil passe par le **chemin MCP réel**
  (`build_server(runtime).call_tool(...)`), pour attraper un défaut qui vivrait dans le
  décorateur `@guarded` ou dans la validation pydantic des paramètres -- exactement ce
  que seize tests verts avaient manqué au lot PowerPoint cité par le to_do ;
* la validation est stubée par `AutoApproveGate`/`DenyAllGate`, comme
  `test_mapping_sources.py::test_un_refus_n_inscrit_rien`.

Sur données réelles (`tests/donnees/points_communes.geojson`, copiées dans le dossier
autorisé du test), jamais une géométrie fabriquée.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from aiw.approval.gate import DenyAllGate
from aiw.errors import MappingError
from aiw.mapping.chantier import Chantier, SortieChantier, SourceVecteur, construire
from aiw.runtime import Runtime
from aiw.security.paths import BACKUP_DIRNAME
from aiw.server import build_server
from aiw.tools.mapping_tools import _construire_chantier

_DONNEES = Path(__file__).resolve().parent / "donnees"
_COMMUNES = _DONNEES / "points_communes.geojson"
_CRS_FRANCE = "EPSG:2154"


@pytest.fixture
def communes_dans_l_espace(workspace: Path) -> Path:
    cible = workspace / "communes.geojson"
    shutil.copy(_COMMUNES, cible)
    return cible


def _etapes_centroide_tampon() -> list[dict[str, object]]:
    return [
        {
            "nom_sortie": "centres",
            "famille": "unaire",
            "operation": "centroide",
            "entrees": ["communes"],
        },
        {
            "nom_sortie": "zones",
            "famille": "unaire",
            "operation": "tampon",
            "entrees": ["centres"],
            "params": {"distance_m": 500.0},
        },
    ]


def _sources_communes() -> list[dict[str, object]]:
    return [{"nom": "communes", "chemin": "communes.geojson", "display_path": "communes.geojson"}]


# =============================================== map_chantier_construire : succes


def test_construire_deux_etapes_rend_texte_et_graphe(
    runtime: Runtime, communes_dans_l_espace: Path
) -> None:
    resultat = _construire_chantier(
        runtime,
        working_crs=_CRS_FRANCE,
        sources=_sources_communes(),
        sortie={"layer_id": "zones", "chemin": "zones.gpkg", "display_path": "zones.gpkg"},
        steps=_etapes_centroide_tampon(),
    )

    assert resultat["chantier_id"]
    assert "centroide(communes) -> centres" in resultat["texte"]
    assert "tampon(centres) -> zones" in resultat["texte"]
    assert "zones.gpkg" in resultat["texte"]
    assert len(resultat["empreinte"]) == 16

    graphe = resultat["graphe"]
    assert graphe is not None
    # 1 source + 2 etapes + 1 noeud de sortie.
    assert len(graphe["noeuds"]) == 4

    # Le chantier est reellement pose en registre, pret pour l'executer.
    construit = runtime.chantiers().get(resultat["chantier_id"])
    assert construit.empreinte == resultat["empreinte"]


def test_construire_zero_etapes_fonctionne(
    runtime: Runtime, communes_dans_l_espace: Path
) -> None:
    """Un chantier sans etape est valide : la sortie est une source telle quelle."""
    resultat = _construire_chantier(
        runtime,
        working_crs=_CRS_FRANCE,
        sources=_sources_communes(),
        sortie={
            "layer_id": "communes",
            "chemin": "communes_export.gpkg",
            "display_path": "communes_export.gpkg",
        },
        steps=None,
    )

    assert resultat["chantier_id"]
    assert "aucune — la sortie est une source, non transformée" in resultat["texte"]
    graphe = resultat["graphe"]
    assert graphe is not None
    # 1 source + 0 etape + 1 noeud de sortie.
    assert len(graphe["noeuds"]) == 2


async def test_construire_via_le_chemin_mcp_reel_reussit(
    runtime: Runtime, communes_dans_l_espace: Path
) -> None:
    """Au moins un appel par le vrai chemin MCP -- to_do §3.4."""
    resultat = await build_server(runtime).call_tool(
        "map_chantier_construire",
        {
            "working_crs": _CRS_FRANCE,
            "sources": _sources_communes(),
            "sortie": {
                "layer_id": "communes",
                "chemin": "export_mcp.gpkg",
                "display_path": "export_mcp.gpkg",
            },
        },
    )
    assert resultat


# =========================================== map_chantier_construire : refus


async def test_construire_chemin_source_hors_dossier_refuse(
    runtime: Runtime, communes_dans_l_espace: Path
) -> None:
    server = build_server(runtime)
    with pytest.raises(Exception, match="path_outside_workspace"):
        await server.call_tool(
            "map_chantier_construire",
            {
                "working_crs": _CRS_FRANCE,
                "sources": [
                    {
                        "nom": "communes",
                        "chemin": "../dehors.geojson",
                        "display_path": "dehors.geojson",
                    }
                ],
                "sortie": {
                    "layer_id": "communes",
                    "chemin": "sortie.gpkg",
                    "display_path": "sortie.gpkg",
                },
            },
        )


async def test_construire_chemin_sortie_hors_dossier_refuse(
    runtime: Runtime, communes_dans_l_espace: Path
) -> None:
    server = build_server(runtime)
    with pytest.raises(Exception, match="path_outside_workspace"):
        await server.call_tool(
            "map_chantier_construire",
            {
                "working_crs": _CRS_FRANCE,
                "sources": _sources_communes(),
                "sortie": {
                    "layer_id": "communes",
                    "chemin": "../dehors.gpkg",
                    "display_path": "dehors.gpkg",
                },
            },
        )


async def test_construire_type_source_inconnu_leve_mapping_error(
    runtime: Runtime, communes_dans_l_espace: Path
) -> None:
    server = build_server(runtime)
    with pytest.raises(Exception, match="mapping_error"):
        await server.call_tool(
            "map_chantier_construire",
            {
                "working_crs": _CRS_FRANCE,
                "sources": [
                    {
                        "nom": "communes",
                        "chemin": "communes.geojson",
                        "display_path": "communes.geojson",
                        "type": "vecteur3d",
                    }
                ],
                "sortie": {
                    "layer_id": "communes",
                    "chemin": "sortie.gpkg",
                    "display_path": "sortie.gpkg",
                },
            },
        )


async def test_construire_source_incomplete_leve_mapping_error(
    runtime: Runtime, communes_dans_l_espace: Path
) -> None:
    """Une clé obligatoire absente ('display_path') -- refus propre, jamais un
    `TypeError` brut remontant au modèle."""
    server = build_server(runtime)
    with pytest.raises(Exception, match="mapping_error"):
        await server.call_tool(
            "map_chantier_construire",
            {
                "working_crs": _CRS_FRANCE,
                "sources": [{"nom": "communes", "chemin": "communes.geojson"}],
                "sortie": {
                    "layer_id": "communes",
                    "chemin": "sortie.gpkg",
                    "display_path": "sortie.gpkg",
                },
            },
        )


# ============================================================ map_describe


def test_describe_rend_les_champs_reels_sans_aucune_valeur(
    runtime: Runtime, communes_dans_l_espace: Path
) -> None:
    """Les noms du producteur, le CRS, le compte -- et aucune coordonnee :
    une emprise rendue serait une emprise qu'on recopie en litteral."""
    detail = runtime.mapping().describe("communes.geojson")

    assert detail["kind"] == "vecteur"
    assert detail["n_features"] == 8
    assert detail["fields"], "les champs reels doivent etre rendus"
    assert all("source_name" in champ for champ in detail["fields"])
    assert detail["crs_declare"]
    assert "bounds" not in detail
    assert detail["plafonds"] == {
        "max_features": runtime.config.mapping.max_features,
        "chargeable": True,
        "depassements": [],
    }


def test_describe_annonce_le_refus_avant_le_chantier(
    runtime: Runtime, communes_dans_l_espace: Path
) -> None:
    """Le test prealable : le meme plafond que le chantier opposera, dit avant,
    avec le compte reel."""
    runtime.config.mapping.max_features = 3
    plafonds = runtime.mapping().describe("communes.geojson")["plafonds"]
    assert plafonds["chargeable"] is False
    assert "8 entités pour 3 autorisées" in plafonds["depassements"][0]


def test_describe_un_raster_sans_coordonnees(runtime: Runtime, workspace: Path) -> None:
    shutil.copy(_DONNEES / "copernicus_dem_wbm_n48_e002.tif", workspace / "masque.tif")
    detail = runtime.mapping().describe("masque.tif")
    assert detail["kind"] == "raster"
    assert detail["n_pixels"] == detail["width"] * detail["height"]
    assert detail["memory_bytes"] >= detail["n_pixels"]
    assert not {"grid", "origin_x", "origin_y", "bounds"} & set(detail)
    assert any("type_donnee" in w for w in detail["warnings"])
    assert detail["plafonds"]["chargeable"] is True


async def test_describe_par_le_chemin_mcp_reel_sans_rien_ecrire(
    runtime: Runtime, communes_dans_l_espace: Path, workspace: Path
) -> None:
    avant = sorted(p.name for p in workspace.rglob("*"))
    resultat = await build_server(runtime).call_tool(
        "map_describe", {"chemin": "communes.geojson"}
    )
    assert resultat
    assert sorted(p.name for p in workspace.rglob("*")) == avant
    assert not getattr(runtime.gate, "requests", []), "une lecture n'ouvre aucune fenetre"


async def test_describe_hors_du_dossier_refuse(runtime: Runtime) -> None:
    with pytest.raises(Exception, match="path_outside_workspace"):
        await build_server(runtime).call_tool("map_describe", {"chemin": "../x.geojson"})


# ================================================== map_chantier_executer


def _construit_via_l_outil(runtime: Runtime, destination_relative: str) -> dict[str, object]:
    return _construire_chantier(
        runtime,
        working_crs=_CRS_FRANCE,
        sources=_sources_communes(),
        sortie={
            "layer_id": "zones",
            "chemin": destination_relative,
            "display_path": destination_relative,
        },
        steps=_etapes_centroide_tampon(),
    )


async def test_executer_ecrit_le_fichier_et_capture_le_graphe_dans_la_fenetre(
    runtime: Runtime, communes_dans_l_espace: Path, workspace: Path
) -> None:
    prealable = _construit_via_l_outil(runtime, "zones.gpkg")
    destination = workspace / "zones.gpkg"
    assert not destination.exists()

    resultat = await build_server(runtime).call_tool(
        "map_chantier_executer",
        {"chantier_id": prealable["chantier_id"], "empreinte": prealable["empreinte"]},
    )
    assert resultat
    assert destination.exists()

    demandes = runtime.gate.requests  # type: ignore[attr-defined]
    assert len(demandes) == 1, "une ecriture, une fenetre"
    demande = demandes[0]
    assert demande.kind == "cartographie"
    assert demande.body == prealable["texte"]
    assert demande.graphe is not None
    assert demande.graphe == prealable["graphe"]

    # Le chantier execute ne se rejoue pas depuis le meme identifiant.
    with pytest.raises(MappingError, match="introuvable"):
        runtime.chantiers().get(prealable["chantier_id"])


async def test_executer_refus_n_ecrit_rien(
    runtime: Runtime, communes_dans_l_espace: Path, workspace: Path
) -> None:
    prealable = _construit_via_l_outil(runtime, "refuse.gpkg")
    destination = workspace / "refuse.gpkg"

    runtime.gate = DenyAllGate()
    with pytest.raises(Exception, match="approval_denied"):
        await build_server(runtime).call_tool(
            "map_chantier_executer",
            {"chantier_id": prealable["chantier_id"], "empreinte": prealable["empreinte"]},
        )
    assert not destination.exists()
    # Un refus explicite retire le chantier : il ne se rejoue pas contre l'avis
    # de l'utilisateur.
    with pytest.raises(MappingError, match="introuvable"):
        runtime.chantiers().get(prealable["chantier_id"])


class _GateQuiExpire(DenyAllGate):
    """La fenetre s'affiche et personne ne repond."""

    async def request(self, req):  # type: ignore[no-untyped-def]
        from aiw.approval.types import ApprovalDecision

        return ApprovalDecision(approved=False, backend="timeout", expire=True)


async def test_executer_une_fenetre_expiree_garde_le_chantier(
    runtime: Runtime, communes_dans_l_espace: Path, workspace: Path
) -> None:
    """Personne n'a rien decide : le chantier reste soumissible."""
    prealable = _construit_via_l_outil(runtime, "expire.gpkg")
    runtime.gate = _GateQuiExpire()
    with pytest.raises(Exception, match="approval_expired"):
        await build_server(runtime).call_tool(
            "map_chantier_executer",
            {"chantier_id": prealable["chantier_id"], "empreinte": prealable["empreinte"]},
        )
    assert not (workspace / "expire.gpkg").exists()
    assert runtime.chantiers().get(prealable["chantier_id"])


async def test_executer_remplace_apres_sauvegarde_et_le_dit(
    runtime: Runtime, communes_dans_l_espace: Path, workspace: Path
) -> None:
    """Un fichier existant n'est remplace qu'apres copie, et la fenetre dit
    REMPLACER : « Ecrire » sur un fichier qui existe fait valider une perte."""
    destination = workspace / "zones.gpkg"
    destination.write_bytes(b"releve anterieur")
    prealable = _construit_via_l_outil(runtime, "zones.gpkg")

    await build_server(runtime).call_tool(
        "map_chantier_executer",
        {"chantier_id": prealable["chantier_id"], "empreinte": prealable["empreinte"]},
    )

    demande = runtime.gate.requests[-1]  # type: ignore[attr-defined]
    assert demande.action.startswith("REMPLACER")
    assert "sauvegardé" in demande.body
    copies = list(runtime.guard().internal_dir(BACKUP_DIRNAME).glob("zones-*.gpkg"))
    assert [c.read_bytes() for c in copies] == [b"releve anterieur"]
    assert destination.read_bytes() != b"releve anterieur"


@pytest.mark.parametrize("cle", ["max_features", "max_pixels", "max_bytes", "default_resampling"])
async def test_un_plafond_ne_se_passe_pas_en_parametre(
    cle: str, runtime: Runtime, communes_dans_l_espace: Path
) -> None:
    """Un garde-fou que l'agent fixerait lui-meme n'en serait pas un."""
    source = {**_sources_communes()[0], cle: 10**12}
    with pytest.raises(Exception, match="configuration"):
        await build_server(runtime).call_tool(
            "map_chantier_construire",
            {
                "working_crs": _CRS_FRANCE,
                "sources": [source],
                "sortie": {"layer_id": "communes", "chemin": "s.gpkg", "display_path": "s.gpkg"},
            },
        )


def test_le_plafond_de_la_configuration_s_applique(
    runtime: Runtime, communes_dans_l_espace: Path
) -> None:
    """Le refus cite `mapping.max_features` : c'est donc lui qui doit regner."""
    runtime.config.mapping.max_features = 3
    with pytest.raises(Exception, match="max_features"):
        _construire_chantier(
            runtime,
            working_crs=_CRS_FRANCE,
            sources=_sources_communes(),
            sortie={"layer_id": "communes", "chemin": "s.gpkg", "display_path": "s.gpkg"},
            steps=None,
        )


async def test_executer_empreinte_perimee_refuse(
    runtime: Runtime, communes_dans_l_espace: Path, workspace: Path
) -> None:
    prealable = _construit_via_l_outil(runtime, "perimee.gpkg")
    destination = workspace / "perimee.gpkg"

    with pytest.raises(Exception, match="mapping_error"):
        await build_server(runtime).call_tool(
            "map_chantier_executer",
            {"chantier_id": prealable["chantier_id"], "empreinte": "0" * 16},
        )
    assert not destination.exists()


async def test_executer_chantier_id_inconnu_leve_mapping_error(runtime: Runtime) -> None:
    with pytest.raises(Exception, match="mapping_error"):
        await build_server(runtime).call_tool(
            "map_chantier_executer",
            {"chantier_id": "0123456789abcdef", "empreinte": "0" * 16},
        )


async def test_executer_deux_fois_le_meme_id_echoue_la_seconde_fois(
    runtime: Runtime, communes_dans_l_espace: Path, workspace: Path
) -> None:
    prealable = _construit_via_l_outil(runtime, "unique.gpkg")
    args = {"chantier_id": prealable["chantier_id"], "empreinte": prealable["empreinte"]}

    premier = await build_server(runtime).call_tool("map_chantier_executer", args)
    assert premier

    with pytest.raises(Exception, match="mapping_error"):
        await build_server(runtime).call_tool("map_chantier_executer", args)


# ============================================== Runtime : registre invalide


def test_runtime_invalide_le_registre_de_chantiers_au_changement_de_dossier(
    runtime: Runtime, communes_dans_l_espace: Path, workspace: Path, tmp_path: Path
) -> None:
    """Meme discipline que les autres controleurs (voir `runtime.py`, docstring
    de tete) : un `ChantierConstruit` deja en registre porte des chemins resolus
    contre l'ANCIEN dossier autorise, et ne doit pas survivre a son changement."""
    guard = runtime.guard()
    chantier = Chantier(
        working_crs=_CRS_FRANCE,
        sources=(
            SourceVecteur(
                nom="communes",
                chemin=communes_dans_l_espace,
                display_path="communes.geojson",
            ),
        ),
        sortie=SortieChantier(
            layer_id="communes",
            chemin=workspace / "sortie.gpkg",
            display_path="sortie.gpkg",
        ),
    )
    construit = construire(chantier, guard, project_dir=None)
    chantier_id = runtime.chantiers().enregistrer(construit)

    autre = tmp_path / "autre-atelier"
    autre.mkdir()
    runtime.set_workspace(autre)

    with pytest.raises(MappingError, match="introuvable"):
        runtime.chantiers().get(chantier_id)
