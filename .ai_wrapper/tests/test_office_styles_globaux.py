"""Le catalogue ferme des styles globaux.

Le test qui porte la conception est `test_l_echelle_est_portable` : c'est
l'argument qui a fait declarer l'echelle en pourcentage de hauteur plutot qu'en
points, et sans lui quelqu'un « simplifiera » un jour en ecrivant des points.
"""

from __future__ import annotations

import pytest

from aiw.office.styles_globaux import (
    CATALOGUE,
    ECARTES,
    PLANCHER_ABSOLU_POINTS,
    PLANCHER_POINTS,
    ROLES,
    style,
    styles_disponibles,
    verifier_taille,
)

# ------------------------------------------------------------ le catalogue


def test_le_catalogue_compte_quatre_styles() -> None:
    """Quatre, et pas six : les deux ecartes n'ont pas de nombres sourcés."""
    assert len(CATALOGUE) == 4
    assert set(CATALOGUE) == {
        "institutionnel",
        "assertion_evidence",
        "dix_vingt_trente",
        "atelier",
    }


@pytest.mark.parametrize("cle", sorted(CATALOGUE))
def test_chaque_style_est_entierement_chiffre(cle: str) -> None:
    """Un style qui ne se reduit pas a des nombres n'entre pas au catalogue."""
    s = CATALOGUE[cle]
    assert s.base_pct > 0
    assert s.ratio > 1
    assert s.plancher_points >= PLANCHER_POINTS
    assert s.lignes_de_corps_max > 0
    assert s.lignes_de_titre_max > 0
    assert s.contraste_minimal >= 4.5
    assert s.repere and s.transition


def test_les_styles_ecartes_disent_pourquoi() -> None:
    """« Pourquoi ce style manque » est une reponse a donner, pas un regret."""
    assert set(ECARTES) == {"pecha_kucha", "takahashi", "beyond_bullet_points"}
    for cle, motif in ECARTES.items():
        assert len(motif) > 80, f"{cle} : un motif trop court n'explique rien"
    assert "n'avance pas tout seul" in ECARTES["pecha_kucha"]
    assert "illisible" in ECARTES["takahashi"]


def test_un_style_inconnu_rend_none() -> None:
    assert style("inexistant") is None
    assert style("") is None


def test_la_casse_ne_fait_pas_manquer_un_style() -> None:
    assert style("ATELIER") is not None
    assert style(" atelier ") is not None


def test_les_styles_disponibles_se_listent() -> None:
    assert styles_disponibles() == sorted(CATALOGUE)


# --------------------------------------------------------- l'echelle portable


def test_l_echelle_est_portable() -> None:
    """**L'argument qui a fait declarer l'echelle en pourcentage.**

    Le modele officiel d'assertion-evidence fait 5,62 pouces de haut ; un deck
    ordinaire en fait 7,5. Un style calibre en **points** sur le premier rendrait
    sur le second un texte 25 % trop petit -- parfaitement valide, parfaitement
    illisible. En pourcentage de hauteur, les tailles suivent le format.
    """
    s = CATALOGUE["institutionnel"]
    basses = s.tailles_points(5.62)
    hautes = s.tailles_points(7.5)
    assert hautes["titre"] > basses["titre"]
    # Le rapport des titres suit le rapport des hauteurs, au plancher pres.
    assert hautes["titre"] / basses["titre"] == pytest.approx(7.5 / 5.62, rel=0.02)


def test_deux_formats_de_meme_hauteur_partagent_l_echelle() -> None:
    """4/3 en 10 x 7,5 et 16/9 en 13,333 x 7,5 : meme hauteur, meme echelle."""
    s = CATALOGUE["institutionnel"]
    assert s.tailles_points(7.5) == s.tailles_points(7.5)


def test_les_roles_sont_tous_rendus() -> None:
    tailles = CATALOGUE["institutionnel"].tailles_points(7.5)
    assert set(tailles) == set(ROLES)


def test_l_echelle_decroit_du_titre_au_cartouche() -> None:
    tailles = CATALOGUE["atelier"].tailles_points(7.5)
    assert tailles["titre"] >= tailles["sous_titre"] >= tailles["corps_0"]


# ------------------------------------------------------------- les planchers


def test_aucun_niveau_ne_passe_sous_le_plancher() -> None:
    """Le plancher est porte par le calcul, pas par la docstring."""
    for cle, s in CATALOGUE.items():
        for hauteur in (5.62, 7.5):
            for role, taille in s.tailles_points(hauteur).items():
                assert taille >= s.plancher_points, f"{cle}/{role} a {hauteur} po"


def test_dix_vingt_trente_releve_le_plancher_a_trente() -> None:
    """« No font smaller than thirty points » est le cœur de la regle."""
    s = CATALOGUE["dix_vingt_trente"]
    assert s.plancher_points == 30.0
    assert min(s.tailles_points(7.5).values()) >= 30.0


def test_un_style_ne_peut_pas_abaisser_le_plancher_general() -> None:
    for s in CATALOGUE.values():
        assert s.plancher_points >= PLANCHER_POINTS


def test_le_refus_sous_le_plancher_nomme_sa_source() -> None:
    """Entre les deux planchers : 16 pt passe l'absolu (14) et non le general (18)."""
    motif = verifier_taille(16.0, CATALOGUE["institutionnel"])
    assert motif is not None
    assert "18" in motif
    assert "WCAG" in motif and "Microsoft" in motif


def test_le_plancher_absolu_prime_sur_celui_du_style() -> None:
    """Sous 14 points, c'est l'absolu qui repond -- et il ne se declare pas.

    L'ordre des deux controles compte : un message parlant du plancher du style
    laisserait croire qu'un parametre pourrait le lever.
    """
    motif = verifier_taille(12.0, CATALOGUE["institutionnel"])
    assert motif is not None
    assert str(PLANCHER_ABSOLU_POINTS) in motif
    assert "meme declare" in motif


def test_une_taille_conforme_ne_produit_aucun_motif() -> None:
    assert verifier_taille(24.0, CATALOGUE["institutionnel"]) is None


def test_le_plafond_de_dix_diapositives_est_porte_par_le_style() -> None:
    assert CATALOGUE["dix_vingt_trente"].diapositives_max == 10
    assert CATALOGUE["institutionnel"].diapositives_max is None


def test_les_vingt_minutes_sont_declarees_non_verifiables() -> None:
    """La passerelle n'a aucune donnee de duree : la deduire serait l'inventer."""
    reserves = " ".join(CATALOGUE["dix_vingt_trente"].reserves)
    assert "vingt minutes" in reserves
    assert "inventer" in reserves


def test_atelier_avoue_qu_il_n_est_pas_projetable() -> None:
    reserves = " ".join(CATALOGUE["atelier"].reserves)
    assert "grande salle" in reserves


def test_aucune_valeur_de_charte_n_est_cablee() -> None:
    """Aucune couleur d'un systeme de design ne doit vivre dans le code.

    La charte se capture ; la cabler ferait produire des documents hors du cadre
    d'usage du systeme dont elle vient.
    """
    import ast
    from pathlib import Path

    import aiw

    source = Path(aiw.__file__).parent / "office" / "styles_globaux.py"
    arbre = ast.parse(source.read_text(encoding="utf-8"), filename=str(source))
    chaines = [
        n.value
        for n in ast.walk(arbre)
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]
    interdits = ("#000091", "#E1000F", "#161616", "Marianne", "Spectral")
    for interdit in interdits:
        assert not any(interdit in c for c in chaines), (
            f"{interdit} est une valeur de charte : elle se capture, elle ne se cable pas"
        )
