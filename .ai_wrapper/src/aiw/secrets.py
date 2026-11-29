"""Secrets de la passerelle : lus par elle, jamais rendus a l'agent.

Une clef d'API n'a que deux chemins acceptables pour entrer : l'environnement du
processus, ou un fichier que l'utilisateur a rempli lui-meme. Elle n'a surtout
pas celui d'un parametre d'outil -- `guarded()` recopie les parametres de chaque
appel dans le journal d'audit, et une clef passee par la y resterait en clair,
durablement, sans que personne ne l'ait voulu. C'est pourquoi aucun outil `pdf_*`
n'a de parametre par lequel une clef pourrait entrer : ce n'est pas une consigne,
la signature ne le permet pas.

Le fichier vit dans `<AIW_HOME>`, donc hors du dossier de travail, pour la meme
raison que la configuration : le dossier de travail est justement la zone ou
l'agent peut ecrire et executer des commandes. Un secret qui y vivrait serait
lisible par ce que l'agent a le droit de lancer.

Aucune fonction de ce module ne place un secret dans une structure destinee a
l'agent. `describe()` dit s'il y en a un, d'ou il vient et combien il compte de
caracteres -- assez pour reconnaitre un collage tronque, jamais assez pour s'en
servir.

**Sur le nom du fichier.** Il existe un module `secrets` dans la bibliotheque
standard, et `aiw/runs.py` s'en sert pour tirer un suffixe aleatoire. Il n'y a
pas de collision : Python 3 resout les imports en absolu, donc `import secrets`
depuis `aiw/runs.py` atteint bien celui de la bibliotheque standard, et non
celui-ci -- seul `from . import secrets` ou `from .secrets import ...` designe ce
fichier. La distinction est stable, mais elle se voit mal en lecture rapide :
n'ecris pas `from . import secrets` dans un module qui a aussi besoin du hasard.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import Config, aiw_home, config_path
from .errors import ConfigError
from .security.paths import is_within

SECRETS_VERSION = 1

#: Nom du secret dans le fichier, et variable d'environnement lue en priorite.
MISTRAL_SECRET = "mistral_api_key"
MISTRAL_ENV = "MISTRAL_API_KEY"

#: Jeton d'acces personnel GitLab, employe par la famille `issue_*` pour
#: chercher et publier des signalements sur le depot de la passerelle. Meme
#: regle que pour la clef d'OCR : aucun outil `issue_*` n'a de parametre par
#: lequel il pourrait entrer.
GITLAB_SECRET = "gitlab_token"
GITLAB_ENV = "GITLAB_TOKEN"

#: Portee minimale d'un jeton capable de publier. `read_api` suffit a chercher.
GITLAB_SCOPE = "api"

#: Ou l'utilisateur cree et revoque ses clefs. Relevee sur la documentation du
#: prestataire, pas recitee de memoire. Le chemin exact de la rubrique n'est
#: volontairement pas devine : on nomme la section, l'utilisateur la trouve.
MISTRAL_CONSOLE_URL = "https://console.mistral.ai/"


def setup_steps() -> list[str]:
    """La marche a suivre, ecrite une fois pour les endroits qui l'affichent.

    `pdf_status` la rend, et `aiw set-mistral-key` l'imprime. Deux copies
    auraient fini par diverger, et c'est le genre d'ecart qui envoie quelqu'un
    chercher au mauvais endroit un jour ou il est deja bloque.

    L'etape 3 nomme d'abord l'outil : une marche a suivre qui commence par
    « ouvre un terminal » est une rupture, et une rupture qu'on ne traverse pas
    se contourne -- en collant la clef dans la conversation, c'est-a-dire au
    pire endroit possible.
    """
    return [
        f"1. Ouvrir {MISTRAL_CONSOLE_URL} , rubrique « API Keys », et s'y connecter.",
        "2. Creer une clef, ou en reprendre une existante.",
        "3. Appeler l'outil `pdf_set_key` : une fenetre de saisie masquee s'ouvre "
        "sur la machine, la clef y est collee et n'est jamais rendue a "
        "l'assistant. Sans interface graphique, `aiw set-mistral-key` fait la "
        "meme chose dans un terminal.",
        "4. Relancer le serveur MCP pour qu'il la voie.",
    ]


def gitlab_setup_steps(base_url: str, projet: str) -> list[str]:
    """La marche a suivre pour le jeton GitLab, avec l'instance reellement visee.

    Elle prend l'URL en argument plutot que de la citer : l'instance est un
    reglage, et une marche a suivre qui nommerait gitlab.com enverrait quelqu'un
    creer un jeton sur le mauvais serveur -- avec, au passage, un jeton de trop
    dans la nature.

    Comme pour la clef d'OCR, l'etape qui compte nomme d'abord l'outil : une
    marche a suivre qui commence par « ouvre un terminal » est une rupture, et
    une rupture qu'on ne traverse pas se contourne -- en collant le jeton dans
    la conversation, c'est-a-dire au pire endroit possible.
    """
    hote = base_url.rstrip("/")
    return [
        f"1. Ouvrir {hote} , rubrique « Jetons d'acces personnels » du profil, et "
        "s'y connecter.",
        f"2. Creer un jeton de portee « {GITLAB_SCOPE} », avec une date d'expiration. "
        f"Le compte doit etre membre de {projet} avec au moins le role Rapporteur.",
        "3. Appeler l'outil `issue_set_token` : une fenetre de saisie masquee s'ouvre "
        "sur la machine, le jeton y est colle et n'est jamais rendu a l'assistant. "
        "Sans interface graphique, `aiw set-gitlab-token` fait la meme chose dans "
        "un terminal.",
        "4. C'est immediat : le fichier de secrets est relu a chaque appel. Un "
        "redemarrage du serveur MCP n'est necessaire que pour la variable "
        f"{GITLAB_ENV}, dont la valeur est figee au lancement du processus.",
    ]


def prompt_and_store(
    name: str,
    *,
    titre: str,
    label: str,
    usage: str,
) -> Path | None:
    """Demande un secret par une fenetre, puis l'ecrit. Renvoie `None` si annule.

    **Le seul endroit ou une valeur de secret et un magasin de secrets se
    rencontrent.** Le regrouper ici plutot que de le recopier dans la CLI et
    dans l'outil MCP evite qu'une des deux copies oublie un jour de masquer la
    saisie, ou reaffiche la valeur pour confirmer.

    Cette fonction ne renvoie jamais la valeur saisie -- seulement le chemin ou
    elle a ete rangee. Un appelant ne peut donc pas la journaliser meme par
    inadvertance.
    """
    from .approval import prompt_secret_dialog

    valeur = prompt_secret_dialog(
        titre=titre,
        label=label,
        usage=usage,
        destination=str(secrets_path()),
    )
    if valeur is None:
        return None
    return write_secret(name, valeur)


def secrets_path() -> Path:
    """Chemin du fichier de secrets (`AIW_SECRETS` sinon `<AIW_HOME>/secrets.json`)."""
    raw = os.environ.get("AIW_SECRETS")
    return Path(raw).expanduser() if raw else aiw_home() / "secrets.json"


@dataclass(frozen=True)
class Secret:
    """Un secret et son origine. `origin` est affichable, `value` ne l'est pas."""

    value: str
    origin: str

    def __repr__(self) -> str:  # pragma: no cover - garde-fou de journalisation
        """Masque la valeur.

        Une dataclasse affiche ses champs par defaut. Il suffirait d'un
        `print(secret)` oublie dans une mise au point, ou d'une exception qui
        rend ses arguments, pour que la clef atterrisse sur `stderr` -- lu et
        conserve par le client MCP.
        """
        return f"Secret(origin={self.origin!r}, value=<masque>)"


def _load_file() -> dict[str, Any]:
    """Contenu du fichier de secrets, ou un dictionnaire vide s'il n'existe pas."""
    target = secrets_path()
    if not target.exists():
        return {}
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ConfigError(
            f"Fichier de secrets illisible ({target}) : {exc}. Corrige-le ou "
            "supprime-le, puis relance `aiw set-mistral-key`."
        ) from exc
    return raw if isinstance(raw, dict) else {}


def read_secret(name: str, env_var: str) -> Secret | None:
    """Secret lu dans l'environnement, sinon dans le fichier. `None` si absent.

    L'environnement passe en premier : c'est ce qui permet de surcharger le
    fichier le temps d'un essai, sans rien reecrire sur le disque.
    """
    depuis_env = (os.environ.get(env_var) or "").strip()
    if depuis_env:
        return Secret(depuis_env, f"{env_var} (environnement)")

    valeur = _load_file().get(name)
    if isinstance(valeur, str) and valeur.strip():
        return Secret(valeur.strip(), str(secrets_path()))
    return None


def describe_secret(name: str, env_var: str) -> dict[str, Any]:
    """Ce qu'un outil d'etat a le droit de dire d'un secret.

    Sa longueur y figure : c'est ce qui permet de reconnaitre un collage tronque
    ou une variable definie a la chaine vide, sans qu'aucun caractere de la clef
    ne sorte. Un extrait, meme partiel, n'apporterait rien de plus et voyagerait
    dans le contexte de l'agent.
    """
    secret = read_secret(name, env_var)
    if secret is None:
        return {
            "configured": False,
            "origin": None,
            "length": 0,
            "env_var": env_var,
            "secrets_file": str(secrets_path()),
        }
    return {
        "configured": True,
        "origin": secret.origin,
        "length": len(secret.value),
        "env_var": env_var,
        "secrets_file": str(secrets_path()),
    }


def write_secret(name: str, value: str) -> Path:
    """Enregistre un secret dans `<AIW_HOME>/secrets.json`, en droits restreints.

    Deux appelants seulement, et la nuance importe : la ligne de commande `aiw`,
    et `prompt_and_store()` -- lui-meme appele par un outil MCP. Un outil MCP
    peut donc **declencher** l'enregistrement, mais la valeur ne vient jamais de
    lui : elle vient d'une fenetre de saisie ouverte sur la machine, dans un
    processus separe. L'agent demande qu'on lui ouvre la porte ; il ne franchit
    pas le seuil.

    Ce qui reste interdit sans exception : qu'une valeur de secret arrive ici
    depuis un parametre d'outil.
    """
    propre = (value or "").strip()
    if not propre:
        raise ConfigError("Clef vide : rien n'a ete enregistre.")

    target = secrets_path()
    _refuse_dans_le_dossier_autorise(target)

    donnees = _load_file()
    donnees["version"] = SECRETS_VERSION
    donnees[name] = propre

    target.parent.mkdir(parents=True, exist_ok=True)
    # Ecriture atomique, comme la configuration : une coupure ne doit pas laisser
    # un fichier tronque qu'il faudrait deviner.
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(donnees, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if os.name != "nt":
        # Avant le remplacement : entre les deux, le fichier final ne doit jamais
        # exister en lecture pour tous.
        os.chmod(tmp, 0o600)
    os.replace(tmp, target)
    return target


def clear_secret(name: str) -> bool:
    """Supprime un secret du fichier. Vrai s'il y en avait un."""
    donnees = _load_file()
    if name not in donnees:
        return False
    del donnees[name]
    target = secrets_path()
    target.write_text(json.dumps(donnees, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return True


def _refuse_dans_le_dossier_autorise(target: Path) -> None:
    """Refuse d'ecrire un secret dans la zone ou l'agent execute des commandes.

    Meme raisonnement que `Config.validate()` pour le fichier de configuration :
    un secret depose la serait lisible par tout ce que l'agent a le droit de
    lancer, et le confinement ne protege pas contre ce qu'un programme autorise
    fait une fois demarre.
    """
    try:
        config = Config.load()
    except ConfigError:
        # Configuration illisible : elle bloque deja tout le reste, et ce n'est
        # pas a l'enregistrement d'une clef de le diagnostiquer.
        return
    if not config.workspace_root:
        return
    racine = Path(os.path.realpath(os.path.expanduser(config.workspace_root)))
    if is_within(Path(os.path.realpath(target.parent)), racine):
        raise ConfigError(
            f"Le fichier de secrets ({target}) se trouverait dans le dossier autorise "
            f"({racine}), c'est-a-dire la ou l'agent peut lire, ecrire et executer. "
            "Definis AIW_HOME ou AIW_SECRETS ailleurs, ou choisis un autre dossier de "
            f"travail. Pour memoire, la configuration vit dans {config_path()}."
        )


__all__ = [
    "GITLAB_ENV",
    "GITLAB_SCOPE",
    "GITLAB_SECRET",
    "MISTRAL_CONSOLE_URL",
    "MISTRAL_ENV",
    "MISTRAL_SECRET",
    "SECRETS_VERSION",
    "Secret",
    "clear_secret",
    "describe_secret",
    "gitlab_setup_steps",
    "prompt_and_store",
    "read_secret",
    "secrets_path",
    "setup_steps",
    "write_secret",
]
