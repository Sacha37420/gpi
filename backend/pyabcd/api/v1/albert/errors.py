"""
Erreurs de la couche Albert — une classe par cas que l'API distingue.

Albert documente chacun de ses refus par un code HTTP **et** un `detail`
textuel (voir la section `responses` de chaque endpoint dans son schéma
OpenAPI). Les confondre coûte cher à l'usage : un 429 se retente, un 401
jamais ; un 400 « Insufficient budget » demande une démarche administrative,
un 422 « wrong model type » est un bug d'appel de notre côté. Chaque cas
porte donc sa classe, son `code` — remonté tel quel au front, comme partout
ailleurs dans pyabcd — et le `http_status` que *notre* API doit répondre.

**`http_status` n'est pas le code d'Albert.** Quand la clé utilisée est celle
du serveur (`ALBERT_API_KEY`), un 401 d'Albert est une erreur de
configuration de la plateforme, pas un défaut d'authentification de
l'utilisateur : le relayer en 401 ferait croire au front que la session a
expiré et le déconnecterait. Ces cas répondent donc 502. Une clé apportée par
l'utilisateur répond 400, et jamais 401 non plus : voir
`AlbertAuthError.http_status`.
"""

#: Ce que lit l'utilisateur dont la clé est refusée. Il doit savoir que c'est la
#: **sienne**, où la corriger, et qu'aucune autre ne prendra le relais.
MESSAGE_CLE_PERSONNELLE = (
    "Albert refuse votre clé d'API personnelle. Corrigez-la ou retirez-la dans "
    "« Mes paramètres » : tant qu'elle y figure, la clé de l'application ne prend "
    "pas le relais."
)


class AlbertError(Exception):
    """Socle : tout échec imputable à Albert ou à notre dialogue avec lui."""

    code = "ALBERT_ERROR"
    http_status = 502
    retryable = False

    def __init__(self, message="", *, detail=None, status_code=None, model=None):
        super().__init__(message or self.code)
        self.message = message or self.code
        #: `detail` renvoyé par Albert, tronqué par l'appelant avant journalisation.
        self.detail = detail
        #: Code HTTP qu'Albert a réellement renvoyé (None pour les erreurs locales).
        self.status_code = status_code
        self.model = model

    def as_payload(self):
        """Corps de réponse JSON, dans la forme des autres endpoints pyabcd."""
        payload = {"error": self.code}
        if self.detail:
            payload["detail"] = self.detail
        if self.model:
            payload["model"] = self.model
        return payload


class AlbertNotConfigured(AlbertError):
    """Ni clé serveur ni clé d'appel : la famille est inutilisable."""

    code = "ALBERT_NOT_CONFIGURED"
    http_status = 503


class AlbertDisabled(AlbertError):
    """`ALBERT_ENABLED` est faux : l'intégration est volontairement coupée."""

    code = "ALBERT_DISABLED"
    http_status = 503


class AlbertNetworkError(AlbertError):
    """Albert injoignable (DNS, TLS, connexion coupée)."""

    code = "ALBERT_NETWORK_ERROR"
    http_status = 502


class AlbertTimeout(AlbertError):
    """Albert n'a pas répondu dans le délai imparti."""

    code = "ALBERT_TIMEOUT"
    http_status = 504


class AlbertAuthError(AlbertError):
    """401 — schéma d'authentification ou clé invalide.

    `user_key` dit d'où venait la clé refusée. Si elle venait de
    l'environnement du serveur, l'utilisateur n'y peut rien et la réponse est
    502. Si elle venait de lui, c'est à lui de la corriger, et la réponse est
    **400, pas 401** : `BackendRequestManager` prend tout 401/403 pour une
    session à renouveler et **rejoue la requête**, deux fois, en tâche de fond.
    Une clé refusée relancerait ainsi des traitements payants, pour finir sur un
    message de session qui ne dit rien du vrai problème.
    """

    code = "ALBERT_INVALID_KEY"

    def __init__(self, message="", *, user_key=False, **kwargs):
        super().__init__(MESSAGE_CLE_PERSONNELLE if user_key else message, **kwargs)
        self.user_key = user_key

    @property
    def http_status(self):  # pragma: no cover - trivial
        return 400 if self.user_key else 502

    def as_payload(self):
        payload = super().as_payload()
        if self.user_key:
            # `detail` porte l'explication plutôt que le « Invalid API key. »
            # d'Albert : c'est ce champ qu'affichent les écrans qui en montrent un.
            payload["detail"] = self.message
            payload["message"] = self.message
        return payload


class AlbertAccountExpired(AlbertError):
    """403 — le compte Albert a expiré, il faut le faire renouveler."""

    code = "ALBERT_ACCOUNT_EXPIRED"
    http_status = 502


class AlbertBudgetExceeded(AlbertError):
    """400 « Insufficient budget » — le crédit de la clé est épuisé.

    Distingué du 400 générique parce que la suite à donner n'est pas la même :
    aucun correctif de code n'y changera rien.
    """

    code = "ALBERT_INSUFFICIENT_BUDGET"
    http_status = 502


class AlbertRequestError(AlbertError):
    """400 — requête refusée pour une autre raison que le budget."""

    code = "ALBERT_BAD_REQUEST"
    http_status = 502


class AlbertModelNotFound(AlbertError):
    """404 — modèle (ou collection) inconnu d'Albert.

    Arrive dès qu'un nom de modèle est épinglé en configuration et qu'Albert
    l'a retiré de son catalogue : c'est le cas que `catalog.py` évite en
    découvrant les modèles plutôt qu'en les nommant en dur.
    """

    code = "ALBERT_MODEL_NOT_FOUND"
    http_status = 502


class AlbertPayloadTooLarge(AlbertError):
    """413 — fichier au-delà de la taille acceptée par Albert."""

    code = "ALBERT_PAYLOAD_TOO_LARGE"
    http_status = 413


class AlbertUnprocessable(AlbertError):
    """422 — mauvais type de modèle, ou corps de requête invalide.

    Presque toujours un défaut de notre côté : un modèle `text-generation`
    passé à `/v1/embeddings`, un champ manquant. À traiter comme un bug.
    """

    code = "ALBERT_UNPROCESSABLE"
    http_status = 502


class AlbertRateLimited(AlbertError):
    """429 — plafond de jetons ou de requêtes (par minute ou par jour)."""

    code = "ALBERT_RATE_LIMITED"
    http_status = 429
    retryable = True

    def __init__(self, message="", *, retry_after=None, **kwargs):
        super().__init__(message, **kwargs)
        #: Secondes à attendre, lues dans l'en-tête `Retry-After` quand il est là.
        self.retry_after = retry_after


class AlbertBusy(AlbertError):
    """503 — « Model is too busy ». Seul cas où Albert invite à retenter."""

    code = "ALBERT_BUSY"
    http_status = 503
    retryable = True

    def __init__(self, message="", *, retry_after=None, **kwargs):
        super().__init__(message, **kwargs)
        self.retry_after = retry_after


class AlbertTruncated(AlbertError):
    """`finish_reason == "length"` : la réponse a été coupée.

    Fatal pour une sortie structurée, et silencieux si on ne le teste pas :
    un JSON coupé est soit invalide, soit — pire — valide mais amputé d'une
    partie de ses champs. Jamais rattrapé, toujours signalé.
    """

    code = "ALBERT_RESPONSE_TRUNCATED"
    http_status = 502


class AlbertInvalidJson(AlbertError):
    """Réponse annoncée JSON mais non analysable."""

    code = "ALBERT_INVALID_JSON"
    http_status = 502


class AlbertSchemaViolation(AlbertError):
    """JSON valide mais hors du schéma demandé.

    `violations` liste les chemins fautifs, dans l'ordre où le validateur les
    a rencontrés. C'est ce qui permet de dire *quoi* le modèle a mal rendu,
    au lieu de rejeter la réponse en bloc.
    """

    code = "ALBERT_SCHEMA_VIOLATION"
    http_status = 502

    def __init__(self, message="", *, violations=None, **kwargs):
        super().__init__(message, **kwargs)
        self.violations = violations or []

    def as_payload(self):
        payload = super().as_payload()
        if self.violations:
            payload["violations"] = self.violations[:20]
        return payload


#: Correspondance code HTTP d'Albert -> classe d'erreur. Le 400 n'y figure pas :
#: il se partage entre budget et requête invalide selon le `detail`, cf.
#: `client._raise_for_status`.
STATUS_TO_ERROR = {
    401: AlbertAuthError,
    403: AlbertAccountExpired,
    404: AlbertModelNotFound,
    413: AlbertPayloadTooLarge,
    422: AlbertUnprocessable,
    429: AlbertRateLimited,
    503: AlbertBusy,
}
