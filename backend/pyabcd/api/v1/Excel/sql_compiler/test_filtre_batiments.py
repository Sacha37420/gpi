"""
Tests du filtre par bâtiment du compilateur SQL (to_do_recalcul.md §3, lot 1).

Ce que ce fichier garde, et pourquoi chaque point compte :

1. **Le filtre ne change qu'une chose.** Les deux textes compilés — avec et
   sans filtre — sont identiques hors la clause `WHERE` de la CTE `base`. C'est
   la seule façon de savoir que le filtrage n'a pas déplacé le calcul : tout ce
   qui est au-dessus de `base` part de `prev`, donc hérite du filtre sans être
   réécrit.
2. **Le texte compilé est stable.** Deux compilations donnent la même chaîne,
   et les identifiants de bâtiments n'y figurent pas : c'est la condition du
   cache de `compiled_cache.py`. Si cette propriété tombe, le cache ne sert
   plus à rien sans que rien n'échoue.
3. **Les identifiants passent par `int()`.** Le SQL généré s'exécute sans
   paramètre de liaison (il contient des littéraux venus des classeurs, où un
   « % » casserait le formatage de psycopg2), donc la coercition est la seule
   barrière : elle est testée, y compris sur une chaîne d'injection.
4. **Un texte non filtré refuse l'injection**, plutôt que de l'ignorer : un
   appelant qui compile sans filtre et croit filtrer calculerait tout le parc
   en silence.

`KindCompiler._generate_sql()` est appelé sur un état posé à la main (tables,
graphe, ordre et mapping de sortie) : c'est ce qui rend ces vérifications
possibles sans base, le reste de `compile()` n'étant que trois lectures de
tables.

Exécution, depuis `backend/` :
    python run_pure_tests.py pyabcd.api.v1.Excel.sql_compiler.test_filtre_batiments
(ou `python run_pure_tests.py`, qui l'inclut dans sa liste.)
"""

import unittest

from .expression_compiler import CompileError
from .kind_compiler import KindCompiler, MARQUEUR_BATIMENTS, injecter_batiments

CLAUSE = f" WHERE id = ANY(ARRAY[{MARQUEUR_BATIMENTS}]::bigint[])"


def _compilateur(filtre):
    """Un kind minimal mais réel : une cellule `Default` qui somme un input.

    Assez pour exercer `_collect_input_columns`, l'analyse de vivacité, la
    projection finale et la CTE `base` — c'est-à-dire tout ce que le filtre
    touche ou pourrait toucher.
    """
    kc = KindCompiler(kind_id=1, tablename="grp", filtre_batiments=filtre)
    kc.tables = {
        "inputs": {"sheet_Inputs!A2": {"excel_simple_name": "sheet_Inputs!A2",
                                       "name": "Surface Chauffee"}},
        "datas": {"sheet_Default!A2": {"excel_simple_name": "sheet_Default!A2"}},
        "indicators": {},
    }
    kc.graph = {
        "sheet_Default!A2": {
            "calculation": {"function": "SUM", "arguments": ["sheet_Inputs!A2"]},
            "deps": set(),
            "source": "data",
            "row": {},
        },
    }
    kc.order = ["sheet_Default!A2"]
    kc.output_mapping = {"sheet_Default!A2": ("default", "surfacechauffee")}
    return kc


class DeuxPortees(unittest.TestCase):
    """Les deux textes : parc entier (sans clause) et liste de bâtiments."""

    def test_la_forme_parc_entier_est_inchangee(self):
        compiled = _compilateur(filtre=False)._generate_sql()
        self.assertFalse(compiled["filtre_batiments"])
        self.assertIn('base AS MATERIALIZED (SELECT id FROM pyabcd."grpinputs")',
                      compiled["sql"])
        self.assertNotIn(MARQUEUR_BATIMENTS, compiled["sql"])

    def test_la_forme_filtree_porte_le_marqueur(self):
        compiled = _compilateur(filtre=True)._generate_sql()
        self.assertTrue(compiled["filtre_batiments"])
        self.assertIn(f'base AS MATERIALIZED (SELECT id FROM pyabcd."grpinputs"{CLAUSE})',
                      compiled["sql"])
        self.assertEqual(compiled["sql"].count(MARQUEUR_BATIMENTS), 1,
                         "un seul emplacement d'injection, dans la CTE base")

    def test_le_filtre_ne_change_que_la_cte_base(self):
        sans = _compilateur(filtre=False)._generate_sql()
        avec = _compilateur(filtre=True)._generate_sql()
        self.assertEqual(
            avec["sql"].replace(CLAUSE, ""), sans["sql"],
            "le texte filtré, privé de sa seule clause WHERE, doit redonner "
            "exactement le texte non filtré")
        for cle in ("indicator_columns", "default_columns", "cell_order"):
            self.assertEqual(avec[cle], sans[cle], cle)


class TexteCachable(unittest.TestCase):
    """Ce qui rend le SQL réutilisable d'un bâtiment à l'autre."""

    def test_deux_compilations_donnent_le_meme_texte(self):
        self.assertEqual(_compilateur(filtre=True)._generate_sql()["sql"],
                         _compilateur(filtre=True)._generate_sql()["sql"])

    def test_aucun_parametre_de_liaison(self):
        # La substitution a lieu à l'exécution : si un `%s` apparaissait, la
        # requête devrait être exécutée avec des paramètres, et le moindre
        # « % » venu d'un classeur casserait le formatage de psycopg2.
        self.assertNotIn("%s", _compilateur(filtre=True)._generate_sql()["sql"])


class InjectionDesIdentifiants(unittest.TestCase):

    def setUp(self):
        self.sql = _compilateur(filtre=True)._generate_sql()["sql"]

    def test_la_liste_remplace_le_marqueur(self):
        deux = injecter_batiments(self.sql, [3, 7])
        self.assertIn("ARRAY[3,7]::bigint[]", deux)
        self.assertNotIn(MARQUEUR_BATIMENTS, deux)
        self.assertEqual(deux, self.sql.replace(MARQUEUR_BATIMENTS, "3,7"),
                         "rien d'autre que le marqueur ne doit bouger")

    def test_une_liste_vide_donne_un_parc_vide(self):
        # `ARRAY[]::bigint[]` est du SQL valide qui ne calcule rien — préférable
        # à une erreur de syntaxe obscure.
        self.assertIn("ARRAY[]::bigint[]", injecter_batiments(self.sql, []))

    def test_une_chaine_numerique_est_coercee(self):
        self.assertIn("ARRAY[5]::bigint[]", injecter_batiments(self.sql, ["5"]))

    def test_une_chaine_d_injection_est_refusee(self):
        with self.assertRaises(ValueError):
            injecter_batiments(self.sql, ["5); DROP TABLE pyabcd.kind; --"])

    def test_un_identifiant_non_entier_est_refuse(self):
        with self.assertRaises((ValueError, TypeError)):
            injecter_batiments(self.sql, [None])

    def test_un_texte_non_filtre_refuse_l_injection(self):
        sans_filtre = _compilateur(filtre=False)._generate_sql()["sql"]
        with self.assertRaises(CompileError):
            injecter_batiments(sans_filtre, [1])
