"""Combien de signes tiennent dans un cadre -- et ce que vaut la reponse.

**Contrat partage.** Les trois objets de ce module -- `boite_utile`, `budget`,
`debordement` -- sont definis sur une **geometrie deja calculee**, et ne
connaissent ni OOXML, ni PDF, ni HTML. C'est ce qui permet a un autre lot de les
remplir depuis un `/Rect` d'annotation ou une cellule de tableau sans rien
traduire.

Trois regles portent tout le reste :

1. **`largeur_emu` est `null` si et seulement si le regime est
   `indisponible`.** Aucun autre cas ne rend une largeur nulle, et aucun cas
   d'indisponibilite ne rend un nombre.
2. **Un `null` s'accompagne toujours de son motif et d'une issue.** `non_resolu`
   dit ce qui manque, `que_faire` dit par ou passer. Un `null` nu se lit comme
   une panne et fait broder.
3. **Les debordements sont une liste, jamais un booleen.** « Ca ne tient pas »
   ne se verifie pas ; « 142 signes poses contre 96 tenables, sur la ligne 3 »
   se verifie et se corrige.

Et une mise en garde qui vaut pour tout appelant : **ne jamais lire les marges
par `TextFrame.margin_*`.** python-pptx y rend 91 440 EMU sans avoir consulte le
masque -- un nombre plausible, du bon ordre de grandeur, et faux sur toute
charte qui colle son texte au filet. C'est pour cela que `marges_origine` est
obligatoire : il oblige a dire si la valeur a ete **lue** ou **supposee**.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from . import EMU_PAR_POINT, emu_en_pouces
from .generique import COUPURES, largeur_generique, mots_secables
from .regimes import (
    MESURES,
    RESIDUS_DE_RENDU,
    TOLERANCE_EMU,
    Regime,
    incertitude_totale,
)
from .sfnt import Police

#: Marges internes par defaut d'un cadre de texte OOXML, en EMU.
#: `lIns`/`rIns` = 0,10 pouce, `tIns`/`bIns` = 0,05 pouce.
#:
#: **Ce ne sont pas des defauts du schema.** Le XSD declare ces attributs
#: optionnels sans valeur par defaut ; ces nombres sont des defauts de prose,
#: que python-pptx encode en dur. D'ou `marges_origine="defaut_declare"` quand
#: on les applique : l'appelant doit savoir qu'on a supposé, pas lu.
MARGES_DEFAUT_EMU: dict[str, int] = {
    "gauche": 91_440,
    "droite": 91_440,
    "haute": 45_720,
    "basse": 45_720,
}

#: Phrase francaise de reference, employee pour convertir un budget de lignes en
#: budget de signes. Elle est **rendue avec le chiffre** : « 45 signes » ne se
#: verifie pas sans savoir sur quoi la chasse moyenne a ete calibree.
CHAINE_DE_REFERENCE = (
    "Anticiper les episodes de secheresse et de canicule sur le parc bati."
)

_ORIGINES_DE_MARGES = ("lues", "defaut_declare", "fournies", "inconnues")


@dataclass(frozen=True)
class Boite:
    """La geometrie d'un cadre, marges deduites.

    `marges_origine` n'est pas decoratif : c'est lui qui distingue une marge
    **lue dans le fichier** d'une marge **supposee**. Sans ce champ, rendre
    91 440 revient a rendre le defaut code de python-pptx en le faisant passer
    pour une lecture.
    """

    largeur_emu: int
    hauteur_emu: int
    marges_emu: dict[str, int] = field(default_factory=lambda: dict(MARGES_DEFAUT_EMU))
    marges_origine: str = "defaut_declare"
    renvoi_a_la_ligne: bool | None = True
    ancrage_vertical: str | None = None
    ajustement_automatique: str | None = None

    def __post_init__(self) -> None:
        if self.marges_origine not in _ORIGINES_DE_MARGES:
            raise ValueError(
                f"marges_origine inconnue : {self.marges_origine!r} "
                f"(attendu {_ORIGINES_DE_MARGES})"
            )

    @property
    def largeur_utile_emu(self) -> int:
        retire = self.marges_emu.get("gauche", 0) + self.marges_emu.get("droite", 0)
        return max(0, self.largeur_emu - retire)

    @property
    def hauteur_utile_emu(self) -> int:
        retire = self.marges_emu.get("haute", 0) + self.marges_emu.get("basse", 0)
        return max(0, self.hauteur_emu - retire)

    @property
    def consequence_du_depassement(self) -> str:
        """Ce qu'un depassement produira reellement, en clair.

        La meme liste de debordements ne veut pas dire la meme chose selon
        l'ajustement : un texte qui sort du cadre se voit, une forme qui grandit
        recouvre ses voisines sans qu'on s'en apercoive, et un texte reduit par
        Office ne l'est qu'a la prochaine edition.
        """
        return {
            "aucun": "Le texte sortira du cadre et sera visible a la projection.",
            "forme_s_adapte": (
                "La forme grandira : le texte ne sera pas coupe, mais la forme peut"
                " recouvrir ses voisines."
            ),
            "texte_se_reduit": (
                "Office reduira le texte, mais seulement a la prochaine edition --"
                " pas a l'ouverture. La taille affichee d'ici la est celle qui est"
                " ecrite."
            ),
        }.get(
            self.ajustement_automatique or "",
            "Reglage non resolu : la consequence d'un depassement n'est pas connue.",
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "largeur_emu": self.largeur_emu,
            "hauteur_emu": self.hauteur_emu,
            "largeur_pouces": round(emu_en_pouces(self.largeur_emu), 3),
            "hauteur_pouces": round(emu_en_pouces(self.hauteur_emu), 3),
            "largeur_utile_emu": self.largeur_utile_emu,
            "hauteur_utile_emu": self.hauteur_utile_emu,
            "marges_emu": dict(self.marges_emu),
            "marges_origine": self.marges_origine,
            "renvoi_a_la_ligne": self.renvoi_a_la_ligne,
            "ancrage_vertical": self.ancrage_vertical,
            "ajustement_automatique": self.ajustement_automatique,
            "consequence_du_depassement": self.consequence_du_depassement,
        }


class Mesureur:
    """Mesure un texte avec ce qu'on a, et dit avec quoi.

    Construit avec une `Police` quand le fichier a ete trouve, sans quand il ne
    l'a pas ete. **Il ne choisit jamais une police de remplacement** : mesurer
    Calibri pour repondre sur Marianne se tromperait d'environ 20 %, et le
    resultat serait annonce comme exact.
    """

    def __init__(
        self,
        police_demandee: str,
        police: Police | None = None,
        *,
        rendu: str = "ooxml",
    ) -> None:
        self.police_demandee = str(police_demandee or "")
        self.police = police
        #: Format de rendu vise. Il ne change **pas** la mesure -- la somme des
        #: chasses est la meme partout -- mais il change ce qu'elle vaut : le
        #: crenage ajoute 0,62 % en OOXML et rien en PDF, ou la position de
        #: chaque glyphe est ecrite par le producteur.
        self.rendu = rendu

    @property
    def regime(self) -> Regime:
        return MESURES["fichier_police" if self.police else "chasses_generiques"]

    @property
    def substitution(self) -> bool:
        """Toujours faux : l'absence bascule le regime, elle ne substitue pas."""
        return False

    def largeur_points(self, texte: str, corps_points: float) -> tuple[float, list[str]]:
        if self.police is not None:
            return self.police.largeur(texte, corps_points)
        return largeur_generique(texte, corps_points), []

    def largeur_emu(self, texte: str, corps_points: float) -> tuple[int, list[str]]:
        points, absents = self.largeur_points(texte, corps_points)
        return int(round(points * EMU_PAR_POINT)), absents

    def facteur_hauteur_de_ligne(self) -> tuple[float, str]:
        """Hauteur de ligne en multiples du corps, et d'ou elle vient.

        Lue dans `hhea` quand la police est la. Sinon **1,2**, qui est la
        convention repandue -- et qui se trompe de 13,5 % sur Marianne. D'ou
        l'origine rendue a cote : elle dit si le chiffre a ete lu ou suppose.
        """
        if self.police is not None:
            return self.police.facteur_hauteur_de_ligne, "police"
        return 1.2, "convention"

    def decrire(self, corps_points: float) -> dict[str, Any]:
        regime = self.regime
        return {
            "regime": regime.nom,
            "origine": regime.origine,
            # L'incertitude **totale** : methode et format de rendu compris.
            # Le regime seul ne suffit pas a la lire, puisque `exact` vaut
            # 0,62 % en OOXML et 0,0 % en PDF.
            "incertitude_relative_pct": incertitude_totale(regime.origine, self.rendu),
            "incertitude_de_methode_pct": regime.incertitude_relative_pct,
            "rendu": self.rendu,
            "residu_de_rendu_pct": RESIDUS_DE_RENDU.get(self.rendu),
            "sens_de_l_erreur": regime.sens,
            "mention": regime.mention,
            "police_demandee": self.police_demandee,
            "police_employee": self.police_demandee if self.police else None,
            "substitution": self.substitution,
            "fichier_police": (
                self.police.chemin.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
                if self.police
                else None
            ),
            "indice_collection": self.police.index if self.police else None,
            "unites_par_em": self.police.units_per_em if self.police else None,
            "corps_points": corps_points,
            # Le crenage n'est applique par aucun de ces deux regimes : seul un
            # moteur de rendu le fait. Le dire evite de laisser croire que la
            # largeur est celle du rendu final.
            "crenage_applique": False,
        }


def decouper(
    texte: str,
    largeur_utile_emu: int,
    mesureur: Mesureur,
    corps_points: float,
) -> dict[str, Any]:
    """Coupe un texte en lignes, aux espaces **et** aux occasions d'UAX #14.

    Un morceau plus large que la boite n'est pas tranche : il deborde et se
    signale. Une cesure au milieu d'un identifiant technique le rendrait
    meconnaissable, et un mot coupe se lit comme un mot entier.
    """
    segments: list[tuple[str, str]] = []
    # `mots_secables` et non `str.split()` : ce dernier couperait sur l'espace
    # fine insecable, c'est-a-dire exactement la ou le francais interdit de
    # couper, et la remplacerait par une espace ordinaire au recollage.
    for rang, mot in enumerate(mots_secables(texte)):
        debut = 0
        separateur = " " if rang else ""
        for position, caractere in enumerate(mot):
            if caractere in COUPURES and position + 1 < len(mot):
                segments.append((separateur, mot[debut : position + 1]))
                debut = position + 1
                separateur = ""
        segments.append((separateur, mot[debut:]))

    if not segments:
        return {"lignes": [""], "trop_larges": [], "absents": []}

    lignes: list[str] = []
    trop_larges: list[str] = []
    absents: list[str] = []
    courante = ""
    for separateur, morceau in segments:
        essai = f"{courante}{separateur}{morceau}" if courante else morceau
        largeur, manquants = mesureur.largeur_emu(essai, corps_points)
        for caractere in manquants:
            if caractere not in absents:
                absents.append(caractere)
        if courante and largeur > largeur_utile_emu:
            lignes.append(courante)
            courante = morceau
        else:
            courante = essai
    if courante:
        lignes.append(courante)

    for ligne in lignes:
        largeur, _ = mesureur.largeur_emu(ligne, corps_points)
        if largeur > largeur_utile_emu + TOLERANCE_EMU:
            trop_larges.append(ligne)

    return {"lignes": lignes, "trop_larges": trop_larges, "absents": absents}


def budget_de_cadre(
    boite: Boite | None,
    mesureur: Mesureur,
    corps_points: float,
    *,
    interligne: float = 1.0,
    espace_avant_points: float = 0.0,
) -> dict[str, Any]:
    """Combien de lignes et de signes un cadre accepte, **avant** qu'on ecrive.

    C'est le service que rend `figure_data_describe` du cote des figures : dire
    ce qui est possible avant de refuser ce qui ne l'est pas. Un agent qui
    connait le budget ecrit la bonne longueur du premier coup, au lieu d'ecrire,
    d'etre refuse, et de raccourcir au juge.
    """
    if boite is None or boite.largeur_utile_emu <= 0 or boite.hauteur_utile_emu <= 0:
        return budget_indisponible(
            mesureur,
            corps_points,
            motifs=[
                "Geometrie du cadre non resolvable : ni largeur ni hauteur utiles"
                " n'ont pu etre etablies."
            ],
        )

    facteur, origine_hauteur = mesureur.facteur_hauteur_de_ligne()
    hauteur_de_ligne_points = corps_points * facteur * interligne
    hauteur_de_ligne_emu = hauteur_de_ligne_points * EMU_PAR_POINT
    if hauteur_de_ligne_emu <= 0:
        return budget_indisponible(
            mesureur, corps_points, motifs=["Hauteur de ligne nulle ou negative."]
        )

    disponible = boite.hauteur_utile_emu - espace_avant_points * EMU_PAR_POINT
    lignes_tenables = max(0, int(disponible // hauteur_de_ligne_emu))

    # Chasse moyenne calibree sur une phrase francaise reelle, et rendue avec
    # elle : « 45 signes » ne se verifie pas sans savoir sur quoi.
    largeur_reference, _ = mesureur.largeur_emu(CHAINE_DE_REFERENCE, corps_points)
    chasse_moyenne = largeur_reference / max(1, len(CHAINE_DE_REFERENCE))
    signes_par_ligne = (
        int(boite.largeur_utile_emu // chasse_moyenne) if chasse_moyenne > 0 else 0
    )

    description = mesureur.decrire(corps_points)
    return {
        **description,
        "boite_utile": boite.to_dict(),
        "hauteur_de_ligne_points": round(hauteur_de_ligne_points, 2),
        "hauteur_de_ligne_origine": origine_hauteur,
        "espace_avant_points": espace_avant_points,
        "lignes_tenables": lignes_tenables,
        "signes_par_ligne": signes_par_ligne,
        "signes_tenables": lignes_tenables * signes_par_ligne,
        "chaine_de_reference": CHAINE_DE_REFERENCE,
        "hypotheses": _hypotheses(boite, origine_hauteur),
        "non_resolu": [],
        "que_faire": [],
    }


def _hypotheses(boite: Boite, origine_hauteur: str) -> list[str]:
    """Ce qui a ete suppose plutot que lu. Vide est une affirmation forte."""
    hypotheses: list[str] = []
    if boite.marges_origine == "defaut_declare":
        hypotheses.append(
            "Marges internes non lues dans le fichier : valeurs par defaut de prose"
            " appliquees (0,10 po lateral, 0,05 po vertical). Une charte qui colle"
            " le texte au filet declare lIns=0, et le budget serait alors trop etroit."
        )
    if origine_hauteur == "convention":
        hypotheses.append(
            "Hauteur de ligne prise a 1,2 faute de police : l'ecart reel entre"
            " polices va de 1,15 a 1,39, soit jusqu'a 16 % d'erreur."
        )
    if boite.renvoi_a_la_ligne is False:
        hypotheses.append(
            "Le cadre ne renvoie pas a la ligne (wrap=none) : son budget est d'une"
            " seule ligne de largeur illimitee, et la forme s'etendra."
        )
    return hypotheses


def budget_indisponible(
    mesureur: Mesureur,
    corps_points: float,
    *,
    motifs: list[str],
    repli: dict[str, Any] | None = None,
    comparaison_relative: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Ce qu'on rend quand la geometrie manque -- et ce n'est pas « rien ».

    **Aucun nombre de signes n'est rendu ici.** Pas d'ordre de grandeur, pas de
    « a peu pres quarante » : un budget sans geometrie serait un chiffre sans
    source. Ce qui est rendu a la place se decompose en trois, et chacun sert :
    ce qui manque, par ou passer, et les rapports geometriques qui restent vrais
    sans aucune metrique.
    """
    regime = MESURES["aucune"]
    return {
        "regime": regime.nom,
        "origine": regime.origine,
        "incertitude_relative_pct": None,
        "sens_de_l_erreur": None,
        "mention": regime.mention,
        "police_demandee": mesureur.police_demandee,
        "police_employee": None,
        "corps_points": corps_points,
        "boite_utile": None,
        "lignes_tenables": None,
        "signes_par_ligne": None,
        "signes_tenables": None,
        "par_niveau": [],
        "non_resolu": list(motifs),
        "que_faire": [
            "Decris la mise en page : l'espace reserve de la mise en page porte"
            " souvent la geometrie que la diapositive herite.",
            "Ou pose le texte dans un cadre dont tu fixes la geometrie : son budget"
            " sera calculable.",
            "Ou demande a l'utilisateur la largeur voulue, en pouces.",
        ],
        "repli": repli,
        "comparaison_relative": comparaison_relative or [],
    }


def depassements(
    texte: str,
    boite: Boite,
    mesureur: Mesureur,
    corps_points: float,
    *,
    ou: str = "",
    niveau: int | None = None,
    interligne: float = 1.0,
) -> list[dict[str, Any]]:
    """La liste des debordements, **jamais un booleen**.

    Vide veut dire « rien ne deborde selon ce regime », et le regime est rendu a
    cote : c'est ce qui permet de lire « ca tient » comme une affirmation
    verifiable plutot que comme une promesse.
    """
    budget = budget_de_cadre(boite, mesureur, corps_points, interligne=interligne)
    if budget["regime"] == "indisponible":
        return []

    coupe = decouper(texte, boite.largeur_utile_emu, mesureur, corps_points)
    lignes = coupe["lignes"]
    tenables = budget["lignes_tenables"]
    trouves: list[dict[str, Any]] = []

    if len(lignes) > tenables:
        hauteur_ligne_emu = budget["hauteur_de_ligne_points"] * EMU_PAR_POINT
        mesure = int(round(len(lignes) * hauteur_ligne_emu))
        disponible = boite.hauteur_utile_emu
        trouves.append(
            _debordement(
                ou=ou or "cadre",
                texte=texte,
                niveau=niveau,
                mesure_emu=mesure,
                disponible_emu=disponible,
                lignes_posees=len(lignes),
                lignes_tenables=tenables,
                signes_poses=len(texte),
                signes_tenables=budget["signes_tenables"],
                budget=budget,
            )
        )

    for ligne in coupe["trop_larges"]:
        largeur, _ = mesureur.largeur_emu(ligne, corps_points)
        trouves.append(
            _debordement(
                ou=f"{ou or 'cadre'} (mot insecable)",
                texte=ligne,
                niveau=niveau,
                mesure_emu=largeur,
                disponible_emu=boite.largeur_utile_emu,
                lignes_posees=1,
                lignes_tenables=1,
                signes_poses=len(ligne),
                signes_tenables=budget["signes_par_ligne"],
                budget=budget,
            )
        )
    return trouves


@dataclass(frozen=True)
class Paragraphe:
    """Un paragraphe tel qu'il sera rendu : son texte, et ce que son niveau herite.

    `interligne` et `espace_avant_points` ne sont pas des raffinements : le
    masque par defaut d'Office pose 10 points avant chaque puce et un interligne
    de 90 %. Les ignorer ferait **sous-estimer** la hauteur d'un corps de cinq
    puces d'environ cinquante points -- le sens ou un defaut ne se voit pas.
    """

    texte: str
    corps_points: float
    retrait_emu: int = 0
    niveau: int = 0
    interligne: float = 1.0
    espace_avant_points: float = 0.0


def depassements_de_paragraphes(
    paragraphes: list[Paragraphe],
    boite: Boite,
    mesureur: Mesureur,
    *,
    ou: str = "",
) -> list[dict[str, Any]]:
    """Les debordements d'un cadre a plusieurs paragraphes, **jamais un booleen**.

    Chaque paragraphe est coupe a sa largeur (retrait deduit) et a son corps,
    puis les hauteurs s'additionnent, espacements compris. Le premier espace
    avant n'est pas compte : PowerPoint ne l'applique pas en tete de cadre.

    Vide veut dire « rien ne deborde selon ce regime ». Le regime et son
    incertitude voyagent avec chaque debordement : en regime `estime`, un
    debordement de 3 % peut n'en etre pas un, et c'est a lire, pas a cacher.
    """
    if not paragraphes or boite.largeur_utile_emu <= 0 or boite.hauteur_utile_emu <= 0:
        return []
    premier = paragraphes[0]
    budget = budget_de_cadre(
        boite, mesureur, premier.corps_points, interligne=premier.interligne
    )
    if budget["regime"] == "indisponible":
        return []

    facteur, _ = mesureur.facteur_hauteur_de_ligne()
    enroule = boite.renvoi_a_la_ligne is not False
    hauteur = 0.0
    lignes_posees = 0
    trouves: list[dict[str, Any]] = []
    for rang, paragraphe in enumerate(paragraphes):
        largeur = max(0, boite.largeur_utile_emu - paragraphe.retrait_emu)
        if enroule:
            coupe = decouper(paragraphe.texte, largeur, mesureur, paragraphe.corps_points)
            lignes = coupe["lignes"]
        else:
            # `wrap="none"` : une ligne par paragraphe, et la forme s'etend.
            coupe = {"trop_larges": []}
            lignes = [paragraphe.texte]
        if rang:
            hauteur += paragraphe.espace_avant_points * EMU_PAR_POINT
        hauteur += (
            len(lignes)
            * paragraphe.corps_points
            * facteur
            * paragraphe.interligne
            * EMU_PAR_POINT
        )
        lignes_posees += len(lignes)
        for ligne in coupe["trop_larges"]:
            mesure, _ = mesureur.largeur_emu(ligne, paragraphe.corps_points)
            trouves.append(
                _debordement(
                    ou=f"{ou or 'cadre'} (mot insecable, paragraphe {rang + 1})",
                    texte=ligne,
                    niveau=paragraphe.niveau,
                    mesure_emu=mesure,
                    disponible_emu=largeur,
                    lignes_posees=1,
                    lignes_tenables=1,
                    signes_poses=len(ligne),
                    signes_tenables=budget["signes_par_ligne"],
                    budget=budget,
                )
            )

    if hauteur > boite.hauteur_utile_emu + TOLERANCE_EMU:
        signes = sum(len(p.texte) for p in paragraphes)
        trouves.insert(
            0,
            _debordement(
                ou=ou or "cadre",
                texte=" / ".join(p.texte for p in paragraphes),
                niveau=None,
                mesure_emu=int(round(hauteur)),
                disponible_emu=boite.hauteur_utile_emu,
                lignes_posees=lignes_posees,
                # Calcule au corps et a l'interligne du premier paragraphe : un
                # cadre a corps melanges n'a pas de nombre de lignes unique.
                lignes_tenables=budget["lignes_tenables"],
                signes_poses=signes,
                signes_tenables=budget["signes_tenables"],
                budget=budget,
            ),
        )
    return trouves


def _debordement(
    *,
    ou: str,
    texte: str,
    niveau: int | None,
    mesure_emu: int,
    disponible_emu: int,
    lignes_posees: int,
    lignes_tenables: int,
    signes_poses: int,
    signes_tenables: int,
    budget: dict[str, Any],
) -> dict[str, Any]:
    depassement = max(0, mesure_emu - disponible_emu)
    return {
        "ou": ou,
        # Tronque a 80 signes, comme le fait deja la mesure de rendu : la liste
        # complete des textes n'apprendrait rien et pesrait sur la reponse.
        "texte": texte[:80],
        "niveau": niveau,
        "mesure_emu": mesure_emu,
        "disponible_emu": disponible_emu,
        "depassement_emu": depassement,
        "depassement_pct": (
            round(100 * depassement / disponible_emu, 1) if disponible_emu else None
        ),
        "lignes_posees": lignes_posees,
        "lignes_tenables": lignes_tenables,
        "signes_poses": signes_poses,
        "signes_tenables": signes_tenables,
        "regime": budget["regime"],
        "incertitude_relative_pct": budget["incertitude_relative_pct"],
        "tolerance_emu": TOLERANCE_EMU,
    }


def corps_maximal(
    texte: str,
    boite: Boite,
    mesureur: Mesureur,
    *,
    corps_min_points: float = 8.0,
    corps_max_points: float = 96.0,
    pas: float = 0.5,
) -> dict[str, Any]:
    """Le plus grand corps auquel le texte tient encore, par dichotomie.

    **C'est ce qu'on propose a la place d'un `fontScale`.** Office porte un
    `normAutofit` dont l'echelle n'est recalculee qu'a la prochaine edition, pas
    a l'ouverture : en ecrire une sans l'avoir calculee afficherait le texte a
    une taille fausse jusqu'a ce que quelqu'un clique dedans. Et la calculer
    demanderait de connaitre la regle de hauteur de ligne d'Office **et** son jeu
    de pas, dont aucun des deux n'a ete verifie.

    Un corps explicite, lui, s'ecrit dans le fichier et **se voit**.
    """
    bas, haut = corps_min_points, corps_max_points
    if not _tient(texte, boite, mesureur, bas):
        return {
            "corps_max_points": None,
            "regime": mesureur.regime.nom,
            "methode": "dichotomie sur le corps, a metrique constante",
            "reserve": (
                f"Le texte ne tient pas meme a {corps_min_points} points : c'est un"
                " probleme de longueur, pas de corps."
            ),
        }
    while haut - bas > pas:
        milieu = (bas + haut) / 2
        if _tient(texte, boite, mesureur, milieu):
            bas = milieu
        else:
            haut = milieu
    return {
        "corps_max_points": round(bas, 1),
        "regime": mesureur.regime.nom,
        "methode": "dichotomie sur le corps, a metrique constante",
        "reserve": (
            "Ce corps s'ecrit dans le fichier et se voit. Ce n'est pas un fontScale :"
            " la passerelle n'en ecrit aucun, parce qu'Office ne le recalcule qu'a la"
            " prochaine edition."
        ),
    }


def _tient(texte: str, boite: Boite, mesureur: Mesureur, corps: float) -> bool:
    budget = budget_de_cadre(boite, mesureur, corps)
    if budget["regime"] == "indisponible":
        return False
    coupe = decouper(texte, boite.largeur_utile_emu, mesureur, corps)
    return len(coupe["lignes"]) <= budget["lignes_tenables"] and not coupe["trop_larges"]


__all__ = [
    "CHAINE_DE_REFERENCE",
    "MARGES_DEFAUT_EMU",
    "Boite",
    "Mesureur",
    "Paragraphe",
    "budget_de_cadre",
    "budget_indisponible",
    "corps_maximal",
    "decouper",
    "depassements",
    "depassements_de_paragraphes",
]
