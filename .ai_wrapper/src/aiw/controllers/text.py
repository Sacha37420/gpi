"""Ecriture de fichiers texte dans le dossier autorise.

Complement necessaire de `command_run` : la politique interdit le code inline
(`python -c`) et impose d'ecrire un script relisible puis de l'executer. Sans
outil d'ecriture texte, cette voie restait theorique.

Le contenu integral passe dans l'apercu de validation : c'est la seule garantie
que « le code doit etre relisible par l'utilisateur » soit autre chose qu'une
intention. Un fichier trop long pour l'apercu est refuse plutot que tronque --
approuver un texte qu'on n'a pas vu en entier ne veut rien dire.
"""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from ..errors import DocumentError
from ..security.paths import BACKUP_DIRNAME, WorkspaceGuard
from .excel import EXCEL_SUFFIXES, Preview, file_digest
from .word import WORD_SUFFIXES

#: Formats qui ont leurs propres outils : les ecrire en texte les corromprait.
REFUSED_SUFFIXES = EXCEL_SUFFIXES + WORD_SUFFIXES + (".pdf", ".zip", ".7z", ".png", ".jpg")

#: Au-dela, l'apercu cesse d'etre lisible et la validation, informee.
MAX_CONTENT_CHARS = 20_000


class TextController:
    """Ecriture de fichiers texte, toujours precedee d'un apercu integral."""

    def __init__(self, guard: WorkspaceGuard) -> None:
        self.guard = guard

    def _backup(self, path: Path) -> str | None:
        if not path.exists():
            return None
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = self.guard.internal_dir(BACKUP_DIRNAME) / f"{path.stem}-{stamp}{path.suffix}"
        shutil.copy2(path, target)
        return self.guard.display(target)

    def preview_write(self, path: str, content: str, *, append: bool) -> Preview:
        if len(content) > MAX_CONTENT_CHARS:
            raise DocumentError(
                f"Contenu de {len(content)} caracteres, au-dela des {MAX_CONTENT_CHARS} "
                "que l'apercu peut presenter. Decoupe l'ecriture en plusieurs fichiers : "
                "l'utilisateur doit pouvoir lire en entier ce qu'il approuve."
            )

        target = self.guard.resolve(path, must_exist=False)
        if target.suffix.lower() in REFUSED_SUFFIXES:
            raise DocumentError(
                f"Extension {target.suffix} refusee pour une ecriture texte. "
                "Utilise excel_create/excel_write ou word_create selon le format."
            )

        existe = target.exists()
        if append and not existe:
            append = False
        action = (
            "Ajouter du texte a la fin de" if append else
            ("REMPLACER le contenu de" if existe else "Creer")
        ) + f" {self.guard.display(target)}"

        details = [
            ("Fichier", self.guard.display(target)),
            ("Mode", "ajout en fin de fichier" if append else "ecriture complete"),
            ("Taille", f"{len(content)} caracteres, {content.count(chr(10)) + 1} ligne(s)"),
        ]
        if existe and not append:
            details.append(
                ("Attention", "le contenu actuel sera perdu (une sauvegarde est faite avant)")
            )

        return Preview(
            action=action,
            details=details,
            body=content,
            digest=file_digest(target),
            payload={"path": str(target), "content": content, "append": append},
        )

    def apply_write(self, preview: Preview) -> dict[str, Any]:
        target = Path(preview.payload["path"])
        content: str = preview.payload["content"]
        append: bool = preview.payload["append"]

        current = file_digest(target)
        if preview.digest != current:
            raise DocumentError(
                f"Le fichier {self.guard.display(target)} a change depuis l'apercu valide "
                "par l'utilisateur. L'ecriture est annulee : refais un apercu."
            )

        backup = self._backup(target)
        self.guard.ensure_parent(target)
        try:
            with target.open("a" if append else "w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)
        except PermissionError as exc:
            raise DocumentError(
                f"Ecriture impossible dans {self.guard.display(target)} : le fichier est "
                "probablement ouvert dans une autre application. Ferme-le et reessaie."
            ) from exc
        except Exception as exc:
            raise DocumentError(f"Echec de l'ecriture : {exc}") from exc

        return {
            "path": self.guard.display(target),
            "written_chars": len(content),
            "mode": "append" if append else "write",
            "backup": backup,
        }
