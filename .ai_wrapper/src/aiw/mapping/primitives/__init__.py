"""Calcul pur du module cartographique.

Ce paquet ne connait ni le serveur MCP, ni le portail de validation, ni le
`Runtime`. Il recoit des chemins deja rendus par un gardien et des dataclasses
de configuration -- exactement comme `aiw/analysis/`, dont il est la
declinaison : memes gardiens, meme temporaire hors zone utilisateur, meme unique
ecriture validee en bout de chaine.

**Les bibliotheques geospatiales sont un extra, jamais un socle.** geopandas,
shapely, pyproj, pyogrio et rasterio pesent plusieurs centaines de Mo installes,
et deux d'entre elles embarquent chacune leur GDAL. La passerelle doit demarrer
sans elles et les autres familles continuer a fonctionner : aucun import lourd
n'a donc lieu au niveau module, ici ou ailleurs dans le paquet. `require_deps()`
est le seul endroit ou leur absence est constatee, et il dit comment y remedier.

La regle qui prime sur toutes les autres vaut pour tout ce qui sera ecrit ici :
**une donnee cartographique n'entre dans le systeme que par une source
identifiee ; le modele ne peut que la designer, jamais la fournir.** Elle se
tient par la forme des signatures -- aucun parametre de geometrie, de coordonnee
ni de valeur de pixel -- et non par une consigne dans une docstring, qui se
contourne.
"""

from __future__ import annotations

from typing import Any

from ...optional_deps import missing_distributions, require_extra

#: (module importable, nom de distribution a installer). Ils coincident tous ici,
#: mais la forme reste celle du module d'analyse : le jour ou l'un d'eux differe,
#: le message doit nommer la distribution, seule chose que `pip` comprend.
MAPPING_DEPENDENCIES: tuple[tuple[str, str], ...] = (
    ("geopandas", "geopandas"),
    ("shapely", "shapely"),
    ("pyproj", "pyproj"),
    ("pyogrio", "pyogrio"),
    ("rasterio", "rasterio"),
)

#: Bibliotheques qui embarquent chacune leur propre GDAL. Melanger des roues
#: d'origines differentes casse l'import de facon illisible, surtout sous
#: Windows : `map_status` dit donc quelle GDAL est reellement chargee, parce que
#: c'est le premier renseignement demande quand une installation part de travers.
GDAL_BEARING_MODULES: tuple[str, ...] = ("pyogrio", "rasterio")

#: Commande exacte a donner a l'utilisateur, depuis le depot ai_wrapper.
INSTALL_COMMAND = 'pip install -e ".[mapping]"'


def missing_dependencies() -> list[str]:
    """Noms de distribution des bibliotheques geospatiales absentes."""
    return missing_distributions(MAPPING_DEPENDENCIES)


def dependencies_available() -> bool:
    """Vrai si tout le socle geospatial de l'extra `mapping` est installe."""
    return not missing_dependencies()


def require_deps() -> None:
    """Verifie l'extra `mapping`, ou explique comment l'installer.

    Appele par les outils qui lisent, convertissent ou calculent reellement,
    jamais par `map_status` : c'est justement son role de pouvoir repondre quand
    rien n'est installe.
    """
    require_extra(
        missing_dependencies(),
        module_label="Le module cartographique",
        install_command=INSTALL_COMMAND,
        others="Les autres familles d'outils fonctionnent sans.",
    )


def loaded_gdal() -> dict[str, str]:
    """Version de GDAL chargee par chaque bibliotheque qui en embarque une.

    Diagnostic pur, et volontairement tolerant : une bibliotheque presente mais
    dont la version de GDAL ne se lit pas rend `"inconnue"` plutot que de faire
    echouer l'etat du module. Rendre « absent » pour ce qui n'est pas installe
    evite d'importer quoi que ce soit de lourd dans le cas courant, qui est
    justement celui ou l'extra manque.
    """
    versions: dict[str, str] = {}
    absents = set(missing_dependencies())
    for module in GDAL_BEARING_MODULES:
        if module in absents:
            versions[module] = "absent"
            continue
        try:
            charge = __import__(module)
        except Exception:  # noqa: BLE001 - une installation cassee doit se raconter
            versions[module] = "import impossible"
            continue
        versions[module] = _gdal_version(charge)
    return versions


#: Variables d'environnement par lesquelles une installation exterieure impose
#: sa base de donnees de reference. PostGIS, QGIS et les distributions OSGeo en
#: posent au niveau machine, donc pour tout terminal ouvert ensuite.
PROJ_ENV_VARS: tuple[str, ...] = ("PROJ_DATA", "PROJ_LIB", "GDAL_DATA")

#: Sous-dossiers de donnees livres par chaque roue geospatiale. Ce sont eux qui
#: font autorite : chaque roue est construite contre la base qu'elle embarque.
_WHEEL_DATA_DIRS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("pyproj", ("proj_dir", "share", "proj")),
    ("rasterio", ("proj_data",)),
    ("rasterio", ("gdal_data",)),
    ("pyogrio", ("gdal_data",)),
)

#: Ce que `pin_proj_data()` a retire du processus, garde pour que `map_status`
#: puisse le dire. Rien n'est fait en silence.
_NEUTRALISEES: dict[str, str] = {}


def wheel_data_dirs() -> dict[str, str]:
    """Dossiers de donnees livres par les roues, localises **sans les importer**.

    `find_spec` trouve le module sans l'executer : interroger l'installation ne
    doit couter ni l'import de rasterio, ni sa presence en memoire dans un
    serveur qui ne s'en servira jamais.
    """
    import importlib.util
    import os

    trouves: dict[str, str] = {}
    for module, morceaux in _WHEEL_DATA_DIRS:
        try:
            spec = importlib.util.find_spec(module)
        except (ImportError, ValueError):
            continue
        if spec is None or not spec.origin:
            continue
        chemin = os.path.join(os.path.dirname(spec.origin), *morceaux)
        if os.path.isdir(chemin):
            trouves[f"{module}/{'/'.join(morceaux)}"] = chemin
    return trouves


def pin_proj_data() -> dict[str, str]:
    """Retire du processus les bases de reference imposees par une autre installation.

    **Pourquoi le module s'arroge ce droit.** Tout ce module est bati sur une
    regle : un code EPSG ne vient pas de la memoire du modele, il est lu dans la
    base de `pyproj`. Laisser l'environnement decider *quelle* base repond
    laisserait une porte ouverte au bout d'un couloir par ailleurs bien ferme.

    Le danger n'est pas l'echec, qui se voit. Ici, la base de PostGIS a un schema
    trop ancien et PROJ refuse bruyamment -- c'est le cas chanceux. Une base
    d'une version *compatible* mais differente ne dirait rien : elle rendrait des
    parametres de transformation de datum affines entre deux millesimes EPSG, et
    la couche serait decalee de quelques metres, partout, sans le moindre
    message. C'est exactement le mode de defaillance que ce module existe pour
    empecher.

    **Ce qui est fait, et ce qui ne l'est pas.** Aucune base n'est imposee : on
    se contente de **retirer** celles qui ne sont pas livrees avec les roues
    installees. Chaque bibliotheque retombe alors sur celle contre laquelle elle
    a ete construite -- pyproj sur la sienne, rasterio sur la sienne --, ce qui
    est plus sur que de leur en imposer une commune dont rien ne dit qu'elles la
    comprennent toutes les deux.

    La modification ne porte que sur `os.environ` de ce processus : rien n'est
    ecrit chez l'utilisateur, et son terminal n'est pas touche. Ce qui a ete
    retire est conserve et rendu par `loaded_proj()`, donc visible dans
    `map_status` : le module se protege, il ne se cache pas.
    """
    import os

    connues = {
        os.path.normcase(os.path.normpath(chemin)) for chemin in wheel_data_dirs().values()
    }
    retirees: dict[str, str] = {}
    for variable in PROJ_ENV_VARS:
        valeur = os.environ.get(variable)
        if not valeur:
            continue
        if os.path.normcase(os.path.normpath(valeur)) in connues:
            continue
        retirees[variable] = valeur
        del os.environ[variable]

    _NEUTRALISEES.update(retirees)
    return retirees


def loaded_proj() -> dict[str, Any]:
    """D'ou chaque bibliotheque tire ses donnees de reference, et ce qui a ete ecarte.

    **Le deuxieme renseignement demande quand une installation part de travers**,
    et le plus difficile a deviner : l'erreur de PROJ parle de
    `DATABASE.LAYOUT.VERSION.MINOR` sans jamais nommer la variable qui l'a
    detournee.

    Diagnostic pur et volontairement tolerant : ce qui ne se lit pas rend
    `"inconnue"` plutot que de faire echouer l'etat du module.
    """
    import os

    origines: dict[str, Any] = {"embarquees": wheel_data_dirs()}
    absents = set(missing_dependencies())

    if "pyproj" in absents:
        origines["pyproj_active"] = "absent"
    else:
        try:
            from pyproj.datadir import get_data_dir

            origines["pyproj_active"] = str(get_data_dir())
        except Exception:  # noqa: BLE001 - une installation cassee doit se raconter
            origines["pyproj_active"] = "inconnue"

    origines["environnement"] = {
        variable: os.environ.get(variable, "") for variable in PROJ_ENV_VARS
    }
    origines["neutralisees"] = dict(_NEUTRALISEES)
    return origines


def proj_conflict() -> str:
    """Message decrivant les bases exterieures ecartees, ou celles qui restent.

    Deux cas, et tous deux meritent d'etre dits : ce que le module a retire de
    son propre processus -- pour que personne ne cherche pourquoi son terminal
    et la passerelle ne voient pas la meme chose --, et ce qui serait encore
    impose malgre lui, signe que l'epinglage a ete court-circuite.
    """
    import os

    restantes = [
        f"{variable}={os.environ[variable]}"
        for variable in PROJ_ENV_VARS
        if os.environ.get(variable)
        and os.path.normcase(os.path.normpath(os.environ[variable]))
        not in {
            os.path.normcase(os.path.normpath(chemin))
            for chemin in wheel_data_dirs().values()
        }
    ]
    morceaux: list[str] = []
    if _NEUTRALISEES:
        detail = " ; ".join(f"{cle}={valeur}" for cle, valeur in sorted(_NEUTRALISEES.items()))
        morceaux.append(
            f"Bases de reference exterieures ecartees de ce processus : {detail}. Une "
            "installation tierce -- PostGIS, QGIS, OSGeo4W -- les avait posees au niveau "
            "machine. Les roues de pyproj et de rasterio embarquent chacune la sienne, et "
            "c'est celle-la qui repond desormais. Rien n'a ete modifie sur ta machine."
        )
    if restantes:
        morceaux.append(
            "Une base exterieure est encore imposee malgre l'epinglage : "
            + " ; ".join(restantes)
            + ". Si un code EPSG est refuse, c'est la qu'il faut regarder avant de "
            "chercher ailleurs."
        )
    return " ".join(morceaux)


def _gdal_version(module: object) -> str:
    """Version de GDAL exposee par un module, sous l'un ou l'autre de ses noms.

    Les deux bibliotheques ne la publient pas sous le meme attribut, et l'une
    d'elles a change d'avis en cours de route. Essayer plusieurs noms coute deux
    lignes ; deviner un seul nom rendrait « inconnue » sur une installation
    parfaitement saine.
    """
    for attribut in ("__gdal_version_string__", "__gdal_version__", "gdal_version"):
        valeur = getattr(module, attribut, None)
        if valeur is None:
            continue
        if callable(valeur):
            try:
                valeur = valeur()
            except Exception:  # noqa: BLE001 - diagnostic, jamais bloquant
                continue
        if isinstance(valeur, (tuple, list)):
            return ".".join(str(part) for part in valeur)
        return str(valeur)
    return "inconnue"


# Epinglage au chargement du paquet, et non a la premiere lecture de donnee :
# `pyproj` fige son dossier de donnees a son propre import, et tout import de
# `aiw.mapping.*` passe d'abord par ici. C'est le seul instant ou l'on soit sur
# d'arriver avant lui.
#
# Un effet de bord a l'import se justifie rarement. Il se justifie ici parce que
# l'alternative n'est pas « ne rien faire » mais « rendre des coordonnees fausses
# sans le dire », et parce que ce qui est retire est conserve et affiche par
# `map_status`.
pin_proj_data()


__all__ = [
    "GDAL_BEARING_MODULES",
    "INSTALL_COMMAND",
    "MAPPING_DEPENDENCIES",
    "PROJ_ENV_VARS",
    "dependencies_available",
    "loaded_gdal",
    "loaded_proj",
    "missing_dependencies",
    "pin_proj_data",
    "proj_conflict",
    "require_deps",
    "wheel_data_dirs",
]
