"""Le catalogue de gabarits et la geometrie de page tiennent-ils leurs promesses ?

Le test central est celui des refus : **un gabarit sans refus est une
suggestion**, et une suggestion ne garantit rien.
"""

from __future__ import annotations

import pytest

from aiw.pdfdoc.gabarits import GABARITS, identifiants_admis, par_identifiant, refus_de
from aiw.pdfdoc.mise_en_page import (
    FORMATS,
    Format,
    Marges,
    format_par_identifiant,
    mm_en_points,
    points_en_mm,
    zone_imprimable,
)


def test_chaque_gabarit_porte_des_refus() -> None:
    """Le test central. Un gabarit sans refus ne garantit rien."""
    muets = [g.identifiant for g in GABARITS if len(g.refus) < 3]
    assert not muets, f"gabarits sans refus suffisants : {muets}"


def test_chaque_refus_porte_son_motif() -> None:
    """Un refus dont on ignore la raison se rouvre trois mois plus tard."""
    muets = [
        f"{g.identifiant}.{r.identifiant}"
        for g in GABARITS
        for r in g.refus
        if len(r.motif) < 40
    ]
    assert not muets, f"refus sans motif suffisant : {muets}"


def test_chaque_gabarit_porte_sa_couche_de_repli() -> None:
    """Le document doit rester lisible quand l'interactivite ne fonctionne pas.

    C'est une contrainte **geometrique**, pas une intention : elle decide de la
    taille des cadres et de la place des intitules.
    """
    for gabarit in GABARITS:
        assert len(gabarit.couche_de_repli) > 80, (
            f"{gabarit.identifiant} : couche de repli absente ou trop vague"
        )


def test_le_catalogue_est_ferme_et_le_questionnaire_en_est_absent() -> None:
    """Trois entrees. Le questionnaire est ecarte, et c'est une decision.

    Il ne differe d'une fiche que par la tabulation des reponses entre
    repondants -- ce que l'interdit de soumission ferme. L'annoncer serait
    promettre un usage que le module ne peut pas servir.
    """
    assert identifiants_admis() == [
        "rapport_navigable",
        "fiche_de_releve",
        "formulaire_administratif",
    ]
    assert par_identifiant("questionnaire") is None


def test_le_formulaire_refuse_l_identite_visuelle_de_l_etat() -> None:
    """Le seul refus juridique du lot, et il doit rester explicite."""
    refus = {r["identifiant"] for r in refus_de("formulaire_administratif")}
    assert "identite_visuelle_de_l_etat" in refus
    assert "mentions_absentes" in refus


def test_la_fiche_exige_l_intitule_dessine_en_plus_du_TU() -> None:
    """Deux obligations, pas une -- et c'est l'amendement adopte du lot.

    Le /TU sert au lecteur d'ecran ; l'intitule dessine sert a celui qui imprime
    la fiche et la remplit au stylo.
    """
    enonces = " ".join(r["enonce"] for r in refus_de("fiche_de_releve"))
    assert "dessine en contenu de page" in enonces


def test_un_gabarit_inconnu_ne_rend_pas_de_refus_plutot_que_de_lever() -> None:
    """L'appelant recopie les refus dans sa reponse : un nom inconnu ne doit pas casser."""
    assert refus_de("gabarit_qui_n_existe_pas") == []


# ---------------------------------------------------------------- geometrie


def test_les_conversions_sont_reciproques() -> None:
    assert points_en_mm(mm_en_points(210.0)) == pytest.approx(210.0)


def test_a4_a_une_seule_valeur_et_elle_est_en_points() -> None:
    """Une grandeur, une source. A4 s'ecrit en mm dans la norme, en pouces dans
    la documentation d'un moteur, en points dans le fichier -- et les trois ne
    tombent pas au meme endroit. Un cadre calcule sur l'une et dessine selon
    l'autre derive de 0,2 mm, ce qui ne se voit pas et se cumule.
    """
    a4 = format_par_identifiant("A4")
    assert a4 is not None
    assert a4.largeur_pt == pytest.approx(595.2756, abs=1e-3)
    assert a4.hauteur_pt == pytest.approx(841.8898, abs=1e-3)


def test_chaque_format_dit_d_ou_viennent_ses_dimensions() -> None:
    """Y compris quand la reponse est « la norme n'a pas ete lue a la source »."""
    for f in FORMATS:
        assert f.origine, f"{f.identifiant} sans origine declaree"


def test_le_format_est_insensible_a_la_casse_mais_le_catalogue_reste_ferme() -> None:
    assert format_par_identifiant("a4") is not None
    assert format_par_identifiant("A3") is None, "A3 n'est pas au catalogue : il n'existe pas"


def test_une_origine_de_marges_inconnue_est_refusee_a_la_construction() -> None:
    """Le champ qui rend le « defaut code » impossible a commettre en silence.

    Rendre un nombre par defaut est permis ; le faire passer pour une lecture ne
    l'est pas.
    """
    with pytest.raises(ValueError) as refus:
        Marges(10, 10, 10, 10, origine="lues")
    assert "defaut_declare" in str(refus.value)


def test_la_zone_imprimable_se_calcule_et_refuse_l_impossible() -> None:
    a4 = format_par_identifiant("A4")
    assert a4 is not None
    marges = Marges(
        mm_en_points(20), mm_en_points(20), mm_en_points(20), mm_en_points(20)
    )
    _, _, largeur, hauteur = zone_imprimable(a4, marges)
    assert points_en_mm(largeur) == pytest.approx(170.0, abs=0.01)
    assert points_en_mm(hauteur) == pytest.approx(257.0, abs=0.01)

    etroit = Format("test", "test", mm_en_points(30), mm_en_points(30), origine="test")
    with pytest.raises(ValueError, match="aucune zone imprimable"):
        zone_imprimable(etroit, marges)


def test_le_paysage_echange_les_deux_dimensions() -> None:
    a4 = format_par_identifiant("A4")
    assert a4 is not None
    assert a4.paysage() == (a4.hauteur_pt, a4.largeur_pt)
