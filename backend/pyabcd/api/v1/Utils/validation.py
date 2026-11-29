
"""
Utilitaires de validation pour les endpoints de consommation
"""
import datetime
import re
from typing import Dict, List, Any, Optional
from .Text import simplify

class ConsumptionValidator:
    """
    Classe pour valider les données de consommation de manière sécurisée
    """
    
    # Paramètres autorisés pour les consommations
    AUTHORIZED_PARAMS = [
        "fioul", "electricite", "gaz", "bois", "reseaudechaleururbain", "reseraudefroidurbain",
        "facteurdemissionfioul", "facteurdemissionelectricite", "facteurdemissiongaz", 
        "facteurdemissionbois", "facteurdemissionreseaudechaleururbain", "facteurdemissionreseraudefroidurbain",
        "dju", "djf", "intensitedusage", "intensitedeproduction"
    ]
    
    # Limites de valeurs (min, max)
    VALUE_LIMITS = {
        "fioul": (0, 1000000),
        "electricite": (0, 10000000), 
        "gaz": (0, 5000000),
        "bois": (0, 1000000),
        "reseaudechaleururbain": (0, 5000000),
        "reseraudefroidurbain": (0, 5000000),
        "facteurdemissionfioul": (0, 1),
        "facteurdemissionelectricite": (0, 1),
        "facteurdemissiongaz": (0, 1),
        "facteurdemissionbois": (0, 1),
        "facteurdemissionreseaudechaleururbain": (0, 1),
        "facteurdemissionreseraudefroidurbain": (0, 1),
        "dju": (0, 1000),
        "djf": (0, 1000),
        "intensitedusage": (0, 100),
        "intensitedeproduction": (0, 100)
    }
    
    @classmethod
    def validate_param_name(cls, param_name: str) -> Dict[str, Any]:
        """
        Valide le nom d'un paramètre
        """
        if not param_name or not isinstance(param_name, str):
            return {"valid": False, "error": "PARAM_NAME_REQUIRED"}
        
        simplified = simplify(param_name.strip())
        if not simplified:
            return {"valid": False, "error": "PARAM_NAME_EMPTY"}
            
        if simplified not in cls.AUTHORIZED_PARAMS:
            return {"valid": False, "error": "PARAM_NAME_NOT_AUTHORIZED", "available": cls.AUTHORIZED_PARAMS}
            
        return {"valid": True, "normalized": simplified}
    
    @classmethod
    def validate_value(cls, value: Any, param_name: str) -> Dict[str, Any]:
        """
        Valide une valeur de consommation
        """
        try:
            if value is None or value == "":
                return {"valid": False, "error": "VALUE_REQUIRED"}
            
            # Conversion en float
            if isinstance(value, str):
                # Remplace virgule par point pour nombres français
                value = value.replace(',', '.')
                
            float_value = float(value)
            
            # Vérification des limites
            if param_name in cls.VALUE_LIMITS:
                min_val, max_val = cls.VALUE_LIMITS[param_name]
                if float_value < min_val or float_value > max_val:
                    return {
                        "valid": False, 
                        "error": "VALUE_OUT_OF_RANGE",
                        "limits": cls.VALUE_LIMITS[param_name]
                    }
            
            return {"valid": True, "value": float_value}
            
        except (ValueError, TypeError):
            return {"valid": False, "error": "VALUE_INVALID_FORMAT"}
    
    @classmethod
    def validate_date(cls, date_str: str, field_name: str) -> Dict[str, Any]:
        """
        Valide une date au format YYYY-MM-DD
        """
        if not date_str:
            return {"valid": False, "error": f"{field_name.upper()}_REQUIRED"}
        
        # Vérification du format
        if not re.match(r'^\d{4}-\d{2}-\d{2}$', date_str):
            return {"valid": False, "error": f"{field_name.upper()}_INVALID_FORMAT"}
        
        try:
            date_obj = datetime.datetime.strptime(date_str, "%Y-%m-%d")
            
            # Vérification de cohérence (pas dans le futur lointain)
            current_year = datetime.datetime.now().year
            if date_obj.year > current_year + 10:
                return {"valid": False, "error": f"{field_name.upper()}_TOO_FAR_FUTURE"}
                
            if date_obj.year < 1900:
                return {"valid": False, "error": f"{field_name.upper()}_TOO_OLD"}
            
            return {"valid": True, "date": date_obj}
            
        except ValueError:
            return {"valid": False, "error": f"{field_name.upper()}_INVALID_DATE"}
    
    @classmethod
    def validate_date_range(cls, date_debut: datetime.datetime, date_fin: datetime.datetime) -> Dict[str, Any]:
        """
        Valide la cohérence d'une plage de dates
        """
        if date_debut >= date_fin:
            return {"valid": False, "error": "DATE_RANGE_INVALID"}
        
        # Vérification d'une plage raisonnable (max 5 ans)
        delta = date_fin - date_debut
        if delta.days > 365 * 5:
            return {"valid": False, "error": "DATE_RANGE_TOO_LARGE"}
            
        return {"valid": True}
    
    @classmethod
    def validate_id(cls, id_value: Any, field_name: str) -> Dict[str, Any]:
        """
        Valide un identifiant (group_id, bat_id)
        """
        if not id_value:
            return {"valid": False, "error": f"{field_name.upper()}_REQUIRED"}
        
        try:
            int_id = int(id_value)
            if int_id <= 0:
                return {"valid": False, "error": f"{field_name.upper()}_MUST_BE_POSITIVE"}
            
            return {"valid": True, "id": int_id}
            
        except (ValueError, TypeError):
            return {"valid": False, "error": f"{field_name.upper()}_INVALID_FORMAT"}

class OSFIValidator:
    """
    Validateur spécifique pour les imports OSFI
    """
    
    MAX_FILE_SIZE = 50 * 1024 * 1024  # 50 MB
    ALLOWED_EXTENSIONS = ['.xlsx', '.xls']
    
    @classmethod
    def validate_file(cls, file) -> Dict[str, Any]:
        """
        Valide un fichier Excel OSFI
        """
        if not file:
            return {"valid": False, "error": "FILE_REQUIRED"}
        
        # Vérification de l'extension
        if not any(file.name.lower().endswith(ext) for ext in cls.ALLOWED_EXTENSIONS):
            return {
                "valid": False, 
                "error": "FILE_INVALID_EXTENSION",
                "allowed": cls.ALLOWED_EXTENSIONS
            }
        
        # Vérification de la taille
        if file.size > cls.MAX_FILE_SIZE:
            return {
                "valid": False, 
                "error": "FILE_TOO_LARGE",
                "max_size": cls.MAX_FILE_SIZE
            }
        
        return {"valid": True}
    
    @classmethod
    def validate_excel_data(cls, data: Dict) -> Dict[str, Any]:
        """
        Valide la structure des données Excel importées
        """
        if not data:
            return {"valid": False, "error": "NO_DATA_FOUND"}
        
        # Vérification qu'il y a des bâtiments
        if not isinstance(data, dict) or len(data) == 0:
            return {"valid": False, "error": "NO_BUILDINGS_FOUND"}
        
        # Vérification de la structure des données
        for code_bat_rt, months_data in data.items():
            if not isinstance(months_data, dict):
                return {
                    "valid": False, 
                    "error": "INVALID_BUILDING_DATA_STRUCTURE",
                    "building": code_bat_rt
                }
            
            for month, params_data in months_data.items():
                if not isinstance(params_data, dict):
                    return {
                        "valid": False,
                        "error": "INVALID_MONTH_DATA_STRUCTURE", 
                        "building": code_bat_rt,
                        "month": month
                    }
        
        return {"valid": True, "buildings_count": len(data)}

def create_error_response(validation_result: Dict[str, Any], status_code: int = 400):
    """
    Crée une réponse d'erreur standardisée à partir d'un résultat de validation
    """
    from django.http import JsonResponse
    from rest_framework import status
    
    error_data = {
        "error": validation_result.get("error", "VALIDATION_ERROR"),
        "valid": False
    }
    
    # Ajouter des détails si disponibles
    for key in ["limits", "available", "allowed", "max_size", "building", "month"]:
        if key in validation_result:
            error_data[key] = validation_result[key]
    
    return JsonResponse(error_data, status=status_code)