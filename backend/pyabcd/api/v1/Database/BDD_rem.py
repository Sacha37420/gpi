from typing import TYPE_CHECKING
from datetime import date, datetime
if TYPE_CHECKING:
    from .BDD import database

class BDDRem:
    def __init__(self, table: 'database'):
        self.write_history = table.table_name.endswith("inputs") or table.table_name.endswith("indicators")
        self.write_history = False
        self.table = table
    def delete_row(self,row_id:int):
        if self.table.check().exist() :
            if self.write_history :
                from .BDD import database
                history_table = database(self.table.table_name+"history")
                date = self.table.executeone("SELECT NOW();")[0]
                #récupération de toutes les colonnes avant suppression
                oldates={}
                old_row = self.table.executeone(f"SELECT * FROM {self.table.table_scheme}.{self.table.table_name} WHERE id = %s;", [row_id])
                if old_row:
                    for x in self.table.get().get_columns():
                        oldates[x] = old_row[self.table.get().get_columns().index(x)]
                        history_row1 = {"columnattribute":x,"batid":row_id,"datefin":date,"value":str(oldates[x])}
                        history_row2 = {"columnattribute":x,"batid":row_id,"datedebut":date,"value":str(None)}
                        history_table.history().add_history(history_row1)
                        history_table.history().add_history(history_row2)
            self.table.execute(f"DELETE FROM {self.table.table_scheme}.{self.table.table_name} WHERE id = %s;", [row_id])
        else :
            raise Exception("La table n'existe pas")
    def delete_rows_where(self,Lwhere):
        if not self.table.check().exist():
            raise Exception("La table n'existe pas")
        
        # Si aucune condition, supprimer tous les enregistrements
        if len(Lwhere) == 0:
            self.remove_all()
            return
        
        # Construction des conditions WHERE
        conditions = ""
        params = []
        for [attribute_name, condition, value] in Lwhere:
            if not(len(attribute_name) == 0) and not value in ["", None]:
                conditions += f"{attribute_name} {condition} %s AND "
                params.append(value)
            elif not(len(attribute_name) == 0) and value in ["", None]:
                conditions += f"{attribute_name} {condition} NULL AND "
        
        if conditions.endswith(" AND "):
            conditions = conditions[:-5]
        
        # Si après filtrage, aucune condition valide n'a été construite, supprimer tout
        if not conditions:
            self.remove_all()
            return
        
        # Gestion de l'historique si nécessaire
        if self.write_history:
            from .BDD import database
            history_table = database(self.table.table_name + "history")
            date = self.table.executeone("SELECT NOW();")[0]
            
            # Récupérer tous les enregistrements qui vont être supprimés
            rows_to_delete = self.table.executeall(f"SELECT * FROM {self.table.table_scheme}.{self.table.table_name} WHERE {conditions}", params)
            columns = self.table.get().get_columns()
            
            # Créer l'historique pour chaque ligne supprimée
            for row in rows_to_delete:
                row_dict = dict(zip(columns, row))
                row_id = row_dict.get('id')
                
                for column in columns:
                    old_value = row_dict[column]
                    history_row1 = {"columnattribute": column, "batid": row_id, "datefin": date, "value": str(old_value)}
                    history_row2 = {"columnattribute": column, "batid": row_id, "datedebut": date, "value": str(None)}
                    history_table.history().add_history(history_row1)
                    history_table.history().add_history(history_row2)
        
        # Suppression des enregistrements
        self.table.execute(f"DELETE FROM {self.table.table_scheme}.{self.table.table_name} WHERE {conditions}", params)
    def remove_all(self):
        if self.table.check().exist() :
            L_ids = self.table.get().get_id_where([])
            for row_id in L_ids :
                self.delete_row(row_id)
    