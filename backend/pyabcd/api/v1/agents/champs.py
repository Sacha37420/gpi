"""
Les champs d'un parc, tels qu'un agent peut les lire et les viser.

La liste vient toujours de la base, jamais de la page ni du modèle : c'est elle
qui permet de refuser une cible inventée.
"""

from ..albert import grounding
from ..Database.BDD import database
from ..endpoints.groups.group_catalogue import kind_ids_du_groupe
from ..enrichment.writeguard import COLONNES_RESERVEES, WriteGuard
from ..Utils.identifiants import L_identifiants
from ..Utils.Text import simplify
from .outils import Outil, ResultatOutil

#: Champs rendus au plus par `lister_champs`, sauf limite demandée plus basse.
LIMITE_LISTE = 200

#: Une aide très longue n'apprend rien de plus au modèle et remplit son contexte.
LONGUEUR_AIDE = 400


def champs_du_groupe(group_row):
    """Champs saisissables du groupe : nom, colonne, type, aide, valeurs admises.

    Un même champ peut être déclaré par plusieurs méthodes : il n'apparaît qu'une
    fois, avec la première aide non vide. Les colonnes réservées (Bilan thermique,
    Performances réelles) sont écartées, car rien ne peut les écrire. Le triplet
    est au contraire toujours présent : un classeur importé doit pouvoir le viser.
    """
    table = database("inputs")
    par_colonne = {}
    for kind_id in kind_ids_du_groupe(group_row):
        for ligne in table.get_rows_from_attr("kind_id", kind_id) or []:
            nom = (ligne.get("name") or "").strip()
            colonne = simplify(nom)
            if not colonne or colonne in COLONNES_RESERVEES:
                continue
            aide = (ligne.get("help") or "").strip()
            champ = par_colonne.get(colonne)
            if champ is None:
                par_colonne[colonne] = _champ(nom, colonne, ligne.get("type"), aide)
            elif not champ["aide"]:
                champ["aide"] = aide

    for nom in L_identifiants:
        par_colonne.setdefault(simplify(nom), _champ(nom, simplify(nom), "str", ""))
    return sorted(par_colonne.values(), key=lambda champ: champ["nom"].lower())


def _champ(nom, colonne, type_declare, aide):
    type_declare = type_declare or ""
    fermee = grounding.policy_from_type(type_declare) == grounding.CLOSED_LIST
    return {
        "nom": nom,
        "colonne": colonne,
        "type": type_declare,
        "aide": aide,
        "valeurs_possibles": grounding.options_from_type(type_declare) if fermee else [],
    }


def champs_du_tour(tour):
    """Champs du groupe, lus une seule fois par tour."""
    if "champs" not in tour.memoire:
        tour.memoire["champs"] = champs_du_groupe(tour.group_row)
    return tour.memoire["champs"]


def nature_du_champ(champ):
    """Type lisible : la liste brute des options n'a pas sa place dans un inventaire."""
    return "liste fermée" if champ["valeurs_possibles"] else (champ["type"] or "texte")


def fiche_du_champ(champ):
    """Tout ce qu'il faut pour décider si une donnée va dans ce champ."""
    return {
        "nom": champ["nom"],
        "type": nature_du_champ(champ),
        "aide": champ["aide"][:LONGUEUR_AIDE],
        "valeurs_possibles": champ["valeurs_possibles"][:100],
    }


def verifier_valeurs(group_id, valeurs, garde=None):
    """Sépare les valeurs écrivables des autres. Rend `(acceptees, refus)`.

    `acceptees` porte la valeur **canonique** rendue par `WriteGuard` : l'option
    exacte d'une liste, le nombre normalisé. `refus` garde la valeur d'origine et
    son motif, pour que l'utilisateur voie ce qui a été écarté et pourquoi.
    """
    garde = garde or WriteGuard.pour_groupe(group_id)
    acceptees = {}
    refus = []
    for champ, valeur in (valeurs or {}).items():
        ok, canonique, motif = garde.valider(champ, valeur)
        if ok:
            acceptees[champ] = canonique
        else:
            refus.append({"champ": champ, "valeur": _texte(valeur), "motif": motif})
    return acceptees, refus


def _texte(valeur):
    return "" if valeur is None else str(valeur)[:300]


def _lister(arguments, tour):
    recherche = simplify(arguments.get("recherche") or "")
    limite = min(arguments.get("limite") or LIMITE_LISTE, LIMITE_LISTE)
    trouves = [
        champ for champ in champs_du_tour(tour)
        if not recherche or recherche in champ["colonne"] or recherche in simplify(champ["aide"])
    ]
    return ResultatOutil(
        ok=True,
        donnees={
            "total": len(trouves),
            "champs": [
                {"nom": champ["nom"], "type": nature_du_champ(champ)}
                for champ in trouves[:limite]
            ],
            "tronque": len(trouves) > limite,
        },
        resume=f"{len(trouves)} champ(s) trouvé(s)",
    )


def outil_lister_champs():
    return Outil(
        nom="lister_champs",
        description=(
            "Liste les champs de ce parc, éventuellement filtrés par un mot présent "
            "dans leur nom ou leur aide."
        ),
        parametres={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "recherche": {"type": "string", "maxLength": 100},
                "limite": {"type": "integer", "minimum": 1, "maximum": LIMITE_LISTE},
            },
        },
        executer=_lister,
        libelle=lambda a: (
            f"Recherche des champs « {a['recherche']} »" if a.get("recherche")
            else "Lecture des champs du parc"
        ),
    )
