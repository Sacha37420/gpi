"""
Couche de sécurité pour les requêtes base de données
Prévention des injections SQL et validation des paramètres
"""
import re
from typing import List, Dict, Any, Union
from django.db import connection
from ..Database.BDD import database

class SQLSecurityError(Exception):
    """Exception pour les erreurs de sécurité SQL"""
    pass

class SecureDatabase(database):
    """
    Version sécurisée de la classe database avec protection contre les injections SQL
    """
    
    # Caractères interdits dans les noms de colonnes/tables
    FORBIDDEN_CHARS = [';', '--', '/*', '*/', 'xp_', 'sp_']
    
    # Mots-clés SQL dangereux
    DANGEROUS_KEYWORDS = [
        'DROP', 'DELETE', 'TRUNCATE', 'ALTER', 'CREATE', 'INSERT', 
        'UPDATE', 'EXEC', 'EXECUTE', 'UNION', 'SCRIPT', 'SHUTDOWN'
    ]
    
    def __init__(self, table_name: str):
        # Validation du nom de table
        self._validate_identifier(table_name, "table_name")
        super().__init__(table_name)
    
    def _validate_identifier(self, identifier: str, context: str):
        """
        Valide un identifiant SQL (nom de table, colonne, etc.)
        """
        if not identifier:
            raise SQLSecurityError(f"{context} ne peut pas être vide")
        
        if not isinstance(identifier, str):
            raise SQLSecurityError(f"{context} doit être une chaîne de caractères")
        
        # Vérification des caractères interdits
        for forbidden in self.FORBIDDEN_CHARS:
            if forbidden in identifier.lower():
                raise SQLSecurityError(f"Caractère interdit '{forbidden}' dans {context}")
        
        # Vérification des mots-clés dangereux
        for keyword in self.DANGEROUS_KEYWORDS:
            if keyword.lower() in identifier.lower():
                raise SQLSecurityError(f"Mot-clé dangereux '{keyword}' dans {context}")
        
        # Format alphanumérique + underscore seulement
        if not re.match(r'^[a-zA-Z0-9_]+$', identifier):
            raise SQLSecurityError(f"Format invalide pour {context}: caractères autorisés [a-zA-Z0-9_]")
    
    def _validate_where_conditions(self, conditions: List[List]):
        """
        Valide les conditions WHERE pour prévenir les injections
        """
        if not isinstance(conditions, list):
            raise SQLSecurityError("Les conditions WHERE doivent être une liste")
        
        allowed_operators = ['=', '!=', '<', '>', '<=', '>=', 'LIKE', 'IN', 'NOT IN']
        
        for condition in conditions:
            if not isinstance(condition, list) or len(condition) != 3:
                raise SQLSecurityError("Chaque condition doit être [colonne, operateur, valeur]")
            
            column, operator, value = condition
            
            # Validation de la colonne
            self._validate_identifier(column, "nom de colonne")
            
            # Validation de l'opérateur
            if operator not in allowed_operators:
                raise SQLSecurityError(f"Opérateur non autorisé: {operator}")
            
            # Validation de la valeur selon le type
            if isinstance(value, str):
                # Prévention des tentatives d'injection dans les chaînes
                if any(keyword.lower() in value.lower() for keyword in self.DANGEROUS_KEYWORDS):
                    raise SQLSecurityError(f"Contenu suspect dans la valeur: {value}")
    
    def _validate_row_data(self, row_data: Dict[str, Any]):
        """
        Valide les données d'une ligne avant insertion/mise à jour
        """
        if not isinstance(row_data, dict):
            raise SQLSecurityError("Les données de ligne doivent être un dictionnaire")
        
        for column_name, value in row_data.items():
            # Validation du nom de colonne
            self._validate_identifier(column_name, f"nom de colonne '{column_name}'")
            
            # Validation de la valeur
            if isinstance(value, str) and len(value) > 10000:
                raise SQLSecurityError(f"Valeur trop longue pour la colonne {column_name}")
    
    def get_rows_where_secure(self, conditions: List[List]) -> List[Dict]:
        """
        Version sécurisée de get_rows_where avec validation complète
        """
        try:
            self._validate_where_conditions(conditions)
            return super().get_rows_where(conditions)
        except Exception as e:
            if isinstance(e, SQLSecurityError):
                raise e
            raise SQLSecurityError(f"Erreur lors de la récupération des données: {str(e)}")
    
    def insert_row_secure(self, row_data: Dict[str, Any]) -> bool:
        """
        Version sécurisée de insert_row avec validation complète
        """
        try:
            self._validate_row_data(row_data)
            return super().insert_row(row_data)
        except Exception as e:
            if isinstance(e, SQLSecurityError):
                raise e
            raise SQLSecurityError(f"Erreur lors de l'insertion: {str(e)}")
    
    def update_row_secure(self, row_id: int, updates: Dict[str, Any]) -> bool:
        """
        Version sécurisée de update_row avec validation complète
        """
        try:
            # Validation de l'ID
            if not isinstance(row_id, int) or row_id <= 0:
                raise SQLSecurityError("L'ID de ligne doit être un entier positif")
            
            self._validate_row_data(updates)
            return super().update_row(row_id, updates)
        except Exception as e:
            if isinstance(e, SQLSecurityError):
                raise e
            raise SQLSecurityError(f"Erreur lors de la mise à jour: {str(e)}")
    
    def delete_row_secure(self, row_id: int) -> bool:
        """
        Version sécurisée de delete_row avec validation complète
        """
        try:
            if not isinstance(row_id, int) or row_id <= 0:
                raise SQLSecurityError("L'ID de ligne doit être un entier positif")
            
            return super().delete_row(row_id)
        except Exception as e:
            if isinstance(e, SQLSecurityError):
                raise e
            raise SQLSecurityError(f"Erreur lors de la suppression: {str(e)}")

class DatabaseQueryLogger:
    """
    Logger pour tracer les requêtes de base de données à des fins de sécurité et debugging
    """
    
    @staticmethod
    def log_query(query_type: str, table_name: str, conditions: Dict = None, user_email: str = None):
        """
        Log une requête pour audit de sécurité
        """
        import logging
        import datetime
        
        logger = logging.getLogger('pyabcd.database.security')
        
        log_data = {
            'timestamp': datetime.datetime.now().isoformat(),
            'query_type': query_type,
            'table_name': table_name,
            'user_email': user_email,
            'conditions': conditions
        }
        
        logger.info(f"DB_QUERY: {log_data}")

class SecureDatabaseFactory:
    """
    Factory pour créer des instances sécurisées de base de données
    """
    
    @staticmethod
    def create_secure_database(group_id: int, table_type: str, user_email: str = None) -> SecureDatabase:
        """
        Crée une instance sécurisée de base de données avec validation complète
        """
        from ...Utils.references import get_table_name
        from ...Utils.validation import ConsumptionValidator
        
        # Validation du group_id
        group_validation = ConsumptionValidator.validate_id(group_id, 'group_id')
        if not group_validation['valid']:
            raise SQLSecurityError(f"Group ID invalide: {group_validation['error']}")
        
        # Validation du table_type
        allowed_table_types = ['inputs', 'consumptions', 'indicators', 'temperatures']
        if table_type not in allowed_table_types:
            raise SQLSecurityError(f"Type de table non autorisé: {table_type}")
        
        # Génération du nom de table
        table_name = get_table_name(group_id=group_id, table_type=table_type)
        if not table_name:
            raise SQLSecurityError(f"Impossible de déterminer le nom de table pour group_id={group_id}")
        
        # Log de la création
        if user_email:
            DatabaseQueryLogger.log_query(
                "CREATE_CONNECTION", 
                table_name, 
                {"group_id": group_id, "table_type": table_type},
                user_email
            )
        
        return SecureDatabase(table_name)

# Fonction utilitaire pour migration graduelle
def get_secure_database(group_id: int, table_type: str, user_email: str = None) -> SecureDatabase:
    """
    Fonction utilitaire pour obtenir une instance sécurisée de base de données
    """
    return SecureDatabaseFactory.create_secure_database(group_id, table_type, user_email)