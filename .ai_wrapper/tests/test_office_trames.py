"""Le catalogue de trames, et surtout **ce qu'il refuse de promettre**.

Une trame est une intention de contenu -- « deux colonnes comparees » -- qu'on
cherche a poser sur les mises en page qu'un fichier offre reellement.
L'appariement est donc la seule operation qui compte, et sa valeur tient
entierement a ce qu'il refuse : un catalogue qui declarerait tout compatible
rendrait exactement le service d'un catalogue absent.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from pptx import Presentation

from aiw.office import trames
from aiw.runtime import Runtime


def _mep(nom: str, *, titre: bool, corps: list[int], index_global: int | None = 0) -> dict:
    return {
        "nom": nom,
        "index_global": index_global,
        "titre_disponible": titre,
        "corps_disponibles": corps,
    }


def test_le_catalogue_est_ferme_et_chaque_trame_declare_ses_besoins() -> None:
    assert len(trames.CATALOGUE) == 8
    for nom, trame in trames.CATALOGUE.items():
        assert trame.nom == nom
        assert trame.intention, f"{nom} n'explique pas son intention"
        assert all(besoin in trames.ROLES for besoin in trame.besoins)


def test_une_comparaison_exige_deux_corps_et_les_compte() -> None:
    """Le critere est la capacite, pas le nom de la mise en page.

    Une mise en page **nommee** « Comparaison » qui n'offre qu'un corps ne peut
    pas porter la trame : une charte maison traduit et renomme, le compte d'`idx`
    ne ment pas.
    """
    comparaison = trames.CATALOGUE["comparaison"]
    trompeuse = _mep("Comparaison", titre=True, corps=[1])
    vraie = _mep("Disposition 4", titre=True, corps=[1, 2])

    assert not trames.apparier(comparaison, [trompeuse]).possible
    appariee = trames.apparier(comparaison, [vraie])
    assert appariee.possible
    assert appariee.compatibles[0]["corps_a_employer"] == [1, 2]


def test_une_mise_en_page_sans_index_global_n_est_jamais_proposee() -> None:
    """Elle appartient a un second masque : `ajouter_diapositive` ne l'atteint pas.

    La proposer rendrait un numero que l'outil refuserait ensuite -- une
    compatibilite qui ne se traduit par aucun appel possible.
    """
    contenu = trames.CATALOGUE["contenu"]
    seconde_maitresse = _mep("Parfaite", titre=True, corps=[1], index_global=None)
    assert not trames.apparier(contenu, [seconde_maitresse]).possible


def test_un_refus_dit_ce_qui_manque_et_avertit_du_faux_negatif() -> None:
    """**La limite s'enonce dans le refus lui-meme**, pas seulement en docstring.

    Un modele maison dont les espaces reserves ont ete renommes ou clones a la
    main peut ne rien rendre ici alors qu'il convient a l'oeil. Relacher le
    critere produirait des faux positifs silencieux, bien pires : on le dit,
    on ne le contourne pas.
    """
    comparaison = trames.CATALOGUE["comparaison"]
    refus = trames.apparier(comparaison, [_mep("Titre seul", titre=True, corps=[])])
    assert not refus.possible
    assert "0 corps disponible(s) pour 2 demande(s)" in refus.motif
    assert "renomme" in refus.motif or "clone" in refus.motif


def test_le_sous_titre_compte_comme_un_corps() -> None:
    """Fait de la donnee, contre-intuitif, et qui dicte la forme du catalogue.

    `slides.BODY_TYPES` vaut `("BODY", "OBJECT", "SUBTITLE")` : un sous-titre
    **est** un corps dans `corps_disponibles`. La trame `ouverture` reclame donc
    un titre et un corps, et non un role `sous_titre` qu'il faudrait aller
    chercher par un second chemin.
    """
    from aiw.office.slides import BODY_TYPES

    assert "SUBTITLE" in BODY_TYPES
    ouverture = trames.CATALOGUE["ouverture"]
    assert ouverture.besoins == ["titre", "corps"]


@pytest.fixture
def deck(workspace: Path) -> Path:
    chemin = workspace / "trames.pptx"
    presentation = Presentation()
    presentation.slides.add_slide(presentation.slide_layouts[1])
    presentation.save(str(chemin))
    return chemin


def test_l_appariement_s_exerce_sur_un_fichier_reel(runtime: Runtime, deck: Path) -> None:
    """Et le rendu porte sa propre reserve, pour qui lit la reponse sans le code."""
    rendu = runtime.powerpoint().trames(deck.name)
    assert rendu["mises_en_page_examinees"] > 0
    assert len(rendu["trames"]) == len(trames.CATALOGUE)
    assert rendu["compatibles"] > 0, (
        "aucune trame compatible avec le modele par defaut de python-pptx : "
        "le critere est probablement casse"
    )
    # La limite est dans la reponse, pas seulement dans la docstring.
    assert "renomme" in rendu["note"]
    for entree in rendu["trames"]:
        if entree["compatible"]:
            assert entree["mises_en_page_possibles"], f"{entree['trame']} sans mise en page"


def test_la_verification_ne_vaut_que_contre_ce_que_python_pptx_rapporte(
    runtime: Runtime, deck: Path
) -> None:
    """**La limite que le lot doit enoncer plutot que masquer.**

    Le modele eprouve ici est fabrique par python-pptx : ses espaces reserves
    portent des types canoniques. Un `.potx` d'entreprise n'a pas cette
    regularite. Ce test ne prouve donc pas que l'appariement marche sur les
    modeles de la maison -- il prouve qu'il marche sur celui-la, et le rendu le
    dit a qui le lit.

    C'est le meme registre que « ce metafichier n'est pas mesurable » : la
    passerelle enonce ce qu'elle ne sait pas, au lieu de rendre un resultat
    rassurant.
    """
    rendu = runtime.powerpoint().trames(deck.name)
    assert "a l'oeil" in rendu["note"], (
        "le rendu ne previent pas du faux negatif possible sur un modele maison"
    )
