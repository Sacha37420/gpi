"""
Les types partagés par le moteur et par les agents.

Un agent se décrit entièrement par une `DefinitionAgent` : le moteur (`boucle`)
ne sait rien des templates, des parcs ni du web. Ajouter un agent revient donc à
écrire une définition et à l'inscrire dans `registre`.
"""

from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass(frozen=True)
class Outil:
    """Ce qu'un agent peut faire pendant un tour.

    `parametres` reste dans le sous-ensemble de JSON Schema que `json_guard` sait
    vérifier : les arguments viennent du modèle, et un mot-clé ignoré serait une
    garantie qui n'existe pas.
    """

    nom: str
    #: Une phrase, lue par le modèle pour décider d'appeler l'outil.
    description: str
    parametres: dict
    executer: Callable[[dict, "Tour"], "ResultatOutil"]
    #: Ce que l'utilisateur lit dans le détail des étapes : « Recherche de … ».
    libelle: Callable[[dict], str]


@dataclass
class ResultatOutil:
    """Résultat d'un appel d'outil.

    `donnees` part au modèle, `resume` à l'utilisateur, `propositions` au panneau.
    Les trois sont séparés parce qu'ils n'ont pas le même destinataire : un
    template proposé, par exemple, est bien trop long pour repartir au modèle.
    """

    ok: bool
    donnees: Any
    resume: str
    propositions: list = field(default_factory=list)


@dataclass
class Tour:
    """Ce qu'un outil peut connaître du message en cours de traitement."""

    client: Any
    modele: str | None
    email: str
    group_id: int
    group_row: dict
    #: Le champ `contexte` de la requête : ce que la page affiche. Non fiable.
    contexte: dict
    #: Mémoire d'un seul tour, partagée entre les outils. Rien n'y survit.
    memoire: dict = field(default_factory=dict)


@dataclass(frozen=True)
class DefinitionAgent:
    id: str
    titre: str
    description: str
    #: `parametrage`, `import` ou `analyse` : la page qui propose cet agent.
    #: L'énumération vit dans `registre.PAGES`, que l'endpoint du catalogue
    #: vérifie.
    page: str
    exemples: tuple
    #: Partie du prompt système propre à l'agent.
    consigne: str
    #: `(autorisation, group_id) -> bool`.
    autorise: Callable[[Any, int], bool]
    outils: Callable[["Tour"], list]
    #: Description de la situation, placée en tête de la conversation.
    message_contexte: Callable[["Tour"], str]
