#!/usr/bin/env python3
"""
Tests des fonctions pures de `endpoints/buildings/` (aucun accès DB, aucun
appel réseau exercé) :

- `bat_remove.py::parse_bat_ids` (lignes ~37-58) — parsing/dédoublonnage des
  ids SQL à supprimer, depuis les deux paramètres de requête `bat_id`/`bat_ids`.
- `api_dpe_tertiaire.py::get_bbox`/`levenshtein`/`find_best_dpe_by_address`
  (lignes 58-109) — calcul de boîte englobante géographique, distance
  d'édition, et matching flou d'adresse contre un jeu de résultats DPE.
- `api_bdnb_unit.py::find` (lignes 14-28) — recherche récursive d'une clé
  dans un JSON imbriqué (dict/liste) renvoyé par l'API BDNB.

Bootstrap Django nécessaire (contrairement à `../../test_batiments_pure.py`) :
les TROIS fichiers ciblés importent au niveau module `rest_framework.decorators
.api_view` et `drf_yasg.utils.swagger_auto_schema`/`drf_yasg.openapi`, exactement
comme `endpoints/real_performances/rp_analysis_run.py`
(cf. `test_rp_analysis_run.py`, même justification). `bat_remove.py` importe en
outre `Utils.autorized.autorization`, qui touche `django.core.cache.cache` et
`django.db.connection` — inertes tant qu'aucune requête n'est exécutée, mais
qui nécessitent Django configuré pour s'importer proprement.

Suit la convention du dépôt (script autonome, `check`/`check_close` empilant
dans `failures`, `sys.exit(1)` final).

Hors périmètre, volontairement non testé ici (accès DB et/ou réseau réels) :
`remove_batiment`, `get_batiment_dpe_tertiaire_unit`, `get_unique_dpe`,
`get_batiment_bdnb_unit` — les vues elles-mêmes, qui enchaînent
`database(...)` et `requests.get(...)`.

Exécution : `python test_buildings_pure.py` depuis ce dossier.
"""
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..', '..', '..')))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "pyabcd.settings")
import django  # noqa: E402
django.setup()  # noqa: E402

from pyabcd.api.v1.endpoints.buildings import bat_remove  # noqa: E402
from pyabcd.api.v1.endpoints.buildings import api_dpe_tertiaire as dpe  # noqa: E402
from pyabcd.api.v1.endpoints.buildings import api_bdnb_unit as bdnb  # noqa: E402
from pyabcd.api.v1.Utils.Text import simplify  # noqa: E402

failures = []


def check(desc, expected, actual):
    if expected != actual:
        failures.append(f"{desc}: attendu {expected!r}, obtenu {actual!r}")


def check_close(desc, expected, actual, tol=1e-6):
    if actual is None or abs(actual - expected) > tol:
        failures.append(f"{desc}: attendu {expected!r} (±{tol}), obtenu {actual!r}")


# ===========================================================================
# bat_remove.parse_bat_ids(raw_single, raw_multiple) — bat_remove.py:37-58
#   raw_values = split(raw_multiple, ',') puis raw_single ajouté À LA SUITE ;
#   chaque valeur strip()ée, les vides ignorées, int() tenté ; une seule
#   valeur non convertible fait échouer TOUT l'appel (retourne None, pas une
#   liste partielle) ; dédoublonnage en conservant le premier ordre rencontré.
# ===========================================================================

def test_parse_bat_ids_un_seul_id_bat_id():
    print("--- parse_bat_ids: un seul id via bat_id ---")
    check("bat_id='5' seul -> [5]", [5], bat_remove.parse_bat_ids("5", None))


def test_parse_bat_ids_plusieurs_ids_bat_ids():
    print("--- parse_bat_ids: plusieurs ids via bat_ids (séparés par virgule) ---")
    check("bat_ids='1,2,3' -> [1,2,3]", [1, 2, 3], bat_remove.parse_bat_ids(None, "1,2,3"))


def test_parse_bat_ids_doublon_entre_les_deux_parametres():
    """bat_ids est traité en premier (raw_values.extend puis .append) : un id
    déjà vu dans bat_ids et répété dans bat_id est ignoré au second passage,
    l'ordre d'apparition initial (celui de bat_ids) est conservé."""
    print("--- parse_bat_ids: doublon entre bat_id et bat_ids -> dédoublonné, ordre conservé ---")
    check("bat_ids='1,2,3' + bat_id='2' -> [1,2,3] (2 pas répété)",
          [1, 2, 3], bat_remove.parse_bat_ids("2", "1,2,3"))


def test_parse_bat_ids_valeurs_vides_ou_absentes():
    print("--- parse_bat_ids: valeurs vides/absentes ---")
    check("les deux absents (None,None) -> [] (pas None)", [], bat_remove.parse_bat_ids(None, None))
    check("les deux vides ('','') -> []", [], bat_remove.parse_bat_ids("", ""))
    check("virgules consécutives dans bat_ids ('1,,3') -> valeur vide ignorée",
          [1, 3], bat_remove.parse_bat_ids(None, "1,,3"))


def test_parse_bat_ids_espaces_autour_des_valeurs():
    print("--- parse_bat_ids: espaces autour des valeurs strip()és avant int() ---")
    check("bat_id=' 7 ' -> [7]", [7], bat_remove.parse_bat_ids(" 7 ", None))
    check("bat_ids='1, 2 ,3' -> [1,2,3]", [1, 2, 3], bat_remove.parse_bat_ids(None, "1, 2 ,3"))


def test_parse_bat_ids_valeur_non_numerique_annule_tout():
    """Une seule valeur non convertible fait échouer l'appel ENTIER (return
    None immédiat dans la boucle) : les valeurs valides déjà rencontrées
    avant elle ('1') ne sont PAS renvoyées partiellement."""
    print("--- parse_bat_ids: une valeur non numérique -> None (pas de liste partielle) ---")
    check("bat_ids='1,abc,3' -> None (échec total, pas [1])",
          None, bat_remove.parse_bat_ids(None, "1,abc,3"))
    check("bat_id='abc' seul -> None", None, bat_remove.parse_bat_ids("abc", None))


# ===========================================================================
# api_dpe_tertiaire.get_bbox(lat, lon, delta_m) — api_dpe_tertiaire.py:58-62
#   delta_deg_lat = delta_m / 111000.0
#   delta_deg_lon = delta_m / (111000.0 * cos(radians(lat)))
#   bbox = [lon-delta_deg_lon, lat-delta_deg_lat, lon+delta_deg_lon, lat+delta_deg_lat]
# ===========================================================================

def test_get_bbox_equateur_cos_1():
    """lat=0 -> cos(0)=1 exactement : delta_deg_lat == delta_deg_lon == delta_m/111000."""
    print("--- get_bbox: latitude 0 (cos=1), delta_m=111000 -> delta de 1° dans les deux axes ---")
    bbox = dpe.get_bbox(0.0, 0.0, 111000.0)
    check_close("lon_min = 0 - 1.0", -1.0, bbox[0])
    check_close("lat_min = 0 - 1.0", -1.0, bbox[1])
    check_close("lon_max = 0 + 1.0", 1.0, bbox[2])
    check_close("lat_max = 0 + 1.0", 1.0, bbox[3])


def test_get_bbox_latitude_60_cos_un_demi():
    """lat=60° -> cos(60°) = 0.5 exactement (valeur trigonométrique connue) :
    avec delta_m=55500 (= 111000*0.5), delta_deg_lat=0.5 et
    delta_deg_lon = 55500/(111000*0.5) = 1.0 — l'écart en longitude est
    doublé par rapport à l'écart en latitude, comme attendu loin de
    l'équateur."""
    print("--- get_bbox: latitude 60° (cos=0.5) -> delta_deg_lon = 2x delta_deg_lat ---")
    bbox = dpe.get_bbox(60.0, 10.0, 55500.0)
    check_close("lon_min = 10 - 1.0 = 9.0", 9.0, bbox[0])
    check_close("lat_min = 60 - 0.5 = 59.5", 59.5, bbox[1])
    check_close("lon_max = 10 + 1.0 = 11.0", 11.0, bbox[2])
    check_close("lat_max = 60 + 0.5 = 60.5", 60.5, bbox[3])


def test_get_bbox_latitude_negative_symetrie_cosinus():
    """cos étant pair, cos(-60°) == cos(60°) == 0.5 : même delta_deg_lon que
    pour lat=60°, seule la position du centre change."""
    print("--- get_bbox: latitude négative -60° -> même delta_deg_lon que +60° (cos pair) ---")
    bbox = dpe.get_bbox(-60.0, 10.0, 55500.0)
    check_close("lon_min = 10 - 1.0 = 9.0", 9.0, bbox[0])
    check_close("lat_min = -60 - 0.5 = -60.5", -60.5, bbox[1])
    check_close("lon_max = 10 + 1.0 = 11.0", 11.0, bbox[2])
    check_close("lat_max = -60 + 0.5 = -59.5", -59.5, bbox[3])


# ===========================================================================
# api_dpe_tertiaire.levenshtein(a, b) — distance d'édition classique
# (insertion/suppression/substitution, coût 1 chacune), api_dpe_tertiaire.py:79-95
# ===========================================================================

def test_levenshtein_chaines_identiques():
    print("--- levenshtein: chaînes identiques -> 0 (court-circuit a==b) ---")
    check("'' == '' -> 0", 0, dpe.levenshtein("", ""))
    check("'paris' == 'paris' -> 0", 0, dpe.levenshtein("paris", "paris"))


def test_levenshtein_une_chaine_vide():
    print("--- levenshtein: une chaîne vide -> longueur de l'autre ---")
    check("'' vs 'abc' -> 3", 3, dpe.levenshtein("", "abc"))
    check("'abc' vs '' -> 3", 3, dpe.levenshtein("abc", ""))


def test_levenshtein_kitten_sitting():
    """Cas manuel classique : kitten -> sitting = 3
    (k->s substitution, e->i substitution, insertion finale de 'g')."""
    print("--- levenshtein: 'kitten'/'sitting' = 3 (cas de référence classique) ---")
    check("kitten/sitting -> 3", 3, dpe.levenshtein("kitten", "sitting"))
    check("symétrique : sitting/kitten -> 3", 3, dpe.levenshtein("sitting", "kitten"))


def test_levenshtein_adresse_un_caractere_de_difference():
    """Cas réaliste : deux adresses simplifiées ne différant que par le
    numéro de rue ('2' vs '4' à la même position) -> distance 1."""
    print("--- levenshtein: adresses simplifiées différant d'un seul chiffre ---")
    check("'12ruedelapaix'/'14ruedelapaix' -> 1", 1, dpe.levenshtein("12ruedelapaix", "14ruedelapaix"))


def test_levenshtein_insertion_simple():
    print("--- levenshtein: une insertion -> distance 1 ---")
    check("'chat'/'chats' -> 1", 1, dpe.levenshtein("chat", "chats"))


# ===========================================================================
# api_dpe_tertiaire.find_best_dpe_by_address(results, adresse, commune,
# simplify_func, seuil=10) — api_dpe_tertiaire.py:97-109 : construit
# cible = simplify_func(adresse)+simplify_func(commune), prend le candidat de
# score minimal (comparaison stricte '<', donc le PREMIER en cas d'égalité),
# et ne le renvoie que si son score <= seuil.
# ===========================================================================

def _norm(s):
    """simplify_func délibérément simple (minuscule + espaces retirés) pour
    des distances calculables à la main sans reproduire la table de
    conversion chiffres->lettres de simplify()."""
    return s.lower().replace(" ", "")


def test_find_best_dpe_choisit_le_score_minimal():
    print("--- find_best_dpe_by_address: choisit le candidat de distance minimale ---")
    results = [
        {"id": "A", "geo_adresse": "10 Rue de la Paix"},   # vs cible "12ruedelapaix" -> distance 1
        {"id": "B", "geo_adresse": "12 Rue de la Paix"},    # match exact -> distance 0
        {"id": "C", "geo_adresse": "15 Avenue Foch"},       # très différent
    ]
    best = dpe.find_best_dpe_by_address(results, "12 Rue de la Paix", "", _norm)
    check("le candidat B (distance 0) est choisi", "B", best["id"] if best else None)


def test_find_best_dpe_egalite_de_score_garde_le_premier():
    """Comparaison stricte `score < best_score` (pas `<=`) : en cas d'égalité,
    le PREMIER candidat rencontré dans `results` reste le meilleur — un
    comportement à connaître si `results` n'est pas trié par pertinence."""
    print("--- find_best_dpe_by_address: égalité de score -> le premier candidat gagne ---")
    results = [
        {"id": 1, "geo_adresse": "abd"},  # distance à "abc" = 1
        {"id": 2, "geo_adresse": "abe"},  # distance à "abc" = 1 aussi
    ]
    best = dpe.find_best_dpe_by_address(results, "abc", "", lambda s: s, seuil=10)
    check("id=1 (premier) gagne malgré l'égalité de score avec id=2", 1, best["id"] if best else None)


def test_find_best_dpe_rejet_au_dela_du_seuil():
    print("--- find_best_dpe_by_address: meilleur score au-delà du seuil -> None ---")
    results = [{"id": "A", "geo_adresse": "10 Rue de la Paix"}]  # distance 1 à "12ruedelapaix"
    best = dpe.find_best_dpe_by_address(results, "12 Rue de la Paix", "", _norm, seuil=0)
    check("distance 1 > seuil 0 -> aucun candidat retenu (None)", None, best)


def test_find_best_dpe_aucun_candidat():
    print("--- find_best_dpe_by_address: liste de résultats vide -> None ---")
    best = dpe.find_best_dpe_by_address([], "12 Rue de la Paix", "Paris", _norm)
    check("results=[] -> None (best_score jamais initialisé)", None, best)


def test_find_best_dpe_avec_le_vrai_simplify_adresse_reelle():
    """Intégration avec le simplify_func réellement utilisé par
    api_dpe_tertiaire.py (`find_best_dpe_by_address(results, adresse, commune,
    simplify)`, ligne 215/231) : simplify() traduit aussi les chiffres du
    numéro de rue en mots français par défaut (num=False, cf. Utils/Text.py),
    mais cette conversion est appliquée IDENTIQUEMENT des deux côtés (adresse
    saisie et geo_adresse candidate), donc un match exact reste un match
    exact malgré la transformation. simplify('10 Rue De La Paix Paris') =
    simplify('10 Rue De La Paix') + simplify(' Paris') caractère par
    caractère (les espaces sont abandonnés, sans effet de bord entre les
    deux sous-chaînes) = 'unzeroruedelapaix' + 'paris'."""
    print("--- find_best_dpe_by_address: avec le vrai simplify() (conversion chiffres->mots) ---")
    cible_calculee_a_la_main = "unzeroruedelapaixparis"
    check("simplify('10 Rue De La Paix')+simplify('Paris') == cible calculée à la main",
          cible_calculee_a_la_main, simplify("10 Rue De La Paix") + simplify("Paris"))
    results = [{"id": "X", "geo_adresse": "10 Rue De La Paix Paris"}]
    best = dpe.find_best_dpe_by_address(results, "10 Rue De La Paix", "Paris", simplify)
    check("adresse+commune simplifiées correspondent exactement à geo_adresse simplifiée",
          "X", best["id"] if best else None)


# ===========================================================================
# api_bdnb_unit.find(elem, key2) — recherche récursive en profondeur
# (parcours des clés d'un dict, puis des éléments d'une liste), api_bdnb_unit.py:14-28.
#   - si key2 est une clé DIRECTE de elem (dict) : renvoie elem[key2]
#     IMMÉDIATEMENT, même si cette valeur est None (court-circuite toute
#     recherche plus profonde dans les AUTRES clés du même dict) ;
#   - sinon, parcourt les clés (dict) ou éléments (liste) dans leur ordre et
#     renvoie le PREMIER résultat non-None trouvé en profondeur (pas tous) ;
#   - renvoie None si rien n'est trouvé, ou si elem n'est ni dict ni liste.
# ===========================================================================

def test_find_cle_a_plusieurs_niveaux_listes_de_dicts():
    """Structure réaliste multi-niveaux façon réponse BDNB (features en
    liste de dicts, clé cherchée plusieurs niveaux plus bas dans une AUTRE
    branche que 'features')."""
    print("--- find: clé trouvée en profondeur, à travers une liste de dicts ---")
    data = {
        "features": [
            {"properties": {"id": "BG1", "score": 10}},
        ],
        "meta": {
            "count": 1,
            "info": {"source": "BDNB", "annee_construction": 1990},
        },
    }
    check("'annee_construction' trouvée dans meta.info (branche 'features' épuisée sans match)",
          1990, bdnb.find(data, "annee_construction"))


def test_find_cle_absente():
    print("--- find: clé absente de toute la structure -> None ---")
    data = {"a": {"b": [1, 2, {"c": 3}]}}
    check("clé inexistante -> None", None, bdnb.find(data, "cle_qui_nexiste_pas"))


def test_find_premiere_occurrence_seulement_parmi_plusieurs():
    """Deux branches distinctes portent la même clé 'id' : find() ne renvoie
    QUE la première rencontrée dans l'ordre d'itération du dict (branche 'a'
    avant 'b'), jamais toutes les occurrences ni la dernière."""
    print("--- find: plusieurs occurrences de la clé -> seule la première (ordre d'itération) est rendue ---")
    data = {"a": {"id": 111}, "b": {"id": 222}}
    check("branche 'a' (premier k itéré) gagne sur 'b'", 111, bdnb.find(data, "id"))


def test_find_valeur_none_directe_court_circuite_une_branche_soeur():
    """Découverte notable en lisant le code : si `key2` est une clé DIRECTE
    d'un dict avec une valeur None, `find` renvoie None IMMÉDIATEMENT pour ce
    dict — sans continuer vers une clé sœur ('nested') qui contient pourtant
    une correspondance valide plus bas. La présence explicite de la clé avec
    une valeur nulle masque donc un match plus profond dans la MÊME branche."""
    print("--- find: clé présente avec valeur None -> court-circuite, masque un match sœur plus profond ---")
    data = {
        "outer": {
            "target": None,
            "nested": {"target": "found_me"},
        }
    }
    check("'target':None au niveau 'outer' masque 'nested.target' -> None (pas 'found_me')",
          None, bdnb.find(data, "target"))


def test_find_liste_de_dicts_premier_element_gagne():
    print("--- find: liste de dicts -> premier élément correspondant gagne, les suivants ignorés ---")
    data = {"items": [{"k": 1}, {"k": 2}]}
    check("premier item de la liste ({'k':1}) gagne", 1, bdnb.find(data, "k"))


def test_find_liste_de_scalaires_sans_correspondance():
    print("--- find: liste de scalaires (aucun dict/liste imbriqué) -> None ---")
    check("liste de scalaires -> None", None, bdnb.find([1, 2, 3], "id"))


def test_find_elem_racine_ni_dict_ni_liste():
    print("--- find: elem racine n'est ni un dict ni une liste -> None (cas de base) ---")
    check("find(42, 'id') -> None", None, bdnb.find(42, "id"))
    check("find('texte', 'id') -> None", None, bdnb.find("texte", "id"))


if __name__ == "__main__":
    test_parse_bat_ids_un_seul_id_bat_id()
    test_parse_bat_ids_plusieurs_ids_bat_ids()
    test_parse_bat_ids_doublon_entre_les_deux_parametres()
    test_parse_bat_ids_valeurs_vides_ou_absentes()
    test_parse_bat_ids_espaces_autour_des_valeurs()
    test_parse_bat_ids_valeur_non_numerique_annule_tout()

    test_get_bbox_equateur_cos_1()
    test_get_bbox_latitude_60_cos_un_demi()
    test_get_bbox_latitude_negative_symetrie_cosinus()

    test_levenshtein_chaines_identiques()
    test_levenshtein_une_chaine_vide()
    test_levenshtein_kitten_sitting()
    test_levenshtein_adresse_un_caractere_de_difference()
    test_levenshtein_insertion_simple()

    test_find_best_dpe_choisit_le_score_minimal()
    test_find_best_dpe_egalite_de_score_garde_le_premier()
    test_find_best_dpe_rejet_au_dela_du_seuil()
    test_find_best_dpe_aucun_candidat()
    test_find_best_dpe_avec_le_vrai_simplify_adresse_reelle()

    test_find_cle_a_plusieurs_niveaux_listes_de_dicts()
    test_find_cle_absente()
    test_find_premiere_occurrence_seulement_parmi_plusieurs()
    test_find_valeur_none_directe_court_circuite_une_branche_soeur()
    test_find_liste_de_dicts_premier_element_gagne()
    test_find_liste_de_scalaires_sans_correspondance()
    test_find_elem_racine_ni_dict_ni_liste()

    print()
    if failures:
        print(f"❌ {len(failures)} échec(s) :")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("✅ Toutes les vérifications sont passées")
