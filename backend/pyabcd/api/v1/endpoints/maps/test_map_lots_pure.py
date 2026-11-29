#!/usr/bin/env python3
"""
Tests des fonctions PURES de l'import par lots (`map_lots.py`) : aucun accès
base, aucun bootstrap Django — le module n'importe que la bibliothèque
standard.

Suit la convention du dépôt (script autonome, `check` empilant dans
`failures`, `sys.exit(1)` final).

Exécution : `python test_map_lots_pure.py` depuis ce dossier.
"""
import importlib.util
import os
import sys

_CHEMIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "map_lots.py")
_spec = importlib.util.spec_from_file_location("map_lots", _CHEMIN)
map_lots = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(map_lots)

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


# ── Lots, imports, tables ────────────────────────────────────────────────────

def test_lot_valide():
    print("--- lot_valide ---")
    check("code de département", True, map_lots.lot_valide("75"))
    check("Corse", True, map_lots.lot_valide("2A"))
    check("accents et espaces", True, map_lots.lot_valide("Île-de-France 2024"))
    check("nom de fichier", True, map_lots.lot_valide("inondation_75.v2"))
    check("vide", False, map_lots.lot_valide(""))
    check("commence par un séparateur", False, map_lots.lot_valide("-75"))
    check("guillemet", False, map_lots.lot_valide('75"'))
    check("81 caractères", False, map_lots.lot_valide("a" * 81))
    check("80 caractères", True, map_lots.lot_valide("a" * 80))
    check("pas une chaîne", False, map_lots.lot_valide(75))


def test_import_id_et_table():
    print("--- import_id_valide, table_valide ---")
    check("UUID", True, map_lots.import_id_valide("3f2b8c1e-9a4d-4f6b-8e2a-1c5d7e9f0a3b"))
    check("trop court", False, map_lots.import_id_valide("abc"))
    check("caractère interdit", False, map_lots.import_id_valide("abc def ghi"))
    check("table de carte", True, map_lots.table_valide("map_inondationseptcinq"))
    check("table `map_` seule", False, map_lots.table_valide("map_"))
    check("majuscule", False, map_lots.table_valide("map_Inondation"))
    check("injection", False, map_lots.table_valide("map_x; DROP TABLE kind"))
    check("autre préfixe", False, map_lots.table_valide("usergroup"))


# ── Clé d'une valeur : la même que String() en JavaScript ────────────────────

def test_cle_de_valeur():
    print("--- cle_de_valeur ---")
    check("entier", "12", map_lots.cle_de_valeur(12))
    check("flottant entier, comme String(12.0)", "12", map_lots.cle_de_valeur(12.0))
    check("flottant", "12.5", map_lots.cle_de_valeur(12.5))
    check("booléen vrai", "true", map_lots.cle_de_valeur(True))
    check("booléen faux", "false", map_lots.cle_de_valeur(False))
    check("texte", "fort", map_lots.cle_de_valeur("fort"))
    check("None", None, map_lots.cle_de_valeur(None))
    check("NaN", None, map_lots.cle_de_valeur(float("nan")))


def test_nombre_de():
    print("--- nombre_de ---")
    check("entier", 3.0, map_lots.nombre_de(3))
    check("virgule décimale", 12.5, map_lots.nombre_de("12,5"))
    check("point décimal et espaces", 12.5, map_lots.nombre_de(" 12.5 "))
    check("exposant", 1500.0, map_lots.nombre_de("1.5e3"))
    check("négatif", -2.0, map_lots.nombre_de("-2"))
    check("texte", None, map_lots.nombre_de("fort"))
    check("booléen n'est pas un nombre", None, map_lots.nombre_de(True))
    check("vide", None, map_lots.nombre_de(""))
    check("milliers à l'espace : refusé, ambigu", None, map_lots.nombre_de("1 234"))


# ── Profil ───────────────────────────────────────────────────────────────────

def test_profil_nomenclature_et_nombres():
    print("--- profil : une nomenclature, un nombre, des absents ---")
    lignes = [
        ({"alea": "fort", "hauteur": 1.5, "vide": ""}, "75"),
        ({"alea": "faible", "hauteur": "0,5"}, "75"),
        ({"alea": "fort", "hauteur": None}, "92"),
        ({"hauteur": 3}, "92"),
    ]
    profil = map_lots.profil_des_features(lignes)
    check("nombre de features", 4, profil["features"])
    check("lots comptés", {"75": 2, "92": 2}, profil["lots"])
    check("`vide` (seulement vide) n'est pas un attribut", False, "vide" in profil["attributs"])

    alea = profil["attributs"]["alea"]
    check("alea présents", 3, alea["presents"])
    check("alea absents", 1, alea["absents"])
    check("alea distinctes, triées", [["faible", 1], ["fort", 2]], alea["distinctes"])
    check("alea complètes", True, alea["distinctes_completes"])
    check("alea : aucun nombre", (0, None, None), (alea["numeriques"], alea["min"], alea["max"]))

    hauteur = profil["attributs"]["hauteur"]
    check("hauteur présents (None absent)", 3, hauteur["presents"])
    check("hauteur natures", {"nombre": 2, "texte": 1, "booleen": 0, "autre": 0}, hauteur["natures"])
    check("hauteur numériques, « 0,5 » compris", 3, hauteur["numeriques"])
    check("hauteur min", 0.5, hauteur["min"])
    check("hauteur max", 3.0, hauteur["max"])
    check("hauteur distinctes : clés JavaScript", [["0,5", 1], ["1.5", 1], ["3", 1]], hauteur["distinctes"])


def test_profil_distinctes_tronquees():
    print("--- profil : au-delà de MAX_DISTINCTES, liste dite incomplète ---")
    n = map_lots.MAX_DISTINCTES + 5
    profil = map_lots.profil_des_features(({"id": i}, None) for i in range(n))
    attribut = profil["attributs"]["id"]
    check("distinctes bornées", map_lots.MAX_DISTINCTES, len(attribut["distinctes"]))
    check("dite incomplète", False, attribut["distinctes_completes"])
    check("présents tous comptés", n, attribut["presents"])
    check("bornes sur toutes les valeurs", (0.0, float(n - 1)), (attribut["min"], attribut["max"]))
    check("sans lot, aucun lot compté", {}, profil["lots"])


def test_profil_valeurs_non_modalites():
    print("--- profil : objets et textes longs ne sont pas des modalités ---")
    profil = map_lots.profil_des_features([
        ({"geo": {"a": 1}, "texte": "x" * (map_lots.LONGUEUR_MAX_VALEUR + 1)}, None),
    ])
    check("objet : nature autre", 1, profil["attributs"]["geo"]["natures"]["autre"])
    check("objet : liste incomplète", False, profil["attributs"]["geo"]["distinctes_completes"])
    check("texte long : hors distinctes", [], profil["attributs"]["texte"]["distinctes"])
    check("propriétés absentes (None) : feature comptée", 1,
          map_lots.profil_des_features([(None, "75")])["features"])


def test_paquets_manquants():
    print("--- paquets_manquants ---")
    check("tous arrivés", [], map_lots.paquets_manquants(3, [2, 0, 1]))
    check("un manque", [1], map_lots.paquets_manquants(3, [0, 2]))
    check("aucun arrivé", [0, 1], map_lots.paquets_manquants(2, []))
    check("paquet hors plage ignoré", [1], map_lots.paquets_manquants(2, [0, 5]))


if __name__ == "__main__":
    test_lot_valide()
    test_import_id_et_table()
    test_cle_de_valeur()
    test_nombre_de()
    test_profil_nomenclature_et_nombres()
    test_profil_distinctes_tronquees()
    test_profil_valeurs_non_modalites()
    test_paquets_manquants()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
