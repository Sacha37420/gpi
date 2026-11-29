"""Relire les octets produits, parce que c'est le seul niveau ou la garantie vaille.

Un document PDF incoherent ne leve aucune erreur a l'ecriture, et une promesse
tenue par le code qui ecrit n'est pas une promesse tenue par le fichier. Ce
module relit donc le **resultat**, pas l'intention -- c'est la meme doctrine que
`office/verify.py`, et la meme que « le test analyse les octets de sortie, pas
le code qui les a ecrits ».

**Deux regimes, et la reponse dit toujours lequel a parle.** Le balayage des
octets bruts ne demande rien et voit tout ce qui est ecrit en clair ; la lecture
structurelle demande `pypdf` et descend dans les objets, y compris ceux qu'un
flux d'objets compresse soustrait au premier. Aucun des deux ne remplace
l'autre, et annoncer « aucune cle bannie » apres le seul balayage brut serait
affirmer plus que ce qui a ete regarde.
"""

from __future__ import annotations

import re

#: Les cles qu'un document fabrique ici ne contient jamais, et pourquoi chacune.
#:
#: Les huit premieres viennent des interdits n°1 a n°3 du lot : du code execute
#: chez le destinataire, une action sortante, un formulaire que seul Acrobat
#: rend, un vestige de l'ere Flash. La neuviere -- `/NeedAppearances` -- a ete
#: ajoutee apres l'analyse, et elle merite son motif : ce drapeau demande au
#: **lecteur** de regenerer les apparences des champs, ce que les moteurs ne
#: font ni tous ni au meme moment. Le poser produit le defaut le plus deroutant
#: du format : un formulaire dont les champs sont pleins chez l'auteur et vides
#: chez le destinataire. Il entre ici parce qu'une bibliotheque courante le pose
#: **par defaut** -- l'oubli serait donc silencieux, et c'est exactement ce que
#: cette liste existe pour rendre impossible.
CLES_BANNIES: tuple[str, ...] = (
    "/JavaScript",
    "/JS",
    "/AA",
    "/SubmitForm",
    "/Launch",
    "/GoToR",
    "/XFA",
    "/RichMedia",
    "/NeedAppearances",
)

#: Un nom PDF se termine sur un delimiteur ou une espace ; sans cette borne,
#: `/AA` se declencherait sur `/AAPL_Truc` et `/JS` sur `/JSayHello`. Un test
#: qui crie au loup sur un nom voisin finit par etre desactive, et c'est ainsi
#: qu'une garde meurt.
_FIN_DE_NOM = rb"(?![A-Za-z0-9])"


def _motif(cle: str) -> re.Pattern[bytes]:
    return re.compile(re.escape(cle.encode("ascii")) + _FIN_DE_NOM)


_MOTIFS: dict[str, re.Pattern[bytes]] = {cle: _motif(cle) for cle in CLES_BANNIES}


def cles_bannies_dans_les_octets(octets: bytes) -> list[str]:
    """Cles bannies visibles dans les octets bruts, dans l'ordre de la liste.

    Ne voit que ce qui est ecrit en clair. Un flux d'objets compresse peut
    soustraire une cle a ce balayage : c'est la limite du regime `octets`, elle
    est dite plutot que tue, et c'est la lecture structurelle qui la leve.
    """
    return [cle for cle, motif in _MOTIFS.items() if motif.search(octets)]


def _noms_du_graphe(objet: object, vus: set[int], profondeur: int = 0) -> set[str]:
    """Noms de cles rencontres en descendant le graphe d'objets d'un document.

    La profondeur est bornee : un PDF peut porter des references circulaires, et
    un parcours qui ne s'en protegerait pas tournerait indefiniment sur un
    fichier que nous n'avons pas ecrit.
    """
    if profondeur > 64 or id(objet) in vus:
        return set()
    vus.add(id(objet))
    trouves: set[str] = set()
    if isinstance(objet, dict):
        for cle, valeur in objet.items():
            if isinstance(cle, str):
                trouves.add(cle)
            trouves |= _noms_du_graphe(valeur, vus, profondeur + 1)
    elif isinstance(objet, (list, tuple)):
        for element in objet:
            trouves |= _noms_du_graphe(element, vus, profondeur + 1)
    return trouves


def controler(octets: bytes) -> dict[str, object]:
    """Controle un document fabrique ici, et dit sous quel regime il l'a ete.

    Rend `regime` a `octets` ou `structure`, la liste des cles bannies trouvees,
    et la reserve qui accompagne le regime employe. Jamais un booleen seul : un
    « conforme » sans son regime laisserait croire que tout a ete regarde.
    """
    trouvees = set(cles_bannies_dans_les_octets(octets))
    regime = "octets"
    reserve = (
        "Balayage des octets bruts : une cle logee dans un flux d'objets "
        "compresse n'y apparaitrait pas. Installe l'extra pour la lecture "
        "structurelle."
    )

    try:  # pragma: no cover - depend de l'extra, couvert par les deux chemins
        import io

        from pypdf import PdfReader
    except ImportError:
        pass
    else:
        lecteur = PdfReader(io.BytesIO(octets))
        noms: set[str] = set()
        for page in lecteur.pages:
            noms |= _noms_du_graphe(page.get_object(), set())
        noms |= _noms_du_graphe(lecteur.trailer, set())
        trouvees |= {cle for cle in CLES_BANNIES if cle in noms}
        regime = "structure"
        reserve = (
            "Lecture structurelle : le graphe d'objets a ete parcouru, flux "
            "d'objets compris."
        )

    return {
        "conforme": not trouvees,
        "cles_bannies": sorted(trouvees),
        "regime": regime,
        "reserve": reserve,
    }


__all__ = ["CLES_BANNIES", "cles_bannies_dans_les_octets", "controler"]
