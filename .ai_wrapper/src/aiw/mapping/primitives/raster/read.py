"""Lecture d'un raster : fenetree, plafonnee, et sans rien supposer.

L'ordre des controles est ce qui rend cette lecture sure, et il ne se
reorganise pas :

1. **la grille avant la donnee.** Dimensions, resolution, `nodata` et type sont
   lus dans l'en-tete ; le plafond de pixels est oppose la, avant qu'un seul
   octet de donnee n'ait ete charge. Une dalle nationale au metre remplit un
   disque avant que le premier calcul ait commence ;
2. **la fenetre ensuite.** Quand une emprise est designee, seule la fenetre
   correspondante est lue -- c'est ce qui rend utilisable un fichier plus gros
   que la memoire ;
3. **la reprojection en dernier, et une seule fois.** Reprojeter un raster
   reechantillonne : chaque passage coute de l'information. La grille d'origine
   est inscrite dans la lignee, et le compte des passages avec elle.

Le `nodata` n'est jamais suppose. Absent du fichier et non declare, la couche
entre **sans masque** et le `warning` le dit -- ce qui est moins dangereux qu'un
`-9999` devine, qui tirerait une moyenne d'altitude vers le bas sans qu'aucun
controle ne s'en apercoive.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ....errors import MappingError
from .. import crs as crs_module
from ..lineage import read_declared
from . import Grid, RasterData, check_kind, check_resampling, check_size

_READ_HINT = (
    "Ce que le fichier ne porte pas se declare dans la `spec` de la source du chantier : "
    "`crs`, `nodata`, `type_donnee`, chacun avec son origine."
)


def describe_raster(path: Path, display_path: str) -> dict[str, Any]:
    """Ce que l'en-tete du fichier declare, sans lire un seul pixel.

    C'est ce qui permet de savoir quoi declarer -- et surtout de voir ce que le
    fichier ne dit pas de lui-meme. **Aucune coordonnee n'est rendue** : ni
    origine de grille, ni emprise. Une emprise se designe (`from_layer`), et un
    outil qui rendrait des nombres inviterait a les recopier en litteral.
    """
    import numpy as np
    import rasterio

    with rasterio.open(str(path)) as source:
        code = _code_of(source.crs, display_path, exiger=False)
        grille = _grid_of(source, code or "")
        bandes = [
            nom or f"bande_{position + 1}"
            for position, nom in enumerate(source.descriptions or [])
        ] or [f"bande_{position + 1}" for position in range(source.count)]
        taille_type = max((np.dtype(dt).itemsize for dt in source.dtypes), default=1)
        detail: dict[str, Any] = {
            "path": display_path,
            "format": path.suffix.lower(),
            "kind": "raster",
            "crs_declare": code,
            "width": grille.width,
            "height": grille.height,
            "pixel_size": [abs(grille.pixel_width), abs(grille.pixel_height)],
            "n_pixels": grille.n_pixels,
            "n_bands": int(source.count),
            "dtypes": [str(dt) for dt in source.dtypes],
            # Ce que `check_size` opposera a `mapping.max_raster_bytes` : le poids
            # en memoire de la grille entiere, pas celui du fichier compresse.
            "memory_bytes": grille.n_pixels * taille_type * max(int(source.count), 1),
            "nodata": None if source.nodata is None else float(source.nodata),
            "band_names": bandes,
            "size_bytes": path.stat().st_size,
        }

    avertissements: list[str] = []
    if detail["crs_declare"] is None:
        avertissements.append(
            f"{display_path} ne porte aucun systeme de coordonnees exploitable : il devra "
            "etre declare (`spec.crs`, avec son origine), jamais devine."
        )
    if detail["nodata"] is None:
        avertissements.append(
            f"{display_path} ne declare aucune valeur `nodata`. Elle ne se devine pas : "
            "un -9999 pris pour une altitude tire une moyenne vers le bas sans que rien "
            "ne le signale. Declare-la (`spec.nodata`), ou la couche entrera sans masque."
        )
    avertissements.append(
        "Le type de donnee -- continu ou categoriel -- se declare (`spec.type_donnee`) : "
        "rien dans un GeoTIFF ne distingue une altitude d'un code d'occupation du sol, et "
        "de ce type depend ce qui a le droit de reechantillonner la grille."
    )
    detail["warnings"] = avertissements
    return detail


def read_raster_file(
    path: Path,
    display_path: str,
    *,
    working_crs: str,
    spec: dict[str, Any],
    max_pixels: int,
    max_bytes: int,
    default_resampling: dict[str, str],
    extent_bounds: list[float] | None = None,
) -> tuple[RasterData, dict[str, Any], list[str], list[dict[str, Any]]]:
    """Lit un raster et le ramene dans le CRS de travail, une seule fois."""
    import numpy as np
    import rasterio
    from rasterio.windows import from_bounds

    avertissements: list[str] = []
    litteraux: list[dict[str, Any]] = []
    kind = check_kind(spec.get("type_donnee"))

    with rasterio.open(str(path)) as source:
        natif, litteral_crs = _native_crs(source, display_path, spec)
        if litteral_crs is not None:
            litteraux.append(litteral_crs)

        nodata, litteral_nodata, note = _nodata(source, display_path, spec)
        if litteral_nodata is not None:
            litteraux.append(litteral_nodata)
        if note:
            avertissements.append(note)

        grille_source = _grid_of(source, natif)
        fenetre = None
        if extent_bounds:
            fenetre = from_bounds(*extent_bounds, transform=source.transform)
            fenetre = fenetre.round_offsets().round_lengths()
            grille_source = _grid_of_window(source, fenetre, natif)
            avertissements.append(
                f"Lecture fenetree : {grille_source.width}x{grille_source.height} pixels "
                f"sur les {source.width}x{source.height} du fichier."
            )

        taille = int(np.dtype(source.dtypes[0]).itemsize)
        check_size(
            grille_source,
            max_pixels=max_pixels,
            max_bytes=max_bytes,
            dtype_size=taille,
            count=int(source.count),
        )

        valeurs = source.read(window=fenetre) if fenetre is not None else source.read()
        bandes = [
            nom or f"bande_{position + 1}"
            for position, nom in enumerate(source.descriptions or [])
        ] or [f"bande_{position + 1}" for position in range(source.count)]
        dtype = str(source.dtypes[0])

    donnees = RasterData(
        values=valeurs,
        grid=grille_source,
        nodata=nodata,
        kind=kind,
        band_names=bandes,
        dtype=dtype,
    )
    _check_domain(donnees, working_crs, avertissements)

    cible = crs_module.working_crs_details(working_crs)["code"]
    if natif == cible:
        trajet = {
            "natif": natif,
            "travail": cible,
            "methode": "lecture directe : deja dans le CRS de travail",
            "reechantillonnages": 0,
            "grille_origine": grille_source.to_dict(),
        }
        return donnees, trajet, avertissements, litteraux

    methode = check_resampling(
        spec.get("reechantillonnage") or default_resampling[kind],
        kind,
        operation="reprojection",
    )
    if nodata is None:
        avertissements.append(
            "Reprojection d'un raster sans `nodata` declare : les coins de la grille "
            "reprojetee sont combles par une valeur de bourrage qui ne se distingue pas "
            "d'une mesure. Declare `spec.nodata` si le fichier n'en porte pas."
        )
    reprojete = _reproject(donnees, cible, methode, max_pixels, max_bytes)
    avertissements.append(
        f"Raster reprojete de {natif} vers {cible} par '{methode}'. Reprojeter un raster "
        "reechantillonne : la grille a ete refabriquee, et ce passage a coute de "
        "l'information. Il n'y en aura pas d'autre."
    )
    trajet = {
        "natif": natif,
        "travail": cible,
        "methode": f"reprojection raster {natif} -> {cible} ({methode})",
        "reechantillonnages": 1,
        "grille_origine": grille_source.to_dict(),
    }
    return reprojete, trajet, avertissements, litteraux


# --------------------------------------------------------------------- interne


def _grid_of(source: Any, code: str) -> Grid:
    transformation = source.transform
    return Grid(
        crs=code,
        width=int(source.width),
        height=int(source.height),
        origin_x=float(transformation.c),
        origin_y=float(transformation.f),
        pixel_width=float(transformation.a),
        pixel_height=float(transformation.e),
    )


def _grid_of_window(source: Any, fenetre: Any, code: str) -> Grid:
    from rasterio.windows import transform as window_transform

    transformation = window_transform(fenetre, source.transform)
    return Grid(
        crs=code,
        width=int(fenetre.width),
        height=int(fenetre.height),
        origin_x=float(transformation.c),
        origin_y=float(transformation.f),
        pixel_width=float(transformation.a),
        pixel_height=float(transformation.e),
    )


def _code_of(crs: Any, display_path: str, *, exiger: bool = True) -> str | None:
    """Code EPSG du CRS d'un raster, ou refus qui dit quoi declarer."""
    if crs is None:
        if exiger:
            raise MappingError(
                f"{display_path} ne declare aucun systeme de coordonnees. Il ne se devine "
                'pas : passe `spec.crs = {"code": "EPSG:...", "origine": "utilisateur"}`.',
                hint=_READ_HINT,
            )
        return None
    epsg = crs.to_epsg()
    if epsg is None:
        if exiger:
            raise MappingError(
                f"{display_path} porte un systeme de coordonnees sans code EPSG. Demande "
                "a l'utilisateur celui qui convient et declare-le.",
                hint=_READ_HINT,
            )
        return None
    return f"EPSG:{epsg}"


def _native_crs(
    source: Any, display_path: str, spec: dict[str, Any]
) -> tuple[str, dict[str, Any] | None]:
    """CRS natif : lu dans le fichier, ou declare avec son origine."""
    declare = spec.get("crs")
    porte = _code_of(source.crs, display_path, exiger=False)
    if porte is not None and declare is None:
        return porte, None
    if declare is None:
        return _code_of(source.crs, display_path) or "", None

    code, litteral = read_declared(
        declare, champ="crs", cle="code", etape="load_file", quoi="Le CRS du raster"
    )
    code = crs_module.normalize_code(code, quoi="Le CRS du raster")
    litteral["valeur"] = code
    return code, litteral


def _nodata(
    source: Any,
    display_path: str,
    spec: dict[str, Any],
) -> tuple[float | None, dict[str, Any] | None, str]:
    """`nodata` lu, declare, ou absent -- et jamais suppose.

    Trois origines, par ordre de priorite decroissante : la declaration de
    l'utilisateur, la valeur que porte le fichier, puis rien. Et c'est ce
    « rien » qui compte : sans valeur d'aucune de ces origines, la couche entre
    **sans masque**. C'est moins dangereux qu'un `-9999` devine, qui aurait
    l'air d'une altitude.
    """
    declare = spec.get("nodata")
    if declare is not None:
        valeur, litteral = read_declared(
            declare,
            champ="nodata",
            cle="valeur",
            etape="load_file",
            quoi="La valeur `nodata` du raster",
        )
        nombre = float(valeur)
        litteral["valeur"] = nombre
        note = (
            f"`nodata` declare a {nombre} : le fichier n'en portait pas."
            if source.nodata is None
            else f"`nodata` declare a {nombre}, en remplacement du {source.nodata} "
            "que porte le fichier."
        )
        return nombre, litteral, note

    if source.nodata is not None:
        return float(source.nodata), None, ""

    return (
        None,
        None,
        f"{display_path} ne declare aucune valeur `nodata` et aucune n'a ete fournie : "
        "la couche entre **sans masque**. Tous les pixels comptent, y compris ceux qui "
        "representent une absence de mesure.",
    )


def _check_domain(donnees: RasterData, working_crs: str, avertissements: list[str]) -> None:
    """Oppose l'emprise du raster au domaine de validite du CRS de travail."""
    details = crs_module.working_crs_details(working_crs)
    emprise = crs_module.to_wgs84_bounds(donnees.grid.bounds(), donnees.grid.crs)
    verdict = crs_module.domain_check(emprise, details)
    if not verdict["inside"]:
        raise crs_module.outside_domain_error(
            details, verdict, emprise, declaration_possible=False
        )
    if not verdict["known"]:
        avertissements.append(verdict["message"])


def _reproject(
    donnees: RasterData, cible: str, methode: str, max_pixels: int, max_bytes: int
) -> RasterData:
    """L'unique reprojection, celle de l'entree."""
    import numpy as np
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.warp import calculate_default_transform, reproject

    source_transform = rasterio.Affine(
        donnees.grid.pixel_width,
        0.0,
        donnees.grid.origin_x,
        0.0,
        donnees.grid.pixel_height,
        donnees.grid.origin_y,
    )
    transformation, largeur, hauteur = calculate_default_transform(
        donnees.grid.crs,
        cible,
        donnees.grid.width,
        donnees.grid.height,
        *donnees.grid.bounds(),
    )
    grille = Grid(
        crs=cible,
        width=int(largeur),
        height=int(hauteur),
        origin_x=float(transformation.c),
        origin_y=float(transformation.f),
        pixel_width=float(transformation.a),
        pixel_height=float(transformation.e),
    )
    check_size(
        grille,
        max_pixels=max_pixels,
        max_bytes=max_bytes,
        dtype_size=int(np.dtype(donnees.dtype).itemsize),
        count=donnees.count,
    )

    destination = np.zeros((donnees.count, int(hauteur), int(largeur)), dtype=donnees.dtype)
    reproject(
        source=donnees.values,
        destination=destination,
        src_transform=source_transform,
        src_crs=donnees.grid.crs,
        src_nodata=donnees.nodata,
        dst_transform=transformation,
        dst_crs=cible,
        dst_nodata=donnees.nodata,
        resampling=Resampling[methode],
    )
    return RasterData(
        values=destination,
        grid=grille,
        nodata=donnees.nodata,
        kind=donnees.kind,
        band_names=donnees.band_names,
        dtype=donnees.dtype,
    )


__all__ = ["describe_raster", "read_raster_file"]
