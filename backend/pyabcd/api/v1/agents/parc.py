"""
L'agent qui crée un parc à partir de sources publiques.

Il cherche et il **propose** : aucun outil n'écrit. Les propositions partent au panneau,
l'utilisateur les valide, et `application` les réexamine alors comme si elles étaient
neuves. C'est pourquoi les contrôles d'une proposition vivent ici, dans des fonctions
sans effet (`examiner_batiment`, `examiner_site`) : le même code juge ce que le modèle
propose et ce que le navigateur renvoie.
"""

import logging
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from ..Database.BDD import database
from ..enrichment.columns import resoudre
from ..enrichment.writeguard import WriteGuard
from ..Utils.Text import simplify
from . import sources_parc, web
from .champs import outil_lister_champs, verifier_valeurs
from .outils import DefinitionAgent, Outil, ResultatOutil

logger = logging.getLogger("pyabcd.agents")

COLONNE_SITE = simplify("Id Site")
COLONNE_BATIMENT = simplify("Id Batiment")
COLONNE_SECTION = simplify("Id Section")

MAX_PROPOSITIONS_PAR_TOUR = 200
#: Une étape du modèle est bornée en jetons : un lot plus long serait tronqué.
MAX_BATIMENTS_PAR_APPEL = 50
#: Chaque site déclenche des appels au géocodeur et au RNB.
MAX_SITES_PAR_APPEL = 20
MAX_VALEURS = 150
MAX_SOURCES = 10
LONGUEUR_ID = 200
LONGUEUR_VALEUR = 2000
LONGUEUR_ADRESSE = 300
LONGUEUR_COMMUNE = 200
LONGUEUR_SOURCE = 300
LONGUEUR_URL_SOURCE = 500
#: Laisse la place aux liens dans la limite de 8 000 caractères d'un résultat d'outil.
CARACTERES_PAR_LECTURE = 5000
LIENS_PAR_LECTURE = 25
MAX_SITES_LISTES = 150
MAX_RNB_LISTES = 30
MAX_DETAILS_RETOUR = 30
LIMITE_BATIMENTS_OUTIL = 40

STATUT_PROPOSE = "proposé, en attente de validation par l'utilisateur"

_CARACTERES_DE_CONTROLE = re.compile(r"[\x00-\x1f\x7f]")

#: Colonnes rendues par `batiments_du_siret`, en table : répétés à chaque ligne, leurs
#: noms prendraient la moitié de la limite d'un résultat d'outil.
_COLONNES_BDNB = (
    "batiment_groupe_id", "libelle_adr_principale_ban", "libelle_commune_insee",
    "code_commune_insee", "cle_interop_adr_principale_ban", "usage_principal_bdnb_open",
    "usage_niveau_1_txt", "annee_construction", "surface_emprise_sol", "nb_niveau",
    "nb_locaux_open", "code_departement_insee", "bat_prop_denomination_proprietaire",
)


# ── Contrôles communs à la proposition et à l'application ────────────────────


def identifiant(brut):
    """Un identifiant sous forme de texte, ou `None` s'il est absent ou inutilisable.

    Un identifiant est désigné, jamais réparé : il n'est ni tronqué ni nettoyé au-delà
    des espaces qui l'entourent. Un flottant entier vient d'une colonne numérique ; un
    autre flottant ne désigne rien de façon fiable.
    """
    if brut is None or isinstance(brut, bool):
        return None
    if isinstance(brut, float):
        if not brut.is_integer():
            return None
        brut = int(brut)
    if not isinstance(brut, (str, int)):
        return None
    texte = str(brut).strip()
    if not texte or len(texte) > LONGUEUR_ID or _CARACTERES_DE_CONTROLE.search(texte):
        return None
    return texte


def _apercu(valeur):
    return "" if valeur is None else str(valeur)[:300]


def _texte(brut, longueur):
    """Texte court et propre, ou `None`. Pas de troncature : trop long, il est refusé."""
    if not isinstance(brut, str):
        return None
    texte = brut.strip()
    return texte if texte and len(texte) <= longueur else None


def verifier_champs(group_id, valeurs, garde):
    """`verifier_valeurs`, plus ce que seule une proposition peut apporter de dangereux.

    Rend `(acceptees, refus)`. Rien n'est corrigé : ce qui ne convient pas part dans
    `refus` avec son motif, pour que l'utilisateur voie ce qui a été écarté.
    """
    if valeurs is None:
        return {}, []
    if not isinstance(valeurs, dict):
        return {}, [{"champ": "valeurs", "valeur": _apercu(valeurs), "motif": "objet attendu"}]

    refus = []
    candidates = {}
    colonnes_vues = set()
    for position, (champ, valeur) in enumerate(valeurs.items()):
        colonne = simplify(champ) if isinstance(champ, str) else ""
        if position >= MAX_VALEURS:
            motif = f"plus de {MAX_VALEURS} valeurs dans une proposition"
        elif not colonne:
            motif = "nom de champ illisible"
        elif colonne in colonnes_vues:
            # Deux écritures du même champ : en retenir une serait choisir à l'aveugle.
            motif = "champ présent en double"
        elif isinstance(valeur, (dict, list)):
            motif = "valeur composée, non admise"
        elif isinstance(valeur, str) and len(valeur) > LONGUEUR_VALEUR:
            motif = f"valeur de plus de {LONGUEUR_VALEUR} caractères"
        else:
            colonnes_vues.add(colonne)
            candidates[champ] = valeur
            continue
        refus.append({"champ": str(champ)[:100], "valeur": _apercu(valeur), "motif": motif})

    acceptees, refus_garde = verifier_valeurs(group_id, candidates, garde=garde)
    return acceptees, refus + refus_garde


def nettoyer_sources(brut):
    """Rend `(sources, avertissements)`.

    Une URL de source sera affichée comme un lien : seuls http et https y ont leur place.
    """
    sources = []
    avertissements = []
    for element in (brut if isinstance(brut, list) else [])[:MAX_SOURCES]:
        if not isinstance(element, dict):
            continue
        libelle = _texte(element.get("libelle"), LONGUEUR_SOURCE)
        url = _texte(element.get("url"), LONGUEUR_URL_SOURCE)
        if url is not None and not _url_de_source(url):
            avertissements.append("Une adresse de source a été écartée : elle n'est pas en http(s).")
            url = None
        if libelle or url:
            sources.append({"libelle": libelle or url, "url": url})
    if not sources:
        avertissements.append("Aucune source citée : à vérifier avant de valider.")
    return sources, avertissements


def _url_de_source(url):
    try:
        return urlsplit(url).scheme.lower() in ("http", "https")
    except ValueError:
        return False


def _manquants(**champs):
    return [f"{nom} manquant ou invalide" for nom, valeur in champs.items() if valeur is None]


def examiner_batiment(brut, group_id, garde):
    """Examine une proposition de bâtiment, qu'elle soit neuve ou revienne du navigateur.

    Les trois identifiants sont toujours rendus : `Bats.add_line` met à jour toutes les
    lignes qui correspondent à ceux qu'on lui donne, donc un `Id Site` seul réécrirait
    tout le site.
    """
    brut = brut if isinstance(brut, dict) else {}
    id_site = identifiant(brut.get("id_site"))
    id_batiment = identifiant(brut.get("id_batiment"))
    id_section = identifiant(brut.get("id_section")) or id_batiment
    valeurs, refus = verifier_champs(group_id, brut.get("valeurs"), garde)
    sources, avertissements = nettoyer_sources(brut.get("sources"))
    return {
        "id_site": id_site,
        "id_batiment": id_batiment,
        "id_section": id_section,
        "valeurs": valeurs,
        "refus": refus,
        "sources": sources,
        "avertissements": avertissements,
        "erreurs": _manquants(id_site=id_site, id_batiment=id_batiment),
    }


def examiner_site(brut, group_id, garde):
    """Examine une proposition de site. L'adresse et la commune deviennent des valeurs.

    Elles ne sont ajoutées que si le parc porte ces colonnes, et l'emportent sur rien :
    une valeur fournie explicitement pour le même champ reste celle examinée.
    """
    brut = brut if isinstance(brut, dict) else {}
    id_site = identifiant(brut.get("id_site"))
    adresse = _texte(brut.get("adresse"), LONGUEUR_ADRESSE)
    commune = _texte(brut.get("commune"), LONGUEUR_COMMUNE)

    valeurs = brut.get("valeurs")
    if valeurs is None or isinstance(valeurs, dict):
        valeurs = dict(valeurs or {})
        colonnes = resoudre(getattr(garde, "colonnes", None) or ())
        presentes = {simplify(champ) for champ in valeurs if isinstance(champ, str)}
        for cle, nom, valeur in (("adresse", "Adresse", adresse), ("commune", "Commune", commune)):
            if valeur and cle in colonnes and simplify(colonnes[cle]) not in presentes:
                valeurs[nom] = valeur

    acceptees, refus = verifier_champs(group_id, valeurs, garde)
    sources, avertissements = nettoyer_sources(brut.get("sources"))
    return {
        "id_site": id_site,
        "adresse": adresse,
        "commune": commune,
        "valeurs": acceptees,
        "refus": refus,
        "sources": sources,
        "avertissements": avertissements,
        "erreurs": _manquants(id_site=id_site, adresse=adresse, commune=commune),
    }


# ── Ce que le parc contient déjà ─────────────────────────────────────────────


@dataclass
class IdentifiantsParc:
    lignes: int = 0
    #: `{id_site: nombre de lignes}`.
    sites: dict = field(default_factory=dict)
    #: `{(id_site, id_batiment, id_section)}`.
    triplets: set = field(default_factory=set)


def lire_identifiants(group_row):
    """Les identifiants du parc, relus d'une seule requête.

    Comparés en Python, sur leur forme texte : une colonne d'identifiants peut être
    numérique, et un `WHERE` avec un texte y échouerait.
    """
    table = database(f"{group_row['tablename']}inputs", historized=False)
    existantes = table.get_columns() or []
    colonnes = [c for c in (COLONNE_SITE, COLONNE_BATIMENT, COLONNE_SECTION) if c in existantes]
    resultat = IdentifiantsParc()
    if not colonnes:
        return resultat
    for ligne in table.get_list(colonnes) or []:
        resultat.lignes += 1
        site = identifiant(ligne.get(COLONNE_SITE))
        if site is None:
            continue
        resultat.sites[site] = resultat.sites.get(site, 0) + 1
        resultat.triplets.add(
            (site, identifiant(ligne.get(COLONNE_BATIMENT)), identifiant(ligne.get(COLONNE_SECTION)))
        )
    return resultat


def _identifiants_du_tour(tour):
    if "identifiants" not in tour.memoire:
        tour.memoire["identifiants"] = lire_identifiants(tour.group_row)
    return tour.memoire["identifiants"]


def _garde_du_tour(tour):
    # Sa construction relit colonnes et types : une fois par tour suffit.
    if "garde" not in tour.memoire:
        tour.memoire["garde"] = WriteGuard.pour_groupe(tour.group_id)
    return tour.memoire["garde"]


# ── Outils de lecture ────────────────────────────────────────────────────────


def _en_panne(erreur, resume):
    """Le modèle reçoit le code, pour ne pas lire une panne comme une absence ;
    l'utilisateur lit une phrase."""
    return ResultatOutil(
        ok=False,
        donnees={"erreur": str(erreur), "detail": getattr(erreur, "detail", None)},
        resume=resume,
    )


def _rechercher_siret(arguments, _tour):
    donnees, erreur = sources_parc.rechercher_siret(arguments["nom"], arguments.get("code_insee"))
    if erreur:
        return _en_panne(erreur, "Annuaire indisponible")
    return ResultatOutil(True, donnees, f"{len(donnees['collectivites'])} collectivité(s) trouvée(s)")


def _batiments_du_siret(arguments, _tour):
    donnees, erreur = sources_parc.batiments_du_siret(
        arguments["siret"], arguments.get("limite", LIMITE_BATIMENTS_OUTIL)
    )
    if erreur:
        return _en_panne(erreur, "BDNB indisponible")
    batiments = donnees.pop("batiments")
    donnees["colonnes"] = list(_COLONNES_BDNB)
    donnees["lignes"] = [[batiment.get(colonne) for colonne in _COLONNES_BDNB] for batiment in batiments]
    return ResultatOutil(True, donnees, f"{donnees['nombre']} bâtiment(s) trouvé(s) pour ce SIREN")


def _lire_url(arguments, _tour):
    try:
        page = web.lire(
            arguments["url"], debut=arguments.get("debut", 0), max_caracteres=CARACTERES_PAR_LECTURE
        )
    except web.ErreurWeb as exc:
        return ResultatOutil(False, {"erreur": exc.code, "detail": str(exc)}, f"Lecture impossible : {exc}")
    page["liens"] = page["liens"][:LIENS_PAR_LECTURE] if not page["debut"] else []
    if page["statut"] >= 400:
        code = f"SERVICE_{page['statut']}"
        return ResultatOutil(False, {"erreur": code, **page}, "Le site a répondu par une erreur")
    return ResultatOutil(True, page, f"Page lue ({page['total']} caractères)")


def _rechercher_donnees_ouvertes(arguments, _tour):
    donnees, erreur = sources_parc.rechercher_donnees_ouvertes(arguments["requete"])
    if erreur:
        return _en_panne(erreur, "data.gouv.fr indisponible")
    return ResultatOutil(True, donnees, f"{len(donnees['jeux'])} jeu(x) de données trouvé(s)")


def _rechercher_web(arguments, _tour):
    donnees, erreur = sources_parc.rechercher_web(arguments["requete"])
    if erreur:
        return _en_panne(erreur, "Recherche indisponible")
    return ResultatOutil(True, donnees, f"{len(donnees['resultats'])} résultat(s)")


def _interroger_geoportail(arguments, _tour):
    donnees, erreur = sources_parc.interroger_geoportail(
        arguments["url"],
        type=arguments.get("type", "auto"),
        couche=arguments.get("couche"),
        filtre=arguments.get("filtre"),
        limite=arguments.get("limite", sources_parc.LIMITE_OBJETS),
    )
    if erreur:
        return _en_panne(erreur, "Géoportail indisponible")
    if donnees["objets"]:
        resume = f"{len(donnees['objets'])} objet(s) lu(s)"
    else:
        resume = f"{len(donnees['couches'])} couche(s) listée(s)"
    return ResultatOutil(True, donnees, resume)


def _rechercher_rnb(arguments, _tour):
    donnees, erreur = sources_parc.rechercher_rnb(arguments["adresse"], arguments["commune"])
    if erreur:
        return _en_panne(erreur, "RNB indisponible")
    batiments = donnees["batiments"]
    donnees = {
        **donnees,
        "batiments": batiments[:MAX_RNB_LISTES],
        "tronque": len(batiments) > MAX_RNB_LISTES,
    }
    return ResultatOutil(True, donnees, f"{donnees['nombre']} bâtiment(s) RNB trouvé(s)")


def _sites_existants(arguments, tour):
    identifiants = _identifiants_du_tour(tour)
    recherche = (arguments.get("recherche") or "").strip().casefold()
    trouves = [
        {"id_site": site, "lignes": lignes}
        for site, lignes in sorted(identifiants.sites.items())
        if not recherche or recherche in site.casefold()
    ]
    return ResultatOutil(
        True,
        {
            "total": len(trouves),
            "lignes_du_parc": identifiants.lignes,
            "sites": trouves[:MAX_SITES_LISTES],
            "tronque": len(trouves) > MAX_SITES_LISTES,
        },
        f"{len(trouves)} site(s) trouvé(s)",
    )


# ── Outils de proposition ────────────────────────────────────────────────────


class _Lot:
    """Ce qu'un appel de proposition a produit, et ce qu'il dira au modèle."""

    def __init__(self, tour):
        self.tour = tour
        self.deja_proposes = tour.memoire.setdefault("parc_proposes", set())
        self.propositions = []
        self.non_proposes = []
        self.refus = []
        self.hors_limite = 0

    def place_restante(self):
        return self.tour.memoire.get("parc_nombre", 0) < MAX_PROPOSITIONS_PAR_TOUR

    def ajouter(self, cle, proposition):
        self.deja_proposes.add(cle)
        self.tour.memoire["parc_nombre"] = self.tour.memoire.get("parc_nombre", 0) + 1
        self.propositions.append(proposition)
        etiquette = proposition.get("id_batiment") or proposition["id_site"]
        self.refus += [{"cible": etiquette, "champ": r["champ"], "motif": r["motif"]} for r in proposition["refus"]]

    def ecarter(self, indice, motifs):
        self.non_proposes.append({"indice": indice, "motifs": motifs})

    def rendu(self, nature):
        existants = sum(1 for p in self.propositions if p["existe"])
        donnees = {
            "statut": STATUT_PROPOSE if self.propositions else "aucune proposition retenue",
            "proposes": len(self.propositions),
            "deja_au_parc": existants,
            "refus": self.refus[:MAX_DETAILS_RETOUR],
            "refus_total": len(self.refus),
            "non_proposes": self.non_proposes[:MAX_DETAILS_RETOUR],
        }
        if self.hors_limite:
            donnees["hors_limite"] = self.hors_limite
            donnees["limite"] = (
                f"Limite de {MAX_PROPOSITIONS_PAR_TOUR} propositions par tour atteinte : "
                f"{self.hors_limite} n'ont pas été proposées. Dis-le à l'utilisateur ; il "
                "pourra les demander au message suivant, une fois celles-ci validées."
            )
        return ResultatOutil(
            ok=bool(self.propositions),
            donnees=donnees,
            resume=f"{len(self.propositions)} {nature}(s) proposé(s), {len(self.refus)} valeur(s) refusée(s)",
            propositions=self.propositions,
        )


def _proposer_batiments(arguments, tour):
    garde = _garde_du_tour(tour)
    identifiants = _identifiants_du_tour(tour)
    lot = _Lot(tour)

    for indice, brut in enumerate(arguments["batiments"]):
        if not lot.place_restante():
            lot.hors_limite += 1
            continue
        examen = examiner_batiment(brut, tour.group_id, garde)
        if examen["erreurs"]:
            lot.ecarter(indice, examen["erreurs"])
            continue
        triplet = (examen["id_site"], examen["id_batiment"], examen["id_section"])
        cle = ("batiment", *triplet)
        if cle in lot.deja_proposes:
            lot.ecarter(indice, ["déjà proposé dans ce tour"])
            continue
        existe = triplet in identifiants.triplets
        if existe and not examen["valeurs"]:
            lot.ecarter(indice, ["bâtiment déjà au parc et aucune valeur acceptée : rien à changer"])
            continue

        avertissements = list(examen["avertissements"])
        if existe:
            avertissements.append("Ce bâtiment existe déjà : ses valeurs seront remplacées.")
        lot.ajouter(cle, {
            "type": "batiment",
            "titre": f"Bâtiment {examen['id_batiment']} (site {examen['id_site']})",
            "id_site": examen["id_site"],
            "id_batiment": examen["id_batiment"],
            "id_section": examen["id_section"],
            "valeurs": examen["valeurs"],
            "sources": examen["sources"],
            "existe": existe,
            "refus": examen["refus"],
            "avertissements": avertissements,
        })
    return lot.rendu("bâtiment")


def _apercu_rnb(adresse, commune):
    donnees, erreur = sources_parc.rechercher_rnb(adresse, commune)
    if erreur:
        return {"nombre": None, "methode": None, "erreur": str(erreur)}
    return {"nombre": donnees["nombre"], "methode": donnees["methode"], "erreur": None}


def _proposer_sites(arguments, tour):
    garde = _garde_du_tour(tour)
    identifiants = _identifiants_du_tour(tour)
    lot = _Lot(tour)

    for indice, brut in enumerate(arguments["sites"]):
        if not lot.place_restante():
            lot.hors_limite += 1
            continue
        examen = examiner_site(brut, tour.group_id, garde)
        if examen["erreurs"]:
            lot.ecarter(indice, examen["erreurs"])
            continue
        cle = ("site", examen["id_site"])
        if cle in lot.deja_proposes:
            lot.ecarter(indice, ["déjà proposé dans ce tour"])
            continue

        avertissements = list(examen["avertissements"])
        existe = examen["id_site"] in identifiants.sites
        if existe:
            # Inutile d'interroger le RNB : l'application refusera ce site.
            apercu = {"nombre": None, "methode": None, "erreur": None}
            avertissements.append("Ce site existe déjà : il sera refusé à l'application.")
        else:
            apercu = _apercu_rnb(examen["adresse"], examen["commune"])
            if apercu["erreur"]:
                avertissements.append(
                    "Le RNB est indisponible : le nombre de bâtiments n'est pas connu, et "
                    "l'ajout échouera tant que la panne dure."
                )
            elif apercu["nombre"] == 0:
                avertissements.append(
                    "Aucun bâtiment trouvé au RNB à cette adresse : le site sera créé avec une seule ligne."
                )
        lot.ajouter(cle, {
            "type": "site_rnb",
            "titre": f"Site {examen['id_site']} : {examen['adresse']}, {examen['commune']}",
            "id_site": examen["id_site"],
            "adresse": examen["adresse"],
            "commune": examen["commune"],
            "valeurs": examen["valeurs"],
            "sources": examen["sources"],
            "apercu_rnb": apercu,
            "existe": existe,
            "refus": examen["refus"],
            "avertissements": avertissements,
        })
    return lot.rendu("site")


# ── Définition de l'agent ────────────────────────────────────────────────────


def _objet(proprietes, requis=()):
    return {
        "type": "object",
        "additionalProperties": False,
        "required": list(requis),
        "properties": proprietes,
    }


def _chaine(longueur, minimum=1):
    return {"type": "string", "minLength": minimum, "maxLength": longueur}


_SCHEMA_SOURCES = {
    "type": "array",
    "maxItems": MAX_SOURCES,
    "items": _objet(
        {"libelle": _chaine(LONGUEUR_SOURCE), "url": _chaine(LONGUEUR_URL_SOURCE)},
        ("libelle",),
    ),
}


def _outils(_tour):
    outils = [
        Outil(
            nom="rechercher_siret",
            description=(
                "Cherche une collectivité par son nom : SIREN, siège, établissements. Le code "
                "INSEE, s'il est connu, place d'abord la collectivité de cette commune."
            ),
            parametres=_objet({"nom": _chaine(200), "code_insee": _chaine(5)}, ("nom",)),
            executer=_rechercher_siret,
            libelle=lambda a: f"Recherche de la collectivité « {a['nom']} »",
        ),
        Outil(
            nom="batiments_du_siret",
            description=(
                "Bâtiments possédés d'après la BDNB, à partir d'un SIRET ou d'un SIREN. La "
                "propriété est connue au SIREN : le résultat vaut pour toute la personne morale."
            ),
            parametres=_objet(
                {
                    "siret": _chaine(20),
                    "limite": {"type": "integer", "minimum": 1, "maximum": sources_parc.MAX_BATIMENTS},
                },
                ("siret",),
            ),
            executer=_batiments_du_siret,
            libelle=lambda a: f"Bâtiments possédés par {a['siret']}",
        ),
        Outil(
            nom="lire_url",
            description=(
                "Lit une page ou un fichier texte public (HTML, JSON, XML, CSV). « debut » "
                "reprend la lecture à la valeur « suite » du résultat précédent."
            ),
            parametres=_objet(
                {"url": _chaine(web.LONGUEUR_URL_MAX), "debut": {"type": "integer", "minimum": 0}},
                ("url",),
            ),
            executer=_lire_url,
            libelle=lambda a: f"Lecture de {_hote_affiche(a['url'])}",
        ),
        Outil(
            nom="rechercher_donnees_ouvertes",
            description="Cherche des jeux de données sur data.gouv.fr.",
            parametres=_objet({"requete": _chaine(200)}, ("requete",)),
            executer=_rechercher_donnees_ouvertes,
            libelle=lambda a: f"Données ouvertes : « {a['requete']} »",
        ),
        Outil(
            nom="interroger_geoportail",
            description=(
                "Interroge un service cartographique public (ArcGIS REST, Opendatasoft, WFS, "
                "GeoJSON). Sans « couche » : liste les couches. Avec « couche » : rend des objets "
                "avec leurs attributs et leur position. « filtre » est dans la syntaxe du service "
                "(where ArcGIS, ODSQL, CQL ou filtre OGC)."
            ),
            parametres=_objet(
                {
                    "url": _chaine(web.LONGUEUR_URL_MAX),
                    "type": {"type": "string", "enum": list(sources_parc.TYPES_GEOPORTAIL)},
                    "couche": _chaine(200),
                    "filtre": _chaine(1000),
                    "limite": {"type": "integer", "minimum": 1, "maximum": sources_parc.MAX_OBJETS},
                },
                ("url",),
            ),
            executer=_interroger_geoportail,
            libelle=lambda a: f"Géoportail {_hote_affiche(a['url'])}",
        ),
        Outil(
            nom="rechercher_rnb",
            description="Cherche les bâtiments du RNB à une adresse. N'écrit rien.",
            parametres=_objet(
                {"adresse": _chaine(LONGUEUR_ADRESSE), "commune": _chaine(LONGUEUR_COMMUNE)},
                ("adresse", "commune"),
            ),
            executer=_rechercher_rnb,
            libelle=lambda a: f"RNB : {a['adresse']}, {a['commune']}",
        ),
        outil_lister_champs(),
        Outil(
            nom="sites_existants",
            description="Liste les identifiants de site déjà présents dans ce parc.",
            parametres=_objet({"recherche": _chaine(100, minimum=0)}),
            executer=_sites_existants,
            libelle=lambda a: "Lecture des sites du parc",
        ),
        Outil(
            nom="proposer_batiment",
            description=(
                "Propose d'ajouter ou de compléter des bâtiments décrits par une source. "
                "« id_section » absent vaut « id_batiment ». « valeurs » : {nom du champ: valeur}. "
                "Rien n'est écrit : l'utilisateur valide."
            ),
            parametres=_objet(
                {
                    "batiments": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": MAX_BATIMENTS_PAR_APPEL,
                        "items": _objet(
                            {
                                "id_site": _chaine(LONGUEUR_ID),
                                "id_batiment": _chaine(LONGUEUR_ID),
                                "id_section": _chaine(LONGUEUR_ID),
                                "valeurs": {"type": "object"},
                                "sources": _SCHEMA_SOURCES,
                            },
                            ("id_site", "id_batiment"),
                        ),
                    },
                },
                ("batiments",),
            ),
            executer=_proposer_batiments,
            libelle=lambda a: f"Préparation de {len(a['batiments'])} bâtiment(s)",
        ),
        Outil(
            nom="proposer_site_rnb",
            description=(
                "Propose de créer des sites dont les bâtiments seront retrouvés au RNB à partir "
                "de l'adresse. À préférer quand tu connais le site mais pas ses bâtiments. Rien "
                "n'est écrit : l'utilisateur valide."
            ),
            parametres=_objet(
                {
                    "sites": {
                        "type": "array",
                        "minItems": 1,
                        "maxItems": MAX_SITES_PAR_APPEL,
                        "items": _objet(
                            {
                                "id_site": _chaine(LONGUEUR_ID),
                                "adresse": _chaine(LONGUEUR_ADRESSE),
                                "commune": _chaine(LONGUEUR_COMMUNE),
                                "valeurs": {"type": "object"},
                                "sources": _SCHEMA_SOURCES,
                            },
                            ("id_site", "adresse", "commune"),
                        ),
                    },
                },
                ("sites",),
            ),
            executer=_proposer_sites,
            libelle=lambda a: f"Préparation de {len(a['sites'])} site(s)",
        ),
    ]
    if sources_parc.recherche_web_disponible():
        outils.insert(4, Outil(
            nom="rechercher_web",
            description="Recherche sur le web. Vérifie ensuite ce que tu trouves avec « lire_url ».",
            parametres=_objet({"requete": _chaine(200)}, ("requete",)),
            executer=_rechercher_web,
            libelle=lambda a: f"Recherche web : « {a['requete']} »",
        ))
    return outils


def _hote_affiche(url):
    """L'hôte seul : le détail de l'étape ne doit pas exposer une requête entière."""
    try:
        return urlsplit(url).hostname or "adresse invalide"
    except ValueError:
        return "adresse invalide"


def _message_contexte(tour):
    nom = tour.group_row.get("name") or f"groupe {tour.group_id}"
    try:
        identifiants = _identifiants_du_tour(tour)
    except Exception:
        # Le tour peut continuer ; ce qu'il ne doit pas faire, c'est croire le parc vide.
        logger.exception("agent parc : lecture des identifiants impossible")
        return f"Parc : {nom}. Son contenu n'a pas pu être lu : ne suppose pas qu'il est vide."
    return (
        f"Parc : {nom}. Il compte {identifiants.lignes} ligne(s) de bâtiment "
        f"et {len(identifiants.sites)} site(s)."
    )


CONSIGNE = """Tu aides à constituer le parc de bâtiments d'une collectivité à partir de sources publiques.

Méthode :
1. Identifie la collectivité et son SIREN avec « rechercher_siret ». Si plusieurs
   collectivités correspondent, demande laquelle est la bonne plutôt que de choisir.
2. Recense son patrimoine en croisant les sources : « batiments_du_siret » pour ce qu'elle
   possède, « rechercher_donnees_ouvertes » et « rechercher_web » (s'il est proposé) pour
   trouver des inventaires publiés, « interroger_geoportail » pour les portails
   cartographiques (d'abord sans « couche », pour voir ce qu'ils offrent), « lire_url » pour
   une page ou un fichier. Compare ce que disent les sources et signale leurs désaccords
   sans trancher à la place de l'utilisateur.
3. Regarde ce qui existe déjà avec « sites_existants » et les champs du parc avec
   « lister_champs » : tu ne renseignes que des champs de ce parc.
4. Propose. Préfère « proposer_site_rnb » quand tu connais un site et son adresse mais pas
   ses bâtiments : le Référentiel national des bâtiments les retrouvera. Réserve
   « proposer_batiment » à ce qu'une source décrit réellement.

Règles :
- N'invente jamais un identifiant ni une valeur. Un identifiant vient d'une source
  (référence d'un inventaire, code d'établissement, identifiant BDNB ou RNB) ou de
  l'utilisateur : si tu n'en as pas, demande-lui comment nommer ses sites.
- Cite dans chaque proposition ce sur quoi elle repose (« sources » : libellé, et adresse
  quand elle existe).
- Propose plutôt que d'affirmer : ce que tu trouves reste à confirmer. Rien n'est créé
  avant que l'utilisateur ait validé tes propositions dans le panneau.
- Une valeur refusée l'est avec son motif : ne la reformule pas pour la faire passer,
  signale-la.
- La propriété connue par la BDNB porte sur le SIREN entier : dis-le quand cela compte.
- Termine en disant ce que tu proposes, ce qui reste à vérifier, et ce que tu n'as pas pu
  vérifier, avec la panne ou le manque qui l'explique."""


DEFINITION = DefinitionAgent(
    id="import_parc",
    titre="Création du parc",
    description=(
        "Recherche les bâtiments d'une collectivité dans les sources publiques et propose de "
        "les ajouter au parc, sources à l'appui."
    ),
    page="import",
    exemples=(
        "Crée le parc de la commune de Nîmes à partir des sources publiques.",
        "Retrouve les écoles de la ville et propose-les comme sites.",
        "Quels bâtiments la BDNB rattache-t-elle à notre SIREN ?",
    ),
    consigne=CONSIGNE,
    autorise=lambda autorisation, group_id: autorisation.group(group_id) and autorisation.gestionnaire(),
    outils=_outils,
    message_contexte=_message_contexte,
)
