"""
Expliquer pourquoi des indicateurs n'ont pas pu être calculés, et dans quel
ordre agir.

**Pourquoi c'est le cas le moins risqué du dépôt.** L'entrée est entièrement
produite par nous : `calculation_errors_get` rend les éléments en échec du
dernier calcul, et `Excel/error_dependencies.py` remonte les formules du kind
jusqu'aux `inputs` dont ces éléments dépendent — remontée recalculée à la
lecture, donc jamais périmée par un réimport Excel. Le modèle ne cherche rien
qu'il ne nous ait été donné : il traduit des noms de colonnes techniques et un
arbre de dépendances en un ordre d'action lisible.

**Ce qui est vérifié après coup, et pas seulement imposé au schéma.** Les
énumérations sont fabriquées à l'appel (`schema_explication`), ce qui rend
l'invention d'un nom structurellement impossible ; mais un schéma respecté ne
dit rien de la véracité. Quatre contrôles reprennent donc la main :

1. **`bloque` doit être vrai, pas seulement plausible.** Nous connaissons
   exactement quels éléments dépendent de quel champ : c'est l'inverse de la
   relation que nous avons fournie. Un élément cité hors de cet ensemble est
   retiré de l'action et signalé — le modèle ne peut pas inventer un lien de
   dépendance.
2. **L'ordre est le seul jugement demandé, et il est contrôlable.** « Du champ
   qui débloque le plus d'indicateurs à celui qui en débloque le moins » se
   vérifie sur les décomptes réels. Un ordre faux est **refait** par nos soins
   et l'écart est dit en avertissement : la sortie tient sa promesse, et la
   dérive reste visible.
3. **Aucun nombre inédit.** `grounding.numbers_in` compare les nombres de
   chaque phrase produite à ceux de la source soumise. Une phrase qui en porte
   un autre est **écartée avec son motif** : c'est la forme que prendrait la
   faute la plus grave ici, « mettez environ 1 500 m² ».
4. **Un champ cité deux fois ne donne qu'une action.** Deux actions sur le même
   champ feraient croire à deux gestes à faire.

**Ce qui n'est pas vérifiable mécaniquement**, et qui tient donc au seul
prompt : qu'une explication ne propose aucune valeur *non numérique* (« mettez
Oui »). Le contrôle des nombres attrape le cas quantitatif, qui est le plus
fréquent et le plus coûteux ; le cas d'une liste fermée reste à la relecture
humaine, et c'est pourquoi cette sortie est de la prose affichée, jamais une
valeur préremplie.

**Il n'y a pas de message d'erreur par indicateur.** La table `{tablename}errors`
ne mémorise que le nom des éléments en échec (cf. `calculation_errors_store`) ;
seul un échec de granularité « bâtiment », quand le repli Python a pris la
main, porte un `message` brut. C'est une différence avec le § 3.4 du document
04, qui annonçait un message par indicateur : ces messages sont passés à part,
en `messages_batiment`, et le prompt dit au modèle de ne pas les interpréter.
"""

import logging

from ..albert import grounding
from ..albert.completions import build_messages, chat_json
from ..albert.errors import AlbertError
from ..documents.prompts import SOCLE

logger = logging.getLogger("pyabcd.diagnostic")

#: Ce qu'on écrit à la place d'une valeur de champ non renseignée. Le mot est
#: dans le prompt : le modèle doit pouvoir distinguer « vide » de « zéro ».
VALEUR_ABSENTE = "absent"

#: Plafond de jetons de la réponse. Large au regard du schéma (un résumé de 600
#: caractères et quelques actions de 300), parce qu'une troncature fait échouer
#: l'appel (`finish_reason == "length"`) et qu'il vaut mieux payer quelques
#: jetons de marge qu'un appel perdu.
MAX_TOKENS = 2000


EXPLICATION_SYSTEM = SOCLE + """

---

Ta tâche : expliquer à un utilisateur pourquoi un calcul d'indicateurs a
échoué, et dans quel ordre agir.

On te fournit, pour un bâtiment : la liste des indicateurs et valeurs par
défaut en échec, et pour chacun les champs dont il dépend ; puis la liste de
ces champs avec leur valeur actuelle (« absent » quand le champ n'est pas
renseigné), leur type et leur aide.

- « champ » ne peut être que l'un des champs fournis, recopié exactement.
- « bloque » ne peut contenir que des noms d'éléments en échec fournis,
  recopiés exactement, et seulement ceux qui dépendent réellement de ce champ
  d'après la liste qu'on te donne.
- Ordonne « actions » du champ qui débloque le plus d'éléments au champ qui en
  débloque le moins. C'est la seule hiérarchie que tu établis.
- « pourquoi » dit ce qui manque et ce qu'on attend, en t'appuyant sur l'aide
  du champ. Tu ne proposes JAMAIS de valeur à y mettre, même en exemple, même
  approximative, même pour illustrer : ce champ décrit un bâtiment réel que tu
  ne connais pas.
- Un élément signalé comme « conséquence de l'échec de » un autre n'a pas de
  champ à corriger : sa cause est l'autre échec. Ne propose rien pour lui, et
  n'invente pas de champ pour l'expliquer.
- Tu n'inventes aucune cause. Si un message d'échec t'est donné et qu'il est
  inintelligible, dis qu'il demande l'avis d'un administrateur plutôt que de
  l'interpréter.
- Le « resume » ne contient aucun chiffre que tu aurais calculé : si tu veux
  dénombrer, recopie les décomptes fournis entre parenthèses.
- Un champ dont la valeur est présente peut quand même être en cause (unité,
  valeur hors domaine attendu). Dis-le comme une piste, pas comme un fait."""


def schema_explication(noms_champs, noms_elements):
    """Schéma de l'explication, énumérations fabriquées à partir du lot.

    C'est le garde-fou principal : `champ` et les entrées de `bloque` sont des
    listes fermées construites à l'appel, donc `json_guard` refuse tout nom
    qui ne nous vient pas de la base.
    """
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["resume", "actions"],
        "properties": {
            "resume": {"type": "string", "maxLength": 600},
            "actions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["champ", "pourquoi"],
                    "properties": {
                        "champ": {"type": "string", "enum": list(noms_champs)},
                        "pourquoi": {"type": "string", "maxLength": 300},
                        "bloque": {
                            "type": "array",
                            "items": {"type": "string", "enum": list(noms_elements)},
                        },
                    },
                },
            },
        },
    }


def construire_message(elements, champs, messages_batiment=None, entete=None):
    """Le message utilisateur — et la **source** des contrôles d'ancrage.

    Tout nombre que le modèle est autorisé à écrire doit se lire ici : les
    décomptes y sont donc explicites, et c'est ce texte qui est repassé à
    `grounding.numbers_in`.
    """
    lignes = []
    if entete:
        lignes.append(entete)
        lignes.append("")

    lignes.append(f"Éléments en échec ({len(elements)}) :")
    for element in elements:
        details = []
        if element.get("kind"):
            details.append(f"méthode « {element['kind']} »")
        details.append(_libelle_cible(element.get("cible")))
        causes = element.get("cause_racine") or []
        if causes:
            details.append("conséquence de l'échec de : " + ", ".join(f"« {c} »" for c in causes))
        dependances = element.get("champs") or []
        if dependances:
            details.append("dépend des champs : " + ", ".join(f"« {c} »" for c in dependances))
        elif not causes:
            details.append("aucun champ identifié comme cause possible")
        lignes.append(f"- « {element['nom']} » — " + " — ".join(details))

    lignes.append("")
    lignes.append(f"Champs dont dépendent ces échecs ({len(champs)}) :")
    for champ in champs:
        details = [f"valeur actuelle : {champ.get('valeur') or VALEUR_ABSENTE}"]
        if champ.get("type"):
            details.append(f"type : {champ['type']}")
        if champ.get("aide"):
            details.append(f"aide : {champ['aide']}")
        lignes.append(f"- « {champ['nom']} » — " + " — ".join(details))

    messages = [m for m in (messages_batiment or []) if m]
    if messages:
        lignes.append("")
        lignes.append(
            f"Échecs rapportés sans nom de colonne ({len(messages)}), "
            "message brut du moteur de calcul :"
        )
        lignes.extend(f"- {message}" for message in messages)

    return "\n".join(lignes)


def expliquer(client, elements, champs, *, messages_batiment=None, entete=None,
              model=None):
    """Explique un lot d'échecs de calcul. Rend `(rapport, usage)`.

    `elements` : `[{"nom", "cible", "kind", "cause_racine": [noms],
    "champs": [noms de champs]}]` — les éléments en échec, tels que
    `error_dependencies.KindErrorResolver.resolve` les décrit.

    `champs` : `[{"nom", "valeur", "type", "aide"}]` — les champs en cause,
    avec la valeur que porte **ce** bâtiment.

    `rapport` porte toujours `appel_effectue`. Faux signifie que le modèle n'a
    pas été interrogé, et `erreur` dit pourquoi — rien à expliquer, ou aucun
    champ sur lequel agir. Un rapport vide et un rapport non obtenu ne se
    confondent pas.
    """
    noms_elements = [e["nom"] for e in elements if e.get("nom")]
    noms_champs = [c["nom"] for c in champs if c.get("nom")]

    if not noms_elements:
        return _sans_appel("aucun élément en échec : il n'y a rien à expliquer"), None
    if not noms_champs:
        # Sans champ, l'espace d'action est vide : le schéma n'aurait pas
        # d'énumération et l'appel ne pourrait rien produire de vérifiable.
        return _sans_appel(
            "aucun champ n'a pu être désigné comme cause possible ; "
            "la remontée des formules n'a rien rendu pour ces éléments"
        ), None

    message = construire_message(elements, champs, messages_batiment, entete)

    try:
        brut, usage, _ = chat_json(
            build_messages(EXPLICATION_SYSTEM, message),
            schema=schema_explication(noms_champs, noms_elements),
            schema_name="explication_erreurs_calcul",
            client=client,
            model=model,
            max_tokens=MAX_TOKENS,
        )
    except AlbertError as exc:
        # L'appelant décide quoi répondre ; ici on ne masque pas la panne en
        # rapport vide. `AlbertSchemaViolation` est comprise dans ce cas :
        # après reprise, une réponse hors schéma est un échec, pas un résultat.
        logger.warning("explication des erreurs de calcul : %s (%s)", exc.code, exc.detail)
        raise

    return _verifier(brut, elements, champs, message), usage


# ── Vérification ─────────────────────────────────────────────────────────────


def _verifier(brut, elements, champs, source):
    """Les contrôles que le schéma ne fait pas. Rend le rapport final."""
    nombres_source = grounding.numbers_in(source)
    noms_champs = [c["nom"] for c in champs if c.get("nom")]

    # Relation vraie champ -> éléments qui en dépendent. C'est l'inverse de ce
    # que nous avons fourni : elle se calcule, elle ne se croit pas.
    bloque_par_champ = {nom: [] for nom in noms_champs}
    for element in elements:
        for nom in element.get("champs") or []:
            if nom in bloque_par_champ and element["nom"] not in bloque_par_champ[nom]:
                bloque_par_champ[nom].append(element["nom"])

    actions = []
    rejets = []
    avertissements = []
    vus = set()

    for rang, action in enumerate(brut.get("actions") or []):
        chemin = f"actions[{rang}]"
        nom = action.get("champ")

        if nom not in bloque_par_champ:
            rejets.append({
                "quoi": chemin,
                "motif": f"« {nom} » ne figure pas parmi les champs fournis",
            })
            continue

        if nom in vus:
            rejets.append({
                "quoi": chemin,
                "motif": f"« {nom} » fait déjà l'objet d'une action ; "
                         "deux actions sur un même champ feraient croire à deux gestes",
            })
            continue

        pourquoi = action.get("pourquoi") or ""
        inedits = sorted(grounding.numbers_in(pourquoi) - nombres_source)
        if inedits:
            rejets.append({
                "quoi": f"{chemin} (champ « {nom} »)",
                "motif": "l'explication porte des nombres absents de la source "
                         f"({', '.join(_nombre(n) for n in inedits)}) : "
                         "écartée pour ne pas suggérer une valeur",
            })
            continue

        vrai = bloque_par_champ[nom]
        inventes = [c for c in (action.get("bloque") or []) if c not in vrai]
        if inventes:
            avertissements.append(
                f"{chemin} : « {nom} » ne commande pas "
                f"{', '.join('« ' + i + ' »' for i in inventes)} d'après les formules du "
                "kind ; la liste affichée est celle des formules"
            )

        vus.add(nom)
        actions.append({
            "champ": nom,
            "pourquoi": pourquoi,
            # `bloque` affiché est la relation VRAIE, pas celle que le modèle a
            # citée : nous la connaissons, il n'y a aucune raison de relayer sa
            # version. Ce qu'on lui demande, c'est l'ordre — pas le fait.
            "bloque": list(vrai),
            "bloque_total": len(vrai),
        })

    actions, reordonne = _ordonner(actions)
    if reordonne:
        avertissements.append(
            "actions : l'ordre rendu ne va pas du champ qui débloque le plus "
            "d'éléments à celui qui en débloque le moins ; il a été refait"
        )

    resume = brut.get("resume") or ""
    inedits_resume = sorted(grounding.numbers_in(resume) - nombres_source)
    if inedits_resume:
        rejets.append({
            "quoi": "resume",
            "motif": "le résumé porte des nombres absents de la source "
                     f"({', '.join(_nombre(n) for n in inedits_resume)}) : écarté",
        })
        resume = None

    sans_action = [nom for nom in noms_champs if nom not in vus]

    return {
        "appel_effectue": True,
        "resume": resume,
        "actions": actions,
        "rejets": rejets,
        "avertissements": avertissements,
        "decomptes": {
            "elements_en_echec": len(elements),
            "champs_en_cause": len(noms_champs),
            "actions_retenues": len(actions),
            "champs_sans_action": sans_action,
        },
    }


def _ordonner(actions):
    """Trie les actions par nombre d'éléments réellement débloqués, décroissant.

    Rend `(actions, a_ete_refait)`. Le tri est stable : à décompte égal,
    l'ordre du modèle est conservé — c'est précisément là qu'il peut avoir un
    avis que nous n'avons pas.
    """
    attendu = sorted(actions, key=lambda a: -a["bloque_total"])
    refait = [a["champ"] for a in attendu] != [a["champ"] for a in actions]
    return attendu, refait


def _libelle_cible(cible):
    if cible == "indicator":
        return "indicateur"
    if cible == "default":
        return "valeur par défaut d'un champ"
    return "sortie du calcul"


def _nombre(valeur):
    """Un nombre dans un message, sans le « .0 » des entiers lus en flottant."""
    return str(int(valeur)) if float(valeur).is_integer() else str(valeur)


def _sans_appel(motif):
    return {
        "appel_effectue": False,
        "erreur": motif,
        "resume": None,
        "actions": [],
        "rejets": [],
        "avertissements": [],
        "decomptes": {},
    }
