"""Catalogue de départ des protections solaires (lot 15, D27) : les parois
qu'il leur faut au catalogue `tb_wall_model`, puis les modèles types du to_do —
casquettes béton 0,6 et 1,0 m, casquette métallique 0,8 m, joues 0,4 m, lames
horizontales 15 cm au pas de 12 cm à 30°, lames verticales.

Idempotent (`update_or_create` par nom) : rejouer la migration ne duplique
rien. Les paramètres respectent `thermal_balance.protections.validate` (noms
de D27, mètres et degrés) — un test le vérifie sur la même liste.

Chaque face d'une protection porte le modèle de paroi : une plaque mince
(lame, tôle) est une seule couche ; une dalle aussi. Leur inertie ne compte
que pour leur propre température (D24, D25 : rien n'en revient à l'intérieur).
Absorptances usuelles, valeurs indicatives comme le reste du catalogue.
"""
from django.db import migrations

WALLS = [
    {'name': 'Protection — dalle béton 12 cm',
     'description': "Dalle de béton armé de 12 cm, brut (α ≈ 0,6). Casquette, balcon, joue maçonnée. "
                    "Paroi d'appendice : deux faces extérieures, aucun lien avec l'intérieur (D24, D25).",
     'layers': [{'e': 0.12, 'lam': 2.0, 'rho': 2300, 'c': 1000, 'tau': 0, 'r': 0.4, 'alpha': 0.6}]},
    {'name': 'Protection — tôle acier 2 mm',
     'description': "Tôle d'acier laquée de 2 mm (α ≈ 0,6). Casquette métallique, joue en tôle. "
                    "Paroi d'appendice.",
     'layers': [{'e': 0.002, 'lam': 50.0, 'rho': 7800, 'c': 450, 'tau': 0, 'r': 0.4, 'alpha': 0.6}]},
    {'name': 'Protection — lame bois 27 mm',
     'description': "Lame de bois massif de 27 mm (α ≈ 0,6). Brise-soleil à lames. Paroi d'appendice.",
     'layers': [{'e': 0.027, 'lam': 0.13, 'rho': 500, 'c': 1600, 'tau': 0, 'r': 0.4, 'alpha': 0.6}]},
]

PROTECTIONS = [
    {'name': 'Casquette béton 0,6 m', 'family': 'casquette', 'wall': 'Protection — dalle béton 12 cm',
     'params': {'p': 0.6, 'e_haut': 0.2, 'd_g': 0.3, 'd_d': 0.3, 'epaisseur': 0.12},
     'description': "Dalle de 0,6 m, sous-face 20 cm au-dessus du linteau, débords de 30 cm de part et "
                    "d'autre."},
    {'name': 'Casquette béton 1,0 m', 'family': 'casquette', 'wall': 'Protection — dalle béton 12 cm',
     'params': {'p': 1.0, 'e_haut': 0.2, 'd_g': 0.5, 'd_d': 0.5, 'epaisseur': 0.12},
     'description': "Dalle de 1,0 m, sous-face 20 cm au-dessus du linteau, débords de 50 cm."},
    {'name': 'Casquette métallique 0,8 m', 'family': 'casquette', 'wall': 'Protection — tôle acier 2 mm',
     'params': {'p': 0.8, 'e_haut': 0.1, 'd_g': 0.3, 'd_d': 0.3, 'epaisseur': 0.05},
     'description': "Casquette en tôle de 0,8 m, caisson de 5 cm, 10 cm au-dessus du linteau."},
    {'name': 'Joues 0,4 m', 'family': 'joue', 'wall': 'Protection — dalle béton 12 cm',
     'params': {'p': 0.4, 'cote': 'les_deux', 'e_lat': 0.1, 'd_h': 0.2, 'd_b': 0.0, 'epaisseur': 0.12},
     'description': "Deux joues de 0,4 m, à 10 cm des tableaux, dépassant de 20 cm au-dessus du linteau."},
    {'name': 'Lames horizontales 15 cm, pas 12 cm, 30°', 'family': 'lames', 'wall': 'Protection — lame bois 27 mm',
     'params': {'orientation': 'horizontales', 'l': 0.15, 'pas': 0.12, 'beta': 30.0, 'd': 0.1,
                'd_g': 0.1, 'd_d': 0.1, 'd_h': 0.1, 'd_b': 0.1},
     'description': "Brise-soleil à lames horizontales de 15 cm, au pas de 12 cm, inclinées de 30°, "
                    "à 10 cm du nu de la façade."},
    {'name': 'Lames verticales 20 cm, pas 30 cm, 45°', 'family': 'lames', 'wall': 'Protection — lame bois 27 mm',
     'params': {'orientation': 'verticales', 'l': 0.2, 'pas': 0.3, 'beta': 45.0, 'd': 0.1,
                'd_g': 0.1, 'd_d': 0.1, 'd_h': 0.1, 'd_b': 0.1},
     'description': "Brise-soleil à lames verticales de 20 cm, au pas de 30 cm, orientées à 45°, à 10 cm "
                    "du nu de la façade."},
]


def seed(apps, schema_editor):
    ThermalWallModel = apps.get_model("pyabcd", "ThermalWallModel")
    ThermalSolarProtection = apps.get_model("pyabcd", "ThermalSolarProtection")
    walls = {}
    for entry in WALLS:
        wall, _created = ThermalWallModel.objects.update_or_create(
            name=entry['name'],
            defaults={'description': entry['description'], 'layers': entry['layers'],
                      'frame_u': None, 'frame_fraction': None, 'is_glazing': False},
        )
        walls[entry['name']] = wall
    for entry in PROTECTIONS:
        ThermalSolarProtection.objects.update_or_create(
            name=entry['name'],
            defaults={'family': entry['family'], 'params': entry['params'], 'k': entry.get('k'),
                      'paroi_model': walls[entry['wall']], 'description': entry['description']},
        )


def unseed(apps, schema_editor):
    """Ne retire rien : une enveloppe désigne ses parois par id dans du JSON
    (voir 0007). Revenir avant 0013 supprime la table des protections."""


class Migration(migrations.Migration):

    dependencies = [
        ("pyabcd", "0013_thermal_solar_protection"),
    ]

    operations = [
        migrations.RunPython(seed, unseed),
    ]
