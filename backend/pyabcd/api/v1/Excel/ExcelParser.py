import re
from openpyxl import load_workbook
from .excel_import_errors import ExcelImportError

# Table de normalisation : noms de fonctions français → anglais Excel
# Utilisée au parsing pour que les AST stockés en base utilisent toujours l'anglais.
_FR_TO_EN: dict[str, str] = {
    # Maths & statistiques
    "SOMME": "SUM", "MOYENNE": "AVERAGE", "MEDIANE": "MEDIAN",
    "ENT": "INT", "ARRONDI": "ROUND", "ARRONDI.SUP": "ROUNDUP",
    "ARRONDI.INF": "ROUNDDOWN", "PLAFOND": "CEILING", "PLANCHER": "FLOOR",
    "TRONQUE": "TRUNC", "RACINE": "SQRT", "PUISSANCE": "POWER",
    "PRODUIT": "PRODUCT", "SOMMEPROD": "SUMPRODUCT",
    "SIGNE": "SIGN", "PGCD": "GCD", "PPCM": "LCM",
    "ALEA": "RAND", "DEGRES": "DEGREES",
    # Statistiques
    "ECARTYPE": "STDEV", "ECARTYPEPA": "STDEVP",
    "GRANDE.VALEUR": "LARGE", "PETITE.VALEUR": "SMALL", "RANG": "RANK",
    # Dénombrements et sommes conditionnelles
    "NB": "COUNT", "NBVAL": "COUNTA", "NB.VIDE": "COUNTBLANK",
    "NB.SI": "COUNTIF", "NB.SI.ENS": "COUNTIFS",
    "SOMME.SI": "SUMIF", "SOMME.SI.ENS": "SUMIFS",
    "MOYENNE.SI": "AVERAGEIF", "MOYENNE.SI.ENS": "AVERAGEIFS",
    # Logique
    "SI": "IF", "ET": "AND", "OU": "OR", "NON": "NOT",
    "SIERREUR": "IFERROR", "SI.CONDITIONS": "IFS",
    # Recherche
    "RECHERCHEV": "VLOOKUP", "RECHERCHEH": "HLOOKUP", "RECHERCHEX": "XLOOKUP",
    "EQUIV": "MATCH", "DECALER": "OFFSET", "CHOISIR": "CHOOSE",
    # Texte
    "GAUCHE": "LEFT", "DROITE": "RIGHT", "STXT": "MID", "NBCAR": "LEN",
    "MAJUSCULE": "UPPER", "MINUSCULE": "LOWER", "NOMPROPRE": "PROPER",
    "SUPPRESPACE": "TRIM", "CHERCHE": "SEARCH", "TROUVE": "FIND",
    "REMPLACER": "REPLACE", "SUBSTITUER": "SUBSTITUTE",
    "TEXTE": "TEXT", "VALEUR": "VALUE", "CONCATENER": "CONCATENATE",
    # Date & heure
    "ANNEE": "YEAR", "MOIS": "MONTH", "JOUR": "DAY",
    "HEURE": "HOUR", "SECONDE": "SECOND",
    "JOURSEM": "WEEKDAY", "NO.SEMAINE": "WEEKNUM",
    "FIN.MOIS": "EOMONTH", "MOIS.DECALER": "EDATE",
    "NB.JOURS.OUVRE": "NETWORKDAYS", "SERIE.JOUR.OUVRE": "WORKDAY",
    # Finances
    "VPM": "PMT", "VA": "PV", "VC": "FV", "NPM": "NPER",
    "TAUX": "RATE", "VAN": "NPV", "TRI": "IRR",
}


def _normalize_func(name: str) -> str:
    """Retourne le nom de fonction Excel anglais correspondant, ou le nom d'origine."""
    return _FR_TO_EN.get(name.upper(), name)


class ExcelParseur:
    def __init__(self, filename=None, wb=None):
        if wb==None :
            self.wb = load_workbook(filename, data_only=False)
        else :
            self.wb=wb
        self.references = []  # Liste des cellules, plages, littéraux
        self.cell_map = {}    # Map cell -> {n}

    # Étape 1 : repérer cellules/plages/littéraux et les remplacer par {n}
    def extract_references(self, formula):
        # Extraction prioritaire des nombres négatifs
        neg_number_pattern = r'(?<![\w}\d,=\/\*\+<>;])-(\d+(\.\d+)?)'
        matches = list(re.finditer(neg_number_pattern, formula))
        offset = 0
        for m in matches:
            token = m.group(0)
            self.references.append(token)
            idx = len(self.references) - 1
            formula = formula[:m.start()+offset] + f'{{{idx}}}' + formula[m.end()+offset:]
            offset += len(f'{{{idx}}}') - (m.end() - m.start())
        formula = formula.replace("TRUE()","TRUE").replace("FALSE()","FALSE")
        # Regex pour cellule/plage ($A$1, A2, Sheet1!B3, etc.)
        # \{[0-9]+\} en tête pour ignorer les placeholders créés par la passe 1
        offset = 0
        token_pattern = r'\{[0-9]+\}|([A-Za-z_][A-Za-z0-9_]*!)?\$?[A-Za-z]+\$?\d+(:\$?[A-Za-z]+\$?\d+)?|TRUE|FALSE|"[^"]*"|\d+(\.\d+)?'
        matches = list(re.finditer(token_pattern, formula))
        for m in matches:
            token = m.group(0)
            if re.fullmatch(r'\{[0-9]+\}', token):
                continue  # placeholder déjà créé par la passe 1, ne pas re-tokeniser
            if token.startswith('"') or token in ("TRUE", "FALSE") or re.match(r'\d+(\.\d+)?', token):
                # Littéral
                self.references.append(token)
            else:
                # Cellule ou plage
                self.references.append(token)
            idx = len(self.references) - 1
            formula = formula[:m.start()+offset] + f'{{{idx}}}' + formula[m.end()+offset:]
            offset += len(f'{{{idx}}}') - (m.end() - m.start())
        return formula

    # Étape 2 & 3 : détecter fonctions simples et opérateurs
    def parse_functions(self, formula):
        # Fonctions de la forme FONCTION({a},{b},...) avec espaces optionnels
        func_pattern = r'([A-Z][A-Z0-9_]*)\(\s*(\{[0-9]+\}\s*(,\s*\{[0-9]+\}\s*)*)?\)'
        # Exposant : priorité supérieure à */ (ex. A1^2, non géré avant -- seule la
        # forme fonction PUISSANCE(...)/POWER(...) l'était).
        op_pattern0 = r'\{[0-9]+\}\s*(\^)\s*\{[0-9]+\}'
        # Priorise les opérateurs à deux caractères (<=, >=, <>) avant les simples
        op_pattern1 = r'\{[0-9]+\}\s*([*/&])\s*\{[0-9]+\}'
        op_pattern2 = r'\{[0-9]+\}\s*([+\-])\s*\{[0-9]+\}'
        op_pattern3 = r'\{[0-9]+\}\s*(<=|>=|<>|[=<>])\s*\{[0-9]+\}'
        pure_neg_pattern = r'(?<![})])-\s*\{(\d+)\}'
        changed = True
        while changed:
            changed = False
            # Fonctions
            for m in re.finditer(func_pattern, formula):
                # Normaliser les noms français → anglais dès le parsing
                # afin que les AST stockés en base soient toujours en anglais
                func_name = _normalize_func(m.group(1))
                # Extraction des arguments en gérant les espaces
                args_str = m.group(2)
                if args_str:
                    # Nettoyer les espaces et extraire les indices
                    args = [int(x.strip().strip('{}')) for x in args_str.split(',') if x.strip()]
                else:
                    args = []
                self.references.append({"function": func_name, "arguments": args})
                idx = len(self.references) - 1
                formula = formula[:m.start()] + f'{{{idx}}}' + formula[m.end():]
                changed = True
                break  # relancer
            if changed:
                continue
            # Exposant (^) : même fonction que PUISSANCE()/POWER(), déjà géré
            # partout ailleurs (ExcelCalculator, compilateur SQL, formula_generator).
            for m in re.finditer(op_pattern0, formula):
                left, op, right = re.match(r'\{(\d+)\}\s*(\^)\s*\{(\d+)\}', m.group(0)).groups()
                left, right = int(left), int(right)
                self.references.append({"function": "POWER", "arguments": [left, right]})
                idx = len(self.references) - 1
                formula = formula[:m.start()] + f'{{{idx}}}' + formula[m.end():]
                changed = True
                break
            if changed:
                continue
            # Opérateurs1
            for m in re.finditer(op_pattern1, formula):
                left, op, right = re.match(r'\{(\d+)\}\s*([*/&])\s*\{(\d+)\}', m.group(0)).groups()
                left, right = int(left), int(right)
                # Garde le nom de fonction '&' pour la concaténation
                func_name = op
                self.references.append({"function": func_name, "arguments": [left, right]})
                idx = len(self.references) - 1
                formula = formula[:m.start()] + f'{{{idx}}}' + formula[m.end():]
                changed = True
                break
            if changed:
                continue
            # Moins unaire : priorité entre */ et +-
            for m in re.finditer(pure_neg_pattern, formula):
                ref_idx = int(m.group(1))
                self.references.append({"function": "NEG", "arguments": [ref_idx]})
                idx = len(self.references) - 1
                formula = formula[:m.start()] + f'{{{idx}}}' + formula[m.end():]
                changed = True
                break
            if changed:
                continue
            # Opérateurs2
            for m in re.finditer(op_pattern2, formula):
                left, op, right = re.match(r'\{(\d+)\}\s*([+\-])\s*\{(\d+)\}', m.group(0)).groups()
                left, right = int(left), int(right)
                func_name = op
                self.references.append({"function": func_name, "arguments": [left, right]})
                idx = len(self.references) - 1
                formula = formula[:m.start()] + f'{{{idx}}}' + formula[m.end():]
                changed = True
                break
            if changed:
                continue
            # Opérateurs3
            for m in re.finditer(op_pattern3, formula):
                left, op, right = re.match(r'\{(\d+)\}\s*(<=|>=|<>|[=<>])\s*\{(\d+)\}', m.group(0)).groups()
                left, right = int(left), int(right)
                # Garde le nom de fonction '&' pour la concaténation
                func_name = op
                self.references.append({"function": func_name, "arguments": [left, right]})
                idx = len(self.references) - 1
                formula = formula[:m.start()] + f'{{{idx}}}' + formula[m.end():]
                changed = True
                break
            if changed:
                continue
        return formula
    # Étape 4 : gérer parenthèses profondes
    def handle_parentheses(self, formula):
        formula = formula.replace(",)",")")
        paren_pattern = r'\(\{(\d+)\}\)'
        m = re.search(paren_pattern, formula)
        if m:
            idx = int(m.group(1))
            formula = formula[:m.start()] + f'{{{idx}}}' + formula[m.end():]
        return formula

    # Construire l'arbre final à partir d'un index
    def build_tree(self, idx):
        val = self.references[idx]
        if isinstance(val, dict):
            # Fonction avec arguments
            return {"function": val["function"], "arguments": [self.build_tree(a) if isinstance(a, int) else a for a in val["arguments"]]}
        elif isinstance(val, int):
            return self.build_tree(val)
        else:
            return val  # Littéral ou cellule

    # Parse toutes les cellules de la ligne 2
    def parse_ligne2(self):
        for sheetname in self.wb.sheetnames:
            sheet = self.wb[sheetname]
            for col in range(1, sheet.max_column + 1):
                self.parse(sheetname,col,2)

    # Parse la cellule choisie
    def parse(self, sheetname, col, line):
        if sheetname not in self.wb.sheetnames:
            raise ExcelImportError(
                "Une formule référence une feuille absente du fichier importé.",
                sheet=sheetname,
                hint=(
                    f"Ajoutez une feuille nommée « {sheetname} » au classeur, ou corrigez "
                    "la formule qui la référence pour qu'elle pointe vers une feuille "
                    f"existante. Feuilles présentes dans le fichier : {', '.join(self.wb.sheetnames)}."
                ),
            )
        sheet = self.wb[sheetname]
        if isinstance(col, str):
            cell = sheet[col + str(line)]
        else:
            cell = sheet.cell(row=line, column=col)
        if isinstance(cell.value, str) and cell.value.startswith('='):
            original_formula = cell.value
            formula = cell.value[1:]
            formula = self.extract_references(formula)
            # Boucle : parse_functions jusqu'à stabilité, puis handle_parentheses jusqu'à stabilité
            prev__formula=None
            while prev__formula != formula:
                prev__formula = formula
                prev_formula = None
                while prev_formula != formula:
                    prev_formula = formula
                    formula = self.parse_functions(formula)
                prev_formula = None
                formula = self.handle_parentheses(formula)
            # Vérification finale : la formule doit être de la forme {entier}
            if not re.fullmatch(r'\{\d+\}', formula):
                raise ExcelImportError(
                    "Cette formule utilise une syntaxe non reconnue et n'a pas pu être "
                    "interprétée entièrement.",
                    sheet=sheetname,
                    cell=cell.coordinate,
                    formula=original_formula,
                    hint=(
                        "Vérifiez la syntaxe de cette formule dans Excel (fonction non "
                        "supportée, parenthèses ou virgules mal placées, référence de "
                        "cellule malformée...). État partiellement réduit obtenu : "
                        f"{formula!r} (chaque {{n}} représente une sous-expression déjà "
                        "reconnue)."
                    ),
                )
            self.cell_map[f"{sheetname}!{cell.column_letter}{str(line)}"] = f"{{{len(self.references)-1}}}"
    # Construire tous les arbres
    def build_all_trees(self):
        final_trees = {}
        for cell, idx_str in self.cell_map.items():
            idx = int(idx_str.strip("{}"))
            final_trees[cell] = self.build_tree(idx)
        return final_trees

# Exemple d'utilisation
if __name__ == "__main__":
    parser = ExcelParseur("canicule.xlsx")  # Remplacer par ton fichier
    parser.parse_ligne2()
    trees = parser.build_all_trees()
    import json
    with open("save.json","w") as file :
        json.dump(trees,file,indent=2)
