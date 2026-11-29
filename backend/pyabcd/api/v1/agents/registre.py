"""La liste des agents, et ce qu'un utilisateur a le droit d'en employer."""

from .affichage import DEFINITIONS as AGENTS_AFFICHAGE
from .formulaires import DEFINITION as AGENT_FORMULAIRES
from .mapping import DEFINITION as AGENT_MAPPING
from .parc import DEFINITION as AGENT_PARC
from .rapport import DEFINITION as AGENT_RAPPORT

#: Les pages qui portent un panneau d'agents. `analyse` est la seule dont les
#: agents ne sont pas réservés à un rôle : lire le rapport affiché ne demande
#: que l'appartenance au groupe, et enregistrer un plan passe par ailleurs.
PAGES = ("parametrage", "import", "analyse")

DEFINITIONS = {
    definition.id: definition
    for definition in (*AGENTS_AFFICHAGE, AGENT_FORMULAIRES, AGENT_PARC, AGENT_MAPPING, AGENT_RAPPORT)
}


def agents_pour(page, autorisation, group_id):
    """Agents de cette page que cet utilisateur peut employer sur ce groupe."""
    return [
        definition for definition in DEFINITIONS.values()
        if definition.page == page and definition.autorise(autorisation, group_id)
    ]
