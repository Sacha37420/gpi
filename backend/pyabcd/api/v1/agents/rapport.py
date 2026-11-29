"""
L'assistant « Rapport de parc », à droite de la page d'analyse.

**Ce qu'il fait, et ce qu'il ne fait pas.** Il lit l'instantané que la page
affiche, il réordonne des sections, il nomme des familles de profils, et il
rédige des textes. Il n'écrit **aucun chiffre** : les valeurs d'un rapport
arrivent par des placeholders d'un vocabulaire fermé, résolus au rendu depuis
l'instantané. C'est l'invariant de cet agent, et il est tenu par trois choses à
la fois — la consigne le dit, le gardien refuse un placeholder hors vocabulaire,
et il **avertit** sur un nombre écrit hors placeholder, avertissement montré à
côté de la proposition.

**Il ne lit pas le parc : il lit ce que la page affiche.** Les chiffres viennent
du `contexte` de la requête, c'est-à-dire de l'instantané déjà calculé et déjà
montré à l'utilisateur. Deux raisons, et la seconde est la vraie :

1. un second `/v1/parcinstantane` coûterait un calcul complet de parc par tour ;
2. il porterait une **autre date**. L'agent décrirait alors un parc que le
   document affiché ne montre pas, et personne ne pourrait dire laquelle des
   deux lectures a raison. « Un appel, une réponse, une date » vaut aussi pour
   ce qui parle du rapport.

Le `contexte` n'est pas une source de confiance — c'est le navigateur qui
l'envoie —, et il n'a pas à l'être : rien de ce qui en sort n'est écrit. Il part
au modèle, et revient sous forme de proposition qu'un administrateur enregistre
par l'endpoint d'écriture, qui repasse par le gardien.

**Un seul outil touche la base** : `lire_batiment`, pour les conseils et les
alertes d'un bâtiment, que le croisement ne lit jamais (ce sont des colonnes de
texte). Il est **borné aux bâtiments du classement**, pour une raison de principe
autant que de coût : un agent qui peut lire n'importe quel bâtiment du parc est
un chemin de lecture de plus, que personne n'a demandé. Ce n'est pas une
frontière de droits — un membre du groupe lit déjà n'importe quel bâtiment de
son parc par la page des fiches —, c'est une frontière de surface.

**Droits.** Appartenance au groupe, soit ce que demande déjà le tableau de bord.
**Enregistrer** le plan reste ADMIN, par `/v1/groupsetrapporttemplate` : l'agent
ne fait que poser un plan dans la page, un administrateur l'enregistre ou ne
l'enregistre pas.

Voir `.doc/documentation_technique/11-rapport-de-parc.md`, § 9.
"""

import json
import logging
import re

from ..albert.errors import AlbertError
from ..Database.BDD import database
from ..display import agent_rapport
from ..display.guard import verifier_rapport
from ..display.schemas import CONTENU_MAX
from ..endpoints.groups.group_catalogue import (
    elements_du_tableau, kind_ids_du_groupe, noms_de_colonnes,
)
from ..Utils.Text import simplify
from .outils import DefinitionAgent, Outil, ResultatOutil

logger = logging.getLogger("pyabcd.agents")

#: Un détail de section ne doit pas remplir à lui seul la fenêtre du modèle.
MAX_DETAIL = 6000

#: Indicateurs énumérés par `lire_parc` et par `lire_statistiques`.
MAX_INDICATEURS = 200

#: Bâtiments détaillés par `lire_croisement`, défaut et plafond. Le classement
#: complet peut en porter cinq cents : les énumérer remplirait la fenêtre sans
#: rien apprendre de plus que ses premières lignes.
PIRES_DEFAUT = 8
PIRES_MAX = 30

#: Bâtiments non analysables nommés en exemple. Leur **nombre** est ce qui
#: compte ; la liste entière peut faire la moitié du parc.
MAX_EXEMPLES = 10

#: Sections rédigées en un appel de `rediger`.
MAX_TEXTES = 20

#: Les deux familles de colonnes de texte d'une fiche. Mêmes motifs que
#: `fiche-data.service.ts` : les conseils sont des valeurs **calculées**, les
#: alertes des **entrées**, et c'est pourquoi ils se lisent dans deux tables.
MOTIF_CONSEIL = re.compile(r"^conseil", re.IGNORECASE)
MOTIF_ALERTE = re.compile(r"^alerte", re.IGNORECASE)


# ── Le plan sur lequel on travaille ──────────────────────────────────────────


def _objet(brut):
    """Un plan relu : un objet non vide, ou `None`."""
    if isinstance(brut, str) and brut:
        try:
            brut = json.loads(brut)
        except ValueError:
            return None
    return brut if isinstance(brut, dict) and brut else None


def plan_initial(tour):
    """Le plan que la page affichait à l'envoi du message.

    Même parti que `templates.template_initial`, et pour la même raison : la page
    peut afficher un plan non enregistré — celui livré avec l'application quand
    le groupe n'en a aucun, ou une proposition appliquée plus tôt. C'est lui qui
    fait foi, et c'est la référence des diffs rendus au panneau. La base ne sert
    que si la page n'a rien transmis.
    """
    candidat = (tour.contexte or {}).get("plan")
    if candidat is None:
        candidat = (tour.group_row or {}).get("rapporttemplate")
    return _objet(candidat)


def plan_en_cours(tour):
    """La dernière proposition du tour, sinon le plan initial.

    C'est ce dont part le geste suivant, pour que deux consignes d'un même tour
    s'enchaînent au lieu de s'écraser.
    """
    if "plan" in tour.memoire:
        return tour.memoire["plan"]
    return plan_initial(tour)


# ── Ce que la page affiche ───────────────────────────────────────────────────


def _instantane(tour):
    brut = (tour.contexte or {}).get("instantane")
    return brut if isinstance(brut, dict) else {}


def _entete(tour):
    brut = _instantane(tour).get("instantane")
    return brut if isinstance(brut, dict) else {}


def _croisement(tour):
    brut = _instantane(tour).get("croisement")
    return brut if isinstance(brut, dict) else None


def _indicateurs(tour):
    brut = _instantane(tour).get("indicateurs")
    return brut if isinstance(brut, dict) else {}


def _sections_instantane(tour):
    brutes = _instantane(tour).get("sections")
    return [s for s in brutes if isinstance(s, dict)] if isinstance(brutes, list) else []


def _elements(tour):
    """Les éléments du tableau de bord **affiché**, en `{identifiant: élément}`.

    Lus dans le contexte et non en base, et c'est important : un groupe sans
    `globaltemplate` enregistré affiche quand même un tableau de bord, celui
    livré avec l'application, dont le serveur ne connaît pas les identifiants.
    Sans cette lecture, tout chapitre citant ses éléments serait refusé.

    Repli sur le tableau enregistré, puis sur `None` — « liste inconnue », qui
    laisse l'énumération du schéma ouverte et fait taire le gardien sur ce point.
    Le contexte ne peut ici que **restreindre** ce que l'agent a le droit de
    citer, jamais l'élargir : l'enregistrement, lui, revérifie sur la liste que
    le serveur lit lui-même.
    """
    if "elements" in tour.memoire:
        return tour.memoire["elements"]

    brutes = (tour.contexte or {}).get("elements")
    table = None
    if isinstance(brutes, list):
        table = {
            e["id"]: e for e in brutes
            if isinstance(e, dict) and isinstance(e.get("id"), str) and e["id"]
        } or None
    if table is None:
        table = elements_du_tableau(tour.group_row)

    tour.memoire["elements"] = table
    return table


def _methodes(tour):
    """`[{"kind_id": …, "nom": …}]` — les méthodes du parc, telles que la page les a."""
    if "methodes" in tour.memoire:
        return tour.memoire["methodes"]

    brutes = (tour.contexte or {}).get("methodes")
    methodes = []
    if isinstance(brutes, list):
        for brute in brutes:
            if not isinstance(brute, dict):
                continue
            kind_id = brute.get("kind_id")
            if isinstance(kind_id, int) and not isinstance(kind_id, bool):
                methodes.append({"kind_id": kind_id, "nom": brute.get("nom") or None})
    if not methodes:
        # Sans la liste de la page, les kinds du groupe — sans leurs noms, que
        # seule la page connaît sans un appel de plus.
        methodes = [{"kind_id": k, "nom": None} for k in kind_ids_du_groupe(tour.group_row)]

    tour.memoire["methodes"] = methodes
    return methodes


def _kinds(tour):
    return [m["kind_id"] for m in _methodes(tour)]


def _colonnes(tour):
    """Les noms d'affichage connus du groupe, pour le gardien. Lu une fois par tour."""
    if "colonnes" not in tour.memoire:
        tour.memoire["colonnes"] = noms_de_colonnes(tour.group_row)
    return tour.memoire["colonnes"]


def _nom_de_methode(tour, kind_id):
    if kind_id == -1:
        return "toutes les méthodes"
    for methode in _methodes(tour):
        if methode["kind_id"] == kind_id:
            return methode["nom"] or f"méthode {kind_id}"
    return f"méthode {kind_id}"


def etiquette(batiment):
    """Comment nommer un bâtiment. Miroir de `rapport-rendu.etiquetteBatiment`.

    Son identifiant interne ne se lit pas : un rapport écrit « S1 / B3 ». Les
    deux implémentations doivent dire la même chose, sans quoi l'agent nommerait
    un bâtiment autrement que le document qu'il décrit.
    """
    if not isinstance(batiment, dict):
        return "—"
    identifiants = batiment.get("identifiants")
    morceaux = []
    if isinstance(identifiants, dict):
        for cle in ("id_site", "id_batiment", "id_section"):
            valeur = identifiants.get(cle)
            if valeur is not None and str(valeur).strip():
                morceaux.append(str(valeur))
    return " / ".join(morceaux) if morceaux else f"#{batiment.get('id')}"


# ── lire_plan ────────────────────────────────────────────────────────────────


NOTE_SANS_PLAN = (
    "Aucun plan n'est arrivé de la page. Produis le rapport à l'écran pour que je "
    "puisse le lire, ou demande-moi un plan complet : je partirai de rien."
)


def _resume_du_plan(plan):
    if not plan:
        return {"vide": True, "note": NOTE_SANS_PLAN}
    sections = plan.get("sections")
    sections = sections if isinstance(sections, list) else []
    return {
        "version": plan.get("version"),
        "couverture": plan.get("couverture"),
        "sommaire": plan.get("sommaire"),
        "pied": plan.get("pied"),
        "croisement": plan.get("croisement"),
        "fiches": plan.get("fiches"),
        "chapitres_par_methode": plan.get("chapitres_par_methode"),
        "sections": [
            {
                "rang": rang,
                "id": s.get("id"),
                "type": s.get("type"),
                "titre": s.get("titre"),
            }
            for rang, s in enumerate(sections) if isinstance(s, dict)
        ],
        "note": "L'ORDRE de cette liste est l'ordre du document.",
    }


def _lire_plan(arguments, tour):
    plan = plan_en_cours(tour)
    cible = arguments.get("section")
    if not cible:
        return ResultatOutil(True, _resume_du_plan(plan), "Plan lu")

    sections = (plan or {}).get("sections")
    trouvee = next(
        (s for s in (sections if isinstance(sections, list) else [])
         if isinstance(s, dict) and s.get("id") == cible),
        None,
    )
    if trouvee is None:
        return ResultatOutil(
            False,
            {"erreur": "section inconnue", "plan": _resume_du_plan(plan)},
            f"Section « {cible} » introuvable",
        )
    texte = json.dumps(trouvee, ensure_ascii=False)
    return ResultatOutil(True, texte[:MAX_DETAIL], f"Section « {cible} » lue")


def _outil_lire_plan():
    return Outil(
        nom="lire_plan",
        description=(
            "Lit le plan de rapport affiché par la page, modifications non enregistrées "
            "comprises : son sommaire dans l'ordre du document, ou le détail d'une "
            "section si « section » est donné."
        ),
        parametres={
            "type": "object",
            "additionalProperties": False,
            "properties": {"section": {"type": "string", "maxLength": 64}},
        },
        executer=_lire_plan,
        libelle=lambda a: (
            f"Lecture de la section « {a['section']} »" if a.get("section")
            else "Lecture du plan du rapport"
        ),
    )


# ── lire_parc ────────────────────────────────────────────────────────────────


NOTE_SANS_INSTANTANE = (
    "Aucun instantané n'est arrivé de la page : le rapport n'a pas été produit. Je ne "
    "peux donc citer aucun chiffre. Demande à produire le rapport, puis reviens."
)

#: Ce que `lire_parc` dit de chaque indicateur. `completude` est de premier rang
#: et non note de bas de page : un indicateur renseigné sur un tiers du parc ne
#: se commente pas comme un indicateur complet.
CHAMPS_INDICATEUR_LU = (
    "nom", "kind", "finale", "reservee", "unite", "seuils", "sens",
    "renseignes", "incomplets", "absents", "completude",
    "categories", "categories_raison", "texte",
)


def _indicateur_lu(colonne, description):
    lu = {"colonne": colonne}
    for champ in CHAMPS_INDICATEUR_LU:
        if champ in description:
            lu[champ] = description[champ]
    return lu


def _lire_parc(arguments, tour):
    entete = _entete(tour)
    if not entete:
        return ResultatOutil(False, {"note": NOTE_SANS_INSTANTANE}, "Aucun instantané")

    indicateurs = _indicateurs(tour)
    elements = _elements(tour)
    croisement = _croisement(tour)

    donnees = {
        "parc": tour.group_row.get("name"),
        "date_instantane": entete.get("date"),
        "populations": entete.get("populations"),
        "filtres_lisibles": entete.get("filtres_lisibles"),
        "methodes": _methodes(tour),
        "elements_du_tableau": (
            [f"{i} ({(e or {}).get('type')})" for i, e in elements.items()]
            if isinstance(elements, dict) else None
        ),
        "croisement_demande": croisement is not None,
        "indicateurs": [
            _indicateur_lu(colonne, description)
            for colonne, description in list(indicateurs.items())[:MAX_INDICATEURS]
            if isinstance(description, dict)
        ],
        "indicateurs_tronques": len(indicateurs) > MAX_INDICATEURS,
        "note": (
            "`populations.parc` est le parc ENTIER, sans filtre : c'est lui que "
            "résout {{parc.effectif}}, et c'est sur lui que portent les statistiques "
            "de « lire_statistiques ». Le croisement, lui, porte sur la population la "
            "plus restreinte — « lire_croisement » le dit."
        ),
    }
    return ResultatOutil(
        True, donnees,
        f"{(entete.get('populations') or {}).get('parc')} bâtiment(s), "
        f"{len(donnees['indicateurs'])} indicateur(s)",
    )


def _outil_lire_parc():
    return Outil(
        nom="lire_parc",
        description=(
            "Lit ce que l'instantané affiché dit du parc : populations, filtres en "
            "français, méthodes de calcul, éléments du tableau de bord citables, et la "
            "complétude de chaque indicateur."
        ),
        parametres={"type": "object", "additionalProperties": False, "properties": {}},
        executer=_lire_parc,
        libelle=lambda a: "Lecture du parc",
    )


# ── lire_statistiques ────────────────────────────────────────────────────────


def _statistiques_de(colonne, description, stats):
    """Les chiffres d'un indicateur sur le parc entier, nommés comme les placeholders."""
    lu = {
        "colonne": colonne,
        "nom": (description or {}).get("nom") or colonne,
        "moyenne": stats.get("mean"),
        "mediane": stats.get("median"),
        "q1": stats.get("q1"),
        "q3": stats.get("q3"),
        "min": stats.get("min"),
        "max": stats.get("max"),
        "renseignes": stats.get("valid_count"),
        "incomplets": (stats.get("count") or 0) - (stats.get("valid_count") or 0),
    }
    categories = stats.get("categories")
    if isinstance(categories, dict):
        lu["categories"] = categories
    else:
        # Une grandeur physique sans seuils déclarés : pas de catégories, et la
        # raison est dans l'indicateur. L'absence se dit, elle ne se devine pas.
        lu["categories"] = None
        if (description or {}).get("categories_raison"):
            lu["categories_raison"] = description["categories_raison"]
    return lu


def _voulu(description, colonne, demandes):
    if not demandes:
        return True
    nom = (description or {}).get("nom")
    return colonne in demandes or (nom is not None and nom in demandes)


def _lire_statistiques(arguments, tour):
    sections = _sections_instantane(tour)
    if not sections:
        return ResultatOutil(False, {"note": NOTE_SANS_INSTANTANE}, "Aucun instantané")

    kind_demande = arguments.get("kind_id")
    demandes = {d for d in (arguments.get("indicateurs") or []) if isinstance(d, str)}
    indicateurs = _indicateurs(tour)

    chapitres = []
    for section in sections:
        kind_id = section.get("kind_id")
        if kind_demande is not None and kind_id != kind_demande:
            continue
        statistiques = section.get("statistiques")
        statistiques = statistiques if isinstance(statistiques, dict) else {}

        lus = []
        for colonne in (section.get("parameters") or []):
            if not isinstance(colonne, str) or len(lus) >= MAX_INDICATEURS:
                continue
            description = indicateurs.get(colonne)
            if not _voulu(description, colonne, demandes):
                continue
            par_population = statistiques.get(colonne)
            if not isinstance(par_population, dict):
                continue
            stats = par_population.get("no_filter")
            if isinstance(stats, dict):
                lus.append(_statistiques_de(colonne, description, stats))

        chapitres.append({
            "kind_id": kind_id,
            "methode": _nom_de_methode(tour, kind_id),
            "indicateurs": lus,
            "sans_valeur": [c for c in (section.get("ignores") or [])],
            "colonnes_de_texte": [c for c in (section.get("textes") or [])],
        })

    donnees = {
        "chapitres": chapitres,
        "note": (
            "Chiffres de l'instantané affiché, sur le PARC ENTIER : ce sont exactement "
            "ceux que résoudront {{indicateur:<nom>.moyenne}} et ses variantes, qui "
            "lisent eux aussi la population sans filtre. Ne les recopie jamais dans un "
            "texte : écris le placeholder, et le rendu mettra la valeur du jour. "
            "`q1`, `q3`, `moyenne` et `mediane` n'existent que pour un indicateur "
            "cité par un chapitre ; un indicateur que seul le croisement nomme n'a que "
            "`incomplets` et `renseignes`."
        ),
    }
    total = sum(len(c["indicateurs"]) for c in chapitres)
    return ResultatOutil(
        True, donnees, f"{total} indicateur(s) sur {len(chapitres)} chapitre(s)",
    )


def _outil_lire_statistiques():
    return Outil(
        nom="lire_statistiques",
        description=(
            "Lit les chiffres de l'instantané affiché, chapitre par chapitre : moyenne, "
            "médiane, quartiles, extrêmes, complétude et comptes par catégorie. Jamais "
            "recalculés. « kind_id » restreint à une méthode (-1 = toutes), "
            "« indicateurs » à des noms ou des colonnes précis."
        ),
        parametres={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "kind_id": {"type": "integer"},
                "indicateurs": {
                    "type": "array",
                    "maxItems": 50,
                    "items": {"type": "string", "maxLength": 200},
                },
            },
        },
        executer=_lire_statistiques,
        libelle=lambda a: (
            f"Statistiques de la méthode {a['kind_id']}" if a.get("kind_id") is not None
            else "Statistiques du parc"
        ),
    )


# ── lire_croisement ──────────────────────────────────────────────────────────


#: Ce qu'un écart au parc doit valoir pour être nommé dans un profil. Même
#: valeur que `statistiques.croisement.ECART_DISTINCTIF` : un profil dont on
#: nommerait des écarts de 0,05 décrirait du bruit.
ECART_NOMMABLE = 0.3

LIBELLES_POPULATION = {
    "parc": "tout le parc",
    "filtre_principal": "la sélection du filtre principal",
    "filtre_secondaire": "la sélection des deux filtres",
}


def _ecartes_du_croisement(croisement):
    """Combien de bâtiments le croisement a écartés. C'est ce que résout
    `{{croisement.ecartes}}`, et les deux doivent dire le même nombre."""
    ecartes = croisement.get("ecartes")
    if not isinstance(ecartes, dict):
        return None
    return (ecartes.get("completude") or 0) + (ecartes.get("aucune_valeur") or 0)


def _profil_lu(profil, noms):
    ecarts = profil.get("ecarts_au_parc")
    ecarts = ecarts if isinstance(ecarts, dict) else {}
    marquants = {
        noms.get(colonne, colonne): valeur
        for colonne, valeur in ecarts.items()
        if isinstance(valeur, (int, float)) and abs(valeur) >= ECART_NOMMABLE
    }
    return {
        "classe": profil.get("classe"),
        "effectif": profil.get("effectif"),
        "severite_moyenne": profil.get("severite_moyenne"),
        "completude_moyenne": profil.get("completude_moyenne"),
        # Les noms d'affichage, et non les colonnes : c'est ce qu'un texte écrit,
        # et c'est aussi ce que {{classe:<n>.distinctifs}} affichera.
        "distinctifs": [noms.get(c, c) for c in (profil.get("distinctifs") or [])],
        "ecarts_marquants": marquants,
    }


def _batiment_lu(rang, batiment, noms):
    return {
        "rang": rang,
        "id": batiment.get("id"),
        "etiquette": etiquette(batiment),
        "classe": batiment.get("classe"),
        "severite": batiment.get("severite"),
        "completude": batiment.get("completude"),
        "contributions": [
            {
                "nom": c.get("nom") or noms.get(c.get("indicateur"), c.get("indicateur")),
                "classe": c.get("classe"),
                "valeur": c.get("valeur"),
                "ecart_au_parc": c.get("ecart_au_parc"),
            }
            for c in (batiment.get("contributions") or []) if isinstance(c, dict)
        ],
        "substitues": batiment.get("substitues") or [],
        "manquants": batiment.get("manquants") or [],
    }


def _lire_croisement(arguments, tour):
    croisement = _croisement(tour)
    if croisement is None:
        return ResultatOutil(
            False,
            {"note": "Le plan affiché ne demande aucun croisement : il n'y a ni "
                     "familles de profils ni classement. Un plan sans `croisement` ne "
                     "peut porter ni section « synthese » ni fiches « pires »."},
            "Aucun croisement",
        )

    combien = arguments.get("pires")
    if not isinstance(combien, int) or isinstance(combien, bool):
        combien = PIRES_DEFAUT
    combien = max(0, min(combien, PIRES_MAX))

    noms = croisement.get("noms")
    noms = noms if isinstance(noms, dict) else {}
    batiments = [b for b in (croisement.get("batiments") or []) if isinstance(b, dict)]
    par_id = {b.get("id"): b for b in batiments}
    non_analysables = [
        b for b in (croisement.get("non_analysables") or []) if isinstance(b, dict)
    ]

    donnees = {
        "kind_id": croisement.get("kind_id"),
        "methode_du_croisement": _nom_de_methode(tour, croisement.get("kind_id")),
        "population": LIBELLES_POPULATION.get(
            croisement.get("population"), croisement.get("population")),
        "effectif_parc": croisement.get("effectif_parc"),
        "effectif_analyse": croisement.get("effectif_analyse"),
        "ecartes": croisement.get("ecartes"),
        "regroupement": croisement.get("methode"),
        "regroupement_raison": croisement.get("methode_raison"),
        "classes": croisement.get("classes"),
        "indicateurs": [
            {"colonne": c, "nom": noms.get(c, c)}
            for c in (croisement.get("indicateurs") or []) if isinstance(c, str)
        ],
        "indicateurs_ecartes": croisement.get("indicateurs_ecartes") or [],
        "profils": [
            _profil_lu(p, noms)
            for p in (croisement.get("profils") or []) if isinstance(p, dict)
        ],
        "classement": [
            _batiment_lu(rang, b, noms)
            for rang, b in enumerate(batiments[:combien], start=1)
        ],
        # `classement_lu` est ce que la page a transmis, pas le total : celui des
        # bâtiments classés est `effectif_analyse`. Les confondre ferait écrire
        # « cinquante bâtiments classés » sur un parc qui en compte cinq cents.
        "classement_lu": len(batiments),
        "classement_tronque": bool(croisement.get("classement_tronque")),
        "pires": [
            etiquette(par_id.get(identifiant) or {"id": identifiant})
            for identifiant in (croisement.get("pires") or [])
        ],
        "non_analysables": {
            # Le compte exact vient des écarts, qui ne sont jamais tronqués ; la
            # liste, elle, peut l'être, et un compte tiré d'elle mentirait.
            "nombre": _ecartes_du_croisement(croisement),
            "exemples": [etiquette(b) for b in non_analysables[:MAX_EXEMPLES]],
        },
        "note": (
            "La matrice des valeurs par bâtiment n'est jamais rendue ici : des "
            "profils, un classement plafonné, des contributions. `severite` est la "
            "moyenne des classes de sévérité (1 = très bon, 4 = très mauvais) ; une "
            "contribution ne porte que des valeurs RÉELLES, jamais une valeur "
            "substituée pour le regroupement. Les classes sont numérotées par "
            "sévérité CROISSANTE : la dernière est la plus critique."
        ),
    }
    return ResultatOutil(
        True, donnees,
        f"{croisement.get('classes') or 'aucune'} famille(s), "
        f"{len(donnees['classement'])} bâtiment(s) détaillé(s)",
    )


def _outil_lire_croisement():
    return Outil(
        nom="lire_croisement",
        description=(
            "Lit le croisement de l'instantané affiché : familles de profils et leurs "
            "indicateurs distinctifs, écarts au parc, classement des plus critiques "
            "avec ce qui explique leur place, et ce qui a été écarté. « pires » dit "
            f"combien de bâtiments détailler ({PIRES_DEFAUT} par défaut, {PIRES_MAX} au plus). "
            "La matrice n'est jamais rendue."
        ),
        parametres={
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "pires": {"type": "integer", "minimum": 0, "maximum": PIRES_MAX},
            },
        },
        executer=_lire_croisement,
        libelle=lambda a: "Lecture du croisement",
    )


# ── lire_batiment ────────────────────────────────────────────────────────────


def _bornes_du_classement(tour):
    """Les identifiants que `lire_batiment` accepte, et eux seuls."""
    croisement = _croisement(tour) or {}
    admis = set()
    for batiment in croisement.get("batiments") or []:
        if isinstance(batiment, dict) and isinstance(batiment.get("id"), int):
            admis.add(batiment["id"])
    for batiment in croisement.get("non_analysables") or []:
        if isinstance(batiment, dict) and isinstance(batiment.get("id"), int):
            admis.add(batiment["id"])
    for identifiant in croisement.get("pires") or []:
        if isinstance(identifiant, int) and not isinstance(identifiant, bool):
            admis.add(identifiant)
    return admis


def _colonnes_de_texte(group_row):
    """`(conseils, alertes)`, chacun `{colonne: nom d'affichage}`.

    Les conseils sont déclarés comme valeurs **calculées** (`indicators`), les
    alertes comme **entrées** (`inputs`) : c'est la distinction de
    `fiche-data.service.ts`, et elle décide de la table où lire la valeur.
    """
    conseils, alertes = {}, {}
    kinds = kind_ids_du_groupe(group_row)
    for table, motif, cible in (("indicators", MOTIF_CONSEIL, conseils),
                                ("inputs", MOTIF_ALERTE, alertes)):
        DB = database(table)
        for kind_id in kinds:
            for ligne in DB.get_rows_from_attr("kind_id", kind_id) or []:
                nom = (ligne.get("name") or "").strip()
                colonne = simplify(nom)
                if nom and colonne and motif.match(nom):
                    cible.setdefault(colonne, nom)
    return conseils, alertes


def _valeurs_de_texte(group_row, suffixe, colonnes, bat_id):
    """`{nom d'affichage: valeur}` pour un bâtiment, les vides écartés.

    La ligne entière est lue puis **filtrée** sur les colonnes demandées : rien
    d'autre ne sort d'ici. Une colonne absente de la table est simplement
    omise — un parc n'a pas toutes les colonnes de toutes ses méthodes.
    """
    if not colonnes:
        return {}
    prefixe = (group_row or {}).get("tablename")
    if not prefixe:
        return {}
    DB = database(f"{prefixe}{suffixe}")
    if not DB.check().exist():
        return {}
    presentes = [c for c in colonnes if c in set(DB.get_columns())]
    if not presentes:
        return {}
    lignes = DB.get_rows_from_attr("id", bat_id) or []
    if not lignes:
        return {}
    lues = {}
    for colonne in presentes:
        valeur = lignes[0].get(colonne)
        # `''` n'est pas une valeur, et `-1` veut dire « le calcul n'a pas
        # conclu » : ni l'un ni l'autre ne se commente.
        if valeur is None or (isinstance(valeur, str) and not valeur.strip()):
            continue
        if valeur == -1:
            continue
        lues[colonnes[colonne]] = valeur
    return lues


def _lire_batiment(arguments, tour):
    bat_id = arguments.get("id")
    admis = _bornes_du_classement(tour)
    if not admis:
        return ResultatOutil(
            False,
            {"note": "Aucun classement n'est arrivé de la page : je ne peux lire "
                     "aucun bâtiment. Cet outil est borné aux bâtiments du classement "
                     "du croisement, et il n'y en a pas."},
            "Aucun classement",
        )
    if bat_id not in admis:
        return ResultatOutil(
            False,
            {"erreur": "bâtiment hors du classement",
             "note": "Cet outil ne lit que les bâtiments du classement du croisement. "
                     "« lire_croisement » les énumère avec leur identifiant.",
             "admis": sorted(admis)[:PIRES_MAX]},
            f"Bâtiment {bat_id} hors du classement",
        )

    croisement = _croisement(tour) or {}
    noms = croisement.get("noms") if isinstance(croisement.get("noms"), dict) else {}
    entree = next(
        (b for b in (croisement.get("batiments") or [])
         if isinstance(b, dict) and b.get("id") == bat_id),
        None,
    )

    conseils, alertes = _colonnes_de_texte(tour.group_row)
    donnees = {
        "id": bat_id,
        "etiquette": etiquette(entree or {"id": bat_id}),
        # Les notes ne sont pas relues : le classement les porte déjà, sous la
        # méthode qui a désigné ce bâtiment. En relire d'autres montrerait des
        # notes qui ne sont pas celles qui l'ont classé.
        "classement": _batiment_lu(0, entree, noms) if entree else None,
        "conseils": _valeurs_de_texte(tour.group_row, "indicators", conseils, bat_id),
        "alertes": _valeurs_de_texte(tour.group_row, "inputs", alertes, bat_id),
        "note": (
            "Les notes et leurs écarts sont ceux du classement, sous la méthode du "
            "croisement : ce sont elles qui ont désigné ce bâtiment. Conseils et "
            "alertes sont lus dans le parc ; un conseil absent n'est pas un bâtiment "
            "sans problème, c'est une colonne non remplie. Tu peux nommer un bâtiment "
            "et citer un conseil dans un texte, mais AUCUNE de ses valeurs chiffrées : "
            "le rapport ne saurait pas les recalculer."
        ),
    }
    if entree is None:
        donnees["note_classement"] = (
            "Ce bâtiment n'est pas dans le classement détaillé : il est écarté du "
            "croisement, faute d'être assez renseigné."
        )
    return ResultatOutil(
        True, donnees,
        f"{donnees['etiquette']} : {len(donnees['conseils'])} conseil(s), "
        f"{len(donnees['alertes'])} alerte(s)",
    )


def _outil_lire_batiment():
    return Outil(
        nom="lire_batiment",
        description=(
            "Lit un bâtiment du classement du croisement : ce qui explique sa place, "
            "puis ses conseils et ses alertes, que le croisement ne lit jamais (ce sont "
            "des textes). Borné aux bâtiments du classement."
        ),
        parametres={
            "type": "object",
            "additionalProperties": False,
            "required": ["id"],
            "properties": {"id": {"type": "integer"}},
        },
        executer=_lire_batiment,
        libelle=lambda a: f"Lecture du bâtiment {a.get('id')}",
    )


# ── proposer_plan ────────────────────────────────────────────────────────────


def _proposition(plan, refuse, commentaire, erreurs, avertissements, diff):
    """La proposition rendue au panneau. Même forme que celles du document 08."""
    return {
        "type": "rapport",
        "titre": "Plan du rapport",
        "plan": plan,
        "refuse": refuse,
        "commentaire": commentaire or "",
        "erreurs": list(erreurs or []),
        "avertissements": list(avertissements or []),
        "diff": diff,
    }


def _resultat_proposition(tour, plan, refuse, commentaire, erreurs, avertissements):
    """Range une proposition : au panneau le plan, au modèle le seul diff.

    Le diff est calculé depuis le plan **initial** du tour et non depuis le
    précédent : la page remplace le plan entier par celui qu'elle accepte, et
    l'utilisateur doit lire ce qui change par rapport à ce qu'il a sous les yeux —
    propositions précédentes du même tour comprises.
    """
    diff = agent_rapport.diff(plan_initial(tour), plan) if plan else None
    proposition = _proposition(plan, refuse, commentaire, erreurs, avertissements, diff)

    # Le plan lui-même ne repart pas au modèle : il est long, et ce dont celui-ci
    # a besoin pour rendre compte tient dans le diff et les messages du gardien.
    donnees = {
        "statut": ("proposé, en attente de validation par l'utilisateur" if plan
                   else "refusé par la validation du serveur"),
        "diff": diff,
        "commentaire": commentaire,
        "erreurs": list(erreurs or []),
        "avertissements": list(avertissements or []),
    }
    if plan:
        # Une consigne suivante, dans le même tour, part de cette version.
        tour.memoire["plan"] = plan
    return ResultatOutil(
        ok=bool(plan),
        donnees=donnees,
        resume="Plan proposé" if plan else "Plan refusé par la validation",
        propositions=[proposition],
    )


def _proposer_plan(arguments, tour):
    try:
        rapport, _usage = agent_rapport.proposer(
            tour.client,
            demande=arguments["consigne"],
            plan_courant=plan_en_cours(tour),
            elements=_elements(tour),
            kinds=_kinds(tour),
            colonnes=_colonnes(tour),
            methodes=_methodes(tour),
            model=tour.modele,
        )
    except AlbertError as exc:
        # Le sous-appel est lourd et peut échouer seul : le modèle peut alors
        # l'expliquer ou réessayer, sans perdre la conversation.
        logger.warning("agent de rapport : proposition impossible : %s", exc.code)
        return ResultatOutil(False, {"erreur": exc.code}, "La proposition a échoué")

    if not rapport.get("appel_effectue"):
        return ResultatOutil(False, {"erreur": rapport.get("erreur")}, "Aucune proposition")
    return _resultat_proposition(
        tour,
        rapport.get("propose"),
        rapport.get("refuse"),
        rapport.get("commentaire"),
        rapport.get("erreurs"),
        rapport.get("avertissements"),
    )


def _outil_proposer_plan():
    return Outil(
        nom="proposer_plan",
        description=(
            "Prépare un plan de rapport modifié selon une consigne précise et complète, "
            "en français : ordre des sections, chapitres, réglages du croisement et des "
            "fiches. Rien n'est enregistré : l'utilisateur valide, et seul un "
            "administrateur enregistre."
        ),
        parametres={
            "type": "object",
            "additionalProperties": False,
            "required": ["consigne"],
            "properties": {"consigne": {"type": "string", "minLength": 1, "maxLength": 4000}},
        },
        executer=_proposer_plan,
        libelle=lambda a: "Préparation du plan",
    )


# ── rediger ──────────────────────────────────────────────────────────────────


def _rediger(arguments, tour):
    plan = plan_en_cours(tour)
    if not plan:
        return ResultatOutil(
            False, {"note": NOTE_SANS_PLAN}, "Aucun plan à rédiger",
        )

    sections = plan.get("sections")
    if not isinstance(sections, list):
        return ResultatOutil(
            False,
            {"erreur": "le plan affiché ne porte aucune liste de sections"},
            "Plan sans sections",
        )

    par_id = {
        s["id"]: rang for rang, s in enumerate(sections)
        if isinstance(s, dict) and isinstance(s.get("id"), str)
    }
    nouvelles = list(sections)
    ecrites, refus = [], []

    for texte in arguments["textes"][:MAX_TEXTES]:
        identifiant = texte.get("id")
        rang = par_id.get(identifiant)
        if rang is None:
            refus.append(
                f"« {identifiant} » n'est pas une section de ce plan ; "
                "« lire_plan » les énumère"
            )
            continue
        if nouvelles[rang].get("type") != "texte":
            refus.append(
                f"« {identifiant} » est une section de type "
                f"« {nouvelles[rang].get('type')} » : seules les sections « texte » "
                "portent du contenu rédigé. Passe par « proposer_plan » pour en "
                "changer le titre ou le type"
            )
            continue
        section = dict(nouvelles[rang])
        section["contenu"] = texte["contenu"]
        if texte.get("titre"):
            section["titre"] = texte["titre"]
        nouvelles[rang] = section
        ecrites.append(identifiant)

    if not ecrites:
        return ResultatOutil(
            False, {"erreur": "aucune section rédigée", "refus": refus},
            "Aucune section rédigée",
        )

    propose = dict(plan)
    propose["sections"] = nouvelles
    erreurs, avertissements = verifier_rapport(
        propose, elements_tableau=_elements(tour), kinds=_kinds(tour),
        colonnes=_colonnes(tour),
    )

    commentaire = f"Rédaction de {len(ecrites)} section(s) : {', '.join(ecrites)}."
    if refus:
        commentaire += " Écarté : " + " ; ".join(refus) + "."
    if erreurs:
        # Les textes refusés sont rendus sous `refuse`, comme une proposition de
        # plan refusée : l'utilisateur doit pouvoir lire ce qui a été tenté.
        return _resultat_proposition(
            tour, None, propose, commentaire, erreurs, avertissements,
        )
    resultat = _resultat_proposition(
        tour, propose, None, commentaire, [], avertissements,
    )
    resultat.donnees["refus"] = refus
    resultat.donnees["redigees"] = ecrites
    return resultat


def _outil_rediger():
    return Outil(
        nom="rediger",
        description=(
            "Écrit le contenu de sections « texte » du plan, et seulement celles-là. "
            "Le contenu est du HTML de mise en forme, et ses CHIFFRES passent par des "
            "placeholders : un nombre écrit en clair sera signalé et ne serait jamais "
            "recalculé. Rien n'est enregistré."
        ),
        parametres={
            "type": "object",
            "additionalProperties": False,
            "required": ["textes"],
            "properties": {
                "textes": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": MAX_TEXTES,
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "required": ["id", "contenu"],
                        "properties": {
                            "id": {"type": "string", "minLength": 1, "maxLength": 64},
                            "titre": {"type": "string", "maxLength": 300},
                            "contenu": {
                                "type": "string", "minLength": 1, "maxLength": CONTENU_MAX,
                            },
                        },
                    },
                },
            },
        },
        executer=_rediger,
        libelle=lambda a: f"Rédaction de {len(a.get('textes') or [])} section(s)",
    )


# ── Définition ───────────────────────────────────────────────────────────────


CONSIGNE = (
    "Tu aides un utilisateur à mettre en forme le rapport d'analyse de son parc de "
    "bâtiments. Le rapport est déjà produit à l'écran : tu en lis le plan et "
    "l'instantané, tu proposes un autre plan, et tu rédiges ses textes.\n\n"
    "**TU N'ÉCRIS AUCUN CHIFFRE.** Tu lis, tu nommes, tu ordonnes, et tu laisses les "
    "valeurs aux placeholders. Une moyenne, un effectif, un nombre de familles écrits "
    "en clair dans un texte ne seraient jamais recalculés : le rapport les afficherait "
    "tels quels sur un parc qui a changé. Écris « {{parc.effectif}} », jamais « 412 ». "
    "Le serveur te le signalera, et il aura raison.\n\n"
    "Lis avant de parler : « lire_plan » pour l'ordre du document, « lire_parc » pour "
    "les populations et la complétude, « lire_statistiques » pour les chiffres d'un "
    "chapitre, « lire_croisement » pour les familles et le classement, "
    "« lire_batiment » pour les conseils et alertes d'un bâtiment classé.\n\n"
    "Deux choses à ne pas confondre, parce qu'elles n'ont pas la même population : "
    "les statistiques et {{parc.effectif}} décrivent le parc ENTIER, sans filtre ; le "
    "croisement, lui, porte sur la population la plus restreinte par les filtres. "
    "« lire_croisement » dit laquelle. Ne présente donc pas un classement comme "
    "portant sur tout le parc si les filtres en ont retenu une partie.\n\n"
    "Pour changer la structure — ordre, ajout ou retrait de section, réglages du "
    "croisement ou des fiches —, appelle « proposer_plan » avec une consigne complète "
    "et précise. Pour écrire des textes, appelle « rediger ». Puis résume le diff "
    "obtenu, signale toute section retirée et tous les avertissements.\n\n"
    "Tu n'enregistres rien, et tu ne peux pas enregistrer : une proposition se pose "
    "dans la page, où elle reproduit le document. Seul un administrateur l'enregistre "
    "pour tout le parc, depuis l'écran de paramétrage du groupe. Dis-le quand on te "
    "demande de « garder » un plan."
)

EXEMPLES = (
    "Que contient ce rapport, et dans quel ordre ?",
    "Rédige l'introduction : ce que décrit le rapport, et sur quelle sélection.",
    "Nomme les familles de profils du croisement et écris un paragraphe sur chacune.",
    "Mets la synthèse avant les chapitres par méthode, et retire les fiches.",
)


def _message_contexte(tour):
    """La situation, en tête de la conversation : ce que la page affiche vraiment."""
    entete = _entete(tour)
    plan = plan_initial(tour)
    morceaux = [f"Parc : {tour.group_row.get('name')}."]

    if not entete:
        morceaux.append(
            "Aucun rapport n'est produit à l'écran : je n'ai ni instantané ni chiffres. "
            "Il faut produire le rapport pour que je puisse le décrire."
        )
    else:
        populations = entete.get("populations") or {}
        morceaux.append(
            f"Rapport produit le {entete.get('date')}, sur un parc de "
            f"{populations.get('parc')} bâtiments."
        )
        filtres = (entete.get("filtres_lisibles") or {}).get("principal")
        morceaux.append(f"Sélection : {filtres}." if filtres else "Aucun filtre.")
        croisement = _croisement(tour)
        if croisement:
            morceaux.append(
                f"Croisement : {croisement.get('classes') or 'aucune'} famille(s) sur "
                f"{croisement.get('effectif_analyse')} bâtiments analysés."
            )
        else:
            morceaux.append("Le plan ne demande aucun croisement.")

    if plan:
        sections = plan.get("sections")
        nombre = len(sections) if isinstance(sections, list) else 0
        morceaux.append(f"Le plan affiché porte {nombre} section(s).")
    else:
        morceaux.append("Aucun plan n'a été transmis par la page.")
    return " ".join(morceaux)


def _outils(_tour):
    return [
        _outil_lire_plan(),
        _outil_lire_parc(),
        _outil_lire_statistiques(),
        _outil_lire_croisement(),
        _outil_lire_batiment(),
        _outil_proposer_plan(),
        _outil_rediger(),
    ]


DEFINITION = DefinitionAgent(
    id="rapport_parc",
    titre="Rapport de parc",
    description=(
        "Lit le rapport affiché, en propose un autre plan et en rédige les textes. "
        "Il n'écrit aucun chiffre : les valeurs restent celles de l'instantané."
    ),
    page="analyse",
    exemples=EXEMPLES,
    consigne=CONSIGNE,
    # Lire l'instantané ne demande que ce que demande déjà le tableau de bord :
    # appartenance au groupe. Enregistrer le plan, lui, reste ADMIN, et par un
    # autre chemin — cet agent ne peut rien enregistrer.
    autorise=lambda autorisation, group_id: autorisation.group(group_id),
    outils=_outils,
    message_contexte=_message_contexte,
)
