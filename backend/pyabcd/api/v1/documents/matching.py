"""
Rattacher une extraction à un bâtiment du parc — déterministe, sans IA.

Déplacé depuis `endpoints/mistral/mistral_pdf_process.py` sans changement de
comportement, pour que les chemins Mistral et Albert partagent une seule
implémentation. `mistral_pdf_process.py` réimporte ces fonctions sous leurs
anciens noms privés : `test_mistral_pure.py` les atteint par `mpp._levenshtein`
et consorts, et continue de les trouver.

**Rien ici ne passe par un modèle, et c'est le point.** Décider à quel
bâtiment une extraction s'applique, c'est décider où la donnée sera écrite.
Une distance d'édition pondérée est relisible, rejouable, et son score
s'affiche ; un appariement par modèle ne le serait pas. Le repli flou rend
d'ailleurs `distance_score`, précisément pour que l'utilisateur voie de quelle
qualité est la correspondance qu'on lui propose.
"""

import unicodedata

from .fields import admin_names

# Repli "flou" (distance d'édition) quand aucun palier de resolve_building ne matche :
# la Commune pèse toujours COMMUNE_WEIGHT sur un total TOTAL_WEIGHT, quel que soit le
# palier ; les autres champs du palier (Nom établissement / Adresse) se partagent
# équitablement le reste (poids "écrasant" donné à la Commune).
FUZZY_COMMUNE_WEIGHT = 0.6
FUZZY_TOTAL_WEIGHT = 1.0
FUZZY_MATCH_MAX_CANDIDATES = 5000  # borne de sécurité sur le nombre de bâtiments comparés
# Sans Commune, plus rien ne pondère la comparaison : le meilleur candidat n'est
# retenu que s'il est réellement proche, et non simplement le moins éloigné.
FUZZY_SANS_COMMUNE_MAX_DISTANCE = 0.2


def search_bat_ids(group, filters, limit=50):
    """Recherche des bâtiments correspondant à des filtres ILIKE (mécanisme 'search' existant)."""
    if not filters:
        return []
    return group.get_bats_id(offset=0, limit=limit, mainFilter=filters, subFilter=[])


def get_admin_values(group, bat_id, admin_field_names):
    """Récupère les valeurs des champs de l'évaluation administrative pour un bâtiment."""
    result = group.get_values(bats_ids=[bat_id], param_names=admin_field_names, prioritize_indicators=False)
    row = (result.get("reponse") or [[]])[0]
    return {
        name: row[i] for i, name in enumerate(admin_field_names)
        if i < len(row) and row[i] not in (None, "")
    }


def _exact(field, value):
    # Égalité stricte : un ILIKE sur « S10 » attraperait aussi « S105 ».
    return {"filter_name": field, "filter_value": [value], "filter_type": "exact"}


def _search(field, value):
    return {"filter_name": field, "filter_value": [value], "filter_type": "search"}


def _identifier_tiers(triplets, name, adresse):
    """Paliers fondés sur les identifiants lus dans le document."""
    tiers = []
    for triplet in triplets or []:
        site = str(triplet.get("id_site") or "").strip()
        batiment = str(triplet.get("id_batiment") or "").strip()
        section = str(triplet.get("id_section") or "").strip()
        f_site, f_bat, f_section = (
            _exact("Id Site", site), _exact("Id Batiment", batiment), _exact("Id Section", section)
        )
        if site and batiment and section:
            tiers.append(("triplet", [f_site, f_bat, f_section]))
        if site and batiment:
            tiers.append(("site_batiment", [f_site, f_bat]))
        if batiment and section:
            tiers.append(("batiment_section", [f_bat, f_section]))
        if batiment:
            tiers.append(("batiment", [f_bat]))
        if section:
            tiers.append(("section", [f_section]))
        if site and name:
            tiers.append(("site_nom", [f_site, _search("Nom établissement", name)]))
        if site and adresse:
            tiers.append(("site_adresse", [f_site, _search("Adresse", adresse)]))
        if site:
            tiers.append(("site", [f_site]))
    return tiers


def resolve_building(group, values, kind_id_admin, triplets=()):
    """
    Tente d'identifier le bâtiment correspondant au document traité, en essayant les
    combinaisons suivantes, de la plus fiable à la moins fiable, et en s'arrêtant à la
    première qui donne une correspondance unique :
      1. les identifiants lus dans le document (égalité stricte), du triplet complet au
         site seul, le site pouvant être précisé par le nom ou l'adresse ;
      2. Nom établissement + Adresse + Commune, Nom + Commune, Adresse + Commune ;
      3. sans Commune : Nom + Adresse, Nom seul, Adresse seule (recherche ILIKE).
    **Un site trouvé borne la recherche** : s'il compte plusieurs bâtiments que rien ne
    départage, le résultat est "ambiguous", plutôt qu'un bâtiment d'un autre site qui
    porterait un nom voisin.
    Si rien n'aboutit, c'est à l'utilisateur de faire le rapprochement manuellement
    (status "ambiguous" ou "no_match").
    """
    name = (values.get("Nom établissement") or "").strip()
    adresse = (values.get("Adresse") or "").strip()
    commune = (values.get("Commune") or "").strip()

    f_name, f_adresse, f_commune = (
        _search("Nom établissement", name), _search("Adresse", adresse), _search("Commune", commune)
    )
    tiers = _identifier_tiers(triplets, name, adresse)
    if name and adresse and commune:
        tiers.append(("nom_adresse_commune", [f_name, f_adresse, f_commune]))
    if name and commune:
        tiers.append(("nom_commune", [f_name, f_commune]))
    if adresse and commune:
        tiers.append(("adresse_commune", [f_adresse, f_commune]))
    if name and adresse:
        tiers.append(("nom_adresse", [f_name, f_adresse]))
    if name:
        tiers.append(("nom", [f_name]))
    if adresse:
        tiers.append(("adresse", [f_adresse]))

    bat_ids, strategy = [], "none"
    for strat_name, filters in tiers:
        found = search_bat_ids(group, filters)
        if len(found) == 1:
            bat_ids, strategy = found, strat_name
            break
        if found and not bat_ids:
            bat_ids, strategy = found, strat_name
        if found and strat_name == "site":
            break

    if len(bat_ids) == 1:
        names = admin_names(kind_id_admin)
        return {
            "status": "matched",
            "strategy": strategy,
            "candidates_count": 1,
            "bat_id": bat_ids[0],
            "admin_values": get_admin_values(group, bat_ids[0], names),
        }
    if len(bat_ids) > 1:
        return {"status": "ambiguous", "strategy": strategy, "candidates_count": len(bat_ids)}
    return {"status": "no_match", "strategy": "none", "candidates_count": 0}


def normalize_for_distance(text):
    """Minuscules + suppression des accents (translittération), pour une distance d'édition
    qui ne pénalise pas une simple variation de casse/accent entre OCR et base."""
    text = unicodedata.normalize("NFKD", (text or "").strip().lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def levenshtein(a, b):
    """Distance d'édition (Levenshtein) classique, implémentation itérative O(len(a)*len(b))."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i] + [0] * len(b)
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return prev[-1]


def normalized_distance(a, b):
    """Distance de Levenshtein normalisée dans [0, 1] (0 = identique)."""
    na, nb = normalize_for_distance(a), normalize_for_distance(b)
    if not na and not nb:
        return 0.0
    return levenshtein(na, nb) / max(len(na), len(nb), 1)


def weighted_distance(other_pairs, commune_pair=None):
    """
    Distance pondérée pour un palier donné : other_pairs est la liste des couples
    (valeur extraite, valeur candidate) pour Nom établissement et/ou Adresse (1 ou 2
    éléments selon le palier), commune_pair le couple correspondant pour Commune.
    La Commune pèse toujours FUZZY_COMMUNE_WEIGHT ; les autres champs se partagent
    équitablement FUZZY_TOTAL_WEIGHT - FUZZY_COMMUNE_WEIGHT. Sans Commune, c'est la
    moyenne des autres champs.
    """
    if commune_pair is None:
        return sum(normalized_distance(*pair) for pair in other_pairs) / len(other_pairs)
    other_weight = (FUZZY_TOTAL_WEIGHT - FUZZY_COMMUNE_WEIGHT) / len(other_pairs)
    total = FUZZY_COMMUNE_WEIGHT * normalized_distance(*commune_pair)
    for pair in other_pairs:
        total += other_weight * normalized_distance(*pair)
    return total


def fuzzy_resolve_building(group, values, kind_id_admin):
    """
    Repli quand resolve_building ne trouve aucune correspondance exacte (ILIKE) : cherche,
    parmi tous les bâtiments du groupe, celui qui minimise une distance d'édition pondérée
    aux champs extraits, calculée sur les 3 mêmes paliers que resolve_building (Nom+Adresse+
    Commune, Nom+Commune, Adresse+Commune — voir weighted_distance pour la pondération), en
    ne retenant pour chaque bâtiment que le minimum de ses distances calculables. Renvoie le
    bâtiment dont ce minimum est le plus petit sur l'ensemble du groupe. Un document peut
    ne pas citer sa commune : la comparaison porte alors sur le nom et l'adresse seuls, et
    doit rester sous FUZZY_SANS_COMMUNE_MAX_DISTANCE.
    """
    name = (values.get("Nom établissement") or "").strip()
    adresse = (values.get("Adresse") or "").strip()
    commune = (values.get("Commune") or "").strip()

    if not (name or adresse):
        return None, f"champs insuffisants (name={bool(name)}, adresse={bool(adresse)}, commune={bool(commune)})"

    field_names = ["Id_Site", "Id_Batiment", "Id_Section", "Nom établissement", "Adresse", "Commune"]
    all_bat_ids = group.get_bats_id(offset=0, limit=FUZZY_MATCH_MAX_CANDIDATES, mainFilter=[], subFilter=[])
    if not all_bat_ids:
        return None, "aucun bâtiment dans le groupe (get_bats_id vide)"
    rows = (group.get_values(bats_ids=all_bat_ids, param_names=field_names, prioritize_indicators=False)
            .get("reponse") or [])

    best_bat_id, best_strategy, best_score = None, None, None
    candidates_with_commune = 0
    for bat_id, row in zip(all_bat_ids, rows):
        cand = dict(zip(field_names, row))
        cand_commune = str(cand.get("Commune") or "")
        if cand_commune:
            candidates_with_commune += 1
        elif commune:
            continue
        cand_name = str(cand.get("Nom établissement") or "")
        cand_adresse = str(cand.get("Adresse") or "")

        tiers = []
        if name and adresse:
            tiers.append(("nom_adresse_commune", [(name, cand_name), (adresse, cand_adresse)]))
        if name:
            tiers.append(("nom_commune", [(name, cand_name)]))
        if adresse:
            tiers.append(("adresse_commune", [(adresse, cand_adresse)]))

        for strat_name, other_pairs in tiers:
            score = weighted_distance(other_pairs, (commune, cand_commune) if commune else None)
            if best_score is None or score < best_score:
                best_score, best_bat_id, best_strategy = score, bat_id, strat_name

    if best_bat_id is None:
        return None, f"{len(all_bat_ids)} bâtiment(s) dans le groupe, {candidates_with_commune} avec une Commune renseignée, aucun candidat retenu"
    if not commune and best_score > FUZZY_SANS_COMMUNE_MAX_DISTANCE:
        return None, f"sans commune, meilleur candidat trop éloigné (distance {best_score:.2f})"

    return {
        "status": "fuzzy_match",
        "strategy": best_strategy,
        "candidates_count": 1,
        "bat_id": best_bat_id,
        "distance_score": round(best_score, 4),
        "admin_values": get_admin_values(group, best_bat_id, admin_names(kind_id_admin)),
    }, None
