"""Comment un attribut se comporte quand sa géométrie est **coupée**.

C'est la pièce qui rend le découpage honnête. Couper un polygone entre deux
tuiles ne pose aucune question tant qu'on ne regarde que la géométrie ; dès
qu'on regarde les attributs, il faut savoir ce que devient chaque valeur — et
surtout comment la reconstituer quand les morceaux se rejoignent à
l'écriture finale.

**Un type ne se lit pas sur la découpe, mais sur la refusion.** C'est le point
qui décide de tout le reste : deux des trois types ci-dessous se comportent de
la **même** façon quand on coupe — la valeur se recopie — et divergent
entièrement quand on recolle. Un module qui ne regarderait que la découpe
conclurait qu'il n'y a que deux types, et rendrait des densités fausses.

**Quatre comportements, et le vocabulaire de chacun.**

- `fixe` — la valeur ne dépend pas de l'étendue : un code INSEE, un nom, une
  catégorie. Chaque morceau porte la valeur entière. À la refusion elle se
  reprend telle quelle, et deux morceaux d'une **même** entité d'origine qui
  porteraient des valeurs différentes sont une incohérence, pas un arbitrage :
  la refusion la signale.
- `additif` — dit aussi **proportionnel à la surface**, ou **extensif** : une
  quantité que la surface porte. Une population, un nombre de logements, une
  aire, un linéaire. Chaque morceau reçoit la fraction correspondant à sa part
  de surface, et la refusion **somme**.
- `intensif` — un rapport : une densité, un taux, une moyenne, un prix au
  mètre carré. Il se recopie à la découpe **comme un `fixe`** — la densité
  d'un morceau est celle de l'entité — mais la refusion en fait une **moyenne
  pondérée par la surface**. C'est là que les deux se séparent : recoller un
  `intensif` comme un `fixe` rend un nombre plausible et faux dès que les
  morceaux ont des surfaces inégales ; le recoller comme un `additif` rend la
  densité multipliée par le nombre de morceaux.
- `non_reconstituable` — un périmètre, un indice de forme, un nombre de
  sommets. Couper crée des bords qui n'existaient pas : la valeur d'un morceau
  ne dit rien de celle de l'entité, et aucune des trois recombinaisons
  ci-dessus ne la retrouve. À la refusion la colonne devient un **trou**, et
  le trou se signale.

**Le type n'est pas deviné depuis le nom du champ.** « population » est
additif, « population_moyenne » est intensif, et aucune heuristique ne
distingue les deux sans se tromper un jour sur un fichier réel. Un champ non
déclaré vaut `fixe` — le seul des quatre défauts dont l'erreur se **voit** :
deux morceaux d'une même entité en désaccord sont détectables à la refusion,
là où un `additif` ou un `intensif` manqué se traduit silencieusement par une
valeur recopiée à l'identique dans chaque morceau.

**Un champ que la passerelle crée elle-même, en revanche, n'a pas de défaut :
son type est obligatoire.** L'utilisateur peut ignorer ce que devient sa
colonne « POP_EST » ; une opération qui vient d'écrire une aire, elle, sait
exactement ce qu'elle a écrit, et ne pas le dire serait une négligence, pas
une incertitude. C'est le contrat d'opération qui l'exige, avant que la
colonne n'existe.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..errors import MappingError

#: L'identité de l'entité **avant** la découpe. Posée pendant la lecture en
#: flux, elle est ce qui dit à la refusion quels morceaux formaient une même
#: entité — sans elle, couper serait irréversible.
CHAMP_ID_ORIGINE = "_id_origine"

#: La part d'un morceau dans son entité d'origine. « Mesure » et non
#: « surface » parce que la dimension décide : aire pour un polygone, longueur
#: pour une ligne, 1 pour un point. Prendre l'aire partout donnerait zéro des
#: deux côtés d'une ligne coupée, donc une part de 1 pour chaque morceau, donc
#: un champ additif **dupliqué** au lieu d'être réparti.
CHAMP_PART_MESURE = "_part_mesure"

#: Les deux champs que la passerelle pose elle-même. Ils vivent ici, avec les
#: types d'attributs, parce qu'ils n'existent que pour permettre de recombiner
#: des attributs ; et ils sont nommés ensemble parce que tout ce qui montre
#: des champs à l'utilisateur doit pouvoir les écarter d'un seul geste — un
#: filtre proposé sur `_part_mesure` n'aurait aucun sens pour lui.
CHAMPS_DE_SERVICE: tuple[str, ...] = (CHAMP_ID_ORIGINE, CHAMP_PART_MESURE)

#: La valeur ne dépend pas de l'étendue : elle se recopie sur chaque morceau
#: et se reprend telle quelle à la refusion.
FIXE = "fixe"

#: La valeur est une quantité **proportionnelle à la surface** — extensive :
#: elle se répartit au prorata à la découpe et se somme à la refusion.
ADDITIF = "additif"

#: La valeur est un rapport — densité, taux, moyenne : elle se recopie à la
#: découpe et se reconstitue par une moyenne pondérée par la surface.
INTENSIF = "intensif"

#: La valeur d'un morceau ne dit **rien** de celle de l'entité entière, et
#: aucune recombinaison ne la retrouve. Le périmètre en est l'archétype :
#: couper un polygone crée des bords qui n'existaient pas, donc la somme des
#: périmètres des morceaux dépasse celui de l'original, et leur moyenne ne veut
#: rien dire non plus. À la refusion, la colonne devient **un trou**, et le
#: trou se signale — c'est la seule réponse qui ne soit pas un nombre faux.
NON_RECONSTITUABLE = "non_reconstituable"

#: Les quatre comportements possibles au bord d'une tuile. Fermé à dessein :
#: un cinquième cas se déclare ici, il ne se devine pas à la découpe.
TYPES: tuple[str, ...] = (FIXE, ADDITIF, INTENSIF, NON_RECONSTITUABLE)

#: Synonymes admis à la déclaration, ramenés au type canonique. Le vocabulaire
#: varie d'un métier à l'autre — « extensif » chez un statisticien,
#: « proportionnel à la surface » chez un cartographe — et refuser un mot juste
#: parce qu'il n'est pas le nôtre ferait retomber le champ sur le défaut, donc
#: sur une valeur recopiée au lieu d'être répartie.
SYNONYMES: dict[str, str] = {
    "proportionnel_a_la_surface": ADDITIF,
    "proportionnel": ADDITIF,
    "extensif": ADDITIF,
    "densite": INTENSIF,
    "taux": INTENSIF,
    "moyenne": INTENSIF,
    "constant": FIXE,
    "categoriel": FIXE,
    "perimetre": NON_RECONSTITUABLE,
    "forme": NON_RECONSTITUABLE,
}

#: Défaut d'un champ non déclaré. `fixe` et non `additif` parce que c'est le
#: seul des trois dont l'erreur se voit : deux morceaux d'une même entité en
#: désaccord sont détectables, une quantité recopiée ne l'est pas.
TYPE_PAR_DEFAUT = FIXE

_HINT = (
    f"Types admis : {', '.join(TYPES)}. "
    f"'{ADDITIF}' est le type proportionnel a la surface (extensif) : une population, "
    f"un nombre de logements, une aire. '{INTENSIF}' est un rapport : une densite, un "
    f"taux, une moyenne, un prix au metre carre. Les deux se recopient a la decoupe et "
    f"ne se reconstituent pas de la meme facon -- c'est la refusion qui les separe. "
    f"'{NON_RECONSTITUABLE}' est une grandeur qu'aucune recombinaison ne retrouve, "
    f"comme un perimetre : la refusion vide la colonne plutot que d'inventer."
)


def type_canonique(valeur: str) -> str:
    """Le type déclaré, ramené à l'un des trois noms canoniques.

    Refuse plutôt que de retomber sur le défaut : un type mal orthographié qui
    deviendrait silencieusement `fixe` produirait exactement la faute que la
    déclaration existe pour éviter.
    """
    brut = str(valeur).strip().lower()
    if brut in TYPES:
        return brut
    if brut in SYNONYMES:
        return SYNONYMES[brut]
    raise MappingError(f"Type d'attribut inconnu : {valeur!r}.", hint=_HINT)


@dataclass(frozen=True)
class Attribut:
    """Un champ, son nom d'origine, et ce qu'il devient quand on coupe.

    `source_name` est le nom du producteur — celui que les cartes et les
    exports affichent, et que le dépôt refuse de perdre en cours de chaîne.
    """

    nom: str
    source_name: str
    type: str = TYPE_PAR_DEFAUT

    def __post_init__(self) -> None:
        try:
            canonique = type_canonique(self.type)
        except MappingError as exc:
            raise MappingError(
                f"Type d'attribut inconnu pour '{self.source_name}' : {self.type!r}.",
                hint=_HINT,
            ) from exc
        object.__setattr__(self, "type", canonique)

    @property
    def se_repartit(self) -> bool:
        """Vrai si la valeur doit être divisée au prorata de la surface.

        **Vrai pour le seul `additif`.** Un `intensif` se recopie à la découpe
        exactement comme un `fixe` : c'est la refusion qui les distingue.
        """
        return self.type == ADDITIF

    @property
    def se_moyenne(self) -> bool:
        """Vrai si la refusion doit pondérer la valeur par la surface."""
        return self.type == INTENSIF

    @property
    def se_perd(self) -> bool:
        """Vrai si la refusion doit vider la colonne plutôt que d'inventer."""
        return self.type == NON_RECONSTITUABLE


@dataclass(frozen=True)
class TableAttributs:
    """Le comportement de **tous** les champs d'une couche, en un seul endroit.

    Centralisée sur le gestionnaire de carte plutôt que dispersée sur chaque
    sous-carte : c'est la même table qui sert à répartir les valeurs à la
    découpe et à les reconstituer à la refusion, et deux tables qui
    divergeraient produiraient une somme qui ne retombe pas sur l'original.
    """

    attributs: tuple[Attribut, ...]

    @classmethod
    def depuis_schema(
        cls, schema: list[dict[str, object]], types: dict[str, str] | None = None
    ) -> TableAttributs:
        """Table bâtie sur le schéma réel de la couche, typée par déclaration.

        `types` désigne les champs par leur **nom d'origine** — celui que
        l'utilisateur lit dans son fichier, pas le nom interne. Un nom absent
        du schéma est refusé en listant les noms réels : c'est l'interdit n°4
        du dépôt, et une faute de frappe qui passerait inaperçue ferait
        recopier une population au lieu de la répartir.
        """
        declares = dict(types or {})
        par_origine = {str(c["source_name"]): str(c["name"]) for c in schema}
        inconnus = sorted(set(declares) - set(par_origine))
        if inconnus:
            reels = ", ".join(sorted(par_origine)) or "(aucun)"
            raise MappingError(
                f"Champ(s) inconnu(s) dans la déclaration de types : {', '.join(inconnus)}. "
                f"Champs réels : {reels}.",
                hint="Les noms de champs se lisent sur la couche, jamais de mémoire.",
            )
        return cls(
            attributs=tuple(
                Attribut(
                    nom=str(champ["name"]),
                    source_name=str(champ["source_name"]),
                    type=declares.get(str(champ["source_name"]), TYPE_PAR_DEFAUT),
                )
                for champ in schema
            )
        )

    def additifs(self) -> tuple[str, ...]:
        """Noms internes des champs à répartir au prorata de la surface."""
        return tuple(a.nom for a in self.attributs if a.se_repartit)

    def intensifs(self) -> tuple[str, ...]:
        """Noms internes des champs à moyenner en pondérant par la surface."""
        return tuple(a.nom for a in self.attributs if a.se_moyenne)

    def fixes(self) -> tuple[str, ...]:
        """Noms internes des champs qui se recopient et se reprennent tels quels."""
        return tuple(a.nom for a in self.attributs if a.type == FIXE)

    def perdus_a_la_refusion(self) -> tuple[str, ...]:
        """Noms internes des champs que la refusion videra, en le disant."""
        return tuple(a.nom for a in self.attributs if a.se_perd)

    def avec(self, *ajouts: Attribut) -> TableAttributs:
        """La table augmentée des colonnes qu'une opération vient de créer.

        Une colonne créée sans type déclaré n'arrive jamais jusqu'ici : c'est
        le contrat d'opération qui la refuse, en amont et sur toutes les
        familles à la fois. Ajouter le type au moment de la création est ce
        qui évite d'avoir à le retrouver à la refusion, où la géométrie
        d'origine n'existe plus pour le suggérer.
        """
        connus = {a.nom for a in self.attributs}
        return TableAttributs(
            attributs=(*self.attributs, *(a for a in ajouts if a.nom not in connus))
        )

    def recopies_a_la_decoupe(self) -> tuple[str, ...]:
        """Les champs que la découpe ne touche pas — `fixe` **et** `intensif`.

        Les rassembler ici évite l'erreur que la séparation en trois types
        invite : croire que trois types signifient trois traitements à la
        découpe, alors qu'il n'y en a que deux.
        """
        return tuple(a.nom for a in self.attributs if not a.se_repartit)

    def resume(self) -> dict[str, str]:
        """La table telle qu'un rapport l'affiche : nom d'origine -> type."""
        return {a.source_name: a.type for a in self.attributs}


__all__ = [
    "ADDITIF",
    "CHAMPS_DE_SERVICE",
    "CHAMP_ID_ORIGINE",
    "CHAMP_PART_MESURE",
    "FIXE",
    "INTENSIF",
    "NON_RECONSTITUABLE",
    "SYNONYMES",
    "TYPES",
    "TYPE_PAR_DEFAUT",
    "Attribut",
    "TableAttributs",
    "type_canonique",
]
