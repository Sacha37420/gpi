"""Preparation d'un jeu de donnees : source utilisateur -> jeu normalise.

C'est la seule etape qui lit dans le dossier autorise, et elle n'y ecrit
jamais : le fichier d'origine n'est pas touche, tout ce qui est produit part
dans le temporaire. Les chemins arrivent ici **deja resolus** par un gardien,
l'un pour la source, l'autre pour la destination ; ce module n'en fabrique
aucun.

Deux partis pris qui expliquent la forme du code :

* **Un CSV est lu comme du texte, un classeur ne l'est pas.** Dans un CSV, la
  virgule decimale, les separateurs de milliers et les valeurs manquantes sont
  des conventions d'ecriture qu'il faut defaire soi-meme pour pouvoir compter
  les echecs de conversion et en montrer des exemples. Un classeur, lui, porte
  deja des nombres et des dates : les restringifier pour les reconvertir
  ferait perdre de la precision sans rien apporter.
* **Un echec de conversion ne fait pas echouer l'etape.** La valeur devient
  manquante et le journal retient la colonne, le compte et cinq exemples. Un
  fichier de terrain contient toujours quelques « n/a » et « <0,01 » ; refuser
  le fichier entier pour cela obligerait l'utilisateur a le nettoyer a la main
  avant de savoir si l'analyse a un sens.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from warnings import catch_warnings, simplefilter

from ..errors import DatasetError
from ..names import deduplicate as _deduplicate
from ..names import normalize_identifier
from .expressions import evaluate_expression

#: Extensions acceptees comme source.
CSV_SUFFIXES: tuple[str, ...] = (".csv", ".tsv", ".txt")
EXCEL_SUFFIXES: tuple[str, ...] = (".xlsx", ".xlsm")
#: Formats cartographiques dont seuls les **attributs** sont lus, la geometrie
#: n'etant jamais construite. Mono-fichier seulement : un `.shp` exige ses
#: voisins `.dbf`/`.shx`, dont la resolution par le gardien n'est pas auditee
#: ici -- extension actee separement (to_do_analysis_refonte.md §6).
VECTOR_SUFFIXES: tuple[str, ...] = (".gpkg", ".geojson")
SOURCE_SUFFIXES: tuple[str, ...] = CSV_SUFFIXES + EXCEL_SUFFIXES + VECTOR_SUFFIXES

#: Commande a donner quand `pyogrio` manque a la lecture d'un fichier
#: cartographique -- depuis le depot ai_wrapper.
VECTOR_INSTALL_COMMAND = 'pip install -e ".[analysis]"'

#: Cles de lecture propres au texte ou au classeur, sans objet pour une couche :
#: refusees plutot qu'ignorees en silence.
_TABLE_SPEC_KEYS = frozenset(
    {"sheet", "header_row", "skip_rows", "range", "delimiter", "encoding", "decimal"}
)

#: Types de colonne acceptes dans `spec.columns`.
COLUMN_TYPES: tuple[str, ...] = ("float", "int", "datetime", "category", "bool", "text")

#: Roles acceptes. Ils evitent aux etapes suivantes de redemander a l'agent
#: quelle colonne est quoi.
COLUMN_ROLES: tuple[str, ...] = (
    "abscisse",
    "signal",
    "cible",
    "entree",
    "identifiant",
    "ignore",
)

FILTER_OPS: tuple[str, ...] = (
    "==",
    "!=",
    "<",
    "<=",
    ">",
    ">=",
    "in",
    "not_in",
    "between",
    "isnull",
    "notnull",
    "contains",
    "startswith",
)

SAMPLE_METHODS: tuple[str, ...] = ("systematic", "head", "random")

DROPNA_MODES: tuple[str, ...] = ("none", "any_used", "all_columns")

#: Valeurs considerees manquantes quand `spec.na_values` n'en donne pas.
DEFAULT_NA_VALUES: tuple[str, ...] = ("", "NA", "N/A", "-", "#N/A", "NaN", "null", "None")

#: Encodages essayes dans cet ordre quand `encoding` vaut "auto". `utf-8-sig`
#: d'abord : un CSV exporte par Excel porte un BOM, et le lire en `utf-8` nu
#: colle un caractere invisible au nom de la premiere colonne.
_ENCODING_CANDIDATES: tuple[str, ...] = ("utf-8-sig", "cp1252", "latin-1")

_DELIMITER_CANDIDATES: tuple[str, ...] = (";", ",", "\t", "|")

#: Tolerance relative sous laquelle un pas d'echantillonnage est dit uniforme.
#: Un enregistreur qui date ses mesures en millisecondes produit toujours
#: quelques microsecondes de gigue ; l'exiger parfait reviendrait a repondre
#: « non uniforme » sur tous les signaux reels.
UNIFORM_TOLERANCE = 1e-6

#: Part d'echecs de conversion au-dela de laquelle un avertissement remonte.
_CONVERSION_WARN_SHARE = 0.20

#: Part de valeurs convertibles au-dela de laquelle la detection automatique
#: retient un type.
_AUTODETECT_SHARE = 0.80

_BOOL_TRUE = frozenset({"true", "vrai", "oui", "yes", "1", "y", "o", "x"})
_BOOL_FALSE = frozenset({"false", "faux", "non", "no", "0", "n"})

_RANGE_RE = re.compile(r"^([A-Za-z]+)(\d+):([A-Za-z]+)(\d+)$")

#: Un nom de jeu finit dans un nom de fichier : il ne peut pas etre libre.
_DATASET_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")

DEFAULT_DATASET = "principal"


@dataclass(frozen=True)
class DatasetPaths:
    """Les quatre fichiers d'un jeu prepare, deja resolus par `ScratchGuard`."""

    data: Path
    schema: Path
    meta: Path
    log: Path

    def artifacts(self, display: Any) -> list[str]:
        return [display(p) for p in (self.data, self.schema, self.meta, self.log)]


def normalize_dataset_name(raw: str) -> str:
    """Valide le nom d'un jeu : il sert a fabriquer des noms de fichiers."""
    nom = normalize_column_name(raw or DEFAULT_DATASET)
    if not _DATASET_NAME_RE.match(nom):
        raise DatasetError(
            f"Nom de jeu invalide : {raw!r}. Attendu : lettres, chiffres, '_' ou '-', "
            "40 caracteres au plus.",
            hint=f"Le jeu principal s'appelle '{DEFAULT_DATASET}' ; laisse ce defaut si tu "
            "n'en prepares qu'un.",
        )
    return nom


def dataset_filenames(dataset: str) -> dict[str, str]:
    """Noms des fichiers d'un jeu dans l'execution.

    Le jeu principal garde les noms courts de la specification ; les autres
    sont suffixes, sinon deux jeux d'une meme execution s'ecraseraient.
    """
    nom = normalize_dataset_name(dataset)
    if nom == DEFAULT_DATASET:
        return {
            "data": "dataset.csv",
            "schema": "dataset.schema.json",
            "meta": "source.meta.json",
            "log": "prepare.log.json",
        }
    return {
        "data": f"dataset-{nom}.csv",
        "schema": f"dataset-{nom}.schema.json",
        "meta": f"source-{nom}.meta.json",
        "log": f"prepare-{nom}.log.json",
    }


def normalize_column_name(raw: Any) -> str:
    """Nom de colonne exploitable par du code : minuscules ASCII, `_` partout ailleurs.

    Le nom d'origine n'est pas perdu : le schema le conserve, et ce sont les
    rapports qui l'affichent. Le code, lui, ne veut pas manipuler
    `Debit (m3/h)`.
    """
    return normalize_identifier(raw, fallback="colonne")


# --------------------------------------------------------------------- lecture


def file_sha256(path: Path) -> str:
    """Empreinte de la source, lue par blocs : un CSV de 200 Mo ne tient pas en memoire."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for bloc in iter(lambda: handle.read(1 << 20), b""):
            digest.update(bloc)
    return digest.hexdigest()


def _detect_encoding(path: Path) -> str:
    """Premier encodage candidat qui decode un echantillon sans erreur.

    `latin-1` decode n'importe quoi : il est en dernier et sert de filet.
    """
    with path.open("rb") as handle:
        echantillon = handle.read(1 << 16)
    for encodage in _ENCODING_CANDIDATES:
        try:
            echantillon.decode(encodage)
        except UnicodeDecodeError:
            continue
        return encodage
    return "latin-1"


def _sample_lines(path: Path, encoding: str, count: int = 40) -> list[str]:
    with path.open("r", encoding=encoding, errors="replace", newline="") as handle:
        return [ligne for _, ligne in zip(range(count), handle, strict=False)]


def _detect_delimiter(lignes: list[str]) -> str:
    """Separateur qui apparait le plus regulierement d'une ligne a l'autre.

    Plus robuste que le simple comptage : une colonne de texte libre pleine de
    virgules ferait gagner la virgule dans un fichier pourtant separe par des
    points-virgules.
    """
    meilleur = ","
    meilleur_score = (-1.0, 0)
    for candidat in _DELIMITER_CANDIDATES:
        comptes = [ligne.count(candidat) for ligne in lignes if ligne.strip()]
        if not comptes or max(comptes) == 0:
            continue
        # Regularite : une seule valeur de compte sur toutes les lignes.
        constant = len(set(comptes)) == 1
        score = (1.0 if constant else 0.0, max(comptes))
        if score > meilleur_score:
            meilleur_score = score
            meilleur = candidat
    return meilleur


def _detect_decimal(lignes: list[str], delimiter: str) -> str:
    """Virgule ou point, decide sur les champs qui ressemblent a des nombres."""
    if delimiter == ",":
        # Une virgule ne peut pas etre a la fois separateur de colonnes et
        # separateur decimal dans un fichier lisible.
        return "."
    virgules = points = 0
    for ligne in lignes[1:]:
        for champ in ligne.rstrip("\r\n").split(delimiter):
            champ = champ.strip().strip('"')
            if re.fullmatch(r"[+-]?\d+,\d+", champ):
                virgules += 1
            elif re.fullmatch(r"[+-]?\d+\.\d+", champ):
                points += 1
    return "," if virgules > points else "."


def _parse_range(brut: str) -> tuple[str, int, int]:
    """« A1:H5000 » -> (colonnes usecols, premiere ligne, derniere ligne), 1-indexe."""
    correspondance = _RANGE_RE.match(str(brut).strip())
    if not correspondance:
        raise DatasetError(
            f"Plage invalide : {brut!r}. Attendu une plage Excel comme 'A1:H5000'.",
            hint="Omets `range` pour lire la feuille entiere.",
        )
    c1, r1, c2, r2 = correspondance.groups()
    if int(r2) < int(r1):
        raise DatasetError(f"Plage invalide : {brut!r}, la derniere ligne precede la premiere.")
    return f"{c1.upper()}:{c2.upper()}", int(r1), int(r2)


def _read_source(
    source: Path, spec: dict[str, Any], journal: dict[str, Any], warnings: list[str]
) -> Any:
    """Charge la source en DataFrame brut, sans conversion de type."""
    import pandas as pd

    suffixe = source.suffix.lower()
    if suffixe in VECTOR_SUFFIXES:
        return _read_attributes(source, spec, journal, warnings)
    if spec.get("layer") is not None:
        raise DatasetError(
            f"`layer` ne s'applique qu'a un fichier cartographique "
            f"({', '.join(VECTOR_SUFFIXES)}), pas a {source.name}."
        )
    header_row = int(spec.get("header_row") or 1)
    if header_row < 1:
        raise DatasetError("`header_row` est 1-indexee : la premiere ligne vaut 1.")
    skip_rows = [int(r) for r in (spec.get("skip_rows") or [])]

    if suffixe in EXCEL_SUFFIXES:
        return _read_excel(source, spec, journal, warnings, header_row, skip_rows)

    encodage = spec.get("encoding") or "auto"
    if encodage == "auto":
        encodage = _detect_encoding(source)
        warnings.append(f"Encodage devine : {encodage}.")
    lignes = _sample_lines(source, encodage)
    if not lignes:
        raise DatasetError(f"Le fichier est vide : {source.name}.")

    delimiteur = spec.get("delimiter") or "auto"
    if delimiteur == "auto":
        delimiteur = _detect_delimiter(lignes)
        warnings.append(f"Separateur devine : {delimiteur!r}.")

    decimale = spec.get("decimal") or "auto"
    if decimale == "auto":
        decimale = _detect_decimal(lignes, delimiteur)
        warnings.append(f"Separateur decimal devine : {decimale!r}.")

    journal["lecture"] = {
        "format": "csv",
        "encoding": encodage,
        "delimiter": delimiteur,
        "decimal": decimale,
        "header_row": header_row,
        "skip_rows": skip_rows,
    }

    a_sauter = sorted({*range(header_row - 1), *[r - 1 for r in skip_rows if r >= 1]})
    try:
        return pd.read_csv(
            source,
            sep=delimiteur,
            encoding=encodage,
            header=0,
            skiprows=a_sauter or None,
            dtype=str,
            keep_default_na=False,
            engine="python",
        )
    except UnicodeDecodeError as exc:
        raise DatasetError(
            f"Decodage impossible en {encodage} : {exc}. Precise `encoding` "
            "('utf-8', 'cp1252', 'latin-1') dans la spec.",
        ) from None
    except (ValueError, pd.errors.ParserError) as exc:
        raise DatasetError(
            f"Lecture CSV impossible : {exc}. Verifie `delimiter` et `header_row`.",
        ) from None


def _read_excel(
    source: Path,
    spec: dict[str, Any],
    journal: dict[str, Any],
    warnings: list[str],
    header_row: int,
    skip_rows: list[int],
) -> Any:
    import pandas as pd

    try:
        classeur = pd.ExcelFile(source)
    except Exception as exc:  # noqa: BLE001 - openpyxl leve des types varies
        message = str(exc).lower()
        if "password" in message or "encrypted" in message or "protect" in message:
            raise DatasetError(
                f"Classeur protege par mot de passe : {source.name}. Demande a "
                "l'utilisateur d'en enregistrer une copie non protegee.",
            ) from None
        raise DatasetError(f"Classeur illisible ({source.name}) : {exc}.") from None

    feuilles = list(classeur.sheet_names)
    demandee = spec.get("sheet")
    if demandee is None:
        feuille: Any = feuilles[0]
        if len(feuilles) > 1:
            warnings.append(
                f"Feuille non precisee : '{feuille}' retenue. Feuilles disponibles : "
                f"{', '.join(map(str, feuilles))}."
            )
    elif isinstance(demandee, int):
        if not 0 <= demandee < len(feuilles):
            raise DatasetError(
                f"Index de feuille {demandee} hors limites. Feuilles : "
                f"{', '.join(f'{i} = {n}' for i, n in enumerate(feuilles))}.",
            )
        feuille = feuilles[demandee]
    else:
        if demandee not in feuilles:
            raise DatasetError(
                f"Feuille '{demandee}' absente. Feuilles reellement presentes : "
                f"{', '.join(map(str, feuilles))}.",
            )
        feuille = demandee

    usecols = None
    nrows = None
    if spec.get("range"):
        usecols, premiere, derniere = _parse_range(spec["range"])
        if not spec.get("header_row"):
            # La plage designe le bloc utile : sa premiere ligne porte l'en-tete.
            header_row = premiere
        nrows = max(derniere - header_row, 0)

    a_sauter = sorted({*range(header_row - 1), *[r - 1 for r in skip_rows if r >= 1]})
    journal["lecture"] = {
        "format": "xlsx",
        "sheet": feuille,
        "range": spec.get("range"),
        "header_row": header_row,
        "skip_rows": skip_rows,
    }
    try:
        return pd.read_excel(
            classeur,
            sheet_name=feuille,
            header=0,
            skiprows=a_sauter or None,
            usecols=usecols,
            nrows=nrows,
        )
    except ValueError as exc:
        raise DatasetError(f"Lecture de la feuille '{feuille}' impossible : {exc}.") from None


def _read_attributes(
    source: Path, spec: dict[str, Any], journal: dict[str, Any], warnings: list[str]
) -> Any:
    """Les attributs d'une couche cartographique -- **jamais sa geometrie**.

    `read_geometry=False` ne retire pas la geometrie apres lecture : il demande
    a GDAL de ne jamais la construire. Le retour est un `pandas.DataFrame`
    ordinaire, sans colonne de geometrie ni objet Shapely dans aucune cellule
    (to_do_analysis_refonte.md §3.1). `aiw.mapping.primitives.readers` n'est
    pas appele : sa seule fonction qui rend des lignes materialise toujours la
    geometrie avant de rendre quoi que ce soit.

    Comme pour un classeur, les colonnes arrivent deja typees par le format :
    elles ne sont pas restringifiees.
    """
    try:
        import pyogrio
    except ImportError:
        raise DatasetError(
            f"Lire les attributs de {source.name} demande `pyogrio`, absent de cette "
            "installation.",
            hint=f"Lance `{VECTOR_INSTALL_COMMAND}` dans le depot ai_wrapper, ou exporte "
            "la table attributaire en .csv.",
        ) from None

    sans_objet = sorted(k for k in _TABLE_SPEC_KEYS if spec.get(k) is not None)
    if sans_objet:
        raise DatasetError(
            f"{source.name} est un fichier cartographique : {', '.join(sans_objet)} n'y a "
            "pas de sens. Pour choisir la couche, utilise `layer`.",
        )

    try:
        couches = [str(ligne[0]) for ligne in pyogrio.list_layers(str(source))]
    except Exception as exc:  # noqa: BLE001 - GDAL leve des types varies
        raise DatasetError(f"Fichier cartographique illisible ({source.name}) : {exc}.") from None
    if not couches:
        raise DatasetError(f"Aucune couche dans {source.name}.")

    demandee = spec.get("layer")
    if demandee is None:
        couche = couches[0]
        if len(couches) > 1:
            warnings.append(
                f"Couche non precisee : '{couche}' retenue. Couches disponibles : "
                f"{', '.join(couches)}."
            )
    elif str(demandee) in couches:
        couche = str(demandee)
    else:
        raise DatasetError(
            f"Couche '{demandee}' absente. Couches reellement presentes : {', '.join(couches)}."
        )

    journal["lecture"] = {"format": source.suffix.lower().lstrip("."), "layer": couche}
    try:
        return pyogrio.read_dataframe(str(source), layer=couche, read_geometry=False)
    except Exception as exc:  # noqa: BLE001 - GDAL leve des types varies
        raise DatasetError(
            f"Lecture de la couche '{couche}' de {source.name} impossible : {exc}."
        ) from None


# ------------------------------------------------------------------ conversion


def _clean_text(series: Any, na_values: set[str]) -> Any:
    """Retire les blancs de bordure et remplace les marqueurs de manquant par NA.

    Ne touche pas aux colonnes deja typees par le classeur : un nombre lu depuis
    Excel n'a pas de blancs a retirer, et le restringifier lui ferait perdre des
    decimales.
    """
    import pandas as pd

    if not (series.dtype == object or pd.api.types.is_string_dtype(series)):
        return series
    nettoye = series.astype("string").str.strip()
    return nettoye.mask(nettoye.isna() | nettoye.isin(na_values), other=pd.NA)


def _to_number(series: Any, decimal: str, thousands: str | None) -> Any:
    """Texte -> nombre, en defaisant les conventions d'ecriture du fichier."""
    import pandas as pd

    if pd.api.types.is_numeric_dtype(series):
        return pd.to_numeric(series, errors="coerce")
    texte = series.astype("string")
    if thousands:
        texte = texte.str.replace(thousands, "", regex=False)
    # Les espaces insecables servent de separateur de milliers dans les
    # exports francais et ne se voient pas a la relecture.
    texte = texte.str.replace(" ", "", regex=False).str.replace(" ", "", regex=False)
    if decimal and decimal != ".":
        texte = texte.str.replace(decimal, ".", regex=False)
    return pd.to_numeric(texte, errors="coerce")


def _vers_dates(series: Any) -> Any:
    """Dates d'une colonne sans `format` declare : ISO 8601 d'abord.

    `dayfirst=True` seul ne suffit pas. pandas deduit **un** format de la
    premiere valeur et l'applique a toute la colonne : `2016-01-11` devient
    `%Y-%d-%m`, tout jour au-dela du 12 echoue, et -- pire que la perte -- les
    lignes qui passent sont datees faux sans aucun avertissement (le 11 janvier
    devient le 1er novembre). Une date qui commence par l'annee n'est jamais
    ambigue : elle se lit en ISO. La convention jour-mois ne l'emporte que si
    elle convertit strictement davantage de valeurs.
    """
    import pandas as pd

    with catch_warnings():
        simplefilter("ignore", UserWarning)
        iso = pd.to_datetime(series, errors="coerce", format="ISO8601")
        jour_mois = pd.to_datetime(series, errors="coerce", dayfirst=True)
    return jour_mois if jour_mois.notna().sum() > iso.notna().sum() else iso


def _convert(
    series: Any, type_: str, spec_colonne: dict[str, Any], decimal: str, thousands: str | None
) -> Any:
    import pandas as pd

    if type_ == "float":
        return _to_number(series, decimal, thousands).astype("float64")
    if type_ == "int":
        nombres = _to_number(series, decimal, thousands)
        return nombres.round().astype("Int64")
    if type_ == "datetime":
        format_ = spec_colonne.get("format")
        if format_:
            return pd.to_datetime(series, format=format_, errors="coerce")
        return _vers_dates(series)
    if type_ == "bool":
        texte = series.astype("string").str.strip().str.lower()
        vrai = texte.isin(_BOOL_TRUE)
        faux = texte.isin(_BOOL_FALSE)
        return pd.Series(
            [True if v else (False if f else pd.NA) for v, f in zip(vrai, faux, strict=True)],
            index=series.index,
            dtype="boolean",
        )
    if type_ == "category":
        return series.astype("string").astype("category")
    return series.astype("string")


def _autodetect_type(series: Any, decimal: str, thousands: str | None) -> str:
    """Type retenu quand la spec n'en impose pas.

    L'ordre compte : un identifiant tout en chiffres doit rester un nombre, une
    date ne doit pas devenir une categorie, et le texte est le repli.
    """
    import pandas as pd

    presents = series.notna().sum()
    if presents == 0:
        return "text"

    if pd.api.types.is_datetime64_any_dtype(series):
        return "datetime"
    if pd.api.types.is_bool_dtype(series):
        return "bool"
    if pd.api.types.is_numeric_dtype(series):
        return "float"

    nombres = _to_number(series, decimal, thousands)
    if nombres.notna().sum() >= _AUTODETECT_SHARE * presents:
        return "float"

    # Le sondage « est-ce une date ? » porte sur un echantillon : sur 200 000
    # lignes, *deviner* le type couterait sinon plus cher que toute la
    # preparation.
    echantillon = series.dropna().head(200)
    if echantillon.empty:
        return "text"
    try:
        dates = _vers_dates(echantillon)
    except (ValueError, TypeError):
        dates = None
    if dates is not None and dates.notna().sum() >= _AUTODETECT_SHARE * len(echantillon):
        return "datetime"

    n_unique = series.nunique(dropna=True)
    if n_unique <= max(2, min(50, int(0.2 * presents))):
        return "category"
    return "text"


# --------------------------------------------------------------------- filtres


def _apply_filters(
    frame: Any,
    filtres: list[dict[str, Any]],
    journal: dict[str, Any],
    noms_derives: set[str] | None = None,
) -> tuple[Any, list[dict[str, Any]]]:
    """Applique les filtres dans l'ordre en retenant le compte apres chacun.

    Le compte intermediaire n'est pas un luxe : quand il ne reste rien, c'est
    la seule facon de dire *quel* filtre a tout elimine.

    Les filtres ne voient que la donnee d'origine. Une colonne calculee par
    `derive` n'existe pas encore a ce stade, et c'est voulu -- voir
    `prepare_dataset`.
    """
    import pandas as pd

    derivees = noms_derives or set()
    etapes: list[dict[str, Any]] = []
    courant = frame
    for index, filtre in enumerate(filtres):
        colonne = filtre.get("column")
        op = filtre.get("op")
        valeur = filtre.get("value")
        if colonne not in courant.columns:
            if normalize_column_name(colonne or "") in derivees:
                raise DatasetError(
                    f"Filtre {index + 1} : '{colonne}' est une colonne calculee par `derive`. "
                    "Les filtres portent sur la qualite de la donnee d'origine et s'appliquent "
                    "avant tout calcul : filtrer sur un resultat reviendrait a trier les "
                    "donnees d'apres la conclusion cherchee.",
                    hint="Filtre sur les colonnes sources de l'expression, ou porte la "
                    "condition dans l'expression elle-meme avec `where(...)`.",
                )
            raise DatasetError(
                f"Filtre {index + 1} : colonne '{colonne}' absente. Colonnes disponibles : "
                f"{', '.join(map(str, courant.columns))}.",
            )
        if op not in FILTER_OPS:
            raise DatasetError(
                f"Filtre {index + 1} : operateur '{op}' inconnu. Operateurs acceptes : "
                f"{', '.join(FILTER_OPS)}.",
            )

        serie = courant[colonne]
        if op == "==":
            masque = serie == valeur
        elif op == "!=":
            masque = serie != valeur
        elif op == "<":
            masque = serie < valeur
        elif op == "<=":
            masque = serie <= valeur
        elif op == ">":
            masque = serie > valeur
        elif op == ">=":
            masque = serie >= valeur
        elif op == "in":
            masque = serie.isin(_as_list(valeur, index, op))
        elif op == "not_in":
            masque = ~serie.isin(_as_list(valeur, index, op))
        elif op == "between":
            bornes = _as_list(valeur, index, op)
            if len(bornes) != 2:
                raise DatasetError(
                    f"Filtre {index + 1} : `between` attend deux bornes, recu {len(bornes)}."
                )
            masque = serie.between(bornes[0], bornes[1])
        elif op == "isnull":
            masque = serie.isna()
        elif op == "notnull":
            masque = serie.notna()
        elif op == "contains":
            masque = serie.astype("string").str.contains(str(valeur), regex=False, na=False)
        else:  # startswith
            masque = serie.astype("string").str.startswith(str(valeur), na=False)

        masque = pd.Series(masque, index=courant.index).fillna(False).astype(bool)
        avant = len(courant)
        courant = courant[masque]
        etapes.append(
            {
                "filtre": f"{colonne} {op} {valeur!r}" if valeur is not None else f"{colonne} {op}",
                "lignes_avant": avant,
                "lignes_apres": len(courant),
            }
        )

    journal["filtres"] = etapes
    if filtres and len(courant) == 0:
        coupable = next(
            (e for e in etapes if e["lignes_apres"] == 0 and e["lignes_avant"] > 0), etapes[-1]
        )
        detail = " ; ".join(
            f"{e['filtre']} : {e['lignes_avant']} -> {e['lignes_apres']}" for e in etapes
        )
        raise DatasetError(
            f"Aucune ligne ne survit aux filtres. Le filtre « {coupable['filtre']} » a vide "
            f"le jeu. Comptes apres chaque filtre : {detail}.",
            hint="Relache ce filtre, ou verifie que la colonne a bien le type attendu "
            "(un filtre numerique sur une colonne restee en texte ne garde rien).",
        )
    return courant, etapes


def _as_list(valeur: Any, index: int, op: str) -> list[Any]:
    if isinstance(valeur, list | tuple):
        return list(valeur)
    raise DatasetError(
        f"Filtre {index + 1} : `{op}` attend une liste de valeurs, recu {type(valeur).__name__}."
    )


# ---------------------------------------------------------------------- schema


def _column_stats(series: Any, type_: str) -> dict[str, Any]:
    """Statistiques d'une colonne, y compris celles que §4 lira pour son domaine."""
    import pandas as pd

    n_total = len(series)
    n_missing = int(series.isna().sum())
    stats: dict[str, Any] = {
        "n_missing": n_missing,
        "missing_share": round(n_missing / n_total, 6) if n_total else 0.0,
        "n_unique": int(series.nunique(dropna=True)),
        "is_constant": bool(series.nunique(dropna=True) <= 1),
    }

    numerique = type_ in {"float", "int"} and pd.api.types.is_numeric_dtype(series)
    if not numerique:
        stats.update(
            dict.fromkeys(
                (
                    "min",
                    "p05",
                    "median",
                    "p95",
                    "max",
                    "mean",
                    "std",
                    "skew",
                    "kurtosis",
                    "strictly_positive",
                    "has_zero",
                    "has_negative",
                )
            )
        )
        return stats

    valeurs = pd.to_numeric(series, errors="coerce").dropna().astype("float64")
    if valeurs.empty:
        stats.update(
            dict.fromkeys(("min", "p05", "median", "p95", "max", "mean", "std", "skew", "kurtosis"))
        )
        stats.update({"strictly_positive": False, "has_zero": False, "has_negative": False})
        return stats

    stats.update(
        {
            "min": _nombre(valeurs.min()),
            "p05": _nombre(valeurs.quantile(0.05)),
            "median": _nombre(valeurs.median()),
            "p95": _nombre(valeurs.quantile(0.95)),
            "max": _nombre(valeurs.max()),
            "mean": _nombre(valeurs.mean()),
            "std": _nombre(valeurs.std()),
            "skew": _nombre(valeurs.skew()) if len(valeurs) > 2 else None,
            "kurtosis": _nombre(valeurs.kurtosis()) if len(valeurs) > 3 else None,
            # Lus par §4 : sans domaine strictement positif, `ln_x` et `inv_x`
            # n'ont pas de sens et ne doivent pas etre proposes.
            "strictly_positive": bool((valeurs > 0).all()),
            "has_zero": bool((valeurs == 0).any()),
            "has_negative": bool((valeurs < 0).any()),
        }
    )
    return stats


def _nombre(valeur: Any) -> float | None:
    """Convertit en float JSON-serialisable ; `NaN` et `inf` deviennent `null`."""
    try:
        resultat = float(valeur)
    except (TypeError, ValueError):
        return None
    if math.isnan(resultat) or math.isinf(resultat):
        return None
    return round(resultat, 10)


def _uniform_sampling(frame: Any, colonnes: list[dict[str, Any]]) -> dict[str, Any]:
    """Le pas de la colonne d'abscisse est-il regulier ?

    C'est §2 qui lit cette reponse : une FFT sur un signal a pas irregulier
    donne un spectre faux, et il vaut mieux le savoir a la preparation qu'apres
    coup.
    """
    import numpy as np
    import pandas as pd

    abscisse = next((c for c in colonnes if c.get("role") == "abscisse"), None)
    if abscisse is None:
        return {"column": None, "uniform": False, "dt": None, "jitter_rel": None}

    nom = abscisse["name"]
    serie = frame[nom].dropna()
    if pd.api.types.is_datetime64_any_dtype(serie):
        valeurs = _secondes_depuis(serie, serie.min())
    else:
        valeurs = pd.to_numeric(serie, errors="coerce").dropna().to_numpy(dtype="float64")

    if valeurs.size < 3:
        return {"column": nom, "uniform": False, "dt": None, "jitter_rel": None}

    dt, jitter = mesurer_pas(np.sort(valeurs))
    if dt == 0:
        return {"column": nom, "uniform": False, "dt": 0.0, "jitter_rel": None}
    return {
        "column": nom,
        "uniform": bool(jitter <= UNIFORM_TOLERANCE),
        "dt": _nombre(dt),
        "jitter_rel": _nombre(jitter),
    }


def mesurer_pas(abscisse: Any) -> tuple[float, float]:
    """Pas median et gigue relative d'une abscisse deja ordonnee.

    **Le seul calcul de regularite du module** : la preparation l'emploie pour
    annoncer si le pas est regulier, les transformees pour decider de
    reechantillonner ou de refuser. Deux calculs independants avaient fini
    avec deux constantes de meme valeur par coincidence
    (to_do_analysis_refonte.md §3.2) ; la tolerance est `UNIFORM_TOLERANCE`,
    ici, et nulle part ailleurs.

    La gigue vaut `inf` quand le pas median est nul.
    """
    import numpy as np

    pas = np.diff(np.asarray(abscisse, dtype="float64"))
    dt = float(np.median(pas))
    if dt == 0:
        return 0.0, math.inf
    return dt, float(np.max(np.abs(pas - dt)) / abs(dt))


#: Types qu'une abscisse peut porter : une duree se calcule sur un nombre ou
#: une date, jamais sur du texte.
TYPES_ABSCISSE = frozenset({"float", "int", "datetime"})


def choisir_abscisse(schema: dict[str, Any], demandee: str = "") -> dict[str, Any]:
    """La colonne d'abscisse d'un jeu, verifiee **au moment ou on la consomme**.

    Appelee par les transformees et la fonction de transfert, jamais a la
    construction du jeu : la regression n'a pas d'abscisse, et l'exiger partout
    casserait tout jeu sans colonne de temps (to_do §3.2).

    Refuse, plutot que de choisir en silence : aucune colonne `abscisse` sans
    demande explicite ; plusieurs colonnes `abscisse`, derivees comprises ; un
    type qui n'est ni numerique ni une date -- au lieu de laisser echouer une
    conversion numpy plus loin avec un message illisible.
    """
    colonnes = {c["name"]: c for c in schema["columns"]}
    if demandee.strip():
        nom = demandee.strip()
        if nom not in colonnes:
            raise DatasetError(
                f"Abscisse '{nom}' absente du jeu. Colonnes disponibles : "
                f"{', '.join(colonnes)}."
            )
        meta = colonnes[nom]
    else:
        candidates = [c for c in schema["columns"] if c.get("role") == "abscisse"]
        if not candidates:
            raise DatasetError(
                "Aucune colonne ne porte le role 'abscisse' et aucune n'a ete precisee. "
                f"Colonnes du jeu : {', '.join(colonnes)}.",
                hint="Precise l'abscisse, ou donne `role: 'abscisse'` a la colonne de "
                "temps ou de rayon -- une colonne derivee peut la porter.",
            )
        if len(candidates) > 1:
            raise DatasetError(
                "Plusieurs colonnes portent le role 'abscisse' : "
                f"{', '.join(c['name'] for c in candidates)}. Precise laquelle employer."
            )
        meta = candidates[0]
    if meta.get("type") not in TYPES_ABSCISSE:
        raise DatasetError(
            f"L'abscisse '{meta['name']}' est de type {meta.get('type')} : une transformee "
            "demande un nombre ou une date.",
            hint="Donne-lui un type `float` ou `datetime` dans `columns` a la lecture.",
        )
    return meta


def valeurs_abscisse(frame: Any, meta: dict[str, Any]) -> Any:
    """L'abscisse en flottants ; une date devient des secondes depuis la premiere.

    Une transformee travaille sur une duree, pas sur un horodatage : l'origine
    est ramenee a zero et l'unite devient la seconde.
    """
    import numpy as np

    serie = frame[meta["name"]]
    if meta["type"] == "datetime":
        return _secondes_depuis(serie, serie.iloc[0])
    return np.asarray(serie, dtype="float64")


def _secondes_depuis(serie: Any, origine: Any) -> Any:
    """Secondes ecoulees depuis `origine`, quelle que soit l'unite interne.

    `astype("int64") / 1e9` supposait des nanosecondes ; selon la version de
    pandas et la facon dont la date a ete lue, l'unite interne est la
    microseconde, et une duree de dix secondes devenait un centieme --
    un spectre faux d'un facteur mille, sans rien qui le signale.
    """
    return (serie - origine).dt.total_seconds().to_numpy(dtype="float64")


# ------------------------------------------------------------------ preparation


@dataclass
class JeuLu:
    """Un jeu normalise en memoire, avant toute ecriture.

    Ne porte **aucun chemin** : `meta` ne garde que le chemin *affiche* de la
    source et son empreinte (danger n2 du to_do d'analyse -- un objet qui
    memoriserait un chemin rouvrirait l'invariant n1).
    """

    frame: Any
    schema: dict[str, Any]
    meta: dict[str, Any]
    journal: dict[str, Any]


def prepare_dataset(
    source: Path,
    display_source: str,
    spec: dict[str, Any] | None,
    *,
    run_id: str,
    dataset: str,
    paths: DatasetPaths,
    max_rows: int,
    max_columns: int,
    max_source_bytes: int,
    random_seed: int,
) -> dict[str, Any]:
    """Lit une source utilisateur et ecrit le jeu normalise dans le temporaire.

    `source` vient de `WorkspaceGuard.resolve()`, les chemins de `paths` de
    `ScratchGuard.resolve()`. Ce module n'en construit aucun autre. La lecture
    elle-meme est `lire_jeu()` ; cette fonction n'y ajoute que l'ecriture.
    """
    lu = lire_jeu(
        source,
        display_source,
        spec,
        run_id=run_id,
        dataset=dataset,
        max_rows=max_rows,
        max_columns=max_columns,
        max_source_bytes=max_source_bytes,
        random_seed=random_seed,
    )
    _write_dataset(lu.frame, paths.data, lu.schema["columns"])
    _write_json(paths.schema, lu.schema)
    _write_json(paths.meta, lu.meta)
    _write_json(paths.log, lu.journal)
    return lu.schema


def lire_jeu(
    source: Path,
    display_source: str,
    spec: dict[str, Any] | None,
    *,
    run_id: str,
    dataset: str,
    max_rows: int,
    max_columns: int,
    max_source_bytes: int,
    random_seed: int,
) -> JeuLu:
    """Lit une source utilisateur et rend le jeu normalise, sans rien ecrire.

    `source` vient de `WorkspaceGuard.resolve()` ; elle est lue, jamais
    modifiee. C'est le chemin du plan d'analyse, qui garde tout en memoire
    (to_do_analysis_refonte.md §2.8), et celui de `prepare_dataset()`, qui
    ecrit ensuite dans le temporaire : un seul code de lecture pour les deux.

    L'ordre des traitements est : colonnes et types, `filters`, `derive`,
    `dropna`, `sort_by`, `dedupe_on`, `sample`.

    `filters` passe **avant** `derive`, et ce n'est pas un detail
    d'implementation : un filtre est la pour ecarter une donnee d'origine
    douteuse -- un debit negatif, un capteur hors service, un site hors du
    perimetre d'etude. Le laisser porter sur une colonne calculee reviendrait a
    trier les donnees d'apres un resultat, ce qui fabrique la conclusion qu'on
    cherchait. Un filtre sur une colonne derivee est donc refuse, avec le
    message qui explique quoi faire a la place.
    """
    spec = dict(spec or {})
    warnings: list[str] = []
    journal: dict[str, Any] = {"run_id": run_id, "dataset": dataset, "spec": spec}

    if source.suffix.lower() not in SOURCE_SUFFIXES:
        raise DatasetError(
            f"Extension {source.suffix or '(aucune)'} non geree pour une source de donnees. "
            f"Extensions acceptees : {', '.join(SOURCE_SUFFIXES)}.",
            hint="Demande a l'utilisateur d'exporter son fichier en .csv ou .xlsx.",
        )

    taille = source.stat().st_size
    if taille > max_source_bytes:
        raise DatasetError(
            f"{display_source} pese {taille // (1024 * 1024)} Mo, au-dela des "
            f"{max_source_bytes // (1024 * 1024)} Mo acceptes. Restreins la lecture avec "
            "`range` (classeur) ou reduis le jeu avec `sample`.",
        )

    brut = _read_source(source, spec, journal, warnings)
    n_rows_source = int(len(brut))
    if n_rows_source == 0:
        raise DatasetError(
            f"Aucune ligne de donnees dans {display_source}. Verifie `header_row` "
            "(1-indexee) et, pour un classeur, la feuille visee.",
        )

    frame, colonnes_meta = _build_columns(brut, spec, journal, warnings)
    if len(colonnes_meta) > max_columns:
        raise DatasetError(
            f"{len(colonnes_meta)} colonnes retenues, au-dela des {max_columns} acceptees. "
            "Restreins la selection avec `columns` et `keep_unlisted_columns: false`.",
        )
    _verifier_forme_derive(spec.get("derive"))
    # Les noms derives sont connus avant d'etre calcules : c'est ce qui permet
    # de dire a l'agent *pourquoi* son filtre est refuse, plutot que de lui
    # renvoyer une colonne introuvable.
    noms_derives = {
        normalize_column_name(entree.get("name") or "") for entree in (spec.get("derive") or [])
    }
    frame, _ = _apply_filters(frame, list(spec.get("filters") or []), journal, noms_derives)
    frame, colonnes_meta = _apply_derive(frame, spec, colonnes_meta, journal, warnings)
    frame = _apply_dropna(frame, spec, colonnes_meta, journal, warnings)
    frame = _apply_sort(frame, spec, journal)
    frame = _apply_dedupe(frame, spec, journal, warnings)
    frame, echantillonnage = _apply_sample(
        frame, spec, colonnes_meta, journal, warnings, max_rows, random_seed
    )

    if len(frame) == 0:
        raise DatasetError(
            "Le jeu prepare ne contient plus aucune ligne. Regarde `prepare.log.json` "
            "pour voir a quelle etape elles ont disparu.",
        )

    frame = frame.reset_index(drop=True)
    for meta in colonnes_meta:
        meta.update(_column_stats(frame[meta["name"]], meta["type"]))

    schema = {
        "run_id": run_id,
        "dataset": dataset,
        "source": {
            "display_path": display_source,
            "sha256": file_sha256(source),
            "sheet": journal.get("lecture", {}).get("sheet"),
        },
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "n_rows": int(len(frame)),
        "n_rows_source": n_rows_source,
        "columns": colonnes_meta,
        "sampling": echantillonnage,
        # Ce qui fixe l'ordre des lignes : l'automate en mode sequentiel le lit,
        # plutot que de supposer que le fichier est chronologique.
        "ordre_lignes": {"trie_par": journal.get("sort_by")},
        "uniform_sampling": _uniform_sampling(frame, colonnes_meta),
        "warnings": warnings,
    }
    meta = {
        "display_path": display_source,
        "sha256": schema["source"]["sha256"],
        "size_bytes": source.stat().st_size,
        "mtime": datetime.fromtimestamp(source.stat().st_mtime, timezone.utc).isoformat(
            timespec="seconds"
        ),
        "suffix": source.suffix.lower(),
    }
    journal["resultat"] = {"n_rows": int(len(frame)), "n_columns": len(colonnes_meta)}
    return JeuLu(frame=frame, schema=schema, meta=meta, journal=journal)


def relire_comme_prepare(lu: JeuLu) -> Any:
    """Le `DataFrame` que `load_prepared()` rendrait apres `prepare_dataset()`.

    Les fonctions de calcul ont toujours recu le jeu *relu* depuis le CSV
    normalise, jamais le `DataFrame` sorti de la preparation : types
    reinferes par pandas, dates reconverties, categories redevenues du texte.
    Leur donner l'autre forme changerait leur entree sans que rien ne le
    signale. Le plan d'analyse passe donc par le meme aller-retour, en memoire
    plutot que sur disque.
    """
    import io

    tampon = io.StringIO()
    _write_dataset(lu.frame, tampon, lu.schema["columns"])
    tampon.seek(0)
    return _relire_csv(tampon, lu.schema)


def _build_columns(
    brut: Any, spec: dict[str, Any], journal: dict[str, Any], warnings: list[str]
) -> tuple[Any, list[dict[str, Any]]]:
    """Selection, renommage, typage. Renvoie le DataFrame et le meta de chaque colonne."""
    import pandas as pd

    lecture = journal.get("lecture", {})
    decimal = lecture.get("decimal", ".")
    thousands = spec.get("thousands") or None
    na_values = set(spec.get("na_values") or DEFAULT_NA_VALUES) | {""}
    colonnes_spec: dict[str, Any] = dict(spec.get("columns") or {})
    garder_non_listees = spec.get("keep_unlisted_columns", True) is not False

    sources = [str(c) for c in brut.columns]
    vides = [i for i, nom in enumerate(sources) if not nom.strip() or nom.startswith("Unnamed:")]
    for i in vides:
        sources[i] = f"colonne_{i + 1}"
    if vides:
        warnings.append(f"{len(vides)} en-tete(s) vide(s) remplacee(s) par 'colonne_<n>'.")

    normalises, collisions = _deduplicate([normalize_column_name(nom) for nom in sources])
    if collisions:
        warnings.append(f"En-tetes en double, suffixes ajoutes : {', '.join(collisions)}.")

    conversions: list[dict[str, Any]] = []
    donnees: dict[str, Any] = {}
    metas: list[dict[str, Any]] = []
    abscisses: list[str] = []

    for position, (source_name, nom) in enumerate(zip(sources, normalises, strict=True)):
        # La spec designe les colonnes par leur nom d'origine ; on accepte aussi
        # le nom normalise, parce que c'est celui que l'agent a sous les yeux
        # apres un premier `analysis_describe`.
        reglage = colonnes_spec.get(source_name) or colonnes_spec.get(nom) or {}
        if reglage.get("drop"):
            continue
        if not reglage and not garder_non_listees:
            continue

        serie = _clean_text(brut.iloc[:, position], na_values)
        type_ = reglage.get("type")
        if type_ is None:
            type_ = _autodetect_type(serie, decimal, thousands)
            warnings.append(f"Type devine pour '{nom}' : {type_}.")
        elif type_ not in COLUMN_TYPES:
            raise DatasetError(
                f"Type '{type_}' inconnu pour la colonne '{source_name}'. Types acceptes : "
                f"{', '.join(COLUMN_TYPES)}.",
            )

        avant = serie.notna()
        converti = _convert(serie, type_, reglage, decimal, thousands)
        perdus = avant & converti.isna()
        n_echecs = int(perdus.sum())
        if n_echecs:
            exemples = [str(v) for v in serie[perdus].head(5).tolist()]
            conversions.append(
                {
                    "colonne": nom,
                    "type": type_,
                    "echecs": n_echecs,
                    "sur": int(avant.sum()),
                    "exemples": exemples,
                }
            )
            if n_echecs > _CONVERSION_WARN_SHARE * max(int(avant.sum()), 1):
                warnings.append(
                    f"Colonne '{nom}' : {n_echecs} valeur(s) sur {int(avant.sum())} n'ont pas "
                    f"pu etre converties en {type_} et sont devenues manquantes. "
                    f"Exemples : {', '.join(exemples)}."
                )

        nom_final = normalize_column_name(reglage["name"]) if reglage.get("name") else nom
        role = reglage.get("role")
        if role is not None and role not in COLUMN_ROLES:
            raise DatasetError(
                f"Role '{role}' inconnu pour '{source_name}'. Roles acceptes : "
                f"{', '.join(COLUMN_ROLES)}.",
            )
        if role == "abscisse":
            abscisses.append(nom_final)

        donnees[nom_final] = converti
        metas.append(
            {
                "name": nom_final,
                "source_name": source_name,
                "unit": reglage.get("unit"),
                "type": type_,
                "role": role,
                "derived": False,
            }
        )

    if not donnees:
        raise DatasetError(
            "Aucune colonne retenue. Avec `keep_unlisted_columns: false`, seules les "
            "colonnes listees dans `columns` sont gardees ; verifie que leurs noms "
            f"correspondent a ceux du fichier : {', '.join(sources[:20])}.",
        )
    if len(abscisses) > 1:
        raise DatasetError(
            f"Plusieurs colonnes portent le role 'abscisse' : {', '.join(abscisses)}. "
            "Un jeu de donnees n'en admet qu'une.",
        )

    inconnues = [
        cle
        for cle in colonnes_spec
        if cle not in sources and normalize_column_name(cle) not in normalises
    ]
    if inconnues:
        warnings.append(
            f"Colonnes de la spec absentes du fichier, ignorees : {', '.join(inconnues)}. "
            f"Colonnes lues : {', '.join(sources[:20])}."
        )

    journal["conversions"] = conversions
    return pd.DataFrame(donnees), metas


#: La forme attendue, citee telle quelle dans le refus : c'est la seule chose
#: dont l'agent a besoin pour corriger son appel.
_FORME_DERIVE = '[{"name": "debit_ln", "expr": "ln(debit)", "role": "entree"}, ...]'


def _verifier_forme_derive(derive: Any) -> None:
    """`derive` est une **liste ordonnee** d'entrees `{name, expr, role?}`.

    L'ordre compte -- une expression peut utiliser la colonne derivee juste
    avant elle --, et c'est pourquoi un dictionnaire `{nom: expression}`, plus
    court a ecrire, n'est pas accepte. Il faisait echouer la lecture sur un
    `AttributeError` sans rapport avec l'erreur reelle.
    """
    if derive is None:
        return
    if not isinstance(derive, list) or not all(isinstance(e, dict) for e in derive):
        raise DatasetError(
            f"`derive` doit etre une liste d'entrees {{name, expr, role?}}, dans l'ordre "
            f"de calcul -- recu : {type(derive).__name__}. Forme attendue : {_FORME_DERIVE}",
        )


def _apply_derive(
    frame: Any,
    spec: dict[str, Any],
    metas: list[dict[str, Any]],
    journal: dict[str, Any],
    warnings: list[str],
) -> tuple[Any, list[dict[str, Any]]]:
    """Colonnes calculees, dans l'ordre : une expression peut utiliser la precedente."""
    calculs: list[dict[str, Any]] = []
    for entree in spec.get("derive") or []:
        nom = normalize_column_name(entree.get("name") or "")
        expression = entree.get("expr")
        if not entree.get("name"):
            raise DatasetError("Une entree de `derive` n'a pas de `name`.")
        if nom in frame.columns:
            raise DatasetError(
                f"La colonne derivee '{nom}' existe deja dans le jeu. Choisis un autre nom.",
            )
        role = entree.get("role")
        if role is not None and role not in COLUMN_ROLES:
            raise DatasetError(
                f"Role '{role}' inconnu pour la colonne derivee '{nom}'. Roles acceptes : "
                f"{', '.join(COLUMN_ROLES)}.",
            )
        valeurs = evaluate_expression(str(expression), frame)
        frame = frame.assign(**{nom: valeurs})
        metas.append(
            {
                "name": nom,
                "source_name": f"= {expression}",
                "unit": entree.get("unit"),
                "type": "float",
                "role": entree.get("role"),
                "derived": True,
            }
        )
        calculs.append({"colonne": nom, "expr": expression})
        n_manquants = int(frame[nom].isna().sum())
        if n_manquants:
            warnings.append(
                f"Colonne derivee '{nom}' : {n_manquants} valeur(s) indefinies "
                "(division par zero, logarithme d'un negatif...)."
            )
    journal["derive"] = calculs
    # L'unicite de l'abscisse se recompte ici, colonnes sources et derivees
    # ensemble : `_build_columns()` ne voit que les premieres, et une derivee
    # qui recoit ce role en second passerait sinon, laissant les transformees
    # prendre la premiere des deux sans le dire.
    abscisses = [m["name"] for m in metas if m.get("role") == "abscisse"]
    if len(abscisses) > 1:
        raise DatasetError(
            f"Plusieurs colonnes portent le role 'abscisse' : {', '.join(abscisses)}. "
            "Un jeu de donnees n'en admet qu'une, colonnes derivees comprises.",
        )
    return frame, metas


def _apply_dropna(
    frame: Any,
    spec: dict[str, Any],
    metas: list[dict[str, Any]],
    journal: dict[str, Any],
    warnings: list[str],
) -> Any:
    mode = spec.get("dropna") or "any_used"
    if mode not in DROPNA_MODES:
        raise DatasetError(
            f"`dropna` vaut '{mode}', attendu : {', '.join(DROPNA_MODES)}.",
        )
    avant = len(frame)
    if mode == "none":
        retenu = frame
    elif mode == "all_columns":
        retenu = frame.dropna(how="any")
    else:
        # « any_used » : les colonnes explicitement mises de cote ne doivent pas
        # faire perdre une ligne par ailleurs complete.
        utiles = [m["name"] for m in metas if m.get("role") != "ignore"]
        retenu = frame.dropna(subset=utiles, how="any") if utiles else frame
    journal["dropna"] = {"mode": mode, "lignes_avant": avant, "lignes_apres": len(retenu)}
    if avant and len(retenu) < avant:
        warnings.append(
            f"{avant - len(retenu)} ligne(s) retirees pour valeur manquante (dropna='{mode}')."
        )
    return retenu


def _apply_sort(frame: Any, spec: dict[str, Any], journal: dict[str, Any]) -> Any:
    colonne = spec.get("sort_by")
    if not colonne:
        return frame
    nom = normalize_column_name(colonne)
    if nom not in frame.columns:
        raise DatasetError(
            f"`sort_by` designe '{colonne}', absente du jeu. Colonnes : "
            f"{', '.join(map(str, frame.columns))}.",
        )
    journal["sort_by"] = nom
    return frame.sort_values(nom, kind="stable")


def _apply_dedupe(
    frame: Any, spec: dict[str, Any], journal: dict[str, Any], warnings: list[str]
) -> Any:
    cles = spec.get("dedupe_on")
    if not cles:
        return frame
    noms = [normalize_column_name(c) for c in cles]
    absentes = [n for n in noms if n not in frame.columns]
    if absentes:
        raise DatasetError(
            f"`dedupe_on` designe des colonnes absentes : {', '.join(absentes)}. "
            f"Colonnes : {', '.join(map(str, frame.columns))}.",
        )
    doublons = int(frame.duplicated(subset=noms, keep="first").sum())
    journal["dedupe_on"] = {"colonnes": noms, "doublons": doublons}
    if doublons:
        warnings.append(
            f"{doublons} doublon(s) sur ({', '.join(noms)}) : la premiere occurrence est gardee."
        )
    return frame.drop_duplicates(subset=noms, keep="first")


def _apply_sample(
    frame: Any,
    spec: dict[str, Any],
    metas: list[dict[str, Any]],
    journal: dict[str, Any],
    warnings: list[str],
    max_rows: int,
    random_seed: int,
) -> tuple[Any, dict[str, Any]]:
    reglage = dict(spec.get("sample") or {})
    plafond = int(reglage.get("max_rows") or max_rows)
    methode = reglage.get("method") or "systematic"
    graine = int(reglage.get("seed") or random_seed)

    if methode not in SAMPLE_METHODS:
        raise DatasetError(
            f"`sample.method` vaut '{methode}', attendu : {', '.join(SAMPLE_METHODS)}.",
        )
    if len(frame) <= plafond:
        journal["sample"] = {"applique": False, "lignes": len(frame)}
        return frame, {"applied": False, "method": None, "kept": int(len(frame))}

    if methode == "head":
        retenu = frame.head(plafond)
    elif methode == "random":
        retenu = frame.sample(n=plafond, random_state=graine).sort_index()
    else:
        pas = max(1, -(-len(frame) // plafond))
        retenu = frame.iloc[::pas]

    signaux = [m["name"] for m in metas if m.get("role") == "signal"]
    if signaux:
        warnings.append(
            f"ECHANTILLONNAGE SUR UN SIGNAL : {len(frame)} lignes ramenees a {len(retenu)} "
            f"(methode '{methode}') alors que {', '.join(signaux)} porte(nt) le role 'signal'. "
            "Le spectre et la fonction de transfert calcules ensuite ne decriront plus le "
            "signal d'origine. Releve `sample.max_rows` ou decoupe l'enregistrement."
        )
    else:
        warnings.append(
            f"{len(frame)} lignes ramenees a {len(retenu)} par echantillonnage '{methode}'."
        )

    journal["sample"] = {
        "applique": True,
        "methode": methode,
        "max_rows": plafond,
        "seed": graine,
        "lignes": len(retenu),
    }
    return retenu, {"applied": True, "method": methode, "kept": int(len(retenu))}


def _write_dataset(frame: Any, cible: Any, metas: list[dict[str, Any]]) -> None:
    """Ecrit le jeu normalise : UTF-8 sans BOM, virgule, point decimal, sauts `\\n`."""
    import pandas as pd

    sortie = frame.copy()
    for meta in metas:
        if meta["type"] == "datetime" and pd.api.types.is_datetime64_any_dtype(
            sortie[meta["name"]]
        ):
            sortie[meta["name"]] = sortie[meta["name"]].dt.strftime("%Y-%m-%dT%H:%M:%S")
    sortie.to_csv(
        cible,
        index=False,
        sep=",",
        decimal=".",
        encoding="utf-8",
        lineterminator="\n",
        date_format="%Y-%m-%dT%H:%M:%S",
    )


def _write_json(cible: Path, contenu: dict[str, Any]) -> None:
    cible.write_text(
        json.dumps(contenu, ensure_ascii=False, indent=2, default=str) + "\n",
        encoding="utf-8",
        newline="\n",
    )


# ----------------------------------------------------------------- description


def load_prepared(paths: DatasetPaths) -> tuple[Any, dict[str, Any]]:
    """Relit un jeu prepare et son schema, avec les bons types."""
    if not paths.schema.exists():
        raise DatasetError(
            f"Jeu non prepare : {paths.schema.name} est absent de l'execution. "
            "Appelle analysis_prepare avant.",
        )
    schema = json.loads(paths.schema.read_text(encoding="utf-8"))
    return _relire_csv(paths.data, schema), schema


def _relire_csv(source: Any, schema: dict[str, Any]) -> Any:
    """Relecture du CSV normalise -- un fichier ou un tampon, meme traitement."""
    import pandas as pd

    dates = [c["name"] for c in schema["columns"] if c["type"] == "datetime"]
    frame = pd.read_csv(source, sep=",", decimal=".", encoding="utf-8")
    for colonne in dates:
        if colonne in frame.columns:
            frame[colonne] = pd.to_datetime(frame[colonne], errors="coerce")
    return frame


def describe_dataset(paths: DatasetPaths, *, top_pairs: int = 30) -> dict[str, Any]:
    """Schema, correlations et colonnes problematiques d'un jeu deja prepare.

    Les correlations sont rendues en **liste des paires les plus fortes** et non
    en matrice : une matrice 200x200 dans une reponse d'outil est illisible pour
    un humain et inexploitable pour un modele.
    """
    import pandas as pd

    frame, schema = load_prepared(paths)
    diagnostic = diagnostiquer_colonnes(frame, schema)

    modalites: dict[str, Any] = {}
    for colonne in schema["columns"]:
        if colonne["type"] != "category" or colonne["name"] not in frame.columns:
            continue
        comptes = frame[colonne["name"]].value_counts(dropna=True).head(10)
        modalites[colonne["name"]] = [
            {"valeur": str(v), "n": int(n)} for v, n in comptes.items()
        ]

    return {
        "schema": schema,
        "n_rows": int(len(frame)),
        "top_correlations": diagnostic["paires"][:top_pairs],
        "n_correlation_pairs": len(diagnostic["paires"]),
        "redundant_pairs": diagnostic["redondantes"],
        "categorical_modalities": modalites,
        "columns_to_consider_dropping": diagnostic["a_ecarter"],
        "pandas_version": pd.__version__,
    }


#: Part de manquants au-dela de laquelle une colonne est signalee (et, en
#: posture « filtrer », retiree). Un litteral sans nom jusqu'a la refonte.
SEUIL_MANQUANTS = 0.30

#: `|r|` de Pearson au-dela duquel deux colonnes sont dites redondantes.
SEUIL_REDONDANCE = 0.98

#: Nombre de valeurs distinctes sous lequel (inclus) une colonne est dite
#: quasi-constante.
MAX_VALEURS_QUASI_CONSTANTE = 2


def diagnostiquer_colonnes(
    frame: Any,
    schema: dict[str, Any],
    *,
    colonnes: list[str] | None = None,
    max_missing_share: float = SEUIL_MANQUANTS,
    max_abs_correlation: float = SEUIL_REDONDANCE,
) -> dict[str, Any]:
    """Le diagnostic de qualite des colonnes -- **un seul calcul**, deux usages.

    `describe_dataset()` le rend tel quel ; la DQC d'une regression
    (`SeuilsRegression`) le lit en posture « decrire » ou « filtrer » sur le
    meme resultat, jamais par un second calcul qui finirait par diverger.

    `colonnes` restreint le diagnostic a des colonnes candidates ; `None` le
    fait porter sur tout le jeu. Chaque entree de `a_ecarter` porte un
    `critere` stable (`constante`, `quasi-constante`, `manquants`) a cote du
    `motif` lisible.
    """
    retenues = None if colonnes is None else set(colonnes)
    metas = [c for c in schema["columns"] if retenues is None or c["name"] in retenues]

    numeriques = [
        c["name"] for c in metas if c["type"] in {"float", "int"} and c["name"] in frame.columns
    ]
    utilisables = [n for n in numeriques if frame[n].nunique(dropna=True) > 1]

    paires: list[dict[str, Any]] = []
    redondantes: list[dict[str, Any]] = []
    if len(utilisables) >= 2:
        pearson = frame[utilisables].corr(method="pearson")
        spearman = frame[utilisables].corr(method="spearman")
        for i, a in enumerate(utilisables):
            for b in utilisables[i + 1 :]:
                r = _nombre(pearson.loc[a, b])
                rho = _nombre(spearman.loc[a, b])
                if r is None and rho is None:
                    continue
                paires.append({"a": a, "b": b, "pearson": r, "spearman": rho})
                if r is not None and abs(r) > max_abs_correlation:
                    redondantes.append({"a": a, "b": b, "pearson": r})
        paires.sort(key=lambda p: abs(p["pearson"] or 0.0), reverse=True)

    a_ecarter: list[dict[str, str]] = []
    for colonne in metas:
        if colonne.get("is_constant"):
            a_ecarter.append(
                {"colonne": colonne["name"], "critere": "constante", "motif": "constante"}
            )
        elif (colonne.get("n_unique") or 0) <= MAX_VALEURS_QUASI_CONSTANTE:
            a_ecarter.append(
                {
                    "colonne": colonne["name"],
                    "critere": "quasi-constante",
                    "motif": f"quasi-constante (<= {MAX_VALEURS_QUASI_CONSTANTE} valeurs)",
                }
            )
        if (colonne.get("missing_share") or 0.0) > max_missing_share:
            part = round(100 * colonne["missing_share"], 1)
            a_ecarter.append(
                {
                    "colonne": colonne["name"],
                    "critere": "manquants",
                    "motif": f"{part} % de manquants",
                }
            )

    return {"paires": paires, "redondantes": redondantes, "a_ecarter": a_ecarter}
