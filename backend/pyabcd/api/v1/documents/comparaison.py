"""
Consolider les réponses de plusieurs modèles sur un même enregistrement.

L'import documentaire interroge systématiquement plusieurs modèles sur le même
texte (`bench.extraire_tout`). Seules les valeurs qui ont passé la vérification
des citations sont comparées ; ce module leur attribue un **niveau** :

- `fiable` : au moins trois modèles répondent, tous d'accord ;
- `concordant` : au moins deux modèles d'accord, sans contradiction, l'un
  d'eux pouvant s'être abstenu ou être tombé en panne ;
- `a_relire` : une majorité contredite, ou un seul modèle qui répond ;
- `conflit` : aucune majorité.

**Le niveau décide de ce qui est proposé, pas de ce qui est vrai.** Des modèles
voisins peuvent se tromper ensemble : il mesure une concordance sur des valeurs
citées dans le document. Seuls `fiable` et `concordant` sont appliqués par
défaut ; `a_relire` attend une case cochée, et `conflit` un choix explicite.
"""

from ..albert import grounding
from . import bench

NIVEAU_FIABLE = "fiable"
NIVEAU_CONCORDANT = "concordant"
NIVEAU_A_RELIRE = "a_relire"
NIVEAU_CONFLIT = "conflit"
NIVEAUX = (NIVEAU_FIABLE, NIVEAU_CONCORDANT, NIVEAU_A_RELIRE, NIVEAU_CONFLIT)

#: Niveaux appliqués sans geste de l'utilisateur.
NIVEAUX_APPLIQUES = (NIVEAU_FIABLE, NIVEAU_CONCORDANT)

#: Réponses concordantes nécessaires pour parler de valeur fiable.
MIN_REPONSES_FIABLE = 3

#: Ordre d'affichage : ce qui demande une décision vient d'abord.
_RANG = {NIVEAU_CONFLIT: 0, NIVEAU_A_RELIRE: 1, NIVEAU_CONCORDANT: 2, NIVEAU_FIABLE: 3}


def niveau_de(classes, repondants, interroges):
    """Niveau d'un champ d'après les groupes de valeurs concordantes."""
    accord = bench._accord(classes, repondants, interroges)
    if accord == bench.ACCORD_PARTAGE:
        return NIVEAU_CONFLIT
    if accord in (bench.ACCORD_MAJORITAIRE, bench.ACCORD_UNIQUE):
        return NIVEAU_A_RELIRE
    if accord == bench.ACCORD_UNANIME and repondants >= MIN_REPONSES_FIABLE:
        return NIVEAU_FIABLE
    return NIVEAU_CONCORDANT


def consolider_part(part, modeles, fields, extraction, noms_du_parc):
    """Enregistrement rendu au front pour une part du document."""
    index = part["index"]
    extraits = extraction["extraits"]
    presents = [m for m in modeles if (index, m) in extraits]
    base = {
        "index": index,
        "pages": part.get("pages") or [],
        "intitule": part.get("intitule") or "",
        "identifiants": part.get("identifiants") or {},
        "modeles_repondants": presents,
        "match": None,
    }
    parc = set(noms_du_parc or [])

    if not presents:
        codes = extraction["echecs"].get(index) or {}
        return {
            **base,
            "statut": "erreur",
            "erreur": next(iter(codes.values()), "ALBERT_ERROR"),
            "triplets": [], "values": {}, "propositions": {}, "provenance": {},
            "comparaison": [], "rejected": [],
            "remplissage": _remplissage([], parc),
            "rattachement": {},
        }

    champs = []
    for champ in fields:
        entree = _comparer_champ(champ["name"], index, presents, extraits)
        if entree:
            champs.append(entree)
    champs.sort(key=lambda c: _RANG[c["niveau"]])

    values, propositions, provenance = {}, {}, {}
    for entree in champs:
        if entree["valeur"] is None:
            continue
        provenance[entree["champ"]] = _provenance(entree["classes"][0])
        if entree["niveau"] in NIVEAUX_APPLIQUES:
            values[entree["champ"]] = entree["valeur"]
        else:
            propositions[entree["champ"]] = entree["valeur"]

    return {
        **base,
        "statut": "ok",
        "triplets": _consolider_triplets(index, presents, extraits),
        "values": values,
        "propositions": propositions,
        "provenance": provenance,
        "comparaison": champs,
        "rejected": _rejets(index, presents, extraits, {c["champ"] for c in champs}),
        "remplissage": _remplissage(champs, parc),
        # Le rattachement peut s'appuyer sur une valeur à relire : il propose un
        # bâtiment que l'utilisateur confirme, il n'écrit rien.
        "rattachement": {**propositions, **values},
    }


def _comparer_champ(nom, index, presents, extraits):
    valeurs = {}
    for modele in presents:
        valeur = extraits[(index, modele)]["values"].get(nom)
        if valeur not in (None, ""):
            valeurs[modele] = valeur
    if not valeurs:
        return None

    classes = sorted(bench._classes(valeurs), key=lambda c: -len(c["modeles"]))
    niveau = niveau_de(classes, len(valeurs), len(presents))
    return {
        "champ": nom,
        "niveau": niveau,
        "valeur": None if niveau == NIVEAU_CONFLIT else classes[0]["valeur"],
        "repondants": len(valeurs),
        "interroges": len(presents),
        "classes": [_classe(nom, classe, index, extraits) for classe in classes],
    }


def _classe(nom, classe, index, extraits):
    origine = extraits[(index, classe["modeles"][0])]["provenance"].get(nom) or {}
    return {
        "valeur": classe["valeur"],
        "modeles": classe["modeles"],
        "citation": origine.get("citation"),
        "libelle_source": origine.get("libelle_source"),
        "page": origine.get("page"),
    }


def _provenance(classe):
    return {
        "citation": classe["citation"],
        "page": classe["page"],
        "libelle_source": classe["libelle_source"],
    }


def _remplissage(champs, parc):
    par_niveau = {niveau: 0 for niveau in NIVEAUX}
    for entree in champs:
        if entree["champ"] in parc:
            par_niveau[entree["niveau"]] += 1
    return {
        "champs_du_parc": len(parc),
        "renseignes": sum(par_niveau.values()),
        "par_niveau": par_niveau,
    }


def _consolider_triplets(index, presents, extraits):
    """Triplet retenu composante par composante ; une égalité laisse la case vide."""
    premiers = []
    for modele in presents:
        triplets = extraits[(index, modele)].get("triplets") or []
        if triplets:
            premiers.append(triplets[0])

    retenu = {}
    for cle in ("id_site", "id_batiment", "id_section"):
        votes = {}
        for triplet in premiers:
            valeur = str(triplet.get(cle) or "").strip()
            if valeur:
                votes.setdefault(grounding.normalize(valeur), []).append(valeur)
        groupes = sorted(votes.values(), key=len, reverse=True)
        sans_egalite = groupes and (len(groupes) == 1 or len(groupes[0]) > len(groupes[1]))
        retenu[cle] = groupes[0][0] if sans_egalite else ""
    return [retenu] if any(retenu.values()) else []


def _rejets(index, presents, extraits, champs_retenus):
    """Rejets des champs restés sans valeur, un par proposition distincte."""
    rejets = {}
    for modele in presents:
        for rejet in extraits[(index, modele)].get("rejected") or []:
            if rejet.get("name") in champs_retenus:
                continue
            cle = (rejet.get("name"), grounding.normalize(str(rejet.get("value"))), rejet.get("reason"))
            entree = rejets.setdefault(cle, {**rejet, "modeles": []})
            entree["modeles"].append(modele)
    return list(rejets.values())
