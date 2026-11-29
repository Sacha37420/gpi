"""Reconstruit les jeux d'exemple depuis leurs sources d'origine.

Usage (depuis la racine du depot) :

    python .ai_wrapper/exemples/preparer.py .aiw-downloads

Le dossier passe en argument doit contenir, tels que telecharges :

- energy+efficiency.zip            (UCI, jeu 242)
- appliances+energy+prediction.zip (UCI, jeu 374)
- commune.json                     (ADMIN EXPRESS COG CARTO, departement 35)
- commune-20260927-005210.json     (ADMIN EXPRESS COG CARTO, departement 972)

Ce script ne calcule rien : il extrait, renomme des colonnes et selectionne
une periode. Aucune valeur n'est modifiee, arrondie ni interpolee. Les
provenances et licences sont dans LISEZMOI.md.
"""

from __future__ import annotations

import csv
import io
import shutil
import sys
import zipfile
from pathlib import Path

ICI = Path(__file__).resolve().parent

# Colonnes retenues du jeu UCI 374 (Candanedo et al., 2017). rv1 et rv2 sont
# des variables aleatoires ajoutees par les auteurs : elles sont ecartees.
COLONNES_THERMIQUE = (
    ["date", "Appliances", "lights"]
    + [f"T{i}" for i in range(1, 10)]
    + [f"RH_{i}" for i in range(1, 10)]
    + ["T_out", "RH_out", "Press_mm_hg", "Windspeed", "Tdewpoint"]
)
DEBUT, FIN = "2016-01-11 17:00:00", "2016-02-08 17:00:00"  # quatre semaines


def _membre(archive: zipfile.ZipFile, suffixe: str) -> str:
    noms = [n for n in archive.namelist() if n.lower().endswith(suffixe)]
    if len(noms) != 1:
        raise SystemExit(f"{suffixe} : {len(noms)} membre(s) dans l'archive, 1 attendu")
    return noms[0]


def analyse(source: Path) -> None:
    cible = ICI / "analyse"
    cible.mkdir(exist_ok=True)
    with zipfile.ZipFile(source / "energy+efficiency.zip") as archive:
        nom = _membre(archive, ".xlsx")
        (cible / "ENB2012_data.xlsx").write_bytes(archive.read(nom))
    print(f"analyse/ENB2012_data.xlsx copie tel quel depuis {nom}")


def thermique(source: Path) -> None:
    cible = ICI / "thermique"
    cible.mkdir(exist_ok=True)
    with zipfile.ZipFile(source / "appliances+energy+prediction.zip") as archive:
        nom = _membre(archive, "energydata_complete.csv")
        texte = archive.read(nom).decode("utf-8")
    lecteur = csv.DictReader(io.StringIO(texte))
    manquantes = [c for c in COLONNES_THERMIQUE if c not in (lecteur.fieldnames or [])]
    if manquantes:
        raise SystemExit(f"colonnes absentes de {nom} : {manquantes}")
    retenues = [r for r in lecteur if DEBUT <= r["date"] < FIN]
    with (cible / "maison_4_semaines.csv").open("w", encoding="utf-8", newline="") as f:
        ecrivain = csv.DictWriter(f, fieldnames=COLONNES_THERMIQUE, extrasaction="ignore")
        ecrivain.writeheader()
        ecrivain.writerows(retenues)
    print(f"thermique/maison_4_semaines.csv : {len(retenues)} lignes [{DEBUT} ; {FIN}[")


def cartographie(source: Path) -> None:
    cible = ICI / "cartographie"
    cible.mkdir(exist_ok=True)
    for origine, destination in (
        ("commune.json", "communes_35_ille_et_vilaine.geojson"),
        ("commune-20260927-005210.json", "communes_972_martinique.geojson"),
    ):
        shutil.copyfile(source / origine, cible / destination)
        print(f"cartographie/{destination} copie tel quel depuis {origine}")


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    source = Path(sys.argv[1]).resolve()
    analyse(source)
    thermique(source)
    cartographie(source)


if __name__ == "__main__":
    main()
