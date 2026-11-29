"""Confinement des chemins au dossier choisi par l'utilisateur.

Regle unique : *aucun* chemin manipule par un outil n'existe tant qu'il n'est
pas passe par le `resolve()` d'un gardien. La resolution est faite avec
`os.path.realpath`, donc apres deference des liens symboliques et des jonctions
NTFS -- un lien pose dans le dossier autorise et pointant ailleurs ne permet pas
de sortir.

Le coeur du confinement vit dans `confine()`, en dehors de `WorkspaceGuard` :
le module d'analyse a besoin d'un second gardien avec sa propre racine (voir
`security/scratch.py`), et deux copies de ces refus finiraient par diverger le
jour ou un nouveau cas d'evasion apparait.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from ..errors import PathOutsideWorkspace

#: Noms de peripheriques reserves sous Windows. `CON`, `NUL`, `COM1`... ouvrent
#: un peripherique et non un fichier, meme depuis un dossier autorise.
_WINDOWS_RESERVED = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)}
)

_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")

#: Sous-dossiers crees par le wrapper lui-meme dans l'espace de travail.
BACKUP_DIRNAME = ".aiw-backups"
DOWNLOAD_DIRNAME = ".aiw-downloads"

#: Libelle par defaut de la zone confinee dans les messages d'erreur. Il est
#: toujours precede de « du » ou « au » : le nom d'une zone doit donc etre un
#: masculin singulier commencant par une consonne.
DEFAULT_ZONE = "dossier autorise"


def is_within(candidate: Path | str, root: Path | str) -> bool:
    """Vrai si `candidate` est `root` ou un de ses descendants.

    La comparaison passe par `os.path.normcase` : sous Windows `C:\\Data` et
    `c:\\data` designent le meme dossier, et une comparaison sensible a la casse
    laisserait passer une evasion triviale.
    """
    c = os.path.normcase(os.path.normpath(str(candidate)))
    r = os.path.normcase(os.path.normpath(str(root)))
    if c == r:
        return True
    return c.startswith(r.rstrip(os.sep) + os.sep)


def same_path(a: Path | str, b: Path | str) -> bool:
    """Vrai si deux chemins designent la meme entree, casse Windows comprise."""
    return os.path.normcase(os.path.normpath(str(a))) == os.path.normcase(
        os.path.normpath(str(b))
    )


def reject_reserved_names(path: Path, *, zone: str = DEFAULT_ZONE) -> None:
    """Refuse les noms de peripheriques Windows, ou qu'ils apparaissent.

    Le controle porte sur *chaque* segment : `sous-dossier/COM1/x.txt` ouvre le
    port serie autant que `COM1` seul.
    """
    if os.name != "nt":
        return
    for part in path.parts:
        stem = part.split(".")[0].strip().lower()
        if stem in _WINDOWS_RESERVED:
            raise PathOutsideWorkspace(
                f"'{part}' est un nom de peripherique reserve sous Windows. "
                f"Choisis un autre nom dans le {zone}."
            )


def display_relative(path: Path, root: Path) -> str:
    """Chemin relatif a une racine, pour les messages et les dialogues."""
    try:
        return str(path.relative_to(root)).replace("\\", "/") or "."
    except ValueError:
        return str(path)


def confine(
    raw: str,
    root: Path,
    *,
    zone: str = DEFAULT_ZONE,
    hint: str | None = None,
    must_exist: bool = False,
    must_be_file: bool = False,
    must_be_dir: bool = False,
    allowed_suffixes: tuple[str, ...] | None = None,
) -> Path:
    """Transforme un chemin fourni par l'agent en `Path` absolu confine a `root`.

    Leve `PathOutsideWorkspace` a la moindre ambiguite. Un chemin relatif est
    interprete par rapport a `root`. `zone` nomme la racine dans les messages,
    et `hint` remplace la marche a suivre attachee a l'erreur : selon le
    gardien, ce n'est pas au meme endroit que l'agent doit aller regarder.
    """

    def refuse(message: str) -> PathOutsideWorkspace:
        return PathOutsideWorkspace(message, hint=hint)

    if not isinstance(raw, str) or not raw.strip():
        raise refuse("Chemin vide.")
    if "\x00" in raw:
        raise refuse("Chemin invalide (octet nul).")

    candidate = raw.strip()

    if _SCHEME_RE.match(candidate) or candidate.lower().startswith("file:"):
        raise refuse(
            f"Une URL n'est pas un chemin de fichier : {candidate!r}. "
            f"Donne un chemin relatif au {zone}."
        )
    if candidate.startswith("~"):
        # `~` designe le profil utilisateur, hors de la racine par construction.
        # Refuser plutot que d'etendre puis rejeter permet un message d'erreur
        # exploitable par l'agent.
        raise refuse(
            "Les chemins commencant par '~' sont refuses : ils designent le profil "
            f"utilisateur, hors du {zone}."
        )
    if candidate.startswith("\\\\") or candidate.startswith("//"):
        raise refuse("Les chemins reseau UNC sont refuses.")

    path = Path(candidate)
    if not path.is_absolute():
        path = root / path

    reject_reserved_names(path, zone=zone)

    resolved = Path(os.path.realpath(path))

    if not is_within(resolved, root):
        raise refuse(
            f"Chemin hors du {zone}.\n"
            f"  demande  : {raw}\n"
            f"  resolu   : {resolved}\n"
            f"  autorise : {root}"
        )

    shown = display_relative(resolved, root)
    if must_exist and not resolved.exists():
        raise refuse(f"Le fichier n'existe pas : {shown}")
    if must_be_file and resolved.exists() and not resolved.is_file():
        raise refuse(f"Ce chemin n'est pas un fichier : {shown}")
    if must_be_dir and resolved.exists() and not resolved.is_dir():
        raise refuse(f"Ce chemin n'est pas un dossier : {shown}")
    if allowed_suffixes and resolved.suffix.lower() not in allowed_suffixes:
        raise refuse(
            f"Extension refusee pour cet outil : {resolved.suffix or '(aucune)'}. "
            f"Attendu : {', '.join(allowed_suffixes)}"
        )
    return resolved


class WorkspaceGuard:
    """Valide les chemins par rapport a la racine autorisee."""

    def __init__(self, root: Path | str) -> None:
        resolved = Path(os.path.realpath(os.path.expanduser(str(root))))
        if not resolved.exists():
            raise PathOutsideWorkspace(
                f"Le dossier autorise n'existe pas : {resolved}. "
                "Refais la selection avec `aiw select-workspace`."
            )
        if not resolved.is_dir():
            raise PathOutsideWorkspace(f"Le dossier autorise n'est pas un dossier : {resolved}")
        self.root = resolved

    # ------------------------------------------------------------------ resolution

    def resolve(
        self,
        raw: str,
        *,
        must_exist: bool = False,
        must_be_file: bool = False,
        must_be_dir: bool = False,
        allowed_suffixes: tuple[str, ...] | None = None,
    ) -> Path:
        """Transforme un chemin fourni par l'agent en `Path` absolu et confine."""
        return confine(
            raw,
            self.root,
            must_exist=must_exist,
            must_be_file=must_be_file,
            must_be_dir=must_be_dir,
            allowed_suffixes=allowed_suffixes,
        )

    # --------------------------------------------------------------------- confort

    def display(self, path: Path) -> str:
        """Chemin relatif a la racine, pour les messages et les dialogues."""
        return display_relative(path, self.root)

    def ensure_parent(self, path: Path) -> None:
        """Cree le dossier parent, en restant confine."""
        parent = path.parent
        if not is_within(parent, self.root):
            raise PathOutsideWorkspace(f"Dossier parent hors zone autorisee : {parent}")
        parent.mkdir(parents=True, exist_ok=True)

    def internal_dir(self, name: str) -> Path:
        """Dossier de service du wrapper (sauvegardes, telechargements)."""
        target = self.root / name
        target.mkdir(parents=True, exist_ok=True)
        return target

    def list_dir(self, path: Path, *, limit: int = 500) -> list[dict[str, object]]:
        entries: list[dict[str, object]] = []
        for child in sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower())):
            if len(entries) >= limit:
                break
            try:
                stat = child.stat()
            except OSError:
                continue
            entries.append(
                {
                    "name": child.name,
                    "path": self.display(child),
                    "type": "dir" if child.is_dir() else "file",
                    "size_bytes": stat.st_size if child.is_file() else None,
                }
            )
        return entries
