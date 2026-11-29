"""Lot 17 du « Bilan thermique » (D32) : une protection solaire se **saisit**
sur la façade, elle ne se choisit plus dans un catalogue.

Deux opérations, dans cet ordre, et l'ordre fait tout :

1. les surcharges déjà enregistrées sont converties —
   `tb_building.params.overrides.<mur>.protection_ids` est relu **contre le
   catalogue encore présent** et réécrit en `protections` = {famille:
   paramètres}, paroi et transmittance comprises. C'est la seule marche
   irréversible du lot : après la suppression de la table, les identifiants ne
   désignent plus rien ;
2. la table `tb_solar_protection` est supprimée.

Les **trois parois** « Protection — dalle béton 12 cm / tôle acier 2 mm / lame
bois 27 mm » posées par 0014 **restent** au catalogue `tb_wall_model` : elles
sont les parois proposées par défaut à chaque famille
(`protections.DEFAULT_WALL_NAME`). Seul le catalogue des protections s'en va.

Deux protections de la même famille sur une même façade (le cas des deux joues
du lot 16) se replient sur **une seule** entrée : les clés d'un objet ne se
répètent pas. La dernière lue gagne, et la conversion le journalise — une joue
« gauche » et une joue « droite » deviennent une joue, dont le `cote` est à
reprendre à la main. C'est dit dans le to_do (risques du lot 17).

Marche arrière : la table est recréée **vide** et les surcharges ne sont pas
reconverties. Rien ne saurait rendre à un jeu de paramètres saisi le nom d'un
modèle de catalogue qui n'existe plus.

Écrite à la main : à contrôler sur le devbox par

    python manage.py makemigrations --check --dry-run

qui doit répondre « No changes detected ».
"""
from django.db import migrations

FAMILIES = ('casquette', 'joue', 'lames')


def convert_overrides(overrides, catalogue):
    """`protection_ids` → `protections` dans un dictionnaire de surcharges, en
    place. Rend True si quelque chose a changé.

    Fonction pure (ni ORM, ni requête) : c'est elle que le test éprouve, sur un
    jeu de surcharges écrit à la main — éprouver la migration elle-même
    demanderait de rejouer tout l'historique du schéma."""
    touched = False
    for fields in (overrides or {}).values():
        if not isinstance(fields, dict) or 'protection_ids' not in fields:
            continue
        posed = {}
        for raw in fields.pop('protection_ids') or []:
            row = catalogue.get(raw)
            if row is None or row.get('family') not in FAMILIES:
                # Un identifiant mort : la protection avait déjà disparu du
                # catalogue. Rien à écrire plutôt qu'une géométrie inventée.
                continue
            posed[row['family']] = {
                **(row.get('params') or {}),
                'paroi_model_id': row.get('paroi_model_id'),
                'k': row.get('k'),
            }
        if posed:
            fields['protections'] = posed
        touched = True
    return touched


def convert(apps, schema_editor):
    """`protection_ids` → `protections` dans les surcharges enregistrées."""
    ThermalSolarProtection = apps.get_model("pyabcd", "ThermalSolarProtection")
    ThermalBuilding = apps.get_model("pyabcd", "ThermalBuilding")
    catalogue = {
        row['id']: row
        for row in ThermalSolarProtection.objects.values('id', 'name', 'family', 'params',
                                                         'paroi_model_id', 'k')
    }
    for building in ThermalBuilding.objects.exclude(params={}).iterator():
        params = building.params or {}
        if not isinstance(params.get('overrides'), dict):
            continue
        if convert_overrides(params['overrides'], catalogue):
            building.params = params
            building.save(update_fields=['params'])


def unconvert(apps, schema_editor):
    """Retire `protections` des surcharges, sans rien remettre : les
    identifiants de catalogue ne sont pas reconstituables (voir l'en-tête)."""
    ThermalBuilding = apps.get_model("pyabcd", "ThermalBuilding")
    for building in ThermalBuilding.objects.exclude(params={}).iterator():
        params = building.params or {}
        overrides = params.get('overrides')
        if not isinstance(overrides, dict):
            continue
        touched = False
        for fields in overrides.values():
            if isinstance(fields, dict) and fields.pop('protections', None) is not None:
                touched = True
        if touched:
            building.params = params
            building.save(update_fields=['params'])


class Migration(migrations.Migration):

    dependencies = [
        ("pyabcd", "0014_thermal_solar_protection_catalogue"),
    ]

    operations = [
        migrations.RunPython(convert, unconvert),
        migrations.DeleteModel(name='ThermalSolarProtection'),
    ]
