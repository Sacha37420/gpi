"""Le mouvement : une transition livree, et trois absences qui sont des resultats.

Ce lot est surtout fait de ce qu'il **ne** livre **pas**, et chaque absence a
ete mesuree plutot que decidee :

- **l'avance automatique** (`p:transition/@advTm`) : l'attribut n'apparait ni
  dans le code installe ni dans aucune des presentations disponibles, donc son
  **unite n'est sourcable nulle part ici**. Un facteur 1000 entre secondes et
  millisecondes ne leve aucune erreur et ne se voit qu'a la projection ;
- **les constructions de paragraphe** : aucune des sept presentations
  disponibles ne porte de `p:bldP`, donc rien n'est prelevable ;
- **les animations d'objet** : ecartees par arbitrage, parce que ce qui
  distingue « Zoom » de « Fondu » est *uniquement* l'apparence -- l'apercu ne
  peut pas en rendre compte honnetement.

Et `pecha_kucha` ne se livre pas non plus : il **est** l'avance automatique.
Livrer « un Pecha Kucha qui n'avance pas tout seul » serait la promesse creuse
que le §0 interdit.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from lxml import etree
from pptx import Presentation

from aiw.errors import DocumentError
from aiw.office import mouvement
from aiw.office.ns import qn
from aiw.office.schema import SLD_SEQUENCE
from aiw.office.verify import verify_file
from aiw.runtime import Runtime


@pytest.fixture
def deck(workspace: Path) -> Path:
    chemin = workspace / "mouvement.pptx"
    presentation = Presentation()
    for _ in range(3):
        presentation.slides.add_slide(presentation.slide_layouts[6])
    presentation.save(str(chemin))
    return chemin


@pytest.fixture
def pptx(runtime: Runtime):
    return runtime.powerpoint()


def _ecrire(pptx, deck: Path, params: dict):
    apercu = pptx.preview_edit(deck.name, "set_transition", params)
    return apercu, pptx.apply_edit(apercu)


# ------------------------------------------------- ce qui est livre


def test_le_catalogue_est_ferme_et_chaque_entree_a_sa_phrase() -> None:
    """Une entree sans phrase de rendu ne s'affiche pas, donc ne se valide pas."""
    assert len(mouvement.CATALOGUE_TRANSITIONS) == 5
    for cle, entree in mouvement.CATALOGUE_TRANSITIONS.items():
        assert entree.rendu, f"{cle} n'a pas de phrase de rendu"
        assert entree.libelle


def test_une_transition_est_posee_et_relue(pptx, deck: Path) -> None:
    apercu, resultat = _ecrire(
        pptx, deck, {"slide_index": 0, "transition": "fondu", "vitesse": "lente"}
    )
    assert resultat["result"]["transition"] == "fondu"
    relu = Presentation(str(deck))
    noeud = relu.slides[0].element.find(qn("p:transition"))
    assert noeud is not None
    assert noeud.get("spd") == "slow"
    assert noeud.find(qn("p:fade")) is not None


def test_l_attribut_fixe_distingue_deux_entrees_du_meme_element(
    pptx, deck: Path
) -> None:
    """`fondu` et `fondu_par_le_noir` sont un seul element et deux gestes."""
    _ecrire(pptx, deck, {"slide_index": 0, "transition": "fondu_par_le_noir"})
    relu = Presentation(str(deck))
    fade = relu.slides[0].element.find(qn("p:transition")).find(qn("p:fade"))
    assert fade.get("thruBlk") == "1"


def test_poser_une_transition_remplace_l_ancienne(pptx, deck: Path) -> None:
    """Sinon elles s'empileraient, et la derniere posee ne serait pas celle qui joue."""
    _ecrire(pptx, deck, {"slide_index": 0, "transition": "fondu"})
    apercu, _ = _ecrire(pptx, deck, {"slide_index": 0, "transition": "balayer"})
    assert "fade -> balayer" in apercu.body
    relu = Presentation(str(deck))
    racine = relu.slides[0].element
    assert len(racine.findall(qn("p:transition"))) == 1


def test_aucune_retire_la_transition(pptx, deck: Path) -> None:
    _ecrire(pptx, deck, {"slide_index": 0, "transition": "fondu"})
    apercu, resultat = _ecrire(pptx, deck, {"slide_index": 0, "transition": "aucune"})
    assert resultat["result"]["transition"] is None
    assert "-> aucune" in apercu.body
    relu = Presentation(str(deck))
    assert relu.slides[0].element.find(qn("p:transition")) is None


def test_une_transition_inconnue_est_refusee_en_listant(pptx, deck: Path) -> None:
    with pytest.raises(DocumentError) as refus:
        pptx.preview_edit(deck.name, "set_transition", {"slide_index": 0, "transition": "zoom"})
    assert "fondu" in refus.value.message


# ------------------------- l'ordre PresentationML, dont c'est le premier employeur


def test_la_transition_est_inseree_a_sa_place_dans_la_sequence(
    pptx, deck: Path
) -> None:
    """**Le lot 2 a construit `inserer_ordonne` pour ce cas-la ; c'est son premier usage.**

    `p:transition` vient apres `p:cSld` et `p:clrMapOvr`, avant `p:timing` et
    `p:extLst`. Un `append` naif produirait `... timing, transition` -- un ordre
    faux que python-pptx relit sans broncher et que PowerPoint repare en
    silence.
    """
    # On pose d'abord un `p:timing`, pour que l'append naif soit distinguable
    # de l'insertion ordonnee : sans lui, les deux donneraient le meme resultat.
    relu = Presentation(str(deck))
    racine = relu.slides[0].element
    racine.append(etree.SubElement(racine, qn("p:timing")))
    relu.save(str(deck))

    _ecrire(pptx, deck, {"slide_index": 0, "transition": "pousser"})

    final = Presentation(str(deck)).slides[0].element
    noms = [
        etree.QName(e).localname for e in final if isinstance(e.tag, str)
    ]
    # `SLD_SEQUENCE` porte les noms prefixes (`p:cSld`), pas la notation Clark :
    # c'est la forme d'ECMA-376, et `order_children` la resout lui-meme.
    attendus = [t.split(":")[-1] for t in SLD_SEQUENCE]
    rangs = [attendus.index(n) for n in noms if n in attendus]
    assert rangs == sorted(rangs), f"ordre PresentationML rompu : {noms}"
    assert noms.index("transition") < noms.index("timing")


def test_office_verify_ne_signale_aucune_erreur_apres_la_pose(
    pptx, deck: Path, runtime: Runtime
) -> None:
    """Garde n3 du lot : toute suite d'ecritures repasse par le verificateur."""
    for index in range(3):
        _ecrire(pptx, deck, {"slide_index": index, "transition": "fondu"})
    rapport = verify_file(deck)
    erreurs = [m for m in rapport.get("manquements", []) if m.get("gravite") == "erreur"]
    assert not erreurs, erreurs


def test_l_apercu_montre_la_decision_et_non_l_apparence(pptx, deck: Path) -> None:
    """Une transition ne se voit qu'a la projection ; ce qui se valide, c'est le choix."""
    apercu, _ = _ecrire(
        pptx, deck, {"slide_index": 1, "transition": "balayer", "vitesse": "rapide"}
    )
    libelles = dict(apercu.details)
    assert libelles["Effet"] == "balayer"
    assert "rapide" in libelles["Vitesse"]
    assert "advTm" in libelles["Avance"], (
        "l'apercu ne dit pas pourquoi l'avance automatique n'est pas proposee"
    )


# ------------------------------- les trois absences, gardees comme des resultats


def test_le_catalogue_de_constructions_reste_vide() -> None:
    """**Vide est le resultat, pas l'oubli.**

    Une entree ne s'ajoute qu'avec le fichier dont elle a ete extraite. Aucune
    des presentations disponibles ne porte de `p:bldP` : il n'y a rien a
    prelever, et fabriquer une entree reviendrait a inventer les `presetID`
    opaques que l'interdit n6 vise.
    """
    assert mouvement.CATALOGUE_CONSTRUCTIONS == {}


def test_toute_entree_de_construction_devra_porter_sa_provenance() -> None:
    """La garde qui ne garde rien aujourd'hui et gardera tout demain.

    Elle s'exerce sur la **forme** exigee : empreinte du fichier source,
    diapositive, phrase de rendu, et **zero relation** -- un effet n'emporte pas
    de media, sans quoi un son entrerait dans le livrable sans que la fenetre le
    nomme.
    """
    for cle, entree in mouvement.CATALOGUE_CONSTRUCTIONS.items():
        assert len(entree.source.empreinte_source) == 64, cle
        assert entree.source.fichier_source and "/" not in entree.source.fichier_source
        assert entree.rendu, cle
        assert entree.relations == (), f"{cle} emporte des relations"


def test_aucune_duree_en_millisecondes_n_est_ecrite(pptx, deck: Path) -> None:
    """**L'avance automatique n'est pas livrable**, et rien n'en ecrit.

    `advTm` n'apparait ni dans le code installe ni dans aucune presentation
    disponible : son unite n'est sourcable nulle part ici. Ce test verifie que
    la passerelle n'en pose aucun -- pas meme par defaut.
    """
    _ecrire(pptx, deck, {"slide_index": 0, "transition": "fondu"})
    brut = Path(deck).read_bytes()
    assert b"advTm" not in brut, "une duree d'avance automatique a ete ecrite"
    relu = Presentation(str(deck))
    noeud = relu.slides[0].element.find(qn("p:transition"))
    assert noeud.get("advTm") is None


def test_le_vocabulaire_ne_promet_pas_pecha_kucha() -> None:
    """`pecha_kucha` **est** l'avance automatique : sans elle, il ne se livre pas.

    Livrer un style nomme « pecha_kucha » qui n'avancerait pas seul serait
    exactement la promesse creuse que le §0 interdit -- le nom ferait la
    promesse que le comportement ne tient pas.
    """
    from aiw.office import styles_globaux

    noms = {n.lower() for n in dir(styles_globaux)}
    assert not any("pecha" in n for n in noms)
    assert not any("pecha" in n.lower() for n in dir(mouvement))
