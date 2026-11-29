"""Le raster : une grille, son type, son `nodata` -- et ce qui ne se devine pas.

Trois choses ne se supposent jamais, et tout ce paquet est bati autour d'elles.

**Le `nodata`.** Il se lit dans le fichier. Quand le fichier n'en declare pas, il
se fait **declarer par l'utilisateur** ou la couche entre sans masque, et le
`warning` le dit. Un `-9999` pris pour une altitude tire une moyenne vers le bas
sans qu'aucun controle ne s'en apercoive, et le resultat reste un nombre
parfaitement presentable.

**Le type de donnee.** Continu ou categoriel se **declare**. Ce n'est pas une
etiquette decorative : il determine a lui seul quelles methodes de
reechantillonnage restent permises. Moyenner une classe 3 et une classe 5 donne
une classe 4 qui n'existe pas -- et sur une carte d'occupation du sol, cette
classe 4 aura une couleur, une legende et l'air d'une observation.

**L'alignement.** Deux rasters ne se combinent qu'a grille identique : meme CRS,
meme resolution, meme origine. Un alignement automatique introduirait un
decalage systematique d'un demi-pixel que personne ne verrait jamais, parce
qu'un demi-pixel ne se voit pas -- il se propage.

Et une quatrieme, qui decoule des trois : **un raster est reprojete au plus une
fois**, a l'entree. Reprojeter un vecteur est exact -- on transforme des
sommets. Reprojeter un raster **reechantillonne** : on refabrique une grille, et
chaque passage coute de l'information. La lignee compte les passages, et c'est le
seul endroit ou ce cout se voit.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from ....errors import MappingError

#: Natures d'un raster. Elles se declarent, jamais ne se devinent : rien dans un
#: GeoTIFF ne distingue une altitude d'un code d'occupation du sol.
RASTER_KINDS: tuple[str, ...] = ("continu", "categoriel")

#: Methodes qui n'inventent aucune valeur : celle rendue est celle d'un pixel qui
#: existe. Les seules admises sur un categoriel.
RESAMPLING_SAFE: tuple[str, ...] = ("nearest", "mode")

#: Methodes qui interpolent, donc reservees au continu.
RESAMPLING_INTERPOLATING: tuple[str, ...] = ("bilinear", "cubic", "average")

RESAMPLING_METHODS: tuple[str, ...] = RESAMPLING_SAFE + RESAMPLING_INTERPOLATING

#: Tolerance sur la comparaison de deux grilles, en fraction de pixel. Deux
#: grilles issues du meme calcul different parfois du dernier bit d'un flottant ;
#: exiger l'egalite stricte ferait refuser des rasters reellement alignes.
GRID_TOLERANCE = 1e-6

_RASTER_HINT = (
    "La grille se lit dans le fichier : CRS, resolution, origine, dimensions, `nodata`. "
    "Ce qu'il ne porte pas -- `nodata`, `type_donnee` -- se declare dans `spec`, et ne "
    "se suppose pas."
)


@dataclass(frozen=True)
class Grid:
    """Une grille : ce qui suffit a dire si deux rasters se combinent.

    Portee par la couche et non par l'appelant, comme le type : c'est ce qui
    permet de refuser une combinaison **par comparaison de grilles** plutot que
    sur la foi de ce qu'on croit avoir charge.
    """

    crs: str
    width: int
    height: int
    #: Coin superieur gauche du pixel superieur gauche, dans le CRS de la grille.
    origin_x: float
    origin_y: float
    #: Taille d'un pixel. `pixel_height` est negatif quand la grille descend du
    #: nord vers le sud, ce qui est le cas courant : le signe fait partie de la
    #: grille, le perdre retournerait l'image.
    pixel_width: float
    pixel_height: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, brut: Any) -> Grid:
        donnees = brut if isinstance(brut, dict) else {}
        return cls(
            crs=str(donnees.get("crs", "")),
            width=int(donnees.get("width", 0)),
            height=int(donnees.get("height", 0)),
            origin_x=float(donnees.get("origin_x", 0.0)),
            origin_y=float(donnees.get("origin_y", 0.0)),
            pixel_width=float(donnees.get("pixel_width", 0.0)),
            pixel_height=float(donnees.get("pixel_height", 0.0)),
        )

    @property
    def n_pixels(self) -> int:
        return int(self.width) * int(self.height)

    @property
    def resolution(self) -> tuple[float, float]:
        return (abs(self.pixel_width), abs(self.pixel_height))

    def bounds(self) -> tuple[float, float, float, float]:
        """Emprise de la grille, dans son propre CRS."""
        x2 = self.origin_x + self.width * self.pixel_width
        y2 = self.origin_y + self.height * self.pixel_height
        return (
            min(self.origin_x, x2),
            min(self.origin_y, y2),
            max(self.origin_x, x2),
            max(self.origin_y, y2),
        )

    def matches(self, autre: Grid) -> bool:
        """Vrai si les deux grilles se superposent pixel a pixel."""
        return not self.differences(autre)

    def same_trame(self, autre: Grid) -> list[str]:
        """Ce qui empeche deux grilles de partager la meme trame de pixels.

        Plus permissif que `differences()` : les dimensions et l'emprise n'ont
        pas a coincider. C'est ce qu'exige une mosaique, ou deux dalles voisines
        se completent -- il faut que leurs pixels tombent aux memes endroits,
        pas qu'elles couvrent la meme chose.
        """
        ecarts: list[str] = []
        if self.crs != autre.crs:
            ecarts.append(f"CRS : {self.crs} contre {autre.crs}")
        if not _proche(self.pixel_width, autre.pixel_width) or not _proche(
            self.pixel_height, autre.pixel_height
        ):
            ecarts.append(f"resolution : {self.resolution} contre {autre.resolution}")
        elif not _aligne(self, autre):
            ecarts.append(
                "trame : les origines ne sont pas decalees d'un nombre entier de pixels, "
                "et chaque valeur recopiee melangerait deux pixels voisins"
            )
        return ecarts

    def differences(self, autre: Grid) -> list[str]:
        """Ce qui empeche deux grilles de se combiner, dit un ecart a la fois.

        Rendre la liste plutot qu'un booleen n'est pas du confort : « les grilles
        different » n'aide personne, alors que « la resolution differe de 5 m »
        dit quelle operation d'alignement appeler et avec quelle reference.
        """
        ecarts: list[str] = []
        if self.crs != autre.crs:
            ecarts.append(f"CRS : {self.crs} contre {autre.crs}")
        if not _proche(self.pixel_width, autre.pixel_width) or not _proche(
            self.pixel_height, autre.pixel_height
        ):
            ecarts.append(
                f"resolution : {self.resolution} contre {autre.resolution}"
            )
        if not _aligne(self, autre):
            ecarts.append(
                f"origine de grille : ({self.origin_x}, {self.origin_y}) contre "
                f"({autre.origin_x}, {autre.origin_y}) -- les pixels ne tombent pas "
                "aux memes endroits"
            )
        if (self.width, self.height) != (autre.width, autre.height):
            ecarts.append(
                f"dimensions : {self.width}x{self.height} contre "
                f"{autre.width}x{autre.height}"
            )
        return ecarts


def _proche(a: float, b: float) -> bool:
    reference = max(abs(a), abs(b), 1e-12)
    return abs(a - b) / reference <= GRID_TOLERANCE


def _aligne(a: Grid, b: Grid) -> bool:
    """Vrai si les deux origines tombent sur la meme trame de pixels.

    Ce n'est pas l'egalite des origines : deux rasters voisins d'une meme dalle
    ont des origines differentes et une trame commune. Ce qui compte est que le
    decalage soit un nombre entier de pixels -- sinon chaque valeur lue melange
    deux pixels de l'autre grille.
    """
    if not _proche(a.pixel_width, b.pixel_width) or not _proche(
        a.pixel_height, b.pixel_height
    ):
        return False
    for delta, taille in (
        (a.origin_x - b.origin_x, a.pixel_width),
        (a.origin_y - b.origin_y, a.pixel_height),
    ):
        if taille == 0:
            return False
        reste = abs(delta / taille)
        reste -= int(reste)
        if min(reste, 1.0 - reste) > GRID_TOLERANCE:
            return False
    return True


@dataclass
class RasterData:
    """Un raster charge : ses bandes, sa grille, son `nodata`, sa nature.

    `values` est un tableau numpy de forme (bandes, lignes, colonnes). Le module
    ne le manipule qu'a travers `masked()`, qui applique le `nodata` : lire le
    tableau brut, c'est risquer de compter les pixels masques dans une moyenne.
    """

    values: Any
    grid: Grid
    nodata: float | None
    kind: str
    band_names: list[str]
    dtype: str

    def masked(self) -> Any:
        """Le tableau, pixels `nodata` masques.

        Un tableau masque plutot qu'un tableau ou le `nodata` vaudrait `nan` :
        `nan` n'existe pas pour un entier, et une occupation du sol codee en
        `uint8` perdrait son masque a la premiere conversion.
        """
        import numpy as np

        if self.nodata is None:
            return np.ma.masked_array(self.values, mask=np.zeros(self.values.shape, bool))
        if np.isnan(self.nodata):
            return np.ma.masked_invalid(self.values)
        return np.ma.masked_equal(self.values, self.nodata)

    @property
    def count(self) -> int:
        return int(self.values.shape[0])

    def band(self, demande: Any = 1) -> int:
        """Index de bande (base 1), ou refus qui dit combien il y en a."""
        try:
            index = int(demande)
        except (TypeError, ValueError) as exc:
            raise MappingError(
                f"Numero de bande invalide : {demande!r}.", hint=_RASTER_HINT
            ) from exc
        if not 1 <= index <= self.count:
            noms = ", ".join(
                f"{position + 1} ({nom})" for position, nom in enumerate(self.band_names)
            )
            raise MappingError(
                f"Bande {index} inexistante : ce raster en porte {self.count}. Bandes : "
                f"{noms}.",
                hint=_RASTER_HINT,
            )
        return index

    def nodata_ratio(self) -> float:
        """Part de pixels masques. Elle se compte, elle ne s'estime pas."""
        masque = self.masked()
        total = int(masque.size)
        return round(float(masque.mask.sum()) / total, 6) if total else 0.0


def check_kind(brut: Any) -> str:
    """Nature declaree d'un raster, ou refus qui explique pourquoi elle est requise."""
    valeur = str(brut or "").strip().lower()
    if valeur not in RASTER_KINDS:
        raise MappingError(
            f"Le type du raster doit etre declare : {', '.join(RASTER_KINDS)} (recu : "
            f"{brut!r}). Rien dans un GeoTIFF ne distingue une altitude d'un code "
            "d'occupation du sol, et de ce type depend ce qui a le droit de "
            "reechantillonner cette grille.",
            hint=_RASTER_HINT,
        )
    return valeur


def check_resampling(methode: Any, kind: str, *, operation: str) -> str:
    """Methode de reechantillonnage compatible avec la nature du raster.

    **Interdit n12.** Une methode interpolante sur un categoriel est refusee :
    la moyenne d'une classe 3 et d'une classe 5 est une classe 4 qui n'existe
    pas, et rien en aval ne la distinguerait d'une observation.
    """
    nom = str(methode or "").strip().lower()
    if nom not in RESAMPLING_METHODS:
        raise MappingError(
            f"Methode de reechantillonnage inconnue : {methode!r}. Attendu : "
            f"{', '.join(RESAMPLING_METHODS)}.",
            hint=_RASTER_HINT,
        )
    if kind == "categoriel" and nom in RESAMPLING_INTERPOLATING:
        raise MappingError(
            f"'{operation}' : la methode '{nom}' interpole, et ce raster est categoriel. "
            "Moyenner une classe 3 et une classe 5 donnerait une classe 4 qui n'existe "
            f"pas. Methodes admises sur un categoriel : {', '.join(RESAMPLING_SAFE)}.",
            hint="Le type d'un raster se declare a l'entree, et il gouverne cela.",
        )
    return nom


def require_same_grid(a: Any, b: Any, *, operation: str) -> None:
    """Refuse de combiner deux rasters qui ne se superposent pas.

    Pas d'alignement implicite : il introduirait un decalage systematique d'un
    demi-pixel que personne ne verrait jamais. Le refus nomme l'operation qui
    fait le travail, et avec quelle reference.
    """
    ecarts = Grid.from_dict(a.grid.to_dict()).differences(Grid.from_dict(b.grid.to_dict()))
    if not ecarts:
        return
    raise MappingError(
        f"'{operation}' demande deux grilles identiques, et elles different : "
        + " ; ".join(ecarts)
        + ". Aligner en douce introduirait un decalage d'un demi-pixel que personne ne "
        "verrait. Appelle `aligner_rasters` en designant laquelle sert de reference.",
        hint=_RASTER_HINT,
    )


def check_size(grid: Grid, *, max_pixels: int, max_bytes: int, dtype_size: int, count: int) -> None:
    """Refuse une grille trop grande **en donnant le compte reel**.

    Une dalle nationale au metre remplit un disque avant que le premier calcul
    ait commence. Le chiffre permet de resserrer l'emprise au lieu de tatonner.
    """
    pixels = grid.n_pixels
    if pixels > max_pixels:
        raise MappingError(
            f"La grille porte {pixels} pixels ({grid.width}x{grid.height}), au-dela des "
            f"{max_pixels} autorises (mapping.max_raster_pixels). Resserre l'emprise ou "
            "demande une resolution plus grossiere.",
            hint=_RASTER_HINT,
        )
    octets = pixels * max(dtype_size, 1) * max(count, 1)
    if octets > max_bytes:
        raise MappingError(
            f"La grille pese {octets} octets en memoire, au-dela des {max_bytes} autorises "
            "(mapping.max_raster_bytes). Resserre l'emprise, reduis le nombre de bandes, "
            "ou demande une resolution plus grossiere.",
            hint=_RASTER_HINT,
        )


__all__ = [
    "GRID_TOLERANCE",
    "RASTER_KINDS",
    "RESAMPLING_INTERPOLATING",
    "RESAMPLING_METHODS",
    "RESAMPLING_SAFE",
    "Grid",
    "RasterData",
    "check_kind",
    "check_resampling",
    "check_size",
    "require_same_grid",
]
