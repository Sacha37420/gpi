"""Lot 12 du « Bilan thermique » (D31) : `tb_building.heated_returns`, les
parties classées d'office en appendice que l'utilisateur a rendues au volume
chauffé.

Écrite à la main : à contrôler sur le devbox par

    python manage.py makemigrations --check --dry-run

qui doit répondre « No changes detected ».

Dépendance repiquée le 2026-10-08 (lot 17, « Préalable ») : elle pointait sur
`0010_thermal_setting`, replié dans `0001_initial` par la réinitialisation des
migrations (commit `f3856c7`) et donc supprimé. `migrate` levait
`NodeNotFoundError` avant d'exécuter quoi que ce soit — aucune des migrations
0011 à 0014 ne passait plus.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("pyabcd", "0002_thermal_wall_catalogue"),
    ]

    operations = [
        migrations.AddField(
            model_name='thermalbuilding',
            name='heated_returns',
            field=models.JSONField(blank=True, default=list),
        ),
    ]
