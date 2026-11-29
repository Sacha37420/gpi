import logging
from django.db import transaction
from django.db import connection
from .BDD_check import BDDCheck
from .BDD_get import BDDGet
from .BDD_set import BDDSet
from .BDD_rem import BDDRem
from .BDD_his import BDDHis
from .BDD_export import BDDExport
mainscheme = 'pyabcd'
logger = logging.getLogger(__name__)
def get_table_list():
    """Récupère la liste des tables de la base de données."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = %s", [mainscheme])
        return [row[0] for row in cursor.fetchall()]
class database :
    def ensure_connection(self):
        """Vérifie et rouvre la connexion Django si elle est fermée."""
        from django.db import connection
        if hasattr(connection, 'closed') and connection.closed:
            connection.connect()
    def __init__(self,table_name:str,historized:bool=True):
        self.table_name = table_name
        self.table_scheme = mainscheme
        self.hystorize = False
        if table_name.endswith("inputs") or table_name.endswith("indicators") :
            self.hystorize = historized

    # Suppression de la méthode close : Django gère automatiquement les connexions
    def executeall(self,query:str,params:list=[]):
        # CurrentUserMiddleware (pyabcd/cadriciel/api/middleware.py) enveloppe
        # toute requête authentifiée dans un transaction.atomic() : un
        # connection.rollback() manuel y est interdit par Django
        # (TransactionManagementError) et laissait, une fois cette erreur
        # elle-même avalée, la transaction Postgres réellement avortée pour
        # le reste de la requête. transaction.atomic() imbriqué ici pose un
        # SAVEPOINT (ou une transaction si aucune n'est déjà ouverte) et le
        # fait annuler proprement par Django à la sortie sur exception.
        self.ensure_connection()
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(query,params)
                    return cursor.fetchall()
        except Exception:
            logger.error("Échec d'une requête SQL, savepoint annulé.", exc_info=True)
            raise
    def executeone(self,query:str,params:list=[]):
        self.ensure_connection()
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(query,params)
                    return cursor.fetchone()
        except Exception:
            logger.error("Échec d'une requête SQL, savepoint annulé.", exc_info=True)
            raise
    def execute(self,query:str,params:list=[]):
        self.ensure_connection()
        try:
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(query,params)
        except Exception:
            logger.error("Échec d'une requête SQL, savepoint annulé.", exc_info=True)
            raise
    def ensure_schema(self):
        """Crée le schéma principal s'il n'existe pas (idempotent)."""
        self.execute(f"CREATE SCHEMA IF NOT EXISTS {self.table_scheme}")
    def commit(self):
        """Force le commit de la transaction courante"""
        transaction.commit()
    def rollback(self):
        """Force le rollback de la transaction courante"""
        transaction.rollback()
    def get(self):
        return BDDGet(self)
    def check(self):
        return BDDCheck(self)
    def set(self):
        return BDDSet(self)
    def remove(self):
        return BDDRem(self)
    def history(self):
        return BDDHis(self)
    def export(self):
        return BDDExport(self)
    ## import from get
    def get_columns(self)->list:
        return self.get().get_columns()
    def get_list(self,columns:list)->list :
        return self.get().get_list(columns)
    def get_id_where(self,Lwhere,supp_col=[]):
        return self.get().get_id_where(Lwhere,supp_col)
    def get_rows_from_attr(self,attr_name:str,attr_value)->list:
        return self.get().get_rows_from_attr(attr_name,attr_value)
    def get_rows_where(self,Lwhere):
        return self.get().get_rows_where(Lwhere)
    def get_all_rows(self)->list:
        return self.get().get_all_rows()
    ## import from set
    def create_table(self, columns: dict):
        return self.set().create_table(columns)
    def add_column(self,column_name:str,column_type:str):
        return self.set().add_column(column_name,column_type)
    def add_row(self,row:dict):
        return self.set().add_row(row)
    def update_row(self,row_id:int,updates:dict):
        return self.set().update_row(row_id,updates)
    ## import from rem
    def delete_row(self,row_id:int):
        return self.remove().delete_row(row_id)
    def remove_all(self):
        return self.remove().remove_all()
    def delete_rows_where(self,Lwhere):
        return self.remove().delete_rows_where(Lwhere)
    ## import from check
    def exist(self) -> bool:
        return self.check().exist()
