"""
L'agent qui propose un **plan de rapport de parc** à partir d'une demande en français.

Jumeau de `display/agent.py`, et jumeau au sens strict : mêmes garanties, même
ordre, mêmes refus.

1. **Les deux énumérations sont fermées à l'appel** (`schemas.fermer_le_plan`) :
   les éléments du tableau de bord qu'un chapitre peut citer, et les méthodes
   qu'un chapitre répété peut parcourir. Citer un élément inexistant n'est alors
   pas improbable, c'est impossible — avec la même conséquence qu'ailleurs : une
   valeur hors liste fait **échouer l'appel** (`AlbertSchemaViolation`) au lieu
   de ressortir en erreur du gardien.
2. **Le schéma de forme contraint la génération** — le même que celui qui valide
   à l'écriture (`RAPPORT_SCHEMA`), sous sa forme `anyOf`.
3. **Le gardien repasse derrière** (`verifier_rapport`), avec les trois listes du
   groupe. Ses messages nomment le chemin du fautif
   (`$.sections[2].elements[0]`), et une tentative de réparation les réinjecte
   tels quels. Un plan refusé deux fois est **rendu sous `refuse`**, avec ses
   erreurs.

**Pourquoi un module à part et non un quatrième type de `display/agent.py`.**
Trois choses y divergent de bout en bout, et aucune n'est cosmétique : ce qui se
ferme (deux énumérations ici, les colonnes là), ce que le gardien demande (trois
listes, dont les éléments du tableau de bord), et ce qu'un diff est (l'**ordre**
des sections compte ici, la grille des positions là). Les faire cohabiter
demanderait trois branches dans quatre fonctions ; la boucle de reprise, elle,
tient en vingt lignes et sa duplication se lit.

**L'invariant de cet agent : il ne produit aucun chiffre.** Les valeurs d'un
rapport arrivent par des placeholders d'un vocabulaire fermé, résolus au rendu
depuis l'instantané. Le gardien refuse un placeholder hors vocabulaire et
**avertit** sur un chiffre écrit hors placeholder. C'est le seul garde-fou
contre un plan dont une phrase affirmerait une moyenne que personne n'a
calculée, dans un document qui a l'air vérifié.
"""

import json
import logging

from ..albert.completions import build_messages, chat_json
from ..albert.errors import AlbertError
from ..documents.prompts import SOCLE
from .guard import verifier_rapport
from .schemas import (
    CHAMPS_CLASSE,
    CHAMPS_INDICATEUR,
    FICHES_MAX,
    PARTIES_SYNTHESE,
    PLACEHOLDERS_PAR_METHODE,
    PLACEHOLDERS_RAPPORT,
    fermer_le_plan,
    schema_generation_rapport,
)

logger = logging.getLogger("pyabcd.display")

#: Un plan porte des textes, et c'est précisément ce qu'on lui demande d'écrire.
#: Marge large pour la même raison que pour les templates : une troncature fait
#: échouer l'appel, et un plan amputé de ses dernières sections serait pire —
#: il aurait la forme d'un plan voulu.
MAX_TOKENS = 12000

#: Éléments et méthodes énumérés dans le message. Au-delà, la liste remplirait la
#: fenêtre sans rien apprendre — et le schéma, lui, reste fermé sur la liste
#: entière : ce qui est tronqué ici est ce que le modèle *lit*, pas ce qu'il
#: *peut*.
MAX_ENUMERES = 120


DESCRIPTION = (
    "un plan de rapport de parc : une suite ordonnée de sections, où un "
    "« chapitre » CITE des éléments du tableau de bord par leur identifiant "
    "(il n'en définit aucun, et ne décrit donc aucun graphique), une "
    "« synthese » montre les familles de profils et le classement du "
    "croisement, un « texte » porte du HTML de mise en forme, « modules » cite "
    "les blocs de module, et « fiches » reproduit les cartes d'identité des "
    "bâtiments les plus critiques. S'y ajoutent une couverture, un pied de "
    "page, les réglages du croisement et ceux des fiches"
)


def _vocabulaire():
    """Le vocabulaire des placeholders, tel que le prompt l'énumère.

    Écrit depuis les constantes du gardien et non à la main : un vocabulaire
    recopié dans un prompt finit par ne plus être celui qui est vérifié, et
    l'écart ne se verrait qu'en production, sous la forme d'un plan toujours
    refusé.
    """
    fixes = ", ".join("{{" + nom + "}}" for nom in PLACEHOLDERS_RAPPORT)
    par_methode = ", ".join("{{" + nom + "}}" for nom in PLACEHOLDERS_PAR_METHODE)
    return (
        f"- à nom fixe : {fixes} ;\n"
        f"- une classe du croisement : {{{{classe:<n>.<champ>}}}}, "
        f"champs {', '.join(CHAMPS_CLASSE)} ;\n"
        f"- un indicateur : {{{{indicateur:<nom affiché>.<champ>}}}}, "
        f"champs {', '.join(CHAMPS_INDICATEUR)}.\n"
        f"{par_methode} n'est admis que dans un chapitre portant sur UNE méthode "
        "(`kind_id` entier positif, ou « chaque ») : ailleurs, aucune méthode n'est "
        "en cours et il laisserait un trou."
    )


AGENT_SYSTEM = SOCLE + f"""

---

Ta tâche : modifier le plan d'un rapport de parc pyabcd selon la demande d'un
administrateur, et rendre le plan COMPLET.

**Tu n'écris aucun chiffre.** Tu lis, tu nommes, tu ordonnes, et tu laisses les
valeurs aux placeholders. Une moyenne, un effectif, un nombre de classes écrits
en clair dans un texte ne seraient jamais recalculés : le rapport les
afficherait tels quels sur un parc qui a changé. Le serveur te le signalera, et
il aura raison.

Vocabulaire des placeholders, le seul admis :
{_vocabulaire()}

- Rends **tout** le plan, pas seulement ce que tu changes. Ce qui n'est pas visé
  par la demande est recopié à l'identique : mêmes identifiants de sections,
  mêmes textes, mêmes réglages. Une section que tu ne recopies pas disparaît.
- **L'ordre des sections est le plan.** Réorganiser est une partie de ton
  travail : fais-le explicitement, et dis-le dans « commentaire ».
- Un « chapitre » et un « modules » ne peuvent citer que les éléments de la
  liste fournie. Un plan n'en définit aucun : un identifiant inventé ne serait
  jamais dessiné.
- Un identifiant de section est unique, en lettres, chiffres, tiret et
  souligné : l'export cherche chaque section par cet identifiant.
- Le HTML d'un « texte » est de la mise en forme : pas de `<script>`, pas
  d'`<iframe>`, pas d'attribut commençant par « on », pas d'URL en
  `javascript:` ni en `data:`. Ce contenu est injecté sans nettoyage dans la
  page.
- `kind_id: 'chaque'` répète un chapitre pour chaque méthode de
  `chapitres_par_methode` : c'est ainsi qu'on obtient un chapitre par méthode
  sans en écrire treize. `kind_id: -1` est la vue « toutes les méthodes ».
- `fiches.nombre` est plafonné à {FICHES_MAX} : chaque fiche coûte quatre
  lectures et un appariement, et un document de cinquante fiches n'est plus un
  rapport.
- Une « synthese » montre ce que tu listes dans `montrer`
  ({', '.join(PARTIES_SYNTHESE)}).
- Tu ne commentes pas ton travail dans le plan : « commentaire » est là pour
  ça, en une ou deux phrases, et c'est le seul endroit où tu t'adresses à
  l'utilisateur."""


def _schema_reponse(schema_plan):
    """Enveloppe : le plan, et une phrase pour l'utilisateur."""
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["plan"],
        "properties": {
            "plan": schema_plan,
            "commentaire": {"type": "string", "maxLength": 600},
        },
    }


def proposer(client, *, demande, plan_courant=None, elements=None, kinds=None,
             colonnes=None, methodes=None, model=None, reparations=1):
    """Propose un plan de rapport modifié. Rend `(rapport, usage)`.

    `demande` : la phrase de l'utilisateur, en français. `plan_courant` : le plan
    affiché — `None` signifie « part de rien », ce que le prompt dit
    explicitement.

    `elements` : les éléments du tableau de bord du groupe, en dictionnaire
    `{identifiant: élément}` ou en liste d'identifiants. **C'est la liste du
    tableau de bord affiché**, pas celle que le serveur relirait : un groupe sans
    `globaltemplate` enregistré affiche quand même le tableau par défaut, dont le
    serveur ne connaît pas les identifiants. `None` ou liste vide laisse
    l'énumération ouverte et fait taire le gardien sur ce point.

    `kinds` : les kind_ids des méthodes du groupe. `colonnes` : les noms
    d'affichage connus, pour qu'un `{{indicateur:…}}` introuvable soit averti.
    `methodes` : `[{"kind_id": …, "nom": …}]`, pour que le modèle puisse nommer
    une méthode dans `chapitres_par_methode`.

    `rapport` porte `appel_effectue`, `propose` (le plan entier, ou `None`),
    `refuse`, `erreurs`, `avertissements`, `diff` et `commentaire`.
    """
    if not (demande or "").strip():
        return _sans_appel("aucune demande : il n'y a rien à proposer"), None

    identifiants = _identifiants(elements)
    schema = _schema_reponse(fermer_le_plan(
        schema_generation_rapport(), elements=identifiants, kinds=kinds,
    ))
    conversation = build_messages(
        AGENT_SYSTEM, _message(demande, plan_courant, identifiants, methodes, elements),
    )

    erreurs = []
    avertissements = []
    propose = None
    commentaire = None
    tentatives = 0
    usage = None

    try:
        for tentative in range(reparations + 1):
            tentatives = tentative + 1
            reponse, usage, _ = chat_json(
                conversation,
                schema=schema,
                schema_name="plan_rapport",
                client=client,
                model=model,
                max_tokens=MAX_TOKENS,
            )
            propose = reponse.get("plan")
            commentaire = reponse.get("commentaire")
            erreurs, avertissements = verifier_rapport(
                propose, elements_tableau=elements, kinds=kinds, colonnes=colonnes,
            )
            if not erreurs:
                return {
                    "appel_effectue": True,
                    "propose": propose,
                    "refuse": None,
                    "commentaire": commentaire,
                    "erreurs": [],
                    "avertissements": avertissements,
                    "diff": diff(plan_courant, propose),
                    "tentatives": tentatives,
                }, usage

            if tentative < reparations:
                logger.warning(
                    "agent de rapport : plan refusé par le gardien : %s", erreurs[:5],
                )
                conversation = conversation + [
                    {"role": "assistant", "content": json.dumps(reponse, ensure_ascii=False)},
                    {"role": "user", "content": _consigne_reparation(erreurs)},
                ]
    except AlbertError as exc:
        logger.warning("agent de rapport : %s (%s)", exc.code, exc.detail)
        raise

    # Deux plans refusés : on rend le dernier tel quel, sous `refuse`. Le cacher
    # priverait l'utilisateur du seul élément qui lui permet de reformuler.
    return {
        "appel_effectue": True,
        "propose": None,
        "refuse": propose,
        "commentaire": commentaire,
        "erreurs": erreurs,
        "avertissements": avertissements,
        "diff": None,
        "tentatives": tentatives,
    }, usage


def diff(avant, apres):
    """Ce qui change entre deux plans, par comparaison — jamais par patch.

    `ordre_modifie` est **explicite et non déduit de `modifies`** : réorganiser
    est précisément ce qu'on demande à cet agent, et un réordonnancement doit se
    lire d'un coup d'œil. Il ne compte que les sections communes aux deux plans :
    sans cela, une section ajoutée en tête rendrait « ordre modifié » vrai à
    chaque ajout, et le drapeau ne voudrait plus rien dire.

    `enveloppe` nomme ce qui change hors des sections — couverture, pied,
    croisement, fiches, sommaire, méthodes du chapitre répété : un plan dont le
    seul changement serait `fiches.nombre` rendrait sinon un diff vide.
    """
    if not isinstance(apres, dict):
        return None
    avant = avant if isinstance(avant, dict) else {}

    anciennes = _sections_par_id(avant)
    nouvelles = _sections_par_id(apres)
    communes_avant = [i for i in anciennes if i in nouvelles]
    communes_apres = [i for i in nouvelles if i in anciennes]

    return {
        "ajoutes": [i for i in nouvelles if i not in anciennes],
        "retires": [i for i in anciennes if i not in nouvelles],
        "modifies": [i for i in communes_apres if anciennes[i] != nouvelles[i]],
        "ordre_modifie": communes_avant != communes_apres,
        "enveloppe": _enveloppe_modifiee(avant, apres),
    }


#: Les clés de premier niveau d'un plan, hors `sections`. Énumérées et non
#: déduites : une clé ajoutée au schéma sans l'être ici serait un changement
#: qu'aucun diff ne montrerait.
CLES_ENVELOPPE = ("version", "couverture", "sommaire", "pied", "croisement",
                  "fiches", "chapitres_par_methode")


def _enveloppe_modifiee(avant, apres):
    return [cle for cle in CLES_ENVELOPPE if avant.get(cle) != apres.get(cle)]


# ── Détail ───────────────────────────────────────────────────────────────────


def _sections_par_id(plan):
    sections = plan.get("sections")
    if not isinstance(sections, list):
        return {}
    return {
        s["id"]: s for s in sections
        if isinstance(s, dict) and isinstance(s.get("id"), str) and s["id"]
    }


def _identifiants(elements):
    """Les identifiants d'éléments admis, en liste, ou `None`.

    Accepte les deux formes que le gardien accepte : un dictionnaire
    `{identifiant: élément}` ou une simple liste d'identifiants.
    """
    if isinstance(elements, dict):
        return [cle for cle in elements if isinstance(cle, str) and cle]
    if isinstance(elements, (list, tuple, set)):
        return [cle for cle in elements if isinstance(cle, str) and cle]
    return None


def _decrire_element(identifiant, element):
    """« radar_global (radar_chart) » : l'identifiant, et le type s'il est connu."""
    if isinstance(element, dict) and isinstance(element.get("type"), str):
        return f"{identifiant} ({element['type']})"
    return identifiant


def _message(demande, plan_courant, identifiants, methodes, elements):
    morceaux = [
        f"Plan à modifier : {DESCRIPTION}.",
        "",
        "Demande de l'administrateur :",
        demande.strip(),
        "",
    ]

    if plan_courant:
        morceaux += [
            "Plan actuellement affiché (à recopier intégralement, sauf ce que la "
            "demande change) :",
            json.dumps(plan_courant, ensure_ascii=False, indent=1),
            "",
        ]
    else:
        morceaux += [
            "Aucun plan n'est en place : construis-en un complet et sobre, qui "
            "répond à la demande sans rien y ajouter.",
            "",
        ]

    if identifiants:
        table = elements if isinstance(elements, dict) else {}
        decrits = [_decrire_element(i, table.get(i)) for i in identifiants[:MAX_ENUMERES]]
        morceaux += [
            f"Éléments du tableau de bord citables ({len(identifiants)}), et aucun autre :",
            ", ".join(decrits) + (" …" if len(identifiants) > MAX_ENUMERES else ""),
            "",
        ]
    else:
        # Sans liste, le schéma ne ferme rien et la consigne est tout ce qui
        # reste. On le dit au modèle plutôt que de le laisser croire que tout
        # identifiant est bon.
        morceaux += [
            "La liste des éléments du tableau de bord de ce parc n'a pas pu être "
            "établie. Ne cite donc aucun identifiant qui ne figure pas déjà dans le "
            "plan actuel : tu n'as aucun moyen de savoir ce qui existe.",
            "",
        ]

    if methodes:
        lisibles = [
            f"{m.get('kind_id')} = {m.get('nom') or 'sans nom'}"
            for m in methodes[:MAX_ENUMERES]
            if isinstance(m, dict)
        ]
        if lisibles:
            morceaux += [
                f"Méthodes de calcul de ce parc ({len(lisibles)}) : {'; '.join(lisibles)}.",
                "Un chapitre « chaque » les parcourt ; `chapitres_par_methode` restreint "
                "cette liste.",
            ]
    return "\n".join(morceaux)


def _consigne_reparation(erreurs):
    """Les messages du gardien, réinjectés tels quels.

    Ils nomment le chemin JSON du fautif : c'est exactement ce qu'il faut pour
    corriger sans tout reprendre.
    """
    liste = "\n".join(f"- {e}" for e in erreurs[:15])
    return (
        "Le plan que tu as rendu est refusé par la validation du serveur. "
        "Écarts relevés :\n"
        f"{liste}\n\n"
        "Renvoie le MÊME plan, corrigé sur ces seuls points. Ne change rien "
        "d'autre : ni les identifiants de sections, ni leur ORDRE, ni les textes "
        "qui ne sont pas en cause."
    )


def _sans_appel(motif):
    return {
        "appel_effectue": False,
        "erreur": motif,
        "propose": None,
        "refuse": None,
        "commentaire": None,
        "erreurs": [],
        "avertissements": [],
        "diff": None,
        "tentatives": 0,
    }
