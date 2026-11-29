"""Les regles de qualite d'une methode pyabcd -- controles de `verifier_conformite`.

Ce module ne decide de rien : il porte les controles, et `verifier_conformite.py`
les enchaine. Aucun n'est bloquant.

Deux principes portent la plupart des remarques, et le prompt
`2-verifier-conformite.md` les developpe :

  - aucun calcul ne lit un champ de saisie brut, parce qu'un champ vide vaut la
    chaine vide et fait echouer toute comparaison ;
  - ce qui se regle se cite, parce qu'une constante logee dans une formule n'est
    ni relisible ni revisable.

`remarques` est partagee : le verificateur l'importe et la lit en fin de course.
"""

from __future__ import annotations

import re

from pyabcd_regles import (
    FEUILLES_CONSOLIDATION,
    formules,
    masquer_texte,
    simplifier,
)

#: Nombres qui appartiennent a la mecanique d'une formule plutot qu'a la
#: methode : indices, bornes d'echelle, coefficients de conversion imposes par
#: la convention d'affichage. Les autres se declarent dans sheet_data.
CONSTANTES_TOLEREES = {"0", "1", "2", "3", "4", "10"}

#: "Complétude" perd ses accents a la simplification et devient "compltude" :
#: les deux orthographes sont donc testees.
PREFIXES_COMPLETUDE = ("completude", "compltude")

#: Motif de recherche -- separe les dollars pour verifier les ancrages.
MOTIF_REF = re.compile(r'([A-Za-z_][A-Za-z0-9_]*)!(\$?)([A-Z]{1,3})(\$?)(\d+)')

#: Une plage figee citee en bloc (VLOOKUP sur une matrice, par exemple) : la
#: borne de fin ne repete pas le nom de feuille, donc MOTIF_REF seul ne la
#: voit jamais -- elle passerait pour une constante en dur ou une cellule
#: sheet_data jamais citee. Les deux bornes comptent.
MOTIF_PLAGE = re.compile(
    r'([A-Za-z_][A-Za-z0-9_]*)!(\$?)([A-Z]{1,3})(\$?)(\d+)'
    r':(\$?)([A-Z]{1,3})(\$?)(\d+)'
)

remarques: list[str] = []


def noter(message: str) -> None:
    remarques.append(message)


def _colonne_index(lettres: str) -> int:
    index = 0
    for c in lettres:
        index = index * 26 + (ord(c) - ord("A") + 1)
    return index


def _colonne_lettres(index: int) -> str:
    lettres = ""
    while index > 0:
        index, reste = divmod(index - 1, 26)
        lettres = chr(reste + ord("A")) + lettres
    return lettres


def _cellules_de_plage(m: re.Match) -> set[str]:
    """Coordonnees (sans feuille) de chaque cellule couverte par une MOTIF_PLAGE."""
    col1, ligne1, col2, ligne2 = m.group(3), int(m.group(5)), m.group(7), int(m.group(9))
    c1, c2 = _colonne_index(col1), _colonne_index(col2)
    return {
        f"{_colonne_lettres(c)}{l}"
        for c in range(min(c1, c2), max(c1, c2) + 1)
        for l in range(min(ligne1, ligne2), max(ligne1, ligne2) + 1)
    }


def largeur_entetes(ws) -> int:
    largeur = 0
    col = 1
    while ws.cell(row=1, column=col).value not in (None, ""):
        largeur += 1
        col += 1
    return largeur


def feuille_consolidation(wb) -> str | None:
    for nom in FEUILLES_CONSOLIDATION:
        if nom in wb.sheetnames:
            return nom
    return None


# ------------------------------------------- la couche de valeurs consolidees

def controler_lecture_des_inputs(wb, feuille_inputs, feuille_validation):
    """Aucun calcul ne lit un champ brut, hors consolidation et taux de remplissage.

    Un taux de remplissage est reconnu a sa forme : il confronte l'input a sa
    propre valeur consolidee, meme colonne, et ne fait rien d'autre de l'input.
    """
    motif_input = re.compile(rf'{re.escape(feuille_inputs)}!\$?([A-Z]{{1,3}})\$?(\d+)')

    for nom_feuille in wb.sheetnames:
        if nom_feuille in (feuille_inputs, feuille_validation, "sheet_Ref"):
            continue
        for coord, brute in formules(wb[nom_feuille]):
            sans_texte = masquer_texte(brute[1:])
            for m in motif_input.finditer(sans_texte):
                colonne, ligne = m.group(1), m.group(2)
                if feuille_validation:
                    jumelle = f"{feuille_validation}!{colonne}{ligne}"
                    if jumelle in sans_texte.replace("$", ""):
                        continue  # taux de remplissage, forme admise
                noter(
                    f"{nom_feuille}!{coord} lit {m.group(0)} : les calculs partent "
                    "des valeurs consolidees, seule couche jamais vide. Un champ "
                    "non saisi ferait echouer ce calcul."
                )
                break


def controler_consolidations(wb, feuille_inputs, feuille_validation):
    if not feuille_validation:
        noter(
            "aucune feuille de valeurs consolidees : sans elle, un batiment "
            "incompletement renseigne ne produit pas un resultat prudent, il "
            "produit une erreur"
        )
        return

    inputs = wb[feuille_inputs]
    validation = wb[feuille_validation]
    largeur = largeur_entetes(inputs)

    for i in range(1, largeur + 1):
        nom = inputs.cell(row=1, column=i).value
        cell = validation.cell(row=2, column=i)
        lettre = cell.column_letter
        if not (isinstance(cell.value, str) and cell.value.startswith("=")):
            continue
        corps = cell.value[1:]
        sans_texte = masquer_texte(corps)
        ou = f"{feuille_validation}!{lettre}2"

        if f"{feuille_validation}!{lettre}2" in sans_texte:
            noter(
                f"{ou} se teste elle-meme pour '{nom}' : une valeur consolidee "
                "n'est jamais vide, la condition serait toujours vraie et le "
                f"repli ne s'appliquerait jamais. Tester {feuille_inputs}!{lettre}2."
            )

        if '=""' not in corps.replace(" ", ""):
            noter(
                f"{ou} ne teste pas la chaine vide pour '{nom}' : verifier qu'un "
                "champ non saisi retombe bien sur sa valeur de repli"
            )

        replis = _branches_de_repli(corps)
        if any(r == '""' for r in replis):
            noter(
                f"{ou} : le repli de '{nom}' est la chaine vide. Elle rend le "
                "taux de remplissage aveugle et laisse le champ vide en aval -- "
                "choisir une valeur, la moins favorable du champ."
            )
        for repli in replis:
            if repli and not MOTIF_REF.search(repli) and repli != '""':
                noter(
                    f"{ou} : le repli de '{nom}' est ecrit en dur ({repli}). "
                    "Le declarer dans sheet_data et le citer : c'est ce qui le "
                    "rend revisable, et ce qui le fait exister comme donnee."
                )
                break

        if simplifier(nom).startswith("cotation") and "MIN(" not in sans_texte:
            noter(
                f"{ou} : la cotation '{nom}' n'est pas bornee -- une saisie "
                "experte hors echelle passerait telle quelle."
            )


def _branches_de_repli(corps: str) -> list[str]:
    """Rend les branches 'alors' d'un IF teste sur la chaine vide.

    C'est la valeur retenue quand le champ n'est pas saisi.
    """
    replis = []
    for m in re.finditer(r'=\s*""\s*,', corps):
        reste = corps[m.end():]
        profondeur = 0
        courant = ""
        for c in reste:
            if c in "(":
                profondeur += 1
            elif c == ")":
                if profondeur == 0:
                    break
                profondeur -= 1
            elif c == "," and profondeur == 0:
                break
            courant += c
        replis.append(courant.strip())
    return replis


def controler_taux_de_remplissage(wb, feuille_inputs, feuille_validation):
    if not feuille_validation:
        return
    trouve = False
    for nom_feuille in wb.sheetnames:
        for _, brute in formules(wb[nom_feuille]):
            sans_texte = masquer_texte(brute[1:])
            if f"{feuille_inputs}!" in sans_texte and f"{feuille_validation}!" in sans_texte:
                trouve = True
                break
        if trouve:
            break
    if not trouve:
        noter(
            "aucun taux de remplissage : rien ne distingue une evaluation "
            "complete d'une evaluation entierement repliee. Confronter chaque "
            "input a sa valeur consolidee."
        )


# ------------------------------------------------------ indicateurs publies

def controler_indicateurs(wb, feuille_indicateurs):
    if feuille_indicateurs not in wb.sheetnames:
        return
    visible = wb[feuille_indicateurs]
    largeur = largeur_entetes(visible)
    if largeur == 0:
        return

    noms = []
    for col in range(1, largeur + 1):
        brut = str(visible.cell(row=1, column=col).value)
        nom = brut.split("\n")[0].strip()
        noms.append((col, nom, brut))

    simplifies = [simplifier(n) for _, n, _ in noms]

    if not any(s.startswith("conseil") for s in simplifies):
        noter(
            "aucun indicateur dont le nom commence par 'Conseil' : pyabcd ne "
            "stockera aucun texte d'accompagnement, l'utilisateur verra des "
            "notes sans savoir quoi en faire"
        )
    if not any(s.startswith(PREFIXES_COMPLETUDE) for s in simplifies):
        noter(
            "aucune completude publiee : un lecteur ne pourra pas distinguer "
            "un resultat solide d'un resultat fonde sur des valeurs de repli"
        )

    for col, nom, brut in noms:
        cell = visible.cell(row=2, column=col)
        if not (isinstance(cell.value, str) and cell.value.startswith("=")):
            continue
        corps = cell.value[1:]
        sans_texte = masquer_texte(corps)
        ou = f"{feuille_indicateurs} '{nom}'"
        cle = simplifier(nom)

        if not cle.startswith("conseil"):
            manquantes = []
            if "seuils:" not in brut.lower():
                manquantes.append(
                    "'seuils: a, b, c' (bornes des quatre classes de couleur)"
                )
            if "sens:" not in brut.lower():
                manquantes.append(
                    "'sens: direct' ou 'sens: indirect' (de quel cote est le pole "
                    "defavorable)"
                )
            if manquantes:
                noter(
                    f"{ou} : metadonnee(s) d'affichage absente(s) du nom -- "
                    f"{' et '.join(manquantes)}. Sans elles l'interface ne sait "
                    "pas presenter la valeur. Ne pas inventer de bornes."
                )

        if cle.startswith(PREFIXES_COMPLETUDE):
            if "-1" in sans_texte:
                noter(
                    f"{ou} : la completude est neutralisee a -1. Elle est le seul "
                    "indicateur qui doit rester lisible quand tout le reste ne "
                    "l'est plus, sinon un -1 partout n'apprend rien."
                )
        elif "-1" not in sans_texte and not cle.startswith("conseil"):
            noter(
                f"{ou} : jamais neutralise. Un indicateur calcule presque sans "
                "donnee gagne a ne pas etre affiche -- prevoir un repli a -1 en "
                "dessous d'un seuil de completude."
            )

        for m in re.finditer(r'-1(?![\d.])', sans_texte):
            avant = sans_texte[max(0, m.start() - 1):m.start()]
            apres = sans_texte[m.end():m.end() + 1]
            if avant not in ("", "(", ",") or apres not in ("", ")", ","):
                if avant == "=" or apres == "=":
                    continue  # comparaison au code (=-1), pas une conversion
                if avant and (avant.isalnum() or avant in (")", ".", "%")):
                    continue  # soustraction arithmetique ("...-1"), pas le code
                noter(
                    f"{ou} : '-1' pris dans un calcul. C'est un code, pas une "
                    "note : il ne se convertit ni ne se moyenne."
                )
                break

        if cle.startswith("conseil") and '"' not in corps and "&" not in corps:
            noter(
                f"{ou} : nomme 'Conseil' donc stocke en texte, mais sa formule ne "
                "produit aucune chaine"
            )


# -------------------------------------------------- lisibilite, revisabilite

def _poids_cites(formule: str) -> set[str]:
    """Cellules de sheet_data multipliees dans la formule : ses ponderations.

    Une constante additionnee est un ajustement, pas un poids -- seules celles
    qui touchent un `*` sont retenues.
    """
    sans_texte = masquer_texte(formule)
    poids = set()
    for m in MOTIF_REF.finditer(sans_texte):
        if m.group(1) != "sheet_data":
            continue
        avant = sans_texte[:m.start()].rstrip()
        apres = sans_texte[m.end():].lstrip()
        if avant.endswith("*") or apres.startswith("*"):
            poids.add(f"{m.group(3)}{m.group(5)}")
    return poids


def _colonnes_calculees(wb, feuilles) -> dict:
    """Rend {nom simplifie: (feuille, coord, formule, nom lisible)}."""
    trouvees = {}
    for nom_feuille in feuilles:
        if nom_feuille not in wb.sheetnames:
            continue
        ws = wb[nom_feuille]
        for col in range(1, largeur_entetes(ws) + 1):
            nom = ws.cell(row=1, column=col).value
            cell = ws.cell(row=2, column=col)
            if nom in (None, "") or not isinstance(cell.value, str):
                continue
            if cell.value.startswith("="):
                cle = simplifier((str(nom).splitlines() or [""])[0])
                trouvees.setdefault(
                    cle, (nom_feuille, cell.coordinate, cell.value[1:], str(nom))
                )
    return trouvees


def controler_appariement_completude(wb, feuilles, feuille_publiee):
    """`Completude X` mesure `X`, et pondere comme lui.

    L'appariement se fait par le nom, sans quoi rien ne dit quelle colonne
    mesure quelle autre. La completude globale, publiee, mesure l'evaluation
    entiere et n'a pas de jumelle : seules les mesures intermediaires sont
    appariees.
    """
    colonnes = _colonnes_calculees(wb, list(feuilles) + [feuille_publiee])

    for cle, (feuille, coord, formule, nom) in sorted(colonnes.items()):
        if feuille == feuille_publiee:
            continue
        prefixe = next((p for p in PREFIXES_COMPLETUDE if cle.startswith(p)), None)
        if prefixe is None:
            continue
        mesure = cle[len(prefixe):]
        if not mesure:
            continue

        if mesure not in colonnes:
            noter(
                f"{feuille}!{coord} : '{nom}' ne s'apparie a aucune grandeur. "
                "Une mesure de renseignement se nomme 'Completude X', ou X est "
                "le nom exact de la grandeur mesuree."
            )
            continue

        f_val, c_val, formule_val, nom_val = colonnes[mesure]
        poids, poids_val = _poids_cites(formule), _poids_cites(formule_val)
        if poids != poids_val:
            noter(
                f"{feuille}!{coord} : '{nom}' pondere par "
                f"{sorted(poids) or 'aucun poids'}, alors que '{nom_val}' "
                f"({f_val}!{c_val}) pondere par {sorted(poids_val) or 'aucun poids'}. "
                "Deux jeux de poids differents mesurent la confiance d'autre "
                "chose que ce qui est affiche."
            )


def controler_code_inevaluable(wb, feuilles_a_examiner):
    """Le code d'inevaluable ne doit entrer dans aucun calcul.

    Un `-1` en position de valeur -- precede d'une virgule ou d'une parenthese
    -- est un code ; precede d'autre chose c'est une soustraction, ainsi de la
    conversion d'echelle `(x-1)/3+1`. Seul le premier cas est signale.
    """
    for nom_feuille in feuilles_a_examiner:
        if nom_feuille not in wb.sheetnames:
            continue
        for coord, brute in formules(wb[nom_feuille]):
            sans_texte = masquer_texte(brute[1:])
            for m in re.finditer(r'-1(?![\d.])', sans_texte):
                avant = sans_texte[:m.start()].rstrip()
                if avant.endswith((",", "(")) or not avant:
                    noter(
                        f"{nom_feuille}!{coord} : code d'inevaluable dans une "
                        "colonne intermediaire -- il y serait moyenne ou compare "
                        "a un seuil comme un nombre ordinaire."
                    )
                    break


def controler_constantes(wb, feuilles_a_examiner):
    for nom_feuille in feuilles_a_examiner:
        if nom_feuille not in wb.sheetnames:
            continue
        for coord, brute in formules(wb[nom_feuille]):
            corps = brute[1:]
            litteraux = [t for t in re.findall(r'"([^"]*)"', corps) if t]
            if litteraux:
                noter(
                    f"{nom_feuille}!{coord} : libelle(s) en dur {litteraux} "
                    "-- seconde source de verite, qui derivera de sheet_Ref."
                )
            sans_texte = masquer_texte(corps)
            sans_refs = MOTIF_PLAGE.sub("", sans_texte)
            sans_refs = MOTIF_REF.sub("", sans_refs)
            nombres = {
                n for n in re.findall(r'\d+\.?\d*', sans_refs)
                if n not in CONSTANTES_TOLEREES
            }
            if nombres:
                noter(
                    f"{nom_feuille}!{coord} : constante(s) en dur {sorted(nombres)} "
                    "-- a declarer dans sheet_data et citer. C'est la premiere "
                    "chose qu'on voudra regler apres un essai reel."
                )


def controler_ancrages(wb):
    """Les constantes se figent, les autres references suivent la ligne.

    Sans dollar sur sheet_data, une formule etiree vers le bas dans Excel pour
    eprouver la methode sur plusieurs batiments irait chercher ses ponderations
    une ligne plus bas, dans le vide.
    """
    for nom_feuille in wb.sheetnames:
        for coord, brute in formules(wb[nom_feuille]):
            sans_texte = masquer_texte(brute[1:])
            for m in MOTIF_REF.finditer(sans_texte):
                cible, dollar_col, dollar_ligne = m.group(1), m.group(2), m.group(4)
                if cible == "sheet_data":
                    if not (dollar_col and dollar_ligne):
                        noter(
                            f"{nom_feuille}!{coord} : {m.group(0)} vers sheet_data "
                            "n'est pas figee -- ecrire sheet_data!$COL$LIGNE"
                        )
                        break
                elif dollar_col or dollar_ligne:
                    noter(
                        f"{nom_feuille}!{coord} : {m.group(0)} est figee alors que "
                        "seules les constantes de sheet_data se figent"
                    )
                    break


def controler_sheet_data(wb):
    if "sheet_data" not in wb.sheetnames:
        noter(
            "aucune feuille sheet_data : sans elle, les reglages de la methode "
            "vivent dans les formules, ou ils sont invisibles et irrevisables"
        )
        return

    citees = set()
    for nom_feuille in wb.sheetnames:
        for _, brute in formules(wb[nom_feuille]):
            sans_texte = masquer_texte(brute[1:])
            for m in MOTIF_PLAGE.finditer(sans_texte):
                if m.group(1) == "sheet_data":
                    citees.update(_cellules_de_plage(m))
            for m in MOTIF_REF.finditer(sans_texte):
                if m.group(1) == "sheet_data":
                    citees.add(f"{m.group(3)}{m.group(5)}")

    orphelines = 0
    for ligne in wb["sheet_data"].iter_rows():
        for cell in ligne:
            if cell.value is None or isinstance(cell.value, str):
                continue  # les libelles deviennent des metadonnees, c'est voulu
            if cell.coordinate not in citees:
                orphelines += 1
    if orphelines:
        noter(
            f"sheet_data : {orphelines} constante(s) numerique(s) que personne ne "
            "cite. pyabcd ne decouvre que ce qui est atteint depuis un "
            "indicateur : celles-ci ne seront pas conservees comme donnees."
        )


def controler_longueur(wb, feuilles_a_examiner):
    for nom_feuille in feuilles_a_examiner:
        if nom_feuille not in wb.sheetnames:
            continue
        for coord, brute in formules(wb[nom_feuille]):
            imbrications = len(re.findall(r'\bIF\s*\(', masquer_texte(brute[1:])))
            if len(brute) > 400 or imbrications > 8:
                noter(
                    f"{nom_feuille}!{coord} : {len(brute)} caracteres, "
                    f"{imbrications} IF. Une feuille intermediaire accepte autant "
                    "de colonnes qu'on veut : nommer les etapes."
                )


def controler_catalogues(wb):
    for nom_feuille in wb.sheetnames:
        if not nom_feuille.startswith("data_"):
            continue
        for coord, _ in formules(wb[nom_feuille]):
            noter(
                f"{nom_feuille}!{coord} : un catalogue doit etre litteral. "
                "Une formule y sera evaluee comme un calcul de la methode."
            )
            break


def controler_notes(wb):
    if "Notes" not in wb.sheetnames:
        noter(
            "aucune feuille Notes : la provenance des tables, les seuils retenus "
            "et leur justification, les choix ouverts et les incertitudes n'ont "
            "nulle part ou vivre. C'est ce qu'on relit six mois plus tard."
        )


