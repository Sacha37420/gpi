"""Lecteur de police sfnt en bibliotheque standard : `struct` seul.

Quatre tables suffisent a savoir si un texte tient dans un cadre : `head` pour
l'unite d'em, `hhea` pour la hauteur de ligne et le nombre de chasses, `hmtx`
pour les chasses elles-memes, `cmap` pour passer d'un caractere a un glyphe.
`OS/2` s'y ajoute pour la hauteur de capitale, et `name` pour le nom de famille.

**Aucune dependance, et c'est un choix mesure, pas une coquetterie.** fontTools
lirait les memes tables et rendrait **les memes largeurs** -- c'est le meme
`hmtx`. Il acheterait `GPOS` (le crenage) et les polices variables ; le crenage
vaut 0,62 % au 90e centile, et dans le sens sur : la somme non crenee surestime
legerement, donc elle ne promet jamais qu'un texte tient alors qu'il deborderait.
Payer une dependance de 3 Mo pour cela serait un mauvais marche.

Deux pieges que ce lecteur traite explicitement, parce qu'ils sont la raison pour
laquelle une metrique naive se trompe :

- **`unitsPerEm` n'est pas toujours 2048.** Marianne, la police de l'Etat, vaut
  **1000**. Un calcul qui supposerait 2048 se tromperait d'un facteur 2,048 ;
- **une police `.otf` n'a pas de table `glyf`** -- ses contours sont en `CFF `.
  Elle a en revanche `hmtx` et `cmap`, qui sont les deux seules dont une largeur
  a besoin. Exiger `glyf` ecarterait exactement la police du DSFR.

Et une regle qui prime : **un caractere absent de la `cmap` n'est pas remplace.**
Il est rendu dans une liste d'absents. Lui preter une chasse moyenne produirait
une largeur credible et fausse, ce qui est le defaut que tout ce module existe
pour empecher.

Aucun reseau, aucune ecriture : ce module lit des octets et rend des nombres.
"""

from __future__ import annotations

import struct
from pathlib import Path

#: Signatures sfnt acceptees. `OTTO` est une police a contours CFF (`.otf`),
#: `ttcf` une collection. Les ecarter reviendrait a ecarter Marianne et Cambria.
SIGNATURES = (b"\x00\x01\x00\x00", b"OTTO", b"true", b"ttcf")


class SfntError(Exception):
    """Fichier de police illisible ou incomplet."""


def _u16(data: bytes, pos: int) -> int:
    return struct.unpack_from(">H", data, pos)[0]


def _s16(data: bytes, pos: int) -> int:
    return struct.unpack_from(">h", data, pos)[0]


def _u32(data: bytes, pos: int) -> int:
    return struct.unpack_from(">I", data, pos)[0]


def collection_offsets(data: bytes) -> list[int]:
    """Offsets des polices d'une collection `.ttc` ; `[0]` pour un fichier simple."""
    if data[:4] == b"ttcf":
        nombre = _u32(data, 8)
        return [_u32(data, 12 + 4 * i) for i in range(nombre)]
    return [0]


class Police:
    """Une police sfnt lue dans un fichier.

    `index` est le rang dans une collection `.ttc` : `cambria.ttc` en porte
    deux, et les confondre donnerait les chasses d'une graisse pour une autre.
    """

    def __init__(self, chemin: str | Path, index: int = 0) -> None:
        self.chemin = str(chemin)
        self.index = index
        try:
            self.data = Path(chemin).read_bytes()
        except OSError as err:
            raise SfntError(f"police illisible : {chemin} ({err})") from err

        debuts = collection_offsets(self.data)
        if index >= len(debuts):
            raise SfntError(
                f"index {index} hors de la collection : le fichier porte "
                f"{len(debuts)} police(s)"
            )
        base = debuts[index]
        self.nb_polices_du_fichier = len(debuts)

        signature = self.data[base : base + 4]
        if signature not in SIGNATURES:
            raise SfntError(f"signature sfnt inconnue : {signature!r}")
        self.sfnt_version = signature.decode("latin-1")

        nb_tables = _u16(self.data, base + 4)
        self.tables: dict[str, tuple[int, int]] = {}
        for i in range(nb_tables):
            pos = base + 12 + 16 * i
            tag = self.data[pos : pos + 4].decode("latin-1")
            self.tables[tag] = (_u32(self.data, pos + 8), _u32(self.data, pos + 12))

        manquantes = [t for t in ("head", "hhea", "hmtx") if t not in self.tables]
        if manquantes:
            raise SfntError(f"tables obligatoires absentes : {manquantes}")

        head = self.tables["head"][0]
        self.units_per_em = _u16(self.data, head + 18)
        if not self.units_per_em:
            raise SfntError("unitsPerEm nul : la police ne se met pas a l'echelle")

        hhea = self.tables["hhea"][0]
        self.ascender = _s16(self.data, hhea + 4)
        self.descender = _s16(self.data, hhea + 6)
        self.line_gap = _s16(self.data, hhea + 8)
        self.nb_h_metrics = _u16(self.data, hhea + 34)

        self.nb_glyphes = (
            _u16(self.data, self.tables["maxp"][0] + 4) if "maxp" in self.tables else 0
        )

        self.os2 = self._lire_os2()
        self._chasses = self._lire_hmtx()
        self.cmap_choisi, self._cmap = self._lire_cmap()

    # ------------------------------------------------------------------ tables

    def _lire_os2(self) -> dict[str, int | None]:
        if "OS/2" not in self.tables:
            return {}
        offset, longueur = self.tables["OS/2"]
        version = _u16(self.data, offset)
        infos: dict[str, int | None] = {
            "version": version,
            "x_avg_char_width": _s16(self.data, offset + 2),
            "us_weight_class": _u16(self.data, offset + 4),
            "s_typo_ascender": _s16(self.data, offset + 68),
            "s_typo_descender": _s16(self.data, offset + 70),
            "s_typo_line_gap": _s16(self.data, offset + 72),
            "us_win_ascent": _u16(self.data, offset + 74),
            "us_win_descent": _u16(self.data, offset + 76),
        }
        # `sxHeight` et `sCapHeight` n'existent qu'a partir de la version 2 :
        # les lire sur une version 1 rendrait deux entiers pris dans la table
        # suivante, c'est-a-dire deux nombres plausibles et faux.
        if version >= 2 and longueur >= 96:
            infos["sx_height"] = _s16(self.data, offset + 86)
            infos["s_cap_height"] = _s16(self.data, offset + 88)
        else:
            infos["sx_height"] = None
            infos["s_cap_height"] = None
        return infos

    def _lire_hmtx(self) -> list[int]:
        """Chasses en unites de police, une par glyphe."""
        offset = self.tables["hmtx"][0]
        chasses = [_u16(self.data, offset + 4 * i) for i in range(self.nb_h_metrics)]
        # Au-dela de `numberOfHMetrics`, les glyphes reprennent la derniere
        # chasse. C'est la convention du format, employee par les polices
        # monospace et par celles qui finissent sur une longue suite de glyphes
        # de meme largeur.
        derniere = chasses[-1] if chasses else 0
        total = self.nb_glyphes or self.nb_h_metrics
        chasses.extend([derniere] * max(0, total - len(chasses)))
        return chasses

    def _lire_cmap(self) -> tuple[str, dict[int, int]]:
        if "cmap" not in self.tables:
            raise SfntError("table cmap absente : police non adressable par Unicode")
        base = self.tables["cmap"][0]
        nombre = _u16(self.data, base + 2)
        candidats = [
            (
                _u16(self.data, base + 4 + 8 * i),
                _u16(self.data, base + 4 + 8 * i + 2),
                base + _u32(self.data, base + 4 + 8 * i + 4),
            )
            for i in range(nombre)
        ]
        # UCS-4 Windows d'abord, puis BMP Windows, puis les tables Unicode
        # generiques. Prendre la premiere venue donnerait parfois une table
        # Macintosh limitee a 256 caracteres.
        priorite = {(3, 10): 0, (3, 1): 1, (0, 4): 2, (0, 6): 2, (0, 3): 3, (0, 1): 4}
        candidats.sort(key=lambda c: priorite.get((c[0], c[1]), 9))
        for plate_forme, encodage, offset in candidats:
            format_ = _u16(self.data, offset)
            if format_ == 12:
                return f"({plate_forme},{encodage}) format 12", self._cmap12(offset)
            if format_ == 4:
                return f"({plate_forme},{encodage}) format 4", self._cmap4(offset)
        raise SfntError("aucun sous-tableau cmap de format 4 ou 12")

    def _cmap4(self, offset: int) -> dict[int, int]:
        seg_x2 = _u16(self.data, offset + 6)
        segments = seg_x2 // 2
        fin = offset + 14
        debut = fin + seg_x2 + 2
        delta = debut + seg_x2
        plage = delta + seg_x2
        table: dict[int, int] = {}
        for i in range(segments):
            code_fin = _u16(self.data, fin + 2 * i)
            code_debut = _u16(self.data, debut + 2 * i)
            id_delta = _s16(self.data, delta + 2 * i)
            id_plage = _u16(self.data, plage + 2 * i)
            if code_debut > code_fin:
                continue
            for code in range(code_debut, min(code_fin, 0xFFFF) + 1):
                if id_plage == 0:
                    gid = (code + id_delta) & 0xFFFF
                else:
                    pos = plage + 2 * i + id_plage + 2 * (code - code_debut)
                    if pos + 2 > len(self.data):
                        continue
                    gid = _u16(self.data, pos)
                    if gid:
                        gid = (gid + id_delta) & 0xFFFF
                if gid:
                    table[code] = gid
        return table

    def _cmap12(self, offset: int) -> dict[int, int]:
        nb_groupes = _u32(self.data, offset + 12)
        table: dict[int, int] = {}
        for i in range(nb_groupes):
            pos = offset + 16 + 12 * i
            debut = _u32(self.data, pos)
            fin = _u32(self.data, pos + 4)
            premier_gid = _u32(self.data, pos + 8)
            # Garde-fou contre un groupe aberrant : un fichier corrompu peut
            # annoncer une plage de plusieurs millions de codepoints, et la
            # developper ferait gonfler la memoire sans rien apprendre.
            fin = min(fin, debut + 65536)
            for code in range(debut, fin + 1):
                table[code] = premier_gid + (code - debut)
        return table

    # ------------------------------------------------------------------ mesure

    @property
    def a_glyf(self) -> bool:
        return "glyf" in self.tables

    @property
    def facteur_hauteur_de_ligne(self) -> float:
        """Hauteur de ligne, en multiples du corps, lue dans `hhea`.

        Mesure sur sept polices : de **1,1499** (Arial, Times) a **1,3870**
        (Marianne) -- 24 points d'ecart. Un facteur constant de 1,2, qui est la
        convention repandue, sous-estimerait Marianne de 13,5 % : sur un cadre de
        huit lignes, cela promet une ligne entiere qui ne tiendra pas.
        """
        return (self.ascender - self.descender + self.line_gap) / self.units_per_em

    def chasse_unites(self, codepoint: int) -> int | None:
        """Chasse d'un caractere, en unites de police. `None` s'il est absent."""
        gid = self._cmap.get(codepoint)
        if gid is None or gid >= len(self._chasses):
            return None
        return self._chasses[gid]

    def largeur(self, texte: str, corps: float) -> tuple[float, list[str]]:
        """Largeur d'avance d'un texte, pour un corps donne, dans la meme unite.

        Rend **aussi la liste des caracteres absents** de la `cmap`. Ils ne se
        mesurent pas et ne se remplacent pas : Marianne ne porte pas U+202F,
        l'espace fine insecable de la typographie francaise, et Verdana ne porte
        pas la fleche U+2192. Leur preter une chasse moyenne donnerait une
        largeur credible et fausse.
        """
        total = 0
        absents: list[str] = []
        for caractere in texte:
            chasse = self.chasse_unites(ord(caractere))
            if chasse is None:
                if caractere not in absents:
                    absents.append(caractere)
                continue
            total += chasse
        return total * corps / self.units_per_em, absents

    def nom_famille(self) -> str:
        """Nom de famille (`name` id 1), plate-forme Windows de preference."""
        if "name" not in self.tables:
            return ""
        offset = self.tables["name"][0]
        nombre = _u16(self.data, offset + 2)
        debut_chaines = offset + _u16(self.data, offset + 4)
        repli = ""
        for i in range(nombre):
            pos = offset + 6 + 12 * i
            plate_forme = _u16(self.data, pos)
            encodage = _u16(self.data, pos + 2)
            if _u16(self.data, pos + 6) != 1:  # name id 1 = famille
                continue
            longueur = _u16(self.data, pos + 8)
            decalage = _u16(self.data, pos + 10)
            brut = self.data[debut_chaines + decalage : debut_chaines + decalage + longueur]
            try:
                if plate_forme == 3 and encodage in (0, 1, 10):
                    valeur = brut.decode("utf-16-be")
                else:
                    valeur = brut.decode("latin-1")
            except UnicodeDecodeError:
                continue
            if plate_forme == 3:
                return valeur
            repli = repli or valeur
        return repli


__all__ = ["SIGNATURES", "Police", "SfntError", "collection_offsets"]
