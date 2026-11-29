"""
Les agents des pages de paramétrage : carte d'identité, tableau de bord, page carte.

Ils s'appuient sur `display.agent.proposer`, qui garde ses garanties : énumération
des champs fermée, schéma imposé, gardien, réparation. L'agent conversationnel
ajoute ce qu'il manquait au simple champ de texte : répondre à une question sur le
template, chercher un champ, enchaîner plusieurs modifications.

L'agent « Page carte » a en plus les outils de `carto` : les règles des fonds, les
données affichées sur les bâtiments et les flux WFS ne s'écrivent pas comme un texte
de template, mais par des gestes vérifiés un à un contre ce qui existe.
"""

import json
import logging

from ..albert.errors import AlbertError
from ..display import agent as agent_template
from ..endpoints.groups.group_catalogue import (
    colonnes_reservees_du_parc, kind_ids_du_groupe, noms_de_colonnes, noms_des_cartes_de,
)
from ..Utils.Text import simplify
from . import carto
from .outils import DefinitionAgent, Outil, ResultatOutil
from .templates import template_en_cours, template_initial

logger = logging.getLogger("pyabcd.agents")

#: Un élément détaillé ne doit pas remplir à lui seul la fenêtre du modèle.
MAX_DETAIL = 6000

#: Champs rendus au plus par `lister_champs`.
LIMITE_CHAMPS = 200

#: Ce que l'assistant lit par ses outils cartographiques plutôt que dans le template :
#: la vue y comprend les valeurs par défaut, que le template du groupe ne porte pas.
#: Mêmes clés que `BLOCS_PAGE_CARTE_HORS_AGENT` — un test y veille : un bloc que
#: l'assistant de templates ne produit pas doit avoir son outil de lecture.
LECTURE_DES_BLOCS = {
    "regles": "lire_regles",
    "regles_defaut_retirees": "lire_regles",
    "donnees_batiments": "lire_donnees_affichees",
}


def _template_affiche(tour, type_template):
    """Le template sur lequel travailler : le dernier proposé, sinon celui de l'éditeur.

    L'éditeur peut porter des modifications non enregistrées : c'est lui qui fait
    foi. La base ne sert que lorsqu'il n'a rien transmis.
    """
    return template_en_cours(tour, type_template)


def _elements(template):
    elements = (template or {}).get("elements")
    return [e for e in elements if isinstance(e, dict)] if isinstance(elements, list) else []


def _resume(template, type_template):
    if not template:
        return {"vide": True, "note": "Aucun template en place : le défaut de l'application s'affiche."}
    if type_template == agent_template.PAGE_CARTE:
        return {
            "blocs": sorted(template),
            "note": ("Règles des fonds et données affichées se lisent par « lire_regles » et "
                     "« lire_donnees_affichees » : la vue y comprend les valeurs par défaut."),
        }
    grille = template.get("card" if type_template == agent_template.CARTE else "dashboard")
    return {
        "grille": grille,
        "elements": [
            {"id": e.get("id"), "type": e.get("type"), "position": e.get("position")}
            for e in _elements(template)
        ],
    }


def _detail(template, type_template, cible):
    if type_template == agent_template.PAGE_CARTE:
        return template.get(cible) if cible in template else None
    return next((e for e in _elements(template) if e.get("id") == cible), None)


def _outil_lire(type_template):
    def executer(arguments, tour):
        template = _template_affiche(tour, type_template)
        cible = arguments.get("element")
        if not cible:
            return ResultatOutil(True, _resume(template, type_template), "Template lu")
        if type_template == agent_template.PAGE_CARTE and cible in LECTURE_DES_BLOCS:
            return ResultatOutil(True, {
                "note": f"Ce bloc se lit par « {LECTURE_DES_BLOCS[cible]} » : le template du groupe ne "
                        "porte pas les valeurs par défaut, qui valent pourtant pour lui.",
            }, f"Bloc « {cible} » : voir « {LECTURE_DES_BLOCS[cible]} »")
        trouve = _detail(template or {}, type_template, cible)
        if trouve is None:
            return ResultatOutil(
                False,
                {"erreur": "élément inconnu", "disponibles": _resume(template, type_template)},
                f"Élément « {cible} » introuvable",
            )
        texte = json.dumps(trouve, ensure_ascii=False)
        return ResultatOutil(True, texte[:MAX_DETAIL], f"Élément « {cible} » lu")

    return Outil(
        nom="lire_template",
        description=(
            "Lit le template affiché dans l'éditeur, modifications non enregistrées "
            "comprises : son plan, ou le détail d'un élément si « element » est donné."
        ),
        parametres={
            "type": "object",
            "additionalProperties": False,
            "properties": {"element": {"type": "string", "maxLength": 200}},
        },
        executer=executer,
        libelle=lambda a: f"Lecture de l'élément « {a['element']} »" if a.get("element")
        else "Lecture du template",
    )


# ── Les champs qu'un template d'affichage peut nommer ────────────────────────


def champs_affichables(group_row):
    """Entrées et indicateurs des méthodes du groupe : ce qu'un template peut afficher.

    C'est la liste qui ferme le schéma de génération (`noms_de_colonnes`), avec la
    nature et le type de chaque nom. `agents.champs.champs_du_groupe`, lui, ne rend
    que les champs saisissables : il sert à l'import, pas à l'affichage — un
    indicateur ne s'importe pas, mais il s'affiche.

    **Les colonnes réservées que la projection a créées y figurent aussi**, et
    il faut qu'elles y soient : `noms_de_colonnes` les inclut pour fermer le
    schéma, et si cette liste-ci ne les montrait pas, l'assistant répondrait
    que la donnée n'existe pas tout en ayant le droit de l'écrire. Les deux
    doivent dire la même chose, sans quoi l'une refuse ce que l'autre propose.
    """
    from ..Database.BDD import database

    par_nom = {}
    for table, nature in (("indicators", "indicateur"), ("inputs", "entrée")):
        DB = database(table)
        for kind_id in kind_ids_du_groupe(group_row):
            for ligne in DB.get_rows_from_attr("kind_id", kind_id) or []:
                nom = (ligne.get("name") or "").strip()
                if nom and nom not in par_nom:
                    type_ = ligne.get("type") or ("texte" if "conseil" in nom.lower() else "float")
                    par_nom[nom] = {"nom": nom, "nature": nature, "type": type_}
    # La nature est dite « module » et non « entrée » : ces colonnes ne se
    # saisissent pas, et l'assistant doit pouvoir le dire à l'administrateur
    # plutôt que de lui proposer de les remplir.
    for nom in colonnes_reservees_du_parc(group_row):
        par_nom.setdefault(nom, {"nom": nom, "nature": "module", "type": "float"})
    return sorted(par_nom.values(), key=lambda champ: champ["nom"].lower())


def _champs_du_tour(tour):
    if "champs_affichage" not in tour.memoire:
        tour.memoire["champs_affichage"] = champs_affichables(tour.group_row)
    return tour.memoire["champs_affichage"]


def _lister_champs(arguments, tour):
    recherche = simplify(arguments.get("recherche") or "")
    limite = min(arguments.get("limite") or LIMITE_CHAMPS, LIMITE_CHAMPS)
    trouves = [c for c in _champs_du_tour(tour) if not recherche or recherche in simplify(c["nom"])]
    return ResultatOutil(True, {
        "total": len(trouves),
        "champs": [
            {"nom": c["nom"], "nature": c["nature"],
             "type": "liste fermée" if "\\" in c["type"] or "/" in c["type"] else c["type"]}
            for c in trouves[:limite]
        ],
        "tronque": len(trouves) > limite,
    }, f"{len(trouves)} champ(s) trouvé(s)")


def _outil_lister_champs():
    return Outil(
        nom="lister_champs",
        description=(
            "Liste les données que ce template peut afficher : entrées et indicateurs des méthodes "
            "du groupe, éventuellement filtrés par un mot de leur nom."
        ),
        parametres={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "recherche": {"type": "string", "maxLength": 100},
                "limite": {"type": "integer", "minimum": 1, "maximum": LIMITE_CHAMPS},
            },
        },
        executer=_lister_champs,
        libelle=lambda a: (
            f"Recherche des champs « {a['recherche']} »" if a.get("recherche")
            else "Lecture des champs du parc"
        ),
    )


# ── Modification par l'assistant de templates ────────────────────────────────


def _outil_modifier(type_template, titre):
    def executer(arguments, tour):
        courant = _template_affiche(tour, type_template)
        # Les cartes que le sommaire range : une par règle nommée, défauts compris.
        cartes = noms_des_cartes_de(courant) if type_template == agent_template.PAGE_CARTE else None
        try:
            rapport, _usage = agent_template.proposer(
                tour.client,
                type_template=type_template,
                demande=arguments["consigne"],
                template_courant=courant,
                colonnes=noms_de_colonnes(tour.group_row),
                cartes=cartes,
                model=tour.modele,
            )
        except AlbertError as exc:
            # Le sous-appel est lourd et peut échouer seul : le modèle peut alors
            # l'expliquer ou réessayer, sans perdre la conversation.
            logger.warning("agent d'affichage : proposition impossible : %s", exc.code)
            return ResultatOutil(False, {"erreur": exc.code}, "La proposition a échoué")
        return _resultat_proposition(rapport, type_template, titre, tour)

    description = (
        "Prépare une version modifiée du template selon une consigne précise et "
        "complète, en français. Rien n'est appliqué : l'utilisateur valide."
    )
    if type_template == agent_template.PAGE_CARTE:
        description += (
            " Sommaire des fonds, bulles, déplacement et LCZ seulement : les règles des fonds, "
            "les données affichées et les flux WFS ont leurs propres outils."
        )
    return Outil(
        nom="modifier_template",
        description=description,
        parametres={
            "type": "object",
            "additionalProperties": False,
            "required": ["consigne"],
            "properties": {"consigne": {"type": "string", "minLength": 1, "maxLength": 4000}},
        },
        executer=executer,
        libelle=lambda a: "Préparation de la modification",
    )


def _resultat_proposition(rapport, type_template, titre, tour):
    if not rapport.get("appel_effectue"):
        return ResultatOutil(False, {"erreur": rapport.get("erreur")}, "Aucune proposition")

    propose = rapport.get("propose")
    diff = rapport.get("diff")
    if propose and type_template == agent_template.PAGE_CARTE:
        # Le panneau applique une page carte bloc par bloc, d'après ce diff : il doit
        # dire tout ce qui change depuis ce que l'éditeur affichait, propositions
        # précédentes du tour comprises — pas seulement depuis la dernière.
        diff = agent_template.diff(template_initial(tour, type_template), propose, type_template)
    proposition = {
        "type": "template",
        "titre": f"Modification — {titre}",
        "template_type": type_template,
        "template": propose,
        "refuse": rapport.get("refuse"),
        "commentaire": rapport.get("commentaire") or "",
        "erreurs": rapport.get("erreurs") or [],
        "avertissements": rapport.get("avertissements") or [],
        "diff": diff,
    }
    # Le template lui-même ne repart pas au modèle : il est long, et ce dont celui-ci
    # a besoin pour rendre compte tient dans le diff et les messages du gardien.
    donnees = {
        "statut": "proposé, en attente de validation par l'utilisateur" if propose
        else "refusé par la validation du serveur",
        "diff": rapport.get("diff"),
        "commentaire": rapport.get("commentaire"),
        "erreurs": rapport.get("erreurs") or [],
        "avertissements": rapport.get("avertissements") or [],
    }
    if propose:
        # Une consigne suivante, dans le même tour, part de cette version.
        tour.memoire["template"] = propose
    return ResultatOutil(
        ok=bool(propose),
        donnees=donnees,
        resume="Proposition prête" if propose else "Proposition refusée par la validation",
        propositions=[proposition],
    )


# ── Définitions ──────────────────────────────────────────────────────────────


def _consigne_template(objet):
    return (
        f"Tu aides un administrateur à paramétrer {objet}. Lis le template avant d'en "
        "parler. Pour une question, réponds. Pour un changement, appelle "
        "« modifier_template » avec une consigne complète et précise, en nommant les "
        "champs exacts trouvés par « lister_champs », puis résume le diff obtenu, "
        "signale tout élément retiré et les avertissements. Si une donnée demandée "
        "n'existe pas dans ce parc, dis-le au lieu de la remplacer par une autre. "
        "Les éléments de MODULE (relevés de capteurs, contrôle qualité, gains, "
        "degrés-heures, besoins thermiques, flux par paroi, météo, enveloppe, "
        "température du sol) sont l'exception : ils ne nomment aucun champ, "
        "« lister_champs » ne les connaît pas, et leur absence de cette liste ne "
        "veut pas dire que le parc n'en a pas. En poser un ouvre la lecture de ce "
        "résultat à tous les membres du groupe, sur tous ses bâtiments : préviens-en "
        "l'administrateur quand tu en ajoutes un. "
        "Les champs de nature « module » sont autre chose : ce sont de vraies "
        "colonnes du parc, remplies par un module métier et non saisies. Elles "
        "s'affichent comme n'importe quelle colonne — c'est ainsi que se montrent "
        "les besoins, degrés-heures et températures maximales du Bilan thermique, "
        "pour lesquels il n'existe aucun élément propre. Ne propose jamais de les "
        "remplir : toute saisie y est refusée et remplacée au prochain calcul."
    )


def _definition(type_template, titre, objet, exemples, *, consigne=None, outils_en_plus=None):
    def outils(_tour):
        return [
            _outil_lire(type_template),
            _outil_lister_champs(),
            _outil_modifier(type_template, titre),
            *(outils_en_plus() if outils_en_plus else []),
        ]

    def message_contexte(tour):
        template = _template_affiche(tour, type_template)
        etat = "Un template est en place." if template else "Aucun template n'est en place."
        return (
            f"Parc : {tour.group_row.get('name')}. {etat} "
            f"{len(_champs_du_tour(tour))} données (entrées et indicateurs) sont affichables pour ce parc."
        )

    return DefinitionAgent(
        id=type_template,
        titre=titre,
        description=f"Répond à vos questions sur {objet} et prépare les modifications demandées.",
        page="parametrage",
        exemples=exemples,
        consigne=consigne or _consigne_template(objet),
        autorise=lambda autorisation, group_id: autorisation.admin() and autorisation.group(group_id),
        outils=outils,
        message_contexte=message_contexte,
    )


DEFINITIONS = (
    _definition(
        agent_template.CARTE, "Carte d'identité", "la carte d'identité d'un bâtiment",
        (
            "Quels champs la carte affiche-t-elle aujourd'hui ?",
            "Ajoute l'année de construction sous l'adresse.",
            "Ajoute les besoins de chauffage et de froid calculés, en tuiles, "
            "avec la mention du résultat périmé.",
            "Ajoute les gains de performance réelle en tableau, par compteur, "
            "avec les DJU et les indicateurs IPMVP.",
        ),
    ),
    _definition(
        agent_template.TABLEAU, "Tableau de bord", "le tableau de bord statistique du parc",
        (
            "Que montre le tableau de bord actuellement ?",
            "Ajoute une répartition des bâtiments par usage.",
            "Ajoute un récapitulatif du contrôle qualité des capteurs, avec ce "
            "qu'il reste de fiable.",
            "Ajoute la distribution des gains en excluant les bâtiments qui "
            "échouent au contrôle qualité.",
        ),
    ),
    _definition(
        agent_template.PAGE_CARTE, "Page carte", "la page carte géographique",
        (
            "Que voit-on au survol d'un bâtiment ?",
            "Quelles règles écrivent dans les données de ce groupe, et d'où viennent-elles ?",
            "Ajoute une règle : la zone de risque RGA vient de l'attribut de niveau du fond des argiles.",
            "Range les cotations RGA dans une catégorie « Retrait-gonflement » de la liste affichée.",
        ),
        consigne=carto.CONSIGNE,
        outils_en_plus=carto.outils,
    ),
)
