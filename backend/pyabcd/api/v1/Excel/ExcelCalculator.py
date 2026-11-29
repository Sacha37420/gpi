import re
import json

# MOTEUR ARCHIVÉ (2026-08-04) : depuis la bascule vers le compilateur SQL
# (backend/pyabcd/api/v1/Excel/sql_compiler/, cf. PHASE2_REPORT.md/
# PHASE3_REPORT.md), cette classe n'est plus le chemin de calcul principal de
# calculateForce. Elle reste utilisée pour (a) le repli automatique en cas
# d'erreur SQL (cf. engine_switch.py), (b) l'import/ré-export Excel, qui en a
# toujours besoin — ne pas supprimer.
#
# Calcule les résultats comme le frait excel à partir des données d'entrée :
class ExcelCalculator:
    def __init__(self, inputs: dict, calculations: dict):
        # Vérifie et convertit les calculs JSON string en objets
        self.calculations = {}
        for k, v in calculations.items():
            if isinstance(v, str):
                try:
                    self.calculations[k] = json.loads(v)
                except Exception:
                    self.calculations[k] = v
            else:
                self.calculations[k] = v
        self.calculations_values = {}
        for inp in inputs :
            self.calculations_values[inp] =self.__interprete_value(inputs[inp])
    def __interprete_value(self, value):
        if isinstance(value,str) :
            try :
                a = json.loads(value)
            except :
                return value
            return self.__interprete_value(a)
        elif isinstance(value, dict):
            # Si c'est un dict avec une clé "value", extraire la valeur
            if "value" in value:
                return self.__interprete_value(value["value"])
            # Si c'est un dict vide ou sans structure reconnue, retourner None pour indiquer que ce n'est pas interprétable
            return value
        else :
            if value==None :
                return ""
            return value
    def __cell_to_col_row(self,cell:str):
        match = re.match(r"^([A-Z]+)([0-9]+)$", cell)
        if not match:
            raise ValueError(f"Cellule invalide : {cell}")
        col_str = match.group(1)
        row = int(match.group(2))
        return col_str,row
    def __col_str_to_num(self,col_str:str):
        col_num = 0
        for char in col_str:
            col_num = col_num * 26 + (ord(char) - ord('A') + 1)
        return col_num
    def __col_num_to_col_str(self,col_num:int):
        col_str = ""
        while col_num > 0:
            col_num, remainder = divmod(col_num - 1, 26)
            col_str = chr(remainder + ord('A')) + col_str
        return col_str
    def __to_float(self,value):
        if isinstance(value,str) :
            if value=="" :
                return 0.0
            while value.startswith('0') and len(value)>1 and value[1] not in ['.',','] :
                value = value[1:]
            try :
                return float(value.replace(',','.'))
            except :
                raise Exception("La conversion en float a échoué pour la valeur : "+str(value))
        elif isinstance(value,(int,float)) :
            return float(value)
        elif value == None :
            return 0.0
        else :
            raise Exception("La conversion en float a échoué pour la valeur : "+str(value))
    def __to_float_comparaison(self, value, operateur):
        """Opérande d'une comparaison d'ordre (<, <=, >, >=) ramenée à un nombre.

        Une valeur ABSENTE — chaîne vide ou None — vaut 0, exactement comme
        dans __to_float (contexte arithmétique). Jusqu'au 2026-11-17 les
        comparateurs la rejetaient alors que SUM l'acceptait : une seule donnée
        manquante dans la condition d'un IF faisait échouer la cellule entière
        (not_calculated), là où la même donnée dans une somme valait zéro. Deux
        règles pour un même vide, dans un même classeur.

        Un texte non numérique ('abc') reste une erreur : il n'a pas de place
        sur un axe ordonné, et lui donner 0 inventerait un résultat.

        Pendant SQL : pyabcd.excel_compare_operand (excel_sql_functions.sql).
        Y lire la seule asymétrie assumée entre les deux moteurs, au sujet de
        NULL.
        """
        if value is None or value == "" :
            return 0.0
        if isinstance(value, (int, float)) :
            return float(value)
        if isinstance(value, str) :
            try :
                return float(value.replace(',', '.'))
            except :
                raise Exception("La fonction "+operateur+" nécessite des nombres : « "+value+" » n'en est pas un")
        raise Exception("La fonction "+operateur+" nécessite des nombres : "+str(value)+" n'en est pas un")
    def get_prof(self,value:list):
        if isinstance(value,list) :
            return 1+self.get_prof(value[0])
        return 0
    def interprete_value(self, value):
        val = self.__interprete_value(value)
        if isinstance(val,str) :
            # teste si c'es un range excel
            match = re.match(r"^(.*)!([A-Z]+[0-9]+):([A-Z]+[0-9]+)$", val)
            if match:
                sheetname = match.group(1)
                c1,r1 = self.__cell_to_col_row(match.group(2))
                c2,r2 = self.__cell_to_col_row(match.group(3))
                list_of_values = []
                for r in range(r1,r2+1) :
                    sublist_of_values = []
                    for c in range(self.__col_str_to_num(c1),self.__col_str_to_num(c2)+1) :
                        if f"{sheetname}!{self.__col_num_to_col_str(c)}{r}" in self.calculations_values :
                            sublist_of_values.append(self.calculations_values[f"{sheetname}!{self.__col_num_to_col_str(c)}{r}"])
                        else :
                            return None
                    list_of_values.append(sublist_of_values)
                return list_of_values
            # teste si c'es une cellule excel
            match = re.match(r"^(.*)!([A-Z]+[0-9]+)$", val)
            if match:
                sheetname = match.group(1)
                cell = match.group(2)
                if f"{sheetname}!{cell}" in self.calculations_values :
                    return self.calculations_values[f"{sheetname}!{cell}"]
                else :
                    return None
            else:
                return val
        else :
            return val
    def excel_neg(self, values):
        if self.get_prof(values) != 1 or len(values) != 1 :
            raise Exception("La fonction NEG nécessite une profondeur de 1 et un seul argument")
        return -self.__to_float(values[0])
    def excel_summ(self, values):
        prof = self.get_prof(values)
        if prof == 0 :
            return 0
        if prof == 1 :
            val = 0
            for v in values :
                val += self.__to_float(v)
            return val
        val = 0
        for v in values :
            val += self.excel_summ(v)
        return val
    def excel_max(self, values):
        prof = self.get_prof(values)
        if prof == 0 :
            return 0
        if prof == 1 :
            val = None
            for v in values :
                fval = self.__to_float(v)
                if val is None or fval > val :
                    val = fval
            return val if val is not None else 0
        val = None
        for v in values :
            m = self.excel_max(v)
            if val is None or (isinstance(m, (int, float)) and m > val) :
                val = m
        return val if val is not None else 0
    def excel_min(self, values):
        prof = self.get_prof(values)
        if prof == 0 :
            return 0
        if prof == 1 :
            val = None
            for v in values :
                fval = self.__to_float(v)
                if val is None or fval < val :
                    val = fval
            return val if val is not None else 0
        val = None
        for v in values :
            m = self.excel_min(v)
            if val is None or (isinstance(m, (int, float)) and m < val) :
                val = m
        return val if val is not None else 0
    def excel_diff(self, values):
        prof = self.get_prof(values)
        if prof == 0 :
            return 0
        if prof == 1 :
            if len(values) == 0 :
                return 0
            first_val = self.__to_float(values[0])
            for val in values[1:]:
                first_val -= self.__to_float(val)
            return first_val
        else :
            first_val = self.excel_diff(values[0])
            for val in values[1:] :
                first_val -= self.excel_summ(val)
            return first_val
    def excel_mult(self, values):
        prof = self.get_prof(values)
        if prof == 0 :
            return 0
        if prof == 1 :
            result = 1
            for v in values :
                result*= self.__to_float(v)
            return result
        result = 1
        for v in values :
            result *= self.excel_mult(v)
        return result
    def excel_div(self, values):
        prof = self.get_prof(values)
        if prof == 0 :
            return 0
        if prof == 1 :
            if len(values) == 0 :
                return 0
            first_val = self.__to_float(values[0])
            for val in values[1:]:
                fval = self.__to_float(val)
                if fval != 0:
                    first_val /= fval
            return first_val
        else :
            first_val = self.excel_div(values[0])
            for val in values[1:] :
                first_val /= self.excel_mult(val)
            return first_val
    def excel_int(self, values):
        prof = self.get_prof(values)
        if prof == 1 :
            if len(values) == 1 :
                return int(values[0])
        raise Exception("La fonction INT nécessite une profondeur de 1 et un seul argument")
    def excel_mean(self, values):
        prof = self.get_prof(values)
        if prof == 0 :
            return 0
        if prof == 1 :
            total = 0
            count = 0
            for v in values :
                a = self.__to_float(v)
                if a!=0 :
                    total += a
                    count += 1
            return total / count if count > 0 else 0
        total = 0
        count = 0
        for v in values :
            m = self.excel_mean(v)
            if isinstance(m, (int, float)):
                total += m
                count += 1
        return total / count if count > 0 else 0
    def excel_concat(self, values):
        prof = self.get_prof(values)
        if prof == 0 :
            return ""
        if prof == 1 :
            result = ""
            for v in values :
                if isinstance(v, str):
                    result += v
                else:
                    try:
                        result += str(v)
                    except:
                        pass
            return result
        result = ""
        for v in values :
            result += self.excel_concat(v)
        return result
    def excel_and(self, values):
        prof = self.get_prof(values)
        if prof == 0 :
            return True
        if prof == 1 :
            for v in values :
                if not v :
                    return False
            return True
        for v in values :
            if not self.excel_and(v) :
                return False
        return True
    def excel_or(self, values):
        prof = self.get_prof(values)
        if prof == 0 :
            return False
        if prof == 1 :
            for v in values :
                if v :
                    return True
            return False
        for v in values :
            if self.excel_or(v) :
                return True
        return False
    def excel_not(self, values):
        if not(len(values)==1) :
            return None
        return not(values[0])
    def excel_if(self, values):
        if self.get_prof(values) != 1 :
            raise Exception("La fonction IF nécessite une profondeur de 1")
        condition = values[0] 
        if self.__calculate(condition) :
            if len(values) < 2 :
                return ""
            return self.__calculate(values[1])
        if len(values) < 3 :
            return ""
        return self.__calculate(values[2])
    def excel_less(self, values):
        prof = self.get_prof(values)
        if prof == 1 :
            if len(values) >= 2 :
                return self.__to_float_comparaison(values[0], "<=") <= self.__to_float_comparaison(values[1], "<=")
        raise Exception("La fonction <= nécessite une profondeur de 1 et au moins deux arguments")
    def excel_sless(self, values):
        prof = self.get_prof(values)
        if prof == 1 :
            if len(values) >= 2 :
                return self.__to_float_comparaison(values[0], "<") < self.__to_float_comparaison(values[1], "<")
        raise Exception("La fonction < nécessite une profondeur de 1 et au moins deux arguments")
    def excel_more(self, values):
        prof = self.get_prof(values)
        if prof == 1 :
            if len(values) >= 2 :
                return self.__to_float_comparaison(values[0], ">=") >= self.__to_float_comparaison(values[1], ">=")
        raise Exception("La fonction >= nécessite une profondeur de 1 et au moins deux arguments")
    def excel_smore(self, values):
        prof = self.get_prof(values)
        if prof == 1 :
            if len(values) >= 2 :
                return self.__to_float_comparaison(values[0], ">") > self.__to_float_comparaison(values[1], ">")
        raise Exception("La fonction > nécessite une profondeur de 1 et au moins deux arguments")
    def excel_abs(self, values):
        if self.get_prof(values) != 1 or len(values) != 1 :
            raise Exception("La fonction ABS nécessite une profondeur de 1 et un seul argument")
        return abs(self.__to_float(values[0]))

    def excel_sqrt(self, values):
        if self.get_prof(values) != 1 or len(values) != 1 :
            raise Exception("La fonction SQRT nécessite une profondeur de 1 et un seul argument")
        val = values[0]
        if isinstance(val, (int, float)):
            if val < 0:
                raise ValueError("La fonction SQRT ne peut pas prendre de valeur négative")
            return val ** 0.5
        else:
            try:
                fval = float(val)
                if fval < 0:
                    raise ValueError("La fonction SQRT ne peut pas prendre de valeur négative")
                return fval ** 0.5
            except:
                raise ValueError("La fonction SQRT nécessite un argument numérique")

    def excel_power(self, values):
        if self.get_prof(values) != 1 or len(values) != 2:
            raise Exception("La fonction POWER nécessite une profondeur de 1 et exactement deux arguments (base, exposant)")
        base, exp = values
        try:
            base = float(base)
            exp = float(exp)
            return base ** exp
        except Exception:
            raise ValueError("La fonction POWER nécessite deux arguments numériques")
    def excel_rsq(self, values):
        # RSQ(known_y's, known_x's) : carré du coefficient de corrélation de
        # Pearson. `values` = [known_ys, known_xs], chacun potentiellement une
        # liste imbriquée (plage sur une seule ligne/colonne, cf.
        # interprete_value) -- aplati ici en liste plate de floats.
        def flatten(v):
            if isinstance(v, list):
                out = []
                for item in v:
                    out.extend(flatten(item))
                return out
            return [v]

        if len(values) != 2:
            raise Exception("La fonction RSQ nécessite exactement deux arguments (known_y's, known_x's)")
        ys = [self.__to_float(v) for v in flatten(values[0])]
        xs = [self.__to_float(v) for v in flatten(values[1])]
        if len(ys) != len(xs) or len(ys) < 2:
            raise Exception(
                f"La fonction RSQ nécessite deux séries de même longueur (au moins 2 valeurs) : "
                f"{len(ys)} vs {len(xs)}"
            )
        n = len(xs)
        mean_x = sum(xs) / n
        mean_y = sum(ys) / n
        cov = sum((xs[i] - mean_x) * (ys[i] - mean_y) for i in range(n))
        var_x = sum((x - mean_x) ** 2 for x in xs)
        var_y = sum((y - mean_y) ** 2 for y in ys)
        if var_x == 0 or var_y == 0:
            raise Exception("La fonction RSQ nécessite des séries non constantes (variance nulle)")
        r = cov / ((var_x * var_y) ** 0.5)
        return r ** 2

    def excel_sumproduct(self, values):
        # SUMPRODUCT(tableau1, tableau2, ...) : somme des produits terme à
        # terme. `values` = une entrée par argument, chacune potentiellement
        # une liste imbriquée (plage, cf. interprete_value) -- aplatie ici en
        # liste plate de floats, comme excel_rsq.
        #
        # Excel exige des tableaux de mêmes DIMENSIONS ; on exige ici la même
        # LONGUEUR après aplatissement (une plage 1×N confrontée à une plage
        # N×1 passerait donc, là où Excel renverrait #VALEUR!) -- écart assumé,
        # aucune formule réelle n'utilise cette forme. En revanche, PAS de
        # diffusion d'un scalaire sur un tableau : Excel ne la fait pas hors
        # formule matricielle, et le compilateur SQL lève la même erreur sur la
        # même garde (cf. _compile_sumproduct) -- les deux moteurs doivent
        # échouer ensemble, jamais l'un calculer ce que l'autre refuse.
        def flatten(v):
            if isinstance(v, list):
                out = []
                for item in v:
                    out.extend(flatten(item))
                return out
            return [v]

        if len(values) == 0:
            raise Exception("La fonction SUMPRODUCT nécessite au moins un argument")
        series = [[self.__to_float(x) for x in flatten(v)] for v in values]
        if len(set(len(s) for s in series)) != 1:
            raise Exception(
                "La fonction SUMPRODUCT nécessite des tableaux de même longueur : "
                + " vs ".join(str(len(s)) for s in series)
            )
        total = 0.0
        for terms in zip(*series):
            product = 1.0
            for t in terms:
                product *= t
            total += product
        return total

    def excel_vlookup(self, lookup_value, table_array, col_index_num, range_lookup=True):
        def _normalize_for_lookup(val):
            if not isinstance(val, str):
                return val
            s = val
            # normalize typographic apostrophes to ASCII apostrophe
            s = s.replace('\u2019', "'").replace('\u2018', "'")
            # replace non-breaking spaces with regular spaces
            s = s.replace('\u00A0', ' ')
            # remove newlines/carriage returns
            s = s.replace('\r', ' ').replace('\n', ' ')
            # normalize semicolon-separated lists by trimming spaces around items
            parts = [p.strip() for p in s.split(';')]
            s = ';'.join(parts)
            # collapse multiple whitespace into single spaces and trim
            s = ' '.join(s.split()).strip()
            while s.endswith(' '):
                s = s[:-1]
            return s

        if not isinstance(table_array, list) or len(table_array) == 0:
            return None

        # First attempt: exact/original comparison (no normalization)
        for row in table_array:
            if len(row) < col_index_num:
                continue
            if self.excel_egual([row[0], lookup_value]):
                return row[col_index_num - 1]

        # Second attempt: fallback to normalized comparison
        lookup_norm = _normalize_for_lookup(lookup_value)
        for row in table_array:
            if len(row) < col_index_num:
                continue
            cell = row[0]
            cell_norm = _normalize_for_lookup(cell)
            if self.excel_egual([cell_norm, lookup_norm]):
                return row[col_index_num - 1]
        if "  " in lookup_value or " ;" in lookup_value or "; " in lookup_value:
            return self.excel_vlookup(lookup_value.replace("  "," ").replace(" ;",";").replace("; ",";"), table_array, col_index_num, range_lookup)
        # vérification des 20 premiers caractères si tout à échoué
        lookup_short = lookup_norm[:20]
        for row in table_array:
            if len(row) < col_index_num:
                continue
            cell = row[0]
            cell_norm = _normalize_for_lookup(cell)
            cell_short = cell_norm[:20] if isinstance(cell_norm, str) else cell_norm
            if self.excel_egual([cell_short, lookup_short]):
                return row[col_index_num - 1]
        raise ValueError("VLOOKUP : Valeur non trouvée \n value = "+str(lookup_value)+"\n table_array = "+str(table_array)+"\n col_index_num = "+str(col_index_num)+"\n range_lookup = "+str(range_lookup))
        return None
    def excel_hlookup(self, lookup_value, table_array, row_index_num, range_lookup=True):
        if not isinstance(table_array, list) or len(table_array) == 0:
            return None
        for col in range(len(table_array[0])):
            if len(table_array) < row_index_num:
                continue
            if (range_lookup and table_array[0][col] <= lookup_value) or (not range_lookup and table_array[0][col] == lookup_value):
                return table_array[row_index_num - 1][col]
        return None
    def excel_xlookup(self, lookup_value, lookup_array, return_array, if_not_found=None, match_mode=0, search_mode=1):
        if not isinstance(lookup_array, list) or not isinstance(return_array, list):
            return if_not_found
        if len(lookup_array) != len(return_array):
            return if_not_found
        if search_mode == 1:  # Recherche linéaire de haut en bas
            for i in range(len(lookup_array)):
                if (match_mode == 0 and lookup_array[i] == lookup_value) or (match_mode == -1 and lookup_array[i] >= lookup_value) or (match_mode == 1 and lookup_array[i] <= lookup_value):
                    return return_array[i]
    def excel_egual(self, values):
        prof = self.get_prof(values)
        if prof == 1 :
            if len(values) >= 2 :
                if values[0] in [None,""] and values[1] in [None,""] :
                    return True
                else :
                    if isinstance(values[0],str) :
                        try :
                            val1 = float(values[0].replace(',','.'))
                            strb = False
                        except :
                            val1 = values[0]
                            strb=True
                    else :
                        strb = False
                        val1 = values[0]
                    if isinstance(values[1],str) :
                        try :
                            val2 = float(values[1].replace(',','.'))
                            strb = False
                        except :
                            val2 = values[1]
                            strb=strb
                    else :
                        strb = False
                        val2 = values[1]
                    if strb :
                        return (str(val1).lower()) == (str(val2).lower())
                    else :
                        return val1 == val2
        raise Exception("La fonction = nécessite une profondeur de 1 et au moins deux arguments")
    def __calculated(self,dct):
        if isinstance (dct,dict) :
            if "arguments" in dct :
                for arg in dct["arguments"] :
                    if not(self.__calculated(arg)):
                        return False
                return True
            else :
                # Dict sans arguments peut être une référence simple stockée comme dict
                # Essayer de l'interpréter comme une valeur simple
                return not(self.interprete_value(dct) == None)
        else :
            return not(self.interprete_value(dct) == None)
    def __calculate(self, dct):
        if isinstance(dct, dict):
            # Si le dict n'a pas de "function", c'est peut-être une référence simple stockée comme dict
            if "function" not in dct:
                val = self.interprete_value(dct)
                return val
            
            if dct.get("function") in ["SUM", "+"]:
                return self.excel_summ([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["CONCAT","&"]:
                return self.excel_concat([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["DIFF", "-"]:
                return self.excel_diff([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["MULT", "*"]:
                return self.excel_mult([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["=","=="]:
                args = [self.__calculate(x) for x in dct["arguments"]]
                return self.excel_egual(args)
            elif dct["function"] in ["<"]:
                args = [self.__calculate(x) for x in dct["arguments"]]
                return self.excel_sless(args)
            elif dct["function"] in [">"]:
                args = [self.__calculate(x) for x in dct["arguments"]]
                return self.excel_smore(args)
            elif dct["function"] in ["<="]:
                args = [self.__calculate(x) for x in dct["arguments"]]
                return self.excel_less(args)
            elif dct["function"] in [">="]:
                args = [self.__calculate(x) for x in dct["arguments"]]
                return self.excel_more(args)
            elif dct["function"] in ["DIV", "/"]:
                return self.excel_div([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["MEAN", "AVERAGE"]:
                return self.excel_mean([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["AND"]:
                return self.excel_and([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["OR"]:
                return self.excel_or([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["NOT"]:
                return self.excel_not([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["IF"]:
                return self.excel_if(dct["arguments"])
            elif dct["function"] in ["INT"]:
                return self.excel_int([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["NEG"]:
                return self.excel_neg([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["MAX"]:
                return self.excel_max([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["MIN"]:
                return self.excel_min([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["VLOOKUP"]:
                if len(dct["arguments"]) >= 3:
                    lookup_value = self.__calculate(dct["arguments"][0])
                    table_array = self.__calculate(dct["arguments"][1])
                    col_index_num = int(self.__calculate(dct["arguments"][2]))
                    range_lookup = bool(self.__calculate(dct["arguments"][3])) if len(dct["arguments"]) > 3 else True
                    return self.excel_vlookup(lookup_value, table_array, col_index_num, range_lookup)
                else:
                    raise Exception("Arguments insuffisants pour VLOOKUP : " + str(dct["arguments"]))
            elif dct["function"] in ["HLOOKUP"]:
                if len(dct["arguments"]) >= 3:
                    lookup_value = self.__calculate(dct["arguments"][0])
                    table_array = self.__calculate(dct["arguments"][1])
                    row_index_num = int(self.__calculate(dct["arguments"][2]))
                    range_lookup = bool(self.__calculate(dct["arguments"][3])) if len(dct["arguments"]) > 3 else True
                    return self.excel_hlookup(lookup_value, table_array, row_index_num, range_lookup)
                else:
                    raise Exception("Arguments insuffisants pour HLOOKUP : " + str(dct["arguments"]))
            elif dct["function"] in ["ABS"]:
                return self.excel_abs([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["SQRT"]:
                return self.excel_sqrt([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["POWER"]:
                return self.excel_power([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["RSQ"]:
                return self.excel_rsq([self.__calculate(x) for x in dct["arguments"]])
            elif dct["function"] in ["SUMPRODUCT"]:
                return self.excel_sumproduct([self.__calculate(x) for x in dct["arguments"]])
            else:
                raise Exception("Fonction " + str(dct["function"]) + " à implémenter")
        else:
            val = self.interprete_value(dct)
            return val
    def __displayElements(self,dct):
        if isinstance (dct,dict) :
            if "arguments" in dct :
                txt=""
                for arg in dct["arguments"] :
                    txt+=self.__displayElements(arg)+"\n"
                return txt
            else :
                # Dict sans arguments peut être une référence simple ou valeur
                return str(dct)+" : "+str(self.interprete_value(dct))
        else :
            return str(dct)+" : "+str(self.interprete_value(dct))
    
    def __get_missing_dependencies(self, dct):
        """Identifie les dépendances RÉELLEMENT manquantes pour un calcul"""
        missing = []
        if isinstance(dct, dict):
            if "arguments" in dct:
                for arg in dct["arguments"]:
                    missing.extend(self.__get_missing_dependencies(arg))
        else:
            # Vérifier si c'est une référence Excel
            val_str = str(dct)
            if '!' in val_str:  # C'est une référence de cellule
                # Ne l'ajouter que si elle n'existe PAS déjà dans les valeurs calculées
                if val_str not in self.calculations_values:
                    val = self.interprete_value(dct)
                    if val is None:
                        missing.append(val_str)
            else:
                # Valeur littérale, vérifier quand même
                val = self.interprete_value(dct)
                if val is None:
                    missing.append(val_str)
        return list(set(missing))  # Supprimer les doublons
    
    def calculate(self,max_iter=1000):
        #Vérifie que tout les éléments nécessaires ont déja été calculés
        to_calculate = True
        itera = 0
        failed_attempts = {}  # Pour tracker les tentatives échouées
        
        while to_calculate and itera < max_iter :
            to_calculate = False
            for x in self.calculations :
                if not(x in self.calculations_values) :
                    try:
                        if self.__calculated(self.calculations[x]) :
                            self.calculations_values[x] = self.__calculate(self.calculations[x])
                        else:
                            to_calculate = True
                            # Enregistrer les dépendances manquantes
                            if x not in failed_attempts:
                                missing_deps = self.__get_missing_dependencies(self.calculations[x])
                                failed_attempts[x] = {
                                    'missing_dependencies': missing_deps,
                                    'last_attempt': itera
                                }
                    except Exception as e:
                        # Erreur de calcul
                        failed_attempts[x] = {
                            'error': str(e),
                            'formula': str(self.calculations[x])[:200]
                        }
            itera += 1
        
        # Identifier les éléments non calculés avec détails
        not_calculated = []
        for x in self.calculations:
            if x not in self.calculations_values:
                reason_info = {
                    'element': x,
                    'reason': 'unknown'
                }
                
                if x in failed_attempts:
                    if 'error' in failed_attempts[x]:
                        reason_info['reason'] = 'calculation_error'
                        reason_info['error'] = failed_attempts[x]['error']
                        reason_info['formula'] = failed_attempts[x].get('formula', '')
                    elif 'missing_dependencies' in failed_attempts[x]:
                        # Recalculer les dépendances manquantes MAINTENANT pour filtrer celles qui ont été calculées
                        current_missing = self.__get_missing_dependencies(self.calculations[x])
                        
                        if current_missing:
                            reason_info['reason'] = 'missing_dependencies'
                            reason_info['missing_dependencies'] = current_missing
                        else:
                            # Si plus de dépendances manquantes, c'est une dépendance circulaire
                            reason_info['reason'] = 'circular_dependency'
                    
                    if itera >= max_iter and 'missing_dependencies' in failed_attempts[x]:
                        # Vérifier si c'est vraiment circulaire ou juste des données manquantes
                        current_missing = self.__get_missing_dependencies(self.calculations[x])
                        if current_missing:
                            reason_info['reason'] = 'missing_dependencies'
                            reason_info['missing_dependencies'] = current_missing
                        else:
                            reason_info['reason'] = 'max_iterations_reached'
                
                not_calculated.append(reason_info)
        
        return {
            'calculated_values': self.calculations_values,
            'not_calculated': not_calculated
        }
        

