"""Le decoupage de la passerelle, et les cinq garanties qui le rendent acceptable.

Ce module porte exactement le defaut que le lot existe pour empecher : un repere
d'avancement reste sur « 4 / 12 » apres l'ajout de six diapositives est **visible
par la salle entiere et ne leve aucune erreur**. Les tests d'ici ne verifient
donc pas que le repere s'ecrit -- ils verifient qu'il **ne peut pas mentir en
silence**.

Les cinq garde-fous, un bloc chacun :

1. le decoupage ne s'appelle jamais « section », et le dit ;
2. les vraies sections `p14` sont lues et rapportees comme un autre decoupage ;
3. le perime est detecte a la lecture ;
4. la regeneration est totale, jamais une retouche ;
5. la reserve sur l'aller-retour PowerPoint voyage dans la reponse.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pptx import Presentation

from aiw.errors import DocumentError
from aiw.office import chapitres
from aiw.runtime import Runtime


@pytest.fixture
def deck(workspace: Path) -> Path:
    """Six diapositives : une couverture, puis de quoi faire deux chapitres."""
    chemin = workspace / "deck.pptx"
    presentation = Presentation()
    for _ in range(6):
        presentation.slides.add_slide(presentation.slide_layouts[6])
    presentation.save(str(chemin))
    return chemin


@pytest.fixture
def pptx(runtime: Runtime):
    return runtime.powerpoint()


def _ecrire(pptx, deck: Path, operation: str, params: dict):
    apercu = pptx.preview_edit(deck.name, operation, params)
    return pptx.apply_edit(apercu)


def _decoupe(pptx, deck: Path):
    """Deux chapitres : diapositives 1-2 et 3-5, la 0 restant hors chapitre."""
    _ecrire(pptx, deck, "open_chapter", {"slide_index": 1, "titre_du_chapitre": "Contexte"})
    _ecrire(pptx, deck, "open_chapter", {"slide_index": 3, "titre_du_chapitre": "Methode"})
    return _ecrire(pptx, deck, "regenerate_markers", {})


# ------------------------------------ 1. ce n'est pas une section PowerPoint


def test_le_vocabulaire_ne_dit_jamais_section() -> None:
    """Un agent qui lirait `section` croirait parler de la notion PowerPoint."""
    for nom in dir(chapitres):
        if nom.startswith("_"):
            continue
        assert "section" not in nom.lower() or nom in {"AVERTISSEMENT_NATURE"}, (
            f"{nom} emploie le mot « section » : un agent croira parler du volet "
            "Sections de PowerPoint."
        )
    assert "n'apparait pas dans le volet Sections" in chapitres.AVERTISSEMENT_NATURE


def test_la_lecture_porte_la_phrase_en_clair(pptx, deck: Path) -> None:
    """La nature du decoupage se dit **dans la reponse**, pas en docstring."""
    rendu = pptx.chapitres(deck.name)
    assert "n'apparait pas dans le volet Sections" in rendu["nature"]


# ------------------------------------------ 2. la coexistence se constate


def test_les_vraies_sections_sont_lues_et_dites_independantes(pptx, deck: Path) -> None:
    """Les ignorer laisserait croire qu'il n'y en a pas.

    Le deck d'essai n'en porte pas -- python-pptx n'en ecrit jamais --, mais la
    reponse doit **toujours** comporter le renseignement, y compris quand il est
    negatif : c'est son absence qui ferait conclure a tort.
    """
    rendu = pptx.chapitres(deck.name)
    assert "sections_powerpoint" in rendu
    assert rendu["sections_powerpoint"]["presentes"] is False
    assert "Aucune section PowerPoint" in rendu["sections_powerpoint"]["note"]


# --------------------------------------------- 3. le perime est detecte


def test_un_repere_devient_perime_quand_une_diapositive_est_inseree(
    pptx, deck: Path
) -> None:
    """**Le coeur du lot.** L'insertion ne touche aucun titre, et pourtant ment.

    Ajouter une diapositive a la fin ne change aucun libelle du fil d'Ariane :
    un controle qui comparerait les textes conclurait « a jour ». C'est pour
    cela que l'empreinte porte **aussi** le nombre total de diapositives.
    """
    _decoupe(pptx, deck)
    avant = pptx.chapitres(deck.name)
    assert avant["perime"] is False, avant
    assert avant["reperes_a_jour"], "aucun repere pose : le test ne mesure rien"

    _ecrire(pptx, deck, "add_slide", {"layout": 6, "title": "", "body": ""})

    apres = pptx.chapitres(deck.name)
    assert apres["perime"] is True, "l'insertion n'a pas rendu les reperes perimes"
    assert apres["reperes_perimes"], "aucune diapositive signalee comme perimee"
    assert "regenere" in apres["a_faire"]


def test_un_repere_devient_perime_quand_un_titre_de_chapitre_change(
    pptx, deck: Path
) -> None:
    """Le second chemin vers le perime : le contenu du fil, non son compte."""
    _decoupe(pptx, deck)
    assert pptx.chapitres(deck.name)["perime"] is False
    _ecrire(pptx, deck, "open_chapter", {"slide_index": 3, "titre_du_chapitre": "Demarche"})
    assert pptx.chapitres(deck.name)["perime"] is True


def test_la_lecture_ne_repare_pas_ce_qu_elle_signale(pptx, deck: Path) -> None:
    """Reparer serait une ecriture, et une ecriture se valide.

    La lecture dit « perime » et dit quoi faire ; elle ne touche pas au fichier.
    """
    _decoupe(pptx, deck)
    _ecrire(pptx, deck, "add_slide", {"layout": 6, "title": "", "body": ""})
    temoin = deck.read_bytes()
    assert pptx.chapitres(deck.name)["perime"] is True
    assert deck.read_bytes() == temoin, "la lecture a modifie le fichier"


# ------------------------------------- 4. la regeneration est totale


def test_la_regeneration_retire_les_anciens_reperes_avant_de_poser(
    pptx, deck: Path
) -> None:
    """Jamais une retouche : sinon les fils s'empileraient a chaque passage."""
    premier = _decoupe(pptx, deck)
    poses = premier["result"]["poses"]
    assert poses > 0

    second = _ecrire(pptx, deck, "regenerate_markers", {})
    assert second["result"]["retires"] == poses, (
        "la seconde regeneration n'a pas retire tous les reperes de la premiere : "
        "ils s'empilent"
    )
    assert second["result"]["poses"] == poses

    # Et le fichier ne porte bien qu'un fil par diapositive concernee.
    relu = Presentation(str(deck))
    for diapositive in relu.slides:
        fils = [
            f for f in diapositive.shapes if chapitres.empreinte_de_fil(str(f.name))
        ]
        assert len(fils) <= 1, f"{len(fils)} fils sur une meme diapositive"


def test_la_regeneration_remet_tout_a_jour_apres_une_insertion(
    pptx, deck: Path
) -> None:
    """La boucle complete : poser, perimer, regenerer, redevenir juste."""
    _decoupe(pptx, deck)
    _ecrire(pptx, deck, "add_slide", {"layout": 6, "title": "", "body": ""})
    assert pptx.chapitres(deck.name)["perime"] is True
    _ecrire(pptx, deck, "regenerate_markers", {})
    apres = pptx.chapitres(deck.name)
    assert apres["perime"] is False
    assert not apres["reperes_perimes"]


def test_une_regeneration_sans_chapitre_est_refusee(pptx, deck: Path) -> None:
    """Un fil d'Ariane sans chapitre serait un cadre vide sur chaque diapositive."""
    with pytest.raises(DocumentError) as refus:
        _ecrire(pptx, deck, "regenerate_markers", {})
    assert "Aucun chapitre" in refus.value.message


def test_la_couverture_reste_sans_fil(pptx, deck: Path) -> None:
    """Hors chapitre, on ne pose rien -- et surtout pas « 0 / n ».

    Il n'existe aucun champ « nombre total de diapositives » en OOXML : un
    compteur aurait un total fige, donc faux des la premiere insertion.
    """
    resultat = _decoupe(pptx, deck)
    assert resultat["result"]["hors_chapitre"] == 1
    relu = Presentation(str(deck))
    fils = [f for f in relu.slides[0].shapes if chapitres.empreinte_de_fil(str(f.name))]
    assert not fils, "la couverture porte un fil d'Ariane"


def test_le_decoupage_survit_a_une_insertion_sans_etre_refait(
    pptx, deck: Path
) -> None:
    """**Ce qui rend le decoupage juste par construction.**

    La marque vit sur la diapositive, pas dans une table d'index. Inserer une
    diapositive **avant** une ouverture de chapitre decalerait une table ; ici,
    le chapitre suit sa diapositive sans qu'on refasse quoi que ce soit.
    """
    _decoupe(pptx, deck)
    avant = [c["titre"] for c in pptx.chapitres(deck.name)["chapitres"]]
    _ecrire(pptx, deck, "add_slide", {"layout": 6, "title": "", "body": ""})
    _ecrire(pptx, deck, "move_slide", {"slide_index": 6, "vers": 0})
    apres = pptx.chapitres(deck.name)
    assert [c["titre"] for c in apres["chapitres"]] == avant, (
        "le decoupage a change alors que seules des diapositives ont bouge"
    )
    # Les ouvertures ont suivi leurs diapositives : elles sont decalees de 1.
    assert [c["ouvre_a"] for c in apres["chapitres"]] == [2, 4]


# ----------------------------------------- 5. la reserve voyage


def test_la_reserve_sur_l_aller_retour_powerpoint_est_dans_la_reponse(
    pptx, deck: Path
) -> None:
    """Elle ne peut pas rester en docstring.

    Quelqu'un qui batit un deck de soixante diapositives sur ce decoupage doit
    savoir qu'il repose sur une hypothese non eprouvee ici : la survie des noms
    de forme a un aller-retour **PowerPoint**, qui ne se teste pas sans
    PowerPoint.
    """
    rendu = pptx.chapitres(deck.name)
    assert "PowerPoint" in rendu["reserve"]
    assert "ne l'est pas" in rendu["reserve"]


def test_la_reserve_accompagne_aussi_l_ecriture(pptx, deck: Path) -> None:
    """L'apercu de la regeneration la porte : c'est la que l'utilisateur decide."""
    _ecrire(pptx, deck, "open_chapter", {"slide_index": 1, "titre_du_chapitre": "Contexte"})
    apercu = pptx.preview_edit(deck.name, "regenerate_markers", {})
    libelles = json.dumps(apercu.details, ensure_ascii=False)
    assert "volet Sections" in libelles
    assert "PowerPoint" in libelles
