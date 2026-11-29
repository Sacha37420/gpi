"""Extras optionnels : constater leur absence sans jamais les importer.

Deux familles d'outils reposent sur des bibliotheques lourdes -- l'analyse de
donnees et la cartographie -- et aucune des deux n'a le droit d'empecher la
passerelle de demarrer. La regle est la meme des deux cotes : aucun import lourd
au niveau module, et un seul endroit ou l'absence est constatee, qui dit comment
y remedier.

Ce fichier tient ce seul endroit pour les deux, plutot que de laisser la meme
boucle et le meme message se recopier d'un paquet a l'autre.
"""

from __future__ import annotations

import importlib.util

from .errors import FeatureDisabled

#: (module importable, nom de distribution a installer). Les deux different
#: souvent -- scikit-learn s'importe `sklearn` -- et un message qui dirait
#: « sklearn absent » enverrait l'utilisateur vers un `pip install sklearn` qui
#: n'installe pas ce qu'il faut.
Dependencies = tuple[tuple[str, str], ...]


def missing_distributions(dependencies: Dependencies) -> list[str]:
    """Noms de distribution des bibliotheques absentes, dans l'ordre declare.

    Le test passe par `importlib.util.find_spec`, qui trouve le module sans
    l'importer : interroger la disponibilite de numpy ou de rasterio ne doit
    couter ni les quelques centaines de millisecondes de leur import, ni leur
    presence en memoire dans un serveur qui ne s'en servira jamais.
    """
    absents: list[str] = []
    for module, distribution in dependencies:
        try:
            found = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            # Paquet a moitie installe, ou deja importe sans specification :
            # dans le doute on le declare absent, l'utilisateur reinstallera.
            found = False
        if not found:
            absents.append(distribution)
    return absents


def require_extra(
    missing: list[str],
    *,
    module_label: str,
    install_command: str,
    others: str,
) -> None:
    """Refuse un calcul dont l'extra n'est pas installe, en disant quoi lancer.

    `others` rappelle ce qui continue de fonctionner sans : une famille
    indisponible ne doit pas laisser croire que la passerelle entiere est a
    terre. Appele par les outils qui calculent reellement, jamais par les outils
    d'etat -- c'est justement leur role de pouvoir repondre quand rien n'est
    installe.
    """
    if not missing:
        return
    raise FeatureDisabled(
        f"{module_label} demande des bibliotheques absentes : {', '.join(missing)}. "
        f"Installe-les avec `{install_command}`.",
        hint=(
            f"Demande a l'utilisateur de lancer `{install_command}` dans le depot "
            f"ai_wrapper, puis de relancer le serveur MCP. {others}"
        ),
    )


__all__ = ["Dependencies", "missing_distributions", "require_extra"]
