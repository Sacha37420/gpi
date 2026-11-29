"""Lot 13 du « Bilan thermique » (D26) : `tb_shading`, l'ombrage précalculé
en binaire, hors de la ligne `tb_building`.

Aucune donnée n'est déplacée ici : les ombrages JSON existants
(`tb_building.sun_visibility`) sont convertis à leur première lecture
(`shading_store.load`), puis vidés.

Écrite à la main, comme 0006, 0010 et 0011 : à contrôler sur le devbox par

    python manage.py makemigrations --check --dry-run

qui doit répondre « No changes detected ».
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("pyabcd", "0011_thermal_building_heated_returns"),
    ]

    operations = [
        migrations.CreateModel(
            name='ThermalShading',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('data', models.BinaryField()),
                ('meta', models.JSONField(blank=True, default=dict)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('study', models.OneToOneField(on_delete=django.db.models.deletion.CASCADE,
                                               related_name='shading', to='pyabcd.thermalstudy')),
            ],
            options={
                'db_table': 'tb_shading',
            },
        ),
    ]
