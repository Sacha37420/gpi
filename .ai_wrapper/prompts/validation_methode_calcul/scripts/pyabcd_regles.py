"""Les regles de pyabcd, rejouees fidelement -- socle des deux verificateurs.

Ce module ne verifie rien de lui-meme : il porte ce que pyabcd sait faire, et
les controles qui s'appliquent a une formule prise isolement. `verifier_
fonctionnement.py` y ajoute la structure du classeur, `verifier_conformite.py`
s'en sert pour lire les formules de la meme facon.

La reduction n'est pas approximee : les expressions regulieres de la section
PARSEUR sont recopiees de `Excel/ExcelParser.py`, si bien qu'une formule
declaree non reduite ici sera bien refusee a l'import. Toute divergence
rendrait le verdict faux -- ne pas les "ameliorer".

Les listes `erreurs` et `avertissements` sont partagees : les verificateurs les
importent et les lisent en fin de course.
"""
from __future__ import annotations

import re

# ---------------------------------------------------------------- PARSEUR
# Recopie fidele des motifs de ExcelParser.extract_references / parse_functions.
# Toute divergence ici rendrait le verdict faux : ne pas "ameliorer".

MOTIF_NOMBRE_NEGATIF = r'(?<![\w}\d,=\/\*\+<>;])-(\d+(\.\d+)?)'
MOTIF_JETON = (
    r'\{[0-9]+\}|([A-Za-z_][A-Za-z0-9_]*!)?\$?[A-Za-z]+\$?\d+(:\$?[A-Za-z]+\$?\d+)?'
    r'|TRUE|FALSE|"[^"]*"|\d+(\.\d+)?'
)
MOTIF_FONCTION = r'([A-Z][A-Z0-9_]*)\(\s*(\{[0-9]+\}\s*(,\s*\{[0-9]+\}\s*)*)?\)'
MOTIF_OP1 = r'\{[0-9]+\}\s*([*/&])\s*\{[0-9]+\}'
MOTIF_OP2 = r'\{[0-9]+\}\s*([+\-])\s*\{[0-9]+\}'
MOTIF_OP3 = r'\{[0-9]+\}\s*(<=|>=|<>|[=<>])\s*\{[0-9]+\}'
MOTIF_NEG_UNAIRE = r'(?<![})])-\s*\{(\d+)\}'
MOTIF_PARENTHESE = r'\(\{(\d+)\}\)'


def reduire(formule: str) -> tuple[bool, str, list[str], list[str]]:
    """Rejoue la reduction du parseur pyabcd sur le corps d'une formule.

    Rend (reduite, residu, fonctions rencontrees, jetons feuilles).
    `reduite` faux signifie que pyabcd leve "La formule n'a pas pu etre
    entierement reduite" et rejette le classeur entier.
    """
    jetons: list[str] = []
    fonctions: list[str] = []
    f = formule

    # Passe 1 : nombres negatifs.
    decalage = 0
    for m in list(re.finditer(MOTIF_NOMBRE_NEGATIF, f)):
        jetons.append(m.group(0))
        idx = len(jetons) - 1
        remplacement = f'{{{idx}}}'
        f = f[:m.start() + decalage] + remplacement + f[m.end() + decalage:]
        decalage += len(remplacement) - (m.end() - m.start())

    f = f.replace("TRUE()", "TRUE").replace("FALSE()", "FALSE")

    # Passe 2 : cellules, plages et litteraux.
    decalage = 0
    for m in list(re.finditer(MOTIF_JETON, f)):
        jeton = m.group(0)
        if re.fullmatch(r'\{[0-9]+\}', jeton):
            continue
        jetons.append(jeton)
        idx = len(jetons) - 1
        remplacement = f'{{{idx}}}'
        f = f[:m.start() + decalage] + remplacement + f[m.end() + decalage:]
        decalage += len(remplacement) - (m.end() - m.start())

    # Passes 3 et 4 : fonctions, operateurs, parentheses, jusqu'a stabilite.
    precedente_externe = None
    while precedente_externe != f:
        precedente_externe = f
        precedente = None
        while precedente != f:
            precedente = f
            f, nom = _reduire_une_fois(f, jetons)
            if nom:
                fonctions.append(nom)
        f = f.replace(",)", ")")
        m = re.search(MOTIF_PARENTHESE, f)
        if m:
            f = f[:m.start()] + f'{{{m.group(1)}}}' + f[m.end():]

    reduite = bool(re.fullmatch(r'\{\d+\}', f))
    feuilles = [j for j in jetons if not isinstance(j, dict)]
    return reduite, f, fonctions, feuilles


def _reduire_une_fois(f: str, jetons: list) -> tuple[str, str | None]:
    """Applique la premiere reduction possible, dans l'ordre de priorite du parseur."""
    m = re.search(MOTIF_FONCTION, f)
    if m:
        jetons.append({"function": m.group(1)})
        idx = len(jetons) - 1
        return f[:m.start()] + f'{{{idx}}}' + f[m.end():], m.group(1)

    for motif in (MOTIF_OP1,):
        m = re.search(motif, f)
        if m:
            jetons.append({"function": "op"})
            idx = len(jetons) - 1
            return f[:m.start()] + f'{{{idx}}}' + f[m.end():], None

    m = re.search(MOTIF_NEG_UNAIRE, f)
    if m:
        jetons.append({"function": "NEG"})
        idx = len(jetons) - 1
        return f[:m.start()] + f'{{{idx}}}' + f[m.end():], None

    for motif in (MOTIF_OP2, MOTIF_OP3):
        m = re.search(motif, f)
        if m:
            jetons.append({"function": "op"})
            idx = len(jetons) - 1
            return f[:m.start()] + f'{{{idx}}}' + f[m.end():], None

    return f, None


# ------------------------------------------------------------- REFERENCES

#: Fonctions que ExcelCalculator.__calculate sait reellement evaluer, plus les
#: noms francais que ExcelParser traduit vers elles. Tout le reste leve
#: "Fonction X a implementer" au moment du calcul, pas a l'import.
EVALUABLES = {
    "IF", "AND", "OR", "NOT", "SUM", "MIN", "MAX", "INT", "SQRT", "POWER",
    "VLOOKUP", "HLOOKUP", "MEAN", "CONCAT",
    "SI", "ET", "OU", "NON", "SOMME", "ENT", "RACINE", "PUISSANCE",
    "RECHERCHEV", "RECHERCHEH",
}

#: Traductions appliquees par ExcelParser._normalize_func vers un nom que le
#: moteur ne connait pas : le parseur accepte, le calcul echoue.
PIEGES_TRADUCTION = {
    "MOYENNE": "AVERAGE", "ARRONDI": "ROUND", "ENT.SUP": "CEILING",
    "RECHERCHEX": "XLOOKUP", "EQUIV": "MATCH", "SIERREUR": "IFERROR",
}

#: Noms de feuille reconnus par le mecanisme de valeur consolidee de pyabcd,
#: obtenus par substitution sur l'adresse de l'input (batiments.py).
#: L'ordre reproduit celui des motifs testes dans le code.
FEUILLES_CONSOLIDATION = ("sheet_Validation", "sheet_Validations",
                          "sheet_Default", "sheet_Defaults")

MOTIF_NOM_FEUILLE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*$')
MOTIF_REF = re.compile(r'^(?:([A-Za-z_][A-Za-z0-9_]*)!)?\$?([A-Za-z]{1,3})\$?(\d+)$')

erreurs: list[str] = []
avertissements: list[str] = []


#: Alphabet retenu par pyabcd.Utils.Text.simplify. Volontairement ASCII :
#: la fonction d'origine parcourt deux chaines a-z et A-Z, si bien qu'un
#: caractere accentue n'est pas transcrit mais supprime -- "Vegetation" et
#: "Végétation" ne se simplifient donc pas pareil. Utiliser str.isalpha()
#: conserverait les accents et manquerait les collisions reelles.
ALPHABET = "abcdefghijklmnopqrstuvwxyz"


def simplifier(texte) -> str:
    """Reproduit pyabcd.Utils.Text.simplify : lettres ASCII, minuscules, 50 max."""
    return "".join(c for c in str(texte).lower() if c in ALPHABET)[:50]


def formules(ws):
    for ligne in ws.iter_rows():
        for cell in ligne:
            if isinstance(cell.value, str) and cell.value.startswith("="):
                yield cell.coordinate, cell.value


def masquer_texte(f: str) -> str:
    return re.sub(r'"[^"]*"', '""', f)


def masquer_references(f: str) -> str:
    """Retire les references, dont les numeros de ligne se confondent avec des nombres."""
    return re.sub(
        r'([A-Za-z_][A-Za-z0-9_]*!)?\$?[A-Za-z]{1,3}\$?\d+(:\$?[A-Za-z]{1,3}\$?\d+)?',
        "", f
    )


# ------------------------------------------------------------- CONTROLES

def controler_formule(feuille, coord, brute, noms_feuilles, wb):
    ou = f"{feuille}!{coord}"
    f = brute[1:]

    if f.count('"') % 2:
        erreurs.append(f"{ou} : guillemets non appaires")
        return
    sans_texte = masquer_texte(f)

    if ";" in sans_texte:
        erreurs.append(
            f"{ou} : point-virgule -- le separateur d'arguments est la virgule"
        )
    # Une virgule decimale est indiscernable d'un separateur d'arguments entre
    # deux nombres : `IF(x,4,1)` et `0,33` ont la meme forme. On ne signale
    # directement que le cas ou elle est quasi certaine -- un coefficient
    # accole a une multiplication ou une division. Le reste est rattrape par
    # le controle d'arite, qui voit l'argument surnumeraire qu'elle produit.
    if re.search(r"\d,\d+\s*[*/]|[*/]\s*\d,\d", sans_texte):
        erreurs.append(
            f"{ou} : virgule decimale dans un coefficient -- "
            "le separateur decimal est le point"
        )
    controler_arite(ou, sans_texte)
    if "^" in sans_texte:
        erreurs.append(f"{ou} : operateur '^' inconnu du parseur, utiliser POWER(x,n)")
    if "%" in sans_texte:
        erreurs.append(f"{ou} : operateur '%' inconnu du parseur, diviser par 100")
    if "<>" in sans_texte:
        erreurs.append(f"{ou} : '<>' est parse mais jamais evalue, ecrire NOT(a=b)")

    reduite, residu, fonctions, jetons = reduire(f)
    if not reduite:
        erreurs.append(
            f"{ou} : formule non reduite par le parseur -- pyabcd rejette le "
            f"classeur entier. Reste a reduire : {residu}"
        )

    for nom in fonctions:
        cible = PIEGES_TRADUCTION.get(nom)
        if cible:
            erreurs.append(
                f"{ou} : '{nom}' est traduit en {cible}, que le moteur n'implemente pas"
            )
        elif nom not in EVALUABLES:
            erreurs.append(f"{ou} : fonction '{nom}' non evaluable par pyabcd")

    # Un nom de fonction en minuscules n'est pas reconnu comme un appel : il
    # reste un jeton libre et empeche la reduction. Le signaler nommement,
    # sinon l'utilisateur ne comprend pas le message de non-reduction.
    for nom in re.findall(r'\b([A-Za-z][A-Za-z0-9_.]*)\s*\(', sans_texte):
        if nom != nom.upper():
            erreurs.append(f"{ou} : fonction '{nom}' doit etre ecrite en majuscules")
        elif "." in nom:
            erreurs.append(
                f"{ou} : fonction '{nom}' -- le parseur n'accepte pas le point "
                "dans un nom de fonction"
            )

    controler_references(ou, feuille, jetons, noms_feuilles, f)
    controler_division(ou, sans_texte, wb)
    controler_concatenation(ou, sans_texte)
    controler_comparaison_input(ou, sans_texte)
    controler_recherche(ou, sans_texte)

    if re.search(r'\bMEAN\s*\(', sans_texte):
        erreurs.append(
            f"{ou} : MEAN ecarte les valeurs nulles de son calcul, ce n'est pas "
            "une moyenne -- ecrire la division explicitement"
        )


#: Nombre d'arguments attendu par les fonctions qui n'en acceptent pas un
#: nombre libre. Un argument surnumeraire trahit presque toujours une virgule
#: decimale prise pour un separateur.
ARITES = {
    "IF": (2, 3), "SI": (2, 3),
    "NOT": (1, 1), "NON": (1, 1),
    "SQRT": (1, 1), "RACINE": (1, 1),
    "POWER": (2, 2), "PUISSANCE": (2, 2),
    "INT": (1, 1), "ENT": (1, 1),
    "VLOOKUP": (3, 4), "RECHERCHEV": (3, 4),
    "HLOOKUP": (3, 4), "RECHERCHEH": (3, 4),
}


def controler_arite(ou, sans_texte):
    pile: list[list] = []
    i = 0
    while i < len(sans_texte):
        m = re.match(r'([A-Za-z][A-Za-z0-9_.]*)\s*\(', sans_texte[i:])
        if m:
            pile.append([m.group(1).upper(), 1])
            i += m.end()
            continue
        c = sans_texte[i]
        if c == "(":
            pile.append([None, 1])
        elif c == ")" and pile:
            nom, nombre = pile.pop()
            if nom in ARITES:
                bas, haut = ARITES[nom]
                if not bas <= nombre <= haut:
                    attendu = str(bas) if bas == haut else f"{bas} a {haut}"
                    erreurs.append(
                        f"{ou} : {nom} recoit {nombre} arguments, il en attend "
                        f"{attendu}. Souvent le signe d'une virgule decimale "
                        "prise pour un separateur d'arguments."
                    )
        elif c == "," and pile:
            pile[-1][1] += 1
        i += 1


def controler_references(ou, feuille, jetons, noms_feuilles, formule_brute):
    """Verifie que chaque reference vise une feuille existante et nommable."""
    corps = formule_brute.strip()
    for jeton in jetons:
        if jeton.startswith('"') or jeton in ("TRUE", "FALSE"):
            continue
        m = MOTIF_REF.match(jeton.split(":")[0])
        if not m:
            continue
        nom_feuille = m.group(1)
        if nom_feuille is None:
            if corps == jeton:
                erreurs.append(
                    f"{ou} : formule reduite a la reference locale '{jeton}' -- "
                    "le simplificateur de pyabcd plante sur ce cas (variable "
                    f"non definie). Ecrire ={feuille}!{jeton}."
                )
            else:
                avertissements.append(
                    f"{ou} : reference '{jeton}' non qualifiee. pyabcd la rattache "
                    f"a {feuille}, donc elle fonctionne, mais la convention est de "
                    "toujours qualifier -- et une formule qui s'y reduirait planterait."
                )
            continue
        if not MOTIF_NOM_FEUILLE.match(nom_feuille):
            erreurs.append(f"{ou} : nom de feuille '{nom_feuille}' non reconnaissable")
        elif nom_feuille not in noms_feuilles:
            erreurs.append(f"{ou} : reference vers la feuille inconnue '{nom_feuille}'")


def controler_division(ou, sans_texte, wb):
    """Traque les divisions dont le diviseur peut valoir zero.

    excel_div ignore purement un diviseur nul : `x/0` rend `x`, sans erreur et
    sans trace. C'est la seule divergence du moteur qui produise un resultat
    faux credible.
    """
    for m in re.finditer(r'/\s*([A-Za-z_][A-Za-z0-9_]*!\$?[A-Z]{1,3}\$?\d+|\d+\.?\d*|\()',
                         sans_texte):
        diviseur = m.group(1)

        if re.fullmatch(r'\d+\.?\d*', diviseur):
            if float(diviseur) == 0:
                erreurs.append(f"{ou} : division par la constante zero")
            continue

        if diviseur == "(":
            if "IF(" not in sans_texte:
                erreurs.append(
                    f"{ou} : division par une expression calculee sans garde -- "
                    "un diviseur nul serait ignore et rendrait le numerateur. "
                    "Encadrer par IF(diviseur=0,...,...)"
                )
            continue

        valeur = _valeur_constante(wb, diviseur)
        if valeur is not None:
            if valeur == 0:
                erreurs.append(f"{ou} : division par {diviseur}, qui vaut zero")
            continue

        if not re.search(r'IF\s*\(', sans_texte):
            erreurs.append(
                f"{ou} : division par {diviseur} sans garde -- si cette cellule "
                "vaut zero, la division est ignoree et la formule rend son "
                "numerateur. Encadrer par IF."
            )


def _valeur_constante(wb, reference):
    """Rend la valeur numerique d'une reference si elle est ecrite en dur."""
    nom, _, cellule = reference.partition("!")
    if nom not in wb.sheetnames:
        return None
    try:
        valeur = wb[nom][cellule.replace("$", "")].value
    except Exception:
        return None
    if isinstance(valeur, (int, float)) and not isinstance(valeur, bool):
        return float(valeur)
    return None


def controler_concatenation(ou, sans_texte):
    """'&' est traite au niveau de '*' et '/', alors qu'Excel le place apres '+'."""
    if "&" not in sans_texte:
        return
    for debut, fin in _groupes_parentheses(sans_texte):
        groupe = sans_texte[debut:fin]
        if "&" in groupe and _contient_operateur_de_tete(groupe, "+-"):
            erreurs.append(
                f"{ou} : '&' voisine '+' ou '-' sans parenthese. pyabcd donne a "
                "'&' la priorite de '*', a l'inverse d'Excel : le resultat "
                "differera. Parentheser la concatenation."
            )
            return


def _groupes_parentheses(f):
    """Rend les intervalles de chaque niveau de parenthese, le tout inclus."""
    intervalles = [(0, len(f))]
    pile = []
    for i, c in enumerate(f):
        if c == "(":
            pile.append(i)
        elif c == ")" and pile:
            intervalles.append((pile.pop() + 1, i))
    return intervalles


def _contient_operateur_de_tete(groupe, operateurs):
    """Cherche un operateur au niveau le plus externe du groupe."""
    profondeur = 0
    for i, c in enumerate(groupe):
        if c == "(":
            profondeur += 1
        elif c == ")":
            profondeur -= 1
        elif profondeur == 0 and c in operateurs:
            # Ecarte le moins unaire et les nombres negatifs.
            if c == "-" and (i == 0 or groupe[i - 1] in "(,*/&+-<>="):
                continue
            return True
    return False


def controler_comparaison_input(ou, sans_texte):
    """`<`, `>`, `<=`, `>=` levent une exception sur une chaine vide.

    Un input non saisi vaut la chaine vide : le comparer directement fait
    echouer le calcul du batiment entier, sans resultat partiel.
    """
    for m in re.finditer(r'(sheet_Inputs!\$?[A-Z]{1,3}\$?\d+)\s*(<=|>=|<|>)', sans_texte):
        erreurs.append(
            f"{ou} : {m.group(1)} compare par '{m.group(2)}' -- un champ non "
            "saisi vaut la chaine vide et fait echouer le calcul. Comparer la "
            "valeur consolidee."
        )
    for m in re.finditer(r'(<=|>=|<|>)\s*(sheet_Inputs!\$?[A-Z]{1,3}\$?\d+)', sans_texte):
        erreurs.append(
            f"{ou} : {m.group(2)} compare par '{m.group(1)}' -- un champ non "
            "saisi vaut la chaine vide et fait echouer le calcul. Comparer la "
            "valeur consolidee."
        )


def controler_recherche(ou, sans_texte):
    """VLOOKUP ignore son 4e argument et leve si rien n'est trouve."""
    for nom in ("VLOOKUP", "RECHERCHEV"):
        if re.search(rf'\b{nom}\s*\(', sans_texte):
            avertissements.append(
                f"{ou} : {nom} ignore son 4e argument, cherche toujours en "
                "correspondance exacte, et leve une exception si la valeur est "
                "absente. Pour un intervalle, utiliser des IF imbriques."
            )
    for nom in ("HLOOKUP", "RECHERCHEH"):
        if re.search(rf'\b{nom}\s*\(', sans_texte):
            erreurs.append(
                f"{ou} : {nom} compare sans exiger de tableau trie et retient la "
                "premiere colonne satisfaisante -- son resultat n'est pas celui "
                "d'Excel. Utiliser des IF imbriques."
            )


