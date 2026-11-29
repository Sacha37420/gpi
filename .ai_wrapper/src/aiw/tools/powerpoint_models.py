"""Les operations de `pptx_inspect` et `pptx_op`, et leurs descriptions unifiees.

Ce module porte la **grammaire** de la famille PowerPoint consolidee : une union
discriminee par operation, dont le schema refuse une operation inconnue, une
valeur hors enumeration et un parametre obligatoire absent **avant** que le corps
de l'outil ne s'execute.

## Les descriptions unifiees, et pourquoi elles sont plus longues

Douze outils unitaires portaient des champs homonymes aux descriptions
divergentes : `width_inches` en avait **quatre** distinctes sur cinq emplois,
`slide_index` **trois** sur dix, `text` **trois** sur trois. Les fondre en
choisissant la plus courte aurait troque de la documentation contre un
pourcentage de schema. Chaque description ci-dessous est donc **reecrite pour
servir tous ses emplois**, et plusieurs sont de ce fait **plus longues que
chacune de celles qu'elles remplacent**. C'est le resultat correct : le cout est
mesure et rapporte, il n'est pas evite en rognant.

## Comment elles sont factorisees, et pourquoi pas autrement

Une description unifiee recopiee dans chaque variante coute **cher** : mesure
faite, les six ci-dessous pesaient 5 649 c. pour 966 c. de texte distinct, soit
**4 683 c. de pure recopie, un quart du schema**. Trois formes etaient possibles.

1. **Une constante Python partagee** (`Field(description=D_SLIDE_INDEX)`) ne
   factorise **rien** : pydantic recopie la chaine dans chaque variante. C'est la
   forme qui a produit les 4 683 c.
2. **Un modele imbrique** (`geometrie: Geometrie`) produit un vrai `$ref`, mais
   il est a rejeter : les **defauts et l'optionalite different d'une operation a
   l'autre** -- largeur 8 pouces pour un bloc de texte et un tableau, 6 pour un
   graphique, **facultative** pour une image et une figure reprise ou l'omettre
   conserve la taille native. Un modele partage ne porte qu'un defaut : le
   factoriser ainsi aurait **change silencieusement le comportement** de trois
   operations. Il ajoute en outre un etage d'appel.
3. **`TypeAliasType`** (PEP 695), la forme retenue. Pydantic hisse un alias nomme
   en `$defs` et le cite par `$ref`, **sans etage d'appel supplementaire**, et --
   verifie, pas suppose -- **chaque champ garde son propre defaut** (`{"$ref":
   ..., "default": 6.0}`), **son optionalite** (`anyOf` avec `null`) **et tous
   ses refus**.

**Une conclusion ecrite ici a d'abord ete fausse, et le dit.** La premiere
redaction de ce module affirmait que la factorisation etait impossible sans
changer les defauts. C'etait vrai de la forme 2 et faux en general : la forme 3
resout exactement ce probleme. La conclusion avait ete *raisonnee* et non
*mesuree* -- le defaut meme que ce lot a pour regle de ne plus commettre.

L'import vient de `typing_extensions` et non de `typing` : `TypeAliasType`
n'entre dans la bibliotheque standard qu'en Python 3.12, et `requires-python`
descend a 3.10.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# Seul `TypeAliasType` vient de `typing_extensions` : il n'entre dans la
# bibliotheque standard qu'en Python 3.12 et `requires-python` descend a 3.10.
# `Annotated`, lui, y est depuis 3.9.
from typing_extensions import TypeAliasType


class _Ferme(BaseModel):
    """Socle des variantes : **un champ inconnu est refuse, pas ignore.**

    Sans `extra="forbid"`, pydantic accepte et jette en silence tout champ qui
    n'est pas au schema. Pour une union a operation nommee, c'est le pire des
    comportements : `start` passe a une lecture de structure, `slide_index`
    passe a un remplacement global, et l'agent conclut que le parametre a agi.
    Un test a d'ailleurs attrape exactement cette promesse non tenue dans la
    premiere version de ce module -- la docstring annoncait le refus, le modele
    ne le faisait pas.

    Le socle ne porte **que** cette configuration : les champs partages passent
    par les alias nommes ci-dessus, pour que le schema les ecrive une fois.
    """

    model_config = ConfigDict(extra="forbid")

# --------------------------------------------------------------------------
# Descriptions unifiees. Un alias nomme par champ homonyme : pydantic l'ecrit
# une fois en `$defs`, chaque variante le cite par `$ref` et garde son defaut.
# --------------------------------------------------------------------------

IndexDeDiapositive = TypeAliasType(
    "IndexDeDiapositive",
    Annotated[
        int,
        Field(
            ge=0,
            description=(
                "Index de la diapositive visee, a partir de 0. Pour"
                " `deplacer_diapositive`, c'est celle qu'on deplace, `vers` etant"
                " sa position d'arrivee. Les index changent des qu'une diapositive"
                " est ajoutee, supprimee ou deplacee : relis avec `pptx_inspect`"
                " entre deux modifications."
            ),
        ),
    ],
)

BordGauche = TypeAliasType(
    "BordGauche",
    Annotated[
        float,
        Field(ge=0, description="Bord gauche, en pouces depuis le bord gauche de la diapositive."),
    ],
)

BordSuperieur = TypeAliasType(
    "BordSuperieur",
    Annotated[
        float,
        Field(ge=0, description="Bord superieur, en pouces depuis le haut de la diapositive."),
    ],
)

Largeur = TypeAliasType(
    "Largeur",
    Annotated[
        float,
        Field(
            gt=0,
            description=(
                "Largeur, en pouces. Pour une image ou une figure reprise,"
                " l'omettre conserve la taille native de la source ; pour un bloc"
                " de texte, un tableau ou un graphique, le defaut de l'operation"
                " s'applique."
            ),
        ),
    ],
)

Hauteur = TypeAliasType(
    "Hauteur",
    Annotated[
        float,
        Field(
            gt=0,
            description=(
                "Hauteur, en pouces. Pour une image, elle suit la largeur afin de"
                " preserver le rapport ; pour un tableau, l'omettre donne 0,4"
                " pouce par ligne."
            ),
        ),
    ],
)

TextePose = TypeAliasType(
    "TextePose",
    Annotated[
        str,
        Field(
            description=(
                "Texte pose. Les retours ligne creent des paragraphes -- des puces"
                " dans un corps de diapositive, des paragraphes dans un bloc libre"
                " ou dans les notes. Pour choisir les **niveaux** de puce, passe"
                " par `remplir_emplacement`, qui seul les pose."
            )
        ),
    ],
)


class SerieGraphique(_Ferme):
    """Une serie d'un graphique natif : un nom et des valeurs.

    Elle est **typee** plutot que laissee en dictionnaire libre, et ce n'est pas
    de la cosmetique de schema. Un `list[dict[str, Any]]` accepte
    `{"titre": ..., "donnees": ...}` sans broncher : l'erreur ne se voit alors
    qu'au moment ou le controleur cherche une clef absente, c'est-a-dire apres
    la fenetre de validation, sur un document deja ouvert. Avec ce modele, la
    faute de clef est refusee avant l'appel, et le message nomme le champ.
    """

    nom: str = Field(description="Nom de la serie, tel qu'il apparaitra en legende.")
    valeurs: list[float] = Field(
        description="Valeurs, dans l'ordre des categories.", min_length=1
    )


class LigneDeCorps(_Ferme):
    """Un paragraphe d'un espace reserve, avec son rang de puce.

    Remplace le `list[Any]` de l'ancien `pptx_set_placeholder`, qui acceptait
    n'importe quelle structure et ne refusait une clef fautive qu'une fois le
    document ouvert.
    """

    texte: str = Field(description="Texte du paragraphe.")
    niveau: int = Field(
        default=0, ge=0, le=8, description="Rang de puce, de 0 (premier) a 8."
    )


# --------------------------------------------------------------------------
# Lecture -- `pptx_inspect`
# --------------------------------------------------------------------------


class LireStructure(_Ferme):
    """Diapositives, titres, et mises en page atteignables par `ajouter_diapositive`."""

    niveau: Literal["structure"] = "structure"


class LireContenu(_Ferme):
    """Formes, textes et index de forme, diapositive par diapositive."""

    niveau: Literal["contenu"] = "contenu"
    start: int = Field(default=0, ge=0, description="Index de la premiere diapositive lue.")
    limit: int = Field(
        default=20, ge=1, le=200, description="Nombre de diapositives renvoyees."
    )


class LireMisesEnPage(_Ferme):
    """Masques, mises en page, espaces reserves et theme."""

    niveau: Literal["mises_en_page"] = "mises_en_page"


class LireFigures(_Ferme):
    """Inventaire des figures, masques et mises en page compris."""

    niveau: Literal["figures"] = "figures"


class LireTrames(_Ferme):
    """Catalogue de trames, apparie aux mises en page de **ce** fichier."""

    niveau: Literal["trames"] = "trames"


class LireChapitres(_Ferme):
    """Decoupage de la passerelle, etat des reperes, et sections PowerPoint reelles.

    **Un chapitre n'est pas une section PowerPoint** : il n'apparait pas dans le
    volet Sections. Les vraies sections sont rapportees a part, justement pour
    que la difference se voie.
    """

    niveau: Literal["chapitres"] = "chapitres"


class LireStylesGlobaux(_Ferme):
    """Catalogue des echelles typographiques, a la hauteur de ce deck."""

    niveau: Literal["styles_globaux"] = "styles_globaux"


NiveauDeLecture = Annotated[
    LireStructure
    | LireContenu
    | LireMisesEnPage
    | LireFigures
    | LireTrames
    | LireChapitres
    | LireStylesGlobaux,
    Field(discriminator="niveau"),
]


# --------------------------------------------------------------------------
# Ecriture -- `pptx_op`
# --------------------------------------------------------------------------


class AjouterDiapositive(_Ferme):
    """Ajoute une diapositive a la fin."""

    operation: Literal["ajouter_diapositive"] = "ajouter_diapositive"
    layout: int = Field(
        default=1,
        ge=0,
        description=(
            "Index global de la mise en page, tel que rendu par"
            " `pptx_inspect(niveau='mises_en_page')`. Sur le modele par defaut :"
            " 0 = titre seul, 1 = titre et contenu, 5 = titre uniquement,"
            " 6 = vierge."
        ),
    )
    title: str = Field(default="", description="Titre de la diapositive.")
    body: TextePose = ""


class SupprimerDiapositive(_Ferme):
    """Supprime une diapositive."""

    operation: Literal["supprimer_diapositive"] = "supprimer_diapositive"
    slide_index: IndexDeDiapositive


class DeplacerDiapositive(_Ferme):
    """Reordonne une diapositive."""

    operation: Literal["deplacer_diapositive"] = "deplacer_diapositive"
    slide_index: IndexDeDiapositive
    vers: int = Field(ge=0, description="Position d'arrivee, a partir de 0.")


class PoserTexte(_Ferme):
    """Remplace tout le texte d'une forme designee par son index."""

    operation: Literal["poser_texte"] = "poser_texte"
    slide_index: IndexDeDiapositive
    shape_index: int = Field(
        ge=0,
        description=(
            "Index de la forme, rendu par `pptx_inspect(niveau='contenu')`. Il"
            " change des qu'une forme est ajoutee ou supprimee. Une forme"
            " imbriquee dans un groupe porte un chemin (« 2.1 ») et non un"
            " entier : elle n'est pas atteignable ici, passe par"
            " `remplacer_texte`."
        ),
    )
    text: TextePose


class RemplirEmplacement(_Ferme):
    """Remplit un espace reserve par son `idx`, avec les niveaux de puce."""

    operation: Literal["remplir_emplacement"] = "remplir_emplacement"
    slide_index: IndexDeDiapositive
    ph_idx: int = Field(
        ge=0,
        description=(
            "`idx` de l'espace reserve, rendu par"
            " `pptx_inspect(niveau='mises_en_page')` dans `corps_disponibles`."
            " Contrairement a un index de forme, il ne bouge pas quand la"
            " diapositive change."
        ),
    )
    lines: list[LigneDeCorps] = Field(
        min_length=1,
        description="Contenu, une entree par paragraphe, avec son rang de puce.",
    )


class AjouterBlocDeTexte(_Ferme):
    """Pose un bloc de texte libre, la ou la mise en page n'offre rien."""

    operation: Literal["ajouter_bloc_de_texte"] = "ajouter_bloc_de_texte"
    slide_index: IndexDeDiapositive
    text: TextePose
    left_inches: BordGauche = 1.0
    top_inches: BordSuperieur = 1.0
    width_inches: Largeur = 8.0
    height_inches: Hauteur = 1.0


class EcrireNotes(_Ferme):
    """Remplace les notes du presentateur d'une diapositive."""

    operation: Literal["ecrire_notes"] = "ecrire_notes"
    slide_index: IndexDeDiapositive
    text: TextePose


class RemplacerTexte(_Ferme):
    """Remplace un texte partout, groupes et notes compris."""

    operation: Literal["remplacer_texte"] = "remplacer_texte"
    search: str = Field(min_length=1, description="Texte cherche.")
    replace: str = Field(description="Texte de remplacement.")
    match_case: bool = Field(default=True, description="Respecter la casse.")


class AjouterImage(_Ferme):
    """Insere une image matricielle dans une diapositive."""

    operation: Literal["ajouter_image"] = "ajouter_image"
    slide_index: IndexDeDiapositive
    image_path: str = Field(
        description=(
            ".png, .jpg, .bmp, .gif ou .tiff du dossier autorise. Un WebP, un"
            " AVIF ou un SVG est refuse : convertis-le avec `office_image_op`."
        )
    )
    left_inches: BordGauche = 1.0
    top_inches: BordSuperieur = 1.0
    width_inches: Largeur | None = None
    #: **Asymetrie reduite avec `word_add_image`**, qui portait ces deux champs
    #: alors que l'insertion PowerPoint n'en avait aucun. Une image muette l'est
    #: autant dans un `.pptx` que dans un `.docx`, et une hauteur imposee
    #: manquait pour tout ce qui n'est pas une photo.
    hauteur_pouces: Hauteur | None = None
    texte_de_remplacement: str = Field(
        default="",
        description=(
            "Description de l'image pour les lecteurs d'ecran et l'export PDF"
            " accessible. Sans lui, la figure est muette."
        ),
    )


class AjouterTableau(_Ferme):
    """Pose un tableau."""

    operation: Literal["ajouter_tableau"] = "ajouter_tableau"
    slide_index: IndexDeDiapositive
    rows: list[list[str]] = Field(
        min_length=1,
        description="Tableau 2D ; la premiere ligne sert souvent d'en-tete.",
    )
    left_inches: BordGauche = 1.0
    top_inches: BordSuperieur = 1.5
    width_inches: Largeur = 8.0
    height_inches: Hauteur | None = None


class AjouterGraphique(_Ferme):
    """Insere un graphique natif, dont les donnees restent modifiables."""

    operation: Literal["ajouter_graphique"] = "ajouter_graphique"
    slide_index: IndexDeDiapositive
    categories: list[Any] = Field(min_length=1, description="Abscisses.")
    series: list[SerieGraphique] = Field(
        min_length=1, description="Series, chacune un nom et ses valeurs."
    )
    type: str = Field(
        default="histogramme",
        description=(
            "histogramme, histogramme_empile, barres, barres_empilees, lignes,"
            " lignes_marqueurs, aires, aires_empilees, secteurs, anneau, radar,"
            " radar_marqueurs, nuage, nuage_lignes."
        ),
    )
    titre: str = Field(default="", description="Titre du graphique.")
    legende: str = Field(
        default="bas", description="bas, haut, gauche, droite. Vide = aucune."
    )
    left_inches: BordGauche = 1.0
    top_inches: BordSuperieur = 1.5
    width_inches: Largeur = 6.0
    height_inches: Hauteur = 3.5


class CopierFigure(_Ferme):
    """Reprend une figure d'un autre document, a l'identique."""

    operation: Literal["copier_figure"] = "copier_figure"
    slide_index: IndexDeDiapositive
    source: str = Field(description="Document d'origine de la figure (.pptx ou .docx).")
    figure: int = Field(
        ge=0, description="Index de la figure dans l'inventaire de la source."
    )
    left_inches: BordGauche = 1.0
    top_inches: BordSuperieur = 1.5
    width_inches: Largeur | None = None


class OuvrirChapitre(_Ferme):
    """Marque une diapositive comme ouvrant un chapitre **de la passerelle**.

    Pas une section PowerPoint : le chapitre n'apparait pas dans le volet
    Sections. La marque est posee **sur la diapositive**, donc elle la suit quand
    le deck est reordonne ou complete -- c'est ce qui rend le decoupage juste
    sans qu'on ait a le refaire.
    """

    operation: Literal["ouvrir_chapitre"] = "ouvrir_chapitre"
    slide_index: IndexDeDiapositive
    #: **Pas `titre`**, et ce n'est pas un detail de style. `titre` designe deja
    #: le titre d'un graphique dans `ajouter_graphique` ; un homonyme aux deux
    #: sens differents fait echouer la garde des descriptions unifiees du lot 3,
    #: et a juste titre. Ici l'unification serait le mauvais remede -- « titre du
    #: graphique ou du chapitre » ne servirait aucun des deux. C'est le **nom**
    #: qui devait changer, pas la description.
    titre_du_chapitre: str = Field(
        min_length=1,
        description="Titre du chapitre, tel qu'il apparaitra dans le fil d'Ariane.",
    )


class RegenererReperes(_Ferme):
    """Refait **tous** les fils d'Ariane depuis l'etat reel du deck.

    Jamais une retouche : une retouche laisserait les diapositives qu'on croit
    inchangees porter un fil calcule d'un autre etat. C'est la regeneration
    complete qui rend le repere vrai par construction.
    """

    operation: Literal["regenerer_reperes"] = "regenerer_reperes"
    haut_pouces: BordSuperieur = 0.15
    gauche_pouces: BordGauche = 0.4
    largeur_pouces: Largeur = 9.0


class PoserTransition(_Ferme):
    """Pose ou retire la transition d'une diapositive.

    **Seul geste de mouvement livre**, et les absences sont des resultats
    mesures, pas des oublis :

    - **l'avance automatique ne se livre pas.** Elle se poserait par
      `p:transition/@advTm`, dont l'**unite n'est sourcee nulle part** sur cette
      machine -- ni dans le code installe, ni dans aucune presentation
      disponible. Ecrire une duree reviendrait a parier entre secondes et
      millisecondes : un facteur 1000 qui ne leve aucune erreur et qui ne se
      voit qu'a la projection, devant la salle ;
    - **les constructions de paragraphe non plus.** Elles se prelevent dans un
      fichier reel ; aucune des sept presentations disponibles ne porte de
      `p:bldP`, donc `CATALOGUE_CONSTRUCTIONS` reste vide ;
    - **les animations d'objet sont ecartees par arbitrage**, et le motif n'est
      pas le risque OOXML : ce qui distingue « Zoom » de « Fondu » est
      *uniquement* l'apparence, donc l'apercu ne peut pas en rendre compte
      honnetement. Ce qui ne se montre pas ne se valide pas.
    """

    operation: Literal["poser_transition"] = "poser_transition"
    slide_index: IndexDeDiapositive
    transition: Literal[
        "aucune", "fondu", "fondu_par_le_noir", "pousser", "balayer"
    ] = Field(
        description=(
            "Effet, dans un catalogue **ferme**. `aucune` retire la transition"
            " existante. Les seize autres transitions d'ECMA-376 sont des effets"
            " de diaporama de 1998 : elles ne sont pas exposees."
        )
    )
    vitesse: Literal["lente", "moyenne", "rapide"] = Field(
        default="moyenne",
        description="Vitesse de l'effet. Domaine d'ECMA-376 (`slow`, `med`, `fast`).",
    )


#: Les operations que **le plan** sait enchainer : celles qui s'appliquent a une
#: presentation chargee en memoire (`_mutate`).
OperationPowerPoint = Annotated[
    OuvrirChapitre
    | RegenererReperes
    | PoserTransition
    | AjouterDiapositive
    | SupprimerDiapositive
    | DeplacerDiapositive
    | PoserTexte
    | RemplirEmplacement
    | AjouterBlocDeTexte
    | EcrireNotes
    | RemplacerTexte
    | AjouterImage
    | AjouterTableau,
    Field(discriminator="operation"),
]

#: Les deux operations qui travaillent au niveau du **paquet OOXML** et non de
#: la presentation chargee : elles ouvrent le `.pptx` comme une archive pour y
#: poser des parties liees (un classeur embarque pour un graphique, les parties
#: d'une figure reprise).
#:
#: **Elles sont hors du plan, et ce n'est pas un oubli.** Les deux mecanismes ne
#: s'entrelacent pas : `_mutate` travaille sur un objet `Presentation`,
#: `_mutate_package` sur un `OoxmlPackage`, et on ne peut pas tenir les deux
#: ouverts sur le meme etat. Les separer en deux phases marcherait, mais
#: **reordonnerait les etapes** -- un plan qui poserait un graphique puis
#: supprimerait la diapositive qui le porte ne ferait pas ce qu'il annonce. Le
#: plan garantit l'ordre ; on ne casse pas cette garantie pour absorber deux
#: gestes.
OperationDeFigure = Annotated[
    AjouterGraphique | CopierFigure,
    Field(discriminator="operation"),
]

#: Operations qui touchent aux parties OOXML : elles passent par
#: `preview_package_edit`, pas par `preview_edit`. Le controleur distingue deja
#: les deux ; cette table dit seulement laquelle appeler.
OPERATIONS_DE_PAQUET = frozenset({"add_chart", "figure_copy"})

#: Nom d'operation expose -> nom attendu par le controleur. Les noms exposes sont
#: en francais et disent le geste ; ceux du controleur n'ont pas change, pour que
#: la consolidation reste une affaire de surface MCP et ne touche a aucun apercu.
VERS_LE_CONTROLEUR = {
    "poser_transition": "set_transition",
    "ouvrir_chapitre": "open_chapter",
    "regenerer_reperes": "regenerate_markers",
    "ajouter_diapositive": "add_slide",
    "supprimer_diapositive": "delete_slide",
    "deplacer_diapositive": "move_slide",
    "poser_texte": "set_text",
    "remplir_emplacement": "set_placeholder",
    "ajouter_bloc_de_texte": "add_textbox",
    "ecrire_notes": "set_notes",
    "remplacer_texte": "replace_text",
    "ajouter_image": "add_image",
    "ajouter_tableau": "add_table",
    "ajouter_graphique": "add_chart",
    "copier_figure": "figure_copy",
}

#: Champs dont l'omission doit rester une omission. Les passer a `None` au
#: controleur lui ferait poser une taille nulle la ou il applique sa propre
#: regle -- taille native pour une image, 0,4 pouce par ligne pour un tableau.
OMETTRE_SI_NUL = frozenset({"width_inches", "height_inches"})
