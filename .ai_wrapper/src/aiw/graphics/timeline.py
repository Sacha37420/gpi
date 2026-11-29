"""Frises chronologiques : des dates qui ne se devinent pas, un axe qui ne ment pas.

Deux regles portent tout ce fichier.

**Les dates sont en ISO 8601, et rien d'autre.** `AAAA`, `AAAA-MM`,
`AAAA-MM-JJ`, avec la precision qui en decoule et qui s'affiche telle quelle :
1943 reste 1943, il ne devient pas un 1er janvier. Une date en clair est
refusee en listant les formes acceptees, parce que `03/04/2026` est le 3 avril
ici et le 4 mars ailleurs -- et qu'une frise dont les mois sont permutes reste
parfaitement credible.

**L'axe du temps est proportionnel a la duree, ou il n'est plus un axe du
temps.** Quand les evenements se pressent, le module le **dit** plutot que de
comprimer. L'echelle `par_evenement` reste possible : elle espace regulierement
les evenements, et la figure porte alors la mention. C'est le meme mensonge
qu'un axe tronque, et il se traite de la meme facon -- en l'ecrivant sur la
figure.

Le reste est de la disposition : pistes empilees pour eviter les
chevauchements, traits de rappel vers l'axe, barres pour les periodes, bandeaux
de fond pour les eres.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from ..errors import FigureError
from . import svg as svg_tools
from .spec import DATE_PRECISIONS, check_timeline_scale
from .theme import (
    MARGE,
    TAILLE_NOTE,
    TAILLE_SOUS_TITRE,
    TAILLE_TEXTE,
    TAILLE_TITRE,
    couleur_serie,
)

#: Les trois formes ISO 8601 acceptees, et la precision qu'elles portent.
_FORMES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^(\d{4})$"), "annee"),
    (re.compile(r"^(\d{4})-(\d{2})$"), "mois"),
    (re.compile(r"^(\d{4})-(\d{2})-(\d{2})$"), "jour"),
)

#: Geometrie. La frise se lit de gauche a droite, les evenements alternent
#: au-dessus et au-dessous de l'axe.
LARGEUR = 1000.0
HAUTEUR_PISTE = 62.0
LARGEUR_ETIQUETTE = 190.0
RAYON_JALON = 5.0

#: Au-dela de cette part de la largeur occupee par les etiquettes, l'axe
#: proportionnel devient illisible -- et c'est le moment de le dire plutot que de
#: comprimer en silence.
_SEUIL_ENCOMBREMENT = 1.6


@dataclass
class Evenement:
    """Un evenement date, tel qu'il sera place."""

    titre: str
    debut: date
    precision: str
    brut: str
    description: str = ""
    categorie: str = ""
    source: str = ""
    fin: date | None = None
    fin_brute: str = ""
    x: float = 0.0
    piste: int = 0
    dessus: bool = True
    lignes: list[str] = field(default_factory=list)

    @property
    def periode(self) -> bool:
        return self.fin is not None

    def libelle_date(self) -> str:
        """La date **telle qu'elle a ete ecrite**. 1943 ne devient pas 1943-01-01."""
        return f"{self.brut} – {self.fin_brute}" if self.fin_brute else self.brut


def check_date(brut: Any, *, quoi: str) -> tuple[date, str, str]:
    """Date ISO 8601, sa precision et sa forme d'origine. Aucune autre forme.

    Le refus liste les formes acceptees : sans cela l'agent essaie une variante
    apres l'autre, et la variante qui finit par passer n'est pas forcement celle
    qu'il croyait.
    """
    texte = str(brut or "").strip()
    for motif, precision in _FORMES:
        trouve = motif.match(texte)
        if not trouve:
            continue
        morceaux = [int(part) for part in trouve.groups()]
        annee = morceaux[0]
        mois = morceaux[1] if len(morceaux) > 1 else 1
        jour = morceaux[2] if len(morceaux) > 2 else 1
        try:
            return date(annee, mois, jour), precision, texte
        except ValueError as exc:
            raise FigureError(f"{quoi} : date impossible ({texte}) — {exc}.") from None
    formes = ", ".join(f"{nom} ({forme})" for nom, forme in DATE_PRECISIONS.items())
    raise FigureError(
        f"{quoi} : date {texte!r} hors ISO 8601. Formes acceptees : {formes}. "
        "Une date en clair ne se devine pas -- 03/04 est le 3 avril ici et le 4 mars "
        "ailleurs, et une frise dont les mois sont permutes reste credible."
    )


def check_evenements(bruts: Any, *, max_evenements: int) -> list[Evenement]:
    """Valide et ordonne les evenements. Aucun dessin ici."""
    if not isinstance(bruts, list) or not bruts:
        raise FigureError(
            "`evenements` doit etre une liste d'au moins un evenement : "
            "[{'date': '2026-03', 'titre': '...', 'description': '...'}]."
        )
    if len(bruts) > max_evenements:
        raise FigureError(
            f"{len(bruts)} evenements demandes, au-dela du plafond de {max_evenements}. "
            "Une frise de cette taille ne se lit plus : decoupe-la par periode."
        )

    evenements: list[Evenement] = []
    for rang, brut in enumerate(bruts, start=1):
        if not isinstance(brut, dict):
            raise FigureError(f"L'evenement {rang} n'est pas un objet.")
        titre = str(brut.get("titre") or "").strip()
        if not titre:
            raise FigureError(f"L'evenement {rang} n'a pas de titre.")

        debut, precision, texte = check_date(brut.get("date"), quoi=f"Evenement {rang} ({titre})")
        fin = fin_brute = None
        if brut.get("fin"):
            fin, _, fin_brute = check_date(brut["fin"], quoi=f"Fin de l'evenement {rang}")
            if fin < debut:
                raise FigureError(
                    f"Evenement {rang} ({titre}) : la fin ({fin_brute}) precede le debut "
                    f"({texte})."
                )
        evenements.append(
            Evenement(
                titre=titre,
                debut=debut,
                precision=precision,
                brut=texte,
                description=str(brut.get("description") or "").strip(),
                categorie=str(brut.get("categorie") or "").strip(),
                source=str(brut.get("source") or "").strip(),
                fin=fin,
                fin_brute=fin_brute or "",
            )
        )
    evenements.sort(key=lambda evenement: (evenement.debut, evenement.titre))
    return evenements


# ------------------------------------------------------------------ disposition


def placer(evenements: list[Evenement], echelle: str) -> tuple[float, str]:
    """Place les evenements en x et rend l'encombrement des etiquettes.

    En `reguliere`, la position est **proportionnelle a la duree**. En
    `par_evenement`, les evenements sont espaces regulierement -- ce n'est plus
    un axe du temps, et l'appelant doit l'inscrire sur la figure.
    """
    utile = LARGEUR - 2 * MARGE - LARGEUR_ETIQUETTE
    if echelle == "par_evenement" or len(evenements) == 1:
        pas = utile / max(len(evenements) - 1, 1)
        for index, evenement in enumerate(evenements):
            evenement.x = MARGE + LARGEUR_ETIQUETTE / 2 + index * pas
        return _encombrement(evenements), "par_evenement"

    premier = evenements[0].debut
    dernier = max(
        (evenement.fin or evenement.debut for evenement in evenements), default=premier
    )
    etendue = max((dernier - premier).days, 1)
    for evenement in evenements:
        part = (evenement.debut - premier).days / etendue
        evenement.x = MARGE + LARGEUR_ETIQUETTE / 2 + part * utile
    return _encombrement(evenements), "reguliere"


def _encombrement(evenements: list[Evenement]) -> float:
    """Rapport entre la largeur qu'il faudrait aux etiquettes et celle disponible.

    Au-dela de 1, les etiquettes se chevauchent -- c'est ce chiffre qui declenche
    l'avertissement, plutot qu'une compression silencieuse de l'axe.
    """
    if len(evenements) < 2:
        return 0.0
    ecarts = [
        evenements[index + 1].x - evenements[index].x for index in range(len(evenements) - 1)
    ]
    serres = sum(1 for ecart in ecarts if ecart < LARGEUR_ETIQUETTE * 0.55)
    return serres / len(ecarts) * _SEUIL_ENCOMBREMENT


def empiler(evenements: list[Evenement]) -> int:
    """Alterne au-dessus / au-dessous et empile en pistes anti-chevauchement.

    Deux etiquettes voisines sur la meme piste se recouvriraient ; on descend
    d'une piste tant que la place manque. Le nombre de pistes commande la hauteur
    de la figure.
    """
    occupation: dict[tuple[bool, int], float] = {}
    maximum = 0
    for index, evenement in enumerate(evenements):
        evenement.dessus = index % 2 == 0
        piste = 0
        while True:
            cle = (evenement.dessus, piste)
            fin_precedente = occupation.get(cle, float("-inf"))
            if evenement.x - LARGEUR_ETIQUETTE / 2 >= fin_precedente:
                break
            piste += 1
        evenement.piste = piste
        occupation[(evenement.dessus, piste)] = evenement.x + LARGEUR_ETIQUETTE / 2 + 8
        maximum = max(maximum, piste)
    return maximum + 1


# ----------------------------------------------------------------------- dessin


def build(
    *,
    titre: str,
    evenements_bruts: Any,
    echelle: str,
    max_evenements: int,
) -> tuple[svg_tools.Toile, dict[str, Any], list[str]]:
    """Construit la toile de la frise, son rapport et ses avertissements."""
    demande = check_timeline_scale(echelle)
    evenements = check_evenements(evenements_bruts, max_evenements=max_evenements)

    for evenement in evenements:
        corps = evenement.description or ""
        evenement.lignes = svg_tools.couper(corps, LARGEUR_ETIQUETTE - 10, TAILLE_NOTE, lignes_max=3)

    encombrement, retenue = placer(evenements, demande)
    pistes = empiler(evenements)

    marge_haute = MARGE + TAILLE_TITRE + 16
    hauteur_cote = pistes * HAUTEUR_PISTE + 20
    axe_y = marge_haute + hauteur_cote
    hauteur = axe_y + hauteur_cote + MARGE

    toile = svg_tools.Toile(largeur=LARGEUR, hauteur=hauteur)
    toile.ajouter(svg_tools.texte(MARGE, MARGE + TAILLE_TITRE - 6, titre, taille=TAILLE_TITRE, gras=True))

    if retenue == "par_evenement":
        mention = (
            "Axe non proportionnel au temps : les evenements sont espaces regulierement."
        )
        toile.ajouter(
            svg_tools.texte(
                MARGE,
                MARGE + TAILLE_TITRE + TAILLE_SOUS_TITRE + 2,
                mention,
                taille=TAILLE_SOUS_TITRE,
                couleur="var(--aiw-texte-faible)",
                largeur_max=LARGEUR - 2 * MARGE,
                ou="mention d'echelle",
            )
        )

    _dessiner_axe(toile, evenements, axe_y, retenue)
    categories = sorted({evenement.categorie for evenement in evenements if evenement.categorie})
    for evenement in evenements:
        _dessiner_evenement(toile, evenement, axe_y, categories)

    sans_source = [evenement.titre for evenement in evenements if not evenement.source]
    rapport = {
        "evenements": len(evenements),
        "periodes": sum(1 for evenement in evenements if evenement.periode),
        "sans_source": len(sans_source),
        "echelle": retenue,
        "echelle_demandee": demande,
        "pistes": pistes,
        "etendue": [evenements[0].brut, evenements[-1].libelle_date()],
        "categories": categories,
        "debordements": [d.to_dict() for d in toile.debordements],
        "regime_de_mesure": "estime",
    }

    avertissements: list[str] = []
    if retenue == "par_evenement":
        avertissements.append(
            "Echelle `par_evenement` : l'axe **n'est plus un axe du temps**. Les "
            "distances entre evenements ne representent aucune duree. La figure le "
            "porte ecrit -- cite-le aussi a l'utilisateur."
        )
    elif encombrement >= 1.0:
        avertissements.append(
            f"Les etiquettes se chevauchent sur environ {encombrement / _SEUIL_ENCOMBREMENT:.0%} "
            "des intervalles : la frise est lisible mais dense. L'axe reste "
            "proportionnel au temps -- il n'a pas ete comprime. Si tu veux des "
            "evenements egalement espaces, demande echelle='par_evenement', qui dira "
            "sur la figure que l'axe n'est plus metrique."
        )
    if sans_source:
        avertissements.append(
            f"{len(sans_source)} evenement(s) sans source : {', '.join(sans_source[:5])}"
            f"{'...' if len(sans_source) > 5 else ''}. Ce n'est pas un refus -- une "
            "chronologie de projet interne n'en a pas -- mais la figure le compte, et "
            "tu ne peux pas la presenter comme sourcee."
        )
    return toile, rapport, avertissements


def _dessiner_axe(
    toile: svg_tools.Toile, evenements: list[Evenement], axe_y: float, echelle: str
) -> None:
    toile.ajouter(
        svg_tools.ligne(
            MARGE,
            axe_y,
            LARGEUR - MARGE,
            axe_y,
            stroke="var(--aiw-trait)",
            **{"stroke-width": 2},
        )
    )
    for evenement in evenements:
        toile.ajouter(
            svg_tools.texte(
                evenement.x,
                axe_y + 18,
                evenement.libelle_date(),
                taille=TAILLE_NOTE,
                ancrage="middle",
                couleur="var(--aiw-texte-faible)",
                largeur_max=LARGEUR_ETIQUETTE,
                ou=f"date de {evenement.titre}",
            )
        )
    _ = echelle


def _dessiner_evenement(
    toile: svg_tools.Toile, evenement: Evenement, axe_y: float, categories: list[str]
) -> None:
    couleur = (
        couleur_serie(categories.index(evenement.categorie)) if evenement.categorie else
        couleur_serie(0)
    )
    sens = -1 if evenement.dessus else 1
    hauteur = (evenement.piste + 1) * HAUTEUR_PISTE
    y = axe_y + sens * hauteur

    if evenement.periode and evenement.fin is not None:
        # Une periode se voit comme une barre sur l'axe : un jalon seul la ferait
        # lire comme un instant.
        toile.ajouter(
            svg_tools.rect(
                evenement.x, axe_y - 4, max(_largeur_periode(evenement), 6), 8,
                remplissage=couleur, rx=3, opacity=0.55,
            )
        )
    toile.ajouter(
        svg_tools.chemin(
            f"M {evenement.x - RAYON_JALON} {axe_y} a {RAYON_JALON} {RAYON_JALON} 0 1 0 "
            f"{RAYON_JALON * 2} 0 a {RAYON_JALON} {RAYON_JALON} 0 1 0 {-RAYON_JALON * 2} 0 Z",
            fill=couleur,
        )
    )
    toile.ajouter(
        svg_tools.ligne(
            evenement.x, axe_y, evenement.x, y, stroke=couleur,
            **{"stroke-width": 1.2, "stroke-dasharray": "3 3"},
        )
    )

    gauche = evenement.x - LARGEUR_ETIQUETTE / 2
    depart = y + (0 if evenement.dessus else 16)
    toile.ajouter(
        svg_tools.texte(
            gauche,
            depart,
            evenement.titre,
            taille=TAILLE_TEXTE,
            gras=True,
            largeur_max=LARGEUR_ETIQUETTE,
            ou=f"titre de {evenement.titre}",
        )
    )
    toile.verifier_largeur(
        f"titre de {evenement.titre}", evenement.titre, TAILLE_TEXTE, LARGEUR_ETIQUETTE
    )
    for index, ligne in enumerate(evenement.lignes):
        if not ligne:
            continue
        toile.ajouter(
            svg_tools.texte(
                gauche,
                depart + 15 * (index + 1),
                ligne,
                taille=TAILLE_NOTE,
                couleur="var(--aiw-texte-faible)",
                largeur_max=LARGEUR_ETIQUETTE,
                ou=f"description de {evenement.titre}",
            )
        )


def _largeur_periode(evenement: Evenement) -> float:
    """Largeur de la barre d'une periode, en pixels de la frise.

    Approchee : la position exacte de la fin n'est calculee que pour le debut des
    evenements. La barre dit « ca dure », pas « ca dure exactement jusque-la » --
    et la date de fin est ecrite en clair sous l'axe.
    """
    jours = (evenement.fin - evenement.debut).days if evenement.fin else 0
    return min(max(jours / 12.0, 8.0), LARGEUR_ETIQUETTE)


__all__ = [
    "LARGEUR",
    "Evenement",
    "build",
    "check_date",
    "check_evenements",
    "empiler",
    "placer",
]
