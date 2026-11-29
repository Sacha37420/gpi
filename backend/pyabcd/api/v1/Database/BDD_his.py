from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from .BDD import database

class BDDHis:
    def __init__(self, table: 'database'):
        self.table = table
    def add_history(self,history_row:dict):
        if "batid" in history_row and "columnattribute" in history_row:
            if not(self.table.check().exist()) :
                self.table.set().create_table(history_row)
            if "datedebut" in history_row and "datefin" in history_row:
                self.table.set().add_row(history_row)
            elif "datedebut" in history_row:
                self.table.set().add_row(history_row)
            elif "datefin" in history_row:
                #on recherche s'il y a déja une ligne avec la même column et bat_id sans date_fin
                rows_id = self.table.get().get_id_where([["columnattribute","=",history_row["columnattribute"]],["batid","=",history_row["batid"]],["datefin","IS",None]])
                if rows_id :
                    self.table.set().update_row(rows_id[0],history_row)
                else :
                    self.table.set().add_row(history_row)
            else :
                self.table.set().add_row(history_row)
    def get_value_from_date(self,batid:int,columnattribute:str,date)->str:
        rows = self.table.get().get_rows_where([["batid","=",batid],["columnattribute","=",columnattribute],["datedebut","<=",date],["datefin",">",date]])
        # S'il s'agit de la premiere modification (la date debut est nulle)
        if not rows or rows[0]["datedebut"] is None:
            rows = self.table.get().get_rows_where([["batid","=",batid],["columnattribute","=",columnattribute],["datedebut","IS",None],["datefin",">",date]])
        # S'il s'agit de la dernière modification (la date fin est nulle)
        if not rows or rows[0]["datefin"] is None:
            rows = self.table.get().get_rows_where([["batid","=",batid],["columnattribute","=",columnattribute],["datedebut","<=",date],["datefin","IS",None]])
        # Si la valeur de cet attribut n'a jamais été changée (la date fin est nulle et la date debut est nulle)
        if not rows or (rows[0]["datedebut"] is None and rows[0]["datefin"] is None):
            rows = self.table.get().get_rows_where([["batid","=",batid],["columnattribute","=",columnattribute],["datedebut","IS",None],["datefin","IS",None]])
        if rows :
            return rows[0]["value"]
        else :
            return None
    def reinitialize(self,BDDsrc:'database'):
        if BDDsrc.check().exist() :
            if not(self.table.check().exist()) :
                self.table.set().create_table(BDDsrc.get().get_columns())
            self.table.remove().remove_all()
            #récupère les colonnes de BDDsrc
            cols = BDDsrc.get().get_columns()
            ids = BDDsrc.get().get_id_where([])
            for row_id in ids :
                row = BDDsrc.get().get_rows_where([["id","=",row_id]])[0]
                for col in cols :
                    history_row = {"columnattribute":col,"batid":row_id,"value":str(row[col])}
                    self.add_history(history_row)
    def add_temp_history(self,history_row:dict):
        if not(self.table.check().exist()) :
            self.table.set().create_table(history_row)
        if "datedebut" in history_row and "datefin" in history_row:
            #Récupération de toutes les lignes pour lesquelles on à pas
            #    - datefin <= history_row["datedebut"] et pas NULL
            #    - datedébut >= history_row["datefin"] et pas NULL
            rows = self.table.get().get_rows_where([["datefin","<=",history_row["datedebut"]],["datedebut",">=",history_row["datefin"]]])
            flag = False
            for row in rows :
                #Si datefin est NULL et datedébut < history_row["datedebut"] : on met à jour datefin
                if row["datefin"] is None and row["datedebut"] < history_row["datedebut"] :
                    self.table.set().update_row(row["id"],{"datefin":history_row["datedebut"]})
                #Si datedébut est NULL et datefin > history_row["datefin"] : on met à jour datedébut
                elif row["datedebut"] is None and row["datefin"] > history_row["datefin"] :
                    self.table.set().update_row(row["id"],{"datedebut":history_row["datefin"]})
                elif not(row["datedebut"] == history_row["datefin"] or row["datefin"] == history_row["datedebut"]) :
                    self.table.remove().delete_row(row["id"])
            self.add_history(history_row)
        self.table.set().add_row(history_row)
    def get_values(self,batid:int,columnattribute:str)->list:
        #Récupération de la liste des valeurs
        return self.table.get().get_rows_where([["batid","=",batid],["columnattribute","=",columnattribute]])