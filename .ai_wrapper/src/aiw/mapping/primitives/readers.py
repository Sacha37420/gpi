"""Lecture des fichiers du dossier autorise : decouverte, puis conversion.

Les fichiers de l'utilisateur sont **lus, jamais modifies** : rien de ce que
fait ce module ne repart vers sa zone. Les chemins arrivent ici **deja resolus**
par `WorkspaceGuard`, voisins d'un shapefile compris -- il n'y a pas d'exception
« juste pour lire le `.prj` a cote du `.shp` », le fichier voisin se resout comme
les autres, et ce module n'en fabrique aucun.

Deux temps, et l'ordre compte :

* `describe_local_file()` dit ce que le fichier contient **reellement** -- couches,
  noms de champs, types, CRS declare, nombre d'entites. C'est l'outil qui
  remplace la memoire du modele. Sans lui, l'agent ecrira `code_insee` la ou le
  producteur publie `insee_com`, et l'erreur ne se verra qu'a la jointure --
  quand elle rendra zero correspondance, ou pire, quelques-unes.
* `load_vector_file()` convertit vers le CRS de travail **et avoue ce qu'il a
  fait**. Les `warnings` sont la partie utile de la reponse : reparation,
  abandon de la troisieme dimension, encodage non declare, types de geometries
  melanges, echecs de conversion de coordonnees. Rien de tout cela n'est
  silencieux.

Trois pieges y sont traites plutot que contournes :

* **encodage du `.dbf`** -- `cp1252` ou `utf-8` selon le producteur, `.cpg`
  quand il existe. Sans `.cpg` et sans declaration, on le dit dans les
  `warnings` : un encodage devine casse les accents des toponymes, et rien
  ensuite ne rattrape un nom de commune abime ;
* **CSV de coordonnees** -- le CRS des colonnes se **declare**. Des valeurs
  entre -180 et 180 ne prouvent pas du WGS84, six chiffres ne prouvent pas du
  Lambert 93. Sans declaration : refus, avec le message qui dit quoi declarer ;
* **domaine de validite** -- une couche hors du domaine du CRS de travail est
  refusee, pas reprojetee quand meme. Le Lambert 93 ne vaut pas outre-mer, et
  une couche antillaise ramenee en 2154 devient fausse sans prevenir.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...errors import LayerError, MappingError
from ...names import deduplicate, normalize_identifier
from . import crs as crs_module
from .lineage import read_declared

#: Conteneurs vectoriels lus par GDAL/OGR.
VECTOR_OGR_SUFFIXES: tuple[str, ...] = (
    ".geojson",
    ".json",
    ".gpkg",
    ".shp",
    ".gml",
    ".kml",
    ".kmz",
)

#: Tables a colonnes de coordonnees. Elles n'apportent pas de CRS : il se
#: declare, il ne se devine pas.
TABLE_SUFFIXES: tuple[str, ...] = (".csv", ".xlsx", ".xlsm")

PARQUET_SUFFIXES: tuple[str, ...] = (".parquet",)

VECTOR_SUFFIXES: tuple[str, ...] = VECTOR_OGR_SUFFIXES + TABLE_SUFFIXES + PARQUET_SUFFIXES

#: Rasters lus par GDAL. Leur entree demande deux declarations que le fichier ne
#: porte pas toujours : le `nodata` et le type de donnee.
RASTER_SUFFIXES: tuple[str, ...] = (".tif", ".tiff", ".asc", ".img", ".jp2", ".vrt")

#: Tous les formats lisibles, vecteur et raster. C'est cette liste que
#: `map_status` annonce.
READABLE_SUFFIXES: tuple[str, ...] = VECTOR_SUFFIXES + RASTER_SUFFIXES

#: NetCDF et GRIB -- formats natifs des sorties climatiques type DRIAS --
#: demandent `xarray` + `netCDF4` et une gestion des dimensions temps /
#: scenario qui n'est pas celle d'un raster plan. Hors perimetre, et dit comme
#: tel plutot que bricole dans un coin de ce fichier.
DEFERRED_SUFFIXES: tuple[str, ...] = (".nc", ".nc4", ".grib", ".grb", ".grib2")

#: Voisins d'un shapefile. `.dbf` et `.shx` sont indispensables ; `.prj` porte le
#: CRS et `.cpg` l'encodage, et leur absence se signale au lieu d'etre comblee.
SHAPEFILE_SIDECARS: tuple[str, ...] = (".dbf", ".shx", ".prj", ".cpg")
SHAPEFILE_REQUIRED: tuple[str, ...] = (".dbf", ".shx")

#: Cles acceptees dans `spec`. Liste fermee : une cle mal orthographiee qui
#: serait ignoree en silence ferait croire a une declaration qui n'a pas eu lieu
#: -- et c'est justement sur les declarations que tient ce module.
SPEC_KEYS: tuple[str, ...] = (
    "couche",
    "feuille",
    "encodage",
    "separateur",
    "decimale",
    "crs",
    "crs_travail",
    # Acceptation, par l'utilisateur, d'un CRS de travail un peu au-dela de son
    # domaine publie -- bornee par `crs.HORS_DOMAINE_MAX_DEG`.
    "hors_domaine",
    "colonne_abscisse",
    "colonne_ordonnee",
    "champs",
    "drop_z",
    "reparer",
    # --- raster : deux declarations que le fichier ne porte pas toujours, et
    # qu'aucune heuristique ne remplace.
    "type_donnee",
    "nodata",
    "reechantillonnage",
)

#: Au-dela, la couche porte plusieurs natures de geometries et la plupart des
#: operations en aval devront choisir : on le signale des la lecture.
_MIXED_TYPES_THRESHOLD = 1

_SPEC_HINT = (
    "map_describe donne les noms de champs, les couches et le CRS reellement presents "
    "dans le fichier. Ce que le fichier ne porte pas se declare dans `spec`, avec son "
    "origine : ce qui ne se lit pas dans la donnee se demande a l'utilisateur -- jamais "
    "de memoire."
)


@dataclass
class LoadedVector:
    """Une couche lue et normalisee, prete a etre ecrite dans l'execution."""

    frame: Any
    schema: list[dict[str, Any]]
    native_crs: str | None
    crs_journey: dict[str, Any]
    quality: dict[str, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    literals: list[dict[str, Any]] = field(default_factory=list)
    n_source: int = 0


def file_family(path: Path) -> str:
    """Famille de lecture d'un fichier, ou refus qui dit ce qui est lisible aujourd'hui."""
    suffixe = path.suffix.lower()
    if suffixe in VECTOR_OGR_SUFFIXES:
        return "ogr"
    if suffixe in TABLE_SUFFIXES:
        return "table"
    if suffixe in PARQUET_SUFFIXES:
        return "parquet"
    if suffixe in RASTER_SUFFIXES:
        return "raster"
    if suffixe in DEFERRED_SUFFIXES:
        raise MappingError(
            f"{suffixe} (NetCDF / GRIB) est hors perimetre : ces formats portent des "
            "dimensions de temps et de scenario qui ne sont pas celles d'un raster plan, "
            "et les traiter comme tel donnerait une carte d'une tranche arbitraire.",
            hint="Demande a l'utilisateur d'extraire la tranche qui l'interesse dans un "
            "format geospatial standard, ou signale-lui que le support reste a ecrire.",
        )
    raise MappingError(
        f"Format non lisible : {suffixe or '(sans extension)'}. Formats acceptes : "
        f"{', '.join(READABLE_SUFFIXES)}.",
        hint=_SPEC_HINT,
    )


def check_spec(spec: Any) -> dict[str, Any]:
    """Valide la forme de `spec` et refuse toute cle inconnue.

    Ignorer une cle mal orthographiee laisserait croire qu'une declaration a ete
    prise en compte alors qu'elle a ete perdue -- et pour un CRS ou un encodage,
    la difference ne se voit qu'une fois la carte imprimee.
    """
    if spec is None:
        return {}
    if not isinstance(spec, dict):
        raise MappingError(
            f"`spec` doit etre un objet, pas {type(spec).__name__}.", hint=_SPEC_HINT
        )
    inconnues = [cle for cle in spec if cle not in SPEC_KEYS]
    if inconnues:
        raise MappingError(
            f"Cles inconnues dans `spec` : {', '.join(sorted(inconnues))}. Cles acceptees : "
            f"{', '.join(SPEC_KEYS)}.",
            hint=_SPEC_HINT,
        )
    return dict(spec)


def file_digest(path: Path) -> str:
    """Empreinte de la source, lue par blocs : un GeoPackage de 2 Go ne tient pas en memoire."""
    empreinte = hashlib.sha256()
    with path.open("rb") as fichier:
        for bloc in iter(lambda: fichier.read(1_048_576), b""):
            empreinte.update(bloc)
    return f"sha256:{empreinte.hexdigest()}"


# ------------------------------------------------------------------ decouverte


def describe_local_file(
    path: Path,
    display_path: str,
    *,
    sidecars: dict[str, Path] | None = None,
    spec: Any = None,
) -> dict[str, Any]:
    """Ce que le fichier contient reellement : couches, champs, types, CRS, compte.

    C'est l'outil qui remplace la memoire du modele : les noms de champs rendus
    ici sont ceux du producteur, pas ceux qu'on aurait attendus. **Aucune
    valeur n'est rendue** -- ni emprise, ni coordonnee, ni contenu de champ :
    une donnee cartographique se designe, et un outil qui rendrait des nombres
    inviterait a les recopier.
    """
    reglages = check_spec(spec)
    famille = file_family(path)
    voisins = dict(sidecars or {})
    avertissements: list[str] = []

    if path.suffix.lower() == ".shp":
        _require_shapefile_sidecars(path, voisins)
        avertissements += _shapefile_warnings(path, voisins)

    if famille == "raster":
        from .raster.read import describe_raster

        detail = describe_raster(path, display_path)
        detail["warnings"] = avertissements + list(detail.get("warnings") or [])
        return detail

    if famille == "table":
        return _describe_table(path, display_path, reglages, avertissements)

    if famille == "parquet":
        return _describe_from_frame(path, display_path, _read_parquet(path), avertissements)

    infos = _ogr_info(path, str(reglages.get("couche") or "").strip() or None)
    if infos is not None:
        return _describe_from_info(path, display_path, infos, avertissements)

    frame = _read_ogr(path, reglages)
    return _describe_from_frame(path, display_path, frame, avertissements)


def _ogr_info(path: Path, couche: str | None) -> dict[str, Any] | None:
    """Metadonnees lues sans charger la donnee, quand `pyogrio` sait les rendre.

    Decrire un GeoPackage d'un million d'entites ne doit pas couter sa lecture.
    Rend `None` -- et non une erreur -- quand la voie rapide n'aboutit pas : la
    lecture complete prend alors le relais, et decrit la meme chose.
    """
    try:
        import pyogrio

        kwargs = {"layer": couche} if couche else {}
        infos = pyogrio.read_info(str(path), **kwargs)
    except Exception:  # noqa: BLE001 - voie rapide seulement ; l'echec n'est pas une panne
        return None
    return dict(infos) if isinstance(infos, dict) else None


def _describe_from_info(
    path: Path, display_path: str, infos: dict[str, Any], avertissements: list[str]
) -> dict[str, Any]:
    """Description batie sur les metadonnees d'OGR.

    Tout est ramene a des types Python natifs : `pyogrio` rend volontiers des
    scalaires numpy, que `json.dumps` refuse -- et la reponse d'un outil MCP
    finit toujours en JSON.
    """
    champs = _noms(infos.get("fields"))
    types = _noms(infos.get("dtypes"))
    return {
        "path": display_path,
        "format": path.suffix.lower(),
        "kind": "vecteur",
        "layers": _available_layers(path),
        "layer": _texte(infos.get("layer_name")),
        "n_features": _entier(infos.get("features")),
        "geometry_type": _texte(infos.get("geometry_type")),
        "crs_declare": _texte(infos.get("crs")),
        "encoding_declare": _texte(infos.get("encoding")),
        "fields": [
            {"source_name": nom, "type": types[index] if index < len(types) else "?"}
            for index, nom in enumerate(champs)
        ],
        "size_bytes": path.stat().st_size,
        "digest": file_digest(path),
        "warnings": avertissements,
    }


def _noms(valeur: Any) -> list[str]:
    """Suite de noms rendue par OGR, en liste de chaines.

    Le controle porte sur `is None`, jamais sur `valeur or []` : `pyogrio` rend
    ses champs dans un tableau numpy, dont la valeur de verite **leve** au lieu
    de valoir faux des qu'il contient plus d'un element.
    """
    return [] if valeur is None else [str(element) for element in valeur]


def _texte(valeur: Any) -> str | None:
    """Chaine JSON, ou `None` : une metadonnee absente reste absente."""
    if valeur is None:
        return None
    return str(valeur) or None


def _entier(valeur: Any) -> int | None:
    """Entier Python, ou `None` quand le format ne sait pas compter sans tout lire.

    OGR rend -1 pour « compte inconnu » : c'est une absence, pas un nombre.
    """
    if valeur is None:
        return None
    try:
        nombre = int(valeur)
    except (TypeError, ValueError):  # pragma: no cover - metadonnee exotique
        return None
    return nombre if nombre >= 0 else None


def _describe_from_frame(
    path: Path, display_path: str, frame: Any, avertissements: list[str]
) -> dict[str, Any]:
    """Description batie sur une lecture complete, quand la voie rapide n'a pas abouti."""
    nom_geometrie = frame.geometry.name
    champs = [str(c) for c in frame.columns if c != nom_geometrie]
    presentes = frame.geometry[~frame.geometry.isna()]
    return {
        "path": display_path,
        "format": path.suffix.lower(),
        "kind": "vecteur",
        "layers": _available_layers(path),
        "layer": None,
        "n_features": int(len(frame)),
        "geometry_type": ", ".join(sorted({g.geom_type for g in presentes})) or None,
        "crs_declare": str(frame.crs) if frame.crs is not None else None,
        "encoding_declare": None,
        "fields": [
            {
                "source_name": nom,
                "type": field_type(frame[nom]),
                "n_missing": int(frame[nom].isna().sum()),
            }
            for nom in champs
        ],
        "size_bytes": path.stat().st_size,
        "digest": file_digest(path),
        "warnings": avertissements,
    }


#: Lignes lues pour typer les colonnes d'une table : assez pour qu'un type ne
#: tienne pas a une ligne, trop peu pour qu'un gros CSV coute sa lecture.
_LIGNES_DE_TYPAGE = 200


def _describe_table(
    path: Path, display_path: str, reglages: dict[str, Any], avertissements: list[str]
) -> dict[str, Any]:
    """Description d'une table : ses colonnes reelles, et ce qu'il faudra declarer."""
    import pandas as pd

    if path.suffix.lower() in (".xlsx", ".xlsm"):
        feuille = reglages.get("feuille")
        frame = pd.read_excel(
            str(path),
            sheet_name=feuille if feuille not in (None, "") else 0,
            nrows=_LIGNES_DE_TYPAGE,
        )
    else:
        separateur = reglages.get("separateur") or None
        frame = pd.read_csv(
            str(path),
            sep=separateur,
            decimal=str(reglages.get("decimale") or "."),
            encoding=str(reglages.get("encodage") or "utf-8-sig"),
            engine="python" if separateur is None else "c",
            nrows=_LIGNES_DE_TYPAGE,
        )
    return {
        "path": display_path,
        "format": path.suffix.lower(),
        "kind": "table",
        "layers": [],
        "n_rows_read": int(len(frame)),
        "crs_declare": None,
        "fields": [
            {"source_name": str(nom), "type": field_type(frame[nom])} for nom in frame.columns
        ],
        "size_bytes": path.stat().st_size,
        "digest": file_digest(path),
        "warnings": [
            *avertissements,
            "Une table ne porte pas de systeme de coordonnees. Pour la charger, declare "
            '`spec.crs = {"code": "EPSG:...", "origine": "utilisateur"}` et designe '
            "`spec.colonne_abscisse` et `spec.colonne_ordonnee` parmi les colonnes "
            "ci-dessus.",
            f"Seules les {_LIGNES_DE_TYPAGE} premieres lignes ont ete lues pour etablir "
            "les types : le nombre total de lignes n'est pas connu avant le chantier.",
        ],
    }


def _available_layers(path: Path) -> list[str]:
    """Couches d'un conteneur, quand le format en porte plusieurs."""
    try:
        import geopandas as gpd

        table = gpd.list_layers(str(path))
        return [str(nom) for nom in table["name"].to_list()]
    except Exception:  # noqa: BLE001 - format mono-couche, ou geopandas trop ancien
        return []


# ------------------------------------------------------------------- lecture


def load_vector_file(
    path: Path,
    display_path: str,
    *,
    working_crs: str,
    spec: Any = None,
    sidecars: dict[str, Path] | None = None,
    max_features: int = 50_000,
) -> LoadedVector:
    """Lit un fichier vectoriel et le ramene dans le CRS de travail de l'execution."""
    reglages = check_spec(spec)
    famille = file_family(path)
    voisins = dict(sidecars or {})
    avertissements: list[str] = []
    litteraux: list[dict[str, Any]] = []

    if path.suffix.lower() == ".shp":
        _require_shapefile_sidecars(path, voisins)
        avertissements += _shapefile_warnings(path, voisins)

    natif: str | None = None
    if famille == "table":
        frame, natif, litteraux_table, avertissements_table = _read_table(
            path, display_path, reglages
        )
        litteraux += litteraux_table
        avertissements += avertissements_table
    elif famille == "parquet":
        frame = _read_parquet(path)
    else:
        frame = _read_ogr(path, reglages)

    n_source = len(frame)
    if n_source > max_features:
        raise LayerError(
            f"{display_path} contient {n_source} entites, au-dela des {max_features} "
            "autorisees (mapping.max_features). Le compte est donne pour que tu puisses "
            "resserrer la lecture plutot que tatonner : filtre le fichier a la source, ou "
            "demande a l'utilisateur de relever le plafond.",
            hint="Le plafond existe parce qu'une couche nationale remplit la memoire avant "
            "que le premier calcul ait commence.",
        )
    if n_source == 0:
        raise LayerError(
            f"{display_path} ne contient aucune entite. Une couche vide n'a ni emprise ni "
            "CRS verifiable : rien ne pourra etre controle sur elle.",
            hint=_SPEC_HINT,
        )

    if natif is None:
        # Une table a deja resolu son CRS a la lecture -- ses coordonnees n'ont
        # pas de sens avant. Les autres formats le portent, ou le font declarer.
        frame, natif, litteral_crs = _apply_declared_crs(frame, display_path, reglages)
        if litteral_crs is not None:
            litteraux.append(litteral_crs)

    charge = normalize_frame(frame, natif=natif, working_crs=working_crs, spec=reglages)
    charge.warnings = avertissements + charge.warnings
    charge.literals = litteraux + charge.literals
    charge.n_source = n_source
    return charge


def normalize_frame(
    frame: Any, *, natif: str, working_crs: str, spec: Any = None
) -> LoadedVector:
    """Amene une couche lue dans le CRS de travail, champs et geometries normalises.

    Separee de la lecture parce qu'elle a servi deux entrees, fichier et flux
    distant ; seule l'entree fichier subsiste depuis le retrait des sources
    distantes (2026-09-24). La separation est gardee : une future entree devra
    passer par les memes controles -- domaine de validite oppose, comptes de
    geometries invalides, noms d'origine conserves -- plutot que les refaire.
    """
    reglages = check_spec(spec)
    avertissements: list[str] = []

    frame, trajet, avertissements_crs, litteraux = _to_working_crs(
        frame, natif, working_crs, reglages
    )
    avertissements += avertissements_crs

    frame, schema, avertissements_champs = _normalize_fields(frame, reglages)
    avertissements += avertissements_champs

    frame, qualite, avertissements_geo = _normalize_geometry(frame, reglages)
    avertissements += avertissements_geo

    return LoadedVector(
        frame=frame,
        schema=schema,
        native_crs=natif,
        crs_journey=trajet,
        quality=qualite,
        warnings=avertissements,
        literals=litteraux,
        n_source=int(len(frame)),
    )


# --------------------------------------------------------------------- lecture brute


def _read_ogr(path: Path, reglages: dict[str, Any]) -> Any:
    """Lecture par GDAL/OGR, avec la couche et l'encodage declares s'il y en a."""
    import geopandas as gpd

    kwargs: dict[str, Any] = {}
    couche = str(reglages.get("couche") or "").strip()
    if couche:
        kwargs["layer"] = couche
    encodage = str(reglages.get("encodage") or "").strip()
    if encodage:
        kwargs["encoding"] = encodage
    try:
        return gpd.read_file(str(path), **kwargs)
    except Exception as exc:  # noqa: BLE001 - l'erreur de GDAL doit arriver lisible
        raise LayerError(
            f"Lecture impossible de {path.name} : {exc}",
            hint="map_describe liste les couches et les champs reellement presents. "
            "Une couche demandee qui n'existe pas donne exactement cette erreur.",
        ) from exc


def _read_parquet(path: Path) -> Any:
    """Lecture GeoParquet, si le support est present."""
    import geopandas as gpd

    try:
        return gpd.read_parquet(str(path))
    except Exception as exc:  # noqa: BLE001 - parquet non geospatial, support absent...
        raise LayerError(
            f"Lecture GeoParquet impossible de {path.name} : {exc}",
            hint="Un .parquet ordinaire n'est pas un GeoParquet : il ne porte ni geometrie "
            "ni CRS. Demande a l'utilisateur un export geospatial.",
        ) from exc


def _read_table(
    path: Path, display_path: str, reglages: dict[str, Any]
) -> tuple[Any, str, list[dict[str, Any]], list[str]]:
    """Table a colonnes de coordonnees : CRS declare, colonnes designees, echecs comptes."""
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point

    avertissements: list[str] = []
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        feuille = reglages.get("feuille")
        frame = pd.read_excel(str(path), sheet_name=feuille if feuille not in (None, "") else 0)
    else:
        separateur = reglages.get("separateur")
        if separateur in (None, ""):
            separateur = None
            avertissements.append(
                "Separateur du CSV non declare : il a ete devine. Si les colonnes te "
                "paraissent fusionnees, declare `spec.separateur`."
            )
        frame = pd.read_csv(
            str(path),
            sep=separateur,
            decimal=str(reglages.get("decimale") or "."),
            encoding=str(reglages.get("encodage") or "utf-8-sig"),
            engine="python" if separateur is None else "c",
        )

    colonnes = [str(c) for c in frame.columns]
    abscisse = _pick_column(reglages.get("colonne_abscisse"), colonnes, "colonne_abscisse")
    ordonnee = _pick_column(reglages.get("colonne_ordonnee"), colonnes, "colonne_ordonnee")

    declaration = reglages.get("crs")
    if declaration is None:
        raise MappingError(
            f"{display_path} est une table : elle porte des nombres, pas un systeme de "
            "coordonnees. Il doit etre declare -- des valeurs entre -180 et 180 ne prouvent "
            "pas du WGS84, et six chiffres ne prouvent pas du Lambert 93. Passe "
            '`spec.crs = {"code": "EPSG:...", "origine": "utilisateur"}` apres avoir '
            "demande a l'utilisateur dans quel systeme sont ces colonnes.",
            hint=_SPEC_HINT,
        )

    code, litteral = read_declared(
        declaration,
        champ="crs",
        cle="code",
        etape="load_file",
        quoi="Le CRS des colonnes de coordonnees",
    )
    code = crs_module.normalize_code(code, quoi="Le CRS des colonnes de coordonnees")
    litteral["valeur"] = code

    x = pd.to_numeric(frame[abscisse], errors="coerce")
    y = pd.to_numeric(frame[ordonnee], errors="coerce")
    echecs = int(x.isna().sum() + y.isna().sum())
    if echecs:
        avertissements.append(
            f"{echecs} valeur(s) de coordonnees n'ont pas pu etre lues comme des nombres "
            f"dans '{abscisse}' / '{ordonnee}' : ces entites entrent sans geometrie. Une "
            "valeur manquante reste manquante, elle n'est pas remplacee."
        )

    geometries = [
        None
        if (pd.isna(gauche) or pd.isna(droite))
        else Point(float(gauche), float(droite))
        for gauche, droite in zip(x.to_list(), y.to_list(), strict=True)
    ]
    couche = gpd.GeoDataFrame(frame, geometry=geometries, crs=code)
    return couche, code, [litteral], avertissements


def _pick_column(demande: Any, colonnes: list[str], parametre: str) -> str:
    """Colonne designee, ou refus qui **liste les colonnes reelles**."""
    nom = str(demande or "").strip()
    if not nom:
        raise MappingError(
            f"`spec.{parametre}` est obligatoire pour une table : la colonne qui porte la "
            "coordonnee se designe, elle ne se devine pas. Colonnes du fichier : "
            f"{', '.join(colonnes)}.",
            hint=_SPEC_HINT,
        )
    if nom not in colonnes:
        raise MappingError(
            f"Colonne '{nom}' absente du fichier. Colonnes reelles : {', '.join(colonnes)}.",
            hint=_SPEC_HINT,
        )
    return nom


# ----------------------------------------------------------------------- CRS


def _apply_declared_crs(
    frame: Any, display_path: str, reglages: dict[str, Any]
) -> tuple[Any, str, dict[str, Any] | None]:
    """CRS natif de la couche : lu dans le fichier, ou declare, jamais suppose."""
    declare = reglages.get("crs")
    porte = frame.crs

    if porte is not None and declare is None:
        code = _code_of(frame.crs, display_path)
        return frame, code, None

    if declare is None:
        raise MappingError(
            f"{display_path} ne declare aucun systeme de coordonnees (pas de .prj, pas de "
            "CRS dans le fichier). Il ne se devine pas : demande-le a l'utilisateur et "
            'passe `spec.crs = {"code": "EPSG:...", "origine": "utilisateur"}`.',
            hint=_SPEC_HINT,
        )

    code, litteral = read_declared(
        declare, champ="crs", cle="code", etape="load_file", quoi="Le CRS de la couche"
    )
    code = crs_module.normalize_code(code, quoi="Le CRS de la couche")
    litteral["valeur"] = code
    if porte is not None:
        porte_code = _code_of(frame.crs, display_path)
        if porte_code != code:
            litteral["etape"] = "load_file (CRS declare a la place de celui du fichier)"
    return frame.set_crs(code, allow_override=True), code, litteral


def _code_of(crs: Any, display_path: str) -> str:
    """Code EPSG d'un CRS lu dans un fichier, ou refus qui dit quoi declarer."""
    epsg = crs.to_epsg()
    if epsg is None:
        raise MappingError(
            f"{display_path} porte un systeme de coordonnees qui ne correspond a aucun code "
            f"EPSG ({crs.name}). Le module travaille par codes EPSG : demande a "
            'l\'utilisateur celui qui convient et passe `spec.crs = {"code": "EPSG:...", '
            '"origine": "utilisateur"}`.',
            hint=_SPEC_HINT,
        )
    return f"EPSG:{epsg}"


def _to_working_crs(
    frame: Any, natif: str, working_crs: str, reglages: dict[str, Any] | None = None
) -> tuple[Any, dict[str, Any], list[str], list[dict[str, Any]]]:
    """Reprojection vers le CRS de travail, apres controle du domaine de validite.

    Le domaine est lu dans `pyproj`, jamais ecrit de memoire, et le refus qui en
    decoule propose des CRS que `pyproj` a designes -- pas des codes recites.

    Un debordement se refuse, sauf declaration `spec.hors_domaine` de
    l'utilisateur, et seulement sous `HORS_DOMAINE_MAX_DEG` : la declaration
    entre alors dans la lignee comme un litteral, et un avertissement le dit.
    """
    avertissements: list[str] = []
    litteraux: list[dict[str, Any]] = []
    details = crs_module.working_crs_details(working_crs)
    cible = details["code"]

    emprise = crs_module.to_wgs84_bounds(tuple(frame.total_bounds), natif)
    verdict = crs_module.domain_check(emprise, details)
    if not verdict["inside"]:
        declaration = (reglages or {}).get("hors_domaine")
        if declaration is None:
            raise crs_module.outside_domain_error(details, verdict, emprise)
        accepte, litteral = read_declared(
            declaration,
            champ="hors_domaine",
            cle="accepte",
            etape="load_file",
            quoi="L'acceptation d'un CRS de travail hors de son domaine",
        )
        if accepte is not True:
            raise MappingError(
                "`spec.hors_domaine.accepte` doit valoir true : c'est une acceptation, "
                f"pas un reglage (recu : {accepte!r}).",
                hint=_SPEC_HINT,
            )
        if verdict["max_overflow_deg"] > crs_module.HORS_DOMAINE_MAX_DEG:
            raise crs_module.outside_domain_error(
                details, verdict, emprise, declaration_refusee=True
            )
        litteral["valeur"] = f"{cible} accepte hors domaine ({', '.join(verdict['overflow'])})"
        litteraux.append(litteral)
        avertissements.append(
            f"{verdict['message']} Debordement ACCEPTE par declaration de l'utilisateur "
            "(spec.hors_domaine) : la reprojection reste calculable, mais sa precision au-dela "
            "du domaine publie n'est plus garantie par la base EPSG."
        )
    if not verdict["known"]:
        avertissements.append(verdict["message"])

    if natif == cible:
        trajet = {
            "natif": natif,
            "travail": cible,
            "methode": "lecture directe : deja dans le CRS de travail",
        }
        return frame, trajet, avertissements, litteraux

    avertissements.append(
        f"Couche reprojetee de {natif} vers {cible}. La reprojection d'un vecteur est "
        "exacte -- ce sont des sommets qui se transforment -- mais le Lambert 93 est "
        "conforme et non equivalent : les angles sont preserves, les surfaces le sont "
        "presque."
    )
    trajet = {
        "natif": natif,
        "travail": cible,
        "methode": f"reprojection vectorielle {natif} -> {cible}",
    }
    return frame.to_crs(cible), trajet, avertissements, litteraux


# ------------------------------------------------------------------- champs


def _normalize_fields(
    frame: Any, reglages: dict[str, Any]
) -> tuple[Any, list[dict[str, Any]], list[str]]:
    """Noms normalises pour le code, **noms d'origine conserves au schema**.

    Ce sont les noms d'origine que les cartes et les exports affichent : les
    perdre reviendrait a rebaptiser les champs du producteur, et un tiers ne
    retrouverait plus les siens.
    """
    avertissements: list[str] = []
    nom_geometrie = frame.geometry.name
    sources = [str(c) for c in frame.columns if c != nom_geometrie]

    demandes = reglages.get("champs")
    if demandes is not None:
        if not isinstance(demandes, list) or not all(isinstance(c, str) for c in demandes):
            raise MappingError(
                "`spec.champs` doit etre une liste de noms de champs.", hint=_SPEC_HINT
            )
        inconnus = [c for c in demandes if c not in sources]
        if inconnus:
            raise MappingError(
                f"Champs absents du fichier : {', '.join(inconnus)}. Champs reels : "
                f"{', '.join(sources)}.",
                hint=_SPEC_HINT,
            )
        abandonnes = [c for c in sources if c not in demandes]
        if abandonnes:
            avertissements.append(
                f"{len(abandonnes)} champ(s) ecarte(s) par `spec.champs` : "
                f"{', '.join(abandonnes)}."
            )
        sources = list(demandes)

    normalises, collisions = deduplicate(
        [normalize_identifier(nom, fallback="champ") for nom in sources]
    )
    if collisions:
        avertissements.append(
            "Noms de champs ramenes au meme identifiant, suffixes pour ne pas s'ecraser : "
            + ", ".join(collisions)
        )

    sortie = frame[[*sources, nom_geometrie]].rename(
        columns=dict(zip(sources, normalises, strict=True))
    )
    sortie = sortie.set_geometry(nom_geometrie)

    schema = [
        {
            "name": normalise,
            "source_name": source,
            "type": field_type(sortie[normalise]),
            "n_missing": int(sortie[normalise].isna().sum()),
        }
        for source, normalise in zip(sources, normalises, strict=True)
    ]
    return sortie, schema, avertissements


def field_type(serie: Any) -> str:
    """Type d'un champ, dans le vocabulaire du module et non celui de pandas.

    Public parce que le catalogue d'operations en a le meme besoin : une couche
    issue d'une jointure ou d'un champ calcule doit decrire ses champs dans le
    meme vocabulaire que celle qui sort d'un fichier, sinon deux schemas de la
    meme execution ne se comparent plus.
    """
    dtype = str(serie.dtype).lower()
    if "datetime" in dtype:
        return "date"
    if "bool" in dtype:
        return "booleen"
    if "int" in dtype:
        return "entier"
    if "float" in dtype:
        return "reel"
    return "texte"


# --------------------------------------------------------------- geometries


def _normalize_geometry(
    frame: Any, reglages: dict[str, Any]
) -> tuple[Any, dict[str, int], list[str]]:
    """Valide, compte et -- si on le lui demande -- repare, mais jamais en silence."""
    import shapely

    avertissements: list[str] = []
    geometries = frame.geometry
    nulles = int(geometries.isna().sum())
    presentes = geometries[~geometries.isna()]

    invalides = int((~presentes.is_valid).sum()) if len(presentes) else 0
    vides = int(presentes.is_empty.sum()) if len(presentes) else 0
    avec_z = int(presentes.has_z.sum()) if len(presentes) else 0
    reparees = 0

    if nulles:
        avertissements.append(
            f"{nulles} entite(s) sans geometrie. Elles sont conservees telles quelles : une "
            "geometrie manquante reste manquante."
        )
    if vides:
        avertissements.append(f"{vides} geometrie(s) vide(s) dans la couche.")

    if invalides and reglages.get("reparer"):
        nom = frame.geometry.name
        frame[nom] = frame.geometry.apply(
            lambda g: shapely.make_valid(g) if g is not None and not g.is_valid else g
        )
        frame = frame.set_geometry(nom)
        reparees = invalides
        restantes = int((~frame.geometry[~frame.geometry.isna()].is_valid).sum())
        avertissements.append(
            f"{reparees} geometrie(s) invalide(s) reparee(s) par make_valid ; {restantes} "
            "restent invalides. Une reparation change la geometrie : c'est pourquoi elle "
            "est demandee, comptee et dite."
        )
        invalides = restantes
    elif invalides:
        avertissements.append(
            f"{invalides} geometrie(s) invalide(s) (auto-intersection, anneau ouvert...). "
            "Elles entrent telles quelles : la reparation change la geometrie, elle ne se "
            "fait donc pas d'office. Passe `spec.reparer = true` si tu veux qu'elle ait "
            "lieu -- elle sera comptee."
        )

    if avec_z:
        if reglages.get("drop_z"):
            nom = frame.geometry.name
            frame[nom] = frame.geometry.apply(
                lambda g: shapely.force_2d(g) if g is not None else None
            )
            frame = frame.set_geometry(nom)
            avertissements.append(
                f"{avec_z} geometrie(s) portaient une altitude : elle a ete abandonnee "
                "(`spec.drop_z`)."
            )
        else:
            avertissements.append(
                f"{avec_z} geometrie(s) portent une troisieme dimension, conservee telle "
                "quelle. Passe `spec.drop_z = true` pour l'abandonner explicitement."
            )

    types = sorted({g.geom_type for g in presentes if g is not None})
    if len(types) > _MIXED_TYPES_THRESHOLD:
        avertissements.append(
            f"Types de geometries melanges dans la couche : {', '.join(types)}. Les "
            "operations en aval devront choisir ; le multipart est conserve tel quel, il "
            "n'est jamais eclate d'office."
        )

    qualite = {
        "invalides": invalides,
        "reparees": reparees,
        "avec_z": avec_z,
        "vides": vides,
        "nulles": nulles,
    }
    return frame, qualite, avertissements


def _shapefile_warnings(path: Path, voisins: dict[str, Path]) -> list[str]:
    """Ce qu'un shapefile ne dit pas de lui-meme, et qu'il faut donc signaler."""
    avertissements: list[str] = []
    if ".prj" not in voisins:
        avertissements.append(
            f"{path.name} n'a pas de .prj a cote : son systeme de coordonnees n'est ecrit "
            'nulle part. Il devra etre declare (`spec.crs`), jamais devine.'
        )
    if ".cpg" not in voisins:
        avertissements.append(
            f"{path.name} n'a pas de .cpg : l'encodage du .dbf n'est pas declare, et il "
            "vaut cp1252 chez certains producteurs, utf-8 chez d'autres. Si les accents "
            "des toponymes te paraissent abimes, declare `spec.encodage`."
        )
    return avertissements


def _require_shapefile_sidecars(path: Path, voisins: dict[str, Path]) -> None:
    """Refuse un shapefile ampute : ses voisins ne sont pas facultatifs."""
    manquants = [suffixe for suffixe in SHAPEFILE_REQUIRED if suffixe not in voisins]
    if manquants:
        raise LayerError(
            f"{path.name} est incomplet : {', '.join(manquants)} manque(nt) a cote. Un "
            "shapefile est un jeu de fichiers, pas un fichier.",
            hint="Demande a l'utilisateur l'archive complete du shapefile, ou un "
            "GeoPackage, qui tient en un seul fichier.",
        )


__all__ = [
    "DEFERRED_SUFFIXES",
    "PARQUET_SUFFIXES",
    "RASTER_SUFFIXES",
    "READABLE_SUFFIXES",
    "SHAPEFILE_REQUIRED",
    "SHAPEFILE_SIDECARS",
    "SPEC_KEYS",
    "TABLE_SUFFIXES",
    "VECTOR_OGR_SUFFIXES",
    "VECTOR_SUFFIXES",
    "LoadedVector",
    "check_spec",
    "describe_local_file",
    "field_type",
    "file_digest",
    "file_family",
    "load_vector_file",
    "normalize_frame",
]
