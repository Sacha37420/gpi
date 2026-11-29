"""Ecriture des couches chez l'utilisateur : formats et CRS de sortie.

C'est le **seul** geste du module cartographique qui touche au dossier autorise,
et le seul qui soit valide. Tout le reste vit dans le dossier de travail, ou
rien n'appartient a l'utilisateur.

Deux idees tiennent ce fichier :

* **Chaque format a quelque chose a avouer**, et c'est la fenetre de validation
  qui le dit. Un shapefile tronque les noms de champs a dix caracteres, un
  GeoJSON en Lambert 93 n'est pas conforme a la RFC 7946, un KML est toujours en
  WGS84, un classeur perd la geometrie. Ces limites ne sont pas des details
  techniques : elles changent ce que le fichier vaut une fois recu par un tiers.
* **Le CRS de sortie ne se saisit pas librement.** La liste des CRS acceptes est
  **calculee** pour l'export en cours -- le CRS de travail de l'execution, le
  systeme geographique mondial, et ce que la base EPSG de `pyproj` propose pour
  l'emprise reelle de la couche. Aucun code n'est recite de memoire ici, pas plus
  que dans `crs.py`.

**Aucun manifeste de lignee n'accompagne plus le fichier ecrit** depuis la
bascule vers le chantier (2026-09-24) : la tracabilite vit dans le texte que
rend `map_chantier_construire` et que la fenetre de validation montre de
nouveau. Le manifeste `.sources.md`/`.sources.json` de la generation
precedente a ete retire avec elle.

Ce fichier ne resout aucun chemin et n'ouvre aucune fenetre : il calcule ce qui
serait ecrit, et ecrit ce qu'on lui donne deja resolu. Les deux gardiens et le
portail de validation restent l'affaire du controleur.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...errors import LayerError, MappingError
from .crs import WGS84, crs_details, normalize_code, suggest_working_crs, to_wgs84_bounds

_EXPORT_HINT = (
    "map_status liste les formats reellement ecrivables. Un besoin de format non couvert "
    "se signale a l'utilisateur : le catalogue des formats est ferme."
)

_CRS_CHOICE_HINT = (
    "Le CRS de sortie se choisit dans la liste calculee pour cet export, jamais de memoire. "
    "Elle contient le CRS de travail de l'execution, le systeme geographique mondial, et ce "
    "que la base EPSG de pyproj propose pour l'emprise reelle de la couche."
)


@dataclass(frozen=True)
class ExportFormat:
    """Un format de sortie et ce qu'il oblige a dire.

    `caveats` n'est pas de la documentation : ce sont les lignes que la fenetre
    de validation affiche. Un utilisateur qui valide un `.shp` sans savoir que
    ses noms de champs vont etre tronques n'a pas vraiment valide.
    """

    suffix: str
    #: `vecteur`, `raster` ou `table`. Decide quel type de couche peut y aller.
    family: str
    libelle: str
    #: Pilote GDAL, pour les formats qui passent par lui. Vide sinon.
    driver: str = ""
    #: `travail` : le CRS de l'execution par defaut. `wgs84` : le mondial par
    #: defaut. `fige_wgs84` : ce format ne connait que le mondial, et un autre
    #: code y est refuse plutot que reprojete en douce vers autre chose que ce
    #: que le fichier annoncera.
    crs_policy: str = "travail"
    caveats: tuple[str, ...] = ()


#: Le catalogue des formats de sortie. **Ferme** : ce qui n'y figure pas
#: n'existe pas, et un besoin non couvert se signale a l'utilisateur plutot que
#: de se contourner par un format approchant.
#:
#: Ni `.png` ni `.html` n'y sont : un chantier produit de la donnee, pas sa
#: representation. La carte de controle HTML de la generation precedente a ete
#: retiree avec son rendu (2026-09-24) ; une image se compose avec `figure_*`.
EXPORT_FORMATS: dict[str, ExportFormat] = {
    ".gpkg": ExportFormat(
        suffix=".gpkg",
        family="vecteur",
        libelle="GeoPackage",
        driver="GPKG",
        crs_policy="travail",
        caveats=(
            "Format recommande : type, indexe, un seul fichier, et le CRS y est porte "
            "proprement plutot que par convention.",
        ),
    ),
    ".geojson": ExportFormat(
        suffix=".geojson",
        family="vecteur",
        libelle="GeoJSON",
        driver="GeoJSON",
        crs_policy="wgs84",
        caveats=(
            "La RFC 7946 impose le WGS84 (lon/lat) : c'est le CRS de sortie par defaut.",
        ),
    ),
    ".shp": ExportFormat(
        suffix=".shp",
        family="vecteur",
        libelle="Shapefile",
        driver="ESRI Shapefile",
        crs_policy="travail",
        caveats=(
            "Noms de champs tronques a 10 caracteres -- les champs renommes sont listes "
            "ci-dessous.",
            "Un seul type de geometrie par fichier, et 2 Go au maximum.",
            "Ecrit plusieurs fichiers voisins (.dbf, .shx, .prj, .cpg) : le .shp seul ne "
            "s'ouvre pas.",
        ),
    ),
    ".kml": ExportFormat(
        suffix=".kml",
        family="vecteur",
        libelle="KML",
        driver="KML",
        crs_policy="fige_wgs84",
        caveats=("Le KML est toujours en WGS84 : aucun autre CRS de sortie n'y est possible.",),
    ),
    ".tif": ExportFormat(
        suffix=".tif",
        family="raster",
        libelle="GeoTIFF (COG)",
        driver="GTiff",
        crs_policy="travail",
        caveats=(
            "Ecrit en COG -- tuile, compresse, avec apercus internes.",
            "Le nodata et le type de donnee sont ecrits dans le fichier.",
        ),
    ),
    ".asc": ExportFormat(
        suffix=".asc",
        family="raster",
        libelle="Grille ASCII Esri",
        driver="AAIGrid",
        crs_policy="travail",
        caveats=(
            "Lisible a l'oeil, mais **sans CRS embarque** : un .prj voisin est ecrit a cote.",
            "Sans compression : le fichier est nettement plus gros qu'un GeoTIFF.",
            "Une seule bande : un raster multibande est refuse.",
        ),
    ),
    ".csv": ExportFormat(
        suffix=".csv",
        family="table",
        libelle="CSV",
        crs_policy="travail",
        caveats=(
            "La geometrie part en WKT dans une colonne `geometry_wkt`, et **le CRS n'est "
            "ecrit nulle part dans le fichier** : il ne figure que dans ce texte de "
            "validation. Note-le a cote du fichier, ou prefere un .gpkg, qui le porte.",
        ),
    ),
    ".xlsx": ExportFormat(
        suffix=".xlsx",
        family="table",
        libelle="Classeur Excel",
        crs_policy="sans_geometrie",
        caveats=(
            "Table attributaire **seule** : la geometrie n'est pas exportee.",
            "Sur un resultat de statistiques zonales, le compte de pixels valides voyage "
            "avec les moyennes -- sans lui, deux moyennes se comparent a tort.",
        ),
    ),
}

#: Ce qu'un type de couche a le droit de devenir. Un raster n'entre pas dans un
#: GeoPackage vectoriel et un vecteur ne devient pas un GeoTIFF : ce serait une
#: operation declaree, jamais un effet de bord de l'ecriture.
FAMILIES_BY_LAYER_TYPE: dict[str, tuple[str, ...]] = {
    "vecteur": ("vecteur", "table"),
    "raster": ("raster",),
}

#: Familles qui s'ecrivent sans GDAL : pandas et openpyxl suffisent, et tous
#: deux sont du socle.
FAMILLES_SANS_PILOTE: tuple[str, ...] = ("table",)


def available_suffixes(*, with_deps: bool = True) -> list[str]:
    """Formats reellement ecrivables sur cette installation.

    Le catalogue dit ce que le module sait faire ; les pilotes GDAL disent ce que
    la machine sait faire. Les deux ne coincident pas toujours -- le KML manque a
    certaines roues de `pyogrio` --, et annoncer un format que l'ecriture
    refusera ensuite est exactement ce qui pousse a proposer un export qui
    echoue.
    """
    if not with_deps:
        return []
    pilotes = {
        "vecteur": _writable_vector_drivers(),
        "raster": _writable_raster_drivers(),
    }
    return [
        suffixe
        for suffixe, format_ in EXPORT_FORMATS.items()
        if format_.family in FAMILLES_SANS_PILOTE
        or format_.driver in pilotes.get(format_.family, set())
    ]


def get_format(path: str, *, disponibles: list[str] | None = None) -> ExportFormat:
    """Format d'une sortie d'apres son extension, ou refus qui liste les formats reels."""
    suffixe = Path(str(path or "")).suffix.lower()
    connus = disponibles if disponibles is not None else list(EXPORT_FORMATS)
    if suffixe in EXPORT_FORMATS and suffixe in connus:
        return EXPORT_FORMATS[suffixe]
    if suffixe in EXPORT_FORMATS:
        raise MappingError(
            f"Le format {suffixe} figure au catalogue mais son pilote GDAL n'est pas "
            f"disponible sur cette installation. Formats reellement ecrivables : "
            f"{', '.join(connus)}.",
            hint=_EXPORT_HINT,
        )
    if suffixe == ".png":
        raise MappingError(
            "La cartographie n'ecrit pas d'image : un chantier produit de la donnee, pas "
            "sa representation. Une image se compose avec la famille `figure_*`, a partir "
            "du fichier ecrit.",
            hint=_EXPORT_HINT,
        )
    raise MappingError(
        f"Format d'export inconnu : {suffixe or '(sans extension)'}. Formats du "
        f"catalogue : {', '.join(connus)}.",
        hint=_EXPORT_HINT,
    )


def check_layer_format(format_: ExportFormat, meta: dict[str, Any]) -> None:
    """Refuse par **typage** ce qu'un type de couche ne peut pas devenir.

    Passer d'un vecteur a une grille, ou l'inverse, serait une operation --
    avec ses parametres et sa trace --, jamais un effet de bord de l'ecriture
    d'un fichier. Le catalogue du chantier n'en porte aucune aujourd'hui : le
    message le dit plutot que de nommer une operation qui n'existe pas.
    """
    type_couche = str(meta.get("type") or "")
    autorisees = FAMILIES_BY_LAYER_TYPE.get(type_couche, ())
    if format_.family in autorisees:
        return

    if type_couche == "vecteur":
        conseil = (
            "Une couche vectorielle s'ecrit en .gpkg, .geojson, .shp, .kml, .csv ou .xlsx. "
            "Aucune operation du chantier ne la change en grille."
        )
    elif type_couche == "raster":
        conseil = (
            "Une couche raster s'ecrit en .tif ou .asc. Aucune operation du chantier ne la "
            "change en entites."
        )
    else:
        conseil = "map_status liste les formats ecrivables pour chaque type de couche."

    raise LayerError(
        f"La couche '{meta.get('layer_id')}' est de type {type_couche or 'inconnu'} et "
        f"{format_.suffix} attend du {format_.family}. {conseil}",
        hint=_EXPORT_HINT,
    )


def check_exportable_role(meta: dict[str, Any]) -> None:
    """Un fond de plan ne s'exporte pas : ce sont des pixels de rendu, pas une mesure.

    Interdit n11 applique a la sortie. Reexporter une tuile donnerait un fichier
    qui a toutes les apparences d'une donnee et dont aucune valeur ne se lit.
    """
    if str(meta.get("role") or "") == "fond_de_plan":
        raise LayerError(
            f"La couche '{meta.get('layer_id')}' porte le role 'fond_de_plan' : elle vient "
            "de tuiles de rendu, et ses pixels sont des couleurs, pas des valeurs. "
            "L'exporter produirait un fichier qui ressemble a une donnee sans en etre une.",
            hint=_EXPORT_HINT,
        )


# ------------------------------------------------------------------ CRS de sortie


def allowed_output_crs(working_crs: str, bounds: Any, bounds_crs: str) -> list[dict[str, Any]]:
    """La liste fermee des CRS de sortie, **calculee** pour cet export.

    Rien n'est recite. Trois provenances, et chacune se justifie :

    * le **CRS de travail** de l'execution -- la couche y est deja, et l'ecrire
      tel quel est le seul export qui ne reechantillonne ni ne transforme rien ;
    * le **systeme geographique mondial**, seule reference commune dans laquelle
      deux jeux de provenances differentes se comparent, et ce que la RFC 7946
      impose au GeoJSON ;
    * ce que la **base EPSG de pyproj** propose pour l'emprise reelle de la
      couche, ce qui met les systemes locaux du territoire concerne devant.

    Le Web Mercator n'y est pas : c'est un systeme de rendu de tuiles, les tuiles
    sont hors perimetre, et ses distances sont fausses partout sauf a l'equateur.
    Le proposer pour une donnee inviterait a mesurer dessus.
    """
    propositions: list[dict[str, Any]] = []
    vus: set[str] = set()

    def ajouter(code: str, origine: str) -> None:
        try:
            details = crs_details(code)
        except Exception:  # noqa: BLE001 - un code illisible ne doit pas vider la liste
            return
        if details["code"] in vus:
            return
        vus.add(details["code"])
        propositions.append(
            {"code": details["code"], "name": details["name"], "origine": origine}
        )

    ajouter(working_crs, "CRS de travail de l'execution")
    ajouter(WGS84, "systeme geographique mondial")

    bornes = _bounds_tuple(bounds)
    if bornes is not None:
        try:
            en_wgs84 = to_wgs84_bounds(bornes, normalize_code(bounds_crs))
        except Exception:  # noqa: BLE001 - diagnostic, jamais bloquant
            en_wgs84 = None
        if en_wgs84 is not None:
            for suggestion in suggest_working_crs(en_wgs84):
                ajouter(suggestion["code"], "propose par la base EPSG pour cette emprise")

    return propositions


def resolve_output_crs(
    demande: Any,
    *,
    format_: ExportFormat,
    working_crs: str,
    autorises: list[dict[str, Any]],
) -> tuple[str, list[str]]:
    """CRS de sortie retenu, et ce qu'il faut en dire dans la fenetre.

    Un CRS absent de la liste calculee est refuse **avec la liste** : chercher le
    code le plus proche serait exactement ce que le module interdit ailleurs.
    """
    avertissements: list[str] = []
    defaut = {
        "wgs84": WGS84,
        "travail": normalize_code(working_crs),
        "fige_wgs84": WGS84,
        "sans_geometrie": "",
    }[format_.crs_policy]

    if format_.crs_policy == "sans_geometrie":
        if demande:
            avertissements.append(
                f"{format_.suffix} n'ecrit pas de geometrie : le CRS demande ne s'y "
                "applique a rien, et il est ignore."
            )
        return "", avertissements

    code = normalize_code(demande, quoi="Le CRS de sortie") if demande else defaut

    if format_.crs_policy == "fige_wgs84" and code != WGS84:
        raise MappingError(
            f"{format_.libelle} ne connait que le WGS84 ({WGS84}) : un fichier annoncant "
            f"{code} serait lu comme du WGS84 par tout lecteur, donc faux. Exporte en "
            f"{WGS84}, ou choisis un format qui porte son CRS -- .gpkg le fait proprement.",
            hint=_CRS_CHOICE_HINT,
        )

    codes = [entree["code"] for entree in autorises]
    if code not in codes:
        detail = "; ".join(f"{e['code']} ({e['name']} -- {e['origine']})" for e in autorises)
        raise MappingError(
            f"CRS de sortie {code} refuse : il n'est pas dans la liste calculee pour cet "
            f"export. CRS acceptes : {detail}. Si le territoire demande un autre systeme, "
            "demande son code a l'utilisateur plutot que d'en chercher un approchant.",
            hint=_CRS_CHOICE_HINT,
        )

    if format_.suffix == ".geojson" and code != WGS84:
        avertissements.append(
            f"Fichier non conforme RFC 7946 : la specification impose le WGS84 et celui-ci "
            f"sera en {code}. Le membre `crs` herite est ecrit pour l'humain qui l'ouvrira, "
            "mais un lecteur strict lira des degres la ou il y a des metres."
        )
    if code != normalize_code(working_crs):
        avertissements.append(
            f"Reprojection de {normalize_code(working_crs)} vers {code} a l'ecriture."
        )
    return code, avertissements


def check_raster_output_crs(code: str, working_crs: str) -> None:
    """Un raster sort dans le CRS ou il a ete pose, et dans aucun autre.

    Reprojeter un vecteur est exact : on transforme des sommets. Reprojeter un
    raster **reechantillonne** : on refabrique une grille. La couche en a deja
    subi un a l'entree ; un second a l'ecriture serait invisible sur le fichier
    produit et couterait pourtant de l'information -- et sur un raster
    categoriel, il inventerait des classes.

    C'est la contrepartie assumee de la regle de l'unique reprojection : le
    module refuse plutot que d'avertir, parce qu'un avertissement au moment de
    valider un export se lit comme une formalite.
    """
    demande = normalize_code(code)
    travail = normalize_code(working_crs)
    if demande == travail:
        return
    raise MappingError(
        f"Un raster ne se reprojette pas a l'export : cette couche est en {travail} et "
        f"{demande} demanderait un second reechantillonnage de sa grille. Exporte-la en "
        f"{travail}, ou ouvre une execution dont le CRS de travail est {demande} et "
        "recharge la source -- c'est le seul chemin qui ne degrade la grille qu'une fois.",
        hint=_CRS_CHOICE_HINT,
    )


# --------------------------------------------------------------- noms de champs


def display_names(schema: list[dict[str, Any]]) -> dict[str, str]:
    """Nom interne d'une colonne vers le nom du producteur.

    Les couches internes portent des noms normalises -- c'est ce qui permet aux
    expressions de la grammaire fermee de les nommer sans ambiguite. Mais c'est
    le **nom d'origine** que l'export affiche : c'est celui que l'utilisateur
    reconnaitra dans son SIG, et celui que la documentation de la source emploie.
    """
    correspondance: dict[str, str] = {}
    for champ in schema:
        interne = str(champ.get("name") or "")
        affiche = str(champ.get("source_name") or interne)
        if interne:
            correspondance[interne] = affiche or interne
    return correspondance


def shapefile_field_map(schema: list[dict[str, Any]]) -> tuple[dict[str, str], list[str]]:
    """Noms de champs tronques a dix caracteres, collisions numerotees et **dites**.

    La troncature qui fait collision est un piege reel : deux champs
    `population_2020` et `population_2021` deviennent le meme `population`, et
    l'un ecrase l'autre en silence. Rendre la liste des renommages est ce qui
    permet a l'utilisateur de voir, avant de valider, que ses deux colonnes n'en
    feront plus qu'une s'il ne les renomme pas d'abord.
    """
    correspondance: dict[str, str] = {}
    renommes: list[str] = []
    pris: set[str] = set()

    for champ in schema:
        origine = str(champ.get("source_name") or champ.get("name") or "")
        if not origine:
            continue
        tronque = origine[:10]
        if tronque in pris:
            base = tronque[:7]
            index = 1
            candidat = f"{base}_{index}"
            while candidat in pris and index < 999:
                index += 1
                candidat = f"{base}_{index}"
            tronque = candidat
        pris.add(tronque)
        correspondance[origine] = tronque
        if tronque != origine:
            renommes.append(f"{origine} -> {tronque}")

    return correspondance, renommes


# -------------------------------------------------------------------- ecriture


def write_vector_output(
    frame: Any,
    *,
    path: Path,
    format_: ExportFormat,
    crs: str,
    schema: list[dict[str, Any]],
    working_crs: str,
) -> dict[str, Any]:
    """Ecrit une couche vectorielle, et rend ce qui merite d'etre dit.

    La reprojection d'un vecteur est **exacte** -- on transforme des sommets --,
    d'ou la difference de traitement avec le raster : elle a lieu ici sans
    reserve, alors qu'un raster refuse de sortir dans un autre CRS que celui ou
    il a ete pose.
    """
    sortie = frame
    if crs and normalize_code(crs) != normalize_code(working_crs):
        sortie = frame.to_crs(normalize_code(crs))

    # Les colonnes internes portent des noms normalises ; c'est le nom du
    # producteur que l'export affiche, parce que c'est celui que l'utilisateur
    # reconnaitra dans son SIG et celui que la source documente.
    visibles = display_names(schema)
    renommes: list[str] = []
    if format_.suffix == ".shp":
        troncature, renommes = shapefile_field_map(schema)
        visibles = {
            interne: troncature.get(affiche, affiche) for interne, affiche in visibles.items()
        }

    sortie = sortie.rename(
        columns={a: b for a, b in visibles.items() if a in sortie.columns and a != b}
    )

    path.parent.mkdir(parents=True, exist_ok=True)
    sortie.to_file(str(path), driver=format_.driver)

    return {
        "n_features": int(len(sortie)),
        "fields": [str(colonne) for colonne in sortie.columns if colonne != sortie.geometry.name],
        "renamed_fields": renommes,
        "geometry_types": sorted({str(t) for t in sortie.geometry.geom_type.dropna().unique()}),
    }


def write_table_output(
    frame: Any,
    *,
    path: Path,
    format_: ExportFormat,
    crs: str,
    working_crs: str,
    schema: list[dict[str, Any]],
) -> dict[str, Any]:
    """Ecrit la table attributaire : WKT en CSV, sans geometrie en classeur.

    Le CSV garde la geometrie en WKT parce qu'un CSV se relit dans un SIG ; le
    classeur ne la garde pas, parce qu'une colonne de WKT dans Excel n'est
    lisible par personne et gonfle le fichier. Les deux le disent dans la
    fenetre plutot que de laisser la decouverte a l'ouverture.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    visibles = display_names(schema)

    def renommer(table: Any) -> Any:
        return table.rename(
            columns={a: b for a, b in visibles.items() if a in table.columns and a != b}
        )

    if format_.suffix == ".csv":
        sortie = frame
        if crs and normalize_code(crs) != normalize_code(working_crs):
            sortie = frame.to_crs(normalize_code(crs))
        table = renommer(sortie.drop(columns=[sortie.geometry.name]).copy())
        table["geometry_wkt"] = sortie.geometry.to_wkt()
        table.to_csv(str(path), index=False, encoding="utf-8", lineterminator="\n")
        return {
            "n_rows": int(len(table)),
            "fields": [str(colonne) for colonne in table.columns],
            "geometry": "colonne geometry_wkt",
        }

    sans_geometrie = renommer(frame.drop(columns=[frame.geometry.name]))
    sans_geometrie.to_excel(str(path), index=False)
    return {
        "n_rows": int(len(sans_geometrie)),
        "fields": [str(colonne) for colonne in sans_geometrie.columns],
        "geometry": "absente",
    }


def write_raster_output(
    raster: Any, *, path: Path, format_: ExportFormat, working_crs: str
) -> dict[str, Any]:
    """Ecrit une grille, dans le CRS de travail et dans aucun autre.

    Reprojeter ici serait le **deuxieme** reechantillonnage de cette grille, et
    chaque passage coute de l'information sans que rien ne le montre sur le
    fichier produit. Le CRS de sortie d'un raster est donc celui ou il a ete
    pose ; c'est verifie avant d'arriver ici.

    Le `nodata` et le type de donnee sont ecrits **dans le fichier** et pas
    seulement au manifeste : un raster qui perd son masque en changeant de main
    voit son `-9999` relu comme une mesure.
    """
    import numpy as np
    from rasterio.transform import Affine

    grille = raster.grid
    valeurs = np.asarray(raster.values)
    if valeurs.ndim == 2:
        valeurs = valeurs[np.newaxis, :, :]

    transformation = Affine(
        grille.pixel_width, 0.0, grille.origin_x, 0.0, grille.pixel_height, grille.origin_y
    )
    profil: dict[str, Any] = {
        "driver": format_.driver,
        "width": int(grille.width),
        "height": int(grille.height),
        "count": int(valeurs.shape[0]),
        "dtype": str(raster.dtype or valeurs.dtype),
        "crs": normalize_code(working_crs),
        "transform": transformation,
    }
    if raster.nodata is not None:
        profil["nodata"] = raster.nodata

    path.parent.mkdir(parents=True, exist_ok=True)

    if format_.suffix == ".asc":
        if valeurs.shape[0] != 1:
            raise MappingError(
                f"La grille ASCII n'ecrit qu'une bande, et cette couche en porte "
                f"{valeurs.shape[0]}. Exporte en .tif, qui les garde toutes, ou extrais "
                "la bande voulue avec `calculatrice_bandes`.",
                hint=_EXPORT_HINT,
            )
        _write_via_copy(profil, valeurs, path, driver="AAIGrid")
        note = "grille ASCII, CRS dans le .prj voisin"
    else:
        profil.update(tiled=True, blockxsize=256, blockysize=256, compress="deflate")
        note = _write_geotiff(profil, valeurs, path)

    masques = 0
    if raster.nodata is not None:
        masques = int(np.count_nonzero(_nodata_mask(np, valeurs, raster.nodata)))
    total = int(valeurs.size)

    return {
        "dimensions": [int(grille.width), int(grille.height)],
        "resolution": [abs(float(grille.pixel_width)), abs(float(grille.pixel_height))],
        "n_bands": int(valeurs.shape[0]),
        "dtype": profil["dtype"],
        "nodata": raster.nodata,
        "nodata_ratio": round(masques / total, 4) if total else 0.0,
        "note": note,
        "bands": list(raster.band_names or []),
    }


def _write_geotiff(profil: dict[str, Any], valeurs: Any, path: Path) -> str:
    """GeoTIFF tuile et compresse, en COG quand la GDAL chargee sait le faire.

    Le COG est le bon choix par defaut -- il se lit par fenetres sans etre
    telecharge en entier -- mais il n'existe qu'a partir d'une certaine GDAL.
    Plutot que de supposer, on essaie et on **dit lequel des deux a ete ecrit** :
    c'est une propriete du fichier remis a l'utilisateur, pas un detail interne.
    """
    import rasterio

    try:
        cog = dict(profil, driver="COG")
        cog.pop("tiled", None)
        cog.pop("blockxsize", None)
        cog.pop("blockysize", None)
        with rasterio.open(str(path), "w", **cog) as sortie:
            sortie.write(valeurs)
        return "COG (tuile, compresse, apercus internes)"
    except Exception:  # noqa: BLE001 - une GDAL sans pilote COG reste parfaitement utilisable
        with rasterio.open(str(path), "w", **profil) as sortie:
            sortie.write(valeurs)
            sortie.build_overviews([2, 4, 8])
        return "GeoTIFF tuile et compresse (pilote COG indisponible sur cette GDAL)"


def _write_via_copy(profil: dict[str, Any], valeurs: Any, path: Path, *, driver: str) -> None:
    """Ecrit par copie pour les pilotes qui ne savent que ca.

    L'AAIGrid ne s'ouvre pas en ecriture directe : GDAL ne sait que le produire
    a partir d'un jeu existant. On passe donc par un GeoTIFF en memoire -- jamais
    par un fichier temporaire pose quelque part, ce qui echapperait aux gardiens.
    """
    from rasterio.io import MemoryFile
    from rasterio.shutil import copy as gdal_copy

    intermediaire = dict(profil, driver="GTiff")
    with MemoryFile() as memoire:
        with memoire.open(**intermediaire) as sortie:
            sortie.write(valeurs)
        with memoire.open() as source:
            gdal_copy(source, str(path), driver=driver)


def _nodata_mask(np: Any, valeurs: Any, nodata: Any) -> Any:
    """Pixels masques, `NaN` compris.

    Les produits de terrain ont `NaN` pour `nodata` -- aucun nombre reel n'y
    serait libre -- et `NaN != NaN` : une comparaison d'egalite les compterait
    tous comme valides.
    """
    if nodata != nodata:  # NaN
        return np.isnan(valeurs)
    return valeurs == nodata


# --------------------------------------------------------------------- interne


def _bounds_tuple(bounds: Any) -> tuple[float, float, float, float] | None:
    """Emprise sous forme utilisable, ou `None` si la couche n'en a pas.

    Une couche vide n'a pas d'emprise, et c'est un cas normal : elle s'exporte,
    elle ne propose simplement aucun CRS local.
    """
    if not isinstance(bounds, (list, tuple)) or len(bounds) != 4:
        return None
    try:
        valeurs = tuple(float(valeur) for valeur in bounds)
    except (TypeError, ValueError):
        return None
    if any(valeur != valeur for valeur in valeurs):  # NaN
        return None
    return valeurs  # type: ignore[return-value]


def _writable_vector_drivers() -> set[str]:
    """Pilotes vecteur ouverts en ecriture par la GDAL reellement chargee."""
    try:
        from pyogrio import list_drivers
    except Exception:  # noqa: BLE001 - sans l'extra, aucun format vecteur
        return set()
    try:
        return {nom for nom, modes in list_drivers().items() if "w" in str(modes).lower()}
    except Exception:  # noqa: BLE001 - diagnostic, jamais bloquant
        return set()


def _writable_raster_drivers() -> set[str]:
    """Pilotes raster connus de la GDAL chargee.

    `rasterio` ne distingue pas ici lecture et ecriture, contrairement a
    `pyogrio` : la liste est donc un peu large. Elle suffit a son usage -- savoir
    si `GTiff` et `AAIGrid` sont la --, et il vaut mieux le dire que de laisser
    croire a une verification qu'on ne fait pas.
    """
    try:
        import rasterio
    except Exception:  # noqa: BLE001 - sans l'extra, aucun format raster
        return set()
    try:
        with rasterio.Env() as env:
            pilotes = env.drivers()
        return set(pilotes)
    except Exception:  # noqa: BLE001 - diagnostic, jamais bloquant
        return set()


__all__ = [
    "EXPORT_FORMATS",
    "FAMILIES_BY_LAYER_TYPE",
    "ExportFormat",
    "allowed_output_crs",
    "available_suffixes",
    "check_exportable_role",
    "check_layer_format",
    "check_raster_output_crs",
    "display_names",
    "get_format",
    "resolve_output_crs",
    "shapefile_field_map",
    "write_raster_output",
    "write_table_output",
    "write_vector_output",
]
