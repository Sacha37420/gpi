"""Calcul pur du module d'analyse de donnees.

Ce paquet ne connait ni le serveur MCP, ni le portail de validation, ni le
`Runtime`. Il recoit des chemins deja rendus par un gardien et des dataclasses
de configuration. C'est ce qui rend les tests de mathematiques rapides, et ce
qui rend verifiable en revue qu'aucun calcul ne peut ecrire ailleurs que dans
le temporaire.

**Les bibliotheques scientifiques sont un extra, pas un socle.** numpy, pandas,
scipy, scikit-learn et plotly pesent environ 400 Mo installes. La passerelle
doit demarrer sans eux et les quatre autres familles continuer a fonctionner :
aucun import lourd n'a donc lieu au niveau module, ici ou ailleurs dans le
paquet. `require_deps()` est le seul endroit ou leur absence est constatee, et
il dit comment y remedier.
"""

from __future__ import annotations

from ..optional_deps import missing_distributions, require_extra
from .scratch import RUN_ID_PATTERN, RunInfo, ScratchSpace

#: (module importable, nom de distribution a installer). Les deux different
#: pour scikit-learn, et un message qui dirait « sklearn absent » enverrait
#: l'utilisateur vers un `pip install sklearn` qui n'installe pas ce qu'il faut.
ANALYSIS_DEPENDENCIES: tuple[tuple[str, str], ...] = (
    ("numpy", "numpy"),
    ("pandas", "pandas"),
    ("scipy", "scipy"),
    ("sklearn", "scikit-learn"),
    ("plotly", "plotly"),
)

#: Commande exacte a donner a l'utilisateur, depuis le depot ai_wrapper.
INSTALL_COMMAND = 'pip install -e ".[analysis]"'


def missing_dependencies() -> list[str]:
    """Noms de distribution des bibliotheques d'analyse absentes."""
    return missing_distributions(ANALYSIS_DEPENDENCIES)


def dependencies_available() -> bool:
    """Vrai si tout l'extra `analysis` est installe."""
    return not missing_dependencies()


def require_deps() -> None:
    """Verifie l'extra `analysis`, ou explique comment l'installer.

    Appele par les outils qui calculent reellement, jamais par
    `analysis_status` : c'est justement son role de pouvoir repondre quand rien
    n'est installe.
    """
    require_extra(
        missing_dependencies(),
        module_label="Le module d'analyse",
        install_command=INSTALL_COMMAND,
        others="Les quatre autres familles d'outils fonctionnent sans.",
    )


__all__ = [
    "ANALYSIS_DEPENDENCIES",
    "INSTALL_COMMAND",
    "RUN_ID_PATTERN",
    "RunInfo",
    "ScratchSpace",
    "dependencies_available",
    "missing_dependencies",
    "require_deps",
]
