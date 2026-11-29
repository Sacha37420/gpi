"""Les regimes de mesure du texte : qui a parle, et ce que sa parole vaut.

**Contrat partage.** Ce module est repris par d'autres familles que PowerPoint
-- Word, et le lot « PDF interactif ». Les valeurs sont donc une **liste
fermee**, et les incertitudes des **mesures**, pas des marges choisies.

Le principe, en une phrase : *le resultat d'un calcul de texte porte toujours le
regime qui l'a produit, et jamais un booleen.* « Ca tient » ne se verifie pas ;
« ca tient selon une estimation a plus ou moins 40 % » se verifie, et se
conteste.

QUATRE VALEURS, ET POURQUOI LA QUATRIEME
----------------------------------------

Le §5.3 du fichier de lot en annonce trois -- `estime`, `exact`, `mesure` -- qui
decrivent **par quoi** la largeur a ete obtenue. Il en manque une, et son absence
laisserait un cas sans reponse.

`indisponible` ne se declenche **pas** par manque de metrique. C'est le point
qui la rend necessaire plutot que redondante : la metrique `estime` repose sur
une table livree avec le code, donc elle ne peut pas manquer -- il y a toujours
un chiffre a rendre, fut-il large. `indisponible` se declenche par **manque de
geometrie** : quand la boite dans laquelle le texte doit tenir n'est pas
resolvable. `describe_placeholder` rend deja `None` dans ce cas, avec sa note en
clair -- « geometrie non resolvable : ce type d'espace reserve n'a pas
d'equivalent dans le masque ».

Sans cette quatrieme valeur, ce cas devrait se ranger sous `estime`, et rendre
un budget en signes calcule sur une largeur inconnue. Ce serait un chiffre sans
source, c'est-a-dire exactement le defaut que ce module existe pour empecher.

**Consequence pour un lot qui fournit lui-meme sa geometrie** (un PDF, une page
HTML, une cellule de tableau dont on connait la largeur) : il ne rencontrera
**jamais** `indisponible`, et son plancher garanti est `estime`. La quatrieme
valeur ne lui coute donc rien a implementer -- elle lui coute seulement de la
reconnaitre si elle lui arrive.

CE QUE CHAQUE REGIME VAUT, MESURE
---------------------------------

Sur 2016 mesures (48 chaines francaises x 6 corps x 7 polices), la reference
etant le moteur de rendu dedie. Les chiffres sont des 90es centiles de l'erreur
relative, et le **sens** de l'erreur compte autant que son amplitude : une
metrique qui surestime est penible, une metrique qui sous-estime promet qu'un
texte tient alors qu'il debordera.
"""

from __future__ import annotations

from dataclasses import dataclass

#: La liste fermee. Toute valeur hors de celle-ci est un defaut, et un test le
#: verifie : un cinquieme regime introduit en douce serait un regime dont
#: personne ne connait l'incertitude.
REGIMES: tuple[str, ...] = ("mesure", "exact", "estime", "indisponible")

#: Par quoi le regime a ete rempli. Deux regimes peuvent partager une valeur
#: (`estime` vient d'une table par famille **ou** de chasses generiques), et
#: leurs incertitudes different d'un facteur soixante : le regime seul ne suffit
#: donc pas a lire un resultat.
ORIGINES: tuple[str, ...] = (
    "chromium",
    "fichier_police",
    "table_embarquee",
    "chasses_generiques",
    "aucune",
)

#: Sens de l'erreur. **`sous_estime` ne doit etre le sens d'aucun regime
#: livre** : c'est le critere qui a fait ecarter `PIL.ImageFont`, dont la
#: mediane est excellente (+0,29 %) mais qui sous-estime dans 41,1 % des cas
#: parce qu'il quantifie chaque chasse au pixel entier, vers le bas aussi bien
#: que vers le haut.
SENS: tuple[str, ...] = ("surestime", "symetrique", "sous_estime")


@dataclass(frozen=True)
class Regime:
    """Ce qu'un regime vaut, et ce qu'il faut en dire."""

    nom: str
    origine: str
    #: 90e centile de l'erreur relative mesuree, en pourcentage.
    incertitude_relative_pct: float | None
    sens: str | None
    #: Phrase a reprendre telle quelle dans une reponse d'outil.
    mention: str


#: Les incertitudes **mesurees**, pas choisies. Elles se remesurent quand le
#: corpus change ; elles ne se reglent pas.
MESURES: dict[str, Regime] = {
    "chromium": Regime(
        nom="mesure",
        origine="chromium",
        incertitude_relative_pct=0.30,
        sens="symetrique",
        mention=(
            "Mesure par un moteur de rendu, crenage compris. Le resultat depend des"
            " polices installees sur cette machine : il n'est pas portable."
        ),
    ),
    "fichier_police": Regime(
        nom="exact",
        origine="fichier_police",
        # **Zero, et ce n'est pas une coquetterie.** `exact` nomme la methode,
        # pas la marge : « mesure sur les tables de la police elle-meme, sans
        # estimation ». La somme des chasses est exacte. Ce qui s'y ajoute
        # ensuite depend du **format de rendu**, pas du regime -- voir
        # `RESIDUS_DE_RENDU`.
        incertitude_relative_pct=0.0,
        sens="surestime",
        mention=(
            "Chasses lues dans le fichier de police : la methode est exacte."
            " L'ecart residuel depend du format de rendu et lui est declare a part."
        ),
    ),
    "table_embarquee": Regime(
        nom="estime",
        origine="table_embarquee",
        incertitude_relative_pct=0.62,
        sens="surestime",
        mention=(
            "Chasses d'une table livree avec la passerelle, la police n'ayant pas ete"
            " trouvee sur cette machine. Juste pour la version de police mesuree ;"
            " une autre version peut deriver."
        ),
    ),
    "chasses_generiques": Regime(
        nom="estime",
        origine="chasses_generiques",
        incertitude_relative_pct=40.37,
        sens="surestime",
        mention=(
            "Estimation par chasses generiques, independantes de la police :"
            " plus ou moins 40 %. Le budget est utilisable pour ecarter un texte"
            " manifestement trop long, pas pour ajuster au signe pres."
        ),
    ),
    "aucune": Regime(
        nom="indisponible",
        origine="aucune",
        incertitude_relative_pct=None,
        sens=None,
        mention=(
            "Aucun budget n'a pu etre calcule : la geometrie du cadre n'est pas"
            " resolvable. Ce n'est pas une panne, et ce n'est pas zero -- c'est une"
            " largeur inconnue, et aucun nombre de signes n'est rendu."
        ),
    ),
}

#: Ce que le **format de rendu** ajoute a une methode exacte, en pourcentage.
#:
#: Divergence trouvee par croisement entre deux lots, et resolue sans arbitrage :
#: `exact` n'avait pas la meme valeur cote OOXML et cote PDF, parce que le 0,62 %
#: etait rattache au regime alors qu'il est une propriete du format.
#:
#: - **`ooxml` : 0,62 %** au 90e centile, en surestimation. C'est le crenage --
#:   la somme des chasses ignore le resserrement que `GPOS` applique entre
#:   certaines paires. Mesure sur 2016 cas contre un moteur de rendu ;
#: - **`pdf` : 0,0 %**, et pour une raison structurelle et non par chance :
#:   aucune ligature contextuelle, aucune justification, la position de chaque
#:   glyphe est ecrite par le producteur du fichier -- la somme des chasses
#:   **est** l'avance ;
#: - **`svg` : 0,62 %**, meme mecanique qu'OOXML puisque le rendu passe par un
#:   moteur qui applique `GPOS`.
#:
#: Chaque famille consommatrice declare le sien ; le regime, lui, ne le porte
#: pas.
RESIDUS_DE_RENDU: dict[str, float] = {"ooxml": 0.62, "pdf": 0.0, "svg": 0.62}

#: Tolerance de depassement, en EMU. 1 point = 12 700 EMU. Une tolerance non
#: dite est un seuil que personne ne peut verifier : celle-ci est portee dans la
#: reponse, a cote du depassement qu'elle a laisse passer.
TOLERANCE_EMU: int = 12_700


def regime_pour(origine: str) -> Regime:
    """Le regime correspondant a une origine, ou `indisponible` par defaut."""
    return MESURES.get(origine, MESURES["aucune"])


def incertitude_totale(origine: str, rendu: str = "ooxml") -> float | None:
    """Ce que vaut reellement une mesure, methode **et** format compris.

    Deux cas, et leur difference est le fond de la correction :

    - quand la **methode est exacte** (chasses lues dans la police), tout
      l'ecart restant vient du format de rendu : c'est `RESIDUS_DE_RENDU` ;
    - quand la methode est **estimee**, son erreur propre a ete mesuree contre
      un moteur de rendu reel -- elle **contient deja** le residu de rendu, et
      les additionner reviendrait a le compter deux fois.
    """
    regime = regime_pour(origine)
    if regime.incertitude_relative_pct is None:
        return None
    if origine == "fichier_police":
        return RESIDUS_DE_RENDU.get(rendu, RESIDUS_DE_RENDU["ooxml"])
    return regime.incertitude_relative_pct


def refus_ferme(regime: str) -> bool:
    """Un depassement doit-il etre un refus, ou un avertissement nomme ?

    **La durete du refus suit le regime**, et c'est coherent avec le fait que le
    regime soit rendu. Refuser sur une estimation a plus ou moins 40 % bloquerait
    des textes qui tiennent dans pres d'un cas sur deux ; laisser passer sur une
    mesure exacte laisserait deborder ce qu'on savait trop long.
    """
    return regime in ("mesure", "exact")


__all__ = [
    "MESURES",
    "ORIGINES",
    "REGIMES",
    "RESIDUS_DE_RENDU",
    "SENS",
    "TOLERANCE_EMU",
    "Regime",
    "incertitude_totale",
    "refus_ferme",
    "regime_pour",
]
