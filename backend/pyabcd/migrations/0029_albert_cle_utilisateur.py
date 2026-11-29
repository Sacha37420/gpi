"""`albert_cle_utilisateur` : la clé d'API Albert que chaque utilisateur peut
déposer pour que ses appels d'IA passent par son propre budget.

La clé y est chiffrée (`api/v1/albert/cles.py`). Comme pour les autres modèles,
la table suit le `search_path` et ne nomme pas de schéma.

Écrite à la main : à contrôler sur le devbox par

    python manage.py makemigrations --check --dry-run

qui doit répondre « No changes detected ».
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("pyabcd", "0019_kind_exemple_consommation_eau"),
    ]

    operations = [
        migrations.CreateModel(
            name='AlbertCleUtilisateur',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('email', models.CharField(max_length=255, unique=True)),
                ('cle_chiffree', models.TextField()),
                ('derniers_caracteres', models.CharField(max_length=4)),
                ('creee_le', models.DateTimeField(auto_now_add=True)),
                ('modifiee_le', models.DateTimeField(auto_now=True)),
                ('verifiee_le', models.DateTimeField(blank=True, null=True)),
            ],
            options={
                'db_table': 'albert_cle_utilisateur',
            },
        ),
    ]
