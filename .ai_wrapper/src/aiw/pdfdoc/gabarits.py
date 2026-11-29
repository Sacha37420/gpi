"""Le catalogue ferme des gabarits -- et **un gabarit sans refus est une suggestion**.

**Pourquoi un catalogue ici, alors que Word et PowerPoint s'en passent.** Cote
Office, la charte se **capture** depuis un document reel : `styles.xml`,
`theme1.xml` et leurs voisins sont des parties separables, et c'est ce qui rend
possible de reposer une couche de style sur un document qui a deja son texte.
**Un PDF n'a pas de couche de style.** Son apparence *est* la suite des
operateurs de dessin de son flux de contenu. Il n'y a donc rien a capturer, et
aucun equivalent possible de `word_template_apply` : l'operation n'est pas
imprudente, elle est **indefinie**.

Rien ne vient donc remplacer le catalogue. Sans lui, chaque marge, chaque corps
et chaque hauteur de cadre serait invente au moment d'ecrire, sans referentiel
-- c'est-a-dire tres exactement le defaut que `CLAUDE.md` nomme
`latitude_excessive` : « un outil t'a laisse fournir une valeur dont tu n'avais
aucune source, et rien ne t'a demande d'ou elle venait ».

**Trois entrees, et non onze.** L'unite d'un gabarit PDF est le **document**,
pas la page : un rapport navigable, c'est une geometrie de page repetee
quatre-vingts fois. C'est ce qui rend ce catalogue petit la ou celui d'un
diaporama -- suite de pages heterogenes -- ne peut pas l'etre.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Refus:
    """Ce qu'un gabarit refuse, et pourquoi il le refuse.

    Le motif n'est pas decoratif : c'est lui qui evite qu'on rouvre le refus
    trois mois plus tard, et c'est lui que l'outil recopie dans sa reponse.
    """

    identifiant: str
    enonce: str
    motif: str


@dataclass(frozen=True)
class Emplacement:
    """Un endroit du gabarit qui accueille du texte, et dont le budget se calcule.

    `role` dit ce qu'on y met ; `lignes` borne la hauteur. Le budget en signes
    n'est **pas** ici : il depend du format, de la police et du corps, donc il se
    calcule a la demande. Un catalogue statique qui porterait un nombre de
    signes mentirait des qu'on passerait de A4 en A5.
    """

    nom: str
    role: str
    lignes: int
    #: Vrai quand l'emplacement doit rester lisible une fois le document imprime
    #: et rempli au stylo -- ce qui interdit d'y compter sur un champ.
    imprimable: bool = True


@dataclass(frozen=True)
class Gabarit:
    """Une famille de document, sa structure, ses refus et sa couche de repli."""

    identifiant: str
    intitule: str
    structure: tuple[str, ...]
    emplacements: tuple[Emplacement, ...]
    refus: tuple[Refus, ...]
    #: Ce qui doit rester vrai quand l'interactivite ne fonctionne pas. C'est la
    #: contrainte la plus structurante du lot : elle decide de la taille des
    #: cadres, de la place des intitules et de l'espace laisse a une ecriture
    #: manuscrite.
    couche_de_repli: str
    non_verifie: tuple[str, ...] = field(default_factory=tuple)


_REFUS_COMMUNS = (
    Refus(
        identifiant="url_schema_non_admis",
        enonce="Une URL dont le schema n'est ni https, ni http, ni mailto est refusee.",
        motif=(
            "La liste est fermee. Un `javascript:` ou un `file:` dans un document "
            "diffuse vise la machine du destinataire, pas la notre."
        ),
    ),
    Refus(
        identifiant="lien_interne_hors_bornes",
        enonce="Un lien vers une page qui n'existe pas est refuse, avec le nombre de pages.",
        motif=(
            "Un lien mort ne leve rien a l'ouverture : il ne fait simplement rien, "
            "et le lecteur croit avoir mal clique."
        ),
    ),
    Refus(
        identifiant="texte_hors_budget",
        enonce="Un texte au-dela du budget de son emplacement est refuse, avec le compte reel.",
        motif=(
            "Un PDF ne recalcule rien : ce qui depasse est coupe une fois pour "
            "toutes, chez tout le monde, sans message. Le refus arrive donc avant "
            "l'ecriture -- jamais une troncature, jamais une reduction de corps "
            "decidee seule."
        ),
    ),
)


_RAPPORT = Gabarit(
    identifiant="rapport_navigable",
    intitule="Rapport navigable (sommaire cliquable, signets, renvois internes)",
    structure=("page de titre", "sommaire", "corps en sections numerotees", "annexes"),
    emplacements=(
        Emplacement("titre", "titre de couverture", lignes=3),
        Emplacement("sous_titre", "sous-titre et date", lignes=2),
        Emplacement("titre_section", "titre de section, par niveau", lignes=2),
        Emplacement("legende", "legende de figure ou de tableau", lignes=2),
    ),
    refus=_REFUS_COMMUNS
    + (
        Refus(
            identifiant="sommaire_saisi",
            enonce="Un sommaire fourni en texte est refuse : il se derive de l'arbre des titres.",
            motif=(
                "Un sommaire tape a la main mentira des la premiere insertion. C'est "
                "le meme raisonnement qu'un champ {PAGE} dans Word : ecrire « 1 » a sa "
                "place donnerait « 1 » sur les deux cents pages."
            ),
        ),
        Refus(
            identifiant="section_sans_titre",
            enonce="Une section sans titre est refusee.",
            motif=(
                "Elle serait absente des signets et du sommaire -- invisible dans les "
                "deux endroits par lesquels on navigue un rapport."
            ),
        ),
        Refus(
            identifiant="signets_trop_profonds",
            enonce="Au-dela de la profondeur du gabarit, refus avec la profondeur reelle.",
            motif="Un plan qui descend trop bas ne se lit plus, il se devine.",
        ),
    ),
    couche_de_repli=(
        "Le sommaire porte des **numeros de page en texte**, pas seulement des "
        "liens. Un sommaire uniquement cliquable est inutile sur papier, et c'est "
        "la consequence la plus concrete de la regle de repli pour ce gabarit : "
        "elle change le dessin, pas seulement le comportement."
    ),
)


_FICHE = Gabarit(
    identifiant="fiche_de_releve",
    intitule="Fiche de releve, remplissable **et** imprimable",
    structure=(
        "bandeau d'identification",
        "blocs de champs",
        "bloc d'observations libre",
        "bloc date et signataire",
    ),
    emplacements=(
        Emplacement("intitule_fiche", "intitule de la fiche", lignes=2),
        Emplacement("consigne", "consigne de remplissage et de renvoi", lignes=4),
        Emplacement("intitule_champ", "intitule dessine a cote de chaque cadre", lignes=2),
        Emplacement("observations", "zone d'ecriture libre", lignes=8),
    ),
    refus=_REFUS_COMMUNS
    + (
        Refus(
            identifiant="champ_sans_intitule_dessine",
            enonce=(
                "Un champ sans intitule **dessine en contenu de page** est refuse -- "
                "en plus de son intitule accessible, qui reste obligatoire."
            ),
            motif=(
                "Ce sont deux obligations et non une. Le /TU sert au lecteur d'ecran ; "
                "l'intitule dessine sert a celui qui imprime la fiche et la remplit au "
                "stylo. Sans lui le document n'est plus rien des que l'interactivite "
                "ne fonctionne pas."
            ),
        ),
        Refus(
            identifiant="cadres_qui_se_recouvrent",
            enonce="Deux cadres dont les rectangles se recouvrent sont refuses, en les nommant.",
            motif=(
                "Invisible a l'oeil, fatal a l'ordre de tabulation et a l'impression. "
                "Rien dans le format ne l'interdit, donc rien ne le signalera."
            ),
        ),
        Refus(
            identifiant="cadre_hors_zone_imprimable",
            enonce="Un cadre hors de la zone imprimable est refuse, avec le depassement en mm.",
            motif=(
                "A l'ecran, rien. Sur papier, la derniere colonne est rognee -- et "
                "personne ne le voit avant d'avoir imprime."
            ),
        ),
        Refus(
            identifiant="enumeration_trop_longue",
            enonce=(
                "Une liste fermee au-dela du plafond du gabarit est refusee, avec le "
                "compte reel et la proposition de repli."
            ),
            motif=(
                "Une liste deroulante ne s'imprime pas : sur papier il ne reste qu'une "
                "case vide. Le cas est reel et il est dans ce depot -- le champ "
                "`Usage` du socle administratif compte 41 modalites."
            ),
        ),
        Refus(
            identifiant="valeur_prerremplie_sans_origine",
            enonce=(
                "Une valeur pre-remplie sans `origine: utilisateur` est refusee, et "
                "aucune donnee personnelle n'est pre-remplie."
            ),
            motif=(
                "Un formulaire livre pre-rempli de noms ou de references fournis par le "
                "modele est la faute la plus tentante et la moins visible : elle "
                "produit un document parfaitement presentable."
            ),
        ),
    ),
    couche_de_repli=(
        "Chaque champ est un triplet : intitule **dessine**, cadre **dessine**, et "
        "annotation dont le rectangle coincide avec le cadre. Rien dans le format "
        "ne contraint ces trois objets a coincider -- c'est le gabarit qui le "
        "garantit, parce qu'une seule geometrie les sert tous les trois."
    ),
    non_verifie=(
        "La hauteur minimale d'un cadre destine a une ecriture manuscrite n'est "
        "adossee a aucun referentiel lu : c'est une valeur du gabarit, declaree et "
        "refusable, jamais presentee comme une norme.",
    ),
)


_FORMULAIRE = Gabarit(
    identifiant="formulaire_administratif",
    intitule="Formulaire administratif (fiche, plus instructions et mentions)",
    structure=(
        "bloc d'instructions",
        "bandeau d'identification",
        "blocs de champs",
        "bloc des mentions (destinataire, usage des donnees, contact)",
        "bloc signature",
    ),
    emplacements=_FICHE.emplacements
    + (
        Emplacement("instructions", "ce qu'il faut faire du formulaire", lignes=6),
        Emplacement("mentions", "destinataire, usage des donnees, a qui s'adresser", lignes=8),
    ),
    refus=_FICHE.refus
    + (
        Refus(
            identifiant="identite_visuelle_de_l_etat",
            enonce=(
                "Aucun bloc-marque, aucune « Republique francaise », aucune Marianne, "
                "aucun numero Cerfa, aucun logo ministeriel."
            ),
            motif=(
                "C'est le seul refus du lot qui soit **juridique**. Le systeme de "
                "design de l'Etat limite son usage aux sites en .gouv.fr et aux "
                "applications mobiles -- un document n'est ni l'un ni l'autre -- et "
                "une utilisation hors de ce cadre expose a des sanctions pour "
                "confusion avec un service public. Le module peut produire un "
                "formulaire **serieux** ; il ne doit jamais en produire un qui "
                "**passe pour** officiel."
            ),
        ),
        Refus(
            identifiant="mentions_absentes",
            enonce="Le bloc des mentions est obligatoire a la creation de ce gabarit.",
            motif=(
                "Un formulaire recueille des donnees de personnes, il est distribue, "
                "rempli ailleurs et renvoye. C'est le seul gabarit qui puisse imposer "
                "qu'on dise ce qu'on en fait -- et ce qu'il embarque voyage avec lui."
            ),
        ),
    ),
    couche_de_repli=_FICHE.couche_de_repli,
    non_verifie=_FICHE.non_verifie
    + (
        "Aucun texte imposant la mention du traitement des donnees sur un "
        "formulaire papier n'a ete lu. Le module **exige** que l'auteur remplisse "
        "ce bloc ; il n'affirme pas qu'une loi l'impose ni sous quelle forme.",
    ),
)


#: Le catalogue ferme. Le **questionnaire** en est volontairement absent : il ne
#: differe d'une fiche que par le fait que ses reponses sont tabulees entre
#: repondants -- c'est-a-dire exactement ce que l'interdit de soumission ferme,
#: et ce qu'un autre lot du depot couvre par ailleurs. Le garder reviendrait a
#: annoncer un usage que le module ne peut pas servir.
GABARITS: tuple[Gabarit, ...] = (_RAPPORT, _FICHE, _FORMULAIRE)


def par_identifiant(identifiant: str) -> Gabarit | None:
    for gabarit in GABARITS:
        if gabarit.identifiant == identifiant:
            return gabarit
    return None


def identifiants_admis() -> list[str]:
    """Pour un refus qui **liste ce qui existe**, sans rapprochement au plus proche."""
    return [g.identifiant for g in GABARITS]


def refus_de(identifiant: str) -> list[dict[str, str]]:
    """Les refus d'un gabarit, sous la forme que l'outil recopie dans sa reponse."""
    gabarit = par_identifiant(identifiant)
    if gabarit is None:
        return []
    return [
        {"identifiant": r.identifiant, "enonce": r.enonce, "motif": r.motif}
        for r in gabarit.refus
    ]


__all__ = [
    "GABARITS",
    "Emplacement",
    "Gabarit",
    "Refus",
    "identifiants_admis",
    "par_identifiant",
    "refus_de",
]
