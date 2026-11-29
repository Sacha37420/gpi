"""
Les outils de l'assistant « Page carte » pour ce qui ne s'écrit pas comme un texte
de template : règles des fonds, données affichées sur les bâtiments, flux WFS.

**Lire, puis proposer : aucun outil n'écrit.** Les règles et les données reviennent
en proposition de template, posée dans l'éditeur sans être enregistrée ; les couches
WFS en proposition `wfs`, que la page applique par les endpoints d'administration —
lesquels revérifient tout, comme pour un ajout fait à la main.

**Les valeurs par défaut ne sont jamais écrites.** Aucun outil d'ici n'atteint
l'écriture des règles ou des données par défaut, et le moteur des gestes
(`display.operations_carto`) ne rend qu'un template de groupe. Le retrait d'un flux
WFS qui porte des règles par défaut est refusé : il les supprimerait pour tous les
groupes.

Ce module lit la base et le réseau, à la demande et une fois par tour : les imports
d'endpoints sont faits dans les fonctions, pour que les tests des agents, qui
remplissent la mémoire du tour, n'aient besoin ni de l'une ni de l'autre.
"""

import copy
import logging
import re

from ..display import agent as agent_template
from ..display import operations_carto as op
from ..display.donnees_batiments import modes_possibles
from ..display.guard import verifier_page_carte
from .outils import Outil, ResultatOutil
from .templates import template_en_cours, template_initial

logger = logging.getLogger("pyabcd.agents")

PAGE_CARTE = agent_template.PAGE_CARTE

MAX_FONDS_LISTES = 60
MAX_ATTRIBUTS_LISTES = 40
MAX_ELEMENTS_PAR_METHODE = 80
MAX_COUCHES_LISTEES = 60
MAX_COUCHES_PAR_PROPOSITION = 20
LONGUEUR_NOM = 200

STATUT_PROPOSE = "proposé, en attente de validation par l'utilisateur"
PORTEE_INSTANCE = (
    "Ces changements valent pour toute l'instance : les fonds ajoutés ou retirés le sont "
    "pour tous les groupes."
)


# ── Ce qui existe, lu une fois par tour ──────────────────────────────────────


def catalogue_du_tour(tour):
    """Le `Catalogue` du groupe, lu à la première demande du tour."""
    if "carto" not in tour.memoire:
        tour.memoire["carto"], tour.memoire["carto_lignes"] = lire_catalogue(tour.group_row)
    return tour.memoire["carto"]


def lire_catalogue(group_row):
    """`(Catalogue, lignes)` : ce qui existe, et la ligne de registre de chaque fond."""
    from ..Database.BDD import database
    from ..endpoints.groups.group_catalogue import kind_ids_du_groupe
    from ..endpoints.maps.map_donnees import catalogue_du_groupe, lire_donnees_defaut
    from ..endpoints.maps.map_regles_defaut import lire_regles_defaut

    fonds, lignes = _lire_fonds(database)
    entrees = {}
    DB_inputs = database("inputs")
    for kind_id in kind_ids_du_groupe(group_row):
        for ligne in sorted(DB_inputs.get_rows_from_attr("kind_id", kind_id) or [],
                            key=lambda l: l.get("id") or 0):
            if ligne.get("name"):
                entrees.setdefault(ligne["name"], ligne.get("type") or "")
    catalogue = op.Catalogue(
        fonds=fonds,
        entrees=entrees,
        regles_defaut=[r for r in lire_regles_defaut() if isinstance(r, dict)],
        methodes=catalogue_du_groupe(group_row),
        donnees_defaut=lire_donnees_defaut()[0],
    )
    return catalogue, lignes


def _lire_fonds(database):
    from ..endpoints.maps.map_registre import lire_json

    DB_map = database("map")
    if not DB_map.check().exist():
        return {}, {}
    fonds, lignes = {}, {}
    for ligne in sorted(DB_map.get_all_rows() or [], key=lambda l: l.get("id") or 0):
        nom = ligne.get("name")
        if not nom or nom in fonds:
            continue
        type_fond = ligne.get("type") or "geojson"
        if type_fond == "wfs":
            attributs = _attributs_wfs(ligne)
        else:
            profil = lire_json(ligne, "profil", None)
            attributs = profil.get("attributs") if isinstance(profil, dict) else None
        fonds[nom] = {
            "type": type_fond,
            "attributs": attributs if isinstance(attributs, dict) else None,
            "objets": ligne.get("features_count"),
        }
        lignes[nom] = ligne
    return fonds, lignes


def _attributs_wfs(ligne):
    from ..endpoints.maps.map_wfs import ErreurFlux, profil_de_source

    try:
        return profil_de_source(ligne)["attributs"]
    except ErreurFlux:
        return None


def profil_attribut(tour, source, attribut):
    """Le profil d'un attribut, lu sur le service pour une source WFS. Rend `(profil, panne)`."""
    fond = catalogue_du_tour(tour).fonds.get(source) or {}
    attributs = fond.get("attributs") or {}
    profil = attributs.get(attribut)
    if not (isinstance(profil, dict) and profil.get("a_lire")):
        return profil, None
    ligne = tour.memoire.get("carto_lignes", {}).get(source)
    if ligne is None:
        return profil, "ligne de registre introuvable"
    from ..endpoints.maps.map_wfs import ErreurFlux
    from ..endpoints.maps.map_wfs import profil_attribut as lire_sur_le_service

    try:
        lu = lire_sur_le_service(ligne, attribut)["attribut"]
    except ErreurFlux as exc:
        return profil, str(exc)
    attributs[attribut] = lu
    return lu, None


# ── Lecture ──────────────────────────────────────────────────────────────────


def _cherche(texte):
    return op.simplifier_nom(texte or "")


def _lister_fonds(arguments, tour):
    catalogue = catalogue_du_tour(tour)
    recherche = _cherche(arguments.get("recherche"))
    trouves = []
    for nom, fond in catalogue.fonds.items():
        attributs = fond.get("attributs")
        noms_attributs = list(attributs) if isinstance(attributs, dict) else None
        if recherche and recherche not in _cherche(nom) and not any(
                recherche in _cherche(a) for a in noms_attributs or []):
            continue
        trouves.append({
            "nom": nom,
            "type": fond.get("type"),
            "attributs": (noms_attributs[:MAX_ATTRIBUTS_LISTES] if noms_attributs is not None
                          else "inconnus : le fond n'a pas de profil"),
            "attributs_tronques": bool(noms_attributs and len(noms_attributs) > MAX_ATTRIBUTS_LISTES),
            "regles_par_defaut": sum(1 for r in catalogue.regles_defaut if r.get("source") == nom),
        })
    return ResultatOutil(True, {
        "total": len(trouves),
        "fonds": trouves[:MAX_FONDS_LISTES],
        "tronque": len(trouves) > MAX_FONDS_LISTES,
    }, f"{len(trouves)} fond(s)")


def _lire_attribut(arguments, tour):
    catalogue = catalogue_du_tour(tour)
    source, attribut = arguments["source"], arguments["attribut"]
    fond = catalogue.fonds.get(source)
    if fond is None:
        return ResultatOutil(False, {"erreur": "fond inconnu", "fonds": list(catalogue.fonds)[:MAX_FONDS_LISTES]},
                             f"Fond « {source} » introuvable")
    attributs = fond.get("attributs")
    if attributs is None:
        return ResultatOutil(False, {"erreur": "ce fond n'a pas de profil : ses attributs ne sont pas connus"},
                             "Fond sans profil")
    if attribut not in attributs:
        return ResultatOutil(False, {"erreur": "attribut inconnu", "attributs": list(attributs)[:MAX_ATTRIBUTS_LISTES]},
                             f"Attribut « {attribut} » introuvable")
    cible = arguments.get("cible")
    if cible and cible not in catalogue.entrees:
        return ResultatOutil(False, {"erreur": "donnée d'entrée inconnue de ce groupe (une règle n'écrit "
                                               "qu'une donnée d'entrée)"}, f"Donnée « {cible} » introuvable")

    profil, panne = profil_attribut(tour, source, attribut)
    if panne:
        return ResultatOutil(False, {"erreur": "valeurs illisibles sur le service", "detail": panne},
                             "Service WFS indisponible")

    # La règle qui lit déjà cet attribut pour cette donnée : l'analyse montre alors
    # ce qu'elle écrit, correspondances comprises, et non ce qu'écrirait une règle neuve.
    regle, origine = None, None
    if cible:
        courant = template_en_cours(tour, PAGE_CARTE) or {}
        en_place = next((r for r in courant.get("regles") or []
                         if isinstance(r, dict) and op.cle_regle(r) == (source, cible)), None)
        par_defaut = next((r for r in catalogue.regles_defaut if op.cle_regle(r) == (source, cible)), None)
        regle, origine = (en_place, "règle du groupe") if en_place else (par_defaut, "règle par défaut")
        if regle is not None and (regle.get("attribut") != attribut
                                  or regle.get("type_cible") != catalogue.entrees[cible]):
            regle, origine = None, None
    analyse = op.analyse_attribut(profil, catalogue.entrees.get(cible) if cible else None, regle)
    if origine:
        analyse["regle_en_place"] = origine
    return ResultatOutil(True, analyse, f"Attribut « {attribut} » analysé")


def _lire_regles(arguments, tour):
    vue = op.vue_regles(template_en_cours(tour, PAGE_CARTE), catalogue_du_tour(tour))
    source = arguments.get("source")
    if source:
        vue = {cle: [r for r in valeurs if r.get("source") == source] for cle, valeurs in vue.items()}
    return ResultatOutil(True, vue, f"{len(vue['regles_du_groupe'])} règle(s) du groupe, "
                                    f"{len(vue['regles_par_defaut'])} par défaut")


def _lister_donnees_disponibles(arguments, tour):
    catalogue = catalogue_du_tour(tour)
    recherche = _cherche(arguments.get("recherche"))
    methodes = []
    for methode in catalogue.methodes:
        if arguments.get("methode") and methode.get("nom") != arguments["methode"]:
            continue

        def retenu(nom):
            return not recherche or recherche in _cherche(nom) or recherche in _cherche(methode.get("nom"))

        indicateurs = [
            {"nom": i["name"], "final": bool(i.get("final")), "colorable": bool(modes_possibles(i.get("type") or "")),
             "seuils": i.get("seuils"), "sens": i.get("sens")}
            for i in methode.get("indicateurs") or [] if i.get("name") and retenu(i["name"])
        ]
        entrees = [
            {"nom": e["name"], "type": op.libelle_type(e.get("type") or ""),
             "colorable": bool(modes_possibles(e.get("type") or ""))}
            for e in methode.get("entrees") or [] if e.get("name") and retenu(e["name"])
        ]
        if not indicateurs and not entrees:
            continue
        methodes.append({
            "methode": methode.get("nom"),
            "indicateurs": indicateurs[:MAX_ELEMENTS_PAR_METHODE],
            "entrees": entrees[:MAX_ELEMENTS_PAR_METHODE],
            "tronque": len(indicateurs) > MAX_ELEMENTS_PAR_METHODE or len(entrees) > MAX_ELEMENTS_PAR_METHODE,
        })
    return ResultatOutil(True, {"methodes": methodes}, f"{len(methodes)} méthode(s)")


def _lire_donnees_affichees(_arguments, tour):
    vue = op.vue_donnees(template_en_cours(tour, PAGE_CARTE), catalogue_du_tour(tour))
    total = sum(len(c["donnees"]) for c in vue["par_categorie"])
    return ResultatOutil(True, vue, f"{total} donnée(s) affichable(s)")


# ── Propositions de template ─────────────────────────────────────────────────


def _sans_rang(message):
    return re.sub(r"\[\d+\]", "[]", message)


def _nouvelles_erreurs(base, nouveau, prefixes):
    """Le filet : ce que le gardien refuse dans les blocs touchés, et qu'il ne refusait pas avant.

    Les gestes sont vérifiés un à un ; ce dernier contrôle porte sur le template
    entier, comme l'enregistrement le fera. Les rangs sont ignorés dans la
    comparaison : retirer une règle décale les suivantes sans les rendre fautives.
    """
    erreurs, _ = verifier_page_carte(nouveau)
    avant = {_sans_rang(e) for e in verifier_page_carte(base or {})[0]}
    return [e for e in erreurs if e.startswith(prefixes) and _sans_rang(e) not in avant]


def _proposer_template(tour, bilan, titre, prefixes):
    courant = template_en_cours(tour, PAGE_CARTE)
    donnees = {
        "changements": bilan.changements,
        "refus": bilan.refus,
        "avertissements": bilan.avertissements,
    }
    if not bilan.changements:
        donnees["statut"] = "aucun changement retenu"
        return ResultatOutil(False, donnees, f"Aucun changement retenu, {len(bilan.refus)} geste(s) refusé(s)")

    fautes = _nouvelles_erreurs(courant, bilan.template, prefixes)
    if fautes:
        donnees.update(statut="refusé par la validation du serveur", erreurs=fautes)
        return ResultatOutil(False, donnees, "Proposition refusée par la validation")

    tour.memoire["template"] = bilan.template
    diff = agent_template.diff(template_initial(tour, PAGE_CARTE), bilan.template, PAGE_CARTE)
    donnees["statut"] = STATUT_PROPOSE
    proposition = {
        "type": "template",
        "titre": titre,
        "template_type": PAGE_CARTE,
        "template": bilan.template,
        "refuse": None,
        "commentaire": "",
        "changements": bilan.changements,
        "refus": [f"Geste {r['geste'] + 1} : {r['motif']}" for r in bilan.refus],
        "erreurs": [],
        "avertissements": bilan.avertissements,
        "diff": diff,
    }
    return ResultatOutil(True, donnees, f"{len(bilan.changements)} changement(s) proposé(s), "
                                        f"{len(bilan.refus)} refusé(s)", propositions=[proposition])


def _template_de_depart(tour):
    courant = template_en_cours(tour, PAGE_CARTE)
    if not courant:
        return None, ResultatOutil(
            False,
            {"erreur": "le template de la page carte n'est pas chargé : l'utilisateur doit attendre la "
                       "fin du chargement de l'éditeur, ou recharger la page"},
            "Template indisponible",
        )
    return copy.deepcopy(courant), None


def _completer_profils(tour, gestes):
    """Lit sur le service les valeurs des attributs WFS que les gestes vont poser."""
    pannes = []
    for geste in gestes:
        if geste.get("geste") == "poser" and geste.get("source") and geste.get("attribut"):
            _profil, panne = profil_attribut(tour, geste["source"], geste["attribut"])
            if panne:
                pannes.append(f"valeurs de « {geste['attribut']} » illisibles sur le service : {panne}")
    return pannes


def _modifier_regles(arguments, tour):
    courant, refus = _template_de_depart(tour)
    if refus:
        return refus
    pannes = _completer_profils(tour, arguments["gestes"])
    bilan = op.appliquer_gestes_regles(courant, arguments["gestes"], catalogue_du_tour(tour))
    bilan.avertissements = pannes + bilan.avertissements
    return _proposer_template(tour, bilan, "Règles des fonds", ("$.regles",))


def _modifier_donnees(arguments, tour):
    courant, refus = _template_de_depart(tour)
    if refus:
        return refus
    bilan = op.appliquer_gestes_donnees(courant, arguments["gestes"], catalogue_du_tour(tour))
    return _proposer_template(tour, bilan, "Données affichées sur les bâtiments", ("$.donnees_batiments",))


# ── Flux WFS ─────────────────────────────────────────────────────────────────


def _capacites(url):
    """`(lues, erreur)` : les capacités du service, et les couches déjà au registre."""
    from ..endpoints.maps import map_wfs_pur
    from ..endpoints.maps.map_wfs import ErreurFlux, capacites

    url = (url or "").strip() or map_wfs_pur.URL_GEORISQUES
    try:
        return url, capacites(url), None
    except ErreurFlux as exc:
        return url, None, str(exc)


def _deja_au_registre(tour, url):
    lignes = tour.memoire.get("carto_lignes", {})
    return {ligne.get("couche_wfs"): nom for nom, ligne in lignes.items()
            if ligne.get("type") == "wfs" and ligne.get("url_wfs") == url}


def _lire_service_wfs(arguments, tour):
    catalogue_du_tour(tour)
    url, lues, erreur = _capacites(arguments.get("url"))
    if erreur:
        return ResultatOutil(False, {"erreur": erreur}, "Service WFS illisible")
    deja = _deja_au_registre(tour, url)
    recherche = _cherche(arguments.get("recherche"))
    couches = [
        {"nom": c["nom"], "titre": c.get("titre"), "geojson": bool(c.get("geojson")),
         "deja_ajoutee": deja.get(c["nom"])}
        for c in lues["couches"]
        if not recherche or recherche in _cherche(c.get("titre")) or recherche in _cherche(c["nom"])
    ]
    return ResultatOutil(True, {
        "url": url,
        "titre": lues.get("titre"),
        "get_property_value": "GetPropertyValue" in lues.get("operations", []),
        "total": len(couches),
        "couches": couches[:MAX_COUCHES_LISTEES],
        "tronque": len(couches) > MAX_COUCHES_LISTEES,
    }, f"{len(couches)} couche(s)")


def _proposer_couches_wfs(arguments, tour):
    catalogue = catalogue_du_tour(tour)
    ajouts_demandes = arguments.get("ajouts") or []
    retraits_demandes = arguments.get("retraits") or []
    if not ajouts_demandes and not retraits_demandes:
        return ResultatOutil(False, {"erreur": "rien à proposer : ni ajout, ni retrait"}, "Rien à proposer")

    refus, ajouts, retraits, url, service = [], [], [], None, None
    if ajouts_demandes:
        url, lues, erreur = _capacites(arguments.get("url"))
        if erreur:
            return ResultatOutil(False, {"erreur": erreur}, "Service WFS illisible")
        service = lues.get("titre")
        if "GetPropertyValue" not in lues.get("operations", []):
            return ResultatOutil(False, {"erreur": "ce service ne propose pas GetPropertyValue : la valeur "
                                                   "sous un bâtiment ne pourrait pas être lue"}, "Service inutilisable")
        publiees = {c["nom"]: c for c in lues["couches"]}
        deja = _deja_au_registre(tour, url)
        noms_pris = set(catalogue.fonds)
        for demande in ajouts_demandes:
            nom = demande["nom"]
            couche = publiees.get(nom)
            libelle = " ".join((demande.get("libelle") or "").split()) or (couche or {}).get("titre") or nom
            if couche is None:
                refus.append(f"{nom} : absente des capacités du service")
            elif not couche.get("geojson"):
                refus.append(f"{nom} : le service ne la rend pas en GeoJSON")
            elif nom in deja:
                refus.append(f"{nom} : déjà ajoutée, sous le nom « {deja[nom]} »")
            elif libelle in noms_pris:
                refus.append(f"{nom} : « {libelle} » est déjà le nom d'un fond ; proposez un autre libellé")
            else:
                noms_pris.add(libelle)
                ajouts.append({"nom": nom, "libelle": libelle, "titre": couche.get("titre")})

    for nom in retraits_demandes:
        fond = catalogue.fonds.get(nom)
        portees = [r for r in catalogue.regles_defaut if r.get("source") == nom]
        if fond is None:
            refus.append(f"{nom} : pas un fond enregistré")
        elif fond.get("type") != "wfs":
            refus.append(f"{nom} : fond importé, pas un flux WFS ; il se supprime depuis l'import des cartes")
        elif portees:
            refus.append(
                f"{nom} : porte {len(portees)} règle(s) par défaut, que son retrait supprimerait pour tous "
                "les groupes ; ce retrait reste un geste de l'administrateur, dans « Flux WFS »"
            )
        elif nom not in retraits:
            retraits.append(nom)

    donnees = {"ajouts": ajouts, "retraits": retraits, "refus": refus}
    if not ajouts and not retraits:
        donnees["statut"] = "aucun changement retenu"
        return ResultatOutil(False, donnees, f"Aucun changement retenu, {len(refus)} refusé(s)")
    donnees["statut"] = STATUT_PROPOSE
    proposition = {
        "type": "wfs",
        "titre": f"Flux WFS : {len(ajouts)} ajout(s), {len(retraits)} retrait(s)",
        "url": url,
        "service": service,
        "ajouts": ajouts,
        "retraits": retraits,
        "refus": refus,
        "avertissements": [PORTEE_INSTANCE],
    }
    return ResultatOutil(True, donnees, f"{len(ajouts)} ajout(s), {len(retraits)} retrait(s) proposé(s)",
                         propositions=[proposition])


# ── Définitions des outils ───────────────────────────────────────────────────


def _chaine(longueur=LONGUEUR_NOM, minimum=1):
    return {"type": "string", "minLength": minimum, "maxLength": longueur}


def _objet(proprietes, requis=()):
    return {"type": "object", "additionalProperties": False, "required": list(requis), "properties": proprietes}


_VALEURS = {"type": "array", "items": _chaine(minimum=0), "maxItems": 500}

_REPRESENTATION_REGLE = _objet({
    "mode": {"type": "string", "enum": ["liste", "numerique"]},
    "ordre": _VALEURS,
    "hors_echelle": _VALEURS,
    "min": {"type": "number"},
    "max": {"type": "number"},
    "inverse": {"type": "boolean"},
})

_REPRESENTATION_DONNEE = _objet({
    "mode": {"type": "string", "enum": ["methode", "seuils", "numerique", "liste"]},
    "seuils": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3},
    "sens": {"type": "string", "enum": ["direct", "indirect"]},
    "min": {"type": "number"},
    "max": {"type": "number"},
    "inverse": {"type": "boolean"},
    "ordre": _VALEURS,
    "hors_echelle": _VALEURS,
})

GESTE_REGLE = _objet({
    "geste": {"type": "string", "enum": list(op.GESTES_REGLES)},
    "source": _chaine(),
    "cible": _chaine(minimum=0),
    "nom": _chaine(120),
    "nouveau_nom": _chaine(120),
    "attribut": _chaine(),
    "correspondances": {
        "type": "array",
        "maxItems": 500,
        "items": _objet({"lue": _chaine(minimum=0), "ecrite": {"type": ["string", "null"], "maxLength": LONGUEUR_NOM}},
                        ("lue", "ecrite")),
    },
    "representation": _REPRESENTATION_REGLE,
}, ("geste", "source"))

GESTE_DONNEE = _objet({
    "geste": {"type": "string", "enum": list(op.GESTES_DONNEES)},
    "nom": _chaine(),
    "nature": {"type": "string", "enum": ["entree", "indicateur"]},
    "categorie": _chaine(120, minimum=0),
    "libelle": _chaine(minimum=0),
    "representation": _REPRESENTATION_DONNEE,
    "noms": {"type": "array", "items": _chaine(), "maxItems": 500},
    "categories": {"type": "array", "items": _chaine(120), "maxItems": 100},
    "ancien": _chaine(120),
    "nouveau": _chaine(120),
}, ("geste",))


def outils():
    """Les outils cartographiques de l'assistant « Page carte »."""
    return [
        Outil(
            nom="lister_fonds",
            description=(
                "Liste les sources de l'instance (fonds importés ou WFS), avec leurs attributs et le "
                "nombre de règles par défaut qu'elles portent. Une source n'apparaît sur la page carte "
                "qu'à travers une règle. « recherche » filtre par nom de fond ou d'attribut."
            ),
            parametres=_objet({"recherche": _chaine(100, minimum=0)}),
            executer=_lister_fonds,
            libelle=lambda a: "Lecture des fonds de carte",
        ),
        Outil(
            nom="lire_attribut",
            description=(
                "Montre les valeurs d'un attribut d'un fond. Avec « cible » (une donnée d'entrée du "
                "groupe) : ce que chaque valeur écrirait, la correspondance que l'éditeur proposerait, les "
                "possibilités de la donnée et l'échelle proposée."
            ),
            parametres=_objet({"source": _chaine(), "attribut": _chaine(), "cible": _chaine()},
                              ("source", "attribut")),
            executer=_lire_attribut,
            libelle=lambda a: f"Analyse de « {a['source']} › {a['attribut']} »",
        ),
        Outil(
            nom="lire_regles",
            description=(
                "Les cartes de la liste de ce groupe — une par règle, sous son nom (« carte ») — : ses "
                "règles, les règles par défaut avec leur état (appliquée, remplacée par une règle du "
                "groupe, retirée pour ce groupe), et ce qui empêcherait chacune de s'appliquer."
            ),
            parametres=_objet({"source": _chaine()}),
            executer=_lire_regles,
            libelle=lambda a: "Lecture des règles des fonds",
        ),
        Outil(
            nom="modifier_regles",
            description=(
                "Prépare des changements des règles de ce groupe, par gestes appliqués dans l'ordre. Chaque "
                "règle est une carte de la liste, sous son « nom ». « poser » {source, attribut?, cible?, nom?, "
                "nouveau_nom?, correspondances?, representation?} crée ou modifie une règle : avec « cible » "
                "(une donnée d'entrée), elle écrit dans cette donnée et « nom » fixe le nom de la carte ; sans "
                "« cible », elle ne fait qu'afficher et colorer le fond, « nom » la désigne et « nouveau_nom » "
                "la renomme. Sur la clé d'une règle par défaut, « poser » en crée une copie propre au groupe. "
                "Sans « correspondances » ni « representation », ce sont celles que l'éditeur propose ; "
                "« ecrite »: null ignore la valeur lue. « retirer » {source, cible ou nom} retire la règle du "
                "groupe ; « retirer_defaut » et « retablir_defaut » agissent sur une règle par défaut pour ce "
                "groupe seul. Rien n'est appliqué : l'utilisateur valide."
            ),
            parametres=_objet({"gestes": {"type": "array", "minItems": 1, "maxItems": op.MAX_GESTES,
                                          "items": GESTE_REGLE}}, ("gestes",)),
            executer=_modifier_regles,
            libelle=lambda a: f"Préparation de {len(a['gestes'])} geste(s) sur les règles",
        ),
        Outil(
            nom="lister_donnees_disponibles",
            description=(
                "Les entrées et les indicateurs de chaque méthode du groupe : ce qui peut être affiché sur "
                "les bâtiments. L'indicateur final de chaque méthode est marqué ; seul ce qui est "
                "« colorable » (nombre ou liste) peut colorer les points."
            ),
            parametres=_objet({"recherche": _chaine(100, minimum=0), "methode": _chaine()}),
            executer=_lister_donnees_disponibles,
            libelle=lambda a: "Lecture des données des méthodes",
        ),
        Outil(
            nom="lire_donnees_affichees",
            description=(
                "La liste « paramètre affiché » telle qu'elle vaut pour ce groupe, par catégorie : données du "
                "groupe et valeurs par défaut, avec leurs couleurs, l'état de chaque valeur par défaut, et "
                "combien de données chaque méthode proposera."
            ),
            parametres=_objet({}),
            executer=_lire_donnees_affichees,
            libelle=lambda a: "Lecture des données affichées",
        ),
        Outil(
            nom="modifier_donnees_affichees",
            description=(
                "Prépare des changements des données affichées de ce groupe, par gestes appliqués dans "
                "l'ordre. « afficher » {nom, nature?, categorie?, libelle?, representation?} ajoute ou "
                "modifie une donnée (sur une valeur par défaut : une copie propre au groupe) ; representation "
                "« methode » fait suivre à un indicateur les seuils de sa méthode. « retirer » {nom} ; "
                "« retirer_defaut », « retablir_defaut » {nom} pour ce groupe seul ; « ordonner » {noms} ; "
                "« ordonner_categories » {categories} ; « renommer_categorie » {ancien, nouveau} ; "
                "« supprimer_categorie » {nom}. Rien n'est appliqué : l'utilisateur valide."
            ),
            parametres=_objet({"gestes": {"type": "array", "minItems": 1, "maxItems": op.MAX_GESTES,
                                          "items": GESTE_DONNEE}}, ("gestes",)),
            executer=_modifier_donnees,
            libelle=lambda a: f"Préparation de {len(a['gestes'])} geste(s) sur les données affichées",
        ),
        Outil(
            nom="lire_service_wfs",
            description=(
                "Lit les couches publiées par un service WFS (Géorisques si « url » est absente) et dit "
                "lesquelles sont déjà des fonds de l'instance."
            ),
            parametres=_objet({"url": _chaine(2000), "recherche": _chaine(100, minimum=0)}),
            executer=_lire_service_wfs,
            libelle=lambda a: "Lecture d'un service WFS",
        ),
        Outil(
            nom="proposer_couches_wfs",
            description=(
                "Propose d'ajouter des couches d'un service WFS comme fonds (« ajouts » [{nom, libelle?}], "
                "« url » du service, Géorisques par défaut), ou de retirer des fonds WFS (« retraits », par "
                "nom de fond). Vaut pour TOUTE l'instance. Un fond WFS qui porte des règles par défaut ne se "
                "retire pas ici. Rien n'est appliqué : l'utilisateur valide."
            ),
            parametres=_objet({
                "url": _chaine(2000),
                "ajouts": {"type": "array", "maxItems": MAX_COUCHES_PAR_PROPOSITION,
                           "items": _objet({"nom": _chaine(), "libelle": _chaine(120, minimum=0)}, ("nom",))},
                "retraits": {"type": "array", "maxItems": MAX_COUCHES_PAR_PROPOSITION, "items": _chaine()},
            }),
            executer=_proposer_couches_wfs,
            libelle=lambda a: "Préparation des flux WFS",
        ),
    ]


CONSIGNE = """Tu aides un administrateur à paramétrer la page carte géographique de ce groupe. Les cartes de sa liste sont des RÈGLES, une par carte, sous leur nom : un fichier importé ou une couche WFS n'est qu'une source, qui n'apparaît qu'à travers une règle — et une même source peut donner plusieurs cartes. La page se règle par blocs, et chaque bloc a ses outils :
- sommaire des cartes (catégories qui rangent les noms des cartes), bulles au clic et au survol, déplacement des points, LCZ du Cerema et leur calcul : « lire_template », puis « modifier_template » avec une consigne complète ;
- règles, donc cartes (quel attribut de quelle source, sous quel nom, comment elle se colore, et — facultatif — quelle donnée d'entrée elle écrit, avec quelles correspondances) : « lister_fonds », « lire_attribut », « lire_regles », puis « modifier_regles » ;
- données affichées sur les bâtiments (la liste « paramètre affiché », ses catégories, ses libellés et ses couleurs) : « lister_donnees_disponibles », « lire_donnees_affichees », puis « modifier_donnees_affichees » ;
- flux WFS : « lire_service_wfs », puis « proposer_couches_wfs ».

Lis avant de proposer, et n'emploie que les noms exacts que les outils de lecture t'ont rendus : fonds, attributs, données, valeurs. Un nom refusé l'est avec son motif ; ne le remplace pas par un autre sans le dire. Avant de poser une règle, regarde les valeurs de l'attribut avec « lire_attribut » et la cible visée : c'est là que tu vois ce qui serait ignoré.

Valeurs par défaut. Des règles et des données affichées sont communes à tous les groupes. Pour CE groupe seul, tu peux les retirer, les rétablir, ou les personnaliser (poser une règle sur le même couple, afficher une donnée du même nom : c'est une copie propre au groupe). Tu ne peux ni en ajouter, ni en modifier, ni en supprimer : si on te le demande, réponds que c'est un geste de l'administrateur dans l'éditeur (« Ajouter aux valeurs par défaut », « Supprimer des valeurs par défaut »).

Flux WFS. Ils valent pour toute l'instance : dis-le en les proposant. Une couche ajoutée est une source, pas encore une carte : pour qu'elle apparaisse dans la liste, il lui faut une règle — dans un nouveau message, une fois la proposition validée, puisque la source n'existe qu'à ce moment-là.

Rien n'est enregistré : tes propositions se posent dans l'éditeur, que l'utilisateur vérifie puis enregistre. Après une proposition, résume les changements, cite les gestes refusés avec leur motif et les avertissements. Pour une question, réponds sans rien proposer."""
