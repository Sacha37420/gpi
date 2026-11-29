"""`CarteVecteur` : une couche vectorielle chargée — entités, champs, lignée.

**Pas de classe mère commune avec `CarteRaster`** (synthèse, §2/§3
« divergences » — décision du dossier B, dossier D confirme indépendamment
côté écriture) : les deux ne partagent aucun champ métier réel, seulement des
champs de description de fichier générique (`path`, `format`, `warnings`).
Composition, pas héritage — voir `objects.py` pour le catalogue fermé qui les
réunit sans les faire hériter l'une de l'autre.

**Cette classe ne se construit pas directement, et ce n'est pas une
convention : `__post_init__` refuse.** Seul `CarteGeree` — le gestionnaire —
la bâtit, à l'intérieur de `construction_par_le_gestionnaire()`.

La raison est la seule qui compte ici : **une `CarteVecteur` est déjà
chargée.** Qui peut en construire une peut charger un fichier entier sans que
personne ait mesuré sa taille, et c'est exactement ce qui faisait qu'un
GeoJSON de dix gigaoctets n'avait aucun chemin autre que « tout en mémoire ».
Le découpage ne s'ajoute pas à une classe qui charge : il remplace la
décision de charger. Laisser la construction ouverte « pour les tests »
aurait gardé ouverte la porte que la refonte existe pour fermer — un test qui
passe par le gestionnaire éprouve le vrai chemin, un test qui court-circuite
n'éprouve que lui-même.

**Le gardien n'est ni reçu ni porté par cet objet** (invariant n°1 du to_do
§1.5) : les chemins arrivent déjà résolus, et la lecture reste celle
d'`aiw.mapping.readers`, inchangée — cette classe n'en réimplémente rien.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

from ..errors import LayerError
from .attributs import CHAMPS_DE_SERVICE
from .crs import CodeEPSG
from .objects import garantie, register_carte_class
from .primitives.lineage import Lineage

#: Profondeur d'autorisation de construction. Un `ContextVar` et non une
#: variable de module : deux chantiers menés en parallèle ne doivent pas
#: pouvoir s'ouvrir mutuellement le verrou.
_CONSTRUCTION: ContextVar[int] = ContextVar("aiw_carte_vecteur_construction", default=0)

_REFUS = (
    "Une CarteVecteur ne se construit pas directement : elle est deja chargee, et decider "
    "de charger est le role du gestionnaire. Passe par CarteGeree -- depuis_fichier() pour "
    "une source, depuis_frame() pour un resultat d'operation."
)


@contextlib.contextmanager
def construction_par_le_gestionnaire() -> Iterator[None]:
    """Ouvre le verrou, le temps d'un bloc, pour `CarteGeree` **seul**.

    Réentrant : un gestionnaire qui en appelle un autre — une opération à deux
    cartes, par exemple — ne referme pas le verrou sous les pieds du premier.
    """
    jeton = _CONSTRUCTION.set(_CONSTRUCTION.get() + 1)
    try:
        yield
    finally:
        _CONSTRUCTION.reset(jeton)

#: `donnee` : une mesure. `fond_de_plan` : des pixels de rendu, dont aucune
#: valeur ne se lit (interdit n°11 du to_do) — une opération qui lit des
#: valeurs doit pouvoir le refuser par le type, pas par une convention.
ROLES: tuple[str, ...] = ("donnee", "fond_de_plan")


@register_carte_class
@dataclass
class CarteVecteur:
    """Entités, attributs, système de coordonnées, lignée — rien d'autre.

    **Cette classe n'ajoute aucune colonne.** Elle en a porté une —
    `_id_stable`, posée à la construction pour dédupliquer une entité
    dupliquée entre tuiles — et c'est un défaut qui a été corrigé, pas une
    simplification : la colonne entrait dans le schéma des résultats
    d'opération alors qu'elle était absente de celui des entrées, et elle
    s'accumulait d'une étape à l'autre. L'identité dont la refusion a besoin
    est `_id_origine`, posée par `CarteGeree` **avant la découpe** — le seul
    moment où elle a un sens, puisque c'est la découpe qu'elle sert à défaire.
    """

    layer_id: str
    role: str
    crs: CodeEPSG
    frame: Any  # geopandas.GeoDataFrame — importé paresseusement par le lecteur.
    schema: list[dict[str, Any]]
    lineage: Lineage
    warnings: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if _CONSTRUCTION.get() <= 0:
            raise LayerError(_REFUS, hint="Voir la docstring du module carte_vecteur.")
        if self.role not in ROLES:
            raise LayerError(
                f"Rôle de couche inconnu : {self.role!r}. Attendu : {', '.join(ROLES)}.",
                hint="Une couche est 'donnee' (une mesure) ou 'fond_de_plan' (des pixels "
                "de rendu, sans valeur lisible).",
            )

    # ----------------------------------------------------------------- lecture

    @property
    def n_features(self) -> int:
        return int(len(self.frame))

    @property
    def geometry_types(self) -> list[str]:
        """Types de géométrie réellement présents — `[]` si la couche est vide."""
        presentes = self.frame.geometry[~self.frame.geometry.isna()]
        if not len(presentes):
            return []
        return sorted({str(t) for t in presentes.geom_type.unique()})

    def colonnes(self) -> list[str]:
        """Noms internes des champs de l'utilisateur, géométrie exclue.

        **Les champs de service n'y figurent pas.** `_id_origine` et
        `_part_mesure` sont des outils de la passerelle : les exposer ici les
        ferait apparaître dans les noms qu'une expression de filtre peut
        nommer et dans ce qu'un message d'erreur liste comme « champs réels »,
        et un filtre proposé sur `_part_mesure` n'aurait aucun sens pour qui
        lit la couche.
        """
        return [str(c["name"]) for c in self.schema if str(c["name"]) not in CHAMPS_DE_SERVICE]

    def columns(self) -> list[str]:
        """Alias exact de `colonnes()`, au nom qu'attend `_common.boolean_mask`
        (lot 4, `operations_attributaires.filter_attributs`).

        Même motif que `column()`/`source_name()` au lot 2 : ces deux méthodes
        reprennent le contrat de `LayerRef` à l'identique pour que les
        fonctions de bas niveau d'`aiw.mapping.operations._common` réemploient
        `CarteVecteur` par duck-typing, sans réécriture. `boolean_mask()`
        appelle `ref.columns()` ; sans cet alias, l'appel lèverait
        `AttributeError` malgré une géométrie et un contrat par ailleurs
        identiques.
        """
        return self.colonnes()

    def column(self, demande: Any, *, quoi: str = "Champ") -> str:
        """Nom interne d'un champ désigné par son nom d'origine ou son nom interne.

        **Interdit n°4, tenu en un seul endroit** (reprise exacte de
        `aiw.mapping.operations.LayerRef.column()` — même contrat, même
        message) : un nom inconnu lève une erreur qui liste les noms réels,
        jamais un rapprochement au plus proche.
        """
        nom = str(demande or "").strip()
        par_origine = {
            str(c["source_name"]): str(c["name"])
            for c in self.schema
            if str(c["name"]) not in CHAMPS_DE_SERVICE
        }
        internes = set(par_origine.values())
        if nom in par_origine:
            return par_origine[nom]
        if nom in internes:
            return nom
        reels = ", ".join(sorted(par_origine)) or "(aucun)"
        raise LayerError(
            f"{quoi} '{demande}' absent de la couche '{self.layer_id}'. Champs réels : "
            f"{reels}.",
            hint="Les noms de champs se lisent sur la couche, jamais de mémoire.",
        )

    def source_name(self, interne: str) -> str:
        """Nom d'origine d'un champ : celui que les cartes et les exports affichent."""
        for champ in self.schema:
            if str(champ["name"]) == interne:
                return str(champ["source_name"])
        return interne

    @garantie
    def refuser_si_fond_de_plan(self, *, operation: str) -> None:
        """Un fond de plan ne fonde aucun calcul de valeur (interdit n°11).

        Marquée `@garantie` : une éventuelle sous-classe qui la redéfinirait
        devra appeler `super()` (garde n°2), faute de quoi elle affaiblirait
        ce refus en silence.
        """
        if self.role == "fond_de_plan":
            raise LayerError(
                f"'{self.layer_id}' est un fond de plan : ses pixels sont des couleurs de "
                f"rendu, pas des valeurs. '{operation}' la refuse en entrée.",
                hint="Un fond de plan se pose sous une carte ; il ne se croise avec rien.",
            )


__all__ = ["ROLES", "CarteVecteur", "construction_par_le_gestionnaire"]
