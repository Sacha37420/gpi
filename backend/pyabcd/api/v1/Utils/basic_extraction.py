from logging import exception

from ..Database.BDD import database
from ..Utils.Text import simplify
from ..Utils.identifiants import L_identifiants
from ..Excel.ExcelCalculator import ExcelCalculator
import copy
import json
Input_sheet_name=["sheet_Inputs!","sheet_Input!","sheet_inputs!","sheet_input!"]
Default_sheet_name=["sheet_Defaults!","sheet_Default!","sheet_defaults!","sheet_default!",
                    "sheet_Validations!","sheet_Validation!","sheet_validations!","sheet_validation!"]
class api_key:
    def __init__(self,key:str):
        self.key = key
        self.access_key_record = "apikeyrecords"
        self.access_key = "access_key"

    def __cleanrecords(self):
        DB_rec = database(self.access_key_record)
        #Supprime les enregistrements ayant plus d'1h
        DB_rec.delete_rows_where([{"name": "created_at", "comparison": "<", "value": "NOW() - INTERVAL '1 hour'"}])
        rows = DB_rec.get_all_rows()
        if len(rows) > 1000 :
            return False
        return True
    def __autorizeip(self,ip_adress):
        DB_rec = database(self.access_key_record)
        #Supprime les enregistrements ayant plus d'1h
        records = DB_rec.get().get_rows_where([{"name": "ip_adress", "comparison": "=", "value": f"{ip_adress}"}])
        if len(records) > 10 :
            return False
        return True
    def __autorizekey(self):
        DB_key = database(self.access_key)
        DB_key.delete_rows_where([{"name": "expiration_date", "comparison": "<", "value": "NOW()"}])
        response_id,response_exp = DB_key.get().get_id_where([{"name": "access_key", "comparison": "=", "value": f"{self.key}"}],return_col=["group_id","id_site","id_batiment","id_section"])
        return response_exp[0][0],[[response_exp[1][i],response_exp[2][i],response_exp[3][i]] for i in range(len(response_exp[0]))]
    def autorize(self,ip_adress:str):
        if self.__cleanrecords() and self.__autorizeip(ip_adress) :
            return self.__autorizekey()

    


# MOTEUR ARCHIVÉ (2026-08-04) : depuis la bascule vers le compilateur SQL
# (backend/pyabcd/api/v1/Excel/sql_compiler/, cf. PHASE2_REPORT.md/
# PHASE3_REPORT.md), cette classe n'est plus le chemin de calcul principal
# appelé par calculateForce. Conservée pour le repli automatique en cas
# d'erreur SQL (cf. engine_switch.py) — ne pas supprimer.
class Calculation:
    def __init__(self):
        self.inputs={}
        self.datas={}
        self.indicators={}
        self.data_dict = {}
        self.indicator_dict = {}
        self.indicator_mapping = {}
        self.input_mapping = {}
    def init_calculation(self,kind_id:int):
        self.__get_metas(kind_id)
        self.__load_values()
    def calculate(self,inputsval:dict[str,any]):
        input_dict = self.__load_inputs(inputsval)
        return self.__calculate(input_dict)
    def __get_metas(self,kind_id:int):
        DB_inputs = database("inputs")
        self.inputs = DB_inputs.get_rows_from_attr("kind_id", kind_id)
        DB_datas = database("datas")
        self.datas = DB_datas.get_rows_from_attr("kind_id", kind_id)
        DB_indicators = database("indicators")
        self.indicators = DB_indicators.get_rows_from_attr("kind_id", kind_id)
    def __load_inputs(self,inputsval:dict[str,any]):
        input_dict = {}
        self.input_mapping = {}
        for inp in self.inputs:
            excel_name = inp.get("excel_simple_name")
            input_name = inp.get("name")
            if excel_name and input_name:
                simplified_name = simplify(input_name)
                self.input_mapping[excel_name] = simplified_name
                if simplified_name in inputsval:
                    value = inputsval[simplified_name]
                    input_dict[excel_name] = value
        return input_dict
    def __load_values(self):
        self.data_dict = {}
        self.indicator_dict = {}
        self.indicator_mapping = {}
        for data in self.datas:
            excel_name = data.get("excel_simple_name")
            calculation = data.get("calculation")
            if excel_name and calculation:
                # Désérialiser le JSON si c'est une string
                if isinstance(calculation, str):
                    try:
                        calculation = json.loads(calculation)
                    except json.JSONDecodeError:
                        # Si ce n'est pas du JSON valide, garder tel quel
                        pass
                self.data_dict[excel_name] = calculation
        for indicator in self.indicators:
            excel_name = indicator.get("excel_simple_name")
            calculation = indicator.get("calculation")
            if excel_name and calculation:
                self.indicator_mapping[excel_name] = indicator.get("name")
                # Désérialiser le JSON si c'est une string
                if isinstance(calculation, str):
                    try:
                        calculation = json.loads(calculation)
                    except json.JSONDecodeError:
                        # Si ce n'est pas du JSON valide, garder tel quel
                        pass
                self.indicator_dict[excel_name] = calculation
        return True
    def __calculate(self,input_dict:dict[str,any]):
        data_dict2=copy.deepcopy({**self.data_dict,**self.indicator_dict})
        calculator = ExcelCalculator(input_dict, data_dict2)
        calc_result = calculator.calculate()
        if len(calc_result.get('not_calculated', []))>0 :
            raise Exception(f"Calculation error, the following items could not be calculated : {calc_result['not_calculated']}")
        final_result={}
        default_result={}
        for key in calc_result.get('calculated_values', {}) :
            if key in self.indicator_mapping :
                final_result[simplify(self.indicator_mapping[key])] = calc_result['calculated_values'][key]
            else :
                flag = False
                # `key` doit réellement appartenir à une feuille Default/Validation
                # (préfixe exact) avant toute substitution — sinon une clé d'input
                # brut (préremplie par ExcelCalculator.__init__, cf. bug identifié
                # le 2026-08-04 lors des tests du chemin multi-kind calculateForce(-1,...))
                # matche trivialement ci-dessous (.replace() no-op sur un préfixe
                # absent) et écrase à tort la valeur "default" d'un autre kind
                # partageant la même colonne de la table {groupe}default.
                for def_sheet_name in Default_sheet_name :
                    if not key.startswith(def_sheet_name) :
                        continue
                    suffix = key[len(def_sheet_name):]
                    for inp_sheet_name in Input_sheet_name :
                        candidate = inp_sheet_name + suffix
                        if candidate in self.input_mapping :
                            default_result[simplify(self.input_mapping[candidate])] = calc_result['calculated_values'][key]
                            flag = True
                            break
                    if flag :
                        break
        return default_result, final_result
class Groups:
    def __init__(self, id:int):
        self.id = id
        self.tablePrefix = self.get_group_prefix()
    def autorize(self,user_email:str):
        DB_group = database("usergroup")
        all_groups = DB_group.get_rows_from_attr("id", self.id)
        if not all_groups or "emails" not in all_groups[0]:
            return False
        return user_email in all_groups[0]["emails"].split(';')
    def get_group_prefix(self):
        DB_group = database("usergroup")
        group = DB_group.get_rows_from_attr("id", self.id)
        if not group or "tablename" not in group[0]:
            return {"reponse":None,"Erreurs" : "Group not found", "Exceptions":None}
        group_basename = group[0]["tablename"]
        return group_basename
    def get_bats_id(self,offset:int,limit:int, mainFilter:list[dict[str,str|list[str]]], subFilter:list[dict[str,str|float|None]], supp_where:list[dict[str,str|int|list[int]]]=[],with_pot:bool=False,pot_only:bool=False):
        # Récupération de la liste des id de bâtiments associés au groupe et au kind
        #self.tablePrefix
        pot_filters = {}
        for filtre in mainFilter:
            name = simplify(filtre.get('filter_name'))
            if name in [simplify(x) for x in L_identifiants]:
                values = filtre.get('filter_value', [])
                if values and len(values) > 0 and str(values[0]).endswith('_POT'):
                    pot_filters[name] = str(values[0])
        conditions = []
        is_pot = len(pot_filters) > 0
        if is_pot :
            for x in L_identifiants:
                for filter in mainFilter :
                    if simplify(filter.get('filter_name')) == simplify(x) :
                        is_pot = simplify(x) in pot_filters
                    if not is_pot :
                        break
        simplified_identifiants = [simplify(x) for x in L_identifiants]
        if len(pot_filters) > 0 and is_pot:
            # Tous les filtres sur identifiants sont passés :
            # - valeur terminant par _POT → ILIKE '%' + value (recherche en suffixe)
            # - sinon → traitement normal (search/rem)
            # Les filtres non-identifiants sont ignorés
            for filtre in mainFilter:
                name = simplify(filtre.get('filter_name'))
                if name not in simplified_identifiants:
                    continue
                values = filtre.get('filter_value', [])
                ftype = filtre.get('filter_type')
                if not values:
                    continue
                if str(values[0]).endswith('_POT'):
                    conditions.append({
                        'name': name,
                        'comparison': 'ILIKE',
                        'value': "%" + str(values[0])
                    })
                elif ftype == 'exact':
                    conditions.append({
                        'name': name,
                        'comparison': '=',
                        'value': str(values[0])
                    })
                elif ftype == 'search':
                    conditions.append({
                        'name': name,
                        'comparison': 'ILIKE',
                        'value': "%" + str(values[0]).replace("'", "''") + "%"
                    })
                elif ftype == 'rem':
                    for value in values:
                        conditions.append({
                            'name': name,
                            'comparison': '!=',
                            'value': str(value)
                        })
            is_pot = True
        else:
            for filtre in mainFilter:
                name = simplify(filtre.get('filter_name'))
                values = filtre.get('filter_value', [])
                ftype = filtre.get('filter_type')
                if ftype == 'search' and values:
                    # Pour LIKE, on utilise une condition spéciale
                    conditions.append({
                        'name': name,
                        'comparison': 'ILIKE',
                        'value': "%" + str(values[0]).replace("'", "''") + "%"
                    })
                elif ftype == 'exact' and values:
                    # Égalité stricte : indispensable pour les opérations destructrices,
                    # où un ILIKE '%valeur%' sur "S1" attraperait aussi "S10".
                    conditions.append({
                        'name': name,
                        'comparison': '=',
                        'value': str(values[0])
                    })
                elif ftype == 'rem' and values:
                    # Pour chaque valeur à exclure
                    for value in values:
                        conditions.append({
                            'name': name,
                            'comparison': '!=',
                            'value': str(value)
                        })
            for filtre in subFilter:
                name = simplify(filtre.get('filter_name'))
                min_value = filtre.get('min')
                max_value = filtre.get('max')
                
                # Fonction pour convertir en float avec gestion des virgules
                def parse_float(value):
                    if value is None:
                        return None
                    try:
                        # Si c'est déjà un nombre, le retourner
                        if isinstance(value, (int, float)):
                            return float(value)
                        # Si c'est une chaîne, traiter les virgules
                        if isinstance(value, str):
                            # Remplacer la virgule par un point pour la conversion
                            value_normalized = value.replace(',', '.')
                            return float(value_normalized)
                        return float(value)
                    except (ValueError, TypeError):
                        return None
                
                # Conversion en float avec validation et gestion des virgules
                min_value = parse_float(min_value)
                max_value = parse_float(max_value)
                    
                    
                if min_value is not None:
                    conditions.append({
                        'name': name,
                        'comparison': '>=',
                        'value': min_value
                    })
                
                if max_value is not None:
                    conditions.append({
                        'name': name,
                        'comparison': '<=',
                        'value': max_value
                    })
        #Séparer les conditions portant sur des inputs et les conditions portant sur des indicators
        DB_inp, DB_ind = database(f"{self.tablePrefix}inputs"), database(f"{self.tablePrefix}indicators")
        col_inp, col_ind = DB_inp.get().get_columns(), DB_ind.get().get_columns()
        conditions_inp, conditions_ind = [], []
        for condition in (conditions+supp_where):
            if condition['name'] in col_ind:
                conditions_ind.append(condition)
            elif condition['name'] in col_inp:
                conditions_inp.append(condition)
        ids_inp,supp_columns = DB_inp.get().get_id_where(conditions_inp,supp_col=[simplify(x) for x in L_identifiants])
        if len(conditions_ind)>0 :
            ids_ind = DB_ind.get().get_id_where(conditions_ind)
            n = len(ids_inp)
            for i in range(n) :
                if not(ids_inp[n-1-i] in ids_ind) :
                    del ids_inp[n-1-i]
                    for _i_ in range(len(supp_columns)) :
                        del supp_columns[_i_][n-1-i]
        #Suppression des potentiels
        if not(is_pot) :
            n = len(ids_inp)
            for i in range(n) :
                flag = True
                for _i_ in range(len(supp_columns)) :
                    flag = flag and str(supp_columns[_i_][n-1-i]).endswith("_POT")
                if flag :
                    del ids_inp[n-1-i]
                    for _i_ in range(len(supp_columns)) :
                        del supp_columns[_i_][n-1-i]
        #Récupération des ids des potentiels correspondants aux ids filtrés
        if not(is_pot) and (with_pot or pot_only) :
            pots_supp_ids = []
            for row_idx in range(len(ids_inp)) :
                pot_condition = []
                for j in range(len(L_identifiants)) :
                    pot_condition.append({"name":simplified_identifiants[j],"comparison":"=","value":str(supp_columns[j][row_idx])+"_POT"})
                pot_ids_inp = DB_inp.get().get_id_where(pot_condition)
                for id in pot_ids_inp :
                    if not id in pots_supp_ids :
                        pots_supp_ids.append(id)
            if pot_only :
                # Ne retourner que les potentiels, sans les bâtiments réels filtrés
                if limit == -1 :
                    return pots_supp_ids[offset:]
                return pots_supp_ids[offset:min(offset+limit,len(pots_supp_ids))]
            for id in pots_supp_ids :
                if not id in ids_inp :
                    ids_inp.append(id)
        if limit == -1 :
            return ids_inp[offset:]
        return ids_inp[offset:min(offset+limit,len(ids_inp))]
    def get_kinds(self):
        DB_group = database("usergroup")
        group_rows = DB_group.get_rows_from_attr('id', self.id)
        if group_rows:
            calc_field = group_rows[0].get('calculation', '') or ''
            if calc_field:
                try:
                    parsed = json.loads(calc_field)
                    if isinstance(parsed, list) and parsed:
                        # garantir des entiers
                        group_kinds = [int(x) for x in parsed]
                except Exception:
                    group_kinds = []
            else:
                group_kinds = []
        else:
            return []
        if group_kinds == []:
            with database("kind") as DB_kind:
                kinds = DB_kind.get_all_rows()
                group_kinds = [kind.get('id') for kind in kinds]
        return group_kinds 
    def calculate_bats(self,kind_ids:list[int],bats_ids:list[int],write:bool = True):
        error_count,success_count = 0,0
        calculator_wrapper = Calculation()
        results = {"inputs":[],"default":[],"indicators":[]}
        results["inputs"]=self.get_values(bats_ids,params,False)
        for kind in kind_ids :
            try :
                calculator_wrapper.init_calculation(kind)
                params = [simplify(inp.get("name")) for inp in calculator_wrapper.inputs]
                inputs_values = self.get_values(bats_ids=bats_ids,param_names = params,prioritize_indicators=False)
                for i in range(len(bats_ids)) :
                    try :
                        inputs = {}
                        for j in range(len(params)) :
                            inputs[params[j]] = inputs_values[i][j]
                        dafaults,indicators = calculator_wrapper.calculate(inputs)
                        results["default"].append(dafaults)
                        results["indicators"].append(indicators)
                        success_count+=1
                    except :
                        error_count+=1
                        continue
            except :
                error_count+=len(bats_ids)
        if write :
            DB_indicators = database(f"{self.tablePrefix}indicators")
            DB_indicators.set().update_multiple_rows(rows_ids = bats_ids, updates = results["indicators"])
            DB_defaults = database(f"{self.tablePrefix}default")
            DB_defaults.set().update_multiple_rows(rows_ids=bats_ids, updates=results["default"])
        return success_count/(error_count+success_count) if (error_count+success_count)>0 else 1
    def get_values(self, bats_ids:list[int], param_names:list[str], prioritize_indicators:bool=False):
        def get_value_from_table_response(id,params,List_to_affect,table_response,autorized_id=False):
            for i in range(len(table_response)):
                if table_response[i]["id"] == id :
                    for j in range(len(params)) :
                        param_name=params[j]
                        if List_to_affect[j] == None :
                            for table_param_name in table_response[i]:
                                if simplify(param_name)==simplify(table_param_name) and (autorized_id or not(simplify(param_name) in simplified_lids)) :
                                    List_to_affect[j] = table_response[i][table_param_name]
        simplified_lids = [simplify(x) for x in L_identifiants]
        DB_inputs = database(f"{self.tablePrefix}inputs")
        DB_indicators = database(f"{self.tablePrefix}indicators")
        DB_defaults = database(f"{self.tablePrefix}default")
        missing_tables = []
        if DB_inputs.check().exist() :
            batiments_raws = DB_inputs.get_rows_from_attr("id", bats_ids)
        else :
            missing_tables.append(f"{self.tablePrefix}inputs")
        if DB_indicators.check().exist() :
            indicators_raws = DB_indicators.get_rows_from_attr("id", bats_ids)
        else :
            missing_tables.append(f"{self.tablePrefix}indicators")
        if DB_defaults.check().exist() :
            defaults_raws = DB_defaults.get_rows_from_attr("id", bats_ids)
        else :
            missing_tables.append(f"{self.tablePrefix}default")
        response = [[None for x in param_names] for id in bats_ids]
        if prioritize_indicators :
            for i in range(len(bats_ids)) :
                if not f"{self.tablePrefix}inputs" in missing_tables :
                    get_value_from_table_response(id=bats_ids[i],params=param_names,List_to_affect=response[i],table_response=batiments_raws,autorized_id=True)
                if not f"{self.tablePrefix}default" in missing_tables :
                    get_value_from_table_response(id=bats_ids[i],params=param_names,List_to_affect=response[i],table_response=defaults_raws,autorized_id=False)
                if not f"{self.tablePrefix}indicators" in missing_tables :
                    get_value_from_table_response(id=bats_ids[i],params=param_names,List_to_affect=response[i],table_response=indicators_raws,autorized_id=False)
        else :
            for i in range(len(bats_ids)) :
                if not f"{self.tablePrefix}indicators" in missing_tables :
                    get_value_from_table_response(id=bats_ids[i],params=param_names,List_to_affect=response[i],table_response=indicators_raws,autorized_id=False)
                if not f"{self.tablePrefix}default" in missing_tables :
                    get_value_from_table_response(id=bats_ids[i],params=param_names,List_to_affect=response[i],table_response=defaults_raws,autorized_id=False)
                if not f"{self.tablePrefix}inputs" in missing_tables :
                    get_value_from_table_response(id=bats_ids[i],params=param_names,List_to_affect=response[i],table_response=batiments_raws,autorized_id=True)
        return {"reponse":response,"Erreurs" : None, "Exceptions":{"missing_tables":missing_tables}}
class SubGroup:
    def __init__(self,key):
        self.group_id = -1
        self.bats = []
        self.potentials = []
        self.tablePrefix = ""
        self.key = key
        self.group = Groups(self.group_id)
    def autorize(self,user_email:str|None,key:str|None,ip_adress:str):
        if key is not None and key != "" :
            test = api_key(key)
            self.group_id,bats =  test.autorize(ip_adress)
            self.tablePrefix = self.get_group_prefix()
            self.bats = self.__extract_bats_ids(bats)
            self.potentials = self.__extract_bats_ids([[x+"_POT" for x in bat] for bat in bats])
        if user_email is not None :
            self.group_id,bats =  self.group.autorize(user_email)
            self.tablePrefix = self.get_group_prefix()
        return False
    def __extract_bats_ids(self,bats:list[list[str]]):
        DB_inputs = database(f"{self.tablePrefix}inputs")
        bat_ids, other_ids = DB_inputs.get_id_where([{"name": simplify(L_identifiants[0]), "comparison": "=", "value": x[0]} for x in bats], supp_col = [simplify(x) for x in L_identifiants],cond_concat="OR")
        n = len(bat_ids)
        out_bats = []
        for i in range(n):
            for k in range(len(bats)):
                if all(str(other_ids[j][i]) == str(bats[k][j]) for j in range(len(bats))) :
                    if not(bat_ids[i] in self.bats) :
                        out_bats.append(bat_ids[i])
        return out_bats
    def get_group_prefix(self):
        return self.group.get_group_prefix()
    def get_values(self,bats_ids:list[int], param_names:list[str], prioritize_indicators:bool=False):
        return self.group.get_values(bats_ids=[x for x in bats_ids if x in self.bats], param_names=param_names, prioritize_indicators=prioritize_indicators)
    def calculate(self,kind_ids:list[int],bats_ids:list[int],write:bool = True):
        return self.group.calculate_bats(kind_ids=kind_ids,bats_ids=[x for x in bats_ids if x in self.bats],write=write)
    def get_kinds(self):
        return self.group.get_kinds()
    def get_bats_id(self,offset:int,limit:int, mainFilter:list[dict[str,str|list[str]]], subFilter:list[dict[str,str|float|None]]):
        return self.group.get_bats_id(offset=offset,limit=limit,mainFilter=mainFilter,subFilter=subFilter, supp_where = [{"name":"id batiment","comparison":"IN","value":self.bats}])
