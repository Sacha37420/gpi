"""
Tests du cache de SQL compilé (to_do_recalcul.md §6.4, lot 3).

Ce qui est gardé ici :

1. **La clé, en entier.** Deux groupes, deux kinds, ou les deux formes de
   portée (filtrée / parc entier) ne partagent jamais une entrée. Une clé trop
   courte servirait le SQL d'un groupe à un autre — c'est la seule façon dont
   ce cache peut produire un faux résultat, et non seulement une lenteur.
2. **L'invalidation arrive par l'import.** Le cache est abonné à
   `kind_analysis_cache.invalider`, que les trois points d'import appellent
   déjà. On vérifie l'abonnement, pas l'intention.
3. **Le budget mémoire s'applique.** Le SQL de Canicule pèse ~5,8 Mo : un cache
   non borné est une fuite. On vérifie l'éviction, et qu'une entrée plus grosse
   que le budget est tout de même servie (la refuser ne libérerait rien et
   ferait recompiler le kind le plus cher à chaque appel).

Aucune base : la fabrique est un objet qui compte ses appels.

Exécution, depuis `backend/` :
    python run_pure_tests.py pyabcd.api.v1.Excel.sql_compiler.test_compiled_cache
"""

import unittest

from .. import kind_analysis_cache
from . import compiled_cache


class Fabrique:
    """Une fabrique qui compte ses appels — c'est tout ce qu'il faut savoir."""

    def __init__(self, sql="SELECT 1"):
        self.sql = sql
        self.appels = 0

    def __call__(self):
        self.appels += 1
        return {"sql": self.sql, "indicator_columns": [], "default_columns": []}


class CacheDuSqlCompile(unittest.TestCase):

    def setUp(self):
        compiled_cache.invalider()
        self.addCleanup(compiled_cache.invalider)
        self.fabrique = Fabrique()

    def _kinds_gardes(self):
        return sorted(e["kind_id"] for e in compiled_cache.etat()["entrees"])

    def test_la_meme_cle_ne_compile_qu_une_fois(self):
        premier = compiled_cache.obtenir(1, "grp", True, self.fabrique)
        second = compiled_cache.obtenir(1, "grp", True, self.fabrique)
        self.assertEqual(self.fabrique.appels, 1)
        self.assertIs(premier, second)

    def test_kind_groupe_et_portee_font_trois_dimensions(self):
        compiled_cache.obtenir(1, "grp", True, self.fabrique)
        compiled_cache.obtenir(2, "grp", True, self.fabrique)      # autre kind
        compiled_cache.obtenir(1, "autre", True, self.fabrique)    # autre groupe
        compiled_cache.obtenir(1, "grp", False, self.fabrique)     # autre portée
        self.assertEqual(self.fabrique.appels, 4)
        self.assertEqual(len(compiled_cache.etat()["entrees"]), 4)

    def test_la_cle_est_normalisee(self):
        # Un kind_id en chaîne et un booléen équivalent doivent désigner la
        # même entrée : sinon le cache se dédouble selon l'appelant, sans que
        # rien n'échoue.
        compiled_cache.obtenir(1, "grp", True, self.fabrique)
        compiled_cache.obtenir("1", "grp", 1, self.fabrique)
        self.assertEqual(self.fabrique.appels, 1)

    def test_invalider_un_kind_l_oublie_pour_tous_les_groupes(self):
        compiled_cache.obtenir(1, "grp", True, self.fabrique)
        compiled_cache.obtenir(1, "autre", True, self.fabrique)
        compiled_cache.obtenir(2, "grp", True, self.fabrique)
        compiled_cache.invalider(1)
        self.assertEqual(self._kinds_gardes(), [2])

    def test_invalidation_globale(self):
        compiled_cache.obtenir(1, "grp", True, self.fabrique)
        compiled_cache.invalider()
        self.assertEqual(compiled_cache.etat()["entrees"], [])

    def test_un_reimport_de_kind_vide_ce_cache(self):
        compiled_cache.obtenir(3, "grp", True, self.fabrique)
        compiled_cache.obtenir(4, "grp", True, self.fabrique)
        # Ce que font réellement les trois points d'import (calculation_add,
        # kind_delete, calculation_conseil_regle) : ils ne connaissent que
        # kind_analysis_cache.
        kind_analysis_cache.invalider(3)
        self.assertEqual(self._kinds_gardes(), [4])
        kind_analysis_cache.invalider()
        self.assertEqual(compiled_cache.etat()["entrees"], [])

    def test_le_budget_evince_les_moins_recemment_servies(self):
        budget = compiled_cache.BUDGET_CARACTERES
        compiled_cache.BUDGET_CARACTERES = 250
        self.addCleanup(setattr, compiled_cache, "BUDGET_CARACTERES", budget)

        petite = Fabrique("x" * 100)
        compiled_cache.obtenir(1, "grp", True, petite)
        compiled_cache.obtenir(2, "grp", True, petite)
        # On ressert la première : elle devient la plus récemment utilisée,
        # donc ce n'est pas elle que la troisième doit évincer.
        compiled_cache.obtenir(1, "grp", True, petite)
        compiled_cache.obtenir(3, "grp", True, petite)
        self.assertEqual(self._kinds_gardes(), [1, 3])

    def test_une_entree_plus_grosse_que_le_budget_est_servie(self):
        budget = compiled_cache.BUDGET_CARACTERES
        compiled_cache.BUDGET_CARACTERES = 250
        self.addCleanup(setattr, compiled_cache, "BUDGET_CARACTERES", budget)

        enorme = Fabrique("y" * 1000)
        rendu = compiled_cache.obtenir(9, "grp", True, enorme)
        self.assertEqual(rendu["sql"], "y" * 1000)
        self.assertEqual(self._kinds_gardes(), [9])
