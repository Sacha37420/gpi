"""
Les deux jugements que l'enrichissement demande à Albert.

**La porte de cohérence de typologie** d'abord : les données récupérées
décrivent-elles un bâtiment du type que le parc annonce ? C'est l'appel le
moins cher du dispositif et le plus rentable, parce qu'une typologie
incohérente est un indice d'appariement raté **bien plus fort** qu'une
distance d'adresse. Un DPE « Commerce » apparié à une école signale presque
toujours la boutique d'à côté. Si la porte ferme, rien d'autre n'est tenté
pour ce bâtiment.

**L'arbitrage** ensuite, et seulement quand deux sources se contredisent
vraiment — c'est l'orchestrateur qui en décide, par
`matching.valeurs_concordent`, pas le modèle. Le modèle choisit parmi les
valeurs fournies, sur la fiabilité et surtout sur la **maille** : une source
qui décrit un groupe de bâtiments est une preuve plus faible, pour un bâtiment
précis, qu'une source qui décrit ce bâtiment.

**Les énumérations des schémas sont fabriquées à chaque appel** à partir des
candidats réels. C'est ce qui rend l'arbitrage mécaniquement sûr :
`json_guard` refuse toute valeur hors liste, et la vérification exige en plus
que `valeur_retenue` soit **exactement** celle de la source désignée. Le
modèle ne peut ni inventer une troisième valeur, ni faire une moyenne, ni
« corriger » un candidat.
"""

import logging

from ..albert.completions import build_messages, chat_json
from ..albert.errors import AlbertSchemaViolation
from ..documents.prompts import SOCLE
from .matching import FINESSE

logger = logging.getLogger("pyabcd.enrichment")

COHERENTE = "coherente"
INCOHERENTE = "incoherente"
INDETERMINEE = "indeterminee"

INDECIDABLE = "indecidable"


# ----------------------------------------------------------------------
# Porte de cohérence de typologie
# ----------------------------------------------------------------------

TYPOLOGIE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["coherence", "motif"],
    "properties": {
        "coherence": {"type": "string", "enum": [COHERENTE, INCOHERENTE, INDETERMINEE]},
        "motif": {"type": "string", "maxLength": 300},
        "champs_en_conflit": {"type": "array", "items": {"type": "string"}},
    },
}

TYPOLOGIE_SYSTEM = SOCLE + """

---

Ta tâche : dire si les données de référence récupérées pour un bâtiment sont
cohérentes avec la typologie que le parc lui attribue.

On te donne la typologie enregistrée dans pyabcd pour ce bâtiment, et les
indications de typologie portées par les sources externes.

- « incoherente » demande une contradiction que tu peux NOMMER : un usage
  déclaré « Enseignement premier degré » en face d'un secteur d'activité
  « Commerce », par exemple. Si tu ne sais pas dire laquelle, réponds
  « indeterminee ».
- Des libellés différents ne sont pas une contradiction. « Bureau » dans
  pyabcd et « W : Administrations, banques, bureaux » côté DPE désignent la
  même chose : c'est cohérent.
- Une source muette sur la typologie donne « indeterminee », jamais
  « incoherente ».
- Tu ne corriges rien et tu ne proposes aucune typologie de remplacement : tu
  dis si ce qu'on te montre tient ensemble.
- « champs_en_conflit » ne contient que des noms de champs qui t'ont été
  fournis."""


def verifier_typologie(client, typologie_parc, indices, *, model=None):
    """Porte de cohérence. Rend `(verdict, usage)`.

    `verdict` porte `coherence`, `motif` et `champs_en_conflit`. Sans
    typologie au parc ou sans indice de source, la question n'a pas de sens :
    on rend `indeterminee` **sans appeler le modèle**, parce qu'un appel qui
    ne peut rien conclure est un appel payé pour rien.
    """
    if not typologie_parc or not indices:
        return {
            "coherence": INDETERMINEE,
            "motif": "typologie du parc ou indication de source absente",
            "champs_en_conflit": [],
        }, None

    lignes = "\n".join(f"- {i['source']}.{i['champ']} : {i['valeur']}" for i in indices)
    message = (
        f"Typologie enregistrée dans pyabcd pour ce bâtiment : {typologie_parc}\n\n"
        f"Indications portées par les sources externes :\n{lignes}"
    )

    try:
        verdict, usage, _ = chat_json(
            build_messages(TYPOLOGIE_SYSTEM, message),
            schema=TYPOLOGIE_SCHEMA,
            schema_name="coherence_typologie",
            client=client,
            model=model,
        )
    except AlbertSchemaViolation as exc:
        # Une porte qui ne sait pas répondre ne doit pas faire tomber le
        # bâtiment, et encore moins le parc : `indeterminee` est exactement le
        # verdict prévu pour « je ne peux pas conclure ». Même conduite que
        # `arbitrer`. Les autres AlbertError remontent, elles : un 429 ou un
        # budget épuisé concernent tout le parcours, pas ce bâtiment-ci.
        logger.warning("typologie hors schéma : %s", exc.violations[:3])
        return {
            "coherence": INDETERMINEE,
            "motif": "réponse hors schéma : cohérence non évaluée",
            "champs_en_conflit": [],
        }, None

    # Un champ en conflit qui n'a pas été fourni est écarté : le verdict reste,
    # mais on ne relaie pas un nom inventé jusqu'au rapport.
    fournis = {f"{i['source']}.{i['champ']}" for i in indices} | {i["champ"] for i in indices}
    verdict["champs_en_conflit"] = [
        champ for champ in (verdict.get("champs_en_conflit") or []) if champ in fournis
    ]
    return verdict, usage


# ----------------------------------------------------------------------
# Arbitrage entre sources discordantes
# ----------------------------------------------------------------------

ARBITRAGE_SYSTEM = SOCLE + """

---

Ta tâche : choisir, entre plusieurs valeurs issues de sources publiques
différentes, laquelle décrit le mieux UN bâtiment donné du parc — ou dire que
tu ne peux pas choisir.

On te donne le champ de pyabcd et son sens, puis pour chaque candidat : sa
valeur, sa source, la façon dont le bâtiment a été apparié à cette source avec
son score, la MAILLE que la source décrit, et le nombre de bâtiments du parc
qui partagent le même appariement.

Règles :
- Tu choisis parmi les valeurs fournies. Tu n'en proposes aucune autre, tu ne
  fais aucune moyenne, aucun arrondi, aucune interpolation.
- La maille est le critère premier. Une source qui décrit un GROUPE de
  bâtiments est une preuve plus faible, pour un bâtiment précis, qu'une source
  qui décrit ce bâtiment — même si son appariement est meilleur. La BDNB
  décrit un groupe de bâtiments ; un identifiant RNB à la maille publique peut
  en couvrir plusieurs ; un DPE décrit un bâtiment, voire une partie de
  bâtiment.
- Quand plusieurs bâtiments du parc partagent le même appariement, la valeur
  issue de cette source leur est commune : elle ne distingue pas celui qu'on
  traite.
- À maille égale, préfère le meilleur score d'appariement.
- Deux valeurs différentes ne sont pas forcément contradictoires : une aile
  reconstruite et un corps principal n'ont pas la même date de construction.
  Si les deux sont crédibles à leur maille et que rien ne permet de trancher
  pour CE bâtiment, réponds « indecidable » et dis pourquoi. C'est une réponse
  utile : elle évite d'inscrire une valeur de groupe comme si elle était celle
  du bâtiment.
- « motif » nomme en une phrase le critère qui t'a fait trancher."""


def arbitrage_schema(candidats):
    """Schéma de l'arbitrage, énumérations fabriquées à partir des candidats."""
    sources = [c["source"] for c in candidats]
    valeurs = []
    for candidat in candidats:
        if candidat["valeur"] not in valeurs:
            valeurs.append(candidat["valeur"])
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["decision", "motif"],
        "properties": {
            "decision": {"type": "string", "enum": sources + [INDECIDABLE]},
            "valeur_retenue": {"type": "string", "enum": valeurs},
            "motif": {"type": "string", "maxLength": 300},
        },
    }


def arbitrer(client, champ, sens_du_champ, candidats, *, model=None):
    """Tranche entre des candidats discordants. Rend `(resultat, usage)`.

    `resultat` porte `decision` (une source, ou `indecidable`),
    `valeur_retenue` et `motif`. Une décision dont la valeur ne correspond pas
    **exactement** à celle de la source désignée est ramenée à `indecidable` :
    mieux vaut ne rien écrire qu'écrire une valeur recomposée.
    """
    if len(candidats) < 2:
        raise ValueError("arbitrer() attend au moins deux candidats")

    lignes = []
    for candidat in candidats:
        appariement = candidat.get("appariement")
        details = [f"valeur : {candidat['valeur']}"]
        if appariement is not None:
            details.append(f"maille : {appariement.maille}")
            details.append(f"appariement : {appariement.fiabilite}")
            if appariement.methode:
                details.append(f"méthode : {appariement.methode}")
            if appariement.score is not None:
                details.append(f"score : {appariement.score:.2f}")
            details.append(
                f"bâtiments du parc partageant cet appariement : "
                f"{appariement.batiments_partageant_la_cle}"
            )
        champ_source = candidat.get("libelle_source") or "champ non précisé"
        lignes.append(f"- source {candidat['source']} ({champ_source}) — " + ", ".join(details))

    message = (
        f"Champ de pyabcd : « {champ} »\n"
        f"Sens du champ : {sens_du_champ or 'non documenté'}\n\n"
        f"Candidats :\n" + "\n".join(lignes)
    )

    schema = arbitrage_schema(candidats)
    try:
        resultat, usage, _ = chat_json(
            build_messages(ARBITRAGE_SYSTEM, message),
            schema=schema,
            schema_name="arbitrage_sources",
            client=client,
            model=model,
        )
    except AlbertSchemaViolation as exc:
        logger.warning("arbitrage hors schéma pour « %s » : %s", champ, exc.violations[:3])
        return {"decision": INDECIDABLE, "valeur_retenue": None,
                "motif": "réponse hors schéma : arbitrage abandonné"}, None

    return _verifier_arbitrage(resultat, candidats, champ), usage


def _verifier_arbitrage(resultat, candidats, champ):
    """Le contrôle que le schéma ne fait pas : la valeur est-elle CELLE de la source ?

    L'énumération garantit que `valeur_retenue` est l'une des valeurs
    présentes ; elle n'empêche pas de désigner la BDNB en rendant la valeur du
    DPE. On l'exige ici, et un écart ramène à `indecidable`.
    """
    decision = resultat.get("decision")
    if decision == INDECIDABLE:
        return {"decision": INDECIDABLE, "valeur_retenue": None,
                "motif": resultat.get("motif") or "non tranché"}

    par_source = {c["source"]: c for c in candidats}
    choisi = par_source.get(decision)
    if choisi is None:
        logger.warning("arbitrage : source %r inconnue pour « %s »", decision, champ)
        return {"decision": INDECIDABLE, "valeur_retenue": None,
                "motif": "source désignée absente des candidats"}

    if resultat.get("valeur_retenue") != choisi["valeur"]:
        logger.warning(
            "arbitrage : valeur %r ne correspond pas à celle de %s (%r) pour « %s »",
            resultat.get("valeur_retenue"), decision, choisi["valeur"], champ,
        )
        return {"decision": INDECIDABLE, "valeur_retenue": None,
                "motif": "la valeur rendue ne correspond pas à la source désignée"}

    return {
        "decision": decision,
        "valeur_retenue": choisi["valeur"],
        "libelle_source": choisi.get("libelle_source"),
        "appariement": choisi.get("appariement"),
        "motif": resultat.get("motif"),
    }


def candidat_le_plus_fin(candidats):
    """Candidat de maille la plus fine, à titre de repli déterministe.

    Sert quand l'arbitrage est impossible — pas de clé Albert, budget épuisé :
    on ne devine pas, mais on peut dire laquelle des deux sources est la plus
    précise par construction, et le signaler comme proposition.
    """
    def finesse(candidat):
        appariement = candidat.get("appariement")
        return FINESSE.get(appariement.maille if appariement else None, 0)

    return max(candidats, key=finesse) if candidats else None
