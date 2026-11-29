"""Le catalogue ferme des styles globaux : ce qui se choisit une fois pour un deck.

Un **style global** n'est pas un theme Office, et les confondre est la confusion
la plus probable de cette famille. Le theme -- couleurs et polices -- vient du
modele capture et **ne se reecrit pas**. Le style global decide de l'**usage**
qu'on en fait : quelle taille pour un titre, combien de puces, ou va le logo,
quelle transition par defaut. Les deux couches se superposent et ne se
confondent jamais.

**L'echelle se declare en pourcentage de la hauteur de diapositive, jamais en
points.** Ce n'est pas une elegance : c'est ce qui rend un style portable. Le
modele officiel d'assertion-evidence fait **10 x 5,62 pouces** ; un style
calibre en points sur lui, applique a un deck de 7,5 pouces de haut, rendrait un
texte **25 % trop petit** -- parfaitement valide, parfaitement illisible. Deux
formats de meme hauteur (4/3 en 10 x 7,5 et 16/9 en 13,333 x 7,5) partagent en
revanche la meme echelle, ce qui est le comportement attendu.

**Le catalogue est ferme, et il compte quatre entrees.** Chacune est definie par
ce qui est *calculable* ; une doctrine qui ne se laisse pas reduire a des
nombres n'y entre pas, elle reste une recommandation de docstring. Deux
candidats connus ont ete ecartes faute de prescription chiffree lisible a la
source, et c'est dit plutot que comble : un style dont les nombres sont inventes
est pire qu'un style absent, parce qu'il a l'air d'une reference.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .ns import qn

#: Plancher absolu, en points. Deux sources independantes convergent : le seuil
#: de « grande echelle » de WCAG 2.2 (18 pt) et la consigne d'accessibilite de
#: Microsoft pour PowerPoint (« 18pt or larger »).
#:
#: **Ni l'une ni l'autre n'est une mesure de lisibilite a distance.** Le W3C, lui,
#: refuse explicitement de chiffrer une taille pour du materiel projete. Le lien
#: entre 18 points et « lisible du fond de la salle » n'est donc **pas etabli** :
#: il est seulement coherent avec deux referentiels d'accessibilite.
PLANCHER_POINTS = 18.0

#: En dessous duquel rien ne passe, meme declare. C'est le seuil « grande
#: echelle » de WCAG pour du gras.
PLANCHER_ABSOLU_POINTS = 14.0

#: Roles typographiques, du plus grand au plus petit. L'echelle les deduit d'une
#: base et d'un rapport, au lieu de les choisir un par un -- ce qui est
#: precisement ce qui fait qu'un deck se tient.
ROLES = (
    "titre",
    "sous_titre",
    "corps_0",
    "corps_1",
    "corps_2",
    "corps_3",
    "legende",
    "cartouche",
)


@dataclass(frozen=True)
class StyleGlobal:
    """Un style du catalogue. Tous ses champs sont des nombres ou des listes fermees."""

    cle: str
    libelle: str
    #: Corps de reference, en **pourcentage de la hauteur de diapositive**.
    base_pct: float
    #: Rapport d'echelle entre deux niveaux consecutifs.
    ratio: float
    #: Plancher propre au style. Il peut **relever** le plancher general, jamais
    #: l'abaisser -- `dix_vingt_trente` le porte a 30 points.
    plancher_points: float
    #: Nombre maximal de lignes de corps par diapositive.
    lignes_de_corps_max: int
    #: Nombre maximal de lignes pour un titre.
    lignes_de_titre_max: int
    #: Forme du repere d'avancement.
    repere: str
    #: Contraste minimal exige pour ce que le module ecrit lui-meme.
    contraste_minimal: float
    #: Transition par defaut, prise dans le catalogue ferme des transitions.
    transition: str
    #: Plafond de diapositives de contenu, ou `None`.
    diapositives_max: int | None = None
    #: Ce que le style impose ou interdit, en clair, pour la fenetre et la doc.
    reserves: tuple[str, ...] = field(default_factory=tuple)

    def tailles_points(self, hauteur_pouces: float) -> dict[str, float]:
        """Les tailles de chaque role, pour une hauteur de diapositive donnee.

        **Le plancher s'applique ici**, pas a la declaration : un style calibre
        pour 7,5 pouces applique a un format plus bas verrait ses derniers
        niveaux passer sous le seuil, et c'est le calcul qui doit les retenir.
        """
        hauteur_points = hauteur_pouces * 72
        corps = self.base_pct / 100 * hauteur_points
        tailles: dict[str, float] = {}
        # Deux crans au-dessus du corps pour le titre et le sous-titre, puis les
        # niveaux de puce en dessous.
        echelle = {
            "titre": corps * self.ratio**2,
            "sous_titre": corps * self.ratio,
            "corps_0": corps,
            "corps_1": corps / self.ratio,
            "corps_2": corps / self.ratio**2,
            "corps_3": corps / self.ratio**3,
            "legende": corps / self.ratio**2,
            "cartouche": corps / self.ratio**3,
        }
        for role, valeur in echelle.items():
            tailles[role] = round(max(valeur, self.plancher_points), 1)
        return tailles


#: Les quatre styles retenus. Chacun couvre un usage reel d'un etablissement
#: public, et chacun a ses nombres tenus par une source lue.
CATALOGUE: dict[str, StyleGlobal] = {
    "institutionnel": StyleGlobal(
        cle="institutionnel",
        libelle="institutionnel",
        base_pct=4.45,
        ratio=1.25,
        plancher_points=PLANCHER_POINTS,
        lignes_de_corps_max=10,
        lignes_de_titre_max=2,
        repere="barre_segmentee",
        contraste_minimal=4.5,
        transition="aucune",
        reserves=(
            "Le style par defaut : comite, reunion, restitution. Cinq puces au"
            " plus, deux lignes chacune.",
        ),
    ),
    "assertion_evidence": StyleGlobal(
        cle="assertion_evidence",
        libelle="assertion-evidence",
        # Mesure dans le modele officiel de Penn State : titre 28 pt sur une
        # diapositive de 5,62 pouces, soit 6,92 % -- d'ou le corps a 5,93 %.
        base_pct=5.93,
        ratio=1.167,
        plancher_points=PLANCHER_POINTS,
        lignes_de_corps_max=6,
        lignes_de_titre_max=2,
        repere="numero",
        contraste_minimal=4.5,
        transition="aucune",
        reserves=(
            "Le titre porte une phrase complete, pas un theme, et tient en deux"
            " lignes au plus -- la hauteur du cadre du modele d'origine l'impose.",
            "Pas de liste a puces multi-niveaux : la preuve est visuelle.",
            "Une figure au moins par diapositive de contenu.",
        ),
    ),
    "dix_vingt_trente": StyleGlobal(
        cle="dix_vingt_trente",
        libelle="10/20/30",
        base_pct=5.56,  # 30 points sur 7,5 pouces
        ratio=1.25,
        # Le style **releve** le plancher : « no font smaller than thirty
        # points », et c'est le coeur de la regle, pas un detail.
        plancher_points=30.0,
        lignes_de_corps_max=3,
        lignes_de_titre_max=2,
        repere="barre_segmentee",
        contraste_minimal=4.5,
        transition="aucune",
        diapositives_max=10,
        reserves=(
            "Dix diapositives de contenu au plus, hors couverture et fin.",
            "Les vingt minutes de la regle d'origine ne sont pas verifiables ici :"
            " la passerelle n'a aucune donnee de duree, et la deduire du nombre de"
            " diapositives reviendrait a l'inventer.",
        ),
    ),
    "atelier": StyleGlobal(
        cle="atelier",
        libelle="atelier",
        base_pct=3.33,  # 18 points sur 7,5 pouces
        ratio=1.2,
        plancher_points=PLANCHER_POINTS,
        lignes_de_corps_max=16,
        lignes_de_titre_max=2,
        repere="fil_d_ariane",
        contraste_minimal=4.5,
        transition="aucune",
        reserves=(
            "Document de travail interne : dense, lu a l'ecran.",
            "Au plancher de 18 points, ce deck **n'est pas concu pour etre projete"
            " dans une grande salle**.",
        ),
    ),
}

#: Ce qui n'entre pas au catalogue, et pourquoi. Ce n'est pas une liste de
#: regrets : c'est la reponse a donner quand on demande pourquoi tel style
#: manque, et ce qui interdit de combler le manque en devinant.
ECARTES: dict[str, str] = {
    "pecha_kucha": (
        "Vingt diapositives, avance automatique toutes les vingt secondes. Les deux"
        " derniers points dependent de `p:transition` et de son attribut d'avance,"
        " qui ne sont pas encore livres. Livrer ce style avant donnerait un"
        " « Pecha Kucha » qui n'avance pas tout seul, c'est-a-dire pas un Pecha"
        " Kucha."
    ),
    "takahashi": (
        "Aucune prescription chiffree n'a pu etre lue a la source : la page"
        " d'origine est encodee dans un jeu de caracteres que la passerelle rend"
        " illisible, et elle ne devine pas. Taille de police, nombre de mots par"
        " diapositive, rythme : non verifies."
    ),
    "beyond_bullet_points": (
        "La these est sourcee, les chiffres ne le sont pas : ni le nombre d'actes,"
        " ni le nombre de points-cles, ni la longueur d'un titre. Les inventer"
        " ferait passer une convention pour une reference."
    ),
}


def style(cle: str) -> StyleGlobal | None:
    return CATALOGUE.get(str(cle or "").strip().casefold())


def styles_disponibles() -> list[str]:
    """Les cles du catalogue, pour un refus qui liste plutot qu'il ne juge."""
    return sorted(CATALOGUE)


def verifier_taille(taille_points: float, style_choisi: StyleGlobal) -> str | None:
    """Rend le motif du refus, ou `None` si la taille passe.

    Le plancher est porte par le **calcul**, pas par la docstring : c'est ce qui
    le rend structurel. Un corps a 12 points sur un ecran de salle n'est pas
    lisible du fond, et c'est un defaut qu'on ne voit qu'une fois sur place.
    """
    if taille_points < PLANCHER_ABSOLU_POINTS:
        return (
            f"{taille_points} points est sous le plancher absolu de"
            f" {PLANCHER_ABSOLU_POINTS} points : rien ne passe en dessous, meme"
            " declare."
        )
    if taille_points < style_choisi.plancher_points:
        return (
            f"{taille_points} points est sous le plancher de"
            f" {style_choisi.plancher_points} points du style"
            f" « {style_choisi.libelle} ». Seuil retenu d'apres le seuil de grande"
            " echelle de WCAG 2.2 et la consigne d'accessibilite de Microsoft."
        )
    return None


# ------------------------------------------------------ l'echelle dans le masque

#: Ou chaque role vit dans le masque : un style de texte et un niveau. Seuls ces
#: cinq roles y ont une place ; `sous_titre`, `legende` et `cartouche` n'en ont
#: pas -- ils vivent dans les espaces reserves des mises en page -- et le dire
#: vaut mieux que de les poser n'importe ou.
EMPLACEMENTS_DANS_LE_MASQUE: dict[str, tuple[str, int]] = {
    "titre": ("p:titleStyle", 1),
    "corps_0": ("p:bodyStyle", 1),
    "corps_1": ("p:bodyStyle", 2),
    "corps_2": ("p:bodyStyle", 3),
    "corps_3": ("p:bodyStyle", 4),
}

#: Les puces plus profondes que le quatrieme niveau prennent le corps du
#: quatrieme : l'echelle s'arrete la, et un cinquieme niveau plus grand que le
#: quatrieme serait une inversion visible.
_NIVEAUX_PROFONDS = range(5, 10)

#: Tolerance de reconnaissance, en points. Office arrondit les corps au
#: centieme de point ; l'echelle au dixieme.
_TOLERANCE_POINTS = 0.15


def _defrpr(masque: Any, style: str, niveau: int) -> Any | None:
    return masque.find(
        f"{qn('p:txStyles')}/{qn(style)}/{qn(f'a:lvl{niveau}pPr')}/{qn('a:defRPr')}"
    )


def echelle_du_masque(masque: Any) -> dict[str, float | None]:
    """Les corps que le masque declare pour chaque role, en points (`None` si muet)."""
    tailles: dict[str, float | None] = {}
    for role, (style_de_texte, niveau) in EMPLACEMENTS_DANS_LE_MASQUE.items():
        noeud = _defrpr(masque, style_de_texte, niveau)
        brut = noeud.get("sz") if noeud is not None else None
        tailles[role] = int(brut) / 100 if brut and brut.isdigit() else None
    return tailles


def reconnaitre(masque: Any, hauteur_pouces: float) -> str | None:
    """Le style du catalogue dont le masque porte exactement l'echelle, ou `None`.

    **C'est la seule memoire du choix**, et elle est dans le fichier : un style
    pose se relit dans les corps du masque, sans marque cachee a ecrire. Un
    corps retouche a la main fait perdre la reconnaissance -- ce qui est juste,
    puisque le deck n'est plus a cette echelle.
    """
    actuelle = echelle_du_masque(masque)
    for cle, candidat in CATALOGUE.items():
        attendue = candidat.tailles_points(hauteur_pouces)
        if all(
            actuelle[role] is not None
            and abs(float(actuelle[role]) - attendue[role]) <= _TOLERANCE_POINTS
            for role in EMPLACEMENTS_DANS_LE_MASQUE
        ):
            return cle
    return None


def poser_echelle(
    masque: Any, style_choisi: StyleGlobal, hauteur_pouces: float
) -> dict[str, Any]:
    """Ecrit l'echelle d'un style dans les styles de texte du masque.

    **Seul l'attribut `sz` des `a:defRPr` existants change.** Un niveau que le
    masque ne porte pas n'est pas fabrique : il est rapporte dans
    `non_poses`. Tout masque produit par Office porte ces niveaux ; en creer
    demanderait un ordre de schema que ce depot n'a pas source.
    """
    tailles = style_choisi.tailles_points(hauteur_pouces)
    avant = echelle_du_masque(masque)
    changes: list[tuple[str, float | None, float]] = []
    non_poses: list[str] = []
    for role, (style_de_texte, niveau) in EMPLACEMENTS_DANS_LE_MASQUE.items():
        noeud = _defrpr(masque, style_de_texte, niveau)
        if noeud is None:
            non_poses.append(f"{role} ({style_de_texte[2:]} niveau {niveau} absent du masque)")
            continue
        noeud.set("sz", str(int(round(tailles[role] * 100))))
        changes.append((role, avant[role], tailles[role]))
    for niveau in _NIVEAUX_PROFONDS:
        noeud = _defrpr(masque, "p:bodyStyle", niveau)
        if noeud is not None:
            noeud.set("sz", str(int(round(tailles["corps_3"] * 100))))
    return {
        "changes": changes,
        "non_poses": non_poses,
        "sans_emplacement": [r for r in ROLES if r not in EMPLACEMENTS_DANS_LE_MASQUE],
    }


def catalogue_pour(hauteur_pouces: float) -> list[dict[str, Any]]:
    """Le catalogue, chaque style avec ses corps **pour cette hauteur de diapositive**."""
    return [
        {
            "cle": s.cle,
            "libelle": s.libelle,
            "corps_points": s.tailles_points(hauteur_pouces),
            "lignes_de_corps_max": s.lignes_de_corps_max,
            "lignes_de_titre_max": s.lignes_de_titre_max,
            "diapositives_max": s.diapositives_max,
            "plancher_points": s.plancher_points,
            "reserves": list(s.reserves),
        }
        for s in CATALOGUE.values()
    ]


__all__ = [
    "CATALOGUE",
    "ECARTES",
    "EMPLACEMENTS_DANS_LE_MASQUE",
    "PLANCHER_ABSOLU_POINTS",
    "PLANCHER_POINTS",
    "ROLES",
    "StyleGlobal",
    "catalogue_pour",
    "echelle_du_masque",
    "poser_echelle",
    "reconnaitre",
    "style",
    "styles_disponibles",
    "verifier_taille",
]
