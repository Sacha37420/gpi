"""
Pré-complétion par interprétation — en deux temps, et par paquets.

C'est la voie qui traite tout ce que la table de projection ne couvre pas,
c'est-à-dire presque tout : choisir parmi les 41 valeurs d'« Usage » à partir
d'un `secteur_activite`, lire un type de toiture dans des indications éparses.

**Pourquoi deux temps.** Soumettre les 372 champs du parc avec leur aide
sature la fenêtre : `prompt_catalogue` réduit puis **retire** l'aide, or c'est
elle qui porte le sens du champ et empêche de ranger une valeur juste dans le
mauvais champ. Mais découper en quinze paquets et les lancer tous reviendrait
à payer quinze appels pour un bâtiment dont la fiche de référence ne porte que
douze informations.

D'où :

1. **Sélection** — un appel bon marché qui ne soumet que les *noms* des
   champs, sans leur aide : 372 noms tiennent sans peine, et la question
   « lesquels de ces champs cette fiche permet-elle de renseigner ? » ne
   demande pas de connaître leur définition exacte. La réponse est contrainte
   à la liste fournie.
2. **Extraction** — pour les seuls champs retenus, par paquets de 25, **avec
   l'aide complète de chacun**. C'est là que se joue la justesse, et c'est là
   qu'on met le budget de contexte.

La chaîne de vérification est celle de la lecture de documents, importée et
non recopiée : champ autorisé, certitude explicite, citation présente dans la
**section de la source déclarée**, valeur lue dans sa propre citation, liste
fermée respectée.

**Pourquoi la section, et pas la fiche entière.** La source que le modèle
déclare n'est pas une annotation décorative : c'est elle qui apporte la maille
et la fiabilité d'appariement, donc elle qui décide si la valeur est écrite et
qui, en cas de désaccord, l'emporte. Vérifier une citation contre la fiche
entière laissait donc passer une valeur lue dans la section du DPE et
étiquetée BDNB, ou l'inverse : la citation existait, la valeur s'y lisait, et
une valeur de *groupe* pouvait être inscrite sous un appariement de *bâtiment*
à 1,0. Une étiquette rendue par un modèle se prouve comme une valeur.
"""

import logging

from ..albert.client import AlbertUsage
from ..albert.completions import build_messages, chat_json
from ..albert.errors import AlbertError
from ..documents.extraction import verify_values
from ..documents.fields import prompt_catalogue
from ..documents.prompts import SOCLE
from ..Utils.Text import simplify
from .reference import assembler

logger = logging.getLogger("pyabcd.enrichment")

#: Champs par appel d'extraction. Assez petit pour que l'encadré d'aide de
#: chacun tienne, assez grand pour ne pas multiplier les appels.
PAQUET_TAILLE = 25

#: Au-delà, on renonce à la sélection et on traite tous les champs par paquets :
#: une fiche qui permettrait de renseigner 200 champs n'existe pas, et une
#: sélection de cette taille est le signe que le modèle a tout coché. On ne
#: rend pas pour autant une liste vide — ce serait rendre le bâtiment muet
#: pour la faute du modèle, alors que la sélection n'est qu'un filtre
#: d'économie : la justesse, elle, est tenue par la chaîne de vérification en
#: aval, qui s'applique de la même façon à un champ sélectionné ou non.
SELECTION_MAX = 60


# ----------------------------------------------------------------------
# 1. Sélection des champs
# ----------------------------------------------------------------------

SELECTION_SYSTEM = SOCLE + """

---

Ta tâche : dire lesquels, parmi les champs de pyabcd qu'on te liste, peuvent
être renseignés à partir de la fiche de données de référence fournie.

- Tu ne rends QUE des noms de champs recopiés de la liste, à l'identique.
- Un champ n'est retenu que si la fiche contient une information qui le
  renseigne **directement**. Si elle demande un calcul, une conversion
  d'unité, ou une supposition sur ce que le bâtiment est probablement, ne le
  retiens pas.
- Le nom d'un champ peut ressembler à une donnée de la fiche sans désigner la
  même chose : « Surface (SDP en m²) » et la `surface_utile` d'un DPE sont
  deux surfaces réglementaires différentes. En cas de doute sur l'équivalence,
  ne retiens pas le champ — l'étape suivante ne pourra de toute façon pas
  l'inventer, et tu aurais fait payer un appel pour rien.
- Une liste vide est une réponse normale et utile : beaucoup de fiches ne
  permettent de renseigner aucun champ."""


def selection_schema(noms):
    """Schéma de la sélection, énumération bâtie sur les noms réellement fournis."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["champs"],
        "properties": {
            "champs": {
                "type": "array",
                "items": {"type": "string", "enum": list(noms)},
            }
        },
    }


def selectionner(client, fiche, fields, *, model=None):
    """Champs que la fiche permet d'espérer renseigner. Rend `(noms, usage)`.

    Les noms rendus sont **filtrés** contre la liste fournie : l'énumération du
    schéma le garantit déjà, on le revérifie parce qu'une énumération longue
    est précisément le genre de contrainte qu'un moteur d'inférence peut ne pas
    honorer.
    """
    noms = [champ["name"] for champ in fields]
    if not noms or not (fiche or "").strip():
        return [], None

    message = (
        f"Fiche de données de référence :\n---\n{fiche}\n---\n\n"
        f"Champs de pyabcd disponibles :\n" + "\n".join(f'- "{nom}"' for nom in noms)
    )

    donnees, usage, _ = chat_json(
        build_messages(SELECTION_SYSTEM, message),
        schema=selection_schema(noms),
        schema_name="selection_champs",
        client=client,
        model=model,
    )

    autorises = set(noms)
    retenus = [nom for nom in (donnees.get("champs") or []) if nom in autorises]
    if len(retenus) > SELECTION_MAX:
        logger.warning(
            "prefill : sélection de %s champs, au-delà du plafond de %s — "
            "le modèle a probablement tout coché ; la sélection est écartée et "
            "tous les champs passent par paquets",
            len(retenus), SELECTION_MAX,
        )
        return list(noms), usage
    return retenus, usage


# ----------------------------------------------------------------------
# 2. Extraction par paquet
# ----------------------------------------------------------------------

EXTRACTION_SYSTEM = SOCLE + """

---

Ta tâche : renseigner des champs de pyabcd à partir d'une fiche de données de
référence, constituée d'extraits de bases publiques (BDNB, DPE tertiaire).

La fiche est découpée en sections, une par source. Chaque section annonce la
MAILLE que sa source décrit et la fiabilité de son appariement au bâtiment :
une source de maille « groupe » décrit un ensemble de bâtiments, pas
seulement celui-ci. Tiens-en compte avant de rendre une valeur comme si elle
était propre à ce bâtiment.

Chaque champ de la liste est suivi de « Sens du champ : », qui reprend
l'explication affichée à l'agent de saisie. **C'est la définition du champ, et
elle fait foi.** Un champ ne se devine pas à son nom : « Surface (SDP en m²) »,
« Surface utile » et « Surface habitable » sont trois choses différentes.

Pour CHAQUE valeur que tu rends, tu fournis :

- « champ » : le nom EXACT du champ, recopié de la liste.
- « valeur » : ce qui se lit dans la fiche. Aucune conversion d'unité, aucun
  calcul, aucun arrondi.
- « libelle_source » : le nom du champ de la source d'où vient la valeur
  (`annee_construction`, `secteur_activite`...), recopié mot pour mot. Il doit
  figurer dans ta citation. Avant de rendre la valeur, compare ce champ source
  au sens du champ pyabcd : s'il désigne autre chose, **même quelque chose de
  proche**, ne rends pas le champ.
- « citation » : la ligne de la fiche, recopiée MOT POUR MOT, où tu as lu la
  valeur. Elle est vérifiée automatiquement contre la fiche.
- « source » : le nom de la source (la section d'où vient la citation).
- « certitude » : « explicite » si la valeur se lit telle quelle et se
  rattache sans ambiguïté à ce champ ; « deduite » sinon. Les valeurs
  « deduite » ne sont PAS enregistrées.

Champs à liste fermée : tu DOIS recopier exactement l'une des valeurs
autorisées, ou ne pas rendre le champ. Le sens du champ dit souvent comment
choisir ; appuie-toi dessus, et abstiens-toi s'il ne tranche pas.

Trois champs sûrs valent mieux que dix dont trois sont mal rattachés : les
seconds devront tous être revérifiés à la main, et personne ne saura
lesquels."""

EXTRACTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["valeurs"],
    "properties": {
        "valeurs": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["champ", "valeur", "libelle_source", "citation", "source", "certitude"],
                "properties": {
                    "champ": {"type": "string"},
                    "valeur": {"type": "string"},
                    "libelle_source": {"type": "string", "minLength": 2, "maxLength": 200},
                    "citation": {"type": "string", "minLength": 3, "maxLength": 300},
                    "source": {"type": "string", "maxLength": 60},
                    "certitude": {"type": "string", "enum": ["explicite", "deduite"]},
                },
            },
        }
    },
}


def _par_source(enregistrements, sections):
    """Groupe les enregistrements par **nom canonique de section**.

    Le modèle recopie l'intitulé de la section ; on le rapproche des clés
    réelles par `simplify`, parce qu'une différence de casse ne doit pas
    coûter une valeur juste. Les enregistrements dont la source ne correspond
    à **aucune** section sont groupés sous `None` : ils seront rejetés, et pas
    promus en candidats sans appariement — un candidat sans appariement n'a ni
    maille ni fiabilité, donc rien de ce qui commande l'écriture.
    """
    canoniques = {simplify(cle): cle for cle in sections}
    groupes = {}
    for enregistrement in enregistrements:
        declaree = enregistrement.get("source") or ""
        if declaree in sections:
            source = declaree
        else:
            source = canoniques.get(simplify(declaree))
        groupes.setdefault(source, []).append(enregistrement)
    return groupes


def paquets(fields, noms_retenus, *, taille=PAQUET_TAILLE):
    """Découpe les champs retenus en paquets, en conservant leur aide.

    L'ordre d'origine est préservé : les champs d'un même thème se suivent dans
    la table `inputs`, donc un paquet regroupe des champs voisins, et les
    distinctions les plus délicates — trois surfaces, quatre taux de vitrage —
    se présentent ensemble au modèle plutôt que dispersées entre deux appels.
    """
    retenus = [champ for champ in fields if champ["name"] in set(noms_retenus)]
    return [retenus[i:i + taille] for i in range(0, len(retenus), taille)]


def precompleter(client, sections, fields, *, model=None):
    """Pré-complète un bâtiment à partir des sections de sa fiche.

    `sections` est le `{source: texte}` de `reference.sections()`. Le bloc
    soumis au modèle est leur assemblage par `reference.assembler()` — et pas
    un autre : le texte *demandé* doit être exactement la concaténation des
    textes *vérifiés*, sans quoi une citation pourrait être prouvée contre un
    assemblage que le modèle n'a jamais lu.

    Rend `{"candidats", "rejected", "usage", "appels", "champs_vises"}`.

    **`candidats` est un `{champ: [candidat, ...]}`, pas un `{champ: valeur}`.**
    Deux bases publiques peuvent proposer deux valeurs différentes pour le même
    champ — une année de construction de groupe côté BDNB, une année de
    bâtiment côté DPE — et ce n'est pas à cette couche de trancher : elle rend
    les deux, avec leur source et leur citation, et l'orchestrateur arbitre.
    Chaque candidat porte `valeur`, `source` — **le nom canonique de la
    section**, pas la chaîne rendue par le modèle —, `citation` et
    `libelle_source`.
    """
    cumul = AlbertUsage()
    appels = 0
    sections = sections or {}
    fiche = assembler(sections)

    noms, usage = selectionner(client, fiche, fields, model=model)
    if usage is not None:
        cumul = cumul + usage
        appels += 1
    if not noms:
        return {"candidats": {}, "rejected": [], "usage": cumul,
                "appels": appels, "champs_vises": []}

    candidats = {}
    rejetees = []

    for paquet in paquets(fields, noms):
        catalogue = prompt_catalogue(paquet)
        message = (
            f"Fiche de données de référence :\n---\n{fiche}\n---\n\n"
            f"Champs à renseigner :\n{catalogue}"
        )
        try:
            donnees, usage, _ = chat_json(
                build_messages(EXTRACTION_SYSTEM, message),
                schema=EXTRACTION_SCHEMA,
                schema_name="precompletion_reference",
                client=client,
                model=model,
            )
        except AlbertError as exc:
            # Un paquet en échec ne fait pas échouer le bâtiment : les autres
            # paquets restent exploitables, et le motif est consigné.
            logger.warning("prefill : paquet en échec (%s) — %s champs non traités",
                           exc.code, len(paquet))
            rejetees.append({"name": None, "value": None,
                             "reason": f"paquet non traité ({exc.code})"})
            continue

        appels += 1
        cumul = cumul + usage

        # On vérifie **source par source, contre la section de cette source**,
        # et c'est le point délicat du module. Deux raisons distinctes :
        #
        # 1. `verify_values` rejette un champ proposé deux fois avec deux
        #    valeurs différentes — juste pour un document, qui se contredirait
        #    lui-même, et faux ici : deux bases publiques peuvent légitimement
        #    différer, et c'est le désaccord qu'on veut capturer pour
        #    l'arbitrer. Groupées par source, chaque vérification ne voit
        #    qu'une base : une contradiction interne reste rejetée, un
        #    désaccord entre sources devient deux candidats.
        # 2. La section borne la preuve. Une citation prise dans une autre
        #    section est rejetée, parce que la source déclarée décide de la
        #    maille et donc de l'écriture.
        for source, enregistrements in _par_source(donnees.get("valeurs") or [], sections).items():
            if source is None:
                rejetees.extend({
                    "name": e.get("champ"), "value": e.get("valeur"),
                    "reason": f"source déclarée « {e.get('source')} » absente de la fiche",
                } for e in enregistrements)
                continue

            retenues, prov_paquet, rejets = verify_values(enregistrements, sections[source], paquet)
            rejetees.extend(rejets)
            for champ, valeur in retenues.items():
                detail = prov_paquet.get(champ, {})
                entree = {
                    "valeur": valeur,
                    "source": source,
                    "citation": detail.get("citation"),
                    "libelle_source": detail.get("libelle_source"),
                }
                liste = candidats.setdefault(champ, [])
                if not any(c["valeur"] == valeur and c["source"] == source for c in liste):
                    liste.append(entree)

    conflits = sum(1 for liste in candidats.values()
                   if len({c["valeur"] for c in liste}) > 1)
    logger.info(
        "prefill : %s champs visés, %s renseignés, %s en désaccord entre sources, "
        "%s écartés, %s appels, coût %.6f",
        len(noms), len(candidats), conflits, len(rejetees), appels, cumul.cost,
    )
    return {"candidats": candidats, "rejected": rejetees, "usage": cumul,
            "appels": appels, "champs_vises": noms}
