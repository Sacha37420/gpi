# -*- coding: utf-8 -*-
"""
Version 1 de l'API.

**Ce fichier est vide de code, et il n'est pas facultatif.** Sans lui,
`pyabcd.api.v1` est un paquet « espace de noms » (PEP 420), alors que tous ses
répertoires frères — `display`, `albert`, `enrichment`… — sont des paquets
ordinaires. Deux conséquences qui ont coûté du temps :

1. **les erreurs d'import deviennent illisibles.** Charger un module par son
   nom pointé (`python manage.py test pyabcd.api.v1.display.test_display`)
   échouait en `KeyError: 'pyabcd.api'`, levée dans les entrailles de
   `importlib` par la résolution du chemin de l'espace de noms — au lieu de
   l'`ImportError` nommant la dépendance réellement absente ;
2. la découverte des tests sous `pyabcd.api` traversait mal l'arborescence.

Rien d'autre ne change : les imports relatifs des sous-modules fonctionnaient
déjà, et continuent de fonctionner à l'identique.
"""
