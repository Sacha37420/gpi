"""Trouver le fichier d'une police sur cette machine -- ou dire qu'il n'y est pas.

C'est ici que le regime « exact » se joue, et non dans la lecture des tables :
lire `hmtx` prend quatre millisecondes, trouver le bon fichier est le vrai
obstacle.

**Par balayage, et non par le registre du systeme.** Sous Windows, le registre
des polices donne un nom d'affichage (« Calibri Bold (TrueType) ») qui n'est pas
le nom de famille sfnt, et il ignore les polices installees pour un seul
utilisateur. Il est plus rapide -- cinq millisecondes contre trois secondes --
et il est faux dans les cas qui comptent. Le balayage lit le nom **dans chaque
fichier**, ce qui est exact et portable ; son cout est paye une fois et mis en
cache.

**Rien n'est telecharge, jamais.** Une famille absente de la machine est un
constat qu'on rend, pas un manque qu'on comble : la signature n'accepte ni URL,
ni octets de police, et le resultat d'une resolution manquee est `None` avec le
nom demande, jamais une police de remplacement choisie en silence.

**Sur une machine sans polices** -- une integration continue Linux, typiquement
-- l'index est vide et tout continue de fonctionner : le regime bascule en
`estime`, et la reponse le dit. C'est le comportement attendu, pas une panne.
"""

from __future__ import annotations

import os
import struct
from dataclasses import dataclass
from pathlib import Path

from .sfnt import Police, SfntError, collection_offsets

#: Extensions sfnt. `.ttc` est une collection : un fichier, plusieurs polices.
SUFFIXES = (".ttf", ".otf", ".ttc")


def dossiers_de_polices() -> list[Path]:
    """Ou les polices vivent, selon le systeme. Les absents sont ignores."""
    candidats: list[Path] = []
    windir = os.environ.get("WINDIR")
    local = os.environ.get("LOCALAPPDATA")
    if windir:
        candidats.append(Path(windir) / "Fonts")
    if local:
        candidats.append(Path(local) / "Microsoft" / "Windows" / "Fonts")
    maison = Path.home()
    candidats += [
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
        maison / ".fonts",
        maison / ".local" / "share" / "fonts",
        Path("/System/Library/Fonts"),
        Path("/Library/Fonts"),
        maison / "Library" / "Fonts",
    ]
    return [d for d in candidats if d.is_dir()]


@dataclass(frozen=True)
class Entree:
    """Une police du catalogue : son fichier, son rang, ce qu'elle declare."""

    famille: str
    fichier: str
    index: int
    #: Poids `OS/2.usWeightClass` : 400 = normal, 700 = gras.
    graisse: int
    italique: bool

    @property
    def est_gras(self) -> bool:
        return self.graisse >= 600


class Catalogue:
    """Index famille -> fichiers, construit par balayage et mis en cache.

    Le cache est porte par l'instance ; la construction est paresseuse. Un
    appelant qui ne demande jamais de police ne paie jamais le balayage.
    """

    def __init__(self, dossiers: list[Path] | None = None) -> None:
        self._dossiers = dossiers if dossiers is not None else dossiers_de_polices()
        self._index: dict[str, list[Entree]] | None = None
        #: Fichiers que le balayage n'a pas su lire, avec leur raison. Rendus
        #: par `etat()` : un fichier illisible est un renseignement, pas un
        #: incident a taire.
        self.illisibles: list[tuple[str, str]] = []

    # --------------------------------------------------------------- balayage

    def _balayer(self) -> dict[str, list[Entree]]:
        index: dict[str, list[Entree]] = {}
        for dossier in self._dossiers:
            try:
                fichiers = sorted(dossier.iterdir())
            except OSError:
                continue
            for fichier in fichiers:
                if fichier.suffix.lower() not in SUFFIXES:
                    continue
                try:
                    octets = fichier.read_bytes()
                    rangs = range(len(collection_offsets(octets)))
                except OSError as err:
                    self.illisibles.append((fichier.name, str(err)))
                    continue
                for rang in rangs:
                    try:
                        police = Police(fichier, rang)
                        famille = police.nom_famille()
                    # `struct.error` vient d'une table tronquee. On l'attrape au
                    # meme titre qu'une `SfntError` : un fichier abime ne doit
                    # pas faire tomber le balayage des six cents autres.
                    except (SfntError, struct.error) as err:
                        self.illisibles.append((f"{fichier.name}#{rang}", str(err)))
                        continue
                    if not famille:
                        continue
                    index.setdefault(famille.casefold(), []).append(
                        Entree(
                            famille=famille,
                            fichier=str(fichier),
                            index=rang,
                            graisse=int(police.os2.get("us_weight_class") or 400),
                            italique=_est_italique(police),
                        )
                    )
        return index

    @property
    def index(self) -> dict[str, list[Entree]]:
        if self._index is None:
            self._index = self._balayer()
        return self._index

    # ------------------------------------------------------------- resolution

    def resoudre(
        self, famille: str, *, gras: bool = False, italique: bool = False
    ) -> Entree | None:
        """L'entree qui correspond le mieux, ou `None`.

        `None` est une reponse et non un echec : il declenche le repli sur le
        regime `estime`, qui le **dit**. Choisir une autre famille pour combler
        le trou donnerait une largeur credible et fausse -- mesurer Calibri pour
        repondre sur Marianne se trompe d'environ 20 %.
        """
        entrees = self.index.get(str(famille).casefold())
        if not entrees:
            return None
        # On note chaque entree sur les deux criteres demandes ; la meilleure
        # note gagne, et une famille presente rend donc toujours quelque chose,
        # fut-ce le romain maigre quand le gras manque.
        def note(entree: Entree) -> tuple[int, int]:
            return (
                0 if entree.est_gras == gras else 1,
                0 if entree.italique == italique else 1,
            )

        return sorted(entrees, key=note)[0]

    def police(
        self, famille: str, *, gras: bool = False, italique: bool = False
    ) -> Police | None:
        """La police chargee, ou `None` si la famille n'est pas sur la machine."""
        entree = self.resoudre(famille, gras=gras, italique=italique)
        if entree is None:
            return None
        try:
            return Police(entree.fichier, entree.index)
        except SfntError:
            return None

    # ------------------------------------------------------------------- etat

    def etat(self) -> dict[str, object]:
        """Ce que la machine porte, pour un outil de diagnostic.

        Ne rend **pas** la liste des familles : sur un poste bureautique elle en
        compte plus de trois cents, et la deverser dans une reponse d'outil
        couterait plus de contexte qu'elle n'apprend.
        """
        return {
            "dossiers": [str(d) for d in self._dossiers],
            "familles": len(self.index),
            "polices": sum(len(v) for v in self.index.values()),
            "illisibles": len(self.illisibles),
            "note": (
                "Aucune police n'est telechargee. Une famille absente bascule le"
                " calcul en regime « estime », qui l'annonce."
            ),
        }


_PARTAGE: Catalogue | None = None


def catalogue_partage() -> Catalogue:
    """Le catalogue de la machine, **un par processus**.

    Le balayage coute plusieurs secondes et les polices installees ne changent
    pas sous un serveur en marche : le refaire a chaque lecture de mise en page
    ferait payer ce cout a chaque appel. Construit paresseusement -- un serveur
    qui ne mesure jamais de texte ne balaie jamais.
    """
    global _PARTAGE
    if _PARTAGE is None:
        _PARTAGE = Catalogue()
    return _PARTAGE


def _est_italique(police: Police) -> bool:
    """Italique declare par `OS/2.fsSelection` (bit 0), avec repli sur le nom."""
    table = police.tables.get("OS/2")
    if table:
        try:
            fs_selection = struct.unpack_from(">H", police.data, table[0] + 62)[0]
        except struct.error:
            fs_selection = 0
        if fs_selection & 0x01:
            return True
    return "italic" in police.nom_famille().casefold()


__all__ = ["SUFFIXES", "Catalogue", "Entree", "catalogue_partage", "dossiers_de_polices"]
