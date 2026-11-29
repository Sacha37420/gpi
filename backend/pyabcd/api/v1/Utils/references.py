table_suffixes = {
    "inputs": "inputs",
    "indicators": "indicators",
    "default": "default",
    "consumptions": "consumptions",
    "badconsumptions": "badconsumptions",
    "temperatures": "temperatures",
    "consumption_models": "consumption_models",
    "modeleresult": "modeleresult",
    "meters": "meters",
    "readings": "readings",
    "quality_results": "quality_results",
    "analysis_models": "analysis_models",
    "analysis_results": "analysis_results",
    "degree_hours_results": "degree_hours_results",
    # Performances réelles — seuils DJU/DJF par bâtiment et trace du dernier
    # calcul météo (rp_weather.py).
    "weather_config": "weather_config",
}

# Tables globales dans le schéma pyabcd
global_tables = {
    "inputs": "inputs",
    "datas": "datas",
    "indicators": "indicators"
}

from ..Database.BDD import database
def get_table_name(group_name: str="", group_id: int=-1, table_type: str="inputs") -> str:
    """
    Génère le nom de la table en fonction du nom du groupe, de l'ID du groupe et du type de table.
    """
    # Recherche dans la table groups
    table = database("usergroup")
    if group_id >= 0:
        table_prefix = table.get_rows_where([["id", "=", group_id]])
        if table_prefix:
            table_prefix = table_prefix[0]["tablename"]
            return f"{table_prefix}{table_suffixes[table_type]}"
    if group_name:
        table_prefix = table.get_rows_where([["name", "=", group_name]])
        if table_prefix:
            table_prefix = table_prefix[0]["tablename"]
            return f"{table_prefix}{table_suffixes[table_type]}"
    return ""