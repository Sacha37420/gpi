"""La metrique conservatrice : celle qui marche quand la police est introuvable.

Elle ne connait aucune police. Elle range les caracteres en six classes de
chasse et applique une marge de securite. C'est peu, et c'est **volontairement
large** : une boite trop large laisse un blanc, une boite trop etroite laisse le
texte deborder, et seule la seconde erreur se voit.

**Ce qu'elle vaut, mesure sur 2016 cas** contre un moteur de rendu : mediane
**+24,6 %**, 90e centile **+40,4 %**, et l'erreur est un **biais de famille**
plutot qu'un bruit -- +9,6 % sur Verdana contre +37,3 % sur Calibri, soit
27,6 points d'ecart. Or Calibri est la police par defaut d'Office : la famille
la plus probable d'un livrable est aussi celle ou cette table se trompe le plus.

**Ce qui compte n'est pourtant pas la largeur, c'est le compte de lignes.** Une
surestimation de 24 % qui ne change jamais le nombre de lignes est gratuite ;
une sous-estimation de 3 % qui le change une fois sur dix est un defaut. Mesure
sur 1400 cas : cette table donne le bon compte **56,5 %** du temps, en annonce
**deux lignes de trop dans 5,3 %** des cas, et n'en sous-estime le nombre que
dans 0,14 % -- lesquels disparaissent entierement des qu'on coupe aussi au trait
d'union.

Traduit en service rendu : elle est **sure** mais **couteuse**, et elle retire a
l'agent de l'ordre d'un cinquieme des signes qui tiendraient reellement. D'ou la
regle de `regimes.py` : sur cette estimation, un depassement est un
avertissement nomme et non un refus -- refuser a plus ou moins 40 % bloquerait
des textes qui tiennent dans pres d'un cas sur deux.

Ce module est la **source unique** de ces constantes. `graphics/svg.py` les
importe d'ici plutot que d'en garder une copie : deux tables de chasses
mesurees finiraient par diverger, et personne ne saurait laquelle a servi.
"""

from __future__ import annotations

#: Largeur d'un caractere, en fraction du corps. Relevees sur une sans-serif
#: humaniste ordinaire ; elles visent la surestimation, pas l'exactitude.
CHASSES: dict[str, float] = {
    "iIl|!.,;:'`()[]{}": 0.30,
    "ftrJ\"/\\-": 0.40,
    "abcdeghknopqsuvxyz0123456789$#": 0.56,
    "BCEFKLPSTXYZ&": 0.68,
    "ADGHNOQRUVwm": 0.76,
    "MW%@": 0.92,
}

#: Chasse retenue pour tout caractere absent de la table -- accentues,
#: ponctuation rare, symboles. Volontairement large, et c'est le terme
#: responsable des pires surestimations : sur « cout - delai - qualite » en
#: Times, les cinq accentues et la puce retombent tous ici, et la table reclame
#: une fois et demie la place necessaire.
CHASSE_PAR_DEFAUT = 0.62

#: Marge de securite appliquee a toute estimation. La pile de polices varie
#: d'une machine a l'autre : ce que Segoe UI rend en 100 px, Noto Sans peut le
#: rendre en 106. Sans elle, la mesure serait juste sur la machine qui l'a
#: produite et debordante ailleurs.
MARGE_ESTIMATION = 1.08

#: Caracteres apres lesquels une ligne peut se couper, en plus de l'espace.
#: Sous-ensemble d'UAX #14 qui compte pour du francais administratif :
#: « retrait-gonflement », « cout-efficacite », « et/ou ». Mesure : les ajouter
#: fait tomber les sous-estimations de compte de lignes a **zero**, dans tous
#: les regimes.
COUPURES: tuple[str, ...] = ("-", "/", "–", "—")

#: Espaces qui **ne coupent pas**, et que `str.split()` coupe pourtant.
#:
#: C'est un piege a part entiere, et il vise precisement le francais : U+202F,
#: l'espace fine insecable, est ce que la typographie francaise pose avant
#: `;` `:` `!` `?` et `»`. `str.split()` la traite comme un blanc ordinaire --
#: il coupe donc la ligne exactement la ou elle ne doit pas se couper, **et**
#: remplace le caractere par une espace ordinaire au recollage. Le texte
#: ressort alors modifie sans que rien ne le signale.
#:
#: U+00A0 est l'espace insecable ordinaire, U+2007 l'espace chiffre (qui tient
#: les colonnes de nombres alignees), U+2060 le liant sans chasse.
ESPACES_INSECABLES: tuple[str, ...] = (" ", " ", " ", "⁠")


def mots_secables(texte: str) -> list[str]:
    """Decoupe aux seuls blancs **secables**, en gardant les insecables.

    `str.split()` ne convient pas : il coupe sur tout ce qu'Unicode declare
    blanc, insecables compris. Ici les espaces insecables restent **dans** le
    mot, ce qui est leur raison d'etre.
    """
    mots: list[str] = []
    courant: list[str] = []
    for caractere in str(texte):
        if caractere.isspace() and caractere not in ESPACES_INSECABLES:
            if courant:
                mots.append("".join(courant))
                courant = []
        else:
            courant.append(caractere)
    if courant:
        mots.append("".join(courant))
    return mots

TABLE: dict[str, float] = {
    caractere: chasse for groupe, chasse in CHASSES.items() for caractere in groupe
}


def largeur_generique(texte: str, corps: float) -> float:
    """Largeur **estimee**, marge comprise, dans l'unite du corps.

    Ne jamais presenter ce resultat comme une mesure : c'est une estimation a
    plus ou moins 40 %, et la reponse qui la porte doit le dire.
    """
    total = sum(TABLE.get(caractere, CHASSE_PAR_DEFAUT) for caractere in str(texte))
    return total * corps * MARGE_ESTIMATION


__all__ = [
    "CHASSES",
    "CHASSE_PAR_DEFAUT",
    "COUPURES",
    "ESPACES_INSECABLES",
    "MARGE_ESTIMATION",
    "TABLE",
    "largeur_generique",
    "mots_secables",
]
