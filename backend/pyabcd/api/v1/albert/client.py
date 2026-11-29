"""
Transport vers l'API Albert (DINUM) — la seule porte de sortie de la famille.

Albert est la plateforme d'inférence interministérielle portée par la Direction
interministérielle du numérique. Son API est compatible OpenAI sur les verbes
d'inférence (`/v1/chat/completions`, `/v1/embeddings`) et y ajoute ses propres
familles : recherche documentaire (`/v1/search`, `/v1/collections`,
`/v1/documents`), reclassement (`/v1/rerank`), OCR (`/v1/ocr`), transcription
audio (`/v1/audio/transcriptions`), consommation (`/v1/usage`).

**Tout passe par ce module.** Aucun autre fichier n'appelle `requests` vers
Albert : c'est ce qui rend vérifiables d'un seul regard la gestion de la clé,
les délais, la politique de reprise et la journalisation. Les couches
au-dessus (`completions`, `rag`, `ocr`) ne manipulent que des dictionnaires.

**Trois décisions qui se discutent, et pourquoi elles sont prises ainsi.**

1. *La clé est côté serveur par défaut.* `mistral_pdf_process.py` demande sa
   clé à l'utilisateur à chaque appel, parce que c'est lui qui paie. Albert
   s'adresse aux administrations : la clé est institutionnelle, portée par
   `ALBERT_API_KEY`, et l'utilisateur n'a rien à saisir. Il peut employer la
   sienne, que son navigateur joint à ses requêtes, pour que ses appels passent
   par son budget (`cles.client_pour`), et une clé d'appel reste acceptée
   (`api_key=`) pour les cas où la facturation doit suivre un service précis —
   voir `ALBERT_ALLOW_USER_KEY`.

2. *On ne retente que ce qu'Albert dit de retenter.* Son schéma documente
   « Model is too busy, please try again later » (503) et le dépassement de
   plafond (429) ; ces deux refus n'ont rien consommé. Tout le reste — clé
   invalide, budget épuisé, modèle inconnu, 422 — est définitif et remonte du
   premier coup. Un 500 masqué par trois essais devient une réponse partielle,
   et une réponse partielle ne se voit pas.

3. *Le contenu des prompts n'est pas journalisé.* Les données de pyabcd
   décrivent des bâtiments publics : adresses, usages, parfois des noms
   d'établissements scolaires. La trace retient la taille et une empreinte
   SHA-256 tronquée — assez pour rapprocher deux appels identiques, pas pour
   reconstituer la donnée. `ALBERT_LOG_PROMPTS=True` lève cette réserve en
   développement, jamais en production.
"""

import hashlib
import json
import logging
import time
import uuid

import requests
from django.conf import settings

from ....cle_albert import FORMAT_CLE
from .errors import (
    STATUS_TO_ERROR,
    AlbertBudgetExceeded,
    AlbertDisabled,
    AlbertError,
    AlbertNetworkError,
    AlbertNotConfigured,
    AlbertRequestError,
    AlbertTimeout,
)

logger = logging.getLogger("pyabcd.albert")

DEFAULT_BASE_URL = "https://albert.api.etalab.gouv.fr"

#: Délai d'établissement de connexion, distinct du délai de lecture : un
#: modèle lent est normal, un hôte injoignable doit échouer vite.
CONNECT_TIMEOUT = 10

#: Plafond d'attente imposé à un `Retry-After` : Albert pourrait annoncer
#: plusieurs minutes, ce qui dépasserait le délai de la requête HTTP entrante.
MAX_RETRY_AFTER = 15

#: Longueur à laquelle on tronque un `detail` d'Albert avant journalisation
#: et avant de le remonter au front.
DETAIL_MAX_CHARS = 500


def _setting(name, default):
    return getattr(settings, name, default)


class AlbertUsage:
    """Ce qu'a coûté un appel : jetons, euros, énergie, carbone.

    Albert renvoie ce bloc sur chacun de ses endpoints d'inférence, `impacts`
    compris — c'est une particularité de la plateforme, et une donnée que
    pyabcd a tout intérêt à conserver : elle rend l'usage de l'IA chiffrable
    au même titre que le reste du bilan d'un parc.
    """

    __slots__ = ("prompt_tokens", "completion_tokens", "total_tokens", "cost", "kwh", "kgco2eq")

    def __init__(self, prompt_tokens=0, completion_tokens=0, total_tokens=0, cost=0.0, kwh=0.0, kgco2eq=0.0):
        self.prompt_tokens = prompt_tokens
        self.completion_tokens = completion_tokens
        self.total_tokens = total_tokens
        self.cost = cost
        self.kwh = kwh
        self.kgco2eq = kgco2eq

    @classmethod
    def from_response(cls, payload):
        """Lit le bloc `usage` d'une réponse Albert, absent ou partiel compris.

        Les clés d'impact changent de nom selon l'endpoint (`impacts` partout,
        `carbon` déprécié sur `/v1/chat/completions`) ; on lit les deux et on
        ne s'arrête pas si aucune n'est là.
        """
        usage = (payload or {}).get("usage") or {}
        impacts = usage.get("impacts") or {}
        return cls(
            prompt_tokens=usage.get("prompt_tokens") or 0,
            completion_tokens=usage.get("completion_tokens") or 0,
            total_tokens=usage.get("total_tokens") or 0,
            cost=usage.get("cost") or 0.0,
            kwh=impacts.get("kWh") or 0.0,
            kgco2eq=impacts.get("kgCO2eq") or 0.0,
        )

    def as_dict(self):
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "cost": self.cost,
            "kWh": self.kwh,
            "kgCO2eq": self.kgco2eq,
        }

    def __add__(self, other):
        """Cumule deux usages — un enchaînement OCR puis extraction en rend deux."""
        if not isinstance(other, AlbertUsage):
            return NotImplemented
        return AlbertUsage(
            self.prompt_tokens + other.prompt_tokens,
            self.completion_tokens + other.completion_tokens,
            self.total_tokens + other.total_tokens,
            self.cost + other.cost,
            self.kwh + other.kwh,
            self.kgco2eq + other.kgco2eq,
        )

    def __repr__(self):  # pragma: no cover - confort de débogage
        return (
            f"AlbertUsage(total_tokens={self.total_tokens}, cost={self.cost:.6f}, "
            f"kWh={self.kwh:.6f}, kgCO2eq={self.kgco2eq:.6f})"
        )


def fingerprint(text):
    """Empreinte courte et stable d'un prompt, pour la trace sans le contenu."""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:16]


def portee_de_cle(api_key):
    """Portée de cache d'une clé d'appel : son empreinte, jamais la clé elle-même."""
    cle = (api_key or "").strip()
    return fingerprint(cle) if cle else ""


class AlbertClient:
    """Client HTTP d'Albert. Instanciable à la demande, sans état partagé.

    `requests.Session` est créée par client pour bénéficier du maintien de
    connexion sur un enchaînement d'appels (OCR puis extraction, recherche
    puis génération), et refermée par `close()` ou le gestionnaire de contexte.
    """

    def __init__(
        self,
        api_key=None,
        *,
        base_url=None,
        timeout=None,
        max_retries=None,
        user_email=None,
        session=None,
    ):
        if not _setting("ALBERT_ENABLED", False):
            raise AlbertDisabled(
                "L'intégration Albert est désactivée (ALBERT_ENABLED). "
                "Aucun appel sortant n'est émis."
            )

        serveur_key = _setting("ALBERT_API_KEY", "") or ""
        self._user_key = bool(api_key)
        if api_key and not _setting("ALBERT_ALLOW_USER_KEY", True):
            raise AlbertRequestError(
                "Une clé d'appel a été fournie alors que ALBERT_ALLOW_USER_KEY est faux."
            )
        self._api_key = (api_key or serveur_key).strip()
        if not self._api_key:
            raise AlbertNotConfigured(
                "Aucune clé Albert : renseigner ALBERT_API_KEY côté serveur, "
                "ou passer une clé d'appel."
            )
        if self._user_key and not FORMAT_CLE.fullmatch(self._api_key):
            raise AlbertRequestError("La clé d'appel Albert est mal formée.")

        #: Le catalogue dépend de la clé : `catalog` le range sous cette portée.
        #: Vide pour la clé du serveur, qui garde sa place historique.
        self.portee_cache = portee_de_cle(self._api_key) if self._user_key else ""
        self.base_url = (base_url or _setting("ALBERT_BASE_URL", DEFAULT_BASE_URL)).rstrip("/")
        self.timeout = timeout or _setting("ALBERT_TIMEOUT", 120)
        self.max_retries = max_retries if max_retries is not None else _setting("ALBERT_MAX_RETRIES", 1)
        self.user_email = user_email
        self._session = session or requests.Session()
        #: Cumul des usages de ce client, pour qu'un appelant puisse rendre le
        #: coût total d'un enchaînement sans le recomposer.
        self.usage = AlbertUsage()

    # ------------------------------------------------------------------
    # Cycle de vie
    # ------------------------------------------------------------------

    def close(self):
        try:
            self._session.close()
        except Exception:  # pragma: no cover - fermeture best effort
            pass

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    @property
    def cle_personnelle(self):
        """Vrai si la clé vient de l'utilisateur plutôt que de `ALBERT_API_KEY`."""
        return self._user_key

    def jumeau(self):
        """Un autre client sur la même clé, pour un appel mené dans un autre fil.

        Ni la session HTTP ni le cumul d'usage ne se partagent entre fils. La
        clé est reprise d'ici : celle de la requête n'est lisible que dans son fil,
        et `client_pour` retomberait ailleurs sur la clé du serveur.
        """
        return AlbertClient(
            self._api_key if self._user_key else None,
            base_url=self.base_url,
            timeout=self.timeout,
            max_retries=self.max_retries,
            user_email=self.user_email,
        )

    # ------------------------------------------------------------------
    # Verbes
    # ------------------------------------------------------------------

    def get(self, path, *, params=None, label=""):
        return self._request("GET", path, params=params, label=label)

    def post_json(self, path, payload, *, label="", timeout=None):
        return self._request("POST", path, json_body=payload, label=label, timeout=timeout)

    def post_multipart(self, path, *, files, data=None, label="", timeout=None):
        """Pour `/v1/documents` et `/v1/audio/transcriptions`, qui attendent du multipart.

        `requests` pose lui-même le `Content-Type` et sa frontière : on ne le
        fournit pas, sous peine d'un corps illisible par Albert.
        """
        return self._request(
            "POST", path, files=files, data=data, label=label, timeout=timeout
        )

    def delete(self, path, *, label=""):
        return self._request("DELETE", path, label=label)

    # ------------------------------------------------------------------
    # Raccourcis de diagnostic
    # ------------------------------------------------------------------

    def ping(self):
        """`/health` — joignabilité de la plateforme. N'exige pas de clé valide."""
        return self.get("/health", label="health")

    def whoami(self):
        """`/v1/me` — identité, budget restant, permissions et plafonds de la clé.

        À appeler pour diagnostiquer un 400 « Insufficient budget » ou un 429 :
        la réponse porte `budget` et la liste des `limits` (tpm, tpd, rpm, rpd).
        """
        return self.get("/v1/me", label="me")

    # ------------------------------------------------------------------
    # Coeur
    # ------------------------------------------------------------------

    def _headers(self):
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }
        return headers

    def _request(self, method, path, *, params=None, json_body=None, files=None, data=None, label="", timeout=None):
        url = f"{self.base_url}{path}"
        read_timeout = timeout or self.timeout
        trace_id = uuid.uuid4().hex[:12]
        tentatives = self.max_retries + 1
        derniere = None

        for tentative in range(1, tentatives + 1):
            debut = time.monotonic()
            try:
                response = self._session.request(
                    method,
                    url,
                    headers=self._headers(),
                    params=params,
                    json=json_body,
                    files=files,
                    data=data,
                    timeout=(CONNECT_TIMEOUT, read_timeout),
                )
            except requests.Timeout as exc:
                raise AlbertTimeout(
                    f"Albert n'a pas répondu en {read_timeout}s sur {path}.",
                    detail=self._borner(str(exc)),
                ) from exc
            except requests.RequestException as exc:
                raise AlbertNetworkError(
                    f"Albert injoignable sur {path}.",
                    detail=self._borner(str(exc)),
                ) from exc

            duree_ms = int((time.monotonic() - debut) * 1000)

            if response.status_code >= 400:
                erreur = self._build_error(response, path)
                self._journaliser(
                    trace_id, method, path, label, response.status_code, duree_ms,
                    usage=None, erreur=erreur, tentative=tentative, json_body=json_body,
                )
                if erreur.retryable and tentative < tentatives:
                    time.sleep(self._attente(erreur, tentative))
                    derniere = erreur
                    continue
                raise erreur

            payload = self._parse(response, path)
            usage = AlbertUsage.from_response(payload if isinstance(payload, dict) else None)
            self.usage = self.usage + usage
            self._journaliser(
                trace_id, method, path, label, response.status_code, duree_ms,
                usage=usage, erreur=None, tentative=tentative, json_body=json_body,
            )
            return payload

        # Boucle épuisée : seule issue possible, la dernière erreur retentable.
        raise derniere if derniere else AlbertError(f"Échec inexpliqué sur {path}.")

    @staticmethod
    def _attente(erreur, tentative):
        """Délai avant reprise : `Retry-After` s'il est là, sinon 2^n borné."""
        annonce = getattr(erreur, "retry_after", None)
        if annonce:
            return min(annonce, MAX_RETRY_AFTER)
        return min(2 ** tentative, MAX_RETRY_AFTER)

    def _parse(self, response, path):
        if response.status_code == 204 or not (response.content or b"").strip():
            return {}
        try:
            return response.json()
        except ValueError as exc:
            raise AlbertError(
                f"Réponse d'Albert illisible sur {path} (JSON attendu).",
                detail=self._borner(response.text),
                status_code=response.status_code,
            ) from exc

    def _build_error(self, response, path):
        """Traduit un refus HTTP d'Albert en exception de la taxonomie locale."""
        detail = self._extract_detail(response)
        status_code = response.status_code

        if status_code == 400:
            # Albert documente « Insufficient budget » en 400 sur les endpoints
            # d'inférence ; les autres 400 sont des requêtes mal formées. Le
            # texte est le seul discriminant qu'offre l'API.
            if "budget" in (detail or "").lower():
                return AlbertBudgetExceeded(
                    f"Budget Albert épuisé ({path}).", detail=detail, status_code=400
                )
            return AlbertRequestError(
                f"Requête refusée par Albert ({path}).", detail=detail, status_code=400
            )

        classe = STATUS_TO_ERROR.get(status_code)
        if classe is None:
            return AlbertError(
                f"Albert a répondu {status_code} sur {path}.",
                detail=detail,
                status_code=status_code,
            )

        kwargs = {"detail": detail, "status_code": status_code}
        if status_code == 401:
            kwargs["user_key"] = self._user_key
        if status_code in (429, 503):
            kwargs["retry_after"] = self._retry_after(response)
        return classe(f"Albert a répondu {status_code} sur {path}.", **kwargs)

    def _borner(self, texte):
        """Prépare un texte venu de l'extérieur pour une exception ou la trace.

        Ce texte finit dans les journaux et dans la réponse au front : un
        intermédiaire qui recopierait la requête n'y ferait pas sortir la clé.
        Elle est retirée **avant** la troncature, qui la rendrait méconnaissable.
        """
        return (texte or "").replace(self._api_key, "***")[:DETAIL_MAX_CHARS]

    def _extract_detail(self, response):
        """`detail` d'Albert, qu'il soit texte, objet, ou absent."""
        try:
            corps = response.json()
        except ValueError:
            return self._borner(response.text) or None
        if isinstance(corps, dict):
            detail = corps.get("detail", corps)
            if not isinstance(detail, str):
                detail = json.dumps(detail, ensure_ascii=False)
            return self._borner(detail)
        return self._borner(json.dumps(corps, ensure_ascii=False))

    @staticmethod
    def _retry_after(response):
        brut = response.headers.get("Retry-After")
        if not brut:
            return None
        try:
            return max(0, int(float(brut)))
        except (TypeError, ValueError):
            # `Retry-After` peut porter une date HTTP ; on l'ignore plutôt que
            # de l'interpréter de travers, l'attente exponentielle prendra le relais.
            return None

    def _journaliser(self, trace_id, method, path, label, status, duree_ms, *, usage, erreur, tentative, json_body):
        """Une ligne par appel : de quoi reconstituer l'usage, jamais la donnée.

        Le modèle demandé est relu dans le corps de requête plutôt que passé en
        paramètre : il est au même endroit pour tous les endpoints d'Albert, et
        l'oublier dans un appelant rendrait la trace muette là où elle sert le plus.
        """
        modele = (json_body or {}).get("model") if isinstance(json_body, dict) else None
        champs = {
            "trace": trace_id,
            "method": method,
            "path": path,
            "label": label or "-",
            "status": status,
            "ms": duree_ms,
            "essai": tentative,
            "modele": modele or "-",
            "email": self.user_email or "-",
            "cle": "appel" if self._user_key else "serveur",
        }
        if usage is not None:
            champs.update(
                {
                    "jetons": usage.total_tokens,
                    "cout": round(usage.cost, 6),
                    "kWh": round(usage.kwh, 6),
                    "kgCO2eq": round(usage.kgco2eq, 6),
                }
            )
        if isinstance(json_body, dict):
            empreinte_source = json.dumps(json_body.get("messages", ""), ensure_ascii=False, sort_keys=True)
            champs["prompt_sha"] = fingerprint(empreinte_source)
            champs["prompt_chars"] = len(empreinte_source)
        if erreur is not None:
            champs["erreur"] = erreur.code
            champs["detail"] = (erreur.detail or "")[:200]

        ligne = " ".join(f"{cle}={valeur}" for cle, valeur in champs.items())
        if erreur is not None:
            logger.warning("albert %s", ligne)
        else:
            logger.info("albert %s", ligne)

        if _setting("ALBERT_LOG_PROMPTS", False) and isinstance(json_body, dict):
            # Réservé au développement : trace le prompt entier. Ne jamais
            # activer sur un environnement portant des données réelles.
            logger.debug("albert trace=%s payload=%s", trace_id, json.dumps(json_body, ensure_ascii=False)[:20000])
