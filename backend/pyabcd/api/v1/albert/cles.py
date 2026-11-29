"""
Choix de la clé d'API Albert d'un appel, et vérification d'une clé personnelle.

Par défaut, les appels passent par la clé de la plateforme (`ALBERT_API_KEY`). Un
utilisateur peut employer la sienne : elle reste dans son navigateur, arrive avec
chacune de ses requêtes d'IA, et **le serveur ne la conserve pas**
(`pyabcd.cle_albert`).

**Tout appel fait au nom de quelqu'un part de `client_pour`**, traitements de fond
compris. C'est ce qui garantit qu'aucun chemin n'oublie la clé de l'utilisateur et
ne dépense à sa place le budget commun.

**L'absence de clé se replie sur celle de la plateforme, pas son refus.** Si Albert
refuse une clé fournie, l'appel échoue et le dit. Basculer sur la clé de
l'application masquerait le problème et ferait payer la plateforme à l'insu de tous.

**La clé en clair ne sort pas d'ici**, sauf vers `AlbertClient`, qui la masque dans
ce qu'il journalise. Ni journal, ni exception, ni réponse ne la portent.
"""

from ....cle_albert import cle_de_la_requete, forme_valide
from . import catalog
from .client import AlbertClient, portee_de_cle
from .errors import AlbertAccountExpired, AlbertAuthError

#: Une clé se vérifie pendant que l'utilisateur attend : ni long délai, ni reprise.
DELAI_VERIFICATION = 20


class CleMalFormee(Exception):
    """Ce qui a été saisi ne peut pas être une clé : Albert n'est pas interrogé."""


class CleRefusee(Exception):
    """Albert a répondu, et cette clé ne peut pas servir."""

    def __init__(self, motif, detail):
        super().__init__(motif)
        self.motif = motif
        self.detail = detail


def normaliser_email(email):
    return (email or "").strip().lower()


def client_pour(email, **kwargs):
    """Le client Albert à employer au nom de cet utilisateur.

    La clé jointe à la requête en cours si `ALBERT_ALLOW_USER_KEY` le permet, sinon
    celle du serveur. Une `api_key` passée explicitement garde la priorité. Les autres
    arguments vont à `AlbertClient`.

    La clé de la requête ne se lit que dans le fil de celle-ci : pour des appels
    parallèles, ne pas rappeler cette fonction depuis un fil, mais demander
    `client.jumeau()`.
    """
    kwargs["user_email"] = email
    if not kwargs.get("api_key"):
        kwargs["api_key"] = cle_de_la_requete()
    return AlbertClient(**kwargs)


def verifier_cle(cle, *, email=None, session=None):
    """Demande à Albert si cette clé peut servir. Ne conserve rien.

    `/v1/models` plutôt que `/v1/me` : il est gratuit, exige une clé valide, ne
    rend aucune donnée sur le compte, et c'est le premier appel que fera toute
    fonction d'IA — si celui-ci passe, les suivants le peuvent aussi.

    Lève `CleMalFormee` ou `CleRefusee` quand la clé est en cause, et laisse
    passer toute autre `AlbertError` : une panne ne dit rien de la clé.
    """
    propre = cle.strip() if isinstance(cle, str) else ""
    if not forme_valide(propre):
        raise CleMalFormee(
            "Ce texte ne ressemble pas à une clé d'API Albert : vérifiez que vous "
            "l'avez copiée en entier, sans espace."
        )

    try:
        with AlbertClient(propre, user_email=email, timeout=DELAI_VERIFICATION,
                          max_retries=0, session=session) as client:
            reponse = client.get("/v1/models", label="verification_cle")
    except AlbertAuthError:
        raise CleRefusee("ALBERT_INVALID_KEY", "Albert ne reconnaît pas cette clé.") from None
    except AlbertAccountExpired:
        raise CleRefusee(
            "ALBERT_ACCOUNT_EXPIRED",
            "Le compte Albert de cette clé a expiré : faites-le renouveler.",
        ) from None

    # Sans modèle, tout appel échouerait ensuite, et rien ne prendrait le relais.
    if not (isinstance(reponse, dict) and reponse.get("data")):
        raise CleRefusee(
            "AUCUN_MODELE",
            "Albert accepte cette clé mais ne lui donne accès à aucun modèle.",
        )

    # Ses droits ont pu changer : le prochain catalogue repart de ce qu'Albert dit.
    catalog.invalidate(portee_de_cle(propre))
