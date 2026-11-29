"""
Tests de `BDDSet.retype_text_columns_to`, et des reprises de course de
`create_table` / `add_column` (en fin de fichier) — sans base, sans réseau.

**Ce qu'ils protègent.** `create_table()` déduit le type SQL d'une colonne du
type Python de la valeur qu'on lui donne. Un appelant qui lui passe un dict de
NOMS de types — `{'model_id': 'INTEGER'}` — obtient donc une table dont toutes
les colonnes sont TEXT, puisque `'INTEGER'` est une chaîne. C'est arrivé à
`analysis_models` et `analysis_results` (backend/KNOWN_ISSUES.md), et sur ces
tables-là toute comparaison typée échoue ensuite par « operator does not exist:
text = integer ». Corriger la création ne répare pas les tables déjà nées
ainsi : `retype_text_columns_to` est ce chemin de réparation, et ces tests
disent ce qu'elle touche, ce qu'elle refuse de toucher, et ce qu'elle fait d'un
échec.

La table est factice : elle retient le DDL au lieu de l'exécuter. Ce qui est
vérifié est donc la décision prise et la requête écrite, pas ce que PostgreSQL
en fait — la conversion elle-même demanderait une vraie base.
"""

from unittest.mock import patch

import psycopg2.errors
from django.db import utils as erreurs_django
from django.test import SimpleTestCase

from . import BDD_set
from .BDD_set import BDDSet


class TableFactice:
    """Juste ce dont `retype_text_columns_to` se sert : des types et un execute.

    `echouer_sur` nomme les colonnes dont l'ALTER lèvera, comme le ferait
    PostgreSQL sur une valeur non convertible.
    """

    def __init__(self, column_types, echouer_sur=()):
        self.table_scheme = "pyabcd"
        self.table_name = "tgroupeanalysis_results"
        self._column_types = dict(column_types)
        self._echouer_sur = set(echouer_sur)
        self.sql = []

    def get(self):
        return self

    def get_column_types(self):
        return dict(self._column_types)

    def execute(self, query, params=None):
        self.sql.append(query)
        for colonne in self._echouer_sur:
            if f'"{colonne}"' in query:
                raise Exception("valeur non convertible")


class RetypeTextColumnsTest(SimpleTestCase):
    def test_colonne_text_reprend_le_type_declare(self):
        table = TableFactice({"model_id": "TEXT"})
        converties, echecs = BDDSet(table).retype_text_columns_to({"model_id": "INTEGER"})
        self.assertEqual((["model_id"], []), (converties, echecs))
        self.assertEqual(1, len(table.sql))
        self.assertIn("TYPE INTEGER", table.sql[0])

    def test_chaine_vide_neutralisee_avant_la_conversion(self):
        """Une chaîne vide, que rien n'interdit dans une colonne TEXT, ferait
        échouer ::INTEGER et avec lui l'ALTER entier : elle devient NULL."""
        table = TableFactice({"work_year": "TEXT"})
        BDDSet(table).retype_text_columns_to({"work_year": "INTEGER"})
        self.assertIn("NULLIF(btrim(\"work_year\"), '')::INTEGER", table.sql[0])

    def test_colonne_deja_typee_laissee_intacte(self):
        """Second passage sur une table saine : aucun DDL ne doit partir."""
        table = TableFactice({"model_id": "INTEGER", "gain_kwh": "DOUBLE PRECISION"})
        converties, echecs = BDDSet(table).retype_text_columns_to(
            {"model_id": "INTEGER", "gain_kwh": "FLOAT8"}
        )
        self.assertEqual(([], []), (converties, echecs))
        self.assertEqual([], table.sql)

    def test_type_voulu_textuel_laisse_intact(self):
        """TEXT comme VARCHAR(n) sont satisfaits par une colonne TEXT."""
        table = TableFactice({"meter_ref": "TEXT", "climate_type": "TEXT"})
        converties, _ = BDDSet(table).retype_text_columns_to(
            {"meter_ref": "TEXT", "climate_type": "VARCHAR(10)"}
        )
        self.assertEqual([], converties)
        self.assertEqual([], table.sql)

    def test_colonne_absente_ignoree(self):
        """Créer une colonne manquante est le rôle d'add_column, pas d'ici."""
        table = TableFactice({"model_id": "TEXT"})
        converties, echecs = BDDSet(table).retype_text_columns_to(
            {"model_id": "INTEGER", "colonne_absente": "BIGINT"}
        )
        self.assertEqual((["model_id"], []), (converties, echecs))

    def test_nom_de_type_inconnu_refuse(self):
        """Le nom du type part tel quel dans le DDL, qu'aucun paramètre ne peut
        porter : hors de la liste fermée, la colonne reste telle quelle."""
        table = TableFactice({"piege": "TEXT"})
        converties, echecs = BDDSet(table).retype_text_columns_to(
            {"piege": "BIGINT; DROP TABLE pyabcd.tgroupeanalysis_results"}
        )
        self.assertEqual(([], []), (converties, echecs))
        self.assertEqual([], table.sql)

    def test_echec_isole_et_nomme(self):
        """Une colonne qui résiste n'emporte pas les autres, et son nom remonte
        à l'appelant au lieu d'être avalé."""
        table = TableFactice(
            {"model_id": "TEXT", "work_year": "TEXT", "gain_kwh": "TEXT"},
            echouer_sur={"work_year"},
        )
        converties, echecs = BDDSet(table).retype_text_columns_to(
            {"model_id": "INTEGER", "work_year": "INTEGER", "gain_kwh": "FLOAT8"}
        )
        self.assertEqual(["model_id", "gain_kwh"], converties)
        self.assertEqual(["work_year"], echecs)

    def test_dict_vide_ne_fait_rien(self):
        table = TableFactice({"model_id": "TEXT"})
        self.assertEqual(([], []), BDDSet(table).retype_text_columns_to({}))


# ── Courses de DDL entre requêtes parallèles ─────────────────────────────────


def emballee(classe_django, cause):
    """L'erreur telle que la connexion Django la lève : son équivalent Django,
    l'erreur psycopg2 gardée en `__cause__` (cf. `DatabaseErrorWrapper`)."""
    erreur = classe_django(str(cause))
    erreur.__cause__ = cause
    return erreur


def course_a_la_creation():
    return emballee(erreurs_django.IntegrityError, psycopg2.errors.UniqueViolation(
        'duplicate key value violates unique constraint "pg_class_relname_nsp_index"'))


class TableDdl:
    """Une table qui retient son DDL, et lève dans l'ordre les erreurs prévues."""

    def __init__(self, erreurs=()):
        self.table_scheme = "pyabcd"
        self.table_name = "map_essai"
        self.erreurs = list(erreurs)
        self.sql = []

    def ensure_schema(self):
        pass

    def execute(self, query, params=None):
        self.sql.append(query)
        if self.erreurs:
            erreur = self.erreurs.pop(0)
            if erreur is not None:
                raise erreur


@patch.object(BDD_set, "_sleep_before_retry", lambda attempt: None)
class CoursesDdlTest(SimpleTestCase):
    """Plusieurs paquets d'une même carte créent la même table, ou la même colonne.

    Le perdant reçoit l'erreur **emballée par Django** : c'est sous cette forme
    qu'elle doit être reconnue, sans quoi la reprise ne joue jamais — ce qui a
    fait perdre à l'import de cartes neuves tous les paquets partis avec le premier.
    """

    def test_la_course_a_la_creation_est_reprise(self):
        table = TableDdl([course_a_la_creation(), None])
        BDDSet(table).create_table({"geometry": "{}"})
        self.assertEqual(len(table.sql), 2)
        self.assertTrue(all("CREATE TABLE IF NOT EXISTS" in q for q in table.sql))

    def test_une_course_qui_dure_finit_par_remonter(self):
        table = TableDdl([course_a_la_creation() for _ in range(BDD_set._DDL_RACE_MAX_ATTEMPTS)])
        with self.assertRaises(erreurs_django.IntegrityError):
            BDDSet(table).create_table({"geometry": "{}"})
        self.assertEqual(len(table.sql), BDD_set._DDL_RACE_MAX_ATTEMPTS)

    def test_une_autre_violation_n_est_pas_reprise(self):
        autre = emballee(erreurs_django.IntegrityError, psycopg2.errors.NotNullViolation("null value"))
        table = TableDdl([autre])
        with self.assertRaises(erreurs_django.IntegrityError):
            BDDSet(table).create_table({"geometry": "{}"})
        self.assertEqual(len(table.sql), 1)

    def test_une_colonne_deja_ajoutee_par_un_autre_paquet_est_acquise(self):
        doublon = emballee(erreurs_django.ProgrammingError,
                           psycopg2.errors.DuplicateColumn('column "spa_id" already exists'))
        BDDSet(TableDdl([doublon])).add_column("spa_id", "TEXT")

    def test_une_autre_erreur_d_ajout_de_colonne_remonte(self):
        autre = emballee(erreurs_django.ProgrammingError, psycopg2.errors.UndefinedTable("no table"))
        with self.assertRaises(erreurs_django.ProgrammingError):
            BDDSet(TableDdl([autre])).add_column("spa_id", "TEXT")
