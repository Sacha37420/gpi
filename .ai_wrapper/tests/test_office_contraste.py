"""Le rapport de contraste, et surtout **la borne du refus**.

Le test qui compte le plus ici est
`test_le_theme_office_par_defaut_n_est_pas_refuse` : sans la borne, la regle se
retournerait contre le depot et refuserait un deck issu de `pptx_create`.
"""

from __future__ import annotations

import pytest

from aiw.office.contraste import (
    CONTRASTE_AA,
    CONTRASTE_AA_GRAND_TEXTE,
    SEUIL_APPLIQUE,
    depuis_hexadecimal,
    evaluer,
    luminance_relative,
    rapport_de_contraste,
    seuil_pour,
)

# --------------------------------------------------- les valeurs de reference


@pytest.mark.parametrize(
    ("texte", "fond", "attendu"),
    [
        ("#000000", "#FFFFFF", 21.00),  # la borne haute du barème
        ("#FFFFFF", "#FFFFFF", 1.00),  # la borne basse
        ("#000091", "#FFFFFF", 14.91),  # bleu France sur blanc
        ("#161616", "#FFFFFF", 18.10),  # gris tres sombre sur blanc
        ("#666666", "#FFFFFF", 5.74),  # gris de mention sur blanc
        ("#E1000F", "#FFFFFF", 4.99),  # rouge Marianne : passe de justesse
        ("#FFFFFF", "#4F81BD", 4.03),  # blanc sur l'accent1 d'Office
    ],
)
def test_les_rapports_de_reference(texte: str, fond: str, attendu: float) -> None:
    """Valeurs calculees par la formule WCAG, a deux decimales."""
    rapport = rapport_de_contraste(texte, fond)
    assert rapport is not None
    assert round(rapport, 2) == attendu


def test_le_rapport_est_symetrique() -> None:
    """La plus claire va au numerateur : l'ordre des arguments ne change rien."""
    assert rapport_de_contraste("#000000", "#FFFFFF") == rapport_de_contraste(
        "#FFFFFF", "#000000"
    )


def test_la_luminance_du_noir_et_du_blanc() -> None:
    assert luminance_relative("#000000") == 0.0
    assert luminance_relative("#FFFFFF") == pytest.approx(1.0)


@pytest.mark.parametrize("forme", ["#000091", "000091", " #000091 "])
def test_les_formes_hexadecimales_acceptees(forme: str) -> None:
    assert depuis_hexadecimal(forme) == (0, 0, 145)


@pytest.mark.parametrize("mauvais", ["", "#12345", "bleu", "#GGGGGG", None])
def test_une_couleur_illisible_rend_none_et_non_du_noir(mauvais: object) -> None:
    """Un repli sur le noir rendrait un rapport faux **dans le sens rassurant**."""
    assert depuis_hexadecimal(mauvais) is None  # type: ignore[arg-type]
    assert luminance_relative(mauvais) is None  # type: ignore[arg-type]
    assert rapport_de_contraste(mauvais, "#FFFFFF") is None  # type: ignore[arg-type]


# --------------------------------------------------------------- les seuils


def test_le_seuil_de_la_norme_depend_de_la_taille() -> None:
    assert seuil_pour(12.0) == CONTRASTE_AA
    assert seuil_pour(18.0) == CONTRASTE_AA_GRAND_TEXTE
    assert seuil_pour(14.0, gras=True) == CONTRASTE_AA_GRAND_TEXTE
    assert seuil_pour(14.0, gras=False) == CONTRASTE_AA


def test_le_seuil_applique_est_plus_strict_que_la_norme() -> None:
    """Et ce n'est pas un chiffre sourcé : c'est une position, assumee comme telle.

    Presque tout le texte d'un diaporama depasse 18 points, donc la norme
    demanderait 3:1. Le depot retient 4,5:1 parce que la projection degrade le
    contraste. La reserve ne disparait pas parce que la decision va dans le sens
    de la prudence.
    """
    assert SEUIL_APPLIQUE == CONTRASTE_AA
    assert seuil_pour(24.0) < SEUIL_APPLIQUE


def test_aucun_arrondi_avant_comparaison() -> None:
    """WCAG le precise : 4,499 ne passe pas un seuil de 4,5.

    Arrondir d'abord ferait passer ce qui ne passe pas.
    """
    verdict = evaluer("#FFFFFF", "#FFFFFF", nous_ecrivons=True, seuil=1.0000001)
    assert verdict.etat == "insuffisant", "1,0 ne doit pas passer un seuil de 1,0000001"


# ---------------------------------------------- LA BORNE : qui ecrit la couleur


def test_ce_que_le_module_ecrit_est_refuse() -> None:
    verdict = evaluer("#FFFFFF", "#4F81BD", nous_ecrivons=True)
    assert verdict.etat == "insuffisant"
    assert verdict.refuse is True
    assert "Choisis une autre couleur" in verdict.message


def test_le_theme_office_par_defaut_n_est_pas_refuse() -> None:
    """**Le test qui garde la borne.**

    Blanc sur `accent1` du theme Office vaut 4,03:1, donc sous le seuil. Sans la
    borne, la passerelle refuserait un deck issu de son propre `pptx_create` --
    elle se refuserait elle-meme, et l'utilisateur ne pourrait rien produire sans
    modele.
    """
    verdict = evaluer("#FFFFFF", "#4F81BD", nous_ecrivons=False)
    assert verdict.etat == "insuffisant", "le constat doit rester juste"
    assert verdict.refuse is False, "ce que nous n'avons pas choisi ne se refuse pas"
    assert "Constat" in verdict.message
    assert "rapportees, pas refusees" in verdict.message


def test_le_constat_dit_ou_corriger() -> None:
    """Un constat qui ne dit pas quoi faire est un reproche."""
    verdict = evaluer("#FFFFFF", "#4F81BD", nous_ecrivons=False)
    assert "modele capture" in verdict.message


def test_un_contraste_conforme_ne_refuse_rien() -> None:
    for ecrit in (True, False):
        verdict = evaluer("#000000", "#FFFFFF", nous_ecrivons=ecrit)
        assert verdict.etat == "conforme"
        assert verdict.refuse is False


def test_une_couleur_non_resolvable_ne_refuse_jamais() -> None:
    """« Non calculable » n'est pas « insuffisant ».

    Une couleur de theme avec nuance, un degrade, un fond en image : la
    passerelle ne sait pas ce qu'Office en tire. Refuser sur une valeur qu'on
    n'a pas su lire serait refuser au hasard.
    """
    verdict = evaluer("theme:accent1", "#FFFFFF", nous_ecrivons=True)
    assert verdict.etat == "non_calculable"
    assert verdict.refuse is False
    assert verdict.rapport is None
    assert "rassurant et faux" in verdict.message


def test_le_verdict_se_serialise_sans_perdre_le_refus() -> None:
    rendu = evaluer("#FFFFFF", "#4F81BD", nous_ecrivons=True).to_dict()
    assert rendu["refuse"] is True
    assert rendu["rapport"] == 4.03
    assert rendu["seuil"] == SEUIL_APPLIQUE


def test_nous_ecrivons_n_a_pas_de_valeur_par_defaut() -> None:
    """Un defaut laisserait glisser la borne, et la regle se retournerait.

    L'appelant doit dire s'il pose ces couleurs ou s'il les constate.
    """
    import inspect

    signature = inspect.signature(evaluer)
    parametre = signature.parameters["nous_ecrivons"]
    assert parametre.default is inspect.Parameter.empty
    assert parametre.kind is inspect.Parameter.KEYWORD_ONLY
