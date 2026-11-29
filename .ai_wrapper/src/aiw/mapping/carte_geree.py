"""`CarteGeree` : le gestionnaire qui possède une carte sans la charger.

**C'est le rôle qui manquait.** La refonte n'avait qu'un objet — une carte
chargée — donc elle **chargeait avant de décider**, et la question « suis-je
trop gros » ne pouvait plus se poser. Ici la décision précède le chargement :
le gestionnaire mesure, découpe si besoin, écrit des sous-cartes dans le
dossier de travail, et ne charge que ce qu'une emprise réclame.

Deux objets, deux rôles, et c'est la distinction qui porte tout le reste :

- `CarteVecteur` — **une** carte en mémoire : des entités, des champs, un CRS.
  Elle ne sait rien du découpage et n'a pas à le savoir ;
- `CarteGeree` — le propriétaire : il connaît le fichier source, la grille,
  les sous-cartes sur disque, la table d'attributs, et décide de ce qui est en
  mémoire à chaque instant.

**Le découpage COUPE, il ne duplique pas.** Une entité à cheval sur deux
tuiles devient deux morceaux disjoints, chacun entièrement dans sa tuile.
C'est ce qui borne réellement la mémoire — dupliquer une entité entière dans
chaque tuile ferait grossir le total au lieu de le borner — et c'est ce qui
rend nécessaires les deux pièces suivantes :

- **un identifiant d'origine, posé pendant la lecture en flux, AVANT la
  découpe** (`_id_origine`). Sans lui, rien ne dit à la refusion quels
  morceaux formaient une même entité ;
- **une table d'attributs** (`attributs.TableAttributs`) qui dit, pour chaque
  champ, ce qu'il devient. Un champ **additif** — proportionnel à la surface —
  mal typé se traduit par une population recopiée à l'identique dans chaque
  morceau, et la somme finale vaut alors plusieurs fois l'originale.

**La découpe ne distingue que deux traitements, la refusion en distingue
trois.** Ici, seuls les champs `additif` sont multipliés par la part de
surface ; `fixe` et `intensif` se recopient à l'identique. Ce qui les sépare
n'arrive qu'à l'écriture finale — reprise telle quelle contre moyenne pondérée
par la surface — et c'est pourquoi `CHAMP_PART_MESURE` est écrit dès la
découpe : la refusion en a besoin, et le recalculer plus tard le rendrait
dépendant des opérations subies entre-temps.

**La lecture est en flux, en une seule passe.** `pyogrio.open_arrow` rend un
flux de lots sans jamais matérialiser le fichier entier — c'est le seul chemin
praticable sur un GeoJSON de plusieurs gigaoctets, qui n'a aucun index
spatial : une lecture par emprise y rebalaierait tout le fichier à chaque
appel.

**Ce que ce module ne fait pas encore, et qui vient ensuite :** la refusion
des morceaux à l'écriture finale (elle emploiera `_id_origine` et la table),
et le parcours spatialement continu qui minimise les chargements et
déchargements. `charger()`/`decharger()` existent ici avec un cache explicite
pour que ce parcours ait sur quoi s'appuyer.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..errors import LayerError, MappingError
from ..security.paths import WorkspaceGuard
from .attributs import (
    CHAMP_ID_ORIGINE,
    CHAMP_PART_MESURE,
    CHAMPS_DE_SERVICE,
    FIXE,
    Attribut,
    TableAttributs,
    type_canonique,
)
from .attributs import TYPES as ATT_TYPES
from .carte_vecteur import ROLES, CarteVecteur, construction_par_le_gestionnaire
from .crs import CodeEPSG
from .primitives.lineage import Lineage
from .sous_cartes import Bbox, Tuile

#: En dessous, la carte est écrite en **une seule** sous-carte : pas de grille,
#: pas de découpe, pas d'identifiant à reconstituer. Le seuil porte sur le
#: fichier source, seul renseignement disponible avant d'avoir rien lu.
SEUIL_LEGER_OCTETS = 64 * 1024 * 1024

#: Taille d'un lot du flux de lecture. Celle de `pyogrio.open_arrow` par
#: défaut : assez grande pour amortir le coût par lot, assez petite pour que
#: le pic mémoire reste celui d'un lot et non du fichier.
TAILLE_LOT = 65_536

#: Nombre d'entités visé par sous-carte. C'est ce qui dimensionne la grille --
#: jamais un paramètre d'outil (interdit n°3 : choisir une sous-carte, c'est
#: nommer une emprise). Aligné sur `max_features` du lecteur : une sous-carte
#: doit rester chargeable par le chemin ordinaire.
CIBLE_ENTITES_PAR_TUILE = 40_000

#: Lignes accumulées avant d'écrire un morceau de sous-carte sur disque. Le
#: pic mémoire du découpage vaut ce nombre multiplié par le nombre de tuiles
#: qu'un même lot alimente, jamais la taille du fichier.
LIGNES_AVANT_ECRITURE = 20_000

#: Les deux champs de service sont définis dans `attributs`, avec les types
#: qu'ils servent à reconstituer, et réexportés ici parce que c'est ce module
#: qui les écrit. Ils sont écrits **à la découpe** plutôt que recalculés à la
#: refusion : recalculer une part sur des géométries déjà coupées la rendrait
#: dépendante des opérations subies entre-temps.

#: L'opération est juste sur un morceau tel quel : réparer, densifier,
#: calculer un champ, filtrer. Le résultat d'un morceau ne dépend que de lui.
PORTEE_MORCEAU = "morceau"

#: L'opération a besoin de l'**entité entière** : un tampon posé sur un
#: morceau borderait la coupure, un centroïde tomberait au milieu d'un demi-
#: polygone. Le pilote recolle par `_id_origine` avant d'exécuter, puis
#: rabat le résultat sur la tuile.
PORTEE_ENTITE = "entite"

#: L'opération a besoin de **toutes** les entités à la fois : fusionner,
#: regrouper, agréger. Rien ne se parcourt, tout se charge — et c'est à dire,
#: parce que c'est la seule portée qui ne borne pas la mémoire.
PORTEE_CARTE = "carte"

#: Catalogue fermé. Une opération déclare sa portée dans le catalogue, pas
#: dans son corps : c'est le pilote qui doit la connaître avant d'appeler.
PORTEES: tuple[str, ...] = (PORTEE_MORCEAU, PORTEE_ENTITE, PORTEE_CARTE)

_HINT = (
    "Le découpage est automatique : ni outil, ni paramètre, ni seuil ne le pilotent. "
    "map_status dit ce qui est réellement disponible."
)


@dataclass(frozen=True)
class SousCarte:
    """Une sous-carte écrite sur disque, et ce qu'elle contient."""

    tuile: Tuile
    chemin: Path
    n_entites: int


def _grille_pour(emprise: Bbox, *, n_entites: int) -> list[Tuile]:
    """Grille dimensionnée sur le **nombre d'entités**, pas sur une distance.

    Une taille de maille en mètres n'a de sens que si l'on sait déjà comment
    la donnée se répartit : 10 km découpent une région en quelques tuiles et
    une commune en aucune. Viser un nombre d'entités par sous-carte donne une
    grille comparable d'un fichier à l'autre, et c'est ce nombre qui décide si
    une sous-carte sera chargeable.
    """
    xmin, ymin, xmax, ymax = emprise
    largeur, hauteur = max(xmax - xmin, 0.0), max(ymax - ymin, 0.0)
    if largeur <= 0 or hauteur <= 0:
        return [Tuile(colonne=0, ligne=0, bbox=emprise)]

    visees = max(1, math.ceil(n_entites / CIBLE_ENTITES_PAR_TUILE))
    rapport = largeur / hauteur
    colonnes = max(1, round(math.sqrt(visees * rapport)))
    lignes = max(1, math.ceil(visees / colonnes))
    pas_x, pas_y = largeur / colonnes, hauteur / lignes

    # Les tuiles de bord reprennent exactement les bornes de l'emprise plutot
    # que `xmin + n * pas`. L'accumulation en virgule flottante y laisserait
    # sinon un liseré de quelques nanometres hors grille -- assez pour qu'une
    # entite du bord perde un eclat de surface, donc pour que ses parts ne
    # somment plus a un et que la refusion rende une population incomplete.
    return [
        Tuile(
            colonne=c,
            ligne=r,
            bbox=(
                xmin + c * pas_x,
                ymin + r * pas_y,
                xmax if c == colonnes - 1 else xmin + (c + 1) * pas_x,
                ymax if r == lignes - 1 else ymin + (r + 1) * pas_y,
            ),
        )
        for c in range(colonnes)
        for r in range(lignes)
    ]


def _mesure(geometries: Any) -> Any:
    """La grandeur selon laquelle une entité se partage, par dimension.

    Aire quand elle est non nulle, longueur sinon, 1 pour un point. C'est ce
    qui fait qu'un champ additif porté par un réseau — un linéaire de voirie,
    un nombre de branchements — se répartit au lieu d'être recopié.
    """
    aires = geometries.area
    longueurs = geometries.length
    return aires.where(aires > 0, longueurs.where(longueurs > 0, 1.0))


def _intersecter(geometries: Any, boite: Any) -> tuple[Any, int]:
    """L'intersection avec une boîte, qui survit à une géométrie invalide.

    **Une géométrie invalide n'est pas un cas d'école** : Natural Earth en
    porte une sur cent soixante-dix-sept, et un relevé réel de plusieurs
    gigaoctets en porte des centaines. GEOS lève alors `TopologyException` et
    emporte le découpage entier — un fichier refusé pour une entité.

    La voie rapide est tentée d'abord, sur toute la série. Si elle échoue, le
    repli reprend entité par entité et ne **répare que les fautives**, par
    `make_valid`. Le compte des réparations est rendu, pas avalé : une
    réparation change la géométrie, et ce module ne corrige rien en silence.
    """
    import geopandas as gpd
    import shapely
    from shapely.errors import GEOSException

    try:
        return geometries.intersection(boite), 0
    except GEOSException:
        pass

    traces: list[Any] = []
    reparees = 0
    for geometrie in geometries:
        try:
            traces.append(geometrie.intersection(boite))
        except GEOSException:
            reparees += 1
            traces.append(shapely.make_valid(geometrie).intersection(boite))
    return gpd.GeoSeries(traces, index=geometries.index, crs=geometries.crs), reparees


def _couper(
    frame: Any, tuiles: list[Tuile], *, additifs: tuple[str, ...]
) -> tuple[dict[Any, Any], int]:
    """Un lot déjà numéroté, réparti en morceaux entièrement contenus.

    **La part se compose.** Si le lot porte déjà un `_part_mesure` — parce
    qu'il sort d'une carte elle-même découpée — la nouvelle part le
    **multiplie** au lieu de le remplacer : elle reste ainsi relative à
    l'entité d'origine, celle dont la refusion finale a besoin, et non au
    morceau intermédiaire, que plus rien ne connaîtra à ce moment-là.
    """
    import pandas as pd

    mesures = _mesure(frame.geometry)
    par_tuile: dict[Any, Any] = {}
    reparees = 0
    for tuile in tuiles:
        boite = _boite(tuile.bbox)
        candidates = frame[frame.geometry.intersects(boite)]
        if candidates.empty:
            continue
        morceaux = candidates.copy()
        traces, n = _intersecter(candidates.geometry, boite)
        reparees += n
        morceaux[candidates.geometry.name] = traces
        morceaux = morceaux[~morceaux.geometry.is_empty]
        if morceaux.empty:
            continue
        relative = (
            _mesure(morceaux.geometry) / mesures.loc[morceaux.index].replace(0, pd.NA)
        ).fillna(1.0).astype(float)
        if CHAMP_PART_MESURE in morceaux.columns:
            morceaux[CHAMP_PART_MESURE] = morceaux[CHAMP_PART_MESURE] * relative
        else:
            morceaux[CHAMP_PART_MESURE] = relative
        # Seuls les additifs sont repartis. Un 'intensif' -- densite, taux,
        # moyenne -- se recopie ici comme un 'fixe', et un 'non_reconstituable'
        # aussi : c'est la refusion qui separe les trois.
        for champ in additifs:
            if champ in morceaux.columns:
                morceaux[champ] = morceaux[champ] * relative
        par_tuile[(tuile.colonne, tuile.ligne)] = morceaux
    return par_tuile, reparees


def _alerte_reparations(combien: int) -> list[str]:
    """Le compte des géométries réparées pour pouvoir être coupées, dit en clair."""
    if not combien:
        return []
    return [
        f"{combien} geometrie(s) invalide(s) ont du etre reparees pour etre coupees "
        f"(make_valid) : leur trace peut differer de l'originale. Les autres sont "
        f"intactes."
    ]


def _chevauchent(a: Bbox, b: Bbox) -> bool:
    """Vrai si les deux emprises partagent une aire, **pas un simple bord**.

    La nuance décide de la mémoire. Les tuiles d'une grille se touchent par
    construction : avec un `<`, deux tuiles adjacentes se déclaraient
    superposées, et demander à charger *une* tuile en chargeait neuf. Le pic
    de mémoire valait alors neuf fois la borne annoncée, et les entités des
    voisines se retrouvaient écrites dans la sous-carte du pas — une somme
    d'attribut additif multipliée par le nombre de voisines, sans qu'aucune
    erreur ne le dise.

    Un recouvrement d'aire nulle n'apporte rien à une intersection : l'exclure
    ne perd aucune donnée.

    **Sauf quand une des deux emprises est elle-même plate.** Une couche
    réduite à un point — ou dont toutes les entités sont alignées — a une
    emprise d'épaisseur nulle : la rejeter pour « simple contact » la rendrait
    impossible à charger, et le cas n'a rien d'exotique. Le contact ne
    disqualifie donc que deux emprises qui ont toutes deux une étendue sur
    l'axe considéré.
    """
    for bas in (0, 1):
        haut = bas + 2
        commun = min(a[haut], b[haut]) - max(a[bas], b[bas])
        if commun < 0:
            return False
        if commun == 0 and a[haut] > a[bas] and b[haut] > b[bas]:
            return False
    return True


#: Assez grand pour qu'aucune géométrie projetée ne le dépasse, assez petit
#: pour qu'une intersection shapely reste exacte en flottant double.
_LOIN = 1e15


def _tuile_ouverte_sur_l_exterieur(tuile: Tuile, emprise: Bbox) -> Tuile:
    """La tuile comme boîte de coupe, **ouverte sur les bords de la carte**.

    Le rabattement d'un résultat sur sa tuile sert à une seule chose : que
    deux tuiles voisines ne produisent pas deux fois la même zone. Sur un bord
    **extérieur** de la carte, il n'y a pas de voisine, et couper là ne
    répartit rien — cela tronque. Un tampon y perdrait sa couronne, une
    enveloppe convexe son débord, et rien ne le signalerait : le résultat
    reste un polygone valide, simplement rogné.

    Chaque côté qui coïncide avec l'emprise de la carte est donc repoussé au
    loin. Sur une carte non découpée, les quatre côtés coïncident et la boîte
    ne coupe plus rien — ce qui est exactement le comportement attendu quand
    il n'y a aucune voisine avec qui se partager quoi que ce soit.
    """
    xmin, ymin, xmax, ymax = tuile.bbox
    return Tuile(
        colonne=tuile.colonne,
        ligne=tuile.ligne,
        bbox=(
            -_LOIN if xmin <= emprise[0] else xmin,
            -_LOIN if ymin <= emprise[1] else ymin,
            _LOIN if xmax >= emprise[2] else xmax,
            _LOIN if ymax >= emprise[3] else ymax,
        ),
    )


def _dossier_pret(gardien: WorkspaceGuard, prefixe: str) -> Path:
    """Le sous-dossier de travail d'une couche, résolu **puis** créé.

    Les deux gestes dans la même fonction, et dans cet ordre : c'est ce que
    la garde `gardes/chemins.py` vérifie statiquement, et ce n'est pas une
    formalité — un `mkdir` sur un chemin qui n'est pas sorti d'un `resolve()`
    de gardien est exactement la façon dont un dossier de travail finirait
    hors du périmètre sans que personne ne l'ait décidé.
    """
    dossier = gardien.resolve(prefixe)
    dossier.mkdir(parents=True, exist_ok=True)
    return dossier


def _emprise_de(sous_cartes: list[SousCarte]) -> Bbox:
    """L'emprise couverte par un groupe de sous-cartes."""
    boites = [s.tuile.bbox for s in sous_cartes]
    return (
        min(b[0] for b in boites),
        min(b[1] for b in boites),
        max(b[2] for b in boites),
        max(b[3] for b in boites),
    )


def _info_source(chemin: Path) -> dict[str, Any]:
    """Emprise et compte d'entités, **avant** d'avoir lu une seule géométrie.

    Le coût est à dire : sur un format sans emprise stockée -- un GeoJSON
    typique -- GDAL balaie le fichier pour la calculer. C'est une passe de plus,
    et c'est le prix de savoir dimensionner la grille avant de découper.
    Convertir une fois la source en GeoPackage supprime ce balayage pour
    toutes les fois suivantes.
    """
    import pyogrio

    info = pyogrio.read_info(str(chemin), force_total_bounds=True, force_feature_count=True)
    bornes = info.get("total_bounds")
    if bornes is None:
        raise MappingError(
            f"L'emprise de '{chemin.name}' n'a pas pu être déterminée : le pilote ne la "
            "rend pas, même forcée. Sans emprise, aucune grille ne peut être dimensionnée.",
            hint=_HINT,
        )
    return {
        "bornes": (float(bornes[0]), float(bornes[1]), float(bornes[2]), float(bornes[3])),
        "n_entites": max(int(info.get("features") or 0), 0),
        "crs": info.get("crs"),
    }


def _lots(chemin: Path):
    """Itère le fichier **en une seule passe**, lot par lot.

    `use_pyarrow=True` rend directement un `RecordBatchReader` ; sans pyarrow,
    le flux se consomme par le protocole PyCapsule, que nous n'implémentons
    pas. Le refus est explicite plutôt que replié sur une lecture par
    `skip_features`, qui rebalaierait le fichier depuis le début à chaque lot :
    sur dix gigaoctets, ce repli serait pire que l'absence de fonctionnalité.
    """
    try:
        import pyarrow  # noqa: F401
    except ImportError as exc:  # pragma: no cover - dépend de l'installation
        raise MappingError(
            "La lecture en flux demande pyarrow, absent de cette installation. Sans lui, "
            "un fichier plus gros que la mémoire ne peut pas être découpé : la famille se "
            "réduit aux fichiers qui tiennent en RAM.",
            hint="Fais installer `pyarrow` (il figure dans l'extra [mapping]) puis relance "
            "le serveur MCP. C'est un geste de l'utilisateur, hors session.",
        ) from exc
    import pyogrio

    with pyogrio.open_arrow(str(chemin), use_pyarrow=True, batch_size=TAILLE_LOT) as source:
        meta, lecteur = source
        colonne_geometrie = meta["geometry_name"] or "wkb_geometry"
        for lot in lecteur:
            yield meta, colonne_geometrie, lot


def _lot_en_frame(lot: Any, colonne_geometrie: str, crs_source: Any, working_crs: str) -> Any:
    """Un lot Arrow devenu un `GeoDataFrame` déjà reprojeté."""
    import geopandas as gpd
    import shapely

    attributs = {
        nom: lot[nom].to_pandas() for nom in lot.schema.names if nom != colonne_geometrie
    }
    geometries = shapely.from_wkb(lot[colonne_geometrie].to_pandas())
    frame = gpd.GeoDataFrame(attributs, geometry=geometries, crs=crs_source)
    return frame.to_crs(working_crs) if crs_source else frame.set_crs(working_crs)


@dataclass
class CarteGeree:
    """Le propriétaire d'une carte : il décide de ce qui est chargé, et quand."""

    layer_id: str
    display_path: str
    crs: CodeEPSG
    table: TableAttributs
    schema: list[dict[str, Any]]
    sous_cartes: tuple[SousCarte, ...]
    lineage: Lineage
    est_decoupee: bool
    #: Le gardien du dossier de travail. **Porté, et non reçu à chaque appel**,
    #: parce que cet objet écrit tout au long de sa vie : chaque sous-carte,
    #: chaque résultat d'étape. Invariant n°1 du dépôt — aucun chemin n'atteint
    #: le système de fichiers sans passer par son `resolve()`, y compris les
    #: noms que ce module fabrique lui-même.
    gardien: WorkspaceGuard
    #: Le sous-dossier de travail de cette couche, relatif au gardien. Une
    #: couche par dossier : deux étapes qui écriraient `afrique_0_0.gpkg` dans
    #: le même dossier se recouvriraient en silence.
    prefixe: str
    #: `donnee` ou `fond_de_plan` — porté ici plutôt que sur chaque sous-carte,
    #: parce qu'un fond de plan découpé reste un fond de plan et qu'une tuile
    #: n'a pas à répondre d'un rôle que sa carte entière porte déjà.
    role: str = "donnee"
    warnings: list[str] = field(default_factory=list)
    _charges: dict[tuple[int, int], CarteVecteur] = field(default_factory=dict, repr=False)

    # ------------------------------------------------------------------ emprise

    def emprise(self) -> Bbox:
        """L'emprise réelle de la carte, réunion de celles de ses sous-cartes."""
        return _emprise_de(list(self.sous_cartes))

    def sous_cartes_pour(self, emprise: Bbox) -> list[SousCarte]:
        """Les sous-cartes dont la tuile recoupe `emprise` — **la seule réponse
        à « laquelle charger »**, et elle vient d'une emprise de travail, jamais
        d'un paramètre d'outil."""
        return [s for s in self.sous_cartes if _chevauchent(s.tuile.bbox, emprise)]

    @property
    def n_entites(self) -> int:
        """Entités **après découpe** : une entité coupée en trois en compte trois."""
        return sum(s.n_entites for s in self.sous_cartes)

    # ------------------------------------------------- chargement et déchargement

    def charger(self, emprise: Bbox) -> CarteVecteur:
        """La carte restreinte à `emprise`, chargée depuis les sous-cartes utiles.

        Les sous-cartes déjà en mémoire ne sont pas relues. Celles qui ne sont
        pas réclamées restent chargées : c'est `decharger()` qui les retire,
        parce que c'est l'appelant — un parcours spatial — qui sait si elles
        resserviront à l'étape suivante.
        """
        import pandas as pd

        utiles = self.sous_cartes_pour(emprise)
        if not utiles:
            raise MappingError(
                f"Aucune sous-carte de '{self.layer_id}' ne recoupe l'emprise demandée.",
                hint="Vérifie que les deux couches portent sur le même territoire.",
            )
        for sous_carte in utiles:
            cle = (sous_carte.tuile.colonne, sous_carte.tuile.ligne)
            if cle not in self._charges:
                self._charges[cle] = self._lire(sous_carte)

        cles = [(s.tuile.colonne, s.tuile.ligne) for s in utiles]
        frames = [self._charges[c].frame for c in cles]
        fusion = frames[0] if len(frames) == 1 else pd.concat(frames, ignore_index=True)
        with construction_par_le_gestionnaire():
            return CarteVecteur(
                layer_id=self.layer_id,
                role=self.role,
                crs=self.crs,
                frame=fusion,
                schema=self.schema,
                lineage=self.lineage,
                warnings=list(self.warnings),
            )

    def decharger(self, *, sauf: Bbox | None = None) -> int:
        """Retire de la mémoire les sous-cartes qui ne recoupent pas `sauf`.

        Rend le nombre de sous-cartes retirées. Sans `sauf`, tout est retiré.
        C'est la moitié du contrat que réclame un parcours spatialement
        continu : avancer d'une colonne doit décharger une colonne et en
        charger une, pas tout relire.
        """
        if sauf is None:
            retirees = len(self._charges)
            self._charges.clear()
            return retirees
        gardees = {(s.tuile.colonne, s.tuile.ligne) for s in self.sous_cartes_pour(sauf)}
        a_retirer = [cle for cle in self._charges if cle not in gardees]
        for cle in a_retirer:
            del self._charges[cle]
        return len(a_retirer)

    @property
    def n_chargees(self) -> int:
        """Sous-cartes actuellement en mémoire — ce que mesure un test de budget."""
        return len(self._charges)

    def _lire(self, sous_carte: SousCarte) -> CarteVecteur:
        import geopandas as gpd

        frame = gpd.read_file(str(sous_carte.chemin))
        with construction_par_le_gestionnaire():
            return CarteVecteur(
                layer_id=f"{self.layer_id}::{sous_carte.tuile.colonne}_{sous_carte.tuile.ligne}",
                role=self.role,
                crs=self.crs,
                frame=frame,
                schema=self.schema,
                lineage=self.lineage,
            )

    def __post_init__(self) -> None:
        if self.role not in ROLES:
            raise LayerError(
                f"Rôle de couche inconnu : {self.role!r}. Attendu : {', '.join(ROLES)}.",
                hint="Une couche est 'donnee' (une mesure) ou 'fond_de_plan' (des pixels "
                "de rendu, sans valeur lisible).",
            )

    def refuser_si_fond_de_plan(self, *, operation: str) -> None:
        """Un fond de plan ne fonde aucun calcul de valeur (interdit n°11).

        Porté ici **en plus** de `CarteVecteur` : refuser une couche ne doit
        pas obliger à la charger d'abord. Un fond de plan de deux gigaoctets
        se refuse en lisant son rôle, pas ses pixels.
        """
        if self.role == "fond_de_plan":
            raise LayerError(
                f"'{self.layer_id}' est un fond de plan : ses pixels sont des couleurs de "
                f"rendu, pas des valeurs. '{operation}' la refuse en entrée.",
                hint="Un fond de plan se pose sous une carte ; il ne se croise avec rien.",
            )

    def colonnes(self) -> list[str]:
        """Noms internes des champs, champs de service exclus."""
        return [str(c["name"]) for c in self.schema if not _est_interne(c)]

    def colonne(self, demande: Any, *, quoi: str = "Champ") -> str:
        """Nom interne d'un champ désigné par son nom d'origine ou son nom interne.

        **Interdit n°4** : un nom inconnu lève une erreur qui liste les noms
        réels, jamais un rapprochement au plus proche. Repris de
        `CarteVecteur.column` plutôt qu'appelé à travers un morceau chargé :
        résoudre un nom de champ ne doit rien charger.
        """
        nom = str(demande or "").strip()
        par_origine = {
            str(c["source_name"]): str(c["name"]) for c in self.schema if not _est_interne(c)
        }
        if nom in par_origine:
            return par_origine[nom]
        if nom in set(par_origine.values()):
            return nom
        reels = ", ".join(sorted(par_origine)) or "(aucun)"
        raise MappingError(
            f"{quoi} '{demande}' absent de la couche '{self.layer_id}'. Champs réels : {reels}.",
            hint="Les noms de champs se lisent sur la couche, jamais de mémoire.",
        )

    def valeurs_distinctes(self, champ: str) -> list[Any]:
        """Les valeurs distinctes d'un champ sur **toutes** les sous-cartes.

        Un fait global, qui ne se lit donc pas sur un morceau. `tabuler_surfaces`
        en est l'exemple : le nombre de colonnes qu'elle crée est le nombre de
        classes, et si ce nombre se lisait sur la tuile courante, chaque tuile
        produirait un tableau de largeur différente — des colonnes présentes
        ici, absentes là, et aucune erreur pour le dire.

        **La géométrie n'est pas lue** : une seule colonne remonte de chaque
        fichier. C'est ce qui rend l'appel supportable sur une couche découpée
        en cent sous-cartes, là où charger les entités pour en extraire une
        colonne ne le serait pas.
        """
        import pyogrio

        brutes: set[Any] = set()
        for sous_carte in self.sous_cartes:
            table = pyogrio.read_dataframe(
                str(sous_carte.chemin), columns=[champ], read_geometry=False
            )
            brutes.update(None if v is None or v != v else v for v in table[champ])
        presentes = sorted((v for v in brutes if v is not None), key=str)
        return [*presentes, None] if None in brutes else presentes

    def bornes_des_entites(self, champ: str, valeur: Any) -> tuple[Bbox | None, int]:
        """L'emprise des entités dont `champ` vaut `valeur`, et leur compte.

        Un fait global de plus, et il se calcule **sans charger la carte** :
        chaque sous-carte rend les lignes qui correspondent, et leurs bornes se
        réunissent. Charger la couche entière pour en tirer un rectangle serait
        le contraire exact de ce que ce module existe pour faire.

        **Le compte est celui des entités, pas des morceaux.** Une entité
        coupée apparaît dans plusieurs sous-cartes ; la compter deux fois
        rendrait un « 3 communes » pour une seule, et ce nombre est justement
        celui qu'une emprise désignée affiche pour se justifier.
        """
        import pyogrio

        colonnes = [champ] if champ == CHAMP_ID_ORIGINE else [champ, CHAMP_ID_ORIGINE]
        bornes: Bbox | None = None
        identifiants: set[Any] = set()
        for sous_carte in self.sous_cartes:
            table = pyogrio.read_dataframe(str(sous_carte.chemin), columns=colonnes)
            retenues = table[table[champ] == valeur]
            if retenues.empty:
                continue
            identifiants.update(retenues[CHAMP_ID_ORIGINE])
            trouvees = tuple(float(v) for v in retenues.total_bounds)
            bornes = (
                trouvees
                if bornes is None
                else (
                    min(bornes[0], trouvees[0]),
                    min(bornes[1], trouvees[1]),
                    max(bornes[2], trouvees[2]),
                    max(bornes[3], trouvees[3]),
                )
            )
        return bornes, len(identifiants)

    # ------------------------------------------------------------------- pilote

    def voisines(self, sous_carte: SousCarte) -> list[SousCarte]:
        """La sous-carte et ses huit voisines de grille.

        C'est le voisinage dans lequel une entité coupée se reconstitue. Il
        borne ce que la reconstitution peut retrouver : une entité qui
        s'étend au-delà d'une tuile dans une direction reste incomplète — et
        `appliquer` la **compte** plutôt que de la traiter comme entière,
        parce qu'une entité à moitié recollée produit un résultat juste dans
        sa forme et faux dans sa valeur.
        """
        c, r = sous_carte.tuile.colonne, sous_carte.tuile.ligne
        autour = {(c + dc, r + dr) for dc in (-1, 0, 1) for dr in (-1, 0, 1)}
        return [s for s in self.sous_cartes if (s.tuile.colonne, s.tuile.ligne) in autour]

    def appliquer(
        self,
        executer: Callable[[CarteVecteur], Any],
        *,
        portee: str,
        layer_id: str,
        display_path: str,
        prefixe: str,
        emprise: Bbox | None = None,
        operation: str = "",
    ) -> tuple[CarteGeree, dict[str, Any]]:
        """Joue une opération sur la carte, sous-carte par sous-carte.

        **C'est ici que l'emprise de travail sert à quelque chose.** Chaque pas
        déclare ce dont il a besoin, le charge, et décharge ce que le pas
        suivant ne réclamera pas — dans un ordre serpentin, pour que « le pas
        suivant » soit toujours une voisine. Sans cet ordre, le cache se
        viderait à chaque fin de ligne.

        Le résultat est **écrit tuile par tuile**, jamais accumulé en mémoire :
        c'est ce qui fait qu'une carte de dix gigaoctets sort de l'opération
        sans y être jamais entrée en entier.

        **Une borne à connaître** : en portée `entite`, le voisinage chargé
        est celui des huit tuiles adjacentes. Une opération qui agrandit
        au-delà d'une tuile — un tampon plus large que la maille — produirait
        dans une tuile lointaine une matière que le pas de cette tuile ne
        calcule pas, faute d'y voir l'entité d'origine. La grille se
        dimensionne sur le nombre d'entités, jamais sur une distance, donc
        cette borne ne se compare pas d'avance à un rayon : elle se constate.

        Rend la carte produite et un compte rendu de parcours — sous-cartes
        visitées, pic de sous-cartes chargées, entités trop étendues pour être
        reconstituées. Ces trois nombres sont ce qui rend le parcours
        vérifiable : sans eux, « ça a marché » et « tout a été chargé » se
        ressemblent.
        """
        if portee not in PORTEES:
            raise MappingError(
                f"Portée inconnue : {portee!r}. Portées : {', '.join(PORTEES)}.", hint=_HINT
            )
        dossier = _dossier_pret(self.gardien, prefixe)
        cibles = _ordre_serpentin(
            self.sous_cartes_pour(emprise) if emprise is not None else list(self.sous_cartes)
        )
        if not cibles:
            raise MappingError(
                f"Aucune sous-carte de '{self.layer_id}' ne recoupe l'emprise de "
                f"'{operation or 'cette étape'}'.",
                hint="Vérifie que les couches portent sur le même territoire.",
            )

        if portee == PORTEE_CARTE:
            return self._appliquer_en_entier(
                executer,
                cibles=cibles,
                layer_id=layer_id,
                display_path=display_path,
                prefixe=prefixe,
                operation=operation,
            )

        ecrites: list[SousCarte] = []
        table_sortie: TableAttributs | None = None
        schema_sortie: list[dict[str, Any]] | None = None
        rapports: list[dict[str, Any]] = []
        avertissements: list[str] = []
        applied: dict[str, Any] = {}
        pic = 0
        incompletes = 0
        reparees = 0

        for rang, cible in enumerate(cibles):
            besoin = self.voisines(cible) if portee == PORTEE_ENTITE else [cible]
            morceau = self.charger(_emprise_de(besoin))
            pic = max(pic, self.n_chargees)

            if portee == PORTEE_ENTITE:
                recollee, alertes = refusionner(morceau.frame, self.table)
                avertissements.extend(alertes)
                if CHAMP_PART_MESURE in recollee.columns:
                    incompletes += int((recollee[CHAMP_PART_MESURE] < 1 - 1e-9).sum())
                # **Aucun filtre sur la tuile avant d'executer.** Ecarter ici
                # les entites du voisinage qui ne touchent pas la tuile
                # couterait moins cher et serait faux : un tampon pose sur une
                # entite voisine deborde dans cette tuile-ci, et ce debordement
                # est precisement ce que ce pas doit produire. Chaque entite du
                # voisinage est donc calculee dans chacune des tuiles qu'il
                # couvre, puis rabattue -- redondant, et la redondance est le
                # prix d'une operation qui agrandit.
                morceau = self._envelopper(recollee, morceau.schema)

            if len(morceau.frame):
                resultat = executer(morceau)
                if table_sortie is None:
                    schema_sortie = list(resultat.schema)
                    table_sortie = table_de_sortie(
                        self.table,
                        self.schema,
                        schema_sortie,
                        dict(getattr(resultat, "types_crees", {}) or {}),
                        operation=operation or "cette opération",
                    )
                    applied = dict(resultat.applied)
                rapports.append(dict(resultat.report))
                avertissements.extend(resultat.warnings)
                produit = resultat.frame
                if portee == PORTEE_ENTITE:
                    coupe = _tuile_ouverte_sur_l_exterieur(cible.tuile, self.emprise())
                    decoupes, n = _couper(produit, [coupe], additifs=table_sortie.additifs())
                    reparees += n
                    produit = decoupes.get((coupe.colonne, coupe.ligne))
                if produit is not None and len(produit):
                    chemin = dossier / f"{layer_id}_{cible.tuile.colonne}_{cible.tuile.ligne}.gpkg"
                    produit.to_file(str(chemin), driver="GPKG")
                    ecrites.append(
                        SousCarte(tuile=cible.tuile, chemin=chemin, n_entites=int(len(produit)))
                    )

            suivante = cibles[rang + 1] if rang + 1 < len(cibles) else None
            if suivante is None:
                self.decharger()
            else:
                prochain = self.voisines(suivante) if portee == PORTEE_ENTITE else [suivante]
                self.decharger(sauf=_emprise_de(prochain))

        if table_sortie is None or schema_sortie is None or not ecrites:
            raise MappingError(
                f"'{operation or 'cette opération'}' n'a produit aucune entité sur "
                f"'{self.display_path}'.",
                hint="Un résultat vide est un résultat : il ne se comble pas en réessayant.",
            )
        avertissements.extend(_alerte_reparations(reparees))
        if incompletes:
            avertissements.append(
                f"{incompletes} entite(s) s'etendent au-dela d'une tuile et de ses voisines : "
                f"elles ont ete traitees sur un recollement partiel. Le resultat les concernant "
                f"est a lire avec cette reserve."
            )

        produite = CarteGeree(
            layer_id=layer_id,
            display_path=display_path,
            crs=self.crs,
            table=table_sortie,
            schema=_avec_champs_internes([c for c in schema_sortie if not _est_interne(c)]),
            sous_cartes=tuple(ecrites),
            lineage=self.lineage,
            est_decoupee=len(ecrites) > 1,
            gardien=self.gardien,
            prefixe=prefixe,
            role=self.role,
            warnings=avertissements,
        )
        return produite, {
            "portee": portee,
            "sous_cartes_visitees": len(cibles),
            "sous_cartes_ecrites": len(ecrites),
            "sous_cartes_chargees_au_pic": pic,
            "entites_non_reconstituees": incompletes,
            "applied": applied,
            "rapports": rapports,
        }

    def _appliquer_en_entier(
        self,
        executer: Callable[[CarteVecteur], Any],
        *,
        cibles: list[SousCarte],
        layer_id: str,
        display_path: str,
        prefixe: str,
        operation: str,
    ) -> tuple[CarteGeree, dict[str, Any]]:
        """La portée qui ne borne rien, et qui le dit.

        `fusionner` ou `regrouper` n'ont pas de version par tuile : leur
        résultat dépend de toutes les entités. Le pilote charge donc tout — et
        l'avertissement qui accompagne le résultat n'est pas une formalité,
        c'est la seule trace qu'une opération a levé la garantie de mémoire
        que tout le reste tient.
        """
        emprise = _emprise_de(cibles)
        recollee, alertes = refusionner(self.charger(emprise).frame, self.table)
        morceau = self._envelopper(recollee, self.schema)
        resultat = executer(morceau)
        self.decharger()

        table_sortie = table_de_sortie(
            self.table,
            self.schema,
            list(resultat.schema),
            dict(getattr(resultat, "types_crees", {}) or {}),
            operation=operation or "cette opération",
        )
        avertissements = [*alertes, *resultat.warnings]
        if self.est_decoupee:
            avertissements.append(
                f"'{operation or 'cette operation'}' porte sur toutes les entites a la fois : "
                f"les {len(cibles)} sous-cartes de '{self.display_path}' ont ete chargees "
                f"ensemble. C'est la seule portee qui ne borne pas la memoire."
            )
        produite = CarteGeree.depuis_frame(
            resultat.frame,
            gardien_travail=self.gardien,
            prefixe=prefixe,
            layer_id=layer_id,
            display_path=display_path,
            crs=self.crs,
            schema=list(resultat.schema),
            table=table_sortie,
            lineage=self.lineage,
            role=self.role,
            warnings=avertissements,
        )
        return produite, {
            "portee": PORTEE_CARTE,
            "sous_cartes_visitees": len(cibles),
            "sous_cartes_ecrites": len(produite.sous_cartes),
            "sous_cartes_chargees_au_pic": len(cibles),
            "entites_non_reconstituees": 0,
            "applied": dict(resultat.applied),
            "rapports": [dict(resultat.report)],
        }

    def pour_ecriture(self) -> CarteVecteur:
        """La carte entière, morceaux recollés, champs de service retirés.

        **Le seul endroit où tout est chargé, et c'est le dernier.** Écrire un
        fichier demande de le voir en entier ; ce qui compte est que ce soit
        vrai ici et nulle part avant.

        Les deux champs de service ne sortent pas : `_id_origine` et
        `_part_mesure` sont des outils de la passerelle, pas des attributs de
        l'utilisateur, et les livrer ferait croire à des colonnes du jeu de
        données. Les avertissements de la refusion, eux, **sortent** — ce sont
        les seuls endroits où une perte de valeur s'annonce.
        """
        charge = self.charger(self.emprise())
        recollee, alertes = refusionner(charge.frame, self.table)
        self.decharger()
        internes = [c for c in CHAMPS_DE_SERVICE if c in recollee.columns]
        if internes:
            recollee = recollee.drop(columns=internes)
        with construction_par_le_gestionnaire():
            return CarteVecteur(
                layer_id=self.layer_id,
                role=self.role,
                crs=self.crs,
                frame=recollee,
                schema=[c for c in self.schema if not _est_interne(c)],
                lineage=self.lineage,
                warnings=[*self.warnings, *alertes],
            )

    def _envelopper(self, frame: Any, schema: list[dict[str, Any]]) -> CarteVecteur:
        """Une frame intermédiaire remise en `CarteVecteur`, sous le verrou."""
        with construction_par_le_gestionnaire():
            return CarteVecteur(
                layer_id=self.layer_id,
                role=self.role,
                crs=self.crs,
                frame=frame,
                schema=list(schema),
                lineage=self.lineage,
            )

    # --------------------------------------------------------------- construction

    @classmethod
    def depuis_fichier(
        cls,
        chemin: Path,
        *,
        gardien_travail: WorkspaceGuard,
        prefixe: str,
        layer_id: str,
        display_path: str,
        working_crs: str,
        types_attributs: dict[str, str] | None = None,
        spec: Any = None,
        sidecars: dict[str, Path] | None = None,
        max_features: int | None = None,
        role: str = "donnee",
        seuil_octets: int = SEUIL_LEGER_OCTETS,
    ) -> CarteGeree:
        """Lit une source, la range dans le dossier de travail, découpée ou non.

        **La mesure précède la lecture.** `chemin.stat()` puis `_info_source`
        répondent avant qu'aucune géométrie ne soit en mémoire, et c'est cette
        réponse qui choisit la branche. L'ordre inverse — charger puis
        constater — est exactement ce que la refonte remplace.

        `chemin` est **déjà résolu** par le gardien du dossier de l'utilisateur ;
        les fichiers écrits, eux, passent par `gardien_travail` (invariant n°1).
        """
        from .primitives import readers as _readers

        taille = chemin.stat().st_size
        dossier = _dossier_pret(gardien_travail, prefixe)
        # Une table (.csv, .xlsx) n'a pas de géométrie avant que le lecteur ne
        # construise ses points depuis `colonne_abscisse`/`colonne_ordonnee` :
        # GDAL n'en rend aucune emprise, et `_info_source` échouait avant même
        # que ce lecteur soit appelé -- aucun CSV ne pouvait nourrir un chantier.
        # Elle se lit donc toujours en mémoire, sans découpage.
        est_table = _readers.file_family(chemin) == "table"

        if taille <= seuil_octets or est_table:
            # Le lecteur déjà correct d'`aiw.mapping.readers` : reprojection,
            # réparation, `spec`, avertissements, trajet de CRS.
            #
            # `max_features` n'est plus posé par defaut -- le seuil en octets a
            # deja tranche, et refuser un fichier de 3 Mo parce qu'il porte un
            # million de points serait un second verdict sur une question deja
            # jugee, avec la mauvaise grandeur. Il reste honore quand
            # l'appelant le declare : un plafond annonce qui ne s'applique pas
            # serait pire que pas de plafond du tout.
            charge = _readers.load_vector_file(
                chemin,
                display_path,
                working_crs=working_crs,
                spec=spec,
                sidecars=sidecars,
                max_features=max_features if max_features is not None else 2**62,
            )
            lineage = Lineage()
            lineage.add_file_source(
                display_path=display_path,
                file_format=chemin.suffix.lower(),
                digest=_readers.file_digest(chemin),
                size_bytes=taille,
                native_crs=charge.native_crs,
            )
            trajet = charge.crs_journey
            lineage.set_crs(
                natif=trajet.get("natif"),
                travail=str(trajet.get("travail") or working_crs),
                methode=str(trajet.get("methode") or ""),
            )
            for litteral in charge.literals:
                lineage.add_literal(**litteral)

            sortie = dossier / f"{layer_id}.gpkg"
            frame = charge.frame.copy()
            table = TableAttributs.depuis_schema(charge.schema, types_attributs)
            frame[CHAMP_ID_ORIGINE] = range(len(frame))
            frame[CHAMP_PART_MESURE] = 1.0
            frame.to_file(str(sortie), driver="GPKG")
            return cls(
                layer_id=layer_id,
                display_path=display_path,
                crs=CodeEPSG.travail(working_crs),
                table=table,
                schema=_avec_champs_internes(list(charge.schema)),
                sous_cartes=(
                    SousCarte(
                        tuile=Tuile(colonne=0, ligne=0, bbox=tuple(map(float, frame.total_bounds))),
                        chemin=sortie,
                        n_entites=int(len(frame)),
                    ),
                ),
                lineage=lineage,
                est_decoupee=False,
                gardien=gardien_travail,
                prefixe=prefixe,
                role=role,
                warnings=list(charge.warnings),
            )

        info = _info_source(chemin)
        lineage = Lineage()
        lineage.add_file_source(
            display_path=display_path,
            file_format=chemin.suffix.lower(),
            digest=_readers.file_digest(chemin),
            size_bytes=taille,
            native_crs=str(info["crs"] or ""),
        )
        lineage.set_crs(natif=str(info["crs"] or ""), travail=working_crs, methode="to_crs")
        return cls._decouper(
            chemin,
            gardien_travail=gardien_travail,
            prefixe=prefixe,
            dossier=dossier,
            layer_id=layer_id,
            display_path=display_path,
            working_crs=working_crs,
            types_attributs=types_attributs,
            role=role,
            info=info,
            lineage=lineage,
            taille=taille,
        )

    @classmethod
    def _decouper(
        cls,
        chemin: Path,
        *,
        gardien_travail: WorkspaceGuard,
        prefixe: str,
        dossier: Path,
        layer_id: str,
        display_path: str,
        working_crs: str,
        types_attributs: dict[str, str] | None,
        role: str,
        info: dict[str, Any],
        lineage: Lineage,
        taille: int,
    ) -> CarteGeree:
        """Lecture en flux, identifiant posé avant la découpe, une passe.

        L'ordre des trois gestes n'est pas négociable : on **lit** un lot, on
        **numérote** ses entités, puis on **coupe**. Numéroter après la coupe
        donnerait un identifiant par morceau, c'est-à-dire aucun moyen de
        reconstituer l'entité d'origine.
        """
        import pandas as pd

        tuiles = _grille_pour(info["bornes"], n_entites=info["n_entites"])
        tampons: dict[tuple[int, int], list[Any]] = {}
        comptes: dict[tuple[int, int], int] = {}
        chemins = {
            (t.colonne, t.ligne): dossier / f"{layer_id}_{t.colonne}_{t.ligne}.gpkg"
            for t in tuiles
        }
        schema: list[dict[str, Any]] | None = None
        table: TableAttributs | None = None
        prochain_id = 0
        reparees = 0

        def vider(cle: tuple[int, int]) -> None:
            morceaux = tampons.pop(cle, [])
            if not morceaux:
                return
            bloc = pd.concat(morceaux, ignore_index=True)
            destination = chemins[cle]
            bloc.to_file(
                str(destination), driver="GPKG", mode="a" if destination.exists() else "w"
            )
            comptes[cle] = comptes.get(cle, 0) + len(bloc)

        for meta, colonne_geometrie, lot in _lots(chemin):
            frame = _lot_en_frame(lot, colonne_geometrie, meta["crs"], working_crs)
            if schema is None:
                # Avant la numerotation : la table decrit les champs de
                # l'utilisateur, pas ceux que la decoupe ajoute.
                schema = _schema_depuis_frame(frame)
                table = TableAttributs.depuis_schema(schema, types_attributs)

            frame[CHAMP_ID_ORIGINE] = range(prochain_id, prochain_id + len(frame))
            prochain_id += len(frame)
            decoupes, n = _couper(frame, tuiles, additifs=table.additifs())
            reparees += n
            for cle, morceaux in decoupes.items():
                tampons.setdefault(cle, []).append(morceaux)
                if sum(len(m) for m in tampons[cle]) >= LIGNES_AVANT_ECRITURE:
                    vider(cle)

        for cle in list(tampons):
            vider(cle)

        if schema is None or table is None:
            raise MappingError(
                f"'{display_path}' ne porte aucune entité : rien à découper.", hint=_HINT
            )
        schema = _avec_champs_internes(schema)

        ecrites = tuple(
            SousCarte(tuile=t, chemin=chemins[(t.colonne, t.ligne)],
                      n_entites=comptes[(t.colonne, t.ligne)])
            for t in tuiles
            if comptes.get((t.colonne, t.ligne), 0) > 0
        )
        if not ecrites:
            raise MappingError(
                f"Le découpage de '{display_path}' n'a produit aucune sous-carte.", hint=_HINT
            )

        return cls(
            layer_id=layer_id,
            display_path=display_path,
            crs=CodeEPSG.travail(working_crs),
            table=table,
            schema=schema,
            sous_cartes=ecrites,
            lineage=lineage,
            est_decoupee=True,
            gardien=gardien_travail,
            prefixe=prefixe,
            role=role,
            warnings=[
                f"'{display_path}' pese {taille / 1024 / 1024:.0f} Mo : il a ete decoupe en "
                f"{len(ecrites)} sous-cartes. Les entites a cheval sur une frontiere ont ete "
                f"coupees, et leurs champs additifs repartis au prorata de la surface -- la "
                f"refusion a l'ecriture finale les reconstitue par '{CHAMP_ID_ORIGINE}'.",
                *_alerte_reparations(reparees),
            ],
        )

    @classmethod
    def depuis_frame(
        cls,
        frame: Any,
        *,
        gardien_travail: WorkspaceGuard,
        prefixe: str,
        layer_id: str,
        display_path: str,
        crs: CodeEPSG,
        schema: list[dict[str, Any]],
        table: TableAttributs,
        lineage: Lineage | None = None,
        role: str = "donnee",
        warnings: list[str] | None = None,
    ) -> CarteGeree:
        """Le résultat d'une opération, rangé dans le dossier de travail.

        C'est la **seule** façon pour une opération de rendre une carte :
        elle produit des entités, elle n'en décide pas le rangement. Si le
        résultat est trop nombreux pour une sous-carte, il est redécoupé ici,
        sans que l'opération ait eu à le savoir.

        **Les deux champs de service se conservent quand ils sont là.** Un
        résultat calculé sur une carte déjà découpée porte déjà son
        `_id_origine` et sa part : les réattribuer perdrait le lien avec
        l'entité d'origine, donc la refusion finale. Ils ne sont posés que
        lorsqu'ils manquent — une carte née d'une opération qui fabrique des
        entités, comme `grille`, n'a pas d'origine à retrouver.
        """
        dossier = _dossier_pret(gardien_travail, prefixe)
        sortie = frame.copy()
        if CHAMP_ID_ORIGINE not in sortie.columns:
            sortie[CHAMP_ID_ORIGINE] = range(len(sortie))
        if CHAMP_PART_MESURE not in sortie.columns:
            sortie[CHAMP_PART_MESURE] = 1.0

        complet = _avec_champs_internes([c for c in schema if not _est_interne(c)])
        commun = {
            "layer_id": layer_id,
            "display_path": display_path,
            "crs": crs,
            "table": table,
            "schema": complet,
            "lineage": lineage if lineage is not None else Lineage(),
            "gardien": gardien_travail,
            "prefixe": prefixe,
            "role": role,
            "warnings": list(warnings or []),
        }

        if len(sortie) <= CIBLE_ENTITES_PAR_TUILE:
            chemin = dossier / f"{layer_id}.gpkg"
            sortie.to_file(str(chemin), driver="GPKG")
            bornes = tuple(map(float, sortie.total_bounds))
            return cls(
                **commun,
                sous_cartes=(
                    SousCarte(
                        tuile=Tuile(colonne=0, ligne=0, bbox=bornes),
                        chemin=chemin,
                        n_entites=int(len(sortie)),
                    ),
                ),
                est_decoupee=False,
            )

        tuiles = _grille_pour(tuple(map(float, sortie.total_bounds)), n_entites=len(sortie))
        ecrites: list[SousCarte] = []
        decoupes, reparees = _couper(sortie, tuiles, additifs=table.additifs())
        commun["warnings"] = [
            *commun["warnings"],
            f"'{display_path}' porte {len(sortie)} entites : il a ete decoupe en "
            f"{len(decoupes)} sous-cartes. Les entites a cheval sur une frontiere ont ete "
            f"coupees, et leurs champs additifs repartis au prorata -- la refusion a "
            f"l'ecriture finale les reconstitue par '{CHAMP_ID_ORIGINE}'.",
            *_alerte_reparations(reparees),
        ]
        for cle, morceaux in decoupes.items():
            tuile = next(t for t in tuiles if (t.colonne, t.ligne) == cle)
            chemin = dossier / f"{layer_id}_{cle[0]}_{cle[1]}.gpkg"
            morceaux.to_file(str(chemin), driver="GPKG")
            ecrites.append(SousCarte(tuile=tuile, chemin=chemin, n_entites=int(len(morceaux))))
        if not ecrites:
            raise MappingError(
                f"Le rangement de '{display_path}' n'a produit aucune sous-carte.", hint=_HINT
            )
        return cls(
            **commun,
            sous_cartes=tuple(ecrites),
            est_decoupee=True,
        )


def _est_interne(champ: dict[str, Any]) -> bool:
    return str(champ.get("name")) in CHAMPS_DE_SERVICE


def refusionner(frame: Any, table: TableAttributs) -> tuple[Any, list[str]]:
    """Recolle les morceaux d'une même entité, chaque champ selon son type.

    **Le geste inverse de la découpe, et le seul endroit où les quatre types
    se séparent réellement.** Additif : somme. Intensif : moyenne pondérée par
    la part. Fixe : la valeur, plus un constat si deux morceaux la
    contredisent. Non reconstituable : un trou, et le trou se dit.

    Rend la carte recollée **et ses avertissements**. Ceux-ci ne sont pas
    décoratifs : ce sont les seuls endroits où une perte s'annonce, puisque
    aucune des quatre opérations ne lève d'erreur — recoller des morceaux
    réussit toujours, c'est le résultat qui peut être faux.

    Sert deux fois : à l'écriture finale, et avant toute opération qui a
    besoin d'entités entières plutôt que de morceaux.
    """
    import pandas as pd

    avertissements: list[str] = []
    if CHAMP_ID_ORIGINE not in frame.columns or frame.empty:
        return frame, avertissements

    travail = frame.copy()
    if CHAMP_PART_MESURE not in travail.columns:
        travail[CHAMP_PART_MESURE] = 1.0
    poids = travail[CHAMP_PART_MESURE]

    presents = [a for a in table.attributs if a.nom in travail.columns]
    ponderes: dict[str, str] = {}
    agg: dict[str, Any] = {CHAMP_PART_MESURE: "sum"}
    for attribut in presents:
        if attribut.se_repartit:
            agg[attribut.nom] = "sum"
        elif attribut.se_moyenne:
            temporaire = f"__pondere__{attribut.nom}"
            travail[temporaire] = travail[attribut.nom] * poids
            ponderes[attribut.nom] = temporaire
            agg[temporaire] = "sum"
            agg[attribut.nom] = "first"
        else:
            agg[attribut.nom] = "first"

    # Le desaccord se mesure avant de recoller : apres, la valeur ecartee a
    # disparu et plus rien ne dit qu'il y en avait deux.
    origines = {a.nom: a.source_name for a in presents}
    fixes = [a.nom for a in presents if a.type == FIXE]
    if fixes:
        discordants = travail.groupby(CHAMP_ID_ORIGINE)[fixes].nunique(dropna=False)
        for nom in fixes:
            combien = int((discordants[nom] > 1).sum())
            if combien:
                avertissements.append(
                    f"'{origines[nom]}' est declare fixe mais {combien} entite(s) portent des "
                    f"valeurs differentes selon le morceau : la premiere a ete retenue."
                )

    recollee = travail.dissolve(by=CHAMP_ID_ORIGINE, aggfunc=agg, as_index=False)

    for nom, temporaire in ponderes.items():
        # `nan` et non `pd.NA` : le quotient reste un flottant, donc une
        # entite de part nulle rend une valeur manquante plutot qu'une colonne
        # d'objets que `astype(float)` refuserait ensuite.
        total = recollee[CHAMP_PART_MESURE].replace(0.0, float("nan"))
        recollee[nom] = (recollee[temporaire] / total).astype(float)
        recollee = recollee.drop(columns=[temporaire])

    perdus = [a.nom for a in presents if a.se_perd]
    coupes = travail.groupby(CHAMP_ID_ORIGINE).size()
    n_coupees = int((coupes > 1).sum())
    if perdus and n_coupees:
        recollee[perdus] = pd.NA
        noms = ", ".join(a.source_name for a in presents if a.se_perd)
        avertissements.append(
            f"{noms} : grandeur qu'aucune recombinaison ne retrouve apres une coupe. "
            f"La colonne a ete videe sur les {n_coupees} entite(s) coupee(s) plutot que de "
            f"rendre un nombre calcule sur des bords qui n'existaient pas."
        )
    return recollee, avertissements


def _ordre_serpentin(sous_cartes: list[SousCarte]) -> list[SousCarte]:
    """Les sous-cartes ordonnées pour que deux voisines dans la liste le soient
    aussi sur le terrain.

    Colonne par colonne, en remontant une colonne sur deux. Un parcours par
    ligne « télévision » ramène le curseur à l'autre bout à chaque fin de
    ligne, et fait donc relire toute une colonne de voisines à chaque retour ;
    le serpentin ne change jamais que d'un cran. C'est ce qui fait que
    `decharger(sauf=…)` retire une colonne et en charge une, au lieu de vider
    le cache à chaque pas.
    """
    return sorted(
        sous_cartes,
        key=lambda s: (
            s.tuile.colonne,
            -s.tuile.ligne if s.tuile.colonne % 2 else s.tuile.ligne,
        ),
    )


def table_de_sortie(
    table: TableAttributs,
    schema_entree: list[dict[str, Any]],
    schema_sortie: list[dict[str, Any]],
    types_crees: dict[str, str],
    *,
    operation: str,
) -> TableAttributs:
    """La table de la carte produite — et le refus si une colonne n'est pas typée.

    **Une colonne créée sans type déclaré n'existe pas.** Le refus se fait ici,
    en un seul endroit, pour les trois familles à la fois : chaque champ du
    schéma de sortie absent du schéma d'entrée doit figurer dans `types_crees`.

    La raison est qu'à la refusion il sera trop tard. La géométrie d'origine
    n'existera plus, personne ne saura si « aire_m2 » a été calculée avant ou
    après la découpe, et le défaut `fixe` — sûr pour un champ de
    l'utilisateur, dont on ignore légitimement la nature — deviendrait ici une
    négligence : une opération qui vient d'écrire une aire **sait** que c'est
    une aire. Ce qu'on ignore se déclare par défaut ; ce qu'on sait se dit.

    Le contrôle joue dans les deux sens. Une déclaration qui ne correspond à
    aucune colonne créée est refusée aussi : sans cela, une faute de frappe
    laisserait la colonne réelle sans type et la déclaration sans effet, sans
    qu'aucune erreur ne soit levée — exactement le silence que ce contrôle
    existe pour rompre.
    """
    avant = {str(c["name"]) for c in schema_entree}
    creees = [c for c in schema_sortie if str(c["name"]) not in avant and not _est_interne(c)]
    noms = {str(c["name"]) for c in creees}

    manquants = sorted(n for n in noms if n not in types_crees)
    if manquants:
        raise MappingError(
            f"'{operation}' cree la ou les colonnes {', '.join(manquants)} sans declarer leur "
            f"type. Une colonne dont on ignore le comportement au bord d'une tuile ne peut "
            f"pas etre refusionnee.",
            hint=f"Types admis : {', '.join(ATT_TYPES)}. Declare-les dans 'types_crees'.",
        )
    inventes = sorted(n for n in types_crees if n not in noms)
    if inventes:
        reelles = ", ".join(sorted(noms)) or "(aucune)"
        raise MappingError(
            f"'{operation}' declare un type pour {', '.join(inventes)}, qui ne fait pas partie "
            f"des colonnes qu'elle cree. Colonnes creees : {reelles}.",
            hint="Une declaration sans colonne laisse la vraie colonne sans type.",
        )
    return table.avec(
        *(
            Attribut(
                nom=str(c["name"]),
                source_name=str(c.get("source_name") or c["name"]),
                type=type_canonique(types_crees[str(c["name"])]),
            )
            for c in creees
        )
    )


def _boite(bbox: Bbox) -> Any:
    from shapely.geometry import box

    return box(*bbox)


def _avec_champs_internes(schema: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Le schéma de la couche, suivi des deux champs posés par la découpe.

    Ils viennent **après** la construction de la table : ce sont des champs de
    service, pas des attributs de l'utilisateur, et les typer reviendrait à
    demander comment recoller un identifiant.
    """
    return [
        *schema,
        {"name": CHAMP_ID_ORIGINE, "source_name": CHAMP_ID_ORIGINE, "type": "entier",
         "n_missing": 0},
        {"name": CHAMP_PART_MESURE, "source_name": CHAMP_PART_MESURE, "type": "nombre",
         "n_missing": 0},
    ]


def _schema_depuis_frame(frame: Any) -> list[dict[str, Any]]:
    from .primitives.readers import field_type

    nom_geometrie = frame.geometry.name
    return [
        {
            "name": str(c),
            "source_name": str(c),
            "type": field_type(frame[c]),
            "n_missing": int(frame[c].isna().sum()),
        }
        for c in frame.columns
        if c != nom_geometrie
    ]


__all__ = [
    "CHAMP_ID_ORIGINE",
    "CHAMP_PART_MESURE",
    "CIBLE_ENTITES_PAR_TUILE",
    "LIGNES_AVANT_ECRITURE",
    "SEUIL_LEGER_OCTETS",
    "TAILLE_LOT",
    "PORTEES",
    "PORTEE_CARTE",
    "PORTEE_ENTITE",
    "PORTEE_MORCEAU",
    "CarteGeree",
    "SousCarte",
    "refusionner",
    "table_de_sortie",
]
