"""Controleur des images : preparer une image **sans toucher a la source**.

Meme forme que les autres controleurs Office : `preview_*` calcule et montre,
`apply_*` ecrit, et les deux sont separes pour que la garantie soit verifiable
plutot que promise.

L'apercu de ce module a une particularite qui merite d'etre dite : il annonce
**ce que l'operation va perdre**. Une conversion en JPEG perd la transparence,
un cadrage au rapport ecarte un pourcentage de l'image, un redimensionnement a
deux dimensions deforme. Rien de tout cela ne leve d'erreur -- ce sont des
resultats parfaitement valides et parfaitement faux. Les afficher avant est la
seule occasion de les refuser.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..config import OfficeConfig
from ..errors import DocumentError, FeatureDisabled
from ..office import images as images_module
from ..security.paths import WorkspaceGuard
from .excel import Preview, file_digest

#: Extensions qu'on accepte **en entree**. Plus large que la sortie : on lit du
#: WebP et de l'AVIF precisement pour pouvoir les convertir.
SOURCES = (
    ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff",
    ".webp", ".avif", ".jp2", ".ico", ".ppm", ".tga",
)

#: Extensions ecrivables, deduites du catalogue plutot que recopiees -- une
#: liste recopiee finirait par diverger de celle qui decide.
SORTIES = tuple(f".{ext}" for ext in sorted(images_module.FORMATS_DE_SORTIE))


class ImageController:
    def __init__(self, cfg: OfficeConfig, guard: WorkspaceGuard) -> None:
        self.cfg = cfg
        self.guard = guard

    def _source(self, path: str) -> Path:
        if not self.cfg.enabled:
            raise FeatureDisabled("Les outils Office sont desactives dans la configuration.")
        return self.guard.resolve(
            path, must_exist=True, must_be_file=True, allowed_suffixes=SOURCES
        )

    def _destination(self, path: str, source: Path) -> Path:
        cible = self.guard.resolve(
            path, must_exist=False, must_be_file=True, allowed_suffixes=SORTIES
        )
        if cible == source:
            raise DocumentError(
                "La destination est le fichier source. **Ce module n'ecrit jamais en "
                "place** : un rognage est irreversible, et une image est souvent la "
                "seule copie que l'utilisateur possede. Donne un autre nom."
            )
        return cible

    # ------------------------------------------------------------------- apercu

    def preview_image_op(self, operation: str, params: dict[str, Any]) -> Preview:
        source = self._source(str(params.get("image_source") or ""))
        destination = self._destination(str(params.get("destination") or ""), source)
        image = images_module.ouvrir(source)

        # La simulation se fait sur une copie en memoire : l'apercu doit montrer
        # les dimensions reelles d'apres, pas une estimation.
        rendu = self._calculer(operation, image, params, destination=None)
        existe = destination.exists()

        details = [
            ("Source", self.guard.display(source)),
            ("Destination", self.guard.display(destination)),
            ("Dimensions", f"{rendu.largeur_avant}x{rendu.hauteur_avant} -> "
                           f"{rendu.largeur_apres}x{rendu.hauteur_apres} px"),
            ("Format", f"{rendu.format_avant} -> {rendu.format_apres}"),
            ("Fichier source", "NON modifie"),
        ]
        if existe:
            details.append(("Destination existante", "OUI - elle sera ecrasee"))
        corps = f"{self.guard.display(source)} -> {self.guard.display(destination)}\n"
        if rendu.pertes:
            corps += "\nCe que l'operation coute :\n" + "\n".join(
                f"  - {perte}" for perte in rendu.pertes
            )
            details.append(("Pertes", f"{len(rendu.pertes)} signalee(s)"))
        else:
            corps += "\nAucune perte signalee pour cette operation."
        return Preview(
            action=f"Preparer une image ({operation}) vers "
            f"{self.guard.display(destination)}",
            details=details,
            body=corps,
            digest=file_digest(destination) if existe else None,
            payload={
                "path": str(destination),
                "operation": f"image:{operation}",
                "source": str(source),
                "params": dict(params),
            },
        )

    def apply_image_op(self, preview: Preview) -> dict[str, Any]:
        destination = Path(preview.payload["path"])
        source = Path(preview.payload["source"])
        params = preview.payload["params"]
        operation = preview.payload["operation"].split(":", 1)[1]
        if destination.exists():
            self._check_digest(destination, preview.digest)
        self.guard.ensure_parent(destination)
        image = images_module.ouvrir(source)
        rendu = self._calculer(operation, image, params, destination=destination)
        return {
            "source": self.guard.display(source),
            "destination": self.guard.display(destination),
            "operation": operation,
            "source_modifiee": False,
            **rendu.to_dict(),
        }

    def _check_digest(self, path: Path, expected: str | None) -> None:
        if expected is not None and file_digest(path) != expected:
            raise DocumentError(
                f"Le fichier {self.guard.display(path)} a change depuis l'apercu. "
                "L'ecriture est annulee : refais un apercu."
            )

    # -------------------------------------------------------------- le calcul

    def _calculer(
        self,
        operation: str,
        image: Any,
        params: dict[str, Any],
        *,
        destination: Path | None,
    ) -> images_module.Rendu:
        """Le **meme** chemin pour l'apercu et pour l'ecriture.

        `destination=None` simule : les octets partent dans un tampon en memoire
        au lieu du disque, **mais tout le reste est identique** -- memes
        conversions, memes pertes, memes dimensions. Le format continue d'etre
        deduit du chemin de destination, qui est passe dans les deux cas.

        Calculer l'apercu autrement que l'ecriture les ferait deriver l'un de
        l'autre : c'est le defaut que `plan_show` a deja corrige au lot 3, et il
        se reproduirait ici sous une autre forme.
        """
        import io

        chemin = Path(str(params.get("destination") or "sortie.png"))
        tampon = io.BytesIO() if destination is None else None

        if operation == "convertir":
            return images_module.convertir(
                image, chemin, qualite=int(params.get("qualite", 90)),
                cible=tampon if tampon is not None else destination,
            )
        if operation == "rogner":
            boite = (
                int(params.get("gauche_px", 0)),
                int(params.get("haut_px", 0)),
                int(params.get("largeur_px", 0)),
                int(params.get("hauteur_px", 0)),
            )
            return images_module.rogner(
                image, boite, chemin,
                cible=tampon if tampon is not None else destination,
            )
        if operation == "redimensionner":
            largeur = params.get("largeur_px")
            hauteur = params.get("hauteur_px")
            return images_module.redimensionner(
                image,
                int(largeur) if largeur is not None else None,
                int(hauteur) if hauteur is not None else None,
                chemin,
                cible=tampon if tampon is not None else destination,
            )
        if operation == "cadrer":
            return images_module.cadrer_au_rapport(
                image, str(params.get("rapport", "16:9")), chemin,
                cible=tampon if tampon is not None else destination,
            )
        raise DocumentError(f"Operation d'image inconnue : {operation!r}")


