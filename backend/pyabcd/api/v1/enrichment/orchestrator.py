"""
Les deux parcours d'enrichissement, orchestrés côté serveur.

L'ancienne page faisait boucler le navigateur : un appel backend par bâtiment,
répété pour chaque champ, et un balayage complet du parc avant chaque
lancement pour reconstruire la correspondance bâtiment/site. Ici, un seul
point d'entrée, une seule lecture d'inventaire, et un **rapport** à la fin.

| Phase | « parc défini » | « sites seulement » |
|---|---|---|
| 0 | Inventaire, en une lecture | idem |
| A | — | Découverte RNB des bâtiments de chaque site |
| B | Géolocalisation des bâtiments sans coordonnées | idem |
| C | Références BDNB + DPE, **sans écrire** | idem |
| D | Pré-complétion : projections, arbitrages, interprétation | idem |

**Qui écrit quoi.** Les phases A et B écrivent directement : elles produisent
de la **structure** — des lignes de bâtiment, des coordonnées — et non des
valeurs de méthode. Tout le reste passe par `WriteGuard`, qui est la seule
chose à toucher une valeur d'input.

**Une panne n'est pas une absence.** Chaque phase distingue l'échec d'appel du
« rien trouvé », et le rapport les compte séparément. C'est ce que l'ancien
code rendait impossible, en avalant ses exceptions pour répondre 200 à vide.

**Un échec ne contamine qu'un bâtiment.** La phase D attrape les erreurs
d'Albert bâtiment par bâtiment : une fiche biscornue qui fait rendre un JSON
hors schéma coûte ce bâtiment-là, pas les quatre cents suivants. Une série
d'échecs **consécutifs** arrête la phase, et un refus qui ne vient pas du
bâtiment — budget épuisé, clé invalide — l'arrête du premier coup. Dans tous
les cas le coût déjà engagé est rapporté : c'est le seul chiffre qui permette
de décider d'une relance.

**Rien n'est écrit sans un appariement.** Une valeur dont la source déclarée
ne correspond à aucune section de la fiche, ou dont l'appariement n'atteint
pas la fiabilité haute, n'est pas écrite. C'est le pendant de la règle de
`WriteGuard` sur les provenances inconnues : ce qu'on ne sait pas qualifier ne
s'écrit pas.
"""

import logging
import re

from ..albert import (
    AlbertAccountExpired,
    AlbertAuthError,
    AlbertBudgetExceeded,
    AlbertError,
)
from ..albert.cles import client_pour
from ..Database.BDD import database
from ..Utils.Text import simplify
from . import judging, prefill, provenance as prov, reference, sources, throttle
from .columns import resoudre
from .geo import as_float
from .matching import HAUTE, MOYENNE, valeurs_concordent
from .writeguard import COLONNES_RESERVEES, WriteGuard

logger = logging.getLogger("pyabcd.enrichment")

SCENARIO_PARC = "parc"
SCENARIO_SITES = "sites"

#: Noms sous lesquels la typologie d'un bâtiment peut se présenter. Le premier
#: trouvé dans le parc est employé par la porte de cohérence.
CHAMPS_TYPOLOGIE_PARC = ("Usage", "Typologie", "Type de bâtiment", "Destination")

#: Forme d'un identifiant RNB : douze caractères, chiffres et majuscules.
IDENTIFIANT_RNB = re.compile(r"[0-9A-Z]{12}")


#: Propositions et rejets détaillés conservés dans le rapport. Un parc de 500
#: bâtiments peut produire des milliers de lignes ; le décompte complet reste
#: exact, seul le **détail** est borné, comme pour les bâtiments non découpés.
MAX_DETAIL = 500

#: Exemples joints à chaque agrégat (champ × source). Dix suffisent à juger une
#: règle — c'est tout l'intérêt de valider par champ et par source plutôt que
#: bâtiment par bâtiment : le relecteur juge une règle, pas 280 cas.
MAX_EXEMPLES = 10


class Rapport:
    """Ce que le parcours a fait, et ce qu'il n'a pas pu faire.

    Le détail des pannes est aussi important que celui des succès : un parcours
    où l'ADEME était indisponible doit se lire comme tel, et non comme un parc
    sans DPE.

    **Trois sorties, et pas une seule.** Ce qui a été écrit, ce qui est
    *proposé* — fiabilité moyenne, ou arbitrage indécidable : prouvé mais non
    écrit —, et ce qui a été *rejeté* avec son motif. Les deux dernières
    étaient calculées puis jetées, si bien qu'un parcours ayant trouvé
    quarante valeurs toutes écartées se lisait comme un parcours qui n'avait
    rien trouvé. L'interface annonce depuis le début que « les moyens sont
    proposés » : c'est ici que la phrase devient vraie.
    """

    def __init__(self):
        self.phases = {}
        self.pannes = {}
        self.appariements = {}
        self.usage = None
        self.cadencement = None
        self.messages = []
        self.propositions = []
        self.rejets = []
        self._propositions_total = 0
        self._rejets_total = 0

    def phase(self, nom, **compteurs):
        self.phases[nom] = compteurs

    def panne(self, source, code):
        cle = f"{source}:{code}"
        self.pannes[cle] = self.pannes.get(cle, 0) + 1

    def proposer(self, entree):
        """Une valeur prouvée mais non écrite, avec le motif qui l'en empêche."""
        self._propositions_total += 1
        if len(self.propositions) < MAX_DETAIL:
            self.propositions.append(entree)

    def rejeter(self, entree):
        """Une valeur que la chaîne de vérification n'a pas pu prouver."""
        self._rejets_total += 1
        if len(self.rejets) < MAX_DETAIL:
            self.rejets.append(entree)

    @property
    def propositions_total(self):
        return self._propositions_total

    @property
    def rejets_total(self):
        return self._rejets_total

    def as_dict(self):
        return {
            "phases": self.phases,
            "pannes": self.pannes,
            "appariements": self.appariements,
            "usage": self.usage.as_dict() if self.usage is not None else None,
            "cadencement": self.cadencement.as_dict() if self.cadencement is not None else None,
            "messages": self.messages,
            "propositions": {
                "total": self._propositions_total,
                "detail": self.propositions,
                "par_champ": _agreger(self.propositions),
            },
            "rejets": {
                "total": self._rejets_total,
                "detail": self.rejets,
                "par_motif": _compter(self.rejets, "motif"),
            },
        }


def _agreger(propositions):
    """Groupe les propositions par (champ, source, fiabilité).

    C'est la forme que le § 2.3 du document 05 appelle de ses vœux : « Surface
    utile : 280 bâtiments pré-complétés depuis le DPE, appariement haute
    fiabilité, maille bâtiment, voici 10 exemples ». Le relecteur juge alors
    **une règle**, pas 280 cas — la validation par champ et par source est la
    seule praticable sur un parc entier.
    """
    agregats = {}
    for proposition in propositions:
        cle = (proposition.get("champ"), proposition.get("source"),
               proposition.get("fiabilite"), proposition.get("motif"))
        agregat = agregats.setdefault(cle, {
            "champ": cle[0], "source": cle[1], "fiabilite": cle[2],
            "motif": cle[3], "maille": proposition.get("maille"),
            "nombre": 0, "exemples": [],
        })
        agregat["nombre"] += 1
        if len(agregat["exemples"]) < MAX_EXEMPLES:
            agregat["exemples"].append({
                "bat_id": proposition.get("bat_id"),
                "valeur": proposition.get("valeur"),
                "libelle_source": proposition.get("libelle_source"),
                "citation": proposition.get("citation"),
            })
    return sorted(agregats.values(), key=lambda a: (-a["nombre"], a["champ"] or ""))


def _compter(entrees, cle):
    compteurs = {}
    for entree in entrees:
        valeur = entree.get(cle) or "?"
        compteurs[valeur] = compteurs.get(valeur, 0) + 1
    return compteurs


def executer(group_id, scenario, *, user_email=None, avec_prefill=True,
             avec_segmentation=True, progression=None):
    """Lance un parcours d'enrichissement. Rend le rapport.

    `progression` est un dictionnaire mutable `{"value", "text"}`, celui que le
    dispatch asynchrone de pyabcd fait remonter au front.
    """
    rapport = Rapport()
    inventaire = _inventaire(group_id)
    rapport.phase("inventaire",
                  batiments=len(inventaire["lignes"]),
                  sans_coordonnees=sum(1 for l in inventaire["lignes"] if not _a_coordonnees(l, inventaire)),
                  colonnes_manquantes=inventaire["colonnes_manquantes"])

    if inventaire["colonnes_manquantes"]:
        rapport.messages.append(
            "Colonnes requises absentes du parc : "
            + ", ".join(inventaire["colonnes_manquantes"])
            + " — l'enrichissement ne peut pas géocoder."
        )
        return rapport

    # Un cadenceur par parcours : les régulateurs qu'il emploie sont partagés
    # par le processus — le quota porte sur l'adresse IP — mais ses compteurs
    # ne décrivent que ce parcours-ci, et c'est ce qui part dans le rapport.
    cadenceur = throttle.Cadenceur()
    rapport.cadencement = cadenceur.compteurs
    cache = sources.CacheGeocodage(cadenceur)

    if scenario == SCENARIO_SITES:
        _phase_decouverte(inventaire, cache, rapport, progression, cadenceur)
        inventaire = _inventaire(group_id)  # les lignes ont changé

    _phase_geolocalisation(inventaire, cache, rapport, progression)
    inventaire = _inventaire(group_id)  # latitudes et longitudes écrites

    references = _phase_references(inventaire, cache, rapport, progression, cadenceur)

    if avec_prefill:
        _phase_precompletion(group_id, inventaire, references, rapport, progression,
                             user_email=user_email)

    rapport.phase("geocodage", appels=cache.appels)
    _avertir_des_pannes(rapport)
    return rapport


def _avertir_des_pannes(rapport):
    """Dit en clair ce qu'un tableau de compteurs laisse passer.

    Un parcours peut se terminer « normalement » alors qu'un référentiel a
    refusé la moitié de ses appels. Sans phrase explicite, le rapport se lit
    comme un parc pauvre en données.
    """
    compteurs = rapport.cadencement
    if compteurs is None:
        return

    for hote in sorted(compteurs.injoignables):
        rapport.messages.append(
            f"{hote} a été déclaré injoignable en cours de parcours après une "
            "série de refus : les bâtiments traités ensuite n'ont pas été "
            "interrogés sur cette source. Relancer plus tard les complétera."
        )

    refuses = sum(compteurs.refus.values())
    if refuses:
        rapport.messages.append(
            f"{refuses} appel(s) repoussés par un quota ou une surcharge, dont "
            f"{compteurs.reprises_reussies} rattrapés par une reprise. "
            f"{compteurs.attente_totale:.0f} s passées à attendre volontairement "
            "pour rester sous les limites. Si ce nombre reste élevé, abaisser "
            "ENRICHMENT_CADENCES pour l'hôte concerné."
        )


# ----------------------------------------------------------------------
# Phase 0 — inventaire
# ----------------------------------------------------------------------

def _inventaire(group_id):
    """Tout ce dont les phases ont besoin, en une lecture.

    Remplace le `buildBuildingIdToSiteId` du frontend, qui interrogeait le
    backend une fois par bâtiment — et le refaisait à chaque lancement.
    """
    groupes = database("usergroup").get_rows_from_attr("id", group_id)
    if not groupes or "tablename" not in groupes[0]:
        raise ValueError(f"Groupe {group_id} inconnu ou sans table")
    group_basename = groupes[0]["tablename"]

    DB = database(f"{group_basename}inputs")
    colonnes_reelles = DB.get_columns()
    colonnes = resoudre(colonnes_reelles)
    lignes = DB.get_rows_where([]) or []
    # Les colonnes telles qu'elles existent dans la table — déjà simplifiées.
    # C'est la liste qui borne ce qu'on soumet au modèle : lui proposer un
    # champ que le parc ne porte pas, c'est payer une extraction pour un refus
    # certain en `REFUS_CHAMP_INCONNU`.
    colonnes_table = set(colonnes_reelles)

    typologie = None
    index = {simplify(c): c for c in colonnes_reelles}
    for candidat in CHAMPS_TYPOLOGIE_PARC:
        if simplify(candidat) in index:
            typologie = index[simplify(candidat)]
            break

    return {
        "group_id": group_id,
        "group_basename": group_basename,
        "colonnes": colonnes,
        "colonnes_table": colonnes_table,
        "colonnes_manquantes": [c for c in ("adresse", "commune") if c not in colonnes],
        "colonne_typologie": typologie,
        "lignes": lignes,
        "colonne_site": simplify("Id Site"),
        "colonne_batiment": simplify("Id Batiment"),
    }


def _a_coordonnees(ligne, inventaire):
    colonnes = inventaire["colonnes"]
    lat = as_float(ligne.get(colonnes.get("latitude"))) if "latitude" in colonnes else None
    lon = as_float(ligne.get(colonnes.get("longitude"))) if "longitude" in colonnes else None
    return lat is not None and lon is not None


def _adresse(ligne, inventaire):
    colonnes = inventaire["colonnes"]
    return ligne.get(colonnes["adresse"]), ligne.get(colonnes["commune"])


# ----------------------------------------------------------------------
# Phase A — découverte RNB
# ----------------------------------------------------------------------

def _sites_a_decouper(inventaire):
    """Sites encore décrits par une seule ligne. Rend `(lignes, nombre_deja_decoupes)`.

    C'est ce qui rend la découverte rejouable : un site déjà découpé compte
    plusieurs lignes, ou une ligne portant un identifiant RNB. Le relancer
    recréerait ses bâtiments à chaque passage.
    """
    colonne_site = inventaire["colonne_site"]
    colonne_batiment = inventaire["colonne_batiment"]
    par_site = {}
    for ligne in inventaire["lignes"]:
        site = ligne.get(colonne_site)
        cle = site if site not in (None, "") else ("ligne", ligne.get("id"))
        par_site.setdefault(cle, []).append(ligne)

    a_decouper = []
    deja_decoupes = 0
    for lignes in par_site.values():
        batiment = str(lignes[0].get(colonne_batiment) or "")
        if len(lignes) == 1 and not IDENTIFIANT_RNB.fullmatch(batiment):
            a_decouper.append(lignes[0])
        else:
            deja_decoupes += 1
    return a_decouper, deja_decoupes


def _phase_decouverte(inventaire, cache, rapport, progression, cadenceur=None):
    """Crée une ligne de bâtiment par bâtiment RNB trouvé pour chaque site.

    Quatre différences avec l'ancien `batrnbfromsite` :

    - le repli demandé est en place : adresse, puis **clé BAN**, puis boîte
      englobante autour du point géocodé ;
    - le `rnb_id` n'est écrit que dans « Id Batiment ». L'ancien code le
      mettait aussi dans « Id Section », ce qui écrasait une information du
      parc sans raison ;
    - un échec d'appel est compté comme tel, là où l'ancien `except: pass`
      rendait une liste vide indiscernable d'un site sans bâtiment ;
    - un site déjà découpé est laissé tel quel (`_sites_a_decouper`).
    """
    DB = database(f"{inventaire['group_basename']}inputs")
    crees = 0
    sites_traites = 0
    sites_sans_batiment = []
    lignes_a_decouper, sites_deja_decoupes = _sites_a_decouper(inventaire)

    for ligne in lignes_a_decouper:
        adresse, commune = _adresse(ligne, inventaire)
        if not adresse or not commune:
            continue
        sites_traites += 1
        _avancer(progression, f"RNB — site {sites_traites}")

        candidat, _, erreur = cache.geocoder(adresse, commune)
        if erreur:
            rapport.panne("adresse", erreur)

        batiments, methode, erreur_rnb = sources.rnb_batiments(
            adresse, commune,
            cle_ban=(candidat or {}).get("cle_ban"),
            lat=(candidat or {}).get("lat"),
            lon=(candidat or {}).get("lon"),
            cadenceur=cadenceur,
        )
        if erreur_rnb:
            rapport.panne("rnb", erreur_rnb)

        appariement = sources.rnb_appariement(batiments, methode, cible=f"{adresse}, {commune}")
        _compter_fiabilite(
            rapport.appariements.setdefault("rnb", {}), appariement, erreur_rnb
        )

        if not batiments:
            sites_sans_batiment.append(ligne.get(inventaire["colonne_site"]))
            continue

        crees += _creer_lignes(DB, ligne, batiments, inventaire)

    rapport.phase("decouverte_rnb",
                  sites_traites=sites_traites,
                  lignes_creees=crees,
                  sites_deja_decoupes=sites_deja_decoupes,
                  sites_sans_batiment=sites_sans_batiment[:50])


def _creer_lignes(DB, ligne_site, batiments, inventaire):
    """Première ligne mise à jour, les suivantes ajoutées."""
    colonnes = inventaire["colonnes"]
    cree = 0
    for index, batiment in enumerate(batiments):
        nouvelle = dict(ligne_site)
        nouvelle[inventaire["colonne_batiment"]] = batiment.get("rnb_id")
        coordonnees = (batiment.get("point") or {}).get("coordinates")
        if coordonnees and len(coordonnees) == 2:
            if "latitude" in colonnes:
                nouvelle[colonnes["latitude"]] = coordonnees[1]
            if "longitude" in colonnes:
                nouvelle[colonnes["longitude"]] = coordonnees[0]
        if index == 0:
            DB.update_row(ligne_site["id"], nouvelle)
        else:
            nouvelle.pop("id", None)
            DB.add_row(nouvelle)
            cree += 1
    return cree


# ----------------------------------------------------------------------
# Phase B — géolocalisation
# ----------------------------------------------------------------------

def _phase_geolocalisation(inventaire, cache, rapport, progression):
    """Écrit latitude et longitude des bâtiments qui n'en ont pas.

    Écriture directe, et c'est assumé : une coordonnée est un fait
    géographique issu d'un référentiel public, vérifiable par un score, pas
    une valeur de méthode. Un candidat de type `municipality` est **écarté** —
    c'est le centroïde de la commune, et l'ancien code l'acceptait.
    """
    DB = database(f"{inventaire['group_basename']}inputs")
    colonnes = inventaire["colonnes"]
    if "latitude" not in colonnes or "longitude" not in colonnes:
        rapport.phase("geolocalisation", ignoree="colonnes _latitude_ / _longitude_ absentes")
        return

    ecrits = 0
    ecartes = []
    par_fiabilite = {}

    for ligne in inventaire["lignes"]:
        if _a_coordonnees(ligne, inventaire):
            continue
        adresse, commune = _adresse(ligne, inventaire)
        if not adresse or not commune:
            continue
        _avancer(progression, f"Géolocalisation — {ecrits + len(ecartes) + 1}")

        candidat, appariement, erreur = cache.geocoder(adresse, commune)
        if erreur:
            rapport.panne("adresse", erreur)
            # Compté comme non interrogé, et non silencieusement ignoré : sans
            # cela, un bâtiment resté sans coordonnées pour cause de refus
            # n'apparaissait nulle part dans le rapport.
            _compter_fiabilite(par_fiabilite, appariement, erreur)
            continue

        _compter_fiabilite(par_fiabilite, appariement, None)
        if candidat is None or appariement.fiabilite not in (HAUTE, MOYENNE):
            ecartes.append({"bat_id": ligne["id"], "motif": appariement.motif})
            continue

        DB.update_row(ligne["id"], {
            colonnes["latitude"]: candidat["lat"],
            colonnes["longitude"]: candidat["lon"],
        })
        prov.ecrire(inventaire["group_basename"], {ligne["id"]: {
            colonnes["latitude"]: prov.entree(prov.ORIGINE_ENRICHISSEMENT, source="adresse",
                                              voie=prov.VOIE_PROJECTION,
                                              appariement=appariement.as_dict()),
            colonnes["longitude"]: prov.entree(prov.ORIGINE_ENRICHISSEMENT, source="adresse",
                                               voie=prov.VOIE_PROJECTION,
                                               appariement=appariement.as_dict()),
        }})
        ecrits += 1

    rapport.phase("geolocalisation", batiments_geolocalises=ecrits,
                  ecartes=len(ecartes), detail_ecartes=ecartes[:50])
    rapport.appariements["adresse"] = par_fiabilite


# ----------------------------------------------------------------------
# Phase C — données de référence, sans écriture
# ----------------------------------------------------------------------

def _phase_references(inventaire, cache, rapport, progression, cadenceur=None):
    """Récupère BDNB et DPE pour chaque bâtiment. **N'écrit rien.**

    Une passe par bâtiment, et toutes les propriétés gardées : l'ancien code
    refaisait deux appels BDNB et jusqu'à neuf appels DPE **par champ**.

    **Un appel refusé n'est pas un appariement écarté.** C'est la correction la
    plus importante de cette phase : le compteur de fiabilité était incrémenté
    même quand l'appel avait échoué, si bien qu'un parcours ayant pris 237
    refus de la BDNB rapportait 307 bâtiments « écartés » dont les trois quarts
    n'avaient jamais été évalués. Un refus va désormais dans `injoignable`, qui
    ne se confond plus avec un rejet sur le fond.
    """
    par_batiment = {}
    par_fiabilite = {"bdnb": {}, "dpe_tertiaire": {}}
    traites = 0

    for ligne in inventaire["lignes"]:
        adresse, commune = _adresse(ligne, inventaire)
        if not adresse or not commune:
            continue
        traites += 1
        _avancer(progression, f"Références — bâtiment {traites}")

        colonnes = inventaire["colonnes"]
        lat = ligne.get(colonnes.get("latitude")) if "latitude" in colonnes else None
        lon = ligne.get(colonnes.get("longitude")) if "longitude" in colonnes else None
        candidat, appariement_geo, erreur = cache.geocoder(adresse, commune)
        if erreur:
            rapport.panne("adresse", erreur)

        # La clé BAN n'est transmise que si le géocodage qui l'a produite
        # atteint le seuil qui autorise déjà l'écriture d'une coordonnée
        # (phase B) : un `municipality` rend un code INSEE, pas une clé
        # d'adresse, et interroger la BDNB avec vaut un appel perdu. Sa
        # fiabilité voyage avec elle, parce qu'une jointure exacte sur une clé
        # approximative n'est pas une preuve haute.
        cle_ban, fiabilite_cle, score_cle = None, None, None
        if candidat and appariement_geo.fiabilite in (HAUTE, MOYENNE):
            cle_ban = candidat.get("cle_ban")
            fiabilite_cle = appariement_geo.fiabilite
            score_cle = appariement_geo.score

        donnees = {}
        appariements = {}

        fiche_bdnb, appariement_bdnb, erreur_bdnb = sources.bdnb_fiche(
            adresse, commune, cle_ban=cle_ban, fiabilite_cle=fiabilite_cle,
            score_cle=score_cle, cadenceur=cadenceur,
        )
        if erreur_bdnb:
            rapport.panne("bdnb", erreur_bdnb)
        if fiche_bdnb:
            donnees["bdnb"] = fiche_bdnb
            appariements["bdnb"] = appariement_bdnb
        _compter_fiabilite(par_fiabilite["bdnb"], appariement_bdnb, erreur_bdnb)

        fiche_dpe, appariement_dpe, erreur_dpe = sources.dpe_fiche(
            adresse, commune, lat=lat, lon=lon, cle_ban=cle_ban,
            fiabilite_cle=fiabilite_cle, score_cle=score_cle, cadenceur=cadenceur,
        )
        if erreur_dpe:
            rapport.panne("dpe_tertiaire", erreur_dpe)
        if fiche_dpe:
            donnees["dpe_tertiaire"] = fiche_dpe
            appariements["dpe_tertiaire"] = appariement_dpe
        _compter_fiabilite(par_fiabilite["dpe_tertiaire"], appariement_dpe, erreur_dpe)

        if donnees:
            par_batiment[ligne["id"]] = {"donnees": donnees, "appariements": appariements}

    _compter_partages(par_batiment)
    rapport.phase("references", batiments_traites=traites,
                  batiments_avec_donnees=len(par_batiment))
    rapport.appariements.update(par_fiabilite)
    return par_batiment


#: Bucket des bâtiments qu'on n'a pas pu interroger. Ce n'est pas un niveau de
#: fiabilité — il n'y a rien eu à apprécier — d'où un nom qui ne ressemble pas
#: aux quatre autres.
NON_INTERROGE = "injoignable"


def _compter_fiabilite(compteurs, appariement, erreur):
    """Range un bâtiment, en séparant le refus d'appel du rejet sur le fond."""
    cle = NON_INTERROGE if erreur else appariement.fiabilite
    compteurs[cle] = compteurs.get(cle, 0) + 1


def _compter_partages(par_batiment):
    """Renseigne `batiments_partageant_la_cle` sur chaque appariement.

    Information décisive pour l'arbitrage : si cinq bâtiments du parc pointent
    le même `batiment_groupe`, la valeur BDNB les décrit tous les cinq et ne
    distingue pas celui qu'on traite. Elle ne peut se calculer qu'ici, une
    fois tout le parc apparié.
    """
    compteurs = {}
    for contenu in par_batiment.values():
        for source, appariement in contenu["appariements"].items():
            if appariement.candidat_retenu:
                cle = (source, appariement.candidat_retenu)
                compteurs[cle] = compteurs.get(cle, 0) + 1
    for contenu in par_batiment.values():
        for source, appariement in contenu["appariements"].items():
            if appariement.candidat_retenu:
                appariement.batiments_partageant_la_cle = compteurs[(source, appariement.candidat_retenu)]


# ----------------------------------------------------------------------
# Phase D — pré-complétion
# ----------------------------------------------------------------------

#: Échecs **consécutifs** d'Albert au-delà desquels la phase s'arrête. Un
#: échec isolé — un hors-schéma sur une fiche biscornue — ne doit pas coûter
#: les quatre cents bâtiments suivants ; une série, en revanche, dit que c'est
#: la plateforme ou la clé qui est en cause, et insister ne ferait que dépenser.
#: Même raisonnement que le disjoncteur de `throttle` pour les hôtes publics.
SEUIL_ECHECS_CONSECUTIFS = 5

#: Refus qui ne concernent pas le bâtiment en cours mais le parcours entier :
#: budget épuisé, clé invalide, compte expiré. Les retenter cinq fois ne
#: rattrape rien et retarde le rapport — on s'arrête au premier.
ERREURS_FATALES = (AlbertBudgetExceeded, AlbertAuthError, AlbertAccountExpired)


def _champs_soumis(inventaire):
    """Champs proposés au modèle : ceux que **ce parc** porte réellement.

    `collect_fields` rend les inputs de toutes les méthodes — 372 champs — là
    où la table du groupe n'en porte qu'une part. Soumettre les autres coûte
    deux fois : des jetons pour un refus certain en `REFUS_CHAMP_INCONNU`, et
    de la justesse, parce que trois « Surface… » de trois méthodes se
    présentent alors ensemble au modèle et se confondent.

    Les colonnes réservées à la transversalité sont retirées pour la même
    raison : la porte les refuse, et la projection les écraserait.
    """
    from ..documents.fields import admin_kind_id, collect_fields

    kind_admin = admin_kind_id()
    if kind_admin is None:
        return []
    return _filtrer_champs(collect_fields(kind_admin), inventaire["colonnes_table"])


def _filtrer_champs(champs, colonnes_table):
    """Champs réellement écrivables dans cette table.

    Délègue à `documents.fields.restrict_to_columns`, que le banc d'essai des
    modèles emploie aussi : un taux de remplissage et un catalogue soumis qui
    ne porteraient pas sur le même ensemble de champs ne se compareraient pas.
    """
    from ..documents.fields import restrict_to_columns

    return restrict_to_columns(champs, colonnes_table, exclues=COLONNES_RESERVEES)


def _budget_disponible(client, rapport):
    """Le budget de la clé Albert permet-il de lancer la phase ?

    On **refuse un budget explicitement épuisé**, et on se contente de le
    rapporter sinon. Pas d'estimation du coût à venir : elle dépendrait du
    nombre de paquets par bâtiment, qui dépend des fiches, qu'on ne connaît
    qu'en les traitant. Un chiffre inventé ici ferait refuser des parcours
    finançables, ou en laisserait passer qui s'arrêteront au milieu.

    Un `/v1/me` illisible ne bloque rien : c'est un diagnostic, pas un
    verrou.
    """
    try:
        moi = client.whoami() or {}
    except AlbertError as exc:
        logger.info("precompletion : budget illisible (%s) — on lance quand même", exc.code)
        return True

    budget = moi.get("budget")
    if isinstance(budget, (int, float)) and budget <= 0:
        rapport.messages.append(
            "Pré-complétion non lancée : le budget de la clé Albert est épuisé "
            f"({budget}). Les phases précédentes sont acquises : une relance après "
            "rechargement n'écrira rien en double, mais interrogera de nouveau les "
            "référentiels avant la pré-complétion."
        )
        return False
    if budget is not None:
        rapport.messages.append(f"Budget Albert au lancement de la pré-complétion : {budget}.")
    return True


def _phase_precompletion(group_id, inventaire, references, rapport, progression,
                         user_email=None):
    """Projections, arbitrages et interprétation, puis écriture par la porte."""
    if not references:
        rapport.phase("precompletion", ignoree="aucune donnée de référence")
        return

    champs = _champs_soumis(inventaire)
    if not champs:
        rapport.phase("precompletion", ignoree="aucun champ remplissable identifié")
        return
    sens_par_champ = {c["name"]: c.get("help") for c in champs}

    compteurs = {"champs_soumis": len(champs), "batiments": 0,
                 "sans_source_ecrivable": 0, "typologie_fermee": 0,
                 "sans_desaccord": 0, "arbitrages": 0, "indecidables": 0,
                 "concordances_a_mailles_differentes": 0, "propositions": 0,
                 "candidats_sans_appariement": 0, "batiments_en_echec": 0}

    # Le client se construit avant la porte et avant toute lecture : si Albert
    # est coupé ou sans clé, rien de tout cela n'a lieu d'être fait.
    try:
        client = client_pour(user_email)
    except AlbertError as exc:
        rapport.messages.append(
            f"Pré-complétion non lancée : {exc.code}. Géolocalisation et données de "
            "référence sont faites ; relancer avec une clé Albert pour compléter."
        )
        rapport.phase("precompletion", ignoree=exc.code, **compteurs)
        return

    with client:
        if not _budget_disponible(client, rapport):
            rapport.phase("precompletion", ignoree="budget epuise", **compteurs)
            return

        garde = WriteGuard.pour_groupe(group_id, bat_ids=list(references))
        lignes_par_id = {l["id"]: l for l in inventaire["lignes"]}
        echecs_consecutifs = 0

        try:
            for bat_id, contenu in references.items():
                compteurs["batiments"] += 1
                _avancer(progression, f"Pré-complétion — bâtiment {compteurs['batiments']}")
                # Un bâtiment en échec est compté et le parcours continue : sa
                # fiche peut être seule en cause. C'est la règle « bâtiment par
                # bâtiment » du document 05, qui n'était pas tenue — une seule
                # erreur arrêtait la phase pour tout le reste du parc.
                try:
                    _precompleter_batiment(
                        client, bat_id, contenu, inventaire, lignes_par_id, champs,
                        sens_par_champ, garde, rapport, compteurs,
                    )
                except AlbertError as exc:
                    echecs_consecutifs += 1
                    compteurs["batiments_en_echec"] += 1
                    rapport.panne("albert", exc.code)
                    logger.warning("precompletion bat=%s echec=%s — %s",
                                   bat_id, exc.code, exc.detail)
                    if isinstance(exc, ERREURS_FATALES):
                        rapport.messages.append(
                            f"Pré-complétion arrêtée : {exc.code}. "
                            f"{compteurs['batiments']} bâtiments sur {len(references)} "
                            "ont été traités ; les écritures faites sont acquises. "
                            "Ce refus ne vient pas du bâtiment traité : insister ne "
                            "rattraperait rien."
                        )
                        if getattr(exc, "user_key", False):
                            # Le rapport est le seul retour de ce parcours : c'est
                            # ici que l'utilisateur apprend que sa clé est en cause.
                            rapport.messages.append(exc.message)
                        break
                    if echecs_consecutifs >= SEUIL_ECHECS_CONSECUTIFS:
                        rapport.messages.append(
                            f"Pré-complétion arrêtée après {echecs_consecutifs} échecs "
                            f"consécutifs d'Albert ({exc.code}) : "
                            f"{compteurs['batiments']} bâtiments sur {len(references)} "
                            "ont été traités. Les écritures faites sont conservées. Une "
                            "relance repartira du premier bâtiment : ceux déjà traités "
                            "seront soumis de nouveau à Albert, et facturés."
                        )
                        break
                else:
                    echecs_consecutifs = 0
        finally:
            # Le coût engagé se lit même après une interruption : c'est le seul
            # chiffre qui permet de décider d'une relance.
            rapport.usage = client.usage

    rapport.phase("precompletion", **compteurs, **garde.rapport())
    if rapport.propositions_total:
        rapport.messages.append(
            f"{rapport.propositions_total} valeur(s) prouvée(s) mais non écrite(s) sont "
            "proposées : appariement de fiabilité moyenne, ou arbitrage indécidable entre "
            "deux sources crédibles. Elles sont groupées par champ et par source, avec "
            "leurs citations — c'est une règle à juger, pas des cas à reprendre un par un."
        )
    if rapport.rejets_total:
        rapport.messages.append(
            f"{rapport.rejets_total} valeur(s) écartée(s) avec leur motif. Un taux de "
            "rejet élevé sur un champ signale le plus souvent son aide, qui ne dit pas "
            "assez ce que le champ attend."
        )


def _precompleter_batiment(client, bat_id, contenu, inventaire, lignes_par_id, champs,
                           sens_par_champ, garde, rapport, compteurs):
    donnees, appariements = contenu["donnees"], contenu["appariements"]
    ligne = lignes_par_id.get(bat_id, {})

    # Première porte, et la moins chère de toutes : elle n'appelle rien. Aucune
    # valeur ne peut être écrite depuis un appariement qui n'est pas de
    # fiabilité haute ; un bâtiment dont aucune source ne l'atteint coûterait
    # donc une cohérence de typologie, une sélection et N paquets pour un
    # résultat vide par construction. Le filtre existait, mais après la dépense.
    if not any(a.ecrivable for a in appariements.values()):
        compteurs["sans_source_ecrivable"] += 1
        return

    # Porte de cohérence : si la typologie du parc contredit les sources,
    # l'appariement est probablement faux et rien ne doit en être tiré.
    typologie = None
    if inventaire["colonne_typologie"]:
        typologie = ligne.get(inventaire["colonne_typologie"])
    verdict, _ = judging.verifier_typologie(
        client, typologie, reference.indices_typologie(donnees),
    )
    if verdict["coherence"] == judging.INCOHERENTE:
        compteurs["typologie_fermee"] += 1
        rapport.appariements.setdefault("typologie_incoherente", []).append(
            {"bat_id": bat_id, "motif": verdict.get("motif")}
        )
        return

    # Une seule voie : l'interprétation. Il n'y a pas de projection sûre —
    # ni la maille ni la définition d'un champ ne le permettent, cf. le
    # docstring de `reference`.
    #
    # Les sections, et non la fiche assemblée : c'est la section qui borne la
    # preuve d'une valeur, parce que la source déclarée décide de la maille.
    sections = reference.sections(donnees, appariements)
    if not sections:
        return

    resultat = prefill.precompleter(client, sections, champs)

    # Les valeurs que la chaîne de vérification n'a pas pu prouver remontent
    # avec leur motif — citation introuvable, valeur déduite, liste fermée non
    # respectée. Elles étaient jusqu'ici journalisées et perdues.
    for rejet in resultat["rejected"]:
        rapport.rejeter({
            "bat_id": bat_id,
            "champ": rejet.get("name"),
            "valeur": rejet.get("value"),
            "source": None,
            "fiabilite": None,
            "maille": None,
            "libelle_source": None,
            "citation": None,
            "motif": rejet.get("reason"),
        })

    valeurs = {}
    provenances = {}

    for champ, candidats in resultat["candidats"].items():
        for candidat in candidats:
            candidat["appariement"] = _appariement_du_candidat(candidat["source"], appariements)
        retenu, voie = _trancher(client, bat_id, champ, sens_par_champ.get(champ),
                                 candidats, compteurs, rapport)
        if retenu is None:
            continue
        valeurs[champ] = retenu["valeur"]
        appariement = retenu.get("appariement")
        provenances[champ] = prov.entree(
            prov.ORIGINE_ENRICHISSEMENT, source=retenu["source"], voie=voie,
            appariement=appariement.as_dict() if appariement is not None else None,
            libelle_source=retenu.get("libelle_source"),
            citation=retenu.get("citation"),
        )

    if valeurs:
        garde.ecrire_lot(bat_id, valeurs, provenances, ligne_actuelle=ligne)


def _appariement_du_candidat(source_declaree, appariements):
    """Appariement de la source qu'un candidat déclare. `None` si inconnue.

    `prefill` rend désormais le nom **canonique** de la section, donc la
    recherche aboutit toujours dans le cas normal : les sections et les
    appariements sont construits côte à côte par la phase C, sur les mêmes
    clés. Cette fonction reste le filet — et un `None` n'est plus une perte de
    maille tolérée, c'est un refus d'écrire (cf. `_trancher`).
    """
    if not source_declaree:
        return None
    if source_declaree in appariements:
        return appariements[source_declaree]
    cible = simplify(source_declaree)
    for cle, appariement in appariements.items():
        if simplify(cle) == cible:
            return appariement
    return None


def _proposition(bat_id, champ, candidat, motif):
    """Entrée de proposition : tout ce qu'il faut pour juger sans rouvrir la source."""
    appariement = candidat.get("appariement")
    return {
        "bat_id": bat_id,
        "champ": champ,
        "valeur": candidat.get("valeur"),
        "source": candidat.get("source"),
        "fiabilite": appariement.fiabilite if appariement is not None else None,
        "maille": appariement.maille if appariement is not None else None,
        "libelle_source": candidat.get("libelle_source"),
        "citation": candidat.get("citation"),
        "motif": motif,
    }


def _trancher(client, bat_id, champ, sens, candidats, compteurs, rapport):
    """Retient un candidat, ou aucun. Rend `(candidat retenu, voie)`.

    Un seul candidat écrivable : il est retenu — il a déjà traversé la chaîne
    de vérification (citation présente dans la section de sa source, valeur
    lue dans sa citation, liste fermée, type). Plusieurs candidats d'accord
    entre eux : on retient celui de la **maille la plus fine**, sans appeler
    le modèle, parce que c'est le seul critère objectif disponible. Plusieurs
    en désaccord : arbitrage.

    **Un candidat sans appariement n'est pas écrivable.** Il l'était, et
    c'était un fail-open : un appariement absent, c'est l'absence de maille et
    de fiabilité, donc l'absence de ce qui autorise l'écriture. La porte
    d'écriture traite déjà une provenance inconnue comme une saisie humaine,
    pour la même raison ; les deux doivent se refuser de la même façon.
    """
    sans_appariement = [c for c in candidats if c["appariement"] is None]
    if sans_appariement:
        compteurs["candidats_sans_appariement"] += len(sans_appariement)
        logger.warning(
            "prefill : %s candidat(s) sans appariement pour « %s » — sources déclarées %s",
            len(sans_appariement), champ,
            sorted({str(c.get("source")) for c in sans_appariement}),
        )
        for candidat in sans_appariement:
            rapport.rejeter(_proposition(
                bat_id, champ, candidat,
                "source déclarée non reconnue : ni maille ni fiabilité, donc non attribuable",
            ))

    apparies = [c for c in candidats if c["appariement"] is not None]
    ecrivables = [c for c in apparies if c["appariement"].ecrivable]

    # Prouvé mais non écrit : c'est une **proposition**, pas une absence. La
    # jeter faisait lire un parcours « quarante valeurs trouvées, toutes
    # écartées » comme un parcours qui n'avait rien trouvé.
    for candidat in apparies:
        if candidat in ecrivables:
            continue
        appariement = candidat["appariement"]
        if appariement.proposable:
            compteurs["propositions"] += 1
            rapport.proposer(_proposition(
                bat_id, champ, candidat,
                "appariement de fiabilité moyenne : proposé, non écrit",
            ))
        else:
            rapport.rejeter(_proposition(
                bat_id, champ, candidat,
                appariement.motif or f"appariement de fiabilité {appariement.fiabilite}",
            ))

    if not ecrivables:
        return None, None

    if len(ecrivables) == 1:
        compteurs["sans_desaccord"] += 1
        return ecrivables[0], prov.VOIE_INTERPRETATION

    premiere = ecrivables[0]["valeur"]
    if all(valeurs_concordent(premiere, c["valeur"]) for c in ecrivables[1:]):
        # Des sources d'accord ne font pas une certitude de maille : on garde
        # la plus fine, et on le compte à part pour pouvoir le mesurer.
        compteurs["concordances_a_mailles_differentes"] += 1
        return judging.candidat_le_plus_fin(ecrivables), prov.VOIE_INTERPRETATION

    resultat, _ = judging.arbitrer(client, champ, sens, ecrivables)
    compteurs["arbitrages"] += 1
    if resultat["decision"] == judging.INDECIDABLE:
        compteurs["indecidables"] += 1
        # Les deux valeurs sont crédibles à leur maille : on les propose côte à
        # côte avec le motif du modèle, ce qui est le bon résultat — et non
        # une absence de données.
        motif = f"arbitrage indécidable : {resultat.get('motif') or 'non tranché'}"
        for candidat in ecrivables:
            compteurs["propositions"] += 1
            rapport.proposer(_proposition(bat_id, champ, candidat, motif))
        return None, None

    retenu = next(c for c in ecrivables if c["source"] == resultat["decision"])
    return retenu, prov.VOIE_ARBITRAGE


def _avancer(progression, texte):
    if isinstance(progression, dict):
        progression["value"] = progression.get("value", 0) + 1
        progression["text"] = texte
