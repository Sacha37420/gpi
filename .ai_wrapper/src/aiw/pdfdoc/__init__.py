"""Fabrication de PDF interactifs : le document se construit ici et ne sort jamais.

**Deux paquets, deux promesses opposees.** `aiw/pdf/` ne lit pas le document :
il le transmet a un service qui facture a la page, et c'est ce qui rend honnete
la fenetre qui annonce cette sortie. Ce paquet-ci dit exactement l'inverse : il
**fabrique** un document, entierement sur la machine, et **rien n'en sort**.

Les deux promesses sont tenues par deux tests symetriques, pas par ces phrases :

* `test_aucune_bibliotheque_pdf_n_est_importee` interdit toute bibliotheque PDF
  dans `aiw/pdf/` -- et ce paquet-ci, qui en est un **frere** et non un
  descendant, le laisse intact sans exception ni liste d'exclusion ;
* `test_le_paquet_ne_nomme_aucune_bibliotheque_reseau` interdit ici `httpx`,
  `requests`, `urllib` et `socket`, a quelque niveau que ce soit. C'est ce qui
  rend **structurel** le fait que ce module ne joint jamais le reseau.

La seconde garde porte plus loin que le reseau du paquet. Un PDF interactif est
un programme autant qu'un document : le format porte du JavaScript, des actions
au chargement, et une action « soumettre ce formulaire a cette adresse ». Une
passerelle qui ecrirait cela produirait, sous la forme la plus anodine qui soit,
le canal de sortie que `web_fetch` refuse d'etre en restant `GET` seul -- et la
fenetre de validation n'y montrerait qu'un formulaire. Aucun outil de cette
famille n'a donc de parametre par lequel du code ou une adresse de soumission
pourrait entrer, et un test relit les **octets produits** pour le verifier :
c'est le seul niveau ou la garantie vaille.

Les bibliotheques sont un extra, jamais un socle : la passerelle demarre sans,
et `pdfdoc_status` repond meme quand rien n'est installe. C'est le patron des
modules d'analyse, de cartographie et de figures, et il ne se reinvente pas.
"""

from __future__ import annotations

from ..optional_deps import Dependencies, missing_distributions, require_extra

# Les quatre regimes de mesure du texte. **La liste n'est pas definie ici** :
# elle est reexportee depuis `aiw.typo.regimes`, qui la tient pour tout le
# depot. Une seule grammaire, une seule source -- deux declarations, meme
# identiques le premier jour, divergent au premier ajout.
#
# Deux choses a savoir pour l'employer **depuis le PDF** :
#
# * **`indisponible` ne sera jamais produit ici.** Il se declenche quand la
#   boite ou le texte doit tenir n'est pas resolvable ; or un `/Rect`
#   d'annotation, une cellule ou un cadre dessine sont toujours connus au
#   moment ou l'on ecrit. Le plancher garanti de cette famille est `estime`.
# * **`exact` nomme la methode, pas la marge d'erreur.** Il signifie « mesure
#   sur les tables de la police elle-meme, sans estimation ». L'incertitude
#   residuelle, elle, est une propriete **du format de rendu** et non du regime :
#   en OOXML elle vaut 0,62 % et son residu est le crenage ; ici elle est nulle.
#   Voir `RESIDU_EXACT_PCT`, qui porte la condition sous laquelle elle l'est.
from ..typo.regimes import REGIMES

#: Les deux bibliotheques du module, et elles ne font pas le meme travail.
#: `reportlab` **ecrit** le document et genere lui-meme les flux d'apparence des
#: champs -- c'est la raison du choix, pas un detail : sans cette generation il
#: faudrait compter sur `NeedAppearances`, que les moteurs ne traitent pas
#: pareil et qui laisse des champs vides chez le destinataire. `pypdf` **relit**
#: les octets produits, ce qui est la seule facon de tenir la garde « aucune cle
#: bannie » a un niveau qui vaille.
PDFDOC_DEPENDENCIES: Dependencies = (("reportlab", "reportlab"), ("pypdf", "pypdf"))

#: Les deux roues sont `py3-none-any` : aucune dependance binaire, aucun
#: compilateur, aucune bibliotheque systeme. C'est l'inverse exact du piege
#: documente pour GDAL, et c'est pourquoi une seule commande suffit ici.
INSTALL_COMMAND = 'pip install -e ".ai_wrapper[pdfdoc]"'

#: Residu du regime `exact` **dans ce format**, en pourcentage : zero.
#:
#: Ce n'est pas une pretention, c'est une propriete du PDF. Le format n'applique
#: ni crenage, ni ligature contextuelle, ni justification : la position de chaque
#: glyphe est ecrite par le producteur du fichier, et la somme des chasses
#: **est** l'avance. A comparer aux 0,62 % de residu que `aiw.typo` mesure pour
#: le rendu OOXML, ou le crenage s'applique.
RESIDU_EXACT_PCT = 0.0

#: **Et voici a quelle condition ce zero tient.** Trois operateurs de flux de
#: contenu modifient l'avance sans toucher aux chasses : `Tc` (espacement de
#: caractere), `Tw` (espacement de mot) et `Tz` (echelle horizontale). Le module
#: n'en ecrit aucun, et un test relit les octets produits pour le verifier.
#:
#: La condition est ecrite **a cote** du zero plutot qu'en note de bas de page :
#: un residu nul qui cesserait de l'etre sans que rien ne le dise serait pire
#: qu'un residu annonce, parce que personne ne penserait a le remettre en cause.
OPERATEURS_QUI_CASSENT_L_EXACTITUDE: tuple[str, ...] = ("Tc", "Tw", "Tz")

#: Ce qui continue de fonctionner sans l'extra, rappele dans chaque refus : une
#: famille indisponible ne doit pas laisser croire que la passerelle est a terre.
_AUTRES = (
    "Les autres familles -- Excel, Word, PowerPoint, navigateur, analyse, "
    "cartographie, figures -- ne dependent pas de cet extra."
)


def missing_pdfdoc_dependencies() -> list[str]:
    """Noms de distribution des bibliotheques absentes, dans l'ordre declare."""
    return missing_distributions(PDFDOC_DEPENDENCIES)


def pdfdoc_available() -> bool:
    """Vrai si un document peut reellement etre fabrique et relu."""
    return not missing_pdfdoc_dependencies()


def require_pdfdoc_deps() -> None:
    """Refuse un geste de fabrication quand l'extra manque, en disant quoi lancer.

    Jamais appele par `pdfdoc_status` : c'est justement son role de repondre
    quand rien n'est installe, et de donner alors la commande exacte. Un outil
    d'etat qui refuserait faute de dependances ne dirait plus rien a celui qui
    cherche precisement ce qui lui manque.
    """
    require_extra(
        missing_pdfdoc_dependencies(),
        module_label="La fabrication de PDF interactifs",
        install_command=INSTALL_COMMAND,
        others=_AUTRES,
    )


__all__ = [
    "INSTALL_COMMAND",
    "OPERATEURS_QUI_CASSENT_L_EXACTITUDE",
    "PDFDOC_DEPENDENCIES",
    "REGIMES",
    "RESIDU_EXACT_PCT",
    "missing_pdfdoc_dependencies",
    "pdfdoc_available",
    "require_pdfdoc_deps",
]
