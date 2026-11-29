"""Ce qu'un template d'affichage autorise à lire — et rien de plus.

Module **pur** : ni Django, ni base, ni réglage. Il n'importe que `schemas`,
dont il reprend les listes de types d'éléments.

**Le problème qu'il résout.** Les éléments de module d'une carte d'identité ou
d'un tableau de bord ne lisent pas des colonnes du parc : ils lisent les
résultats des deux modules métier. Or le module Bilan thermique est réservé au
rôle ADMIN, **lecture comprise** (`endpoints/thermal_balance/_access.py`), et
le compromis qui tenait jusqu'ici était que seules les colonnes projetées dans
le parc soient ouvertes à tous. Afficher un flux par paroi sur la fiche d'un
bâtiment demandait donc de choisir entre deux mauvaises réponses : réserver la
fiche à l'ADMIN, ou ouvrir le module.

**La décision prise est une troisième voie, et c'est tout l'objet de ce
module :**

    le template EST l'autorisation.

Un membre du groupe lit le bilan thermique d'un bâtiment parce que
l'administrateur a posé l'élément correspondant dans le paramétrage du
groupe — pas parce qu'il porte un rôle, pas parce qu'il a trouvé l'adresse de
l'endpoint, et pas parce qu'il l'a demandé. Le module Bilan thermique reste
fermé : ses pages, ses tâches, ses catalogues et son orchestration ne
s'ouvrent pas d'un pouce. Ce qui s'ouvre, c'est **la lecture des blocs qu'un
administrateur a explicitement mis à l'écran**.

Ce module est la charnière de ce dispositif. Il dit, pour un template donné,
quels blocs de données l'endpoint de lecture a le droit de construire. Tout
bloc non déclaré est refusé, **même si la requête le nomme** : la requête ne
porte d'ailleurs aucun nom de bloc, et c'est voulu (voir ci-dessous).

**Quatre conséquences à ne pas manquer.**

1. **L'endpoint ne reçoit jamais d'identifiant d'étude, ni de nom de bloc.**
   Il reçoit un groupe et un bâtiment. Les blocs viennent du template, l'étude
   est retrouvée depuis le triplet. Un client ne peut donc pas demander
   l'étude d'un autre groupe, ni un bloc que personne n'a posé : il n'y a pas
   de paramètre pour le dire.
2. **Retirer l'élément du template retire l'accès**, au prochain appel, sans
   migration ni purge. C'est la propriété qui rend ce modèle défendable :
   l'autorisation et l'affichage ne peuvent pas diverger, puisqu'ils sont le
   même objet.
3. **Un bloc déclaré une fois est ouvert pour tous les bâtiments du groupe.**
   Un template appartient au groupe, pas au bâtiment : il n'y a pas d'élément
   « flux par paroi du bâtiment B seulement ». L'administrateur qui pose
   l'élément ouvre la lecture de ce bloc sur tout le parc du groupe, et le
   texte de l'éditeur doit le dire.
4. **Le volume est décidé ici, la présentation là-bas.** Le serveur rend une
   enveloppe bornée ; l'élément y puise ce que ses options demandent. Un seul
   réglage de template change réellement le volume transmis — les relevés
   bruts contre les totaux mensuels —, et c'est le seul que
   `capacites_de_la_carte` remonte. Laisser le client choisir son volume
   rouvrirait par la fenêtre ce que la déclaration ferme par la porte.
"""

from .schemas import ELEMENTS_CARTE, ELEMENTS_TABLEAU

# ── Les blocs de données ─────────────────────────────────────────────────────

#: Un bloc par grandeur lisible, nommé `<module>.<sujet>`. Le préfixe n'est pas
#: décoratif : c'est lui qui dit quel garde-fou de module s'applique, et les
#: messages de refus le reprennent tel quel.
BLOC_PR_RELEVES = "pr.releves"
BLOC_PR_QUALITE = "pr.qualite"
BLOC_PR_GAINS = "pr.gains"
BLOC_PR_DEGRES_HEURES = "pr.degres_heures"

BLOC_BT_BESOINS = "bt.besoins"
BLOC_BT_FLUX = "bt.flux"
BLOC_BT_METEO = "bt.meteo"
BLOC_BT_ENVELOPPE = "bt.enveloppe"
BLOC_BT_SOL = "bt.sol"

#: Blocs du tableau de bord. Ils portent sur le **parc**, pas sur un bâtiment,
#: et leur population est toujours celle du filtre final (voir
#: `schemas.POPULATION_FILTRE_FINAL`).
BLOC_PARC_PR_QUALITE = "parc.pr.qualite"
BLOC_PARC_PR_GAINS = "parc.pr.gains"
BLOC_PARC_PR_DEGRES_HEURES = "parc.pr.degres_heures"
BLOC_PARC_BT_METEO = "parc.bt.meteo"

#: Le module dont relève chaque bloc. Sert aux messages, et à rien d'autre :
#: l'autorisation ne se déduit pas du module mais de la déclaration.
SOURCE_PERFORMANCE_REELLE = "performance_reelle"
SOURCE_BILAN_THERMIQUE = "bilan_thermique"

SOURCE_PAR_BLOC = {
    BLOC_PR_RELEVES: SOURCE_PERFORMANCE_REELLE,
    BLOC_PR_QUALITE: SOURCE_PERFORMANCE_REELLE,
    BLOC_PR_GAINS: SOURCE_PERFORMANCE_REELLE,
    BLOC_PR_DEGRES_HEURES: SOURCE_PERFORMANCE_REELLE,
    BLOC_BT_BESOINS: SOURCE_BILAN_THERMIQUE,
    BLOC_BT_FLUX: SOURCE_BILAN_THERMIQUE,
    BLOC_BT_METEO: SOURCE_BILAN_THERMIQUE,
    BLOC_BT_ENVELOPPE: SOURCE_BILAN_THERMIQUE,
    BLOC_BT_SOL: SOURCE_BILAN_THERMIQUE,
    BLOC_PARC_PR_QUALITE: SOURCE_PERFORMANCE_REELLE,
    BLOC_PARC_PR_GAINS: SOURCE_PERFORMANCE_REELLE,
    BLOC_PARC_PR_DEGRES_HEURES: SOURCE_PERFORMANCE_REELLE,
    BLOC_PARC_BT_METEO: SOURCE_BILAN_THERMIQUE,
}


# ── Le lien entre un type d'élément et son bloc ──────────────────────────────

#: Carte d'identité : le bloc que chaque type d'élément de module déclare.
#: Les types d'éléments d'affichage ordinaires (`html`, `image`,
#: `plotly_radar`, `advice`, `alert`) n'y figurent pas : ils lisent des
#: colonnes du parc, qui passent par les endpoints de valeurs et par le
#: masquage, pas par ici.
BLOCS_CARTE = {
    "pr_releves": BLOC_PR_RELEVES,
    "pr_qualite": BLOC_PR_QUALITE,
    "pr_gains": BLOC_PR_GAINS,
    "pr_degres_heures": BLOC_PR_DEGRES_HEURES,
    "bt_besoins": BLOC_BT_BESOINS,
    "bt_flux": BLOC_BT_FLUX,
    "bt_meteo": BLOC_BT_METEO,
    "bt_enveloppe": BLOC_BT_ENVELOPPE,
    "bt_sol": BLOC_BT_SOL,
}

#: Tableau de bord : même règle, pour les quatre éléments dont les données ne
#: sont pas dans le parc (récapitulatif du contrôle qualité, distributions
#: recoupées par ce contrôle, indicateurs météo). Les distributions qui se
#: lisent sur des colonnes réservées du parc n'ont **pas** de bloc : elles
#: passent par les éléments génériques et par les endpoints de statistiques,
#: dont l'autorisation est celle du groupe.
BLOCS_TABLEAU = {
    "pr_dqc_recap": BLOC_PARC_PR_QUALITE,
    "pr_gains_dist": BLOC_PARC_PR_GAINS,
    "pr_dh_dist": BLOC_PARC_PR_DEGRES_HEURES,
    "bt_meteo_dist": BLOC_PARC_BT_METEO,
}

#: Tous les blocs connus. Un bloc hors de cet ensemble est une faute de
#: programmation, pas une faute d'administrateur : l'endpoint lève.
BLOCS_CONNUS = frozenset(SOURCE_PAR_BLOC)


def types_de_module_carte():
    """Les types d'éléments de module d'une carte d'identité.

    Rendu depuis `BLOCS_CARTE` et non recopié : ajouter un type sans lui
    donner de bloc le rendrait invisible à l'autorisation, donc affichable
    sans données et sans que rien ne le dise.
    """
    return frozenset(BLOCS_CARTE)


def types_de_module_tableau():
    """Les types d'éléments de module d'un tableau de bord."""
    return frozenset(BLOCS_TABLEAU)


def coherence():
    """Les types déclarés ici qui ne sont pas des types d'éléments connus.

    Contrôle de cohérence entre ce module et `schemas`, rendu plutôt que levé
    pour qu'un test le nomme. Vide = les deux fichiers sont d'accord. Sans ce
    contrôle, une faute de frappe dans `BLOCS_CARTE` produirait un type
    d'élément que le gardien accepte et que l'autorisation ignore : l'élément
    s'afficherait vide, pour toujours, sans message.
    """
    ecarts = []
    for type_element in sorted(BLOCS_CARTE):
        if type_element not in ELEMENTS_CARTE:
            ecarts.append(f"carte : « {type_element} » n'est pas un type d'élément connu")
    for type_element in sorted(BLOCS_TABLEAU):
        if type_element not in ELEMENTS_TABLEAU:
            ecarts.append(f"tableau : « {type_element} » n'est pas un type d'élément connu")
    for bloc in sorted(set(BLOCS_CARTE.values()) | set(BLOCS_TABLEAU.values())):
        if bloc not in SOURCE_PAR_BLOC:
            ecarts.append(f"bloc « {bloc} » sans module déclaré dans SOURCE_PAR_BLOC")
    return ecarts


# ── Lecture d'un template ────────────────────────────────────────────────────


def _elements(template):
    """Les éléments d'un template, en ignorant tout ce qui n'a pas la forme.

    Volontairement tolérant : ce module est appelé en **lecture**, sur un
    template déjà enregistré, et son travail est de restreindre un accès. Un
    template à moitié cassé doit faire perdre des blocs, jamais en ouvrir —
    d'où l'absence de toute exception ici, et le fait qu'un élément illisible
    ne déclare rien.
    """
    if not isinstance(template, dict):
        return []
    elements = template.get("elements")
    if not isinstance(elements, list):
        return []
    return [e for e in elements if isinstance(e, dict)]


def blocs_declares(template, blocs_par_type):
    """Les blocs que ce template déclare. Rend un `frozenset`.

    `blocs_par_type` : `BLOCS_CARTE` ou `BLOCS_TABLEAU`.
    """
    declares = set()
    for element in _elements(template):
        bloc = blocs_par_type.get(element.get("type"))
        if bloc is not None:
            declares.add(bloc)
    return frozenset(declares)


def capacites_de_la_carte(template):
    """Ce qu'une carte d'identité autorise à lire. Rend `{bloc: options}`.

    Les `options` sont les **seuls** réglages de template qui changent le
    volume transmis, fusionnés au plus large sur tous les éléments qui
    déclarent le bloc. Il y en a deux, et le critère pour entrer dans cette
    liste est précis : le réglage doit changer la **quantité de données qui
    sort du serveur**, pas la façon de les dessiner.

    - `brut`, sur les relevés : vrai dès qu'un élément demande les relevés
      point par point. Faux, l'endpoint ne rend que les totaux mensuels. Une
      fiche n'a aucun besoin de dix ans de pas de dix minutes, et l'enveloppe
      mensuelle tient en quelques kilo-octets là où le brut en fait des
      mégaoctets.
    - `environnement`, sur l'enveloppe : vrai dès qu'un élément demande la vue
      de la scène complète (`environnement` ou `les_deux`). La scène porte la
      végétation, le terrain et les bâtiments voisins — des centaines de
      kilo-octets, parfois des mégaoctets. Le maillage du bâtiment étudié, lui,
      part toujours : c'est quelques milliers de triangles, et c'est ce que la
      vue « enveloppe » dessine.

    Tout le reste de la présentation — nombre de mois montrés, compteurs
    retenus, colonnes du tableau — est appliqué par le renderer sur l'enveloppe
    reçue. C'est la quatrième conséquence citée en tête de fichier : si le
    client choisissait son volume, la déclaration ne fermerait plus rien.
    """
    capacites = {}
    for element in _elements(template):
        bloc = BLOCS_CARTE.get(element.get("type"))
        if bloc is None:
            continue
        options = capacites.setdefault(bloc, {})
        if bloc == BLOC_PR_RELEVES:
            options["brut"] = bool(options.get("brut")) or element.get("agregation") == "brut"
        elif bloc == BLOC_BT_ENVELOPPE:
            options["environnement"] = (
                bool(options.get("environnement"))
                or element.get("vue") in ("environnement", "les_deux")
            )
    return capacites


def capacites_du_tableau(template):
    """Ce qu'un tableau de bord autorise à lire. Rend `{bloc: options}`.

    Aucun réglage de volume ici : les quatre blocs de parc rendent des
    agrégats, dont la taille dépend du nombre de bâtiments et non du template.
    Le dictionnaire d'options est rendu vide, et reste pour que l'endpoint
    s'écrive de la même façon que celui de la fiche.
    """
    return {bloc: {} for bloc in blocs_declares(template, BLOCS_TABLEAU)}


def refus(bloc):
    """Le message qui dit pourquoi un bloc non déclaré n'est pas rendu.

    Il nomme le geste qui l'ouvrirait, parce que c'est une question que son
    lecteur se posera : ce n'est pas un manque de droit, c'est un affichage
    que personne n'a demandé.
    """
    module = SOURCE_PAR_BLOC.get(bloc, "inconnu")
    return (
        f"Le bloc « {bloc} » ({module}) n'est pas affiché par le paramétrage de ce "
        "groupe : aucun élément du template ne le déclare. Un administrateur "
        "l'ouvre en ajoutant l'élément correspondant, ce qui l'ouvre pour tous "
        "les bâtiments du groupe."
    )
