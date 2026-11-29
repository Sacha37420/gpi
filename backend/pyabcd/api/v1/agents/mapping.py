"""
L'agent qui revoit la correspondance entre un fichier importé et les champs du parc.

Le rapprochement automatique de la page se fonde sur la ressemblance des noms : il
ne sait pas que « SHON » désigne une surface. L'agent reprend ce travail, propose
des changements et **explique chacun d'eux**.

Les colonnes et leurs valeurs viennent de la page ; les cibles sont vérifiées ici
contre les champs réels du parc. Une cible inconnue est refusée, jamais remplacée
par la plus proche : l'utilisateur doit voir ce qui n'a pas trouvé sa place.
"""

from ..Utils.Text import simplify
from .champs import champs_du_tour, fiche_du_champ, outil_lister_champs
from .outils import DefinitionAgent, Outil, ResultatOutil

MAX_COLONNES = 500
MAX_EXEMPLES = 30
MAX_VALEURS_PAR_COLONNE = 500
LONGUEUR_NOM = 300
LONGUEUR_VALEUR = 200
#: Le contexte initial reste léger : le détail se demande par `lire_colonne`.
EXEMPLES_DANS_LE_CONTEXTE = 5
MAX_CONTEXTE = 30000


def _texte(valeur, longueur):
    return "" if valeur is None else str(valeur).strip()[:longueur]


def lire_situation(contexte):
    """Normalise ce qu'envoie la page. Rien n'en sort tel quel vers le modèle."""
    contexte = contexte if isinstance(contexte, dict) else {}
    colonnes = {}
    brutes = contexte.get("colonnes")
    for brute in (brutes if isinstance(brutes, list) else [])[:MAX_COLONNES]:
        if not isinstance(brute, dict):
            continue
        # Le nom sert de clé dans la page : il n'est jamais tronqué, mais écarté s'il
        # dépasse la borne, car une clé modifiée ne désignerait plus la colonne.
        nom = brute.get("nom")
        if not isinstance(nom, str) or not nom.strip() or len(nom) > LONGUEUR_NOM:
            continue
        exemples = brute.get("exemples")
        colonnes[nom] = {
            "nom": nom,
            "exemples": [
                _texte(v, LONGUEUR_VALEUR)
                for v in (exemples if isinstance(exemples, list) else [])[:MAX_EXEMPLES]
                if _texte(v, LONGUEUR_VALEUR)
            ],
            "nb_distinct": brute.get("nb_distinct") if isinstance(brute.get("nb_distinct"), int) else None,
        }

    mapping_brut = contexte.get("mapping")
    mapping = {
        colonne: _texte(cible, LONGUEUR_NOM)
        for colonne, cible in (mapping_brut.items() if isinstance(mapping_brut, dict) else [])
        if colonne in colonnes
    }

    valeurs_brutes = contexte.get("valeurs")
    valeurs = {}
    for colonne, table in (valeurs_brutes.items() if isinstance(valeurs_brutes, dict) else []):
        if colonne in colonnes and isinstance(table, dict):
            valeurs[colonne] = {
                str(valeur): _texte(cible, LONGUEUR_NOM)
                for valeur, cible in list(table.items())[:MAX_VALEURS_PAR_COLONNE]
            }
    return {"colonnes": colonnes, "mapping": mapping, "valeurs": valeurs}


def _situation(tour):
    if "situation" not in tour.memoire:
        tour.memoire["situation"] = lire_situation(tour.contexte)
    return tour.memoire["situation"]


def verifier_changements(situation, champs, colonnes, valeurs):
    """Confronte une proposition à la réalité. Rend `(colonnes, valeurs, refus)`.

    Fonction pure : c'est le cœur de la garantie, et elle se teste sans base.
    `avant` vient de la page, jamais du modèle ; un changement qui ne change rien
    disparaît.
    """
    par_colonne = {champ["colonne"]: champ for champ in champs}
    refus = []
    retenues = {}

    for changement in colonnes:
        colonne = changement["colonne"]
        demande = changement["champ"].strip()
        raison = changement["raison"].strip()
        if colonne not in situation["colonnes"]:
            refus.append({"cible": colonne, "motif": "colonne absente du fichier"})
            continue
        if not raison:
            refus.append({"cible": colonne, "motif": "raison manquante"})
            continue
        champ = par_colonne.get(simplify(demande)) if demande else None
        if demande and champ is None:
            refus.append({"cible": f"{colonne} → {demande}", "motif": "champ inconnu de ce parc"})
            continue
        apres = champ["nom"] if champ else ""
        avant = situation["mapping"].get(colonne, "")
        if apres != avant:
            retenues[colonne] = {
                "colonne": colonne, "avant": avant or None, "apres": apres, "raison": raison,
            }

    valeurs_retenues = {}
    for changement in valeurs:
        _verifier_valeur(changement, situation, par_colonne, retenues, valeurs_retenues, refus)
    return list(retenues.values()), list(valeurs_retenues.values()), refus


def _verifier_valeur(changement, situation, par_colonne, retenues, resultat, refus):
    colonne = changement["colonne"]
    valeur = changement["valeur"]
    demande = changement["cible"].strip()
    raison = changement["raison"].strip()
    libelle = f"{colonne} : {valeur}"

    if colonne not in situation["colonnes"]:
        refus.append({"cible": libelle, "motif": "colonne absente du fichier"})
        return
    if not raison:
        refus.append({"cible": libelle, "motif": "raison manquante"})
        return
    connues = situation["valeurs"].get(colonne, {})
    if valeur not in connues and valeur not in situation["colonnes"][colonne]["exemples"]:
        refus.append({"cible": libelle, "motif": "valeur absente du fichier"})
        return

    nom_champ = (retenues[colonne]["apres"] if colonne in retenues
                 else situation["mapping"].get(colonne, ""))
    champ = par_colonne.get(simplify(nom_champ)) if nom_champ else None
    if champ is None:
        refus.append({"cible": libelle, "motif": "la colonne n'est associée à aucun champ"})
        return
    options = champ["valeurs_possibles"]
    if not options:
        refus.append({"cible": libelle, "motif": f"« {champ['nom']} » n'est pas une liste de valeurs"})
        return

    apres = ""
    if demande:
        apres = next((o for o in options if o.casefold() == demande.casefold()), None)
        if apres is None:
            refus.append({"cible": f"{libelle} → {demande}", "motif": "valeur hors de la liste du champ"})
            return

    # Une colonne réaffectée repart de zéro côté page : l'ancienne valeur ne vaut plus.
    avant = "" if colonne in retenues else connues.get(valeur, "")
    if apres != avant:
        resultat[(colonne, valeur)] = {
            "colonne": colonne, "valeur": valeur, "avant": avant or None,
            "apres": apres, "raison": raison,
        }


# ── Outils ───────────────────────────────────────────────────────────────────


def _lire_colonne(arguments, tour):
    situation = _situation(tour)
    colonne = situation["colonnes"].get(arguments["colonne"])
    if colonne is None:
        return ResultatOutil(
            False, {"erreur": "colonne inconnue", "colonnes": list(situation["colonnes"])[:100]},
            "Colonne introuvable",
        )
    return ResultatOutil(
        True,
        {
            **colonne,
            "champ_actuel": situation["mapping"].get(colonne["nom"]) or None,
            "valeurs_actuelles": situation["valeurs"].get(colonne["nom"]) or {},
        },
        f"Colonne « {colonne['nom']} » lue",
    )


def _detail_champs(arguments, tour):
    par_colonne = {champ["colonne"]: champ for champ in champs_du_tour(tour)}
    fiches = []
    inconnus = []
    for nom in arguments["noms"]:
        champ = par_colonne.get(simplify(nom))
        if champ:
            fiches.append(fiche_du_champ(champ))
        else:
            inconnus.append(nom)
    return ResultatOutil(True, {"champs": fiches, "inconnus": inconnus}, f"{len(fiches)} champ(s) détaillé(s)")


def _proposer(arguments, tour):
    colonnes, valeurs, refus = verifier_changements(
        _situation(tour), champs_du_tour(tour), arguments["colonnes"], arguments["valeurs"],
    )
    nombre = len(colonnes) + len(valeurs)
    propositions = []
    if nombre:
        propositions.append({
            "type": "mapping",
            "titre": f"Correspondance : {nombre} changement(s)",
            "colonnes": colonnes,
            "valeurs": valeurs,
            "refus": refus,
        })
    return ResultatOutil(
        ok=bool(nombre) or not refus,
        donnees={
            "statut": "proposé, en attente de validation par l'utilisateur" if nombre
            else "aucun changement retenu",
            "colonnes_modifiees": len(colonnes),
            "valeurs_modifiees": len(valeurs),
            "refus": refus,
        },
        resume=f"{nombre} changement(s) proposé(s), {len(refus)} refusé(s)",
        propositions=propositions,
    )


def _outils(_tour):
    return [
        Outil(
            nom="lire_colonne",
            description="Montre les valeurs connues d'une colonne du fichier et son association actuelle.",
            parametres={
                "type": "object",
                "additionalProperties": False,
                "required": ["colonne"],
                "properties": {"colonne": {"type": "string", "maxLength": LONGUEUR_NOM}},
            },
            executer=_lire_colonne,
            libelle=lambda a: f"Lecture de la colonne « {a['colonne']} »",
        ),
        outil_lister_champs(),
        Outil(
            nom="detail_champs",
            description="Donne le type, l'aide et les valeurs admises de champs du parc.",
            parametres={
                "type": "object",
                "additionalProperties": False,
                "required": ["noms"],
                "properties": {
                    "noms": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": 30,
                        "items": {"type": "string", "maxLength": LONGUEUR_NOM},
                    },
                },
            },
            executer=_detail_champs,
            libelle=lambda a: f"Lecture de {len(a['noms'])} champ(s)",
        ),
        Outil(
            nom="proposer_mapping",
            description=(
                "Propose des changements de correspondance, chacun avec sa raison. « champ » "
                "vide : ne pas importer la colonne. « cible » vide : ignorer la valeur. "
                "Rien n'est appliqué : l'utilisateur valide."
            ),
            parametres={
                "type": "object",
                "additionalProperties": False,
                "required": ["colonnes", "valeurs"],
                "properties": {
                    "colonnes": {
                        "type": "array",
                        "maxItems": MAX_COLONNES,
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["colonne", "champ", "raison"],
                            "properties": {
                                "colonne": {"type": "string"},
                                "champ": {"type": "string"},
                                "raison": {"type": "string", "maxLength": 500},
                            },
                        },
                    },
                    "valeurs": {
                        "type": "array",
                        "maxItems": 2000,
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["colonne", "valeur", "cible", "raison"],
                            "properties": {
                                "colonne": {"type": "string"},
                                "valeur": {"type": "string"},
                                "cible": {"type": "string"},
                                "raison": {"type": "string", "maxLength": 500},
                            },
                        },
                    },
                },
            },
            executer=_proposer,
            libelle=lambda a: "Préparation des changements de correspondance",
        ),
    ]


def _message_contexte(tour):
    situation = _situation(tour)
    if not situation["colonnes"]:
        return (
            f"Parc : {tour.group_row.get('name')}. Aucun fichier n'est chargé : il n'y a pas "
            "encore de correspondance à revoir."
        )

    lignes = [f"Parc : {tour.group_row.get('name')}. Colonnes du fichier et association actuelle :"]
    for colonne in situation["colonnes"].values():
        cible = situation["mapping"].get(colonne["nom"]) or "(non associée)"
        exemples = " ; ".join(colonne["exemples"][:EXEMPLES_DANS_LE_CONTEXTE])
        lignes.append(f"- « {colonne['nom']} » → {cible} | exemples : {exemples or 'aucun'}")

    noms = ", ".join(champ["nom"] for champ in champs_du_tour(tour))
    lignes.append(f"\nChamps du parc : {noms}")
    texte = "\n".join(lignes)
    if len(texte) > MAX_CONTEXTE:
        return f"{texte[:MAX_CONTEXTE]}\n… [liste tronquée : utilise lire_colonne et lister_champs]"
    return texte


DEFINITION = DefinitionAgent(
    id="import_mapping",
    titre="Correspondance des colonnes",
    description="Revoit l'association entre votre fichier et les champs du parc, et explique chaque changement.",
    page="import",
    exemples=(
        "Vérifie la correspondance automatique et corrige ce qui te semble faux.",
        "Pourquoi certaines colonnes ne sont-elles pas associées ?",
    ),
    consigne=(
        "Tu revois la correspondance entre les colonnes d'un fichier importé et les champs du "
        "parc, établie automatiquement à partir de la ressemblance des noms. Appuie-toi sur le "
        "sens : aide des champs, valeurs réelles de la colonne, unités. Vérifie par "
        "« detail_champs » et « lire_colonne » avant de proposer. Ne propose que ce dont tu es "
        "raisonnablement sûr ; en cas de doute, laisse tel quel et pose la question. Une colonne "
        "sans champ correspondant se laisse sans association. Après « proposer_mapping », "
        "explique ce que tu as changé et pourquoi, et cite les refus."
    ),
    autorise=lambda autorisation, group_id: autorisation.group(group_id) and autorisation.gestionnaire(),
    outils=_outils,
    message_contexte=_message_contexte,
)
