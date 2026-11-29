"""Juge la qualite d'une methode de calcul pyabcd. N'echoue jamais.

Complement de `verifier_fonctionnement.py`, qui dit si pyabcd saura lire et
calculer le classeur. Celui-ci suppose cette question reglee et pose l'autre :
la methode produira-t-elle un resultat de qualite, exploitable et revisable.

Ses regles viennent de la pratique etablie sur les methodes AMI+4 et vivent dans
`pyabcd_qualite.py`. Aucune n'est bloquante : un classeur peut s'ecarter d'une
convention pour une raison que le script ne connait pas. Chaque remarque se lit
et se tranche, elle ne se corrige pas mecaniquement.

Usage :
    python verifier_conformite.py <classeur.xlsx>
        [--inputs-sheet sheet_Inputs]
        [--indicators-sheet sheet_local_visible]

Sortie : toujours 0. Le nombre de remarques est affiche en fin d'execution.
"""

from __future__ import annotations

import argparse
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

try:
    from openpyxl import load_workbook
except ImportError:
    print("[!!] openpyxl est requis : pip install openpyxl")
    raise SystemExit(2) from None

try:
    from pyabcd_qualite import (
        controler_ancrages,
        controler_appariement_completude,
        controler_catalogues,
        controler_code_inevaluable,
        controler_consolidations,
        controler_constantes,
        controler_indicateurs,
        controler_lecture_des_inputs,
        controler_longueur,
        controler_notes,
        controler_sheet_data,
        controler_taux_de_remplissage,
        feuille_consolidation,
        remarques,
    )
except ImportError:
    print("[!!] pyabcd_qualite.py et pyabcd_regles.py doivent se trouver dans le "
          "meme dossier que ce script")
    raise SystemExit(2) from None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Juge la qualite d'une methode de calcul pyabcd. N'echoue jamais."
    )
    parser.add_argument("classeur")
    parser.add_argument("--inputs-sheet", default="sheet_Inputs")
    parser.add_argument("--indicators-sheet", default="sheet_local_visible")
    args = parser.parse_args(argv)

    try:
        wb = load_workbook(args.classeur, data_only=False)
    except Exception as exc:  # noqa: BLE001 - on veut le message brut
        print(f"[!!] lecture impossible de {args.classeur} : {exc}")
        return 0

    if args.inputs_sheet not in wb.sheetnames:
        print(
            f"[!!] feuille '{args.inputs_sheet}' absente : verifier d'abord le "
            "fonctionnement avec verifier_fonctionnement.py"
        )
        return 0

    validation = feuille_consolidation(wb)
    intermediaires = [
        n for n in wb.sheetnames
        if n not in (args.inputs_sheet, "sheet_Ref", "sheet_data", "Notes", validation)
        and not n.startswith("data_")
    ]

    controler_lecture_des_inputs(wb, args.inputs_sheet, validation)
    controler_consolidations(wb, args.inputs_sheet, validation)
    controler_taux_de_remplissage(wb, args.inputs_sheet, validation)
    controler_indicateurs(wb, args.indicators_sheet)
    controler_appariement_completude(
        wb, intermediaires, args.indicators_sheet
    )
    controler_code_inevaluable(
        wb, [n for n in intermediaires if n != args.indicators_sheet]
    )
    controler_constantes(wb, intermediaires)
    controler_ancrages(wb)
    controler_sheet_data(wb)
    controler_longueur(wb, intermediaires)
    controler_catalogues(wb)
    controler_notes(wb)

    for message in remarques:
        print(f"[--] {message}")

    print(f"\n{len(remarques)} remarque(s) sur {args.classeur}")
    if remarques:
        print(
            "Aucune n'est bloquante : chacune se lit, puis se tranche."
        )
    else:
        print("La methode suit les conventions de qualite.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
