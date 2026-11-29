from typing import TYPE_CHECKING
from . import BDD_schema_cache as schema_cache
if TYPE_CHECKING:
    from .BDD import database

class BDDGet:
    def __init__(self, table: 'database'):
        self.table = table
    def get_columns(self)->list:
        cached = schema_cache.get_columns(self.table.table_scheme, self.table.table_name)
        if cached is not None:
            return cached
        try:
            columns = [row[0] for row in self.table.executeall("""
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_name = %s AND table_schema = %s
                """, [self.table.table_name, self.table.table_scheme])]
        except Exception as e:
            print(f"Erreur lors de la récupération des colonnes pour {self.table.table_name}: {e}")
            return []
        schema_cache.set_columns(self.table.table_scheme, self.table.table_name, columns)
        return columns
    def get_column_type(self, column_name: str) -> str:
        return self.get_column_types().get(column_name, 'TEXT')
    def get_column_types(self) -> dict:
        cached = schema_cache.get_column_types(self.table.table_scheme, self.table.table_name)
        if cached is not None:
            return cached
        try:
            rows = self.table.executeall("""
                SELECT column_name, data_type
                FROM information_schema.columns
                WHERE table_name = %s AND table_schema = %s
            """, [self.table.table_name, self.table.table_scheme])
            column_types = {row[0]: row[1].upper() for row in rows}
        except Exception:
            return {}
        schema_cache.set_column_types(self.table.table_scheme, self.table.table_name, column_types)
        return column_types
    def get_list(self,columns:list)->list :
        if self.table.check().exist() :
            cols = ",".join(columns) if columns else "*"
            return [
                dict(zip(columns, row))
                for row in self.table.executeall(f"SELECT {cols} FROM {self.table.table_scheme}.{self.table.table_name};")
            ]
        else :
            return []
    def get_id_where(self,Lwhere,supp_col=[],cond_concat="AND") :

        if len(Lwhere) == 0 :
            if self.table.check().exist() :
                if supp_col == [] :
                    return [row[0] for row in self.table.executeall(f"SELECT id FROM {self.table.table_scheme}.{self.table.table_name}", [])]
                else :
                    elem = self.table.executeall(f"SELECT id,{','.join(supp_col)} FROM {self.table.table_scheme}.{self.table.table_name}", [])
                    return [row[0] for row in elem],[ [row[i] for row in elem] for i in range(1,len(supp_col)+1)]
            else :
                if supp_col == [] :
                    return []
                else :
                    return [],[]
        conditions = ""
        params=[]
        def _convert_numeric(val, attr_name=None):
            # Force conversion to int or float. On failure raise ValueError.
            if isinstance(val, (int, float)):
                return val
            if isinstance(val, str):
                s = val.strip()
                if s == "":
                    raise ValueError(f"Conversion numérique impossible: chaîne vide pour '{attr_name}'")
                # try int
                try:
                    return int(s)
                except Exception:
                    try:
                        # Accept comma as decimal separator
                        return float(s.replace(',','.'))
                    except Exception:
                        raise ValueError(f"Conversion numérique impossible pour la valeur '{val}' de l'attribut '{attr_name}'")
            elif isinstance(val, (list, tuple)):
                converted = []
                for v in val:
                    converted.append(_convert_numeric(v, attr_name))
                return tuple(converted) if isinstance(val, tuple) else converted
            else:
                raise ValueError(f"Type non convertible en numérique: {type(val)} pour l'attribut '{attr_name}'")

        for element in Lwhere :
            # Accept both lists and tuples as condition elements, or dicts with keys
            if isinstance(element, (list, tuple)) and len(element) == 3:
                attribute_name, condition, value = element
            elif isinstance(element, dict) and all(key in element for key in ["name", "comparison", "value"]):
                attribute_name, condition, value = element["name"], element["comparison"], element["value"]
            else:
                raise ValueError(f"Chaque élément de Lwhere doit être une liste/tuple de 3 éléments ou un dictionnaire avec les clés 'name', 'comparison' et 'value'. Élément invalide : {element}")
            # Keep unaccentILIKE comparisons as strings
            if not(len(attribute_name)==0) and (not value in ["",None]) and condition=="unaccentILIKE":
                conditions +=f"unaccent({attribute_name}) ILIKE unaccent(%s) {cond_concat} "
                params.append(value)
            elif not(len(attribute_name)==0) and not value in ["",None] :
                # Only force numeric conversion for relational numeric operators
                op_clean = condition.strip().upper()
                if op_clean in (">", ">=", "<", "<="):
                    # will raise ValueError if conversion fails
                    value = _convert_numeric(value, attribute_name)
                # for other operators (IN, LIKE, =, etc.) keep the original value
                conditions +=f"{attribute_name} {condition} %s {cond_concat} "
                params.append(value)
            elif not(len(attribute_name)==0) and value in ["",None] :
                conditions +=f"{attribute_name} {condition} NULL {cond_concat} "
        if conditions.endswith(f" {cond_concat} ") :
            conditions = conditions[:-len(f" {cond_concat} ")]
        # Si après filtrage, aucune condition valide n'a été construite
        if not conditions:
            if self.table.check().exist() :
                if supp_col == [] :
                    return [row[0] for row in self.table.executeall(f"SELECT id FROM {self.table.table_scheme}.{self.table.table_name}", [])]
                else :
                    elem = self.table.executeall(f"SELECT id,{','.join(supp_col)} FROM {self.table.table_scheme}.{self.table.table_name}", [])
                    return [row[0] for row in elem],[ [row[i] for row in elem] for i in range(1,len(supp_col)+1)]
            else :
                if supp_col == [] :
                    return []
                else :
                    return [],[]
        if self.table.check().exist() :
            if supp_col == [] :
                return [row[0] for row in self.table.executeall(f"SELECT id FROM {self.table.table_scheme}.{self.table.table_name} WHERE {conditions}", params)]
            else :
                elem = self.table.executeall(f"SELECT id,{','.join(supp_col)} FROM {self.table.table_scheme}.{self.table.table_name} WHERE {conditions}", params)
                return [row[0] for row in elem],[[row[i] for row in elem] for i in range(1,len(supp_col)+1)]
        else :
            if supp_col == [] :
                return []
            else :
                return [],[]
    def get_rows_from_attr(self,attr_name:str,attr_value)->list:
        if isinstance(attr_value,list) :
            return self.get_rows_where([[attr_name,"IN",tuple(attr_value)]])
        return self.get_rows_where([[attr_name,"=",attr_value]])
    def get_rows_where(self,Lwhere, cond_concat="AND"):
        if len(Lwhere) == 0 :
            if self.table.check().exist() :
                columns = self.get_columns()
                return [
                    dict(zip(columns, row))
                    for row in self.table.executeall(f"SELECT * FROM {self.table.table_scheme}.{self.table.table_name}", [])
                ]
            else :
                return []
        conditions = ""
        params=[]
        for [attribute_name,condition,value] in Lwhere :
            if not(len(attribute_name)==0) and not value in ["",None] :
                conditions +=f"{attribute_name} {condition} %s {cond_concat} "
                params.append(value)
            elif not(len(attribute_name)==0) and value in ["",None] :
                conditions +=f"{attribute_name} {condition} NULL {cond_concat} "
        if conditions.endswith(f" {cond_concat} ") :
            conditions = conditions[:-len(f" {cond_concat} ")]
        
        # Si après filtrage, aucune condition valide n'a été construite
        if not conditions:
            return self.get_all_rows()
        if self.table.check().exist() :
            columns = self.get_columns()
            return [
                dict(zip(columns, row))
                for row in self.table.executeall(f"SELECT * FROM {self.table.table_scheme}.{self.table.table_name} WHERE {conditions}", params)
            ]
        else :
            return []
    def get_all_rows(self)->list:
        if self.table.check().exist() :
            columns = self.get_columns()
            return [
                dict(zip(columns, row))
                for row in self.table.executeall(f"SELECT * FROM {self.table.table_scheme}.{self.table.table_name};")
            ]
        else :
            return []
    def get_bbox(self,column,Lwhere) :
        if self.table.check().exist() :
            if len(Lwhere) == 0 :
                return self.table.executeone(f"SELECT MIN({column}) AS min_{column}, PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY {column}) AS q1, PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY {column}) AS mediane, PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY {column}) AS q3, MAX({column}) AS max_{column} FROM {self.table.table_scheme}.{self.table.table_name}", [])
            else :
                conditions = ""
                params=[]
                for [attribute_name,condition,value] in Lwhere :
                    if not(len(attribute_name)==0) and not value in ["",None] :
                        conditions +=f"{attribute_name} {condition} %s AND "
                        params.append(value)
                    elif not(len(attribute_name)==0) and value in ["",None] :
                        conditions +=f"{attribute_name} {condition} NULL AND "
                if conditions.endswith(" AND ") :
                    conditions = conditions[:-5]
                return self.table.executeone(f"SELECT MIN({column}) AS min_{column}, PERCENTILE_CONT(0.25) WITHIN GROUP (ORDER BY {column}) AS q1, PERCENTILE_CONT(0.50) WITHIN GROUP (ORDER BY {column}) AS mediane, PERCENTILE_CONT(0.75) WITHIN GROUP (ORDER BY {column}) AS q3, MAX({column}) AS max_{column} FROM {self.table.table_scheme}.{self.table.table_name} WHERE {conditions}", params)
        else :
            raise Exception("La table n'existe pas")
    
    