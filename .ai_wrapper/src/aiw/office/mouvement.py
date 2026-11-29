"""Catalogue ferme des gestes de mouvement : transitions et constructions.

**Ce module ne fabrique pas d'animation.** Il porte deux choses de nature
differente, et les confondre serait refaire le defaut qu'il existe pour eviter :

- les **transitions standard**, construites directement, parce que leur nom,
  leur type et le domaine de chacun de leurs attributs sont lisibles dans
  ECMA-376. C'est l'exception bornee de `provenance.ecriture_autorisee` ;
- les **constructions de paragraphe**, qui ne se construisent pas. Un `p:bldP`
  declare le decoupage, mais l'animation vit dans `p:tnLst`, dont les nœuds
  portent des `presetID` opaques -- exactement l'identifiant que l'interdit vise.
  Celles-la se **prelevent** dans un fichier reel, se reparametrent par des
  trous nommes, et ne se reecrivent jamais.

D'ou `CATALOGUE_CONSTRUCTIONS`, **livre vide**. Ce n'est pas un oubli : aucune
entree ne peut y figurer sans le fichier dont elle a ete extraite, et une entree
sans provenance fait echouer la garde n2 du lot. Le catalogue se remplit le jour
ou un `.pptx` de reference est fourni, pas avant.

Ce que le module n'offre deliberement pas, et qu'`office_capabilities` declare
avec sa raison : trajectoires personnalisees, declencheurs au clic, minutage
complexe. Le motif n'est pas le risque OOXML -- c'est que **l'apercu ne peut pas
en rendre compte honnetement**. Une trajectoire ne se resume pas en une ligne de
francais ; ce qui ne se rend pas ne se valide pas, donc ne s'ecrit pas.
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: Vitesses de transition. Source : ECMA-376, `p:ST_TransitionSpeed`
#: (transcription lue sur http://www.datypic.com/sc/ooxml/t-p_ST_TransitionSpeed.html).
#: Le defaut du schema est "fast".
VITESSES: tuple[str, ...] = ("slow", "med", "fast")

#: Traduction des vitesses, parce que l'agent et l'utilisateur lisent du francais
#: et que la fenetre de validation affiche ce qu'ils lisent.
VITESSES_FR: dict[str, str] = {"lente": "slow", "moyenne": "med", "rapide": "fast"}


@dataclass(frozen=True)
class Transition:
    """Une entree du catalogue ferme des transitions.

    `element` est le nom qualifie de l'element d'effet, tel qu'ECMA-376 le
    nomme. `attributs_fixes` porte ce qui distingue deux entrees d'un meme
    element -- `p:fade` seul et `p:fade thruBlk="1"` sont deux gestes distincts
    pour l'utilisateur, et un seul element pour le schema.
    """

    #: Ce que l'agent demande, et ce que l'utilisateur lit dans la fenetre.
    libelle: str
    #: Nom qualifie de l'element d'effet, ou None pour le retrait de transition.
    element: str | None
    #: Attributs poses sur l'element d'effet lui-meme.
    attributs_fixes: dict[str, str] = field(default_factory=dict)
    #: Phrase de rendu pour l'apercu. Sans elle l'entree ne s'affiche pas, donc
    #: ne se valide pas, donc n'a pas sa place au catalogue.
    rendu: str = ""


#: Cinq entrees, pas vingt et une. Un catalogue ferme n'oblige pas a exposer
#: tout ce que le format permet -- c'est meme l'inverse de sa raison d'etre :
#: les seize autres transitions d'ECMA-376 sont des effets de diaporama de 1998,
#: et un livrable d'etablissement public n'en a pas l'usage.
CATALOGUE_TRANSITIONS: dict[str, Transition] = {
    "aucune": Transition(
        libelle="aucune",
        element=None,
        rendu="aucune transition (l'effet existant est retire)",
    ),
    "fondu": Transition(
        libelle="fondu",
        element="p:fade",
        rendu="fondu",
    ),
    "fondu_par_le_noir": Transition(
        libelle="fondu par le noir",
        element="p:fade",
        attributs_fixes={"thruBlk": "1"},
        rendu="fondu par le noir",
    ),
    "pousser": Transition(
        libelle="pousser",
        element="p:push",
        rendu="pousser",
    ),
    "balayer": Transition(
        libelle="balayer",
        element="p:wipe",
        rendu="balayer",
    ),
}


@dataclass(frozen=True)
class ProvenanceCapture:
    """D'ou une entree de catalogue a ete prelevee, de facon re-verifiable.

    L'empreinte est un champ et non une phrase : le registre de `provenance.py`
    met l'origine dans une chaine libre, et c'est precisement la chaine libre qui
    a derive (l'origine declaree de l'URI `p14` y nommait un fichier qui ne
    contient pas cette chaine). Un sha256 se re-verifie sans interpretation.
    """

    #: sha256 du .pptx de reference, 64 caracteres hexadecimaux.
    empreinte_source: str
    #: Nom du fichier, sans chemin machine -- un chemin absolu ne se republie pas.
    fichier_source: str
    #: Index de la diapositive prelevee.
    diapositive: int
    #: Date ISO du prelevement.
    preleve_le: str


@dataclass(frozen=True)
class Trou:
    """Un point du gabarit que le reparametrage a le droit de remplir."""

    nom: str
    #: Chemin d'indices d'enfants depuis la racine du gabarit.
    chemin: tuple[int, ...]
    attribut: str
    #: "enum:slow|med|fast", "shape_id", "entier>=1"...
    domaine: str


@dataclass(frozen=True)
class Construction:
    """Un geste de construction preleve dans un fichier reel.

    `gabarit` est fige en octets : ce qui n'est pas un trou ne peut pas etre
    modifie, donc ne peut pas etre invente. C'est la propriete qui rend
    l'interdit structurel plutot que declaratif.
    """

    cle: str
    libelle: str
    #: XML canonicalise (c14n2), octets figes.
    gabarit: bytes
    #: sha256(gabarit) -- l'identite de l'entree.
    empreinte: str
    trous: tuple[Trou, ...]
    #: URI employes par le gabarit. Chacun doit etre declare au registre.
    espaces_de_noms: tuple[str, ...]
    #: Types de relation employes. **Doit rester vide** : un effet n'emporte pas
    #: de media, sans quoi un son entrerait dans le livrable sans que la fenetre
    #: le nomme.
    relations: tuple[str, ...]
    #: Gabarit de la ligne de partition, en francais.
    rendu: str
    source: ProvenanceCapture


#: **Livre vide, et c'est un resultat.** Aucune presentation animee n'etait
#: disponible au moment de la conception, et le modele par defaut de python-pptx
#: n'en porte aucune trace. Une entree ne s'ajoute ici qu'avec le fichier dont
#: elle a ete extraite ; la garde n2 le verifie.
CATALOGUE_CONSTRUCTIONS: dict[str, Construction] = {}


def transitions_disponibles() -> list[str]:
    """Les cles du catalogue, pour un refus qui liste plutot qu'il ne juge."""
    return sorted(CATALOGUE_TRANSITIONS)


__all__ = [
    "CATALOGUE_CONSTRUCTIONS",
    "CATALOGUE_TRANSITIONS",
    "VITESSES",
    "VITESSES_FR",
    "Construction",
    "ProvenanceCapture",
    "Transition",
    "Trou",
    "transitions_disponibles",
]
