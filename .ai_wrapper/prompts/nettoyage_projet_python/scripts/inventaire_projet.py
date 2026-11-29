#!/usr/bin/env python3
"""Inventaire statique d'un projet Python -- rien n'est importe ni execute.

Trois questions, dans cet ordre :

1. Quels fichiers sont des points d'entree independants (un bloc
   ``if __name__ == "__main__":`` en tete de fichier) -- et, separement,
   quels fichiers executent du code au niveau module SANS ce bloc (style non
   conventionnel mais reel : rien ne garantit qu'un script soit ecrit dans les
   regles) ?
2. Quelles dependances externes le code importe-t-il reellement, et
   correspondent-elles a ce qui est declare (requirements*.txt ou
   pyproject.toml) ?
3. Quels blocs de code (fonctions, classes de premier niveau) se retrouvent,
   identiques une fois normalises, dans plusieurs fichiers ?

Usage :
    python inventaire_projet.py [racine] [--ignorer DOSSIER ...]

``racine`` est relatif au repertoire d'execution ('.' par defaut). Rien du
projet analyse n'est importe ni execute : tout passe par le module ``ast``.
Le rapport est ecrit sur la sortie standard, en sections marquees. Deux
niveaux : [!!] merite une action ou une correction, [--] merite une
verification manuelle (le script ne peut pas trancher seul). Une ligne sans
marque est un simple inventaire.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import re
import sys
from pathlib import Path

#: Dossiers jamais consideres comme du code du projet. Ne contient pas
#: "scripts" : c'est souvent la que vivent deja les points d'entree qu'on
#: cherche a inventorier -- l'etape de reorganisation, elle, verifie si ce
#: dossier existe avant d'y ecrire quoi que ce soit.
DOSSIERS_IGNORES_PAR_DEFAUT = {
    ".git", ".hg", ".svn", "__pycache__", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".tox", ".venv", "venv", "env", ".env", "build", "dist",
    "node_modules",
}

FICHIERS_DEPENDANCES = ["requirements.txt", "requirements-dev.txt", "requirements-test.txt"]

#: Utilisee seulement si ``sys.stdlib_module_names`` n'existe pas (Python < 3.10).
#: Volontairement incomplete -- un avertissement le dit dans le rapport.
FALLBACK_STDLIB = {
    "abc", "argparse", "array", "ast", "asyncio", "base64", "bisect",
    "builtins", "calendar", "collections", "concurrent", "configparser",
    "contextlib", "copy", "csv", "dataclasses", "datetime", "decimal",
    "difflib", "dis", "email", "enum", "errno", "functools", "gc", "getpass",
    "glob", "gzip", "hashlib", "heapq", "hmac", "html", "http", "importlib",
    "inspect", "io", "ipaddress", "itertools", "json", "logging", "math",
    "multiprocessing", "operator", "os", "pathlib", "pickle", "platform",
    "pprint", "queue", "random", "re", "sched", "secrets", "shlex", "shutil",
    "signal", "site", "socket", "sqlite3", "ssl", "stat", "statistics",
    "string", "struct", "subprocess", "sys", "tempfile", "textwrap",
    "threading", "time", "tkinter", "traceback", "types", "typing",
    "unicodedata", "unittest", "urllib", "uuid", "venv", "warnings",
    "weakref", "xml", "zipfile", "zoneinfo",
}


def stdlib_modules() -> tuple[set[str], bool]:
    """Renvoie (noms, complet). ``complet`` est faux sur la liste figee de repli."""
    noms = getattr(sys, "stdlib_module_names", None)
    if noms:
        return set(noms), True
    return set(FALLBACK_STDLIB), False


def normaliser_nom_paquet(nom: str) -> str:
    return nom.strip().lower().replace("_", "-")


def iterer_fichiers_python(racine: Path, ignores: set[str]):
    for chemin in sorted(racine.rglob("*.py")):
        relatif = chemin.relative_to(racine)
        if any(part in ignores for part in relatif.parts[:-1]):
            continue
        yield chemin


def module_local(chemin: Path, racine: Path) -> str:
    relatif = chemin.relative_to(racine).with_suffix("")
    parts = list(relatif.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts) if parts else relatif.name


def _est_garde_main(noeud: ast.If) -> bool:
    dump = ast.dump(noeud.test)
    return "__name__" in dump and "__main__" in dump


def _empreinte(noeud: ast.AST) -> str | None:
    try:
        canonique = ast.unparse(noeud)  # type: ignore[attr-defined]
    except AttributeError:
        return None
    return hashlib.sha256(canonique.encode("utf-8")).hexdigest()[:12]


#: Statements de premier niveau qui ne prouvent rien : une bibliotheque en
#: contient tout autant qu'un script. Volontairement large -- y compris
#: `If` (un `if TYPE_CHECKING:` ou un import conditionnel par plateforme est
#: courant et legitime) et `Try` (import defensif) -- pour ne signaler que ce
#: qui est vraiment revelateur, quitte a manquer un cas rare. Le `If` qui EST
#: la garde `__main__` est ecarte avant d'atteindre ce test, pas ici.
_DECLARATIF = (
    ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef,
    ast.ClassDef, ast.Assign, ast.AnnAssign, ast.AugAssign, ast.Pass,
    ast.Try, ast.If,
)


def _est_docstring(noeud: ast.Expr) -> bool:
    return isinstance(noeud.value, ast.Constant) and isinstance(noeud.value.value, str)


def _importe_ailleurs(cible: "Analyse", toutes: list) -> list[str]:
    """Fichiers qui importent `cible` -- indice textuel, jamais une preuve."""
    nom_court = cible.module.split(".")[-1]
    return sorted(
        {
            autre.relatif
            for autre in toutes
            if autre is not cible
            and (
                cible.module in autre.imports_racines
                or nom_court in autre.imports_racines
                or nom_court in autre.imports_noms
            )
        }
    )


class Analyse:
    def __init__(self, chemin: Path, racine: Path):
        self.chemin = chemin
        self.relatif = str(chemin.relative_to(racine)).replace("\\", "/")
        self.module = module_local(chemin, racine)
        self.erreur: str | None = None
        self.a_un_point_entree = False
        #: (ligne, nature du statement) du premier indice d'execution au
        #: niveau module trouve HORS de la garde `__main__` -- `None` si le
        #: fichier ne contient que des statements declaratifs.
        self.action_hors_garde: tuple[int, str] | None = None
        #: Racines de chaque `import x.y` -- sert au diagnostic des dependances.
        self.imports_racines: set[str] = set()
        #: Noms importes via `from x import nom` -- sert a detecter si un
        #: script est aussi utilise comme bibliotheque ailleurs.
        self.imports_noms: set[str] = set()
        self.definitions: list[tuple[str, str, int, str]] = []  # (genre, nom, ligne, empreinte)

    def analyser(self) -> None:
        try:
            source = self.chemin.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError) as exc:
            self.erreur = f"illisible ({exc})"
            return
        try:
            arbre = ast.parse(source, filename=self.relatif)
        except SyntaxError as exc:
            self.erreur = f"erreur de syntaxe ligne {exc.lineno} : {exc.msg}"
            return

        for noeud in ast.walk(arbre):
            if isinstance(noeud, ast.Import):
                for alias in noeud.names:
                    self.imports_racines.add(alias.name.split(".")[0])
            elif isinstance(noeud, ast.ImportFrom):
                if noeud.level == 0 and noeud.module:
                    self.imports_racines.add(noeud.module.split(".")[0])
                for alias in noeud.names:
                    if alias.name != "*":
                        self.imports_noms.add(alias.name)

        for noeud in arbre.body:
            if isinstance(noeud, ast.If) and _est_garde_main(noeud):
                self.a_un_point_entree = True
                continue  # la garde elle-meme ne compte pas comme une "action"

            if isinstance(noeud, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                empreinte = _empreinte(noeud)
                if empreinte:
                    genre = "classe" if isinstance(noeud, ast.ClassDef) else "fonction"
                    self.definitions.append((genre, noeud.name, noeud.lineno, empreinte))
                continue

            if self.action_hors_garde is not None:
                continue  # le premier indice suffit, inutile de tout lister
            if isinstance(noeud, ast.Expr):
                if not _est_docstring(noeud):
                    self.action_hors_garde = (noeud.lineno, "appel ou expression au niveau module")
            elif not isinstance(noeud, _DECLARATIF):
                self.action_hors_garde = (noeud.lineno, type(noeud).__name__)


def lire_requirements(racine: Path) -> tuple[set[str], list[str]]:
    trouves: list[str] = []
    noms: set[str] = set()
    for nom_fichier in FICHIERS_DEPENDANCES:
        chemin = racine / nom_fichier
        if not chemin.exists():
            continue
        trouves.append(nom_fichier)
        for ligne in chemin.read_text(encoding="utf-8", errors="replace").splitlines():
            ligne = ligne.strip()
            if not ligne or ligne.startswith("#") or ligne.startswith("-"):
                continue
            nom = re.split(r"[<>=!~\[; ]", ligne, maxsplit=1)[0].strip()
            if nom:
                noms.add(normaliser_nom_paquet(nom))
    return noms, trouves


def lire_pyproject(racine: Path) -> tuple[set[str], list[str]]:
    chemin = racine / "pyproject.toml"
    if not chemin.exists():
        return set(), []
    try:
        import tomllib
    except ModuleNotFoundError:
        return set(), ["pyproject.toml (present, NON LU -- tomllib absent sur cet interpreteur)"]
    try:
        data = tomllib.loads(chemin.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - on rapporte, on ne fait pas planter l'inventaire
        return set(), [f"pyproject.toml (present, illisible : {exc})"]

    noms: set[str] = set()

    def _ajouter_specs(specs):
        for dep in specs or []:
            nom = re.split(r"[<>=!~\[; ]", dep, maxsplit=1)[0].strip()
            if nom:
                noms.add(normaliser_nom_paquet(nom))

    projet = data.get("project", {}) or {}
    _ajouter_specs(projet.get("dependencies"))
    for groupe in (projet.get("optional-dependencies", {}) or {}).values():
        _ajouter_specs(groupe)

    poetry_deps = (data.get("tool", {}) or {}).get("poetry", {}).get("dependencies", {}) or {}
    for nom in poetry_deps:
        if nom.lower() != "python":
            noms.add(normaliser_nom_paquet(nom))

    return noms, ["pyproject.toml"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("racine", nargs="?", default=".", help="Dossier du projet a analyser.")
    parser.add_argument("--ignorer", nargs="*", default=[], help="Dossiers supplementaires a exclure.")
    args = parser.parse_args()

    racine = Path(args.racine).resolve()
    if not racine.is_dir():
        print(f"[!!] '{racine}' n'est pas un dossier.")
        sys.exit(1)
    ignores = set(DOSSIERS_IGNORES_PAR_DEFAUT) | set(args.ignorer)

    fichiers = list(iterer_fichiers_python(racine, ignores))
    if not fichiers:
        print(f"Aucun fichier .py trouve sous {racine}.")
        return

    analyses: list[Analyse] = []
    for chemin in fichiers:
        a = Analyse(chemin, racine)
        a.analyser()
        analyses.append(a)

    print(f"=== {len(fichiers)} FICHIER(S) PYTHON SOUS {racine} ===\n")

    en_erreur = [a for a in analyses if a.erreur]
    if en_erreur:
        print("=== FICHIERS ILLISIBLES (exclus du reste de l'analyse) ===")
        for a in en_erreur:
            print(f"[!!] {a.relatif} : {a.erreur}")
        print()

    valides = [a for a in analyses if not a.erreur]

    # --- points d'entree confirmes --------------------------------------------
    print("=== POINTS D'ENTREE (garde \"if __name__ == '__main__':\") ===")
    points_entree = [a for a in valides if a.a_un_point_entree]
    if not points_entree:
        print("Aucun bloc \"if __name__ == '__main__':\" trouve.")
    for a in points_entree:
        importe_ailleurs = _importe_ailleurs(a, valides)
        if importe_ailleurs:
            print(
                f"[--] {a.relatif} : point d'entree, mais aussi importe (indice textuel, "
                f"a confirmer a la main) par {', '.join(importe_ailleurs)} -- sert peut-etre "
                "aussi de bibliotheque"
            )
        else:
            print(f"{a.relatif} : point d'entree independant")
    print()

    # --- points d'entree sans garde, heuristique ------------------------------
    print("=== POINTS D'ENTREE SANS GARDE, HEURISTIQUE (a confirmer un par un) ===")
    print("Fichiers qui executent quelque chose au niveau module sans bloc")
    print("\"if __name__ == '__main__':\" -- style non conventionnel, pas forcement un bug.")
    sans_garde = [a for a in valides if not a.a_un_point_entree and a.action_hors_garde]
    if not sans_garde:
        print("Aucun indice de ce genre trouve.")
    for a in sans_garde:
        ligne, nature = a.action_hors_garde  # type: ignore[misc]
        importe_ailleurs = _importe_ailleurs(a, valides)
        if importe_ailleurs:
            print(
                f"[!!] {a.relatif}:{ligne} ({nature}) : execute du code au niveau module SANS "
                f"garde, ET est importe par {', '.join(importe_ailleurs)} -- l'import "
                "declenchera cette execution, presque toujours involontaire"
            )
        else:
            print(
                f"[--] {a.relatif}:{ligne} ({nature}) : execute du code au niveau module sans "
                "garde -- probablement un script lance directement ; confirme en lisant le "
                "fichier avant de lui fabriquer un script d'execution a l'etape 1"
            )
    print()

    # --- dependances ----------------------------------------------------------
    print("=== DEPENDANCES ===")
    stdlib, complet = stdlib_modules()
    if not complet:
        print("[--] liste de la bibliotheque standard figee (Python < 3.10 detecte sur "
              "l'interpreteur qui execute CET inventaire) : peut manquer des modules recents")

    if sys.version_info < (3, 9):
        print("[--] ast.unparse indisponible sur cet interpreteur (Python < 3.9) : "
              "la section CENTRALISATION ci-dessous sera vide")

    noms_locaux = {a.module.split(".")[0] for a in valides}
    for item in racine.iterdir():
        if item.is_dir() and (item / "__init__.py").exists():
            noms_locaux.add(item.name)

    importes: set[str] = set()
    for a in valides:
        importes |= a.imports_racines
    externes = {n for n in importes if n not in stdlib and n not in noms_locaux}

    declares_req, fichiers_req = lire_requirements(racine)
    declares_pyproject, fichiers_pyproject = lire_pyproject(racine)
    declares = declares_req | declares_pyproject
    fichiers_declares = fichiers_req + fichiers_pyproject

    if fichiers_declares:
        print(f"fichier(s) de dependances trouve(s) : {', '.join(fichiers_declares)}")
    else:
        print("[!!] aucun fichier de dependances trouve (ni requirements*.txt, ni pyproject.toml)")

    non_declares = sorted(n for n in externes if normaliser_nom_paquet(n) not in declares)
    if non_declares:
        print(f"[!!] importe(s) dans le code mais non declare(s) : {', '.join(non_declares)}")

    if declares:
        externes_normalises = {normaliser_nom_paquet(n) for n in externes}
        jamais_importes = sorted(declares - externes_normalises)
        if jamais_importes:
            print(
                "[--] declare(s) mais jamais importe(s) directement (a verifier a la main -- "
                "un import dynamique, un usage en ligne de commande ou un outil de dev ne se "
                f"voit pas ici) : {', '.join(jamais_importes)}"
            )
    print()

    # --- centralisation -------------------------------------------------------
    print("=== CENTRALISATION POSSIBLE (fonctions/classes de premier niveau) ===")
    par_empreinte: dict[str, list[tuple[str, str, str, int]]] = {}
    par_nom: dict[tuple[str, str], list[tuple[str, int, str]]] = {}
    for a in valides:
        for genre, nom, ligne, empreinte in a.definitions:
            par_empreinte.setdefault(empreinte, []).append((a.relatif, genre, nom, ligne))
            par_nom.setdefault((genre, nom), []).append((a.relatif, ligne, empreinte))

    rien = True
    for occurrences in par_empreinte.values():
        fichiers_distincts = {o[0] for o in occurrences}
        if len(fichiers_distincts) >= 2:
            rien = False
            genre = occurrences[0][1]
            lieux = ", ".join(f"{f}:{l} ({n})" for f, g, n, l in occurrences)
            print(f"[!!] {genre} identique une fois normalisee, dans : {lieux}")

    for (genre, nom), occurrences in par_nom.items():
        fichiers_distincts = {o[0] for o in occurrences}
        empreintes_distinctes = {o[2] for o in occurrences}
        if len(fichiers_distincts) >= 2 and len(empreintes_distinctes) >= 2:
            rien = False
            lieux = ", ".join(f"{f}:{l}" for f, l, _ in occurrences)
            print(f"[--] {genre} '{nom}' definie a plusieurs endroits, corps different : {lieux}")

    if rien:
        print(
            "Aucune fonction ni classe de premier niveau ne se retrouve, identique ou "
            "homonyme, dans plusieurs fichiers."
        )


if __name__ == "__main__":
    main()
