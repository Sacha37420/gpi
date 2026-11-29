"""
L'agent qui propose un template d'affichage à partir d'une demande en français.

**Il propose, il n'enregistre pas.** C'est la règle qui tient tout le reste :
la sortie de ce module ne touche jamais `usergroup`. L'utilisateur voit un
diff et l'aperçu, puis enregistre lui-même par l'endpoint d'écriture — qui
repasse par le gardien, donc qui refuserait de toute façon ce que le gardien
refuse ici.

**Trois garde-fous empilés, dans cet ordre d'efficacité :**

1. **L'énumération des champs est fermée à l'appel** (`schemas.fermer_les
   _champs`), dès que les colonnes du groupe sont connues. Inventer un nom de
   colonne n'est alors pas improbable, c'est impossible : `json_guard` refuse
   la valeur, et le décodage contraint d'Albert l'évite le plus souvent dès la
   génération. Conséquence à connaître : une colonne inventée fait **échouer
   l'appel** (`AlbertSchemaViolation`, dont les violations nomment le champ
   fautif) au lieu de ressortir en avertissement du gardien — l'avertissement
   « colonne inconnue » ne concerne que les templates écrits à la main.
   Sans liste de colonnes, rien n'est fermé : voir `_champs_autorises`.
2. **Le schéma de forme contraint la génération** — le même que celui qui
   valide à l'écriture, sous sa forme `anyOf`. Un template proposé a donc la
   forme d'un template, pas celle d'un objet vraisemblable.
3. **Le gardien repasse derrière**, avec les colonnes du groupe. Ses messages
   nomment le chemin du fautif (`$.elements[3].config.traces[0]`), ce qui en
   fait d'excellentes consignes de reprise : une tentative de réparation les
   réinjecte telles quelles. Si la seconde proposition ne passe toujours pas,
   elle est **refusée et rendue avec ses erreurs** — pas livrée en espérant
   que l'utilisateur ne l'enregistre pas.

**Le template entier, jamais un diff.** Un patch produit par un modèle est
plus difficile à valider que l'objet complet : il faut d'abord l'appliquer
pour savoir ce qu'il donne, et un patch mal formé produit un template dont
personne n'a vu la forme. L'objet entier, lui, passe `verifier_*()` tel quel.
Le diff est calculé **ici**, après coup, par comparaison — c'est une lecture,
pas une transformation.

**Ce que l'agent ne peut pas garantir**, et qui reste à l'aperçu : que le
résultat soit beau, que l'ordre des éléments soit celui voulu, qu'un élément
que l'utilisateur n'a pas demandé de retirer n'ait pas disparu. Le diff rend
ce dernier cas visible, ce qui est tout ce qu'on peut faire sans juger à sa
place.
"""

import json
import logging

from ..albert.completions import build_messages, chat_json
from ..albert.errors import AlbertError
from ..documents.prompts import SOCLE
from .guard import fonds_connus, verifier_carte, verifier_page_carte, verifier_tableau
from .schemas import (
    BLOCS_PAGE_CARTE_HORS_AGENT,
    champs_autorises_carte,
    champs_autorises_page_carte,
    fermer_les_champs,
    schema_generation_carte,
    schema_generation_page_carte,
    schema_generation_tableau,
)

logger = logging.getLogger("pyabcd.display")

#: Un template complet fait quelques milliers de jetons — celui livré par
#: défaut en fait près de deux mille à lui seul. La marge est large parce
#: qu'une troncature fait échouer l'appel (`finish_reason == "length"`), et
#: qu'un template amputé de ses derniers éléments serait pire : il aurait la
#: forme d'un template voulu.
MAX_TOKENS = 12000

CARTE = "carte"
TABLEAU = "tableau"
PAGE_CARTE = "page_carte"


_DESCRIPTIONS = {
    CARTE: (
        "la carte d'identité d'un bâtiment : une grille d'éléments (blocs HTML "
        "avec placeholders, image, radar Plotly comparant le réel au potentiel, "
        "bloc de conseils, bloc d'alertes), chacun posé par `position` "
        "(colonne de départ, nombre de colonnes, numéro de ligne visuelle). "
        "S'y ajoutent neuf **éléments de module**, qui n'affichent aucune "
        "colonne du parc mais les résultats des deux modules métier : relevés "
        "de capteurs, contrôle qualité, gains et degrés-heures mesurés "
        "(`pr_releves`, `pr_qualite`, `pr_gains`, `pr_degres_heures`) ; "
        "besoins et degrés-heures calculés, flux par paroi en 3D, météo "
        "horaire, enveloppe et environnement, température du sol "
        "(`bt_besoins`, `bt_flux`, `bt_meteo`, `bt_enveloppe`, `bt_sol`)"
    ),
    TABLEAU: (
        "le tableau de bord statistique d'un parc : radar global, boîtes à "
        "moustaches, camemberts, tableau de statistiques, distribution, blocs "
        "HTML — chacun posé par `position` et portant ses `datasets` (population "
        "sans filtre, filtre principal, filtre secondaire). S'y ajoutent quatre "
        "**éléments de module** : récapitulatif du contrôle qualité "
        "(`pr_dqc_recap`), distribution des gains (`pr_gains_dist`), "
        "distribution des degrés-heures mesurés (`pr_dh_dist`) — ces trois-là "
        "sur la population des deux filtres et elle seule — et distribution des "
        "indicateurs météo (`bt_meteo_dist`). Les besoins, degrés-heures et "
        "températures maximales du Bilan thermique, eux, N'ONT PAS d'élément "
        "propre : ce sont des colonnes réservées du parc (noms commençant par "
        "« BT »), à donner en `parameters` d'un `stat_summary`, d'un "
        "`box_chart` ou d'un `dist_chart`"
    ),
    PAGE_CARTE: (
        "la page carte géographique : le sommaire à catégories de la liste "
        "déroulante des cartes (une carte par règle nommée), le contenu de la bulle au CLIC "
        "(`bulle_clic`, une fiche complète qui reste à l'écran), celui de "
        "l'infobulle au SURVOL (`bulle_survol`, un résumé court qui suit la "
        "souris), l'autorisation de déplacer un point à la souris, et les LCZ "
        "du Cerema (`lcz_cerema` : une entrée de plus dans la liste des fonds, "
        "lue directement par le navigateur à l'adresse où elle est exposée, et "
        "le calcul que « Appliquer » en tire — surface de chaque type de LCZ "
        "dans un tampon, puis `Σ coefficient × quantité + constante` écrit "
        "dans une colonne). Les règles des fonds et les données affichées sur "
        "les bâtiments ne font PAS partie de ce que tu rends : elles se règlent "
        "ailleurs. Si la demande les vise, laisse le template inchangé et dis-le "
        "dans « commentaire »"
    ),
}


AGENT_SYSTEM = SOCLE + """

---

Ta tâche : modifier un template d'affichage de pyabcd selon la demande d'un
administrateur, et rendre le template COMPLET.

Un template est une description d'interface que le frontend exécute. Ce n'est
pas une donnée métier : tu ne produis ici aucune valeur de bâtiment, aucun
indicateur, aucune cotation.

- Rends **tout** le template, pas seulement ce que tu changes. Ce qui n'est pas
  visé par la demande est recopié à l'identique : mêmes identifiants, mêmes
  positions, mêmes couleurs. Un élément que tu ne recopies pas disparaît.
- Tu ne peux employer que les champs de la liste fournie. Si la demande nomme
  une donnée qui n'y est pas, ne l'invente pas : laisse le template inchangé
  sur ce point, et dis-le dans « commentaire ».
- Le HTML est de la mise en forme : pas de `<script>`, pas de `<iframe>`, pas
  d'attribut commençant par « on », pas d'URL en `javascript:` ni en `data:`.
  Ce contenu est injecté sans nettoyage dans la page.
- Tout placeholder `{{nom}}` écrit dans un contenu doit avoir son entrée dans
  `fields`, et réciproquement : un placeholder sans entrée s'affiche tel quel
  à l'écran.
- Les identifiants d'éléments sont uniques, en lettres, chiffres, tiret et
  souligné.
- **Les éléments de module** (types commençant par `pr_` ou `bt_`) ne nomment
  AUCUNE colonne du parc : ils n'ont ni `field` ni `parameters`, et la liste
  des champs fournie ne les concerne pas. Leurs réglages sont des listes
  fermées, que tu ne peux ni étendre ni remplacer par un nom de colonne. Ne
  cherche donc pas « flux par paroi » ou « degrés-heures » parmi les champs :
  ils n'y seront jamais, et leur absence ne veut pas dire que le parc ne les a
  pas.
- **Poser un élément de module ouvre un accès en lecture.** Un membre du
  groupe voit les résultats du Bilan thermique d'un bâtiment uniquement parce
  qu'un administrateur a posé l'élément correspondant ; l'ajouter ouvre cette
  lecture pour TOUS les membres du groupe et TOUS ses bâtiments. N'en ajoute
  donc aucun qui ne soit explicitement demandé, et quand tu en ajoutes un,
  dis-le dans « commentaire » en nommant ce qu'il rend visible.
- Tu ne commentes pas ton travail dans le template : « commentaire » est là
  pour ça, en une ou deux phrases, et c'est le seul endroit où tu t'adresses à
  l'utilisateur."""


def _schema_reponse(schema_template):
    """Enveloppe : le template, et une phrase pour l'utilisateur.

    Le commentaire est dans la réponse structurée et non dans un appel de
    texte séparé : deux appels coûteraient deux fois, et une phrase rendue
    hors schéma serait du texte libre à reparser.
    """
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["template"],
        "properties": {
            "template": schema_template,
            "commentaire": {"type": "string", "maxLength": 600},
        },
    }


def proposer(client, *, type_template, demande, template_courant=None, colonnes=None,
             cartes=None, model=None, reparations=1):
    """Propose un template modifié. Rend `(rapport, usage)`.

    `type_template` : `carte`, `tableau` ou `page_carte`. `demande` : la phrase
    de l'utilisateur, en français. `template_courant` : le template en place —
    `None` signifie « part de rien », ce que le prompt dit explicitement.
    `colonnes` et `cartes` : le vocabulaire du groupe, qui **ferme** les
    énumérations du schéma. Pour une page carte, `cartes` est la liste des
    cartes — une par règle nommée (`regles_carto.noms_des_cartes`) —, que le
    sommaire range.

    `rapport` porte `appel_effectue`, `propose` (le template entier, ou
    `None`), `erreurs`, `avertissements`, `diff` et `commentaire`. Un template
    que le gardien refuse après reprise est rendu dans `refuse`, avec ses
    erreurs : l'utilisateur doit pouvoir lire ce qui a été tenté.
    """
    if type_template not in _DESCRIPTIONS:
        raise ValueError(f"type de template inconnu : {type_template!r}")
    if not (demande or "").strip():
        return _sans_appel("aucune demande : il n'y a rien à proposer"), None

    champs = _champs_autorises(type_template, colonnes)
    schema = _schema_reponse(
        fermer_les_champs(_schema_generation(type_template), champs)
    )

    # Les règles cartographiques et les données affichées ne passent pas par la
    # génération : elles lui sont retirées ici, et reposées telles quelles sur sa
    # proposition. L'assistant les règle par gestes (`operations_carto`).
    conversation = build_messages(
        AGENT_SYSTEM,
        _message(type_template, demande, _sans_blocs_hors_agent(type_template, template_courant),
                 champs, cartes),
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
                schema_name=f"template_{type_template}",
                client=client,
                model=model,
                max_tokens=MAX_TOKENS,
            )
            propose = _avec_blocs_hors_agent(type_template, reponse.get("template"), template_courant)
            commentaire = reponse.get("commentaire")
            # Vérifiée SANS les blocs reposés : une faute qui s'y trouvait déjà (une
            # règle à moitié réglée dans l'éditeur) ferait refuser toute proposition,
            # et la reprise demanderait au modèle de corriger ce qu'il ne voit pas.
            # L'enregistrement, lui, vérifie le template entier.
            erreurs, avertissements = _verifier(
                type_template, _sans_blocs_hors_agent(type_template, propose), colonnes, cartes
            )
            if not erreurs:
                return {
                    "appel_effectue": True,
                    "propose": propose,
                    "refuse": None,
                    "commentaire": commentaire,
                    "erreurs": [],
                    "avertissements": avertissements,
                    "diff": diff(template_courant, propose, type_template),
                    "tentatives": tentatives,
                }, usage

            if tentative < reparations:
                logger.warning(
                    "agent de template : proposition refusée par le gardien (%s) : %s",
                    type_template, erreurs[:5],
                )
                conversation = conversation + [
                    {"role": "assistant", "content": json.dumps(reponse, ensure_ascii=False)},
                    {"role": "user", "content": _consigne_reparation(erreurs)},
                ]
    except AlbertError as exc:
        logger.warning("agent de template : %s (%s)", exc.code, exc.detail)
        raise

    # Deux propositions refusées : on rend la dernière telle quelle, sous
    # `refuse`. La cacher priverait l'utilisateur du seul élément qui lui
    # permet de reformuler sa demande.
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


def diff(avant, apres, type_template):
    """Ce qui change entre deux templates, par comparaison — jamais par patch.

    Pour une carte d'identité ou un tableau de bord, le diff porte sur les
    identifiants d'éléments ; pour une page carte, sur les blocs de premier
    niveau. Dans les deux cas, c'est une lecture déterministe : elle montre
    notamment un élément **retiré**, qui est la façon la plus discrète dont une
    proposition peut faire perdre quelque chose.
    """
    if not isinstance(apres, dict):
        return None
    avant = avant if isinstance(avant, dict) else {}

    if type_template == PAGE_CARTE:
        clefs = sorted(set(avant) | set(apres))
        return {
            "ajoutes": [c for c in clefs if c not in avant and c in apres],
            "retires": [c for c in clefs if c in avant and c not in apres],
            "modifies": [c for c in clefs if c in avant and c in apres
                         and avant[c] != apres[c]],
        }

    def par_id(template):
        elements = template.get("elements")
        if not isinstance(elements, list):
            return {}
        return {
            e["id"]: e for e in elements
            if isinstance(e, dict) and isinstance(e.get("id"), str)
        }

    anciens = par_id(avant)
    nouveaux = par_id(apres)
    return {
        "ajoutes": [i for i in nouveaux if i not in anciens],
        "retires": [i for i in anciens if i not in nouveaux],
        "modifies": [i for i in nouveaux if i in anciens and anciens[i] != nouveaux[i]],
        "grille_modifiee": _grille(avant, type_template) != _grille(apres, type_template),
    }


# ── Détail ───────────────────────────────────────────────────────────────────


def _sans_blocs_hors_agent(type_template, template):
    """Le template tel que l'assistant le lit : sans les règles cartographiques."""
    if type_template != PAGE_CARTE or not isinstance(template, dict):
        return template
    return {cle: valeur for cle, valeur in template.items() if cle not in BLOCS_PAGE_CARTE_HORS_AGENT}


def _avec_blocs_hors_agent(type_template, propose, template_courant):
    """La proposition, avec les règles cartographiques du template en place.

    Sans ce retour, toute proposition sur une page carte **effacerait** les
    règles du groupe : l'assistant ne peut pas les produire (elles sont hors de
    son schéma), et le paramétrage remplace le template entier par la
    proposition qu'on accepte.
    """
    if type_template != PAGE_CARTE or not isinstance(propose, dict) or not isinstance(template_courant, dict):
        return propose
    repose = dict(propose)
    for cle in BLOCS_PAGE_CARTE_HORS_AGENT:
        repose.pop(cle, None)
        if cle in template_courant:
            repose[cle] = template_courant[cle]
    return repose


def _grille(template, type_template):
    return template.get("card" if type_template == CARTE else "dashboard")


def _schema_generation(type_template):
    return {
        CARTE: schema_generation_carte,
        TABLEAU: schema_generation_tableau,
        PAGE_CARTE: schema_generation_page_carte,
    }[type_template]()


def _champs_autorises(type_template, colonnes):
    """Vocabulaire fermé du groupe, ou `None` si on ne le connaît pas.

    **Le `None` est essentiel.** `champs_autorises_*` rend toujours au moins le
    triplet et les champs spéciaux : fermer l'énumération sur ce seul retour
    quand `colonnes` est vide refuserait *toute* colonne du parc, donc tout
    template utile — et le refus viendrait du schéma, avant même le gardien,
    sans qu'aucun message ne dise que le vrai problème était une liste de
    colonnes introuvable.
    """
    if not colonnes:
        return None
    if type_template == PAGE_CARTE:
        return champs_autorises_page_carte(colonnes)
    return champs_autorises_carte(colonnes)


def _verifier(type_template, propose, colonnes, cartes):
    if type_template == CARTE:
        return verifier_carte(propose, colonnes=colonnes)
    if type_template == TABLEAU:
        return verifier_tableau(propose, colonnes=colonnes)
    return verifier_page_carte(propose, colonnes=colonnes, cartes=cartes)


def _message(type_template, demande, template_courant, champs, cartes):
    morceaux = [
        f"Template à modifier : {_DESCRIPTIONS[type_template]}.",
        "",
        "Demande de l'administrateur :",
        demande.strip(),
        "",
    ]

    if template_courant:
        morceaux += [
            "Template actuellement en place (à recopier intégralement, sauf ce que "
            "la demande change) :",
            json.dumps(template_courant, ensure_ascii=False, indent=1),
            "",
        ]
    else:
        morceaux += [
            "Aucun template n'est en place : construis-en un complet, sobre, qui "
            "répond à la demande sans rien y ajouter.",
            "",
        ]

    if champs:
        morceaux += [
            f"Champs utilisables ({len(champs)}), et aucun autre :",
            ", ".join(champs),
        ]
    else:
        # Les colonnes du groupe n'ont pas pu être lues : le schéma ne peut
        # alors rien fermer, et la consigne est tout ce qui reste. On le dit
        # au modèle plutôt que de lui laisser croire que tout est permis.
        morceaux += [
            "La liste des colonnes de ce parc n'a pas pu être établie. N'emploie "
            "donc aucun nom de champ qui ne figure pas déjà dans le template "
            "actuel : tu n'as aucun moyen de savoir ce qui existe.",
        ]

    if type_template == PAGE_CARTE and cartes:
        rangeables = _fonds_rangeables(template_courant, cartes)
        morceaux += [
            "",
            f"Cartes de la liste ({len(rangeables)}), seuls noms rangeables en "
            "catégories :",
            ", ".join(sorted(rangeables)),
        ]

    return "\n".join(morceaux)


def _fonds_rangeables(template_courant, cartes):
    """Les cartes de la liste, plus l'entrée LCZ quand elle est affichable."""
    return fonds_connus(template_courant if isinstance(template_courant, dict) else {}, cartes) or cartes


def _consigne_reparation(erreurs):
    """Les messages du gardien, réinjectés tels quels.

    Ils nomment le chemin JSON du fautif : c'est exactement ce qu'il faut pour
    corriger sans tout reprendre, et c'est pourquoi le gardien n'a jamais
    compté ses erreurs sans les nommer.
    """
    liste = "\n".join(f"- {e}" for e in erreurs[:15])
    return (
        "Le template que tu as rendu est refusé par la validation du serveur. "
        "Écarts relevés :\n"
        f"{liste}\n\n"
        "Renvoie le MÊME template, corrigé sur ces seuls points. Ne change rien "
        "d'autre : ni les identifiants, ni les positions, ni les couleurs, ni les "
        "contenus qui ne sont pas en cause."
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
