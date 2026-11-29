"""Retire `albert_cle_utilisateur` : la clé personnelle reste dans le navigateur.

Le serveur ne conserve plus aucune clé (`pyabcd/cle_albert.py`). Celles qu'un essai de
la migration 0029 aurait enregistrées disparaissent avec la table.

Écrite à la main : à contrôler sur le devbox par

    python manage.py makemigrations --check --dry-run

qui doit répondre « No changes detected ».
"""
from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("pyabcd", "0029_albert_cle_utilisateur"),
    ]

    operations = [
        migrations.DeleteModel(name='AlbertCleUtilisateur'),
    ]
