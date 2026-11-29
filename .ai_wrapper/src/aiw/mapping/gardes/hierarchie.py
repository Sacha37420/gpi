"""Garde n2 (to_do §2.2) : aucune sous-classe n'affaiblit un refus en silence.

« Aucune sous-classe ne redefinit une methode de refus sans appeler `super()`,
les methodes qui portent une garantie sont marquees comme telles, et aucune
methode a double souligne n'est atteignable depuis un outil. Le test parcourt
les classes reelles, pas une liste ecrite a la main. »

Le to_do (§3.3) le motive : « l'heritage est le seul mecanisme du langage qui
permette d'affaiblir une garde sans la toucher. Une sous-classe qui redefinit
`refuser_si_incoherent()` en ne faisant rien passe tous les tests de la classe
mere. »

Ce module fournit deux verificateurs, tous deux reutilises par
`tests/test_mapping_refonte_gardes.py` sur `objects.carte_classes()` (vide au
lot 0 — voir `objects.py`) **et** sur des classes fabriquees dans le test
lui-meme, pour prouver que le verificateur mord avant qu'aucune vraie classe
n'existe.
"""

from __future__ import annotations

import ast
import inspect
import re
from typing import Any

from .. import objects

#: Motif d'un attribut mangle par Python : `_NomClasse__quelquechose`. C'est
#: la forme exacte que porte un acces a une methode a double souligne depuis
#: l'exterieur de sa classe — un code qui l'ecrit litteralement contourne
#: delibrement le mangling, ce que le lexeur normal du langage ne permet pas
#: (voir §4.1.2 du to_do : « le prefixe est donc un mecanisme, pas une
#: convention »).
_ATTRIBUT_MANGLE = re.compile(r"^_[A-Za-z_][A-Za-z0-9_]*__[a-zA-Z][A-Za-z0-9_]*$")


def methodes_garanties(classe: type) -> dict[str, Any]:
    """Les methodes de `classe` marquees par `@objects.garantie`."""
    return {
        nom: membre
        for nom, membre in vars(classe).items()
        if callable(membre) and objects.est_garantie(membre)
    }


def _appelle_super(fonction: Any, nom_methode: str) -> bool:
    """Vrai si le corps de `fonction` contient un appel `super().<nom_methode>(...)`.

    Lecture du code source de la methode plutot que de son comportement a
    l'execution : c'est la seule facon de distinguer « appelle super() puis
    fait autre chose » de « ne l'appelle jamais », sans avoir a executer la
    methode avec des donnees fabriquees pour chaque cas.
    """
    try:
        source = inspect.getsource(fonction)
    except (OSError, TypeError):
        # Fonction sans source recuperable (ex. construite dynamiquement) :
        # ne peut pas etre prouvee conforme, donc traitee comme un manquement
        # par l'appelant plutot que silencieusement ignoree.
        return False
    arbre = ast.parse(_dedenter(source))
    for noeud in ast.walk(arbre):
        if not isinstance(noeud, ast.Call):
            continue
        fonc = noeud.func
        if not isinstance(fonc, ast.Attribute) or fonc.attr != nom_methode:
            continue
        cible = fonc.value
        if (
            isinstance(cible, ast.Call)
            and isinstance(cible.func, ast.Name)
            and cible.func.id == "super"
        ):
            return True
    return False


def _dedenter(source: str) -> str:
    """Retire l'indentation commune : `inspect.getsource` d'une methode
    rend un bloc indente, qu'`ast.parse` refuse tel quel."""
    lignes = source.splitlines()
    indents = [len(ligne) - len(ligne.lstrip()) for ligne in lignes if ligne.strip()]
    if not indents:
        return source
    marge = min(indents)
    return "\n".join(ligne[marge:] if ligne.strip() else ligne for ligne in lignes)


def verifier_appels_super(classes: tuple[type, ...]) -> list[str]:
    """Pour chaque classe fille d'une hierarchie donnee, verifie que toute
    methode marquee `@garantie` heritee et redefinie appelle `super()`.

    `classes` est parcouru dans l'ordre du MRO de chacune : une methode n'est
    controlee que si une classe **plus haute dans le meme tuple** la porte
    deja et l'a marquee.
    """
    manquements: list[str] = []
    for classe in classes:
        for parent in classe.__mro__[1:]:
            if parent not in classes:
                continue
            garanties_parent = methodes_garanties(parent)
            for nom, methode_parent in garanties_parent.items():
                methode_fille = vars(classe).get(nom)
                if methode_fille is None or methode_fille is methode_parent:
                    continue  # pas de redefinition : rien a verifier.
                if not _appelle_super(methode_fille, nom):
                    manquements.append(
                        f"{classe.__name__}.{nom} redefinit une methode garantie de "
                        f"{parent.__name__} sans appeler super().{nom}(...)"
                    )
    return manquements


def verifier_aucun_acces_mangle_hors_classe(fonctions: list[Any]) -> list[str]:
    """Verifie qu'aucune des `fonctions` (candidates a devenir un point d'entree
    MCP) n'accede a un attribut mangle (`_Classe__methode`) par son nom litteral.

    C'est la preuve structurelle de l'interdit n2 (§4.1.2) : une methode a
    double souligne n'est *atteignable* depuis un outil que si le code de
    l'outil ecrit le nom mangle en toutes lettres — ce que ce controle refuse.
    """
    manquements: list[str] = []
    for fonction in fonctions:
        try:
            source = inspect.getsource(fonction)
        except (OSError, TypeError):
            continue
        arbre = ast.parse(_dedenter(source))
        for noeud in ast.walk(arbre):
            if isinstance(noeud, ast.Attribute) and _ATTRIBUT_MANGLE.match(noeud.attr):
                manquements.append(
                    f"{getattr(fonction, '__qualname__', fonction)} accede a "
                    f".{noeud.attr}, un attribut mangle -- une methode a double "
                    "souligne ne doit jamais etre nommee ainsi hors de sa classe"
                )
            if isinstance(noeud, ast.Name) and _ATTRIBUT_MANGLE.match(noeud.id):
                manquements.append(
                    f"{getattr(fonction, '__qualname__', fonction)} reference "
                    f"{noeud.id}, un nom mangle"
                )
    return manquements
