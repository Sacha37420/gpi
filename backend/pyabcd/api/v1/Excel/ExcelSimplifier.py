import re

class ExcelSimplifier:
    def __init__(self, trees):
        """
        trees: dict d'arbres renvoyé par ParseurExcel.build_all_trees()
        wb: openpyxl.Workbook (optionnel, utilisé pour déterminer feuille par défaut si nécessaire)
        """
        self.trees = trees
        self.simplify_arg()
        #self.fuse_args()
    def type_reference(self,ref: str):
        # Vérifier cellule ou plage avec feuille (distante)
        if "!" in ref :
            if re.match(r'^[A-Za-z_][A-Za-z0-9_]*!?(\$?[A-Z]+\$?\d+(:\$?[A-Z]+\$?\d+)?)$', ref):
                return "distante"
        # Vérifier cellule ou plage locale
        elif re.match(r'^\$?[A-Z]+\$?\d+(:\$?[A-Z]+\$?\d+)?$', ref):
            return "locale"
        else:
            return None
    def simplify_arg(self):
        for x in self.trees :
            if isinstance(self.trees[x],str) :
                ref = self.type_reference(self.trees[x])
                if ref=="locale" :
                    self.trees[x]=x.split("!")[0]+"!"+self.trees[x].replace("$","")
                elif ref == "distante" :
                    self.trees[x]=self.trees[x].replace("$","")
            elif isinstance(self.trees[x],dict) :
                self._simplify_arg(self.trees[x]["arguments"],x.split("!")[0])
    def _simplify_arg(self,arg_list,sheet_name):
        for i in range(len(arg_list)):
            if isinstance(arg_list[i],str) :
                ref = self.type_reference(arg_list[i])
                if (arg_list[i]=="AF2"):
                    print(ref)
                
                if (arg_list[i]=="AF2"):
                    print("AF2 : "+str(ref))
                if ref=="locale" :
                    arg_list[i]=sheet_name+"!"+arg_list[i].replace("$","")
                elif ref == "distante" :
                    arg_list[i]=arg_list[i].replace("$","")
            elif isinstance(arg_list[i],dict) :
                self._simplify_arg(arg_list[i]["arguments"],sheet_name)
    # ------------------ FUSION DES RANGES ------------------
    def fuse_args(self):
        for cell in self.trees:
            self.trees[cell] = self._fuse_tree(self.trees[cell])

    def _fuse_tree(self, node):
        refs = []

        # Collecte toutes les références
        def collect(n):
            if isinstance(n, dict):
                for a in n["arguments"]:
                    collect(a)
            elif isinstance(n, str):
                parsed = self._parse_ref(n)
                if parsed:
                    refs.append(parsed)
        collect(node)

        # Identifier les grands ranges (non inclus dans un autre)
        ranges = [r for r in refs if r["type"] == "range"]
        unique_ranges = []
        for r in ranges:
            if not any(self._is_inside(r, u) and r != u for u in unique_ranges):
                unique_ranges.append(r)

        # Réécriture
        def rewrite(n):
            if isinstance(n, dict):
                return {"function": n["function"], "arguments": [rewrite(a) for a in n["arguments"]]}
            elif isinstance(n, str):
                parsed = self._parse_ref(n)
                if not parsed:
                    return n

                for big in unique_ranges:
                    if self._is_inside(parsed, big) and parsed != big:
                        dx1 = parsed["c1"] - big["c1"]
                        dy1 = parsed["r1"] - big["r1"]
                        n_cols = parsed["c2"] - parsed["c1"] + 1
                        n_rows = parsed["r2"] - parsed["r1"] + 1
                        if parsed["type"] == "cell":
                            return f"{big['sheet']}!{big['col1']}{big['r1']}:{big['col2']}{big['r2']}[{dx1}:{n_cols}][{dy1}:{n_rows}]"
                        else:
                            return f"{big['sheet']}!{big['col1']}{big['r1']}:{big['col2']}{big['r2']}[{dx1}:{n_cols}][{dy1}:{n_rows}]"

                # Sinon référence standard
                if parsed["type"] == "cell":
                    return f"{parsed['sheet']}!{parsed['col1']}{parsed['r1']}"
                else:
                    return f"{parsed['sheet']}!{parsed['col1']}{parsed['r1']}:{parsed['col2']}{parsed['r2']}"
            else:
                return n

        return rewrite(node)

    # ------------------ PARSE REF ------------------
    def _parse_ref(self, ref):
        m = re.match(r'(?:(?P<sheet>[A-Za-z_][A-Za-z0-9_]*)!)?(?P<col1>[A-Z]+)(?P<row1>\d+)(:(?P<col2>[A-Z]+)(?P<row2>\d+))?', ref)
        if not m:
            return None
        sheet = m.group("sheet") if m.group("sheet") else "Sheet1"
        col1 = m.group("col1")
        row1 = int(m.group("row1"))
        col2 = m.group("col2") if m.group("col2") else col1
        row2 = int(m.group("row2")) if m.group("row2") else row1
        return {
            "type": "cell" if col1 == col2 and row1 == row2 else "range",
            "sheet": sheet,
            "c1": self._col_to_num(col1),
            "r1": row1,
            "c2": self._col_to_num(col2),
            "r2": row2,
            "col1": col1,
            "col2": col2
        }

    # ------------------ UTILITAIRES ------------------
    def _col_to_num(self, col):
        num = 0
        for c in col.upper():
            num = num * 26 + (ord(c) - 64)
        return num

    def _is_inside(self, small, big):
        return (
            small["sheet"] == big["sheet"] and
            small["c1"] >= big["c1"] and small["r1"] >= big["r1"] and
            small["c2"] <= big["c2"] and small["r2"] <= big["r2"]
        )
if __name__=="__main__" :
    import json
    with open("save.json","r") as file :
        tree = json.load(file)
    simp = ExcelSimplifier(tree)
    with open("save2.json","w") as file :
        tree = json.dump(simp.trees,file,indent=2)
