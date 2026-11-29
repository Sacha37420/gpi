"""
Lecture d'URL pour les agents : la seule porte par laquelle le modèle désigne une
adresse sur le réseau.

**Pourquoi c'est du code de sécurité.** L'URL vient du modèle, et le modèle lit des
pages écrites par n'importe qui : l'une d'elles peut lui demander d'aller lire
`http://169.254.169.254/` ou la console d'un service interne. Le serveur est derrière
le pare-feu : sans garde, il relaierait ces lectures (falsification de requête côté
serveur). Contrat : `08-agents-lateraux.md`, § 6.

**Défense en trois temps**, parce qu'aucun ne suffit seul :

1. *Avant la requête*, l'URL est analysée puis **reconstruite** : ce qui part sur le
   réseau est ce qui a été vérifié, et non une chaîne qu'un autre analyseur pourrait
   comprendre autrement. L'hôte est résolu, et **toutes** ses adresses doivent être
   publiques : une seule adresse interne dans un tourniquet DNS suffirait.
2. *À chaque redirection*, tout recommence : une page publique peut rediriger vers le
   réseau interne.
3. *Après la connexion*, l'adresse réellement jointe est relue, avant le corps. C'est
   la parade au changement de réponse DNS entre notre résolution et celle de
   `requests`. **Si elle ne peut pas être relue, la lecture est refusée** : une
   vérification impossible n'est pas une vérification réussie.

**Limite connue.** Le troisième temps intervient une fois la requête émise : lors d'un
changement de réponse DNS réussi, un `GET` sans cookie ni jeton a pu atteindre une
adresse interne, mais rien de sa réponse n'est lu ni rendu. Fermer ce dernier écart
demanderait de se connecter à l'adresse vérifiée, donc une couche de transport propre.
"""

import codecs
import ipaddress
import json
import logging
import re
import socket
import threading
import time
from dataclasses import dataclass
from html.parser import HTMLParser
from http.cookiejar import DefaultCookiePolicy
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import requests
from django.conf import settings
from urllib3.exceptions import ReadTimeoutError

from ..enrichment.throttle import ERREUR_DELAI, ERREUR_ILLISIBLE, ERREUR_RESEAU, ERREUR_SERVICE

logger = logging.getLogger("pyabcd.agents")

PORT_PAR_SCHEMA = {"http": 80, "https": 443}
PORTS_AUTORISES = (80, 443)
MAX_REDIRECTIONS = 4
LONGUEUR_URL_MAX = 2048

#: Délais de connexion et de lecture, passés à `requests`.
DELAIS = (5, 20)
#: `DELAIS` borne chaque lecture réseau, pas leur somme : un serveur qui livre un octet
#: toutes les quinze secondes tiendrait un worker pendant des heures.
DUREE_MAX_LECTURE_S = 45

MAX_OCTETS = 2 * 1024 * 1024
#: Le corps d'une erreur ne sert qu'à en donner le motif.
MAX_OCTETS_ERREUR = 64 * 1024
TAILLE_BLOC = 16 * 1024

MAX_CARACTERES = 6000
MAX_LIENS = 100
LONGUEUR_LIBELLE = 120
LONGUEUR_LIEN = 500
LONGUEUR_DETAIL = 300

STATUTS_REDIRECTION = frozenset({301, 302, 303, 307, 308})

#: Aucune mention de l'application ni d'un utilisateur : ces en-têtes finissent dans les
#: journaux de tiers. `identity` évite qu'un petit corps compressé ne se déploie en mémoire.
ENTETES = {
    "User-Agent": "Mozilla/5.0 (compatible; pyabcd-agent/1.0)",
    "Accept": (
        "text/html,application/xhtml+xml,application/json,application/geo+json,"
        "application/xml;q=0.9,text/*;q=0.8,*/*;q=0.1"
    ),
    "Accept-Language": "fr,en;q=0.5",
    "Accept-Encoding": "identity",
}

TYPES_HTML = frozenset({"text/html", "application/xhtml+xml"})
_TYPES_LISIBLES = frozenset({"application/json", "application/xml", "application/csv"})


# ── Erreurs ──────────────────────────────────────────────────────────────────


class ErreurWeb(Exception):
    """Lecture impossible. `code` part tel quel au modèle, le message l'explique."""

    code = "WEB"

    def __init__(self, message="", *, code=None):
        super().__init__(message)
        if code:
            self.code = code


class AccesCoupe(ErreurWeb):
    """`AGENT_WEB_ENABLED` est faux."""

    code = "WEB_DESACTIVE"


class UrlRefusee(ErreurWeb):
    """La politique interdit cette destination. Insister ne changera rien."""

    code = "URL_REFUSEE"


class ErreurReseau(ErreurWeb):
    code = ERREUR_RESEAU


class DelaiDepasse(ErreurWeb):
    code = ERREUR_DELAI


class TypeIllisible(ErreurWeb):
    code = "TYPE_ILLISIBLE"


class TropVolumineux(ErreurWeb):
    code = "TROP_VOLUMINEUX"


class ReponseIllisible(ErreurWeb):
    """Le corps n'a pas la forme annoncée, par exemple un JSON invalide."""

    code = ERREUR_ILLISIBLE


class ErreurService(ErreurWeb):
    """Le service a répondu, par une erreur : ce n'est pas une absence de données."""

    def __init__(self, statut, detail=""):
        super().__init__(detail or f"le service a répondu {statut}", code=f"{ERREUR_SERVICE}_{statut}")
        self.statut = statut


def acces_autorise():
    """`AGENT_WEB_ENABLED`, lu à chaque appel pour rester surchargeable."""
    return bool(getattr(settings, "AGENT_WEB_ENABLED", True))


# ── Adresses ─────────────────────────────────────────────────────────────────


def _reseaux(*cidrs):
    return tuple(ipaddress.ip_network(cidr) for cidr in cidrs)


#: Liste explicite plutôt que `is_private` seul : le sens de ces propriétés a changé
#: d'une version de Python à l'autre, et `is_global` tient `224.0.0.1` pour global.
_INTERDITS_V4 = _reseaux(
    "0.0.0.0/8",
    "10.0.0.0/8",
    "100.64.0.0/10",       # partage opérateur ; métadonnées de certains clouds
    "127.0.0.0/8",
    "169.254.0.0/16",      # lien local, dont 169.254.169.254
    "172.16.0.0/12",
    "192.0.0.0/24",        # usages IETF ; métadonnées de certains clouds
    "192.0.2.0/24",
    "192.31.196.0/24",
    "192.52.193.0/24",
    "192.88.99.0/24",
    "192.168.0.0/16",
    "192.175.48.0/24",
    "198.18.0.0/15",
    "198.51.100.0/24",
    "203.0.113.0/24",
    "224.0.0.0/4",         # multicast
    "240.0.0.0/4",         # réservé, diffusion comprise
    "168.63.129.16/32",    # service interne d'Azure, sous une adresse d'allure publique
)

#: En IPv6 on raisonne à l'inverse : seul l'unicast global peut convenir.
_UNICAST_GLOBAL_V6 = ipaddress.ip_network("2000::/3")
_INTERDITS_V6 = _reseaux("2001::/23", "2001:db8::/32", "2002::/16", "3fff::/20")
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _ip_publique(ip):
    if ip.version == 4:
        return ip.is_global and not any(ip in reseau for reseau in _INTERDITS_V4)
    # Une adresse IPv6 peut porter une IPv4 : c'est cette dernière qui sera jointe.
    embarquee = ip.ipv4_mapped
    if embarquee is None and ip in _NAT64:
        embarquee = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
    if embarquee is not None:
        return _ip_publique(embarquee)
    return ip in _UNICAST_GLOBAL_V6 and not any(ip in reseau for reseau in _INTERDITS_V6)


def adresse_publique(adresse):
    """L'adresse IP est-elle joignable sans risque ? Illisible : non."""
    try:
        ip = ipaddress.ip_address(str(adresse).split("%", 1)[0])
    except ValueError:
        return False
    return _ip_publique(ip)


def resoudre_hote(hote, port):
    """Toutes les adresses de l'hôte. Remplaçable dans les tests."""
    infos = socket.getaddrinfo(hote, port, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


# ── Politique d'URL ──────────────────────────────────────────────────────────


#: Caractères que les analyseurs d'URL ne traitent pas tous de la même façon. `urlsplit`
#: retire tabulations et sauts de ligne en silence : on refuse avant qu'il ne le fasse.
_CARACTERES_INTERDITS = re.compile(r"[\x00-\x1f\x7f\\]")
_HOTE_VALIDE = re.compile(r"^[a-z0-9_](?:[a-z0-9._-]*[a-z0-9_])?$")
#: Même règle que les navigateurs : un hôte dont la dernière étiquette est un nombre est
#: une adresse IP. `0x7f.1`, `127.1`, `2130706433` ou `0177.0.0.1` y tombent tous, et
#: aucun domaine public ne se termine ainsi.
_ETIQUETTE_NUMERIQUE = re.compile(r"^(?:[0-9]+|0x[0-9a-f]*)$")
_SUFFIXES_INTERNES = (
    ".localhost", ".local", ".localdomain", ".internal", ".intranet", ".intra",
    ".lan", ".home", ".corp", ".home.arpa", ".svc",
)


@dataclass(frozen=True)
class Cible:
    """Une URL acceptée. `url` est la forme reconstruite, celle qui sera demandée."""

    url: str
    hote: str
    port: int
    adresses: tuple


def _normaliser_hote(brut):
    hote = brut.strip().lower()
    if not hote.isascii():
        # Les chiffres pleine chasse et le point idéographique reviennent à des caractères
        # ordinaires ici : `１２７。０。０。１` doit être jugé sous sa forme réelle.
        try:
            hote = hote.encode("idna").decode("ascii").lower()
        except UnicodeError as exc:
            raise UrlRefusee("nom d'hôte invalide") from exc
    return hote[:-1] if hote.endswith(".") else hote


def _adresses_de(hote, port, resolveur):
    try:
        ip = ipaddress.ip_address(hote.split("%", 1)[0])
    except ValueError:
        ip = None
    if ip is not None:
        if not _ip_publique(ip):
            raise UrlRefusee("adresse IP non publique")
        return [str(ip)]

    if ":" in hote or not _HOTE_VALIDE.match(hote):
        raise UrlRefusee("nom d'hôte invalide")
    etiquettes = hote.split(".")
    if _ETIQUETTE_NUMERIQUE.match(etiquettes[-1]):
        raise UrlRefusee("adresse IP sous une forme non canonique")
    # Un nom sans point désigne un service voisin (`postgres`, `redis`), jamais un site.
    if len(etiquettes) < 2 or hote == "localhost" or hote.endswith(_SUFFIXES_INTERNES):
        raise UrlRefusee("nom d'hôte interne")

    resoudre = resolveur or resoudre_hote
    try:
        adresses = list(resoudre(hote, port))
    except UnicodeError as exc:
        raise UrlRefusee("nom d'hôte invalide") from exc
    except OSError as exc:
        raise ErreurReseau(f"résolution impossible de {hote}") from exc
    if not adresses:
        raise ErreurReseau(f"aucune adresse pour {hote}")
    if not all(adresse_publique(adresse) for adresse in adresses):
        logger.warning("agent web : %s se résout vers une adresse non publique", hote)
        raise UrlRefusee("l'hôte se résout vers une adresse non publique")
    return adresses


def verifier_url(url, *, resolveur=None):
    """Applique la politique. Rend une `Cible`, ou lève `UrlRefusee`/`ErreurReseau`."""
    if not isinstance(url, str) or not url.strip():
        raise UrlRefusee("URL vide")
    url = url.strip()
    if len(url) > LONGUEUR_URL_MAX:
        raise UrlRefusee("URL trop longue")
    if _CARACTERES_INTERDITS.search(url):
        raise UrlRefusee("caractères interdits dans l'URL")

    try:
        parties = urlsplit(url)
        port = parties.port
        hote_brut = parties.hostname
    except ValueError as exc:
        raise UrlRefusee("URL illisible") from exc

    schema = parties.scheme.lower()
    if schema not in PORT_PAR_SCHEMA:
        raise UrlRefusee("seuls http et https sont admis")
    if "@" in parties.netloc:
        raise UrlRefusee("identifiants interdits dans l'URL")
    if not hote_brut:
        raise UrlRefusee("hôte manquant")
    defaut = PORT_PAR_SCHEMA[schema]
    if port is None:
        port = defaut
    elif port not in PORTS_AUTORISES:
        raise UrlRefusee("seuls les ports 80 et 443 sont admis")

    hote = _normaliser_hote(hote_brut)
    adresses = _adresses_de(hote, port, resolveur)

    netloc = f"[{hote}]" if ":" in hote else hote
    if port != defaut:
        netloc = f"{netloc}:{port}"
    # Sans fragment : il ne part jamais sur le réseau et n'a rien à faire dans la suite.
    reconstruite = urlunsplit((schema, netloc, parties.path or "/", parties.query, ""))
    return Cible(url=reconstruite, hote=hote, port=port, adresses=tuple(adresses))


def avec_parametres(url, parametres):
    """Ajoute des paramètres **encodés** à une URL, en remplaçant ceux de même nom.

    La comparaison ignore la casse : `SERVICE=WFS` dans l'URL et `service=WFS` ajouté
    se liraient sinon comme deux paramètres contradictoires.
    """
    if not parametres:
        return url
    try:
        parties = urlsplit(url)
    except ValueError:
        return url  # `verifier_url` la refusera, avec son motif.
    noms = {str(nom).lower() for nom in parametres}
    conserves = [
        (nom, valeur) for nom, valeur in parse_qsl(parties.query, keep_blank_values=True)
        if nom.lower() not in noms
    ]
    ajoutes = [(nom, str(valeur)) for nom, valeur in parametres.items() if valeur is not None]
    return urlunsplit(parties._replace(query=urlencode(conserves + ajoutes)))


# ── Transport ────────────────────────────────────────────────────────────────


def _nouvelle_session():
    """Session sans mémoire ni environnement.

    `trust_env` à faux écarte les proxys, dont l'adresse fausserait le contrôle de la
    connexion, et `.netrc`, qui ajouterait des identifiants à notre insu. La politique
    de cookies empêche un `Set-Cookie` de revenir au saut suivant d'une redirection.
    """
    session = requests.Session()
    session.trust_env = False
    session.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))
    return session


def _prise_de(reponse):
    """La socket de la réponse, ou `None`.

    Deux chemins, parce que `http.client` détache la socket de la connexion dès qu'une
    réponse annonce sa fermeture : elle n'est plus alors accessible que par son flux.
    """
    brut = getattr(reponse, "raw", None)
    if brut is None:
        return None
    connexion = getattr(brut, "connection", None) or getattr(brut, "_connection", None)
    prise = getattr(connexion, "sock", None)
    if prise is not None:
        return prise
    for reponse_http in (getattr(brut, "_fp", None), getattr(brut, "_original_response", None)):
        flux = getattr(getattr(reponse_http, "fp", None), "raw", None)
        prise = getattr(flux, "_sock", None)
        if prise is not None:
            return prise
    return None


def adresse_connectee(reponse):
    """L'adresse réellement jointe par cette réponse, ou `None` si illisible."""
    prise = _prise_de(reponse)
    if prise is None:
        return None
    try:
        pair = prise.getpeername()
    except (OSError, ValueError, AttributeError):
        return None
    return pair[0] if pair else None


def _verifier_connexion(reponse, cible):
    adresse = adresse_connectee(reponse)
    if adresse is None:
        # Refus assumé : si une évolution de `requests` masquait la socket, les lectures
        # échoueraient toutes, visiblement, au lieu de perdre le contrôle sans bruit.
        logger.warning("agent web : adresse connectée illisible pour %s", cible.hote)
        raise UrlRefusee(
            "l'adresse réellement connectée n'a pas pu être vérifiée",
            code="ADRESSE_NON_VERIFIABLE",
        )
    if not adresse_publique(adresse):
        logger.warning("agent web : %s connecté à une adresse non publique", cible.hote)
        raise UrlRefusee("connexion établie vers une adresse non publique")


def _requeter(session, cible):
    try:
        return session.request(
            "GET", cible.url,
            headers=dict(ENTETES), timeout=DELAIS, stream=True, allow_redirects=False,
        )
    except requests.Timeout as exc:
        raise DelaiDepasse(f"{cible.hote} n'a pas répondu à temps") from exc
    except OSError as exc:  # `RequestException` en descend.
        # Le texte de l'exception peut citer des adresses internes : il reste ici.
        raise ErreurReseau(f"connexion impossible à {cible.hote}") from exc
    except ValueError as exc:
        raise UrlRefusee("URL rejetée par le client HTTP") from exc


def _type_contenu(reponse):
    brut = str((reponse.headers or {}).get("Content-Type") or "")
    type_, _, reste = brut.partition(";")
    trouve = re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", reste, re.IGNORECASE)
    return type_.strip().lower(), trouve.group(1) if trouve else None


def type_lisible(type_):
    if not type_:
        return False
    if type_.startswith("text/") or type_ in _TYPES_LISIBLES:
        return True
    return type_.startswith("application/") and type_.endswith(("+json", "+xml", "_xml"))


def _longueur_annoncee(reponse):
    try:
        return int((reponse.headers or {}).get("Content-Length"))
    except (TypeError, ValueError):
        return None


def _minuteur(reponse, duree):
    """Coupe la socket à l'échéance, seul moyen d'interrompre une lecture bloquée."""
    prise = _prise_de(reponse)

    def couper():
        try:
            prise.shutdown(socket.SHUT_RDWR)
        except (OSError, ValueError, AttributeError):
            pass

    minuteur = threading.Timer(duree, couper)
    minuteur.daemon = True
    minuteur.start()
    return minuteur


def _lire_octets(reponse, cible, plafond, partiel_admis):
    """Lit au plus `plafond` octets. Rend `(octets, tronque)`."""
    annonce = _longueur_annoncee(reponse)
    if annonce is not None and annonce > plafond and not partiel_admis:
        raise TropVolumineux(f"réponse de {annonce} octets, plafond de {plafond}")

    echeance = time.monotonic() + DUREE_MAX_LECTURE_S
    minuteur = _minuteur(reponse, DUREE_MAX_LECTURE_S)
    tampon = bytearray()
    tronque = False
    try:
        for bloc in reponse.iter_content(TAILLE_BLOC):
            tampon += bloc
            if time.monotonic() > echeance:
                raise DelaiDepasse(f"lecture trop longue depuis {cible.hote}")
            if len(tampon) > plafond:
                if not partiel_admis:
                    raise TropVolumineux(f"réponse de plus de {plafond} octets")
                del tampon[plafond:]
                tronque = True
                break
    except requests.Timeout as exc:
        raise DelaiDepasse(f"{cible.hote} a cessé de répondre") from exc
    except OSError as exc:
        # `requests` range le délai de lecture du corps parmi les erreurs de connexion.
        delai = time.monotonic() > echeance or any(isinstance(a, ReadTimeoutError) for a in exc.args)
        if delai:
            raise DelaiDepasse(f"{cible.hote} a cessé de répondre") from exc
        raise ErreurReseau(f"lecture interrompue depuis {cible.hote}") from exc
    finally:
        minuteur.cancel()

    # Le minuteur peut avoir terminé le flux proprement : un corps coupé ne vaut pas complet.
    if time.monotonic() > echeance:
        raise DelaiDepasse(f"lecture trop longue depuis {cible.hote}")
    return bytes(tampon), tronque


def _charset_html(octets):
    trouve = re.search(rb"<meta[^>]+charset\s*=\s*[\"']?([\w.:-]+)", octets[:2048], re.IGNORECASE)
    return trouve.group(1).decode("ascii", errors="ignore") if trouve else None


def _decoder(octets, type_, charset, tronque):
    declare = charset or (_charset_html(octets) if type_ in TYPES_HTML else None)
    if declare:
        try:
            return octets.decode(declare, errors="replace").lstrip("﻿")
        except LookupError:
            pass  # Encodage inconnu : autant essayer comme si rien n'était déclaré.
    try:
        # Décodeur incrémental : un corps tronqué peut finir au milieu d'un caractère.
        decodeur = codecs.getincrementaldecoder("utf-8")()
        return decodeur.decode(octets, final=not tronque).lstrip("﻿")
    except UnicodeDecodeError:
        return octets.decode("cp1252", errors="replace")


@dataclass(frozen=True)
class Corps:
    url: str
    statut: int
    type: str
    texte: str
    tronque: bool


def _lire_reponse(reponse, cible, partiel_html, plafond_corps=MAX_OCTETS):
    statut = reponse.status_code
    type_, charset = _type_contenu(reponse)
    en_erreur = statut >= 400
    if not type_lisible(type_):
        if en_erreur:
            return Corps(cible.url, statut, type_, "", False)
        raise TypeIllisible(f"type de contenu non lisible : {type_ or 'absent'}")

    # Une page HTML trop longue reste utile par son début. Un JSON ou un CSV coupés, non :
    # ils seraient invalides, ou se liraient comme complets.
    partiel = en_erreur or (partiel_html and type_ in TYPES_HTML)
    plafond = MAX_OCTETS_ERREUR if en_erreur else plafond_corps
    octets, tronque = _lire_octets(reponse, cible, plafond, partiel)
    return Corps(cible.url, statut, type_, _decoder(octets, type_, charset, tronque), tronque)


def _telecharger(url, *, session=None, resolveur=None, partiel_html=False,
                 plafond=MAX_OCTETS, acces=None):
    """Suit les redirections à la main et rend le `Corps` de la dernière réponse.

    `plafond` et `acces` ne servent qu'à `lire_service` : tout le reste — la politique
    d'adresse, la revérification à chaque redirection, le contrôle de l'adresse jointe —
    s'applique à l'identique, quel que soit l'appelant.
    """
    autorise = acces if acces is not None else acces_autorise
    if not autorise():
        raise AccesCoupe("l'accès au web des agents est désactivé")

    session_propre = session is None
    if session_propre:
        session = _nouvelle_session()
    try:
        courante = url
        for _ in range(MAX_REDIRECTIONS + 1):
            cible = verifier_url(courante, resolveur=resolveur)
            reponse = _requeter(session, cible)
            try:
                _verifier_connexion(reponse, cible)
                statut = reponse.status_code
                # L'hôte et le statut seulement : ni chemin, ni requête, ni contenu.
                logger.info("agent web : %s -> %s", cible.hote, statut)
                if statut not in STATUTS_REDIRECTION:
                    return _lire_reponse(reponse, cible, partiel_html, plafond)
                destination = (reponse.headers or {}).get("Location")
                if not destination:
                    raise ErreurService(statut, "redirection sans destination")
                try:
                    courante = urljoin(cible.url, destination)
                except ValueError as exc:
                    raise UrlRefusee("redirection illisible") from exc
            finally:
                reponse.close()
        raise UrlRefusee("trop de redirections", code="TROP_DE_REDIRECTIONS")
    finally:
        if session_propre:
            session.close()


# ── HTML ─────────────────────────────────────────────────────────────────────


_BALISES_IGNOREES = frozenset({
    "script", "style", "noscript", "template", "svg", "math", "canvas",
    "iframe", "object", "embed", "audio", "video", "select",
})
_BALISES_VIDES = frozenset({
    "area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
    "param", "source", "track", "wbr",
})
_BALISES_BLOC = frozenset({
    "address", "article", "aside", "blockquote", "br", "dd", "div", "dl", "dt",
    "figcaption", "footer", "h1", "h2", "h3", "h4", "h5", "h6", "header", "hr", "li",
    "main", "nav", "ol", "p", "pre", "section", "table", "tr", "ul",
})


def _est_masque(attributs):
    """Élément invisible : son texte ne doit pas parler au modèle à l'insu du lecteur."""
    if "hidden" in attributs or attributs.get("aria-hidden") == "true":
        return True
    style = re.sub(r"\s+", "", (attributs.get("style") or "").lower())
    return "display:none" in style or "visibility:hidden" in style


def _espaces(texte):
    return re.sub(r"\s+", " ", texte).strip()


class _Extracteur(HTMLParser):
    """Texte, titre et liens d'une page.

    Un élément ignoré se referme en comptant **sa seule balise** : le HTML réel laisse
    des `<p>` ouverts, et un compteur général avalerait le reste de la page.
    """

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.morceaux = []
        self.morceaux_titre = []
        self.liens = []
        self._vus = set()
        self._masque = None
        self._profondeur = 0
        self._dans_titre = False
        self._lien = None

    def handle_starttag(self, tag, attrs):
        if self._masque:
            if tag == self._masque:
                self._profondeur += 1
            return
        attributs = dict(attrs)
        if tag in _BALISES_IGNOREES or (tag not in _BALISES_VIDES and _est_masque(attributs)):
            if tag not in _BALISES_VIDES:
                self._masque, self._profondeur = tag, 1
            return
        if tag == "title":
            self._dans_titre = True
        elif tag == "a":
            self._fermer_lien()
            if attributs.get("href"):
                self._lien = {"href": attributs["href"], "morceaux": []}
        elif tag in ("td", "th"):
            self.morceaux.append(" | ")
        if tag in _BALISES_BLOC:
            self.morceaux.append("\n")

    def handle_endtag(self, tag):
        if self._masque:
            if tag == self._masque:
                self._profondeur -= 1
                if self._profondeur <= 0:
                    self._masque = None
            return
        if tag == "title":
            self._dans_titre = False
        elif tag == "a":
            self._fermer_lien()
        if tag in _BALISES_BLOC:
            self.morceaux.append("\n")

    def handle_data(self, data):
        if self._masque:
            return
        if self._dans_titre:
            self.morceaux_titre.append(data)
            return
        if self._lien is not None:
            self._lien["morceaux"].append(data)
        self.morceaux.append(data)

    def _url_absolue(self, href):
        try:
            url = urljoin(self.base, href.strip())
            parties = urlsplit(url)
        except ValueError:
            return None
        if parties.scheme not in PORT_PAR_SCHEMA or len(url) > LONGUEUR_LIEN:
            return None
        return urlunsplit(parties._replace(fragment=""))

    def _fermer_lien(self):
        lien, self._lien = self._lien, None
        if lien is None or len(self.liens) >= MAX_LIENS:
            return
        url = self._url_absolue(lien["href"])
        if url is None or url in self._vus:
            return
        self._vus.add(url)
        self.liens.append({
            "url": url,
            "texte": _espaces(" ".join(lien["morceaux"]))[:LONGUEUR_LIBELLE],
        })


def extraire_html(source, base=""):
    """Rend `(titre, texte, liens)`, sans dépendance et sans exécuter quoi que ce soit."""
    extracteur = _Extracteur(base)
    try:
        extracteur.feed(source)
        extracteur.close()
    except (AssertionError, ValueError, IndexError):
        # Page trop abîmée pour aller au bout : ce qui précède reste exploitable.
        logger.info("agent web : analyse HTML interrompue")
    extracteur._fermer_lien()

    lignes = []
    for ligne in "".join(extracteur.morceaux).split("\n"):
        propre = _espaces(ligne).strip("| ").strip()
        if propre:
            lignes.append(propre)
    return _espaces(" ".join(extracteur.morceaux_titre)) or None, "\n".join(lignes), extracteur.liens


# ── Ce qu'emploient les outils ───────────────────────────────────────────────


def lire(url, *, session=None, resolveur=None, debut=0, max_caracteres=MAX_CARACTERES):
    """Lit une page ou un document texte.

    Rend `url` (finale), `statut`, `type`, `titre`, `texte`, `liens`, et de quoi
    poursuivre : `debut`, `total` (caractères du document), `suite` (la valeur de `debut`
    pour la tranche suivante, ou `None`), `source_tronquee` (le corps dépassait le plafond).

    Un statut d'erreur n'est **pas** une exception ici : il est rendu, à l'appelant de ne
    pas le prendre pour un contenu.
    """
    corps = _telecharger(url, session=session, resolveur=resolveur, partiel_html=True)
    if corps.type in TYPES_HTML:
        titre, texte, liens = extraire_html(corps.texte, corps.url)
    else:
        titre, texte, liens = None, corps.texte.strip(), []

    debut = debut if isinstance(debut, int) and not isinstance(debut, bool) and debut > 0 else 0
    extrait = texte[debut:debut + max(1, max_caracteres)]
    fin = debut + len(extrait)
    return {
        "url": corps.url,
        "statut": corps.statut,
        "type": corps.type,
        "titre": titre,
        "texte": extrait,
        "liens": liens,
        "debut": debut,
        "total": len(texte),
        "suite": fin if fin < len(texte) else None,
        "source_tronquee": corps.tronque,
    }


def _corps_valide(url, parametres, session, resolveur):
    corps = _telecharger(avec_parametres(url, parametres), session=session, resolveur=resolveur)
    if corps.statut >= 400:
        raise ErreurService(corps.statut, _espaces(corps.texte)[:LONGUEUR_DETAIL])
    return corps


def lire_texte(url, *, parametres=None, session=None, resolveur=None):
    """Corps textuel brut. Toute réponse en erreur lève `ErreurService`."""
    return _corps_valide(url, parametres, session, resolveur).texte


def lire_json(url, *, parametres=None, session=None, resolveur=None):
    """Corps JSON décodé. Un corps qui n'en est pas lève `ReponseIllisible`."""
    texte = _corps_valide(url, parametres, session, resolveur).texte
    try:
        return json.loads(texte)
    except ValueError as exc:
        raise ReponseIllisible("la réponse n'est pas du JSON valide") from exc


def lire_service(url, *, parametres=None, plafond=MAX_OCTETS, acces, session=None, resolveur=None):
    """Corps d'un service public lu par le serveur pour lui-même — un flux WFS, par exemple.

    Les mêmes défenses que pour les agents (adresse publique, revérification à chaque
    redirection, adresse jointe relue), avec deux réglages propres à l'appelant :

    - `plafond` : un service cartographique rend légitimement plus que 2 Mio ;
    - `acces` : l'interrupteur qui le gouverne (une fonction sans argument). Il est
      **obligatoire** : couper le web des agents ne doit pas couper un flux
      cartographique, et l'inverse non plus — chacun nomme le sien.

    Toute réponse en erreur lève `ErreurService`.
    """
    corps = _telecharger(avec_parametres(url, parametres), session=session, resolveur=resolveur,
                         plafond=plafond, acces=acces)
    if corps.statut >= 400:
        raise ErreurService(corps.statut, _espaces(corps.texte)[:LONGUEUR_DETAIL])
    return corps
