"""Confinement des chemins aux dossiers temporaires des modules de calcul.

Le module d'analyse ecrit beaucoup, et sans validation : jeux de donnees
normalises, figures, journaux de recherche de modele. Le module cartographique
fait de meme : reponses brutes des services, couches converties, apercus.
Ouvrir une fenetre pour chacun de ces fichiers n'aurait aucun sens --
l'utilisateur cliquerait sans lire, ce qui est pire que de ne pas demander.

La regle du depot n'est pas levee pour autant. Elle dit qu'aucun chemin
n'atteint le systeme de fichiers sans passer par le `resolve()` d'un gardien,
et non que ce gardien est forcement `WorkspaceGuard`. Ce fichier fournit les
autres : memes refus, autre racine, et une racine qui ne peut pas se trouver
dans le dossier de l'utilisateur.

Un gardien par temporaire -- ils sont **cinq** : analyse, cartographie,
transcriptions, figures, PDF fabriques -- et **ils s'ignorent**. Aucun chemin
d'une execution d'analyse ne se resout dans le temporaire cartographique, ni
l'inverse, et un test echoue si l'un des paquets nomme la racine d'un autre. Une
donnee qui passe d'un module a l'autre passe par le dossier autorise, donc sous
le regard de l'utilisateur -- comme toute donnee qui change de mains.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from ..errors import ConfigError, PathOutsideWorkspace
from .paths import confine, display_relative, is_within, same_path

#: Nom de la zone dans les messages d'erreur (voir `paths.DEFAULT_ZONE`).
SCRATCH_ZONE = "dossier temporaire d'analyse"

#: Marche a suivre attachee aux refus du temporaire. Pointer vers
#: `workspace_status` n'aurait pas de sens ici : le temporaire n'y figure pas.
SCRATCH_HINT = (
    "Les chemins du module d'analyse sont relatifs a une execution du dossier "
    "temporaire. Appelle analysis_status pour connaitre sa racine et les "
    "executions vivantes."
)

#: Les memes, pour le temporaire du module cartographique. Deux zones distinctes
#: veulent deux libelles distincts : un refus doit dire lequel des perimetres
#: vient d'etre franchi, sinon l'agent cherche du mauvais cote.
MAPPING_SCRATCH_ZONE = "dossier temporaire cartographique"

MAPPING_SCRATCH_HINT = (
    "Les chemins du module cartographique sont relatifs a une execution du "
    "dossier temporaire. Appelle map_status pour connaitre sa racine et les "
    "executions vivantes."
)

#: Les memes, pour le temporaire des transcriptions. Troisieme zone, troisieme
#: libelle : un refus doit toujours dire lequel des perimetres vient d'etre
#: franchi.
PDF_SCRATCH_ZONE = "dossier temporaire des transcriptions"

PDF_SCRATCH_HINT = (
    "Les chemins du module PDF sont relatifs a une execution du dossier "
    "temporaire. Appelle pdf_status pour connaitre sa racine et les "
    "transcriptions encore en cache."
)

#: Les memes, pour le temporaire des figures. Quatrieme zone, quatrieme libelle :
#: un refus doit toujours dire lequel des perimetres vient d'etre franchi.
GRAPHICS_SCRATCH_ZONE = "dossier temporaire des figures"

GRAPHICS_SCRATCH_HINT = (
    "Les chemins du module de figures sont relatifs a une execution du dossier "
    "temporaire. Appelle figure_status pour connaitre sa racine et les "
    "executions vivantes."
)

#: Les memes, pour le temporaire des PDF fabriques. Cinquieme zone, cinquieme
#: libelle. Celui-ci merite une attention que les quatre autres n'exigeaient
#: pas : sa racine (`<AIW_HOME>/pdfdoc`) **voisine** avec celle des
#: transcriptions (`<AIW_HOME>/pdf`), dont elle est un prefixe de chaine. Le
#: confinement compare des composants de chemin et non des prefixes, donc les
#: deux zones restent disjointes -- mais un libelle commun ferait chercher du
#: mauvais cote celui qui vient de franchir l'une des deux.
PDFDOC_SCRATCH_ZONE = "dossier temporaire des PDF fabriques"

PDFDOC_SCRATCH_HINT = (
    "Les chemins du module de fabrication de PDF sont relatifs a une execution "
    "du dossier temporaire. Appelle pdfdoc_status pour connaitre sa racine et "
    "les executions vivantes. Attention : ce temporaire n'est pas celui des "
    "transcriptions, qui appartient a la famille pdf_*."
)


class ScratchGuard:
    """Confine les chemins au dossier temporaire d'un module de calcul."""

    def __init__(
        self,
        root: Path | str,
        workspace_root: Path | str | None = None,
        *,
        zone: str = SCRATCH_ZONE,
        hint: str = SCRATCH_HINT,
    ) -> None:
        """Prepare la racine du temporaire, et refuse qu'elle touche l'espace de travail.

        `workspace_root` est facultatif parce que le temporaire doit pouvoir
        etre purge au demarrage, avant meme qu'un dossier ait ete choisi. Quand
        il est fourni, les deux zones doivent etre disjointes **dans les deux
        sens** :

        * une racine temporaire *dans* l'espace de travail ferait atterrir des
          ecritures non validees dans la zone de l'utilisateur en se faisant
          passer pour du temporaire -- c'est le raisonnement de
          `Config.validate()` sur le fichier de configuration ;
        * un espace de travail *dans* la racine temporaire ferait l'inverse :
          la purge, qui supprime sans rien demander, emporterait les fichiers de
          l'utilisateur.

        `zone` et `hint` nomment le temporaire dans les refus : c'est ce qui
        distingue le temporaire d'analyse du temporaire cartographique dans un
        message d'erreur, la ou un libelle commun laisserait chercher.
        """
        resolved = Path(os.path.realpath(os.path.expanduser(str(root))))

        if workspace_root:
            workspace = Path(os.path.realpath(os.path.expanduser(str(workspace_root))))
            if is_within(resolved, workspace):
                raise ConfigError(
                    f"Le {zone} ({resolved}) se trouve dans le dossier "
                    f"autorise ({workspace}). Le module y ecrirait sans validation, dans "
                    "la zone meme de l'utilisateur. Deplace le repertoire d'etat "
                    "(variable AIW_HOME) ou choisis un autre dossier de travail."
                )
            if is_within(workspace, resolved):
                raise ConfigError(
                    f"Le dossier autorise ({workspace}) se trouve dans le "
                    f"{zone} ({resolved}). La purge du temporaire emporterait les "
                    "fichiers de l'utilisateur. Deplace le repertoire d'etat (variable "
                    "AIW_HOME) ou choisis un autre dossier de travail."
                )

        if resolved.exists() and not resolved.is_dir():
            raise ConfigError(
                f"Le {zone} ({resolved}) existe et n'est pas un dossier. "
                "Supprime ce fichier ou definis AIW_HOME ailleurs."
            )
        try:
            resolved.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ConfigError(
                f"Le {zone} n'a pas pu etre cree ({resolved}) : {exc}. "
                "Verifie les droits sur ce chemin ou definis AIW_HOME ailleurs."
            ) from exc

        self.root = resolved
        self.zone = zone
        self.hint = hint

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
        """Meme contrat que `WorkspaceGuard.resolve()`, sur la racine du temporaire."""
        return confine(
            raw,
            self.root,
            zone=self.zone,
            hint=self.hint,
            must_exist=must_exist,
            must_be_file=must_be_file,
            must_be_dir=must_be_dir,
            allowed_suffixes=allowed_suffixes,
        )

    # --------------------------------------------------------------------- confort

    def display(self, path: Path) -> str:
        """Chemin relatif a la racine du temporaire."""
        return display_relative(path, self.root)

    def ensure_parent(self, path: Path) -> None:
        """Cree le dossier parent, en restant confine."""
        parent = path.parent
        if not is_within(parent, self.root):
            raise PathOutsideWorkspace(
                f"Dossier parent hors du {self.zone} : {parent}", hint=self.hint
            )
        parent.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ suppression

    def purge(self, path: Path) -> int:
        """Supprime un chemin du temporaire. Renvoie les octets liberes.

        N'accepte qu'un `Path` -- typiquement celui que `resolve()` vient de
        rendre -- et refait le controle de confinement plutot que de faire
        confiance a l'appelant : une chaine venue de l'agent ne doit pas pouvoir
        arriver ici sans etre passee par la case resolution. La racine elle-meme
        est intouchable, sinon une purge malheureuse detruirait toutes les
        executions en cours d'un coup.
        """
        if not isinstance(path, Path):
            raise PathOutsideWorkspace(
                "purge() n'accepte qu'un chemin deja rendu par resolve(), pas une "
                "chaine brute. Resous d'abord le chemin.",
                hint=self.hint,
            )

        target = Path(os.path.realpath(path))
        if same_path(target, self.root):
            raise PathOutsideWorkspace(
                f"La racine du {self.zone} ne se supprime pas ({self.root}). "
                "Purge une execution precise.",
                hint=self.hint,
            )
        if not is_within(target, self.root):
            raise PathOutsideWorkspace(
                f"Chemin hors du {self.zone}, suppression refusee.\n"
                f"  demande  : {path}\n"
                f"  resolu   : {target}\n"
                f"  autorise : {self.root}",
                hint=self.hint,
            )

        if not target.exists():
            return 0

        freed = directory_size(target) if target.is_dir() else target.stat().st_size
        if target.is_dir():
            shutil.rmtree(target, ignore_errors=False)
        else:
            target.unlink()
        return freed


def directory_size(path: Path) -> int:
    """Taille cumulee des fichiers sous `path`, en octets.

    Le parcours part d'un chemin deja resolu : les descendants qu'il produit en
    heritent, ils ne sont pas reconstruits a la main.
    """
    total = 0
    for child in path.rglob("*"):
        try:
            if child.is_file():
                total += child.stat().st_size
        except OSError:
            # Fichier disparu ou illisible en cours de parcours : une taille
            # approchee vaut mieux qu'un diagnostic qui echoue.
            continue
    return total
