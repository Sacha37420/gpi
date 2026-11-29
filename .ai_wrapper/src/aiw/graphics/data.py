"""Entree des nombres : par un fichier designe, ou declares saisis. Jamais autrement.

C'est la moitie structurelle de la regle qui prime sur toutes les autres. Une
serie entre par **deux formes, et deux seulement** :

* `{"du_fichier": {"chemin": ..., "colonne": ...}}` -- l'utilisateur peut
  verifier ce qui a ete lu ;
* `{"litteral": [...], "origine": "utilisateur"}` -- l'agent declare qu'il ecrit
  des nombres, et la declaration est **obligatoire**. Un litteral sans origine
  est refuse, exactement comme une emprise cartographique litterale.

**Ce module ne calcule rien**, et il n'en a pas les moyens : ni numpy, ni
pandas, ni scipy. La lecture se fait avec le module `csv` de la bibliotheque
standard et `openpyxl`, tous deux du socle. Un test echoue si un import de
calcul apparait dans le paquet.

**Rien n'est comble.** Une cellule vide ou non convertible devient une valeur
manquante, comptee et rapportee. Elle se trace comme une interruption de la
courbe -- jamais comme un zero, jamais interpolee. Il n'existe aucun parametre
`remplir_les_trous`.

**Rien n'est echantillonne.** Au-dela du plafond, c'est un refus **avec le
compte reel** : une decimation silencieuse change ce qu'on voit sans que rien ne
le montre.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import SeriesError
from ..names import deduplicate, normalize_identifier

#: Extensions lisibles. Le CSV passe par la bibliotheque standard, le classeur
#: par openpyxl : deux formats, deux chemins, et aucun troisieme qui demanderait
#: une bibliotheque de plus.
READABLE_SUFFIXES: tuple[str, ...] = (".csv", ".txt", ".tsv", ".xlsx", ".xlsm")

#: Encodages essayes dans l'ordre. `utf-8-sig` d'abord parce qu'Excel ecrit une
#: marque d'ordre d'octets que `utf-8` seul laisserait dans le premier entete --
#: la colonne s'appellerait alors `﻿date` et resterait introuvable.
ENCODAGES: tuple[str, ...] = ("utf-8-sig", "cp1252", "latin-1")

#: Separateurs candidats. Le point-virgule est cite en premier : c'est celui des
#: exports Excel francais, et le plus courant dans les jeux de ce depot.
SEPARATEURS: tuple[str, ...] = (";", ",", "\t", "|")

#: Un nombre a virgule decimale, forme francaise. Sert a decider si une colonne
#: se lit avec la virgule -- decision qui se prend sur la donnee, jamais sur la
#: locale de la machine, qui n'a rien a voir avec celle du fichier.
_DECIMALE_VIRGULE = re.compile(r"^\s*-?\d{1,3}(?: \d{3}|\d*)(?:,\d+)\s*$")

#: Ce qui compte comme absence. Une chaine vide, mais aussi les marqueurs que les
#: tableurs ecrivent : les traiter comme du texte les ferait compter en valeurs
#: non convertibles, ce qui est vrai mais moins utile a dire.
_ABSENCES = frozenset({"", "-", "n/a", "na", "nan", "null", "none", "#n/a", "#valeur!"})


@dataclass
class Colonne:
    """Ce qu'on peut dire d'une colonne **sans en montrer les valeurs**.

    Volontairement sans echantillon. Un outil de description qui recracherait les
    valeurs en clair inviterait l'agent a les recopier en litteraux plutot qu'a
    designer la colonne -- c'est-a-dire a contourner exactement ce que ce module
    protege.
    """

    nom: str
    nom_normalise: str
    index: int
    total: int
    manquantes: int
    numeriques: int

    @property
    def nature(self) -> str:
        renseignees = self.total - self.manquantes
        if renseignees == 0:
            return "vide"
        return "numerique" if self.numeriques >= renseignees * 0.9 else "texte"

    def to_dict(self) -> dict[str, Any]:
        return {
            "nom": self.nom,
            "nom_normalise": self.nom_normalise,
            "index": self.index,
            "lignes": self.total,
            "manquantes": self.manquantes,
            "nature": self.nature,
        }


@dataclass
class Table:
    """Une table lue, ses colonnes et ce que la lecture a du deviner."""

    chemin: Path
    feuille: str
    colonnes: list[Colonne]
    valeurs: dict[str, list[str]]
    warnings: list[str] = field(default_factory=list)
    encodage: str = ""
    separateur: str = ""

    @property
    def lignes(self) -> int:
        return self.colonnes[0].total if self.colonnes else 0

    def colonne(self, nom: str) -> Colonne:
        """Colonne par son nom d'origine ou normalise, ou refus qui **liste les vrais**.

        Jamais de rapprochement au plus proche : demander `code_insee` la ou le
        fichier porte `insee_com` doit echouer bruyamment, pas silencieusement
        sur la colonne voisine.
        """
        cible = str(nom or "").strip()
        normalise = normalize_identifier(cible)
        for colonne in self.colonnes:
            if colonne.nom == cible or colonne.nom_normalise == normalise:
                return colonne
        reels = ", ".join(colonne.nom for colonne in self.colonnes)
        raise SeriesError(
            f"Colonne inconnue : {nom!r}. Colonnes reellement presentes dans "
            f"{self.chemin.name}"
            f"{f' (feuille {self.feuille})' if self.feuille else ''} : {reels}."
        )


# ------------------------------------------------------------------- lecture


def read_table(chemin: Path, feuille: str = "") -> Table:
    """Lit un CSV ou un classeur **sans jamais le modifier**.

    Le chemin arrive deja resolu par le gardien du dossier autorise : ce module
    ne construit aucun chemin.
    """
    suffixe = chemin.suffix.lower()
    if suffixe in (".xlsx", ".xlsm"):
        return _lire_classeur(chemin, feuille)
    return _lire_csv(chemin)


def _lire_csv(chemin: Path) -> Table:
    """CSV par la bibliotheque standard : encodage, separateur, et ce qui a ete devine."""
    octets = chemin.read_bytes()
    texte, encodage, avertissements = _decoder(octets, chemin)
    separateur = _sniffer(texte)
    if separateur != ";":
        avertissements.append(
            f"Separateur devine : {separateur!r}. Si la lecture parait fausse, c'est la "
            "premiere chose a verifier."
        )

    lecteur = csv.reader(io.StringIO(texte, newline=""), delimiter=separateur)
    lignes = list(lecteur)
    if not lignes:
        raise SeriesError(f"Le fichier {chemin.name} est vide.")

    entetes, collisions = deduplicate(
        [normalize_identifier(cellule, fallback=f"colonne_{i + 1}") for i, cellule in enumerate(lignes[0])]
    )
    if collisions:
        avertissements.append(
            f"Entetes ramenes au meme nom : {', '.join(collisions)}. Une colonne en "
            "aurait ecrase une autre."
        )
    return _assembler(chemin, "", lignes[0], entetes, lignes[1:], avertissements, encodage, separateur)


def _lire_classeur(chemin: Path, feuille: str) -> Table:
    """Classeur par openpyxl, en lecture seule et sans formules recalculees."""
    from openpyxl import load_workbook

    classeur = load_workbook(chemin, read_only=True, data_only=True)
    try:
        # Releve avant fermeture : un classeur en lecture seule ne repond plus
        # une fois ferme, et l'avertissement sur les feuilles se construit apres.
        onglets = list(classeur.sheetnames)
        if feuille and feuille not in onglets:
            raise SeriesError(
                f"Feuille inconnue : {feuille!r}. Feuilles du classeur : "
                f"{', '.join(onglets)}."
            )
        onglet = classeur[feuille] if feuille else classeur[onglets[0]]
        lignes = [
            ["" if cellule is None else str(cellule) for cellule in ligne]
            for ligne in onglet.iter_rows(values_only=True)
        ]
        nom_feuille = onglet.title
    finally:
        classeur.close()

    if not lignes:
        raise SeriesError(f"La feuille {feuille or '(premiere)'} de {chemin.name} est vide.")

    avertissements: list[str] = []
    if not feuille and len(onglets) > 1:
        avertissements.append(
            f"Premiere feuille retenue ({nom_feuille}) ; le classeur en compte "
            f"{len(onglets)}. Nomme-la si ce n'est pas la bonne."
        )
    entetes, collisions = deduplicate(
        [normalize_identifier(c, fallback=f"colonne_{i + 1}") for i, c in enumerate(lignes[0])]
    )
    if collisions:
        avertissements.append(f"Entetes ramenes au meme nom : {', '.join(collisions)}.")
    return _assembler(chemin, nom_feuille, lignes[0], entetes, lignes[1:], avertissements, "", "")


def _assembler(
    chemin: Path,
    feuille: str,
    entetes_bruts: list[str],
    entetes: list[str],
    corps: list[list[str]],
    avertissements: list[str],
    encodage: str,
    separateur: str,
) -> Table:
    """Transpose les lignes en colonnes et compte ce qui manque."""
    valeurs: dict[str, list[str]] = {nom: [] for nom in entetes}
    for ligne in corps:
        for index, nom in enumerate(entetes):
            valeurs[nom].append(str(ligne[index]) if index < len(ligne) else "")

    colonnes: list[Colonne] = []
    for index, nom in enumerate(entetes):
        brutes = valeurs[nom]
        manquantes = sum(1 for v in brutes if _est_absent(v))
        numeriques = sum(1 for v in brutes if not _est_absent(v) and _en_nombre(v) is not None)
        colonnes.append(
            Colonne(
                nom=str(entetes_bruts[index]).strip() or nom,
                nom_normalise=nom,
                index=index,
                total=len(brutes),
                manquantes=manquantes,
                numeriques=numeriques,
            )
        )
    return Table(
        chemin=chemin,
        feuille=feuille,
        colonnes=colonnes,
        valeurs=valeurs,
        warnings=avertissements,
        encodage=encodage,
        separateur=separateur,
    )


def _decoder(octets: bytes, chemin: Path) -> tuple[str, str, list[str]]:
    """Premier encodage qui passe, et il est dit.

    Un encodage devine et taise transforme `Débit` en `DÃ©bit` : la colonne
    devient introuvable, et le message d'erreur parle d'un nom que personne n'a
    ecrit.
    """
    avertissements: list[str] = []
    for encodage in ENCODAGES:
        try:
            texte = octets.decode(encodage)
        except UnicodeDecodeError:
            continue
        if encodage != "utf-8-sig":
            avertissements.append(
                f"Fichier lu en {encodage} : ce n'est pas de l'UTF-8. Les caracteres "
                "accentues des entetes sont a verifier."
            )
        return texte, encodage, avertissements
    raise SeriesError(
        f"Aucun encodage connu ne lit {chemin.name} ({', '.join(ENCODAGES)}). "
        "Reenregistre-le en UTF-8."
    )


def _sniffer(texte: str) -> str:
    """Separateur le plus present dans la premiere ligne non vide.

    `csv.Sniffer` est evite : sur un fichier a une seule colonne il leve, et sur
    un fichier ou une valeur contient un point-virgule il se trompe sans le dire.
    Compter est plus simple et se raconte mieux dans un avertissement.
    """
    premiere = next((ligne for ligne in texte.splitlines() if ligne.strip()), "")
    comptes = {separateur: premiere.count(separateur) for separateur in SEPARATEURS}
    meilleur = max(comptes, key=lambda cle: comptes[cle])
    return meilleur if comptes[meilleur] else ";"


def _est_absent(valeur: str) -> bool:
    return str(valeur).strip().lower() in _ABSENCES


def _en_nombre(valeur: str) -> float | None:
    """Convertit, ou rend `None`. **Ne devine jamais un remplacement.**"""
    brut = str(valeur).strip().replace(" ", "").replace(" ", "")
    if not brut:
        return None
    if _DECIMALE_VIRGULE.match(str(valeur)):
        brut = brut.replace(",", ".")
    brut = brut.rstrip("%")
    try:
        return float(brut)
    except ValueError:
        return None


# -------------------------------------------------------------------- series


@dataclass
class Serie:
    """Une serie prete a tracer, et tout ce qu'il faut en dire."""

    nom: str
    role: str
    valeurs: list[float | None]
    etiquettes: list[str]
    numerique: bool
    origine: str
    reference: str
    manquantes: int
    warnings: list[str] = field(default_factory=list)


def check_series(
    entrees: Any,
    *,
    lire_table: Any,
    max_series: int,
    max_points: int,
) -> list[Serie]:
    """Valide et charge les series. **Le seul chemin par lequel des nombres entrent.**

    `lire_table` est fourni par le controleur : c'est lui qui detient le gardien
    du dossier autorise. Ce module ne resout aucun chemin.
    """
    if not isinstance(entrees, list) or not entrees:
        raise SeriesError(
            "`series` doit etre une liste d'au moins une serie. Chaque serie designe un "
            "fichier ({'du_fichier': {'chemin': ..., 'colonne': ...}}) ou declare ses "
            "valeurs ({'litteral': [...], 'origine': 'utilisateur'})."
        )
    if len(entrees) > max_series:
        raise SeriesError(
            f"{len(entrees)} series demandees, au-dela du plafond de {max_series}. "
            "Au-dela, aucune legende ne se lit : scinde la figure."
        )

    series = [
        _charger_serie(entree, index, lire_table=lire_table, max_points=max_points)
        for index, entree in enumerate(entrees, start=1)
    ]

    abscisses = [serie for serie in series if serie.role == "abscisse"]
    if len(abscisses) > 1:
        raise SeriesError(
            "Deux series portent le role 'abscisse'. Une figure n'a qu'un axe des "
            "abscisses."
        )
    valeurs = [serie for serie in series if serie.role == "valeur"]
    if not valeurs:
        raise SeriesError(
            "Aucune serie de valeurs : toutes portent le role 'abscisse'. Donne au "
            "moins une serie a tracer."
        )

    longueurs = {len(serie.valeurs) for serie in series}
    if len(longueurs) > 1:
        detail = ", ".join(f"{serie.nom} : {len(serie.valeurs)}" for serie in series)
        raise SeriesError(
            f"Les series n'ont pas la meme longueur ({detail}). Office completerait par "
            "du vide et la courbe s'arreterait au milieu sans que rien ne le dise : "
            "aligne-les avant, ou trace-les separement."
        )
    return series


def _charger_serie(entree: Any, rang: int, *, lire_table: Any, max_points: int) -> Serie:
    if not isinstance(entree, dict):
        raise SeriesError(f"La serie {rang} n'est pas un objet.")

    role = str(entree.get("role") or "valeur").strip().lower()
    if role not in {"valeur", "abscisse"}:
        raise SeriesError(
            f"Role inconnu pour la serie {rang} : {role!r}. Attendus : 'valeur' ou "
            "'abscisse'."
        )
    nom = str(entree.get("nom") or "").strip()

    a_fichier = isinstance(entree.get("du_fichier"), dict)
    a_litteral = entree.get("litteral") is not None
    if a_fichier == a_litteral:
        raise SeriesError(
            f"La serie {rang} doit designer **soit** un fichier (`du_fichier`), **soit** "
            "des valeurs declarees (`litteral` avec `origine`), jamais les deux ni "
            "aucun des deux."
        )

    if a_fichier:
        return _serie_du_fichier(entree, rang, nom, role, lire_table, max_points)
    return _serie_litterale(entree, rang, nom, role, max_points)


def _serie_du_fichier(
    entree: dict[str, Any], rang: int, nom: str, role: str, lire_table: Any, max_points: int
) -> Serie:
    demande = entree["du_fichier"]
    chemin = str(demande.get("chemin") or "").strip()
    colonne_demandee = str(demande.get("colonne") or "").strip()
    if not chemin or not colonne_demandee:
        raise SeriesError(
            f"La serie {rang} designe un fichier sans `chemin` ou sans `colonne`. "
            "Appelle figure_data_describe pour connaitre les colonnes reelles."
        )

    table = lire_table(chemin, str(demande.get("feuille") or ""))
    colonne = table.colonne(colonne_demandee)
    brutes = table.valeurs[colonne.nom_normalise]
    _check_points(len(brutes), max_points, f"{chemin}:{colonne.nom}")

    valeurs: list[float | None] = []
    etiquettes: list[str] = []
    exemples: list[str] = []
    for brut in brutes:
        etiquettes.append("" if _est_absent(brut) else str(brut).strip())
        if _est_absent(brut):
            valeurs.append(None)
            continue
        nombre = _en_nombre(brut)
        if nombre is None and len(exemples) < 3:
            exemples.append(str(brut).strip()[:30])
        valeurs.append(nombre)

    manquantes = sum(1 for valeur in valeurs if valeur is None)
    avertissements = list(table.warnings)
    if exemples:
        avertissements.append(
            f"Colonne '{colonne.nom}' : {len(exemples)} valeur(s) non convertible(s) au "
            f"moins, par exemple {', '.join(repr(e) for e in exemples)}. Elles deviennent "
            "des trous -- ni zero, ni interpolation."
        )
    if manquantes and role == "valeur":
        part = 100.0 * manquantes / max(len(valeurs), 1)
        avertissements.append(
            f"Colonne '{colonne.nom}' : {manquantes} valeur(s) manquante(s) sur "
            f"{len(valeurs)} ({part:.0f} %). La courbe s'interrompt a ces endroits."
        )
    return Serie(
        nom=nom or colonne.nom,
        role=role,
        valeurs=valeurs,
        etiquettes=etiquettes,
        numerique=colonne.nature == "numerique",
        origine="fichier",
        reference=f"{chemin} — colonne {colonne.nom}"
        + (f" (feuille {table.feuille})" if table.feuille else ""),
        manquantes=manquantes,
        warnings=avertissements,
    )


def _serie_litterale(
    entree: dict[str, Any], rang: int, nom: str, role: str, max_points: int
) -> Serie:
    """Des nombres ecrits par l'agent. **La declaration d'origine est obligatoire.**

    C'est le pendant exact de l'emprise litterale cartographique : produire douze
    valeurs plausibles pour n'importe quelle serie ne coute rien a un modele, et
    posees sur des axes propres plus rien ne les distingue d'un releve.
    """
    if str(entree.get("origine") or "").strip().lower() != "utilisateur":
        raise SeriesError(
            f"La serie {rang} fournit des valeurs sans declarer leur origine. Ecris "
            "`'origine': 'utilisateur'` pour attester que l'utilisateur te les a "
            "donnees -- elles seront comptees, affichees dans la fenetre de validation "
            "et inscrites sur la figure. Si elles viennent d'un fichier, designe-le "
            "avec `du_fichier` plutot que de les recopier."
        )
    brutes = entree["litteral"]
    if not isinstance(brutes, list) or not brutes:
        raise SeriesError(f"La serie {rang} declare un `litteral` qui n'est pas une liste.")
    _check_points(len(brutes), max_points, nom or f"serie {rang}")

    valeurs: list[float | None] = []
    etiquettes: list[str] = []
    for brut in brutes:
        etiquettes.append("" if brut is None else str(brut))
        if brut is None or _est_absent(str(brut)):
            valeurs.append(None)
            continue
        valeurs.append(_en_nombre(str(brut)) if not isinstance(brut, (int, float)) else float(brut))

    manquantes = sum(1 for valeur in valeurs if valeur is None)
    return Serie(
        nom=nom or f"serie {rang}",
        role=role,
        valeurs=valeurs,
        etiquettes=etiquettes,
        numerique=manquantes < len(valeurs),
        origine="litteral",
        reference=f"{len(brutes)} valeurs saisies par l'agent",
        manquantes=manquantes,
        warnings=[],
    )


def _check_points(nombre: int, plafond: int, quoi: str) -> None:
    """Refus **avec le compte reel**. Jamais d'echantillonnage."""
    if nombre > plafond:
        raise SeriesError(
            f"{quoi} : {nombre} points, au-dela du plafond de {plafond}. Le module "
            "n'echantillonne pas -- une decimation silencieuse change ce qu'on voit sans "
            "que rien ne le montre. Agrege en amont (dans le classeur ou par le module "
            "d'analyse), ou restreins la periode."
        )


__all__ = [
    "ENCODAGES",
    "READABLE_SUFFIXES",
    "SEPARATEURS",
    "Colonne",
    "Serie",
    "Table",
    "check_series",
    "read_table",
]
