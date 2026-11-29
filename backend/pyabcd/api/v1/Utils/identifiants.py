L_identifiants =[
    "Id Section",
    "Id Batiment",
    "Id Site"
]
identifiants_correspondance_osfi={
    "Id Batiment": "Code bâtiment RT",
    "Id Site": "Code Site"
}
L_consumption_name = [
    "fioul", "electricite", "gaz", "bois", "granules", "propane", "charbon", "autre",
    "reseaudechaleururbain", "reseraudefroidurbain",
    "facteurdemissionfioul", "facteurdemissionelectricite", "facteurdemissiongaz", "facteurdemissionbois",
    "facteurdemissionreseaudechaleururbain", "facteurdemissionreseraudefroidurbain",
    "surface", "dju", "djf", "intensitedusage", "intensitedeproduction"
]
consumption_name_correspondance_osfi = {
    "fioul": ["Consommation de fioul (kWh PCI)"],
    "electricite": ["Électricité - Consommation"],
    "gaz": ["Consommation de gaz (kWh PCS)"],
    "bois": ["Granulés de bois - Consommation", "Plaquettes forestières - Consommation"],
    "granules": ["Granulés", "Granules", "Pellets"],
    "propane": ["Propane", "GPL", "Butane"],
    "charbon": ["Charbon"],
    "autre": ["Autre énergie", "Autres énergies"],
    "reseaudechaleururbain": ["Réseau de chaleur - Consommation"],
    "reseraudefroidurbain": ["Réseau de froid - Consommation"],
    "surface": ["Surface", "Surface (m²)", "Superficie", "Surface SHAB", "Surface chauffée"],
    "dju": ["Degrés-jours (DJ) de chauffage"],
    "djf": ["Degrés-jours (DJ) de refroidissement"]
}
osfi_date = ["Date"]

user_import_base_name = "currentimports"