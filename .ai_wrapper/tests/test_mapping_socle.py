"""Socle du module cartographique : l'interdit de geometrie, les dependances, l'etat.

Ce que ces tests garantissent, et qui ne doit jamais regresser :

* aucun outil `map_*` n'accepte une donnee geometrique en parametre -- c'est la
  regle qui prime sur toutes les autres, et elle est verifiee sur les schemas
  JSON reellement enregistres, pas sur des docstrings ;
* la passerelle demarre sans les bibliotheques geospatiales, et `map_status`
  repond quand meme ;
* `map_status` n'annonce que des outils qui existent vraiment ;
* le controleur (`aiw.controllers.mapping`) ne calcule rien et n'ouvre jamais
  de fenetre lui-meme -- seul `map_chantier_executer` le fait, et c'est verifie
  sur le code, pas sur une promesse.

Depuis la bascule vers le chantier (to_do_map_refonte.md §7, lot 6), ce
fichier ne teste plus le registre de sources distantes, l'execution nommee
par `run_id` ni le rendu de carte de controle : ces capacites ont disparu
avec les dix-sept outils qu'elles portaient (arbitrage n°2, tranche par
l'utilisateur le 2026-09-24). Les tests qui suivent portent sur ce qui reste
et sur ce qui l'a remplace.
"""

from __future__ import annotations

import ast
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import aiw
from aiw.config import Config, MappingConfig
from aiw.controllers.mapping import AVAILABLE_TOOLS, MappingController
from aiw.errors import FeatureDisabled
from aiw.mapping.primitives import (
    INSTALL_COMMAND,
    MAPPING_DEPENDENCIES,
    PROJ_ENV_VARS,
    dependencies_available,
    loaded_gdal,
    loaded_proj,
    missing_dependencies,
    pin_proj_data,
    proj_conflict,
    require_deps,
    wheel_data_dirs,
)
from aiw.runtime import Runtime
from aiw.security import WorkspaceGuard
from aiw.server import build_server

# --------------------------------------------------- interdit de geometrie (2.2)

#: Noms de parametres par lesquels une geometrie, une coordonnee ou une matrice
#: de valeurs pourrait entrer dans le module. Le modele designe la donnee, il ne
#: la fournit pas : une couche nait d'une source ou d'une operation sur des
#: couches existantes, jamais d'un parametre d'outil.
NOMS_INTERDITS = frozenset(
    {
        "geometry",
        "geojson",
        "wkt",
        "coordinates",
        "coords",
        "feature",
        "features",
        "shape",
        "geom",
        "latitude",
        "longitude",
        "lat",
        "lon",
        "x",
        "y",
        "easting",
        "northing",
        "array",
        "pixels",
        "matrice",
        "bande_valeurs",
        "grille_valeurs",
    }
)

#: Seules structures autorisees a recevoir un objet ou une liste. Toute autre
#: forme libre serait une porte ouverte : un `dict` sans schema accepte
#: exactement ce que ce module refuse.
#:
#: `sources`, `sortie` et `steps` (map_chantier_construire) suivent ce
#: principe : chaque cle qu'ils portent (chemin, nom, role, type, CRS,
#: famille, operation, entrees, params...) est depliee et validee par
#: `SourceVecteur`/`SourceRaster`/`EtapeChantier`/`SortieChantier`
#: (dataclasses figees, `__post_init__` deja teste) des la construction du
#: chantier -- un champ inconnu ou mal type y leve avant tout calcul. Aucun
#: des trois ne porte jamais de geometrie, de coordonnee ni de valeur de
#: pixel : ils ne portent que des chemins (deja resolus par le gardien de
#: l'utilisateur avant d'atteindre ces dataclasses), des noms et des CRS.
STRUCTURES_AUTORISEES = frozenset({"sources", "sortie", "steps"})


def _schema(outil: Any) -> dict[str, Any]:
    """Schema JSON d'un outil, quelle que soit la generation du SDK MCP.

    Le SDK 2.0 a renomme `inputSchema` en `input_schema` ; le paquet supporte les
    deux (voir `aiw.mcp_compat`), le test aussi.
    """
    schema = getattr(outil, "input_schema", None)
    if schema is None:
        schema = outil.inputSchema
    return schema


def _noms_de_champs(noeud: Any) -> Iterator[str]:
    """Tous les noms de champs du schema, imbrications et `$defs` compris.

    Le controle ne s'arrete pas au premier niveau : une geometrie glissee dans
    une sous-structure entrerait tout aussi bien.
    """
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
            # Et on **descend** : un `list[dict[str, Any]]` portait bien un
            # `type` sur ses `items`, mais cet objet-la n'avait ni `properties`
            # ni `additionalProperties` typees. La structure libre passait donc
            # d'un cran plus bas, et la garde etait plus faible que l'invariant
            # que `README.md` lui prete.
            if _est_structure_libre(items):
                return True
    return False


async def test_aucun_outil_map_n_accepte_de_donnee_geometrique(runtime: Runtime) -> None:
    """L'interdit n1 du module, verrouille par la forme des outils.

    Une consigne en langage naturel se contourne ; une signature qui n'a pas le
    parametre, non. C'est le seul garde-fou qui survive a une relecture
    distraite six mois plus tard, et il vaut plus que trois paragraphes de
    docstring : il echoue le jour ou quelqu'un ajoute « juste pour depanner » un
    parametre qui accepte du GeoJSON, du WKT ou une liste de coordonnees.
    """
    outils = [t for t in await build_server(runtime).list_tools() if t.name.startswith("map_")]
    assert outils, "aucun outil map_* enregistre : ce test n'a rien verifie."

    fautes: list[str] = []
    for outil in outils:
        schema = _schema(outil)
        for nom in _noms_de_champs(schema):
            if nom.lower() in NOMS_INTERDITS:
                fautes.append(
                    f"{outil.name} : le champ '{nom}' laisserait le modele fournir une "
                    "donnee geometrique. Elle doit se designer, pas se saisir."
                )
        for nom, prop in (schema.get("properties") or {}).items():
            if nom in STRUCTURES_AUTORISEES or not isinstance(prop, dict):
                continue
            if _est_structure_libre(prop):
                fautes.append(
                    f"{outil.name} : le parametre '{nom}' accepte un objet ou une liste "
                    "sans schema contraint ; il accepterait donc une geometrie."
                )

    assert not fautes, "interdits de geometrie franchis :\n" + "\n".join(fautes)


# ------------------------------------------------------------------ dependances


@pytest.fixture
def controller(guard: WorkspaceGuard) -> MappingController:
    return MappingController(MappingConfig(), guard)


def test_l_extra_est_nomme_par_sa_commande_exacte() -> None:
    """C'est cette commande que l'utilisateur va lancer : elle ne s'approxime pas."""
    assert INSTALL_COMMAND == 'pip install -e ".[mapping]"'


def test_les_cinq_bibliotheques_sont_declarees() -> None:
    assert [distribution for _, distribution in MAPPING_DEPENDENCIES] == [
        "geopandas",
        "shapely",
        "pyproj",
        "pyogrio",
        "rasterio",
    ]


def test_les_absentes_sont_nommees_par_leur_distribution() -> None:
    """Un message qui citerait le module et non la distribution enverrait vers un
    `pip install` qui n'installe pas ce qu'il faut."""
    connues = {distribution for _, distribution in MAPPING_DEPENDENCIES}
    assert set(missing_dependencies()) <= connues


def test_require_deps_dit_comment_installer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "aiw.mapping.primitives.missing_dependencies", lambda: ["pyproj", "rasterio"]
    )
    with pytest.raises(FeatureDisabled) as exc:
        require_deps()
    assert "pyproj, rasterio" in exc.value.message
    assert INSTALL_COMMAND in exc.value.message
    assert "autres familles" in (exc.value.hint or "")


def test_require_deps_passe_quand_tout_est_la(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("aiw.mapping.primitives.missing_dependencies", lambda: [])
    require_deps()
    assert dependencies_available() is True


def test_la_gdal_chargee_est_dite_pour_les_deux_roues() -> None:
    """Premier renseignement demande quand une installation part de travers."""
    gdal = loaded_gdal()
    assert set(gdal) == {"pyogrio", "rasterio"}
    assert all(isinstance(valeur, str) and valeur for valeur in gdal.values())


def test_la_base_proj_utilisee_est_dite() -> None:
    """Le deuxieme renseignement, et le plus difficile a deviner.

    Une base PROJ posee par PostGIS ou QGIS detourne pyproj **et** le GDAL de
    rasterio vers un `proj.db` d'une autre version, et l'erreur qui en resulte
    parle de `DATABASE.LAYOUT.VERSION.MINOR` sans jamais nommer la cause.
    """
    origines = loaded_proj()
    assert {"embarquees", "environnement", "neutralisees"} <= set(origines)
    assert set(PROJ_ENV_VARS) == set(origines["environnement"])


def test_une_base_exterieure_est_retiree_du_processus(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Le verrou : une variable hostile ne franchit pas la porte.

    C'est le pendant, pour les donnees de reference, de la regle qui interdit au
    modele d'ecrire un code EPSG de memoire. Laisser l'environnement choisir la
    base qui repond reviendrait a laisser quelqu'un d'autre definir ce que
    `EPSG:2154` veut dire -- et une base d'une version compatible mais differente
    decalerait la couche de quelques metres, partout, sans rien dire.
    """
    hostile = r"C:\Program Files\PostgreSQL\18\share\contrib\postgis\proj"
    monkeypatch.setenv("PROJ_LIB", hostile)
    monkeypatch.setenv("GDAL_DATA", r"C:\Program Files\PostgreSQL\18\gdal-data")

    retirees = pin_proj_data()

    assert retirees["PROJ_LIB"] == hostile
    assert "GDAL_DATA" in retirees
    assert os.environ.get("PROJ_LIB") is None
    assert os.environ.get("GDAL_DATA") is None


def test_une_base_livree_avec_une_roue_n_est_pas_retiree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On retire ce qui est etranger, on n'impose rien : une base legitime reste."""
    livrees = wheel_data_dirs()
    if not livrees:
        pytest.skip("aucune roue geospatiale installee : rien a comparer")

    legitime = next(iter(livrees.values()))
    monkeypatch.setenv("PROJ_DATA", legitime)
    assert "PROJ_DATA" not in pin_proj_data()
    assert os.environ.get("PROJ_DATA") == legitime


def test_ce_qui_a_ete_retire_est_dit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Le module se protege, il ne se cache pas.

    Sans ce message, personne ne comprendrait pourquoi son terminal et la
    passerelle ne voient pas la meme base.
    """
    monkeypatch.setenv("PROJ_LIB", r"C:\ailleurs\proj")
    pin_proj_data()
    alerte = proj_conflict()
    assert "PROJ_LIB" in alerte
    assert "ecartees" in alerte


def test_aucun_import_lourd_au_niveau_module() -> None:
    """La passerelle doit demarrer sans geopandas : verifie sur la source.

    Plus solide qu'un controle de `sys.modules`, qu'un autre test pourrait
    polluer en important shapely de son cote.
    """
    lourds = {"geopandas", "shapely", "pyproj", "pyogrio", "rasterio", "fiona", "osgeo"}
    fautifs: list[str] = []
    for fichier in Path(aiw.__file__).parent.rglob("*.py"):
        arbre = ast.parse(fichier.read_text(encoding="utf-8"), filename=str(fichier))
        for noeud in arbre.body:  # niveau module uniquement
            noms: list[str] = []
            if isinstance(noeud, ast.Import):
                noms = [alias.name for alias in noeud.names]
            elif isinstance(noeud, ast.ImportFrom) and noeud.module:
                noms = [noeud.module]
            for nom in noms:
                if nom.split(".")[0] in lourds:
                    fautifs.append(f"{fichier.name}: {nom}")
    assert not fautifs, f"import lourd au niveau module : {fautifs}"


# --------------------------------------------------------------- configuration


def test_valeurs_par_defaut_presentes() -> None:
    mapping = Config().mapping
    assert mapping.enabled is True
    assert mapping.default_crs == "EPSG:2154"


# ------------------------------------------------------------------ controleur


def test_status_repond_meme_sans_dependances(
    controller: MappingController, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("aiw.controllers.mapping.missing_dependencies", lambda: ["pyproj"])
    etat = controller.status()
    assert etat["dependencies"]["installed"] is False
    assert etat["dependencies"]["install_command"] == INSTALL_COMMAND
    assert any("pyproj" in avertissement for avertissement in etat["warnings"])


def test_status_repond_meme_desactive(guard: WorkspaceGuard) -> None:
    controleur = MappingController(MappingConfig(enabled=False), guard)
    assert controleur.status()["enabled"] is False


def test_status_annonce_les_outils_reellement_disponibles(controller: MappingController) -> None:
    """Un outil annonce mais absent est exactement ce qui pousse a inventer un appel."""
    annonces = controller.status()["available_tools"]
    assert annonces == list(AVAILABLE_TOOLS)
    assert annonces == [
        "map_status",
        "map_describe",
        "map_chantier_construire",
        "map_chantier_executer",
    ]
    # Les outils retires par la bascule (to_do §7, lot 6) n'ont rien a faire dans
    # cette liste : les annoncer ferait proposer un appel qui n'existe plus.
    # (`map_describe` en a fait partie -- il decrivait alors une couche d'une
    # execution nommee ; le nom designe aujourd'hui la description d'un fichier.)
    assert not {
        "map_sources",
        "map_source_describe",
        "map_source_add",
        "map_file_describe",
        "map_load_file",
        "map_load_remote",
        "map_layers",
        "map_op",
        "map_plan_add",
        "map_plan_show",
        "map_plan_run",
        "map_render",
        "map_export",
        "map_scratch_list",
        "map_scratch_purge",
    } & set(annonces)


def test_status_annonce_la_gdal_chargee(controller: MappingController) -> None:
    assert set(controller.status()["dependencies"]["gdal"]) == {"pyogrio", "rasterio"}


def test_status_annonce_le_catalogue_des_trois_familles(controller: MappingController) -> None:
    """Le catalogue que `map_chantier_construire` accepte dans `steps[].famille`."""
    operations = controller.status()["operations"]
    familles = {entree["famille"] for entree in operations}
    assert familles <= {"unaire", "naire", "attributaire"}
    assert operations, "le catalogue des trois familles ne doit jamais etre vide."
    assert all({"famille", "operation", "resume"} <= set(entree) for entree in operations)


# --------------------------------------------------------------------- runtime


def test_le_controleur_est_invalide_au_changement_de_dossier(
    runtime: Runtime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un controleur ne doit jamais survivre au dossier pour lequel il a ete construit."""
    monkeypatch.setenv("AIW_CONFIG", str(tmp_path / "ailleurs" / "config.json"))
    premier = runtime.mapping()
    autre = tmp_path / "atelier-carto"
    autre.mkdir()
    runtime.set_workspace(autre)
    assert runtime.mapping() is not premier


# ---------------------------------------------------------------- outils MCP


async def test_les_outils_cartographiques_s_enregistrent(runtime: Runtime) -> None:
    tools = await build_server(runtime).list_tools()
    noms = {tool.name for tool in tools}
    assert {"map_status", "map_chantier_construire", "map_chantier_executer"} <= noms
    assert all(tool.description for tool in tools), "chaque outil doit etre documente"


async def test_aucun_outil_map_qui_n_existe_pas_n_est_enregistre(runtime: Runtime) -> None:
    """Le lot n'expose que ce qu'il a ecrit, et `map_status` dit la meme chose."""
    tools = await build_server(runtime).list_tools()
    exposes = sorted(t.name for t in tools if t.name.startswith("map_"))
    assert exposes == sorted(AVAILABLE_TOOLS)
    assert runtime.mapping().status()["available_tools"] == list(AVAILABLE_TOOLS)


async def test_les_autres_familles_restent_enregistrees(runtime: Runtime) -> None:
    """Ajouter une famille ne doit rien retirer aux autres.

    Une entree par famille : ce sont les points d'entree que la documentation
    des agents nomme, et dont la disparition rendrait toute une famille
    inatteignable sans qu'aucun test de cette famille n'echoue.
    """
    noms = {tool.name for tool in await build_server(runtime).list_tools()}
    assert {
        "workspace_status",
        "audit_tail",
        "browser_navigate",
        "web_policy",
        "excel_read",
        "word_read",
        # Le point d'entree de la famille PowerPoint. C'etait `pptx_read` avant
        # que la consolidation ne fonde les quatre lectures dans `pptx_inspect`.
        "pptx_inspect",
        "office_capabilities",
        "pdf_status",
        "command_run",
        "analysis_status",
        "figure_status",
    } <= noms


async def test_appel_de_map_status_sans_l_extra(runtime: Runtime) -> None:
    """Le seul outil qui doit repondre alors que rien n'est installe."""
    resultat = await build_server(runtime).call_tool("map_status", {})
    assert resultat


async def test_aucun_outil_du_socle_ne_touche_au_dossier_autorise(
    runtime: Runtime, workspace: Path
) -> None:
    """`map_status` ne lit ni n'ecrit rien chez l'utilisateur.

    Les invariants d'ecriture propres au chantier (rien hors du dossier de
    travail avant `map_chantier_executer`, une seule ecriture reelle, purgee
    depuis le registre apres coup) sont verifies en detail par
    `tests/test_mapping_refonte_chantier_tools.py` sur des donnees reelles ;
    ce test-ci couvre seulement ce qui reste ici, `map_status`.
    """
    avant = sorted(str(p.relative_to(workspace)) for p in workspace.rglob("*"))
    server = build_server(runtime)

    await server.call_tool("map_status", {})

    apres = sorted(str(p.relative_to(workspace)) for p in workspace.rglob("*"))
    assert avant == apres


def _outils_valides(fichier: Path) -> set[str]:
    """Outils MCP dont le corps s'adresse au portail de validation.

    Directement (`approve_preview`, `ApprovalRequest`) ou par la couche de
    services des recettes (`recettes.executer`, `recettes.rejouer`), qui porte
    la fenetre pour l'outil MCP et pour la ligne de commande a la fois.
    """
    arbre = ast.parse(fichier.read_text(encoding="utf-8"), filename=str(fichier))
    valides: set[str] = set()
    for noeud in ast.walk(arbre):
        if not isinstance(noeud, (ast.AsyncFunctionDef, ast.FunctionDef)):
            continue
        if not noeud.name.startswith("map_"):
            continue
        for interne in ast.walk(noeud):
            if isinstance(interne, ast.Name) and interne.id in {
                "approve_preview",
                "ApprovalRequest",
            }:
                valides.add(noeud.name)
            if (
                isinstance(interne, ast.Attribute)
                and isinstance(interne.value, ast.Name)
                and interne.value.id == "recettes"
                and interne.attr in {"executer", "rejouer"}
            ):
                valides.add(noeud.name)
    return valides


def test_le_calcul_et_le_controleur_n_ouvrent_jamais_de_fenetre() -> None:
    """Le calcul ne parle pas au portail, et le controleur ne l'appelle pas lui-meme.

    Les controleurs exposent `preview_*` et `apply_*` separement precisement pour
    que la validation soit verifiable en revue : elle s'intercale dans la couche
    MCP, a un seul endroit, et nulle part ailleurs.
    """
    racine = Path(aiw.__file__).parent
    fichiers = [
        *sorted((racine / "mapping").rglob("*.py")),
        racine / "controllers" / "mapping.py",
        racine / "controllers" / "chantier.py",
    ]
    for fichier in fichiers:
        source = fichier.read_text(encoding="utf-8")
        assert "approve_preview" not in source, fichier.name
        assert "ApprovalRequest" not in source, fichier.name


def test_seuls_les_gestes_qui_sortent_du_temporaire_ouvrent_une_fenetre() -> None:
    """Rien de ce que le chantier calcule n'appartient a l'utilisateur avant l'ecriture.

    Se valide exactement le geste qui **sort** du dossier de travail :
    `map_chantier_executer`, seule ecriture reelle chez l'utilisateur. Tout le
    reste (`map_status`, `map_chantier_construire`) calcule sur place et ne
    demande rien -- ouvrir une fenetre par etape ferait cliquer sans lire, ce
    qui est pire que de ne pas demander.

    Le jour ou un autre outil demandera une validation, c'est qu'un geste de
    plus sort du dossier de travail, et ce test le rendra visible.
    """
    racine = Path(aiw.__file__).parent
    assert _outils_valides(racine / "tools" / "mapping_tools.py") == {"map_chantier_executer"}


def test_le_module_de_calcul_ignore_le_runtime_et_mcp() -> None:
    """`src/aiw/mapping/` ne connait ni Runtime, ni portail de validation, ni MCP.

    C'est ce qui rend verifiable en revue qu'aucun calcul ne peut ecrire hors du
    temporaire : le paquet n'a tout simplement pas de quoi le faire.
    """
    interdits = {"mcp", "runtime", "approval", "mcp_compat"}
    fautifs: list[str] = []
    for fichier in (Path(aiw.__file__).parent / "mapping").rglob("*.py"):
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
