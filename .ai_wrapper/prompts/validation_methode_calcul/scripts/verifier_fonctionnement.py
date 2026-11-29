"""Verifie qu'un classeur de methode de calcul fonctionnera sur pyabcd.

Ne juge pas la qualite de la methode -- seulement si pyabcd saura la lire, la
stocker et la calculer. Les contraintes du parseur et du moteur sont portees
par `pyabcd_regles.py`, qui doit se trouver dans le meme dossier.

Usage :
    python verifier_fonctionnement.py <classeur.xlsx>
        [--inputs-sheet sheet_Inputs]
        [--indicators-sheet sheet_local_visible]
        [--sans-socle]

Sortie : 0 si aucune erreur, 1 s'il y en a, 2 si la verification n'a pas pu
etre menee. Les avertissements ne font pas echouer la verification.

Voir aussi `verifier_conformite.py`, qui juge la qualite de la methode et
n'echoue jamais.
"""

from __future__ import annotations

import argparse
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

try:
    from openpyxl import load_workbook
except ImportError:
    print("[!!] openpyxl est requis : pip install openpyxl")
    raise SystemExit(2) from None

try:
    from pyabcd_regles import (
        FEUILLES_CONSOLIDATION,
        MOTIF_NOM_FEUILLE,
        avertissements,
        controler_formule,
        erreurs,
        formules,
        masquer_texte,
        simplifier,
    )
except ImportError:
    print("[!!] pyabcd_regles.py doit se trouver dans le meme dossier que ce script")
    raise SystemExit(2) from None


#: Socle administratif, dans l'ordre impose. Il ouvre toute methode portant sur
#: des batiments : c'est ce qui permet de reconnaitre un meme batiment d'une
#: methode a l'autre, et ce que les couches cartographiques attendent.
#: Le champ `photo` de la methode administrative en est volontairement exclu.
SOCLE_ADMINISTRATIF = [
    "Id_Site",
    "Id_Batiment",
    "Id_Section",
    "Nom établissement",
    "Usage",
    "Adresse",
    "Commune",
    "Gestionnaire",
    "_latitude_",
    "_longitude_",
    "Année de construction",
    "Année de rénovation majeure",
    "Nombre d'occupants",
    "Surface (SDP en m²)",
    "Etat d'utilisation",
]

def controler_structure(wb, feuille_inputs, feuille_indicateurs):
    noms = set(wb.sheetnames)

    for obligatoire in (feuille_inputs, feuille_indicateurs, "sheet_Ref"):
        if obligatoire not in noms:
            erreurs.append(f"feuille obligatoire absente : {obligatoire}")
    if erreurs:
        return None

    if "input" not in feuille_inputs.lower():
        erreurs.append(
            f"la feuille de saisie s'appelle '{feuille_inputs}' : elle doit "
            "contenir 'Input' dans son nom, sinon pyabcd ne peut pas apparier "
            "les valeurs consolidees, qu'il trouve par substitution de chaine"
        )

    for nom in noms:
        if not MOTIF_NOM_FEUILLE.match(nom):
            avertissements.append(
                f"feuille '{nom}' : nom non citable dans une formule "
                "(lettres, chiffres et soulignes seulement, sans espace ni accent)"
            )

    inputs, ref = wb[feuille_inputs], wb["sheet_Ref"]
    n_inputs = _largeur_entetes(inputs, feuille_inputs)
    n_ref = sum(1 for c in ref[1] if c.value not in (None, ""))

    if n_inputs == 0:
        erreurs.append(f"{feuille_inputs} : aucun champ declare en ligne 1")
        return None
    if n_inputs != n_ref:
        erreurs.append(
            f"sheet_Ref porte {n_ref} colonnes contre {n_inputs} dans "
            f"{feuille_inputs} : l'appariement se fait par position, tout "
            "decalage attribue types et aides aux mauvais champs"
        )

    for i in range(1, n_inputs + 1):
        nom = inputs.cell(row=1, column=i).value
        if ref.cell(row=2, column=i).value in (None, ""):
            erreurs.append(f"sheet_Ref ligne 2 : type manquant pour '{nom}'")
        if ref.cell(row=3, column=i).value in (None, ""):
            avertissements.append(f"sheet_Ref ligne 3 : aide manquante pour '{nom}'")
        ancre = inputs.cell(row=2, column=i).value
        if ancre not in (None, ""):
            erreurs.append(
                f"{feuille_inputs}!{inputs.cell(row=2, column=i).coordinate} n'est "
                f"pas vide ('{ancre}') : la ligne 2 est l'ancre ou pyabcd injecte "
                "la valeur du batiment, elle ne porte aucun contenu"
            )

    controler_unicite(inputs, n_inputs, feuille_inputs, "input")
    return n_inputs


def _largeur_entetes(ws, nom_feuille):
    """Compte les entetes jusqu'au premier trou, et signale ce qui suit.

    pyabcd s'arrete a la premiere cellule vide de la ligne 1 : tout ce qui suit
    un trou est perdu sans aucun message.
    """
    largeur = 0
    col = 1
    while ws.cell(row=1, column=col).value not in (None, ""):
        largeur += 1
        col += 1
    for suivante in range(col + 1, ws.max_column + 1):
        if ws.cell(row=1, column=suivante).value not in (None, ""):
            erreurs.append(
                f"{nom_feuille} : colonne vide en position {col}, alors que la "
                f"colonne {suivante} porte encore un nom. pyabcd s'arrete au "
                "premier trou et ignore tout ce qui suit"
            )
            break
    return largeur


def controler_unicite(ws, largeur, nom_feuille, genre):
    """Deux noms qui se simplifient pareil partagent une colonne SQL."""
    vus: dict[str, str] = {}
    for i in range(1, largeur + 1):
        nom = ws.cell(row=1, column=i).value
        if nom in (None, ""):
            continue
        cle = simplifier(str(nom).split("\n")[0])
        if not cle:
            erreurs.append(
                f"{nom_feuille} colonne {i} : le nom '{nom}' ne contient aucune "
                "lettre, il se simplifie en chaine vide"
            )
        elif cle in vus:
            erreurs.append(
                f"{nom_feuille} : '{nom}' et '{vus[cle]}' se simplifient tous deux "
                f"en '{cle}' -- meme colonne en base, l'un ecrasera l'autre"
            )
        else:
            vus[cle] = str(nom)


def controler_socle(wb, feuille_inputs):
    inputs = wb[feuille_inputs]
    attendus = [simplifier(n) for n in SOCLE_ADMINISTRATIF]
    trouves = [
        simplifier(inputs.cell(row=1, column=c).value or "")
        for c in range(1, len(SOCLE_ADMINISTRATIF) + 1)
    ]
    if trouves == attendus:
        return
    for rang, (attendu, trouve) in enumerate(zip(attendus, trouves, strict=True), start=1):
        if attendu != trouve:
            reel = inputs.cell(row=1, column=rang).value or "(vide)"
            erreurs.append(
                f"{feuille_inputs} colonne {rang} : attendu "
                f"'{SOCLE_ADMINISTRATIF[rang - 1]}' du socle administratif, "
                f"trouve '{reel}'"
            )
            break


def controler_consolidation(wb, feuille_inputs, largeur):
    """Une valeur consolidee par input, a la meme lettre de colonne.

    pyabcd apparie en substituant "Input" par "Validation" (ou "Default") dans
    l'adresse : un decalage d'une colonne rompt l'appariement sans erreur.
    """
    presentes = [f for f in FEUILLES_CONSOLIDATION if f in wb.sheetnames]
    if not presentes:
        avertissements.append(
            "aucune feuille de valeurs consolidees (sheet_Validation) : les "
            "champs non saisis resteront vides et feront echouer les calculs"
        )
        return
    if len(presentes) > 1:
        erreurs.append(
            f"plusieurs feuilles de consolidation : {', '.join(presentes)}. "
            "pyabcd les ecrit toutes dans la meme table, la derniere ecrase les "
            "autres -- n'en garder qu'une"
        )
        return

    feuille = presentes[0]
    validation = wb[feuille]
    inputs = wb[feuille_inputs]
    for i in range(1, largeur + 1):
        nom = inputs.cell(row=1, column=i).value
        cell = validation.cell(row=2, column=i)
        lettre = cell.column_letter
        if not (isinstance(cell.value, str) and cell.value.startswith("=")):
            erreurs.append(
                f"{feuille}!{lettre}2 : valeur consolidee manquante pour '{nom}' "
                "-- chaque input doit avoir la sienne, a la meme lettre de colonne"
            )
            continue
        attendu = f"{feuille_inputs}!{lettre}2"
        if attendu not in cell.value:
            erreurs.append(
                f"{feuille}!{lettre}2 ne cite pas {attendu} : la consolidation de "
                f"'{nom}' porte sur une autre colonne que la sienne"
            )


def controler_indicateurs(wb, feuille_indicateurs):
    visible = wb[feuille_indicateurs]
    largeur = _largeur_entetes(visible, feuille_indicateurs)
    if largeur == 0:
        erreurs.append(f"{feuille_indicateurs} : aucun indicateur declare en ligne 1")
        return
    controler_unicite(visible, largeur, feuille_indicateurs, "indicateur")

    for col in range(1, largeur + 1):
        brut = str(visible.cell(row=1, column=col).value)
        nom = brut.split("\n")[0].strip()
        cell = visible.cell(row=2, column=col)
        if not (isinstance(cell.value, str) and cell.value.startswith("=")):
            erreurs.append(
                f"{feuille_indicateurs} : '{nom}' n'a pas de formule en ligne 2"
            )
            continue
        controler_metadonnees(feuille_indicateurs, nom, brut)
        if not simplifier(nom).startswith("conseil"):
            controler_indicateur_numerique(feuille_indicateurs, nom, cell.value)


def controler_metadonnees(feuille, nom, brut):
    """seuils / sens / titres : mal formes, ils sont ignores en silence."""
    for ligne in brut.replace("\r\n", "\n").split("\n"):
        depouillee = ligne.strip()
        bas = depouillee.lower()
        if bas.startswith("seuils:"):
            valeurs = [v.strip() for v in depouillee[7:].split(",") if v.strip()]
            try:
                bornes = [float(v) for v in valeurs]
            except ValueError:
                erreurs.append(f"{feuille} '{nom}' : seuils non numeriques {valeurs}")
                continue
            if len(bornes) != 3:
                erreurs.append(
                    f"{feuille} '{nom}' : {len(bornes)} seuil(s) declare(s), il en "
                    "faut exactement 3 -- sinon l'affichage les ignore"
                )
            elif bornes != sorted(bornes):
                erreurs.append(f"{feuille} '{nom}' : seuils non croissants {bornes}")
        elif bas.startswith("sens:"):
            if depouillee[5:].strip().lower() not in ("direct", "indirect"):
                erreurs.append(
                    f"{feuille} '{nom}' : sens doit valoir 'direct' ou 'indirect'"
                )


def controler_indicateur_numerique(feuille, nom, formule):
    """Un indicateur non prefixe 'Conseil' est stocke en colonne numerique.

    S'il rend du texte dans une seule de ses branches, pyabcd convertit la
    colonne entiere en TEXT pour tous les batiments, et les seuils d'affichage
    cessent de fonctionner.
    """
    corps = formule[1:]
    # Ecarte les litteraux qui servent de terme de comparaison : eux ne sont
    # jamais rendus.
    compare = re.sub(r'(<=|>=|<>|[=<>])\s*"[^"]*"', '\\1 0', corps)
    compare = re.sub(r'"[^"]*"\s*(<=|>=|<>|[=<>])', '0 \\1', compare)
    restants = [t for t in re.findall(r'"([^"]*)"', compare) if t]
    if restants:
        erreurs.append(
            f"{feuille} '{nom}' : rend le texte {restants} alors que son nom ne "
            "commence pas par 'Conseil' -- la colonne numerique basculerait en "
            "texte pour tous les batiments"
        )


def controler_graphe(wb, feuille_indicateurs):
    """Cycles, profondeur, et cellules que rien n'atteint."""
    liens: dict[str, set[str]] = {}
    for nom_feuille in wb.sheetnames:
        for coord, f in formules(wb[nom_feuille]):
            cibles = set()
            for m in re.finditer(
                r'([A-Za-z_][A-Za-z0-9_]*)!\$?([A-Z]{1,3})\$?(\d+)', masquer_texte(f)
            ):
                cibles.add(f"{m.group(1)}!{m.group(2)}{m.group(3)}")
            liens[f"{nom_feuille}!{coord}"] = cibles

    racines = [k for k in liens if k.startswith(f"{feuille_indicateurs}!")]

    etat: dict[str, int] = {}
    profondeurs: dict[str, int] = {}

    def visiter(noeud, chemin):
        marque = etat.get(noeud, 0)
        if marque == 1:
            boucle = " -> ".join(chemin[chemin.index(noeud):] + [noeud])
            erreurs.append(f"dependance circulaire : {boucle}")
            return 0
        if marque == 2:
            return profondeurs.get(noeud, 0)
        etat[noeud] = 1
        chemin.append(noeud)
        plus_profond = 0
        for cible in liens.get(noeud, ()):
            plus_profond = max(plus_profond, visiter(cible, chemin) + 1)
        chemin.pop()
        etat[noeud] = 2
        profondeurs[noeud] = plus_profond
        return plus_profond

    limite_atteinte = 0
    for racine in racines:
        limite_atteinte = max(limite_atteinte, visiter(racine, []))

    if limite_atteinte >= 100:
        erreurs.append(
            f"chaine de dependances de {limite_atteinte} niveaux : pyabcd cesse "
            "de resoudre au-dela de 100 passes"
        )

    # Regroupe par feuille : une methode complete laisse legitimement de cote
    # les consolidations du socle administratif, qu'aucun calcul n'utilise.
    atteints = {n for n, marque in etat.items() if marque == 2}
    for nom_feuille in wb.sheetnames:
        if nom_feuille in (feuille_indicateurs, "sheet_Ref"):
            continue
        orphelines = [
            coord for coord, _ in formules(wb[nom_feuille])
            if f"{nom_feuille}!{coord}" not in atteints
        ]
        if orphelines:
            apercu = ", ".join(orphelines[:6])
            suite = f" (+{len(orphelines) - 6})" if len(orphelines) > 6 else ""
            avertissements.append(
                f"{nom_feuille} : {len(orphelines)} formule(s) qu'aucun indicateur "
                f"n'atteint -- {apercu}{suite}. pyabcd ne les decouvrira pas et "
                "ne les calculera pas."
            )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Verifie qu'un classeur de methode fonctionnera sur pyabcd."
    )
    parser.add_argument("classeur")
    parser.add_argument("--inputs-sheet", default="sheet_Inputs")
    parser.add_argument("--indicators-sheet", default="sheet_local_visible")
    parser.add_argument(
        "--sans-socle", action="store_true",
        help="n'exige pas le socle administratif (methode ne portant pas sur des batiments)"
    )
    args = parser.parse_args(argv)

    try:
        wb = load_workbook(args.classeur, data_only=False)
    except Exception as exc:  # noqa: BLE001 - on veut le message brut
        print(f"[!!] lecture impossible de {args.classeur} : {exc}")
        return 2

    noms = set(wb.sheetnames)
    largeur = controler_structure(wb, args.inputs_sheet, args.indicators_sheet)

    if largeur:
        if not args.sans_socle:
            controler_socle(wb, args.inputs_sheet)
        controler_consolidation(wb, args.inputs_sheet, largeur)
    if args.indicators_sheet in noms:
        controler_indicateurs(wb, args.indicators_sheet)

    for nom_feuille in wb.sheetnames:
        for coord, f in formules(wb[nom_feuille]):
            controler_formule(nom_feuille, coord, f, noms, wb)

    if args.indicators_sheet in noms:
        controler_graphe(wb, args.indicators_sheet)

    for message in avertissements:
        print(f"[--] {message}")
    for message in erreurs:
        print(f"[!!] {message}")

    print(
        f"\n{len(erreurs)} erreur(s), {len(avertissements)} avertissement(s) "
        f"sur {args.classeur}"
    )
    if erreurs:
        print("Le classeur sera rejete ou calculera faux en l'etat.")
        return 1
    print("Aucune erreur bloquante detectee.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
