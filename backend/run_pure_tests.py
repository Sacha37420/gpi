#!/usr/bin/env python3
"""
Lanceur des tests sans base ni réseau : couche Albert, socle documentaire,
enrichissement, et la part de la couche base qui se vérifie sur une table
factice (le DDL écrit, pas ce que PostgreSQL en fait).

POURQUOI PAS `manage.py test`. Les réglages de pyabcd déclarent
`django.contrib.gis` et `rest_framework_gis` dans INSTALLED_APPS, et ce
dernier charge la bibliothèque système GEOS dès l'import. Or les tests visés
ici n'ont besoin ni de GIS ni de base de données : ce sont des
`SimpleTestCase`. Ce lanceur configure donc Django au strict minimum.

POURQUOI UN PAQUET `pyabcd.api` NEUTRALISÉ. Importer
`pyabcd.api.v1.albert.test_albert` exécute `pyabcd/api/__init__.py`, qui
importe les ~70 modules d'endpoints de l'application — dont le bilan
thermique, et donc trimesh, rtree (qui exige la bibliothèque système
libspatialindex), mapbox_earcut et laspy. Rien de cela n'est nécessaire pour
tester une extraction de texte. On place donc dans `sys.modules` un paquet
`pyabcd.api` vide mais pointant sur le bon dossier : ses sous-modules
s'importent normalement, son `__init__` ne s'exécute pas.

CE QUE CE LANCEUR NE REMPLACE PAS. Il n'exerce que les tests qui ne touchent
ni la base ni le réseau, et il court-circuite le chargement de l'application.
`python manage.py test` dans un environnement backend complet reste la
référence, et c'est lui qui dira si les endpoints se branchent correctement.

Dépendances minimales : Django, djangorestframework, drf-spectacular,
requests, python-dotenv, psycopg2-binary (importé par `Database/BDD_set.py`
au chargement, sans qu'aucune connexion ne soit ouverte).

Usage, depuis `backend/` :
    python run_pure_tests.py        # une ligne par test
    python run_pure_tests.py -q     # un point par test, puis les échecs
    python run_pure_tests.py pyabcd.thermal_balance.test_building -q
                                    # d'autres SimpleTestCase, sous le même
                                    # bootstrap minimal (dépendances propres)
"""

import os
import sys
import types
import unittest

import django
from django.conf import settings

BASE = os.path.dirname(os.path.abspath(__file__))
if BASE not in sys.path:
    sys.path.insert(0, BASE)

settings.configure(
    DEBUG=True,
    SECRET_KEY="tests-seulement",
    DATABASES={},
    INSTALLED_APPS=[],
    USE_TZ=True,
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}},
    # La couche Albert lit ses réglages par getattr avec valeur par défaut ;
    # les tests qui en ont besoin les posent eux-mêmes par override_settings.
    ALBERT_ENABLED=False,
)
django.setup()


def paquet_neutralise(nom, chemin):
    """Déclare un paquet sans exécuter son __init__, ses sous-modules restant importables.

    Le module est posé dans `sys.modules` **et** comme attribut de son parent :
    le chargeur d'unittest résout un nom pointé en parcourant les attributs,
    et s'arrêterait sinon sur « module 'pyabcd' has no attribute 'api' ».
    """
    module = types.ModuleType(nom)
    module.__path__ = [chemin]
    module.__package__ = nom
    sys.modules[nom] = module
    if "." in nom:
        parent, _, enfant = nom.rpartition(".")
        setattr(sys.modules[parent], enfant, module)
    return module


paquet_neutralise("pyabcd", os.path.join(BASE, "pyabcd"))
paquet_neutralise("pyabcd.api", os.path.join(BASE, "pyabcd", "api"))

MODULES = [
    "pyabcd.api.v1.albert.test_albert",
    "pyabcd.api.v1.albert.test_cles",
    "pyabcd.api.v1.documents.test_documents",
    "pyabcd.api.v1.documents.test_bureautique",
    "pyabcd.api.v1.documents.test_bench",
    "pyabcd.api.v1.documents.test_comparaison",
    "pyabcd.api.v1.enrichment.test_enrichment",
    "pyabcd.api.v1.display.test_display",
    "pyabcd.api.v1.display.test_rapport",
    "pyabcd.api.v1.display.test_organisation_formulaire",
    # Le calcul statistique du parc : seuils, classes, complétude, classement.
    # Les tests de REGROUPEMENT s'y sautent seuls si numpy et scipy manquent, pour
    # que cette liste garde ses dépendances minimales (voir test_croisement).
    "pyabcd.api.v1.statistiques.test_seuils",
    "pyabcd.api.v1.statistiques.test_croisement",
    "pyabcd.api.v1.agents.test_agents",
    "pyabcd.api.v1.agents.test_parc",
    "pyabcd.api.v1.agents.test_formulaires",
    "pyabcd.api.v1.agents.test_rapport",
    "pyabcd.api.v1.parc_mapping.test_parc_mapping",
    "pyabcd.api.v1.diagnostic.test_diagnostic",
    "pyabcd.api.v1.Excel.test_excel_collect",
    "pyabcd.api.v1.Excel.test_dependances_inverses",
    "pyabcd.api.v1.Excel.sql_compiler.test_filtre_batiments",
    "pyabcd.api.v1.Excel.sql_compiler.test_compiled_cache",
    "pyabcd.api.v1.endpoints.values.test_recalcul_resume",
    "pyabcd.api.v1.Database.test_bdd_set",
    "pyabcd.api.v1.endpoints.real_performances.test_rp_regression",
    "pyabcd.api.v1.endpoints.real_performances.test_rp_meteo",
    "pyabcd.api.v1.transversalite.test_transversalite",
]

if __name__ == "__main__":
    # `-q` : la liste nommée des 285 tests est utile quand on en lit un, pas
    # quand on vérifie que tout passe. Les échecs restent affichés en entier
    # dans les deux modes.
    verbosite = 1 if "-q" in sys.argv[1:] else 2
    # Des modules nommés en argument REMPLACENT la liste : le bootstrap Django
    # minimal de ce lanceur sert alors à exercer des `SimpleTestCase` qui
    # vivent ailleurs — ceux du bilan thermique, par exemple, qui n'ont besoin
    # ni de GIS, ni de base, ni de `django_extensions`, mais que `manage.py
    # test` refuse de charger sans eux. Ce qu'ils demandent en plus leur est
    # propre (shapely, numpy) : un ImportError dira lequel manque, et la liste
    # par défaut, elle, garde ses dépendances minimales.
    demandes = [a for a in sys.argv[1:] if not a.startswith("-")]
    suite = unittest.TestLoader().loadTestsFromNames(demandes or MODULES)
    resultat = unittest.TextTestRunner(verbosity=verbosite).run(suite)
    sys.exit(0 if resultat.wasSuccessful() else 1)
