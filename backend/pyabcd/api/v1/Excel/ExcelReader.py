from openpyxl import load_workbook
import re
from .ExcelParser import ExcelParseur
from .ExcelSimplifier import ExcelSimplifier
from .excel_import_errors import ExcelImportError, ExcelImportErrors
import json


def _parse_indicator_cell(raw: str) -> dict:
    """
    Sépare le nom pur des métadonnées optionnelles écrites dans la même cellule.

    Lignes reconnues (insensibles à la casse, après le nom) :
      seuils: 1.5, 2.5, 3.5   → 3 flottants délimitant 4 catégories
      sens: direct|indirect    → sens des couleurs (direct = 1=vert…4=rouge)
      titres: Risque | RGA     → hiérarchie de titres (séparateur |)

    Toutes les autres lignes forment le nom de l'indicateur.
    """
    lines = raw.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    name_lines = []
    seuils = None
    sens = None
    titres = None

    for line in lines:
        stripped = line.strip()
        lower = stripped.lower()
        if lower.startswith('seuils:'):
            val = stripped[len('seuils:'):].strip()
            try:
                seuils = [float(v.strip()) for v in val.split(',') if v.strip()]
            except ValueError:
                pass
        elif lower.startswith('sens:'):
            val = stripped[len('sens:'):].strip().lower()
            if val in ('direct', 'indirect'):
                sens = val
        elif lower.startswith('titres:'):
            val = stripped[len('titres:'):].strip()
            titres = [t.strip() for t in val.split('|') if t.strip()]
        else:
            name_lines.append(line)

    return {
        'name': '\n'.join(name_lines).strip(),
        'seuils': seuils,
        'sens': sens,
        'titres': titres,
    }


class ExcelReader:
    def __init__(self, filename=None, wb=None):
        self.indicators=[]#{"excel_simple_name":str,"name":str,"calculation":dict}
        self.datas=[]#{"excel_simple_name":str,"calculation":dict}
        self.inputs=[]#{"excel_simple_name":str,"name":str,"type":str,"help":str}
        self.unknown=[]
        if wb==None :
            self.wb = load_workbook(filename, data_only=False)
        else :
            self.wb = wb
        self.parser = ExcelParseur(wb=self.wb)
    def add_indicators(self,sheetname,nameline,calculationline):
        if sheetname not in self.wb.sheetnames:
            raise ExcelImportError(
                "La feuille d'indicateurs sélectionnée n'existe pas dans le fichier importé.",
                sheet=sheetname,
                hint=f"Feuilles présentes dans le fichier : {', '.join(self.wb.sheetnames)}.",
            )
        sheet = self.wb[sheetname]
        init_col = 1
        flag = True
        while flag :
            cell = sheet.cell(row=nameline, column=init_col)
            name = cell.value
            flag = isinstance(name,str) and len(name.replace(" ","").replace("\n","").replace("\r","").replace("\t",""))>=1
            if flag :
                parsed = _parse_indicator_cell(name)
                self.indicators.append({
                    "excel_simple_name": sheetname+"!"+cell.column_letter+str(calculationline),
                    "name": parsed["name"] or name,
                    "seuils": parsed["seuils"],
                    "sens": parsed["sens"],
                    "titres": parsed["titres"],
                })
                self.parser.parse(sheetname,init_col,calculationline)
            init_col+=1
        trees = self.parser.build_all_trees()
        simp = ExcelSimplifier(trees)
        # Contrôle PAR ÉLÉMENT : on parcourt tous les indicateurs avant de
        # rendre la main. Lever au premier obligeait à corriger une cellule,
        # réimporter, découvrir la suivante — dix fois pour dix indicateurs
        # sans formule, alors que le classeur les montre tous d'un coup.
        erreurs = []
        for x in self.indicators :
            if x["excel_simple_name"] not in simp.trees:
                erreurs.append(ExcelImportError(
                    f"L'indicateur « {x['name']} » n'a pas de formule valide.",
                    sheet=sheetname,
                    cell=x["excel_simple_name"].split("!", 1)[1],
                    hint=(
                        f"La cellule de la ligne {calculationline} sous le nom de cet "
                        "indicateur (ligne d'en-tête) doit contenir une formule commençant "
                        "par « = ». Elle est actuellement vide ou ne contient pas de formule."
                    ),
                ))
                continue
            x["calculation"] = simp.trees[x["excel_simple_name"]]
        if erreurs:
            raise ExcelImportErrors(erreurs)
    def add_inputs(self,sheetname,nameline,calculationline,sheetref=None,linetype=None,linehelp=None):
        if sheetname not in self.wb.sheetnames:
            raise ExcelImportError(
                "La feuille d'inputs sélectionnée n'existe pas dans le fichier importé.",
                sheet=sheetname,
                hint=f"Feuilles présentes dans le fichier : {', '.join(self.wb.sheetnames)}.",
            )
        sheet = self.wb[sheetname]
        init_col = 1
        flag = True
        while flag :
            cell = sheet.cell(row=nameline, column=init_col)
            name = cell.value
            flag = isinstance(name,str) and len(name.replace(" ","").replace("\n","").replace("\r","").replace("\t",""))>=1
            if flag :
                if not(sheetref==None) and not(linetype==None) and not(linehelp==None):
                    if sheetref not in self.wb.sheetnames:
                        raise ExcelImportError(
                            "La feuille de référence (types et aides des inputs) est "
                            "absente du fichier importé.",
                            sheet=sheetref,
                            hint=(
                                f"Ajoutez une feuille nommée « {sheetref} » contenant, pour "
                                "chaque colonne d'input (même ordre que la feuille "
                                f"d'inputs), le type en ligne {linetype} et l'aide en ligne "
                                f"{linehelp}."
                            ),
                        )
                    type1 = self.wb[sheetref].cell(row=linetype, column=init_col).value
                    help1 = self.wb[sheetref].cell(row=linehelp, column=init_col).value
                else :
                    raise Exception("Fonction de détermination automatique des types non encore encodé")
                self.inputs.append({"excel_simple_name":sheetname+"!"+cell.column_letter+str(calculationline),"name":name,"type":type1,"help":help1})
            init_col+=1
    def __type_reference(self, ref: str):
        if "!" in ref :
            # Référence distante (avec nom de feuille)
            if re.match(r'^[A-Za-z_][A-Za-z0-9_]*!?(\$?[A-Z]+\$?\d+)(:\$?[A-Z]+\$?\d+)?$', ref):
                if ":" in ref:
                    return "range_distante"   # plage avec feuille
                else:
                    return "cell_distante"    # cellule avec feuille
            # Sinon, ce n'est pas une référence
            else:
                return None


        else :
            # Référence locale (sans nom de feuille)
            if re.match(r'^\$?[A-Z]+\$?\d+(:\$?[A-Z]+\$?\d+)?$', ref):
                if ":" in ref:
                    return "range_locale"     # plage locale
                else:
                    return "cell_locale"      # cellule locale

            # Sinon, ce n'est pas une référence
            else:
                return None
    def range_to_cells(self,ref: str):
        """
        Convertit un range Excel (avec ou sans nom de feuille) en liste de cellules individuelles.
        Exemple: "A1:C3" → ["A1","A2","A3","B1","B2","B3","C1","C2","C3"]
        """
        # Extraire feuille si présente
        if "!" in ref:
            sheet, r = ref.split("!", 1)
        else:
            sheet = None
            r = ref

        # Extraire début et fin du range
        m = re.match(r'([A-Z]+)(\d+):([A-Z]+)(\d+)', r, re.I)
        if not m:
            # Pas un range, retourner la cellule unique
            return [ref]

        col_start, row_start, col_end, row_end = m.groups()
        row_start, row_end = int(row_start), int(row_end)

        # Convertir lettres de colonnes en nombres
        def col_to_num(col):
            num = 0
            for c in col.upper():
                num = num * 26 + (ord(c) - 64)
            return num

        def num_to_col(n):
            s = ""
            while n > 0:
                n, r = divmod(n-1, 26)
                s = chr(r+65) + s
            return s

        c_start, c_end = col_to_num(col_start), col_to_num(col_end)

        cells = []
        for c in range(c_start, c_end+1):
            col = num_to_col(c)
            for r in range(row_start, row_end+1):
                if sheet:
                    cells.append(f"{sheet}!{col}{r}")
                else:
                    cells.append(f"{col}{r}")
        return cells
    def _get_unknown(self,Largs,context: str = None):
        for i in range(len(Largs)) :
            if isinstance(Largs[i],str) :
                ref = self.__type_reference(Largs[i])
                if ref in ("cell_locale", "range_locale") :
                    raise ExcelImportError(
                        "Une formule référence une cellule sans préciser sa feuille — "
                        "non supporté au réimport, chaque référence de cellule doit "
                        f"inclure le nom de sa feuille (référence trouvée : « {Largs[i]} »).",
                        hint=(
                            f"Dans Excel, préfixez cette référence par le nom de sa feuille "
                            f"(ex. « Feuil1!{Largs[i]} »)."
                            + (f" Concerné : {context}." if context else "")
                        ),
                    )
                elif ref=="range_distante" :
                    self._get_unknown(self.range_to_cells(Largs[i]),context)
                elif ref == "cell_distante" :
                    name=Largs[i].replace("$","")
                    unfound=True
                    if unfound :
                        for x in self.indicators :
                            if name == x["excel_simple_name"] :
                                unfound = False
                                break
                    if unfound :
                        for x in self.datas :
                            if name == x["excel_simple_name"] :
                                unfound = False
                                break
                    if unfound :
                        for x in self.inputs :
                            if name == x["excel_simple_name"] :
                                unfound = False
                                break
                    if unfound :
                        if not(name in self.unknown) :
                            self.unknown.append(name)
            elif isinstance(Largs[i],dict) :
                self._get_unknown(Largs[i]['arguments'],context)
    def get_unknown(self):
        # Contrôle PAR ÉLÉMENT, comme dans `add_indicators` : une formule
        # fautive n'empêche pas d'examiner les suivantes, et le lot complet
        # est rendu d'un coup. Le corps est le même pour un indicateur et pour
        # une donnée, au contexte près : il vit dans `__examiner_references`.
        self.unknown=[]
        erreurs = []
        for x in self.indicators :
            context = f"l'indicateur « {x['name']} » ({x['excel_simple_name']})"
            try :
                self.__examiner_references(x, context)
            except ExcelImportErrors :
                raise
            except ExcelImportError as erreur :
                erreurs.append(erreur)
        for x in self.datas :
            context = f"la donnée « {x.get('name') or x['excel_simple_name']} » ({x['excel_simple_name']})"
            try :
                self.__examiner_references(x, context)
            except ExcelImportErrors :
                raise
            except ExcelImportError as erreur :
                erreurs.append(erreur)
        if erreurs :
            raise ExcelImportErrors(erreurs)

    def __examiner_references(self,x,context):
        """Suit les références d'une formule et note celles qu'on ne connaît pas.

        Lève une `ExcelImportError` sur une référence locale non qualifiée :
        c'est l'appelant qui décide de la collecter ou de la propager.
        """
        if isinstance(x["calculation"],str):
            ref = self.__type_reference(x["calculation"])
            if ref in ("cell_locale", "range_locale") :
                sheet, cell = x["excel_simple_name"].split("!", 1)
                raise ExcelImportError(
                    f"La formule de {context} référence une cellule sans préciser sa "
                    f"feuille (référence trouvée : « {x['calculation']} »).",
                    sheet=sheet, cell=cell, formula=x["calculation"],
                    hint="Préfixez cette référence par le nom de sa feuille dans Excel.",
                )
            elif ref=="range_distante" :
                self._get_unknown(self.range_to_cells(x["calculation"]),context)
            elif ref == "cell_distante" :
                name=x["calculation"].replace("$","")
                unfound=True
                if unfound :
                    for X in self.indicators :
                        if name == X["excel_simple_name"] :
                            unfound = False
                            break
                if unfound :
                    for X in self.datas :
                        if name == X["excel_simple_name"] :
                            unfound = False
                            break
                if unfound :
                    for X in self.inputs :
                        if name == X["excel_simple_name"] :
                            unfound = False
                            break
                if unfound :
                    if not(name in self.unknown) :
                        self.unknown.append(name)
        elif isinstance(x["calculation"],dict):
            self._get_unknown(x["calculation"]['arguments'],context)
    def __parse_cell(self,cell_ref: str):
        """
        Extrait la feuille, la colonne et la ligne d'une cellule Excel.
        Exemples:
            "A1" -> (None, "A", 1)
            "Sheet1!B2" -> ("Sheet1", "B", 2)
        """
        # Séparer la feuille si présente
        if "!" in cell_ref:
            sheet, ref = cell_ref.split("!", 1)
        else:
            sheet = None
            ref = cell_ref

        # Extraire colonne et ligne
        m = re.match(r'([A-Z]+)(\d+)', ref, re.I)
        if not m:
            return None  # non valide

        col, row = m.groups()
        return sheet, col.upper(), int(row)
    def _read_name_from_row1(self, sheetname: str, col: str) -> str | None:
        """Lit le nom en ligne 1 de la colonne col dans la feuille sheetname, ou None."""
        try:
            val = self.wb[sheetname][col + "1"].value
            if val is not None and str(val).strip():
                return str(val).strip()
        except Exception:
            pass
        return None

    def extand(self):
        self.get_unknown()
        searched=[]
        for fullname_cell in self.unknown :
            sheetname,col,row = self.__parse_cell(fullname_cell)
            searched.append(sheetname+'!'+col+str(row))
            self.parser.parse(sheetname,col,row)
        trees = self.parser.build_all_trees()
        simp = ExcelSimplifier(trees)
        for x in searched :
            sheetname,col,row = self.__parse_cell(x)
            name = self._read_name_from_row1(sheetname, col)
            if x in simp.trees :
                self.datas.append({"excel_simple_name":x,"name":name,"calculation":simp.trees[x]})
            else :
                self.datas.append({"excel_simple_name":x,"name":name,"calculation":json.dumps(self.wb[sheetname][col+str(row)].value)})

    def extand_all(self,max_try=100):
        self.get_unknown()
        count = 0
        while len(self.unknown)>0 and count<max_try:
            count+=1
            print("Times "+str(count))
            self.extand()
        if len(self.unknown)>0:
            raise ExcelImportError(
                f"{len(self.unknown)} référence(s) de cellule n'ont pas pu être résolues "
                f"après {max_try} passes d'exploration (dépendances circulaires, ou "
                "cellules référencées par une formule mais introuvables dans le fichier).",
                hint=(
                    "Vérifiez que ces cellules existent bien dans le fichier et que leur "
                    "formule ne dépend pas d'elle-même, directement ou indirectement : "
                    + ", ".join(self.unknown[:20])
                    + (f" (+{len(self.unknown) - 20} autres)" if len(self.unknown) > 20 else "")
                ),
            )
        
if __name__=="__main__" :
    ER = ExcelReader(filename = "canicule.xlsx")
    ER.add_indicators("sheet_local_visible",1,2)
    ER.add_inputs("sheet_Inputs",1,2,"sheet_Ref",2,3)
    ER.extand_all()
    with open("datas.json","w") as file :
        tree = json.dump(ER.datas,file,indent=2)
    with open("inputs.json","w") as file :
        tree = json.dump(ER.inputs,file,indent=2)
    with open("indicators.json","w") as file :
        tree = json.dump(ER.indicators,file,indent=2)