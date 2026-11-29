"""Le budget rendu **avant** l'ecriture, par la description des mises en page.

C'est l'exigence du §5.3 : *la limite se dit avant l'ecriture, pas apres le
refus*. Un agent qui connait le budget ecrit la bonne longueur du premier coup,
au lieu d'ecrire, d'etre refuse, et de raccourcir au juge.

Aucun test d'ici ne lit les polices du systeme : le mesureur est construit sans
police, ce qui exerce en prime le repli `estime` et son incertitude annoncee.
"""

from __future__ import annotations

from pptx import Presentation

from aiw.office.slides import describe_layouts, describe_placeholder
from aiw.typo.budget import Mesureur


def test_sans_mesureur_aucun_budget_n_est_rendu() -> None:
    """Le budget est optionnel : la description reste utilisable sans lui."""
    presentation = Presentation()
    espace = next(iter(presentation.slide_layouts[1].placeholders))
    assert "budget" not in describe_placeholder(espace)


def test_avec_un_mesureur_chaque_emplacement_porte_son_budget() -> None:
    presentation = Presentation()
    masques = describe_layouts(presentation, mesureur=Mesureur("Absente"))

    textuels = [
        espace
        for masque in masques
        for mise_en_page in masque["mises_en_page"]
        for espace in mise_en_page["espaces_reserves"]
        if espace["accepte_du_texte"]
    ]
    assert textuels, "le modele de reference porte bien des emplacements textuels"
    for espace in textuels:
        assert "budget" in espace, f"idx {espace['idx']} sans budget"


def test_le_budget_annonce_son_regime_et_son_incertitude() -> None:
    """Sans police installee, le regime tombe en `estime` -- et le **dit**."""
    presentation = Presentation()
    masques = describe_layouts(presentation, mesureur=Mesureur("PoliceAbsente"))
    budget = next(
        espace["budget"]
        for masque in masques
        for mise_en_page in masque["mises_en_page"]
        for espace in mise_en_page["espaces_reserves"]
        if espace.get("budget", {}).get("lignes_tenables")
    )
    assert budget["regime"] == "estime"
    assert budget["incertitude_relative_pct"] == 40.37
    assert budget["lignes_tenables"] > 0
    assert budget["signes_par_ligne"] > 0
    assert budget["chaine_de_reference"]


def test_le_budget_porte_les_niveaux_de_puce_du_masque() -> None:
    """Et il les **calcule** plutot que de les deduire a la baisse.

    Le budget d'une puce de niveau 3 est plus grand, pas plus petit : sa largeur
    utile baisse d'environ 10 %, mais son corps baisse de 25 %.
    """
    presentation = Presentation()
    masques = describe_layouts(presentation, mesureur=Mesureur("Absente"))
    budget = next(
        espace["budget"]
        for masque in masques
        for mise_en_page in masque["mises_en_page"]
        for espace in mise_en_page["espaces_reserves"]
        if espace.get("budget", {}).get("par_niveau")
    )
    niveaux = budget["par_niveau"]
    assert len(niveaux) >= 3
    assert niveaux[0]["corps_points"] > niveaux[2]["corps_points"]
    assert all(n["origine_des_valeurs"] == "masque" for n in niveaux)


def test_un_emplacement_non_textuel_n_a_pas_de_budget() -> None:
    """Un espace reserve a l'image n'a pas de budget de texte, et c'est juste."""
    presentation = Presentation()
    masques = describe_layouts(presentation, mesureur=Mesureur("Absente"))
    non_textuels = [
        espace
        for masque in masques
        for mise_en_page in masque["mises_en_page"]
        for espace in mise_en_page["espaces_reserves"]
        if not espace["accepte_du_texte"]
    ]
    assert all("budget" not in espace for espace in non_textuels)


def test_le_budget_declare_l_origine_de_ses_marges() -> None:
    """Le « DEFAUT CODE » reste visible jusque dans la reponse rendue.

    Si les marges n'ont pas ete lues dans le fichier, l'hypothese est ecrite --
    l'agent sait alors que 0,10 pouce est un defaut et non une lecture.
    """
    presentation = Presentation()
    masques = describe_layouts(presentation, mesureur=Mesureur("Absente"))
    budget = next(
        espace["budget"]
        for masque in masques
        for mise_en_page in masque["mises_en_page"]
        for espace in mise_en_page["espaces_reserves"]
        if espace.get("budget", {}).get("boite_utile")
    )
    origine = budget["boite_utile"]["marges_origine"]
    assert origine in ("lues", "defaut_declare")
    if origine == "defaut_declare":
        assert any("Marges internes non lues" in h for h in budget["hypotheses"])


def test_le_mesureur_n_est_construit_qu_une_fois() -> None:
    """Garde-fou de cout : l'index des polices prend plusieurs secondes.

    Le construire par emplacement rendrait la description inutilisable sur une
    presentation ordinaire, qui compte une cinquantaine d'emplacements.
    """
    import inspect

    from aiw.office import slides

    signature = inspect.signature(slides.describe_layouts)
    assert "mesureur" in signature.parameters
    source = inspect.getsource(slides.describe_layouts)
    assert "Catalogue(" not in source, (
        "describe_layouts ne doit pas batir l'index des polices lui-meme : "
        "l'appelant le construit une fois et le passe"
    )
