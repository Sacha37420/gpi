"""Le catalogue de trames : des formes de diapositive, verifiees contre un modele.

Une **trame** n'est pas une mise en page. Une mise en page appartient au fichier
et vient de sa charte ; une trame est une **intention de contenu** -- « un titre
de section », « deux colonnes comparees », « une image legendee » -- que l'on
cherche a poser sur les mises en page que le fichier offre reellement.

D'ou la seule operation qui compte ici : **l'appariement**. Une trame declare ce
dont elle a besoin (`besoins`), la mise en page declare ce qu'elle porte
(`corps_disponibles` et ses espaces reserves), et l'appariement dit lesquelles
peuvent l'accueillir. Sans lui, un agent choisit un index de mise en page au
jugé et découvre à l'ecriture qu'il n'y a pas de second corps.

## Le catalogue est ferme, et c'est ce qui le rend verifiable

Huit trames, pas davantage. Une trame de plus se declare ici, avec ses besoins,
et l'appariement la verifie comme les autres. **Il n'existe aucun moyen de
fournir une trame libre** : ni par un parametre, ni par un dictionnaire. Une
trame inventee a l'appel serait une forme que rien n'a verifiee.

## Ce que la verification ne prouve pas -- limite a dire, pas a taire

L'appariement s'exerce sur ce que **python-pptx rapporte** des mises en page
d'un fichier : le type d'un espace reserve et son `idx`. Deux consequences a
enoncer plutot qu'a laisser croire :

1. **une trame « compatible » n'est pas une trame qui rendra bien.** L'appariement
   verifie qu'un emplacement existe et accepte du texte, pas qu'il a la taille,
   la position ou la police attendues. Le budget de texte (`pptx_inspect` en
   `mises_en_page`) repond a cette seconde question, separement ;
2. **une verification exercee contre un modele fabrique par python-pptx ne
   prouve rien sur les modeles de la maison.** Le modele par defaut de
   python-pptx porte onze mises en page regulieres, aux types d'espaces reserves
   canoniques ; un `.potx` d'entreprise porte des espaces reserves renommes,
   parfois sans type exploitable, parfois clones a la main. **L'appariement
   rendra alors « aucune mise en page compatible » sur un fichier qui convient
   parfaitement a l'oeil.** C'est un faux negatif, il se dit, et il ne se
   contourne pas en relachant le critere -- ce qui produirait des faux positifs
   silencieux, bien pires.

C'est le meme registre que « ce metafichier n'est pas mesurable » : la
passerelle dit ce qu'elle ne sait pas, plutot que de rendre un nombre qui
rassure.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: Les roles qu'une trame peut reclamer. Fermes, comme le catalogue : un role
#: invente ne serait verifiable contre rien.
#:
#: **Il n'y a que deux roles, et pas trois.** On attendrait un `sous_titre`
#: distinct ; il n'existe pas ici parce qu'il n'existe pas dans la donnee :
#: `slides.BODY_TYPES` vaut `("BODY", "OBJECT", "SUBTITLE")`, donc un
#: sous-titre **est** un corps du point de vue de `corps_disponibles`. Declarer
#: un role `sous_titre` obligerait a le rechercher par un autre chemin que celui
#: qui rend la liste, et deux chemins pour une meme question finissent par
#: diverger. Une trame d'ouverture reclame donc « un titre et un corps », le
#: corps etant le sous-titre.
ROLES = ("titre", "corps")


@dataclass(frozen=True)
class Trame:
    """Une forme de diapositive, decrite par ce qu'elle reclame."""

    nom: str
    intention: str
    #: Nombre d'emplacements de corps necessaires. 0 pour une diapositive de
    #: section, 2 pour une comparaison. Un sous-titre compte comme un corps.
    corps: int = 0
    titre: bool = True
    #: Ce que la trame ne garantit pas, dit a l'avance.
    reserve: str = ""

    @property
    def besoins(self) -> list[str]:
        requis = ["titre"] if self.titre else []
        return requis + ["corps"] * self.corps


#: **Le catalogue ferme.** Chaque entree dit ce qu'elle reclame et ce qu'elle ne
#: promet pas. L'ordre est celui d'un deroule ordinaire, de l'ouverture a la fin.
CATALOGUE: dict[str, Trame] = {
    t.nom: t
    for t in (
        Trame(
            nom="ouverture",
            intention="Diapositive de titre : le sujet, et qui parle.",
            corps=1,
            reserve="Le corps demande est le sous-titre : OOXML le classe parmi les corps.",
        ),
        Trame(
            nom="section",
            intention="Separateur de partie : un titre seul, qui annonce la suite.",
            corps=0,
        ),
        Trame(
            nom="contenu",
            intention="Un titre et un corps a puces. La trame la plus courante.",
            corps=1,
        ),
        Trame(
            nom="comparaison",
            intention="Deux corps cote a cote : avant/apres, pour/contre.",
            corps=2,
            reserve=(
                "L'appariement ne dit pas lequel des deux corps est a gauche :"
                " l'ordre des `idx` suit la mise en page, pas la lecture."
            ),
        ),
        Trame(
            nom="image_legendee",
            intention="Une image et sa legende ; le corps porte la legende.",
            corps=1,
            reserve=(
                "L'image elle-meme se pose par `ajouter_image`, en pouces :"
                " la trame reserve la legende, pas le cadre de l'image."
            ),
        ),
        Trame(
            nom="citation",
            intention="Une phrase mise en avant, sans puces.",
            corps=1,
            reserve="Rien ne force le style « citation » : c'est un corps ordinaire.",
        ),
        Trame(
            nom="tableau",
            intention="Un titre, et la place d'un tableau pose en pouces.",
            corps=0,
            reserve=(
                "Le tableau se pose par `ajouter_tableau` et ne remplit aucun"
                " espace reserve : la trame ne reserve que le titre."
            ),
        ),
        Trame(
            nom="fin",
            intention="Diapositive de cloture : remerciements, contact.",
            corps=1,
            reserve="Le corps porte le contact ; aucune mise en page « fin » n'existe en propre.",
        ),
    )
}


@dataclass
class Appariement:
    """Le resultat d'une trame confrontee aux mises en page d'un fichier."""

    trame: str
    compatibles: list[dict[str, object]] = field(default_factory=list)
    motif: str = ""

    @property
    def possible(self) -> bool:
        return bool(self.compatibles)


def apparier(trame: Trame, mises_en_page: list[dict]) -> Appariement:
    """Quelles mises en page du fichier peuvent accueillir cette trame ?

    `mises_en_page` est la liste rendue par le controleur : chaque entree porte
    `index_global`, `nom`, `titre_disponible` et `corps_disponibles` (les `idx`
    qui acceptent du texte). **Les noms sont ceux de `slides.py`, relus dans le
    code plutot que supposes** : une faute de clef ici ne leverait pas, elle
    rendrait « aucune mise en page compatible » sur tous les fichiers.

    **Le critere est la capacite, pas la ressemblance de nom.** Une mise en page
    nommee « Comparaison » qui n'offre qu'un seul corps ne peut pas porter la
    trame `comparaison`, et c'est le compte d'`idx` qui tranche -- pas son
    intitule, qu'une charte maison peut avoir traduit ou renomme.
    """
    retenues: list[dict[str, object]] = []
    raisons: list[str] = []
    for mep in mises_en_page:
        if mep.get("index_global") is None:
            # Une mise en page d'un second masque n'a pas d'index global :
            # `ajouter_diapositive` ne sait pas l'atteindre. L'annoncer
            # compatible rendrait un numero que l'outil refuserait.
            continue
        corps = list(mep.get("corps_disponibles") or [])
        manques = []
        if trame.titre and not mep.get("titre_disponible"):
            manques.append("aucun espace reserve au titre")
        if len(corps) < trame.corps:
            manques.append(f"{len(corps)} corps disponible(s) pour {trame.corps} demande(s)")
        if manques:
            raisons.append(f"{mep.get('nom', '?')} : {', '.join(manques)}")
            continue
        retenues.append(
            {
                "index_global": mep["index_global"],
                "nom": mep.get("nom", ""),
                "corps_a_employer": corps[: trame.corps],
            }
        )

    appariement = Appariement(trame=trame.nom, compatibles=retenues)
    if not retenues:
        appariement.motif = (
            "Aucune mise en page ne porte ce qu'il faut. "
            + ("Details : " + " ; ".join(raisons[:5]) if raisons else "")
            + " Une charte maison dont les espaces reserves ont ete renommes ou"
            " clones a la main peut rendre un refus ici alors que le fichier"
            " convient a l'oeil : dans ce cas, choisis la mise en page toi-meme"
            " plutot que de forcer la trame."
        ).strip()
    return appariement


def catalogue_pour(mises_en_page: list[dict]) -> list[dict[str, object]]:
    """Le catalogue entier, confronte a un fichier reel."""
    rendu: list[dict[str, object]] = []
    for trame in CATALOGUE.values():
        appariement = apparier(trame, mises_en_page)
        entree: dict[str, object] = {
            "trame": trame.nom,
            "intention": trame.intention,
            "besoins": trame.besoins,
            "compatible": appariement.possible,
            "mises_en_page_possibles": appariement.compatibles,
        }
        if trame.reserve:
            entree["reserve"] = trame.reserve
        if appariement.motif:
            entree["motif"] = appariement.motif
        rendu.append(entree)
    return rendu
