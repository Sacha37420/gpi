"""Reconnaitre un signalement deja depose.

Un depot qui recoit trois fois le meme signalement sous trois titres differents
ne se lit plus : le mainteneur passe son temps a rapprocher au lieu de corriger.
Et un agent est particulierement bien place pour produire ce genre de doublon --
il ne se souvient pas de la session precedente, et il reformule volontiers.

**Ce module ne decide rien.** Il classe des candidats et dit pourquoi chacun
ressemble. C'est le controleur qui refuse au-dela d'un seuil, et c'est la
fenetre de validation qui montre la liste a la personne : elle seule sait si
« lenteur de pptx_plan_run » et « pptx_plan_run met vingt secondes » sont le
meme sujet.

La mesure est volontairement rustique -- un indice de Jaccard sur les mots
significatifs du titre, releve par la categorie commune. Une mesure savante
serait moins previsible et pas plus juste : ce qui rattrape les cas que
celle-ci manque, c'est la liste montree a l'humain, pas un meilleur score.
"""

from __future__ import annotations

from typing import Any

from .catalog import mots_significatifs
from .gitlab import Issue

#: Au-dela, le controleur refuse de publier sans `force`. Choisi haut : le cout
#: d'un faux positif est un signalement legitime bloque, celui d'un faux negatif
#: un doublon de plus -- mais un refus mal fonde use la confiance plus vite
#: qu'un doublon.
SEUIL_DOUBLON = 0.6

#: Ce qu'ajoute une categorie commune. Deux titres qui se ressemblent a moitie
#: et portent la meme etiquette parlent tres probablement de la meme chose.
_BONUS_CATEGORIE = 0.15

#: En deca, le candidat n'est meme pas montre : il encombrerait la fenetre.
_SEUIL_AFFICHAGE = 0.25


def similarite(titre_a: str, titre_b: str) -> float:
    """Indice de Jaccard sur les mots significatifs. 0.0 a 1.0."""
    a = mots_significatifs(titre_a)
    b = mots_significatifs(titre_b)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def classer(
    candidats: list[Issue],
    titre: str,
    etiquette_categorie: str,
    *,
    limite: int = 5,
) -> list[dict[str, Any]]:
    """Les issues existantes qui ressemblent, de la plus proche a la moins.

    Chaque entree porte son score **et les mots qu'elle partage** : c'est ce
    qui permet a la personne de juger en une seconde, alors qu'un score seul
    demande de la confiance.
    """
    mots = mots_significatifs(titre)
    classes: list[dict[str, Any]] = []
    for issue in candidats:
        score = similarite(titre, issue.titre)
        meme_categorie = etiquette_categorie in issue.etiquettes
        if meme_categorie:
            score = min(1.0, score + _BONUS_CATEGORIE)
        if score < _SEUIL_AFFICHAGE:
            continue
        classes.append(
            {
                **issue.to_dict(),
                "score": round(score, 2),
                "meme_categorie": meme_categorie,
                "mots_communs": sorted(mots & mots_significatifs(issue.titre)),
            }
        )
    classes.sort(key=lambda entree: entree["score"], reverse=True)
    return classes[:limite]


def doublon(classes: list[dict[str, Any]], seuil: float = SEUIL_DOUBLON) -> dict[str, Any] | None:
    """Le candidat qui depasse le seuil, s'il y en a un. Le premier suffit."""
    for entree in classes:
        if entree["score"] >= seuil:
            return entree
    return None


def termes_de_recherche(titre: str, limite: int = 6) -> str:
    """Ce qu'on envoie au service pour aller chercher les candidats.

    Les mots significatifs du titre, pas le titre entier : la recherche de
    GitLab exige que **tous** les mots soient presents, et un titre complet ne
    trouve alors que lui-meme. Bornee, parce que la chaine part sur le reseau
    et qu'un signalement n'a pas a exporter une phrase de plus que necessaire.
    """
    mots = sorted(mots_significatifs(titre), key=len, reverse=True)
    return " ".join(mots[:limite])


__all__ = [
    "SEUIL_DOUBLON",
    "classer",
    "doublon",
    "similarite",
    "termes_de_recherche",
]
