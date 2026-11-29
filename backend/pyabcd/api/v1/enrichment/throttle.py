"""
Cadencement des appels aux référentiels publics.

**Le défaut que ce module corrige.** `sources._get_json` faisait une seule
tentative, sans espacer les appels ni lire `Retry-After`. Sur un parc de 492
bâtiments, la boucle appelait la BDNB aussi vite que le réseau le permettait :
**237 appels refusés en 429** sur un seul parcours. Et comme un refus ressort
en appariement `ecarte`, le rapport comptait 307 bâtiments « écartés » dont les
trois quarts n'avaient jamais été évalués. Un quota dépassé se lisait comme une
absence de donnée.

**Pourquoi s'adapter plutôt que régler une fois pour toutes.** Un quota publié
est une documentation : il change, il diffère d'un hôte à l'autre, et surtout
il est souvent **partagé** — la BDNB répond derrière une passerelle d'API, donc
notre marge dépend de ce que les autres usagers consomment à cet instant. Une
cadence fixe est soit trop lente pendant des heures, soit trop rapide la
minute où le voisin travaille. Le 429 est la seule information de terrain ;
ce module s'en sert :

* chaque hôte a une **cadence nominale** prudente, réglable, qui n'est jamais
  dépassée ;
* un refus **écarte les appels** (intervalle doublé, plafonné) ;
* une série de succès **ramène progressivement** vers le nominal, jamais
  au-delà.

On ne va donc jamais plus vite que ce qu'on a déclaré sûr, et on ralentit de
soi-même avant d'être repoussé. C'est ce qui évite les pénalités longues :
rester juste en dessous coûte moins cher que franchir la limite et attendre.

**Le verrou est tenu pendant l'attente, et c'est voulu.** Le quota porte sur
une **adresse IP**, pas sur un parcours : deux enrichissements simultanés
partagent la même marge. Le régulateur est donc un objet de processus, et
sérialiser le *départ* des appels vers un même hôte est précisément son rôle.
La requête elle-même part hors verrou : on espace les départs, on ne
sérialise pas les transferts.

**Le disjoncteur.** Si un hôte refuse sans discontinuer malgré les reprises, le
poursuivre coûte des heures pour rien. Passé un seuil de refus **consécutifs**,
l'hôte est déclaré injoignable et les appels suivants échouent aussitôt, sauf
un appel de sondage de temps en temps. Un parcours se termine alors en disant
« la BDNB était injoignable » au lieu de ramper pendant deux heures.

**Reprises : lesquelles, et pourquoi pas toutes.** On reprend un 429 (quota),
un 503/504 (service saturé) et les erreurs réseau : ce sont des états
transitoires, et le même appel peut aboutir dix secondes plus tard. On ne
reprend pas un 400 ni un 404 : ils sont déterministes, et insister trois fois
ne fait que consommer du quota. L'ancien docstring refusait toute reprise au
motif qu'« une API qui renvoie 500 trois fois donnerait un contenu partiel
qu'on prendrait pour complet » — le raisonnement confondait deux choses : une
reprise épuisée rend une **erreur**, et c'est l'abandon silencieux, pas la
reprise, qui fabrique du contenu partiel.
"""

import random
import threading
import time
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import logging

import requests
from django.conf import settings

logger = logging.getLogger("pyabcd.enrichment")

ERREUR_RESEAU = "RESEAU"
ERREUR_DELAI = "DELAI_DEPASSE"
ERREUR_SERVICE = "SERVICE"
ERREUR_ILLISIBLE = "REPONSE_ILLISIBLE"
#: L'hôte a été déclaré injoignable par le disjoncteur : l'appel n'a pas eu
#: lieu. À ne pas confondre avec un appel qui a abouti sans rien trouver.
ERREUR_INJOIGNABLE = "HOTE_INJOIGNABLE"

TIMEOUT = 20

#: Cadences nominales, en requêtes par seconde et par hôte.
#:
#: Ces valeurs sont **prudentes et non mesurées** : la BDNB répond derrière une
#: passerelle qui n'expose pas sa politique, et la documentation du géocodeur
#: est rendue côté navigateur. Elles sont donc un point de départ que le
#: régulateur corrige vers le bas, et un réglage que l'exploitant peut relever
#: s'il constate de la marge (`ENRICHMENT_CADENCES`).
#:
#: La BDNB est la plus basse parce que c'est la seule qui nous ait réellement
#: repoussés, et massivement.
CADENCES_PAR_DEFAUT = {
    "data.geopf.fr": 10.0,
    "api-adresse.data.gouv.fr": 10.0,
    "rnb-api.beta.gouv.fr": 5.0,
    "data.ademe.fr": 5.0,
    "api.bdnb.io": 2.0,
}

#: Hôte inconnu : on suppose le pire plutôt que le mieux.
CADENCE_INCONNUE = 2.0

#: Statuts transitoires, repris. 500 et 502 y figurent : sur ces services, ils
#: traduisent presque toujours une surcharge passagère.
STATUTS_REPRIS = frozenset({429, 500, 502, 503, 504})

#: Facteur d'écartement à chaque refus, et plafond d'intervalle.
FACTEUR_RALENTISSEMENT = 2.0
INTERVALLE_MAX = 30.0
#: Retour vers le nominal : il faut cette série de succès pour détendre d'un
#: cran, et la détente est multiplicative. Remonter lentement évite de
#: retomber aussitôt dans le refus qu'on vient de quitter.
SUCCES_AVANT_DETENTE = 5
FACTEUR_DETENTE = 0.7

#: Un `Retry-After` de dix minutes ne se respecte pas dans une requête HTTP :
#: au-delà, on s'arrête et on le dit.
RETRY_AFTER_MAX = 120


def _cadence_configuree(hote):
    cadences = dict(CADENCES_PAR_DEFAUT)
    cadences.update(getattr(settings, "ENRICHMENT_CADENCES", None) or {})
    return cadences.get(hote, CADENCE_INCONNUE)


def _retry_after(reponse):
    """Secondes à attendre d'après l'en-tête, ou `None`.

    L'en-tête admet deux formes : un nombre de secondes ou une date HTTP. Les
    deux sont lues — un service qui répond par une date et qu'on ignorerait
    nous ferait repartir trop tôt, donc reprendre un refus par un refus.
    """
    brut = (reponse.headers or {}).get("Retry-After")
    if not brut:
        return None
    brut = str(brut).strip()
    try:
        return max(0.0, float(brut))
    except ValueError:
        pass
    try:
        cible = parsedate_to_datetime(brut)
    except (TypeError, ValueError):
        return None
    if cible is None:
        return None
    try:
        import datetime

        maintenant = datetime.datetime.now(cible.tzinfo or datetime.timezone.utc)
        return max(0.0, (cible - maintenant).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return None


class Regulateur:
    """Cadence les départs d'appel vers **un** hôte, pour tout le processus."""

    def __init__(self, hote, cadence=None, *, dormir=None, horloge=None):
        self.hote = hote
        cadence = cadence if cadence is not None else _cadence_configuree(hote)
        self.intervalle_nominal = 1.0 / cadence if cadence > 0 else INTERVALLE_MAX
        self.intervalle = self.intervalle_nominal
        self._dernier = None
        self._succes = 0
        self._verrou = threading.Lock()
        self._dormir = dormir or time.sleep
        self._horloge = horloge or time.monotonic

    def reserver(self):
        """Attend son tour, réserve l'instant d'appel, rend l'attente subie.

        Le verrou couvre l'attente : c'est lui qui espace deux départs, y
        compris entre deux parcours simultanés.
        """
        with self._verrou:
            maintenant = self._horloge()
            if self._dernier is None:
                self._dernier = maintenant
                return 0.0
            attente = max(0.0, self._dernier + self.intervalle - maintenant)
            if attente > 0:
                self._dormir(attente)
            self._dernier = self._horloge()
            return attente

    def ralentir(self):
        """Écarte les appels après un refus. Rend le nouvel intervalle."""
        with self._verrou:
            self._succes = 0
            self.intervalle = min(
                INTERVALLE_MAX, max(self.intervalle, self.intervalle_nominal) * FACTEUR_RALENTISSEMENT
            )
            return self.intervalle

    def detendre(self):
        """Ramène vers le nominal après une série de succès. Jamais au-delà."""
        with self._verrou:
            if self.intervalle <= self.intervalle_nominal:
                return self.intervalle
            self._succes += 1
            if self._succes >= SUCCES_AVANT_DETENTE:
                self._succes = 0
                self.intervalle = max(
                    self.intervalle_nominal, self.intervalle * FACTEUR_DETENTE
                )
            return self.intervalle


class Compteurs:
    """Ce qu'un parcours a subi. Un objet par parcours, pour son rapport."""

    def __init__(self):
        self.appels = 0
        self.attente_totale = 0.0
        self.refus = {}
        self.reprises_reussies = 0
        self.consecutifs = {}
        self.injoignables = {}

    def as_dict(self):
        return {
            "appels": self.appels,
            "attente_s": round(self.attente_totale, 1),
            "refus": dict(self.refus),
            "reprises_reussies": self.reprises_reussies,
            "hotes_injoignables": sorted(self.injoignables),
        }


class Cadenceur:
    """Porte d'appel unique vers les référentiels publics.

    Les régulateurs sont partagés par le processus — le quota est par adresse
    IP. Les compteurs, eux, appartiennent au parcours : ce sont eux qui
    nourrissent son rapport.
    """

    #: Régulateurs par hôte, partagés par tout le processus.
    _regulateurs = {}
    _verrou_registre = threading.Lock()

    def __init__(self, *, dormir=None, horloge=None, compteurs=None):
        self.compteurs = compteurs or Compteurs()
        self._dormir = dormir or time.sleep
        self._horloge = horloge or time.monotonic
        #: Régulateurs propres à cette instance quand une horloge est injectée :
        #: un test ne doit pas hériter de l'état laissé par un autre.
        self._prives = {} if (dormir or horloge) else None

    def _regulateur(self, hote):
        if self._prives is not None:
            if hote not in self._prives:
                self._prives[hote] = Regulateur(
                    hote, dormir=self._dormir, horloge=self._horloge
                )
            return self._prives[hote]
        with self._verrou_registre:
            if hote not in self._regulateurs:
                self._regulateurs[hote] = Regulateur(hote)
            return self._regulateurs[hote]

    # -- disjoncteur ---------------------------------------------------------

    @property
    def _seuil_refus(self):
        return int(getattr(settings, "ENRICHMENT_REFUS_CONSECUTIFS_MAX", 20) or 20)

    def _est_injoignable(self, hote):
        """Vrai si l'hôte est ouvert au disjoncteur et pas encore à sonder."""
        ouvert_depuis = self.compteurs.injoignables.get(hote)
        if ouvert_depuis is None:
            return False
        delai = float(getattr(settings, "ENRICHMENT_SONDAGE_S", 60) or 60)
        if self._horloge() - ouvert_depuis >= delai:
            # Un sondage est autorisé : on referme la fenêtre pour ne pas en
            # lancer deux, sans effacer le fait que l'hôte a été coupé.
            self.compteurs.injoignables[hote] = self._horloge()
            return False
        return True

    def _noter_quota(self, hote, code):
        """Compte une **tentative** repoussée : c'est la marge consommée.

        Mesuré par tentative et non par appel, parce que c'est bien chaque
        tentative qui a touché le quota. Ce compteur sert à régler les cadences,
        pas à déclencher le disjoncteur.
        """
        self.compteurs.refus[f"{hote}:{code}"] = (
            self.compteurs.refus.get(f"{hote}:{code}", 0) + 1
        )

    def _noter_echec(self, hote):
        """Compte un **appel** perdu malgré ses reprises, et coupe au besoin.

        Le seuil porte sur les appels et non sur les tentatives : avec trois
        tentatives par appel, compter les tentatives ferait atteindre un seuil
        de 20 au septième bâtiment, et une mauvaise minute de la BDNB suffirait
        à écarter la source pour tout le reste du parc. « Vingt appels de suite
        perdus » dit ce qu'on veut dire ; « vingt tentatives » non.
        """
        serie = self.compteurs.consecutifs.get(hote, 0) + 1
        self.compteurs.consecutifs[hote] = serie
        if serie >= self._seuil_refus and hote not in self.compteurs.injoignables:
            self.compteurs.injoignables[hote] = self._horloge()
            logger.warning(
                "enrichissement : %s déclaré injoignable après %s appels consécutifs "
                "perdus ; les appels suivants échouent aussitôt, un sondage sera tenté",
                hote,
                serie,
            )

    def _noter_succes(self, hote):
        self.compteurs.consecutifs[hote] = 0
        self.compteurs.injoignables.pop(hote, None)

    # -- appel --------------------------------------------------------------

    def get_json(self, url, params=None):
        """Appelle une API et rend `(payload, erreur)`.

        `erreur is None` signifie **l'appel a abouti**, y compris s'il n'a
        rien trouvé. Toute autre valeur est un code : c'est cette distinction
        que tout l'enrichissement repose dessus.
        """
        hote = urlsplit(url).netloc
        tentatives = max(1, int(getattr(settings, "ENRICHMENT_TENTATIVES", 3) or 3))

        if self._est_injoignable(hote):
            return None, ERREUR_INJOIGNABLE

        regulateur = self._regulateur(hote)
        erreur = ERREUR_RESEAU

        for essai in range(1, tentatives + 1):
            self.compteurs.attente_totale += regulateur.reserver()
            self.compteurs.appels += 1

            pause = None
            try:
                reponse = requests.get(url, params=params, timeout=TIMEOUT)
            except requests.Timeout:
                erreur = ERREUR_DELAI
                logger.warning("enrichissement : %s n'a pas répondu en %ss", url, TIMEOUT)
            except requests.RequestException as exc:
                erreur = ERREUR_RESEAU
                logger.warning("enrichissement : %s injoignable (%s)", url, exc)
            else:
                if reponse.status_code == 200:
                    regulateur.detendre()
                    self._noter_succes(hote)
                    if essai > 1:
                        self.compteurs.reprises_reussies += 1
                    try:
                        return reponse.json(), None
                    except ValueError:
                        return None, ERREUR_ILLISIBLE

                code = reponse.status_code
                erreur = f"{ERREUR_SERVICE}_{code}"

                if code not in STATUTS_REPRIS:
                    # Déterministe : reprendre ne ferait que consommer du quota.
                    logger.warning("enrichissement : %s a répondu %s", url, code)
                    return None, erreur

                self._noter_quota(hote, code)
                nouvel_intervalle = regulateur.ralentir()
                indique = _retry_after(reponse)
                if indique is not None and indique > RETRY_AFTER_MAX:
                    logger.warning(
                        "enrichissement : %s demande d'attendre %.0f s, au-delà du "
                        "plafond de %s s — on abandonne cet appel",
                        hote, indique, RETRY_AFTER_MAX,
                    )
                    self._noter_echec(hote)
                    return None, erreur
                pause = indique if indique is not None else nouvel_intervalle

            if essai == tentatives:
                self._noter_echec(hote)
                return None, erreur

            if pause is None:
                pause = regulateur.intervalle * (FACTEUR_RALENTISSEMENT ** (essai - 1))
            # Le bruit évite que 492 bâtiments ne repartent tous ensemble sur
            # un quota partagé : des reprises synchronisées se refusent entre
            # elles.
            self._dormir(min(RETRY_AFTER_MAX, pause) * (1.0 + random.random() * 0.25))

        return None, erreur


#: Cadenceur de secours pour les appels hors parcours. Un parcours construit le
#: sien, afin que ses compteurs n'accumulent que ce qu'il a lui-même subi.
def cadenceur_par_defaut():
    return Cadenceur()
