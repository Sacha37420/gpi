"""Lot 15 du « Bilan thermique » (D27) : `tb_solar_protection`, le catalogue
des modèles de protection solaire. Les modèles types sont posés par 0014.

Écrite à la main, comme 0006, 0010 à 0012 : à contrôler sur le devbox par

    python manage.py makemigrations --check --dry-run

qui doit répondre « No changes detected ».
"""
import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("pyabcd", "0012_thermal_shading"),
    ]

    operations = [
        migrations.CreateModel(
            name='ThermalSolarProtection',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=150, unique=True)),
                ('family', models.CharField(choices=[('casquette', 'Casquette'), ('joue', 'Joue latérale'),
                                                     ('lames', 'Brise-soleil à lames')], max_length=20)),
                ('params', models.JSONField(default=dict)),
                ('k', models.FloatField(blank=True, null=True)),
                ('description', models.TextField(blank=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('paroi_model', models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                                  related_name='protections', to='pyabcd.thermalwallmodel')),
            ],
            options={
                'db_table': 'tb_solar_protection',
                'ordering': ['family', 'name'],
            },
        ),
    ]
