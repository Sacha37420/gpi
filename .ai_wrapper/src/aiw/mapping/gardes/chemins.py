"""Garde n3 (to_do §2.2) : aucun chemin sans gardien, aucun travail dans le projet.

« Parcours de l'arbre syntaxique du paquet : aucun `open`, `Path.write_*`,
`tempfile.*`, ni appel de bibliotheque prenant un chemin, qui ne passe par le
`resolve()` d'un gardien. Et le dossier de travail se resout hors du dossier
du projet ; quand le perimetre autorise contient le projet, le module
**alerte** au lieu de se taire (§4.1.3). »

Deux verificateurs independants :

- `verifier_fichier()` / `verifier_paquet()` — parcours AST, pour la premiere
  moitie. `tempfile.*` est refuse **sans condition** (aucun usage legitime
  dans ce paquet — la racine du temporaire est deja fournie par un
  `ScratchGuard`/dossier de service, jamais reconstruite a la main). Les
  autres appels risques (`open`, `Path.write_*`, `shutil.*`) sont refuses
  **sauf** si leur cible provient, dans la meme fonction, d'un nom assigne
  depuis un appel `.resolve(...)` — la seule preuve de gardien que l'analyse
  statique peut etablir sans executer le code.

- `alerte_si_perimetre_contient_projet()` — pour la seconde moitie (§4.1.3),
  reutilisee par la future implementation du lot 1 (le deplacement du
  dossier de travail cartographique, arbitrage n6). Elle est ecrite et
  testee ici, avant que ce dossier de travail existe reellement, sur le
  meme principe que le reste du lot 0 : l'infrastructure avant le
  traitement.
"""

from __future__ import annotations

import ast
from pathlib import Path

from ...security.paths import is_within

#: Ces appels ne se justifient jamais dans ce paquet, quel que soit leur
#: argument : la racine d'un temporaire est fournie par un `ScratchGuard`
#: (ou, pour le dossier de travail deplace, un `WorkspaceGuard.internal_dir()`
#: -- lot 1), jamais reconstruite avec `tempfile`.
_APPELS_TEMPFILE_INTERDITS = frozenset(
    {"mkdtemp", "mkstemp", "NamedTemporaryFile", "TemporaryDirectory", "TemporaryFile"}
)

#: Ces methodes/appels prennent un chemin et ecrivent, deplacent ou
#: suppriment -- ils ne sont admis que sur un nom deja garde (voir
#: `_noms_gardes_dans` ci-dessous). Sans collision connue dans les
#: bibliotheques que ce depot emploie (pandas, geopandas, shapely, rasterio,
#: pyproj) : flaguees des que leur receveur n'est pas garde, sans condition
#: supplementaire.
_METHODES_ECRITURE_SANS_AMBIGUITE = frozenset(
    {"write_text", "write_bytes", "unlink", "rmdir", "mkdir"}
)
#: Ces deux noms collisionnent avec des methodes homonymes qui n'ont rien a
#: voir avec un chemin -- `DataFrame.rename()`, `Series.replace()` /
#: `DataFrame.replace()` (pandas/geopandas). Faux positif reel trouve en
#: appliquant la garde au lot 2 : `aires.replace(0, np.nan)` (une Series,
#: dans `densite`) n'est pas `Path.replace()`, et etait pourtant flague au
#: seul nom de methode -- meme defaut que `frame.copy()` confondu avec
#: `shutil.copy()`. Elles ne sont donc retenues que si le receveur porte une
#: preuve syntaxique d'etre un chemin construit directement (un appel
#: `Path(...)` dans la meme expression) : un chemin deja garde ne les
#: declenche jamais (verifie avant `_ecriture_suspecte`), et un receveur sans
#: cette preuve est traite comme une structure de donnees plutot que comme
#: un chemin non garde -- au prix, assume, de ne plus detecter un
#: `.rename()`/`.replace()` sur un chemin construit ailleurs et simplement
#: passe en parametre : la meme ambiguite que pour un nom qui ne serait ni
#: garde ni visiblement un `Path`.
_METHODES_ECRITURE_AMBIGUES = frozenset({"rename", "replace"})
_METHODES_ECRITURE = _METHODES_ECRITURE_SANS_AMBIGUITE | _METHODES_ECRITURE_AMBIGUES
_APPELS_SHUTIL = frozenset({"copy", "copy2", "copyfile", "copytree", "move", "rmtree"})


def _contient_construction_de_chemin(expr: ast.AST) -> bool:
    """Vrai si `expr` contient un appel `Path(...)` ou `pathlib.Path(...)`.

    Seule preuve syntaxique, sans executer le code, qu'un receveur ambigu
    (`.replace()`, `.rename()`) est probablement un chemin construit
    directement -- donc hors de portee d'un gardien -- plutot qu'une
    structure de donnees (DataFrame, Series) qui porte la meme methode.
    """
    for noeud in ast.walk(expr):
        if not isinstance(noeud, ast.Call):
            continue
        fonc = noeud.func
        if isinstance(fonc, ast.Name) and fonc.id == "Path":
            return True
        if isinstance(fonc, ast.Attribute) and fonc.attr == "Path":
            return True
    return False


def _ecriture_suspecte(attr: str, receveur: ast.AST, *, garde: bool) -> bool:
    """Vrai si `.attr()` doit etre signale comme une ecriture non gardee."""
    if garde:
        return False
    if attr in _METHODES_ECRITURE_SANS_AMBIGUITE:
        return True
    if attr in _METHODES_ECRITURE_AMBIGUES:
        return _contient_construction_de_chemin(receveur)
    return False


class _RapportFichier:
    def __init__(self, chemin: str) -> None:
        self.chemin = chemin
        self.manquements: list[str] = []

    def signaler(self, ligne: int, message: str) -> None:
        self.manquements.append(f"{self.chemin}:{ligne} : {message}")


def _noms_gardes_dans(fonction: ast.AST) -> set[str]:
    """Noms locaux assignes, dans `fonction`, depuis un appel `.resolve(...)`.

    Heuristique statique et non une preuve de flux de donnees complete : elle
    suffit a distinguer un chemin construit a partir d'un gardien (le seul
    idiome employe dans ce depot -- `guard.resolve(...)`, `scratch.resolve(...)`)
    d'un chemin construit a la main.
    """
    noms: set[str] = set()
    for noeud in ast.walk(fonction):
        if not isinstance(noeud, ast.Assign):
            continue
        valeur = noeud.value
        vient_d_un_resolve = (
            isinstance(valeur, ast.Call)
            and isinstance(valeur.func, ast.Attribute)
            and valeur.func.attr == "resolve"
        )
        if not vient_d_un_resolve:
            continue
        for cible in noeud.targets:
            if isinstance(cible, ast.Name):
                noms.add(cible.id)
    return noms


def _racine_du_call(expr: ast.AST) -> str | None:
    """Nom de variable racine d'une expression d'appel (`x.y.write_text(...)` -> `x`)."""
    while isinstance(expr, ast.Attribute):
        expr = expr.value
    if isinstance(expr, ast.Name):
        return expr.id
    return None


def _verifier_fonction(fonction: ast.AST, rapport: _RapportFichier) -> None:
    gardes = _noms_gardes_dans(fonction)
    for noeud in ast.walk(fonction):
        if not isinstance(noeud, ast.Call):
            continue
        fonc = noeud.func

        # `tempfile.<x>(...)` ou `from tempfile import x; x(...)` -- refuse
        # sans condition.
        if isinstance(fonc, ast.Attribute) and fonc.attr in _APPELS_TEMPFILE_INTERDITS:
            rapport.signaler(noeud.lineno, f"appel a tempfile.{fonc.attr}(), toujours refuse")
        elif isinstance(fonc, ast.Name) and fonc.id in _APPELS_TEMPFILE_INTERDITS:
            rapport.signaler(noeud.lineno, f"appel a {fonc.id}(), toujours refuse")

        # `open(...)` nu.
        if isinstance(fonc, ast.Name) and fonc.id == "open":
            rapport.signaler(noeud.lineno, "appel a open() nu, sans gardien identifiable")

        if isinstance(fonc, ast.Attribute):
            racine = _racine_du_call(fonc.value)
            garde = racine is not None and racine in gardes
            if _ecriture_suspecte(fonc.attr, fonc.value, garde=garde):
                rapport.signaler(
                    noeud.lineno,
                    f".{fonc.attr}() sur '{racine or '?'}', qui ne vient pas d'un "
                    "resolve() de gardien dans cette fonction",
                )
            # `shutil.copy(...)` seulement -- pas n'importe quel `.copy()`
            # (une DataFrame pandas/geopandas expose la meme methode, et la
            # confondre avec `shutil.copy` a ete un vrai faux positif de
            # cette garde, trouve en l'appliquant au lot 2).
            appelle_shutil = isinstance(fonc.value, ast.Name) and fonc.value.id == "shutil"
            if appelle_shutil and fonc.attr in _APPELS_SHUTIL and not garde:
                # shutil.copy(source, cible) : le premier argument compte
                # aussi -- une cible non gardee ecrit hors surveillance meme
                # si la source, elle, est gardee.
                cibles = [_racine_du_call(a) for a in noeud.args]
                if not any(c in gardes for c in cibles if c):
                    rapport.signaler(
                        noeud.lineno,
                        f"shutil.{fonc.attr}(...) sans argument identifiable comme "
                        "issu d'un resolve() de gardien",
                    )


def verifier_fichier(chemin: Path) -> list[str]:
    """Parcourt l'AST d'un fichier `.py` et rend ses manquements a la garde n3."""
    rapport = _RapportFichier(str(chemin))
    arbre = ast.parse(chemin.read_text(encoding="utf-8"), filename=str(chemin))
    for noeud in ast.walk(arbre):
        if isinstance(noeud, (ast.FunctionDef, ast.AsyncFunctionDef)):
            _verifier_fonction(noeud, rapport)
    return rapport.manquements


def verifier_paquet(racine: Path, *, exclus: tuple[str, ...] = ("gardes",)) -> list[str]:
    """Meme controle, sur tous les `.py` d'un paquet -- gardes exclues.

    Les modules de garde eux-memes (`gardes/`) manipulent l'AST et le texte
    d'autres fichiers par nature (ils *sont* l'outil d'introspection) : les
    exclure du controle qu'ils appliquent au reste evite un paradoxe sans
    affaiblir la portee reelle, qui est le code de traitement. `exclus` nomme
    les sous-dossiers ecartes ; `gardes` doit toujours en faire partie.
    """
    manquements: list[str] = []
    for chemin in sorted(racine.rglob("*.py")):
        if set(exclus) & set(chemin.relative_to(racine).parts):
            continue
        if chemin.name == "__init__.py" and chemin.stat().st_size < 200:
            continue  # docstring seul, rien a parcourir.
        manquements.extend(verifier_fichier(chemin))
    return manquements


def alerte_si_perimetre_contient_projet(
    dossier_travail: Path, project_dir: Path | None
) -> str | None:
    """Alerte fonctionnelle du §4.1.3 : rend un message si `dossier_travail`
    tombe dans `project_dir`, sinon `None`.

    `project_dir` absent (variable d'environnement `CLAUDE_PROJECT_DIR` non
    recue -- voir la synthese, §6 « le point NON VERIFIE le plus important »)
    n'est **pas** traite comme un risque confirme : c'est un etat
    indetermine, distinct du risque confirme et du cas sur. Rendre `None` ici
    laisse a l'appelant (lot 1) le choix du repli -- cette fonction ne fait
    que constater, elle ne decide pas de la politique.

    Le test qui porte sur `is_within(dossier_travail, project_dir)`, pas sur
    une comparaison grossiere des deux racines : la synthese (arbitrage n6)
    signale que la lecture litterale du to_do (« le perimetre autorise...
    contient le projet ») et le risque reel (le dossier de travail, lui,
    tombe dans le projet) peuvent diverger selon l'imbrication exacte des
    deux dossiers.
    """
    if project_dir is None:
        return None
    if is_within(dossier_travail, project_dir):
        return (
            f"Le dossier de travail cartographique ({dossier_travail}) se trouve dans "
            f"le dossier du projet ({project_dir}) : les outils fichiers natifs "
            "(Read/Write/Edit/Glob/Grep) peuvent l'atteindre hors de la passerelle et "
            "hors du journal d'audit."
        )
    return None
