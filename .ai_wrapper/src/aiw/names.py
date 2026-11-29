"""Noms exploitables par du code, sans jamais perdre le nom d'origine.

Deux modules de calcul recoivent des noms ecrits par des humains -- entetes de
colonnes d'un classeur, champs d'un shapefile -- et ont exactement le meme
besoin : un identifiant stable pour le code, et le nom d'origine conserve dans
le schema, parce que c'est lui que les rapports et les cartes affichent.

Ecrit ici une fois pour les deux, comme `runs.py` l'est pour les executions.
Deux copies auraient fini par diverger, et une divergence sur la normalisation
des noms ne se voit pas : elle se lit dans une jointure qui rend zero
correspondance, six mois plus tard.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any


def normalize_identifier(raw: Any, *, fallback: str = "colonne") -> str:
    """Identifiant en minuscules ASCII, `_` partout ailleurs.

    Le nom d'origine n'est pas perdu : le schema le conserve, et ce sont les
    rapports et les etiquettes de carte qui l'affichent. Le code, lui, ne veut
    manipuler ni `Debit (m3/h)` ni `INSEE_COM `.
    """
    texte = unicodedata.normalize("NFKD", str(raw))
    texte = "".join(c for c in texte if not unicodedata.combining(c))
    texte = texte.encode("ascii", "ignore").decode("ascii").lower()
    texte = re.sub(r"[^a-z0-9]+", "_", texte).strip("_")
    texte = re.sub(r"_+", "_", texte)
    if not texte:
        texte = fallback
    if texte[0].isdigit():
        texte = f"c_{texte}"
    return texte


def deduplicate(noms: list[str]) -> tuple[list[str], list[str]]:
    """Suffixe les collisions en `_2`, `_3`, et dit lesquelles ont ete touchees.

    La liste des collisions n'est pas decorative : deux champs distincts
    ramenes au meme nom, c'est une colonne qui en ecrase une autre. Le silence
    la ferait disparaitre sans trace.
    """
    vus: dict[str, int] = {}
    sortie: list[str] = []
    collisions: list[str] = []
    for nom in noms:
        if nom not in vus:
            vus[nom] = 1
            sortie.append(nom)
            continue
        vus[nom] += 1
        nouveau = f"{nom}_{vus[nom]}"
        while nouveau in vus:
            vus[nom] += 1
            nouveau = f"{nom}_{vus[nom]}"
        vus[nouveau] = 1
        sortie.append(nouveau)
        collisions.append(f"{nom} -> {nouveau}")
    return sortie, collisions


__all__ = ["deduplicate", "normalize_identifier"]
