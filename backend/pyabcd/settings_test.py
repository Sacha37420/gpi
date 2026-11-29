# -*- coding: utf-8 -*-
"""
Réglages de test : ceux de `settings`, sans ce qui exige une bibliothèque
système.

**Pourquoi ce fichier existe.** `manage.py test` commence par peupler
`INSTALLED_APPS`, et `django.contrib.admin` y découvre `django.contrib.gis.admin`,
qui charge GDAL à l'import. Sur une machine où `libgdal` est absente ou
introuvable par `ctypes`, `django.setup()` échoue — et **aucun** test ne peut
alors s'exécuter, pas même ceux qui ne touchent ni à la base ni à la géométrie.

C'est le cas des tests du gardien des templates d'affichage
(`api/v1/display/test_display.py`) et de ceux d'Albert : des `SimpleTestCase`
qui n'éprouvent que des fonctions pures sur des dictionnaires. Les faire
dépendre d'une bibliothèque de géomatique n'apporte rien et les rend
inexécutables hors de l'image Docker.

Les trois applications retirées sont exactement celles qui chargent GDAL ou
GEOS à l'import. **Rien d'autre ne change** : mêmes bases, même
authentification, mêmes gabarits. Un test qui a besoin de l'administration
Django ou d'un champ géométrique doit employer `pyabcd.settings` et tourner là
où GDAL existe — ce fichier ne masque pas la dépendance, il la circonscrit aux
tests qui en ont réellement besoin.

Usage :

    python manage.py test --settings=pyabcd.settings_test pyabcd.api.v1.display
"""
from .settings import *  # noqa: F401,F403

#: Applications dont l'import charge une bibliothèque système de géomatique.
#: `django.contrib.gis.admin` (via `django.contrib.admin`) et
#: `rest_framework_gis` passent tous deux par `django.contrib.gis.gdal`.
APPS_A_BIBLIOTHEQUE_SYSTEME = (
    'django.contrib.admin',
    'django.contrib.gis',
    'rest_framework_gis',
)

INSTALLED_APPS = [  # noqa: F405
    app for app in INSTALLED_APPS  # noqa: F405
    if app not in APPS_A_BIBLIOTHEQUE_SYSTEME
]

#: **Aucune URL.** Le lanceur de tests de Django exécute `manage.py check`
#: avant les tests, et l'un de ses contrôles (`check_url_namespaces_unique`)
#: charge `ROOT_URLCONF` — donc `pyabcd/api/__init__.py`, donc les ~200 vues,
#: donc le bilan thermique et sa pile 3D (`trimesh`, `rtree`, `embreex`) et la
#: géomatique. Vérifier l'unicité des espaces de noms d'URL n'a aucun rapport
#: avec un test de fonction pure : le prix est une pile entière de dépendances,
#: dont certaines exigent des bibliothèques système.
#:
#: `ROOT_URLCONF` désigne ce fichier même, qui porte donc un `urlpatterns`
#: vide : pas de second fichier à maintenir.
#:
#: **Ce que cela retire** : tout test qui appelle une URL (`APIClient`,
#: `self.client.get(...)`) ne peut pas tourner sous ces réglages, et c'est
#: voulu — il relève de `pyabcd.settings`, là où la pile complète est
#: installée.
urlpatterns = []
ROOT_URLCONF = __name__
