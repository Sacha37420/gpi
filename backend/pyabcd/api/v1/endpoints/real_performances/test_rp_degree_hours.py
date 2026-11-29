#!/usr/bin/env python3
"""
Tests de `_compute_degree_hours` (rp_degree_hours.py:40-93) — intégration
trapézoïdale/triangulaire des degrés-heures de chauffage/refroidissement.

Suit la convention du dépôt pour ce type de vérification (script autonome
avec assertions accumulées, cf. Excel/test_formula_tree_builder.py,
Excel/sql_compiler/test_sql_compiler.py) plutôt qu'un framework de test non
mis en place dans ce projet.

`rp_degree_hours.py` importe des décorateurs DRF au niveau module
(`@api_view`), d'où le bootstrap Django ci-dessous — comme dans
sql_compiler/test_sql_compiler.py. Aucun test ici n'accède cependant à la
base : `_compute_degree_hours` est une fonction pure (liste de
(datetime, float) en entrée, dict en sortie), et c'est la seule testée.

Toutes les valeurs de température et de durée sont choisies pour que le
calcul se vérifie à la main : les diviseurs (high - low) valent 6 ou 8 dans
tous les cas de franchissement, ce qui donne des résultats exacts en
virgule flottante binaire (pas d'arrondi à tolérer).

Exécution : `python test_rp_degree_hours.py` depuis ce dossier.
"""
import datetime
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

import importlib  # noqa: E402

# Par importlib : le paquet `real_performances` réexporte la vue sous le nom de
# son module, et `from … import rp_degree_hours` rendait la FONCTION.
dh = importlib.import_module('pyabcd.api.v1.endpoints.real_performances.rp_degree_hours')

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def _dt(y, m, d, h=0, mi=0):
    return datetime.datetime(y, m, d, h, mi)


# ---------------------------------------------------------------------------
# Chauffage (mode='heating') : dh = max(0, t_ref - T)
# ---------------------------------------------------------------------------

def test_trapeze_segment_entierement_froid():
    """Segment entier sous t_ref (nuit d'hiver, 5°C -> 9°C sur 6h, t_ref=19°C).

    Trapèze : dh = (t_ref - (low+high)/2) * duree_h = (19 - 7) * 6 = 72.0
    """
    readings = [(_dt(2024, 1, 15, 0), 5.0), (_dt(2024, 1, 15, 6), 9.0)]
    result = dh._compute_degree_hours(readings, t_ref=19.0, mode='heating')
    check("trapèze froid: total_dh", 72.0, result['total_dh'])
    check("trapèze froid: répartition mensuelle", {'2024-01': 72.0}, result['monthly'])


def test_triangle_franchissement_chauffage():
    """Segment qui franchit t_ref (15°C -> 23°C sur 4h, t_ref=19°C).

    Triangle sur la portion froide :
    dh = (t_ref - low)^2 / (high - low) * duree_h / 2
       = (19 - 15)^2 / (23 - 15) * 4 / 2 = 16 / 8 * 2 = 4.0
    """
    readings = [(_dt(2024, 4, 15, 6), 15.0), (_dt(2024, 4, 15, 10), 23.0)]
    result = dh._compute_degree_hours(readings, t_ref=19.0, mode='heating')
    check("triangle chauffage: total_dh", 4.0, result['total_dh'])
    check("triangle chauffage: répartition mensuelle", {'2024-04': 4.0}, result['monthly'])


def test_nul_segment_entierement_chaud_en_chauffage():
    """Segment entier au-dessus de t_ref (22°C -> 25°C) : aucune contribution.

    Le mois reste présent, à 0 : il a été MESURÉ, et rien n'y était à chauffer.
    Ce n'est pas « pas de mesure » — l'omettre ferait sortir la sonde des sondes
    retenues par la projection transversale, et le minimum comme la moyenne du
    bâtiment ne porteraient plus que sur les sondes froides."""
    readings = [(_dt(2024, 7, 1, 12), 22.0), (_dt(2024, 7, 1, 18), 25.0)]
    result = dh._compute_degree_hours(readings, t_ref=19.0, mode='heating')
    check("chauffage hors saison: total_dh nul", 0.0, result['total_dh'])
    check("chauffage hors saison: le mois mesuré reste, à zéro", {'2024-07': 0.0}, result['monthly'])


# ---------------------------------------------------------------------------
# Refroidissement (mode='cooling') : dh = max(0, T - t_ref)
# ---------------------------------------------------------------------------

def test_trapeze_segment_entierement_chaud():
    """Segment entier au-dessus de t_ref (28°C -> 32°C sur 4h, t_ref=26°C).

    Trapèze : dh = ((low+high)/2 - t_ref) * duree_h = (30 - 26) * 4 = 16.0
    """
    readings = [(_dt(2024, 7, 15, 12), 28.0), (_dt(2024, 7, 15, 16), 32.0)]
    result = dh._compute_degree_hours(readings, t_ref=26.0, mode='cooling')
    check("trapèze chaud: total_dh", 16.0, result['total_dh'])
    check("trapèze chaud: répartition mensuelle", {'2024-07': 16.0}, result['monthly'])


def test_triangle_franchissement_refroidissement():
    """Segment qui franchit t_ref (24°C -> 32°C sur 4h, t_ref=26°C).

    Triangle sur la portion chaude :
    dh = (high - t_ref)^2 / (high - low) * duree_h / 2
       = (32 - 26)^2 / (32 - 24) * 4 / 2 = 36 / 8 * 2 = 9.0
    """
    readings = [(_dt(2024, 7, 20, 13), 24.0), (_dt(2024, 7, 20, 17), 32.0)]
    result = dh._compute_degree_hours(readings, t_ref=26.0, mode='cooling')
    check("triangle refroidissement: total_dh", 9.0, result['total_dh'])
    check("triangle refroidissement: répartition mensuelle", {'2024-07': 9.0}, result['monthly'])


# ---------------------------------------------------------------------------
# Règle métier non évidente : l'attribution mensuelle se fait sur le mois du
# relevé de DÉPART (dt1), jamais réparti au prorata (rp_degree_hours.py:87).
# ---------------------------------------------------------------------------

def test_attribution_mensuelle_sur_le_mois_de_depart():
    """Même segment que le premier test (72.0 dh), mais à cheval sur janvier/février.

    31 janvier 20h -> 1er février 2h (6h, 5°C -> 9°C, t_ref=19°C) : le calcul
    est identique (72.0), mais tout est compté sur '2024-01', rien sur
    '2024-02', même si l'essentiel du segment tombe après minuit.
    """
    readings = [(_dt(2024, 1, 31, 20), 5.0), (_dt(2024, 2, 1, 2), 9.0)]
    result = dh._compute_degree_hours(readings, t_ref=19.0, mode='heating')
    check("chevauchement de mois: total_dh inchangé", 72.0, result['total_dh'])
    check("chevauchement de mois: tout attribué au mois de départ",
          {'2024-01': 72.0}, result['monthly'])


def test_agregation_plusieurs_segments_meme_mois():
    """Une demi-journée d'hiver en 4 relevés (3 segments de 6h), t_ref=19°C.

    5°C -> 9°C -> 13°C -> 9°C, tous sous t_ref donc 3 trapèzes :
      segment 1 (5->9)  : (19-7)*6  = 72.0
      segment 2 (9->13) : (19-11)*6 = 48.0
      segment 3 (13->9) : (19-11)*6 = 48.0   (low=9, high=13 après réordonnancement)
    total = 168.0, tout en janvier (les 3 dt1 sont le même jour).
    """
    readings = [
        (_dt(2024, 1, 10, 0), 5.0),
        (_dt(2024, 1, 10, 6), 9.0),
        (_dt(2024, 1, 10, 12), 13.0),
        (_dt(2024, 1, 10, 18), 9.0),
    ]
    result = dh._compute_degree_hours(readings, t_ref=19.0, mode='heating')
    check("agrégation 3 segments: total_dh", 168.0, result['total_dh'])
    check("agrégation 3 segments: un seul mois", {'2024-01': 168.0}, result['monthly'])


def test_moins_de_deux_releves():
    """Un seul relevé : aucun segment à intégrer (rp_degree_hours.py:48-49)."""
    readings = [(_dt(2024, 1, 1, 0), 10.0)]
    result = dh._compute_degree_hours(readings, t_ref=19.0, mode='heating')
    check("un seul relevé: total_dh nul", 0.0, result['total_dh'])
    check("un seul relevé: monthly vide", {}, result['monthly'])


if __name__ == "__main__":
    test_trapeze_segment_entierement_froid()
    test_triangle_franchissement_chauffage()
    test_nul_segment_entierement_chaud_en_chauffage()
    test_trapeze_segment_entierement_chaud()
    test_triangle_franchissement_refroidissement()
    test_attribution_mensuelle_sur_le_mois_de_depart()
    test_agregation_plusieurs_segments_meme_mois()
    test_moins_de_deux_releves()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
