#!/usr/bin/env python3
"""
Tests de `_meter_lookup_sql` et `_get_or_create_meter`
(rp_import_process.py) — retrouver un compteur dont la référence est VIDE.

CE QUI EST VÉRIFIÉ, ET POURQUOI. Une colonne mappée sans « Réf. compteur »
arrive ici avec `meter_ref = ''`, et c'est le cas le plus courant. L'ancienne
version cherchait ce compteur par `get_rows_where`, qui traduit toute valeur
vide en `colonne = NULL` (BDD_get.py:160-161) — comparaison jamais vraie en
SQL. La recherche revenait donc toujours vide : le compteur était inséré,
immédiatement redemandé, toujours pas trouvé, et la fonction levait
« Compteur créé mais non retrouvé ». L'entité entière passait en échec,
aucun relevé n'était inséré, et chaque reprise de la session ajoutait un
compteur de plus. Les tests ci-dessous tiennent les deux bouts : la requête
compare bien par COALESCE **et** la référence vide voyage comme paramètre.

Suit la convention du dépôt pour ce type de vérification (script autonome
avec assertions accumulées, cf. test_rp_degree_hours.py dans ce dossier)
plutôt qu'un framework de test non mis en place dans ce projet.

Aucun test ici n'ouvre de connexion : `bdd_meters` est remplacé par une table
en mémoire. Elle REFUSE une requête qui ne compare pas `meter_ref` par
COALESCE, pour qu'un retour à une forme incapable de retrouver une référence
vide fasse échouer ces tests au lieu de passer en silence.

Exécution : `python test_rp_import_process.py` depuis ce dossier.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

import importlib  # noqa: E402

# Par importlib : le paquet `real_performances` réexporte la vue sous le nom de
# son module, et `from … import rp_import_process` rendait la FONCTION.
ip = importlib.import_module('pyabcd.api.v1.endpoints.real_performances.rp_import_process')

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


class FauxMeters:
    """Table de compteurs en mémoire, qui répond à la requête de `_find_meter`.

    `check()` se rend lui-même : la façade `database` expose `check().exist()`,
    et une seule classe suffit ici pour les deux niveaux.
    """

    def __init__(self, rows=None, exists=True):
        self.table_scheme = 'pyabcd'
        self.table_name = 'g1meters'
        self.rows = [dict(r) for r in (rows or [])]
        self._exists = exists
        self.added = []
        self.selects = []

    # --- façade database ---------------------------------------------------
    def check(self):
        return self

    def exist(self):
        return self._exists

    def executeall(self, sql, params=None):
        if "COALESCE(meter_ref, '')" not in sql:
            raise AssertionError(
                "La recherche de compteur doit comparer meter_ref par COALESCE : "
                "sans elle, une référence vide ou NULL n'est jamais retrouvée. "
                f"Requête reçue : {sql}"
            )
        params = list(params or [])
        self.selects.append((sql, params))
        bat_id, meter_type, meter_ref, is_exterior = params
        found = [
            row['id'] for row in self.rows
            if row['bat_id'] == bat_id
            and row['meter_type'] == meter_type
            and (row.get('meter_ref') or '') == meter_ref
            and row['is_exterior'] == is_exterior
        ]
        found.sort()
        if 'LIMIT 1' in sql:
            found = found[:1]
        return [(i,) for i in found]

    def add_row(self, row):
        self.added.append(dict(row))
        new = dict(row)
        new['id'] = (max(r['id'] for r in self.rows) if self.rows else 0) + 1
        self.rows.append(new)
        self._exists = True


# ---------------------------------------------------------------------------
# La requête elle-même
# ---------------------------------------------------------------------------

def test_requete_porte_la_reference_vide_en_parametre():
    """La référence vide est un paramètre, pas une condition évaporée.

    C'est le point exact où get_rows_where échouait : il remplaçait la valeur
    vide par le littéral NULL au lieu de la passer en paramètre.
    """
    db = FauxMeters()
    sql, params = ip._meter_lookup_sql(db, 12, 'gaz', '', False)
    check("4 paramètres", 4, len(params))
    check("la référence vide est passée telle quelle", [12, 'gaz', '', False], params)
    check("comparaison par COALESCE", True, "COALESCE(meter_ref, '') = %s" in sql)
    check("pas de littéral NULL dans la requête", False, 'NULL' in sql)
    check("choix déterministe en cas de doublons", True, 'ORDER BY id LIMIT 1' in sql)


# ---------------------------------------------------------------------------
# _get_or_create_meter
# ---------------------------------------------------------------------------

def test_reference_vide_deja_presente_est_retrouvee():
    """Le cas qui levait « Compteur créé mais non retrouvé »."""
    db = FauxMeters([{'id': 7, 'bat_id': 12, 'meter_type': 'gaz', 'meter_ref': '', 'is_exterior': False}])
    meter_id, created = ip._get_or_create_meter(db, 12, 'batiment', 'gaz', '', False)
    check("compteur retrouvé", 7, meter_id)
    check("rien de créé", False, created)
    check("aucune insertion", 0, len(db.added))


def test_reference_stockee_a_null_est_retrouvee():
    """Un compteur écrit avant ce correctif peut porter NULL : COALESCE le range avec ''."""
    db = FauxMeters([{'id': 3, 'bat_id': 12, 'meter_type': 'gaz', 'meter_ref': None, 'is_exterior': False}])
    meter_id, created = ip._get_or_create_meter(db, 12, 'batiment', 'gaz', '', False)
    check("compteur NULL retrouvé", 3, meter_id)
    check("rien de créé", False, created)
    check("aucune insertion", 0, len(db.added))


def test_creation_puis_relecture_sans_reference():
    """Table vide : une seule insertion, puis le compteur est retrouvé."""
    db = FauxMeters()
    meter_id, created = ip._get_or_create_meter(db, 12, 'batiment', 'gaz', '', False)
    check("compteur créé", True, created)
    check("une seule insertion", 1, len(db.added))
    check("la référence vide est écrite telle quelle", '', db.added[0]['meter_ref'])
    check("niveau conservé", 'batiment', db.added[0]['level'])
    # Deuxième appel identique : on réutilise, on ne ré-insère pas. C'est ce
    # qui empêche une reprise de session d'empiler les doublons.
    meter_id_2, created_2 = ip._get_or_create_meter(db, 12, 'batiment', 'gaz', '', False)
    check("même compteur au second appel", meter_id, meter_id_2)
    check("rien de créé au second appel", False, created_2)
    check("toujours une seule insertion", 1, len(db.added))


def test_table_absente_aucune_requete_avant_insertion():
    """Sans table, pas de SELECT : il échouerait. L'insertion la crée."""
    db = FauxMeters(exists=False)
    meter_id, created = ip._get_or_create_meter(db, 12, 'batiment', 'temperature', '', True)
    check("compteur créé", True, created)
    check("un seul SELECT, après l'insertion", 1, len(db.selects))
    check("identifiant rendu", 1, meter_id)


def test_references_distinctes_restent_des_compteurs_distincts():
    """Deux sondes du même type ne se confondent pas, et aucune ne prend la place de la vide."""
    db = FauxMeters([{'id': 5, 'bat_id': 12, 'meter_type': 'temperature', 'meter_ref': 'sonde A', 'is_exterior': False}])
    vide_id, vide_created = ip._get_or_create_meter(db, 12, 'batiment', 'temperature', '', False)
    check("la référence vide ne reprend pas « sonde A »", True, vide_id != 5)
    check("compteur créé pour la référence vide", True, vide_created)
    b_id, b_created = ip._get_or_create_meter(db, 12, 'batiment', 'temperature', 'sonde B', False)
    check("« sonde B » est un troisième compteur", True, b_id not in (5, vide_id))
    check("compteur créé pour « sonde B »", True, b_created)
    a_id, a_created = ip._get_or_create_meter(db, 12, 'batiment', 'temperature', 'sonde A', False)
    check("« sonde A » est retrouvée", 5, a_id)
    check("rien de créé pour « sonde A »", False, a_created)


def test_exterieur_distingue_deux_compteurs_identiques():
    """is_exterior fait partie de l'identité du compteur : même type, même référence vide."""
    db = FauxMeters([{'id': 9, 'bat_id': 12, 'meter_type': 'temperature', 'meter_ref': '', 'is_exterior': False}])
    ext_id, ext_created = ip._get_or_create_meter(db, 12, 'site', 'temperature', '', True)
    check("le compteur extérieur est distinct", True, ext_id != 9)
    check("compteur extérieur créé", True, ext_created)
    check("drapeau extérieur écrit", True, db.added[0]['is_exterior'])


def test_reference_none_vaut_reference_vide():
    """`meter_ref=None` (colonne temporaire vide en base) est normalisée en ''."""
    db = FauxMeters([{'id': 4, 'bat_id': 12, 'meter_type': 'gaz', 'meter_ref': '', 'is_exterior': False}])
    meter_id, created = ip._get_or_create_meter(db, 12, 'batiment', 'gaz', None, False)
    check("None retrouve le compteur sans référence", 4, meter_id)
    check("rien de créé", False, created)


if __name__ == "__main__":
    test_requete_porte_la_reference_vide_en_parametre()
    test_reference_vide_deja_presente_est_retrouvee()
    test_reference_stockee_a_null_est_retrouvee()
    test_creation_puis_relecture_sans_reference()
    test_table_absente_aucune_requete_avant_insertion()
    test_references_distinctes_restent_des_compteurs_distincts()
    test_exterieur_distingue_deux_compteurs_identiques()
    test_reference_none_vaut_reference_vide()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
