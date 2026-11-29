"""La matrice de portabilite tient-elle ses propres promesses ?

Elle est une **donnee**, pas une documentation : c'est ce qui permet de la
tester. Une matrice en prose se relit et se croit ; celle-ci se verifie.

Le test central est celui du motif. « Un refus dont on ignore le motif se
represente trois mois plus tard » -- et quelqu'un le rouvre, refait l'analyse,
et retombe sur la meme conclusion en ayant paye deux fois.
"""

from __future__ import annotations

from aiw.pdfdoc.portability import (
    CAPACITES,
    VERDICTS,
    ce_qui_n_est_pas_possible,
    par_identifiant,
    reserve_pour,
    verdicts_par_famille,
)


def test_la_matrice_ne_connait_que_trois_verdicts() -> None:
    """Socle, degrade annonce, ecartee. Pas de quatrieme valeur de confort.

    Une quatrieme -- « partiel », « a verifier » -- servirait a ranger ce qu'on
    n'a pas tranche, et la matrice cesserait de decider quoi que ce soit.
    """
    inconnus = sorted({c.verdict for c in CAPACITES} - set(VERDICTS))
    assert not inconnus, f"verdicts hors des trois admis : {inconnus}"


def test_chaque_capacite_ecartee_porte_son_motif() -> None:
    """Le test central : un refus sans sa raison est un refus qu'on rouvrira."""
    muettes = [c.identifiant for c in CAPACITES if c.verdict == "ecartee" and len(c.motif) < 40]
    assert not muettes, (
        "capacites ecartees sans motif suffisant : "
        f"{muettes}. Le catalogue doit dire POURQUOI, pas seulement que c'est refuse."
    )


def test_chaque_capacite_degradee_porte_sa_reserve() -> None:
    """Le §3.5 : une degradation se signale la ou la capacite est employee.

    Sans reserve, « degrade annonce » n'annonce rien -- c'est juste « livre » avec
    un mot de plus.
    """
    muettes = [
        c.identifiant
        for c in CAPACITES
        if c.verdict == "degrade_annonce" and not (c.reserve and c.motif)
    ]
    assert not muettes, f"capacites degradees sans reserve ni motif : {muettes}"


def test_chaque_capacite_dit_ou_la_reponse_a_ete_lue() -> None:
    """Une matrice sans sources est une opinion bien rangee."""
    sans = [c.identifiant for c in CAPACITES if not c.source]
    assert not sans, f"capacites sans source : {sans}"


def test_les_identifiants_sont_uniques() -> None:
    identifiants = [c.identifiant for c in CAPACITES]
    doublons = sorted({i for i in identifiants if identifiants.count(i) > 1})
    assert not doublons, f"identifiants en double : {doublons}"


def test_les_interdits_du_lot_sont_dans_la_matrice_et_ecartes() -> None:
    """Les quatre familles d'interdits y figurent avec leur verdict.

    Elles pourraient sembler ne pas avoir leur place dans une matrice de
    portabilite -- elles sont refusees par politique, pas par les moteurs. Elles
    y sont justement pour cela : c'est la que l'agent ira chercher, et un refus
    absent du catalogue est un refus qu'il prendra pour une panne.
    """
    for identifiant in ("javascript", "soumission", "xfa", "richmedia"):
        capacite = par_identifiant(identifiant)
        assert capacite is not None, f"{identifiant} absent de la matrice"
        assert capacite.verdict == "ecartee", f"{identifiant} devrait etre ecartee"


def test_les_permissions_ne_sont_pas_livrees() -> None:
    """Arbitrage tranche : Firefox les ignore par defaut.

    Les livrer donnerait a l'auteur un sentiment de controle qu'il n'a pas, ce
    qui est pire que de ne rien livrer du tout.
    """
    permissions = par_identifiant("permissions")
    assert permissions is not None
    assert permissions.verdict == "ecartee"
    assert "ignore" in permissions.motif.lower()


def test_l_identifiant_pdf_ua_n_est_jamais_pose() -> None:
    """Le module ne declare pas une conformite qu'il ne produit pas."""
    capacite = par_identifiant("identifiant_pdf_ua")
    assert capacite is not None
    assert capacite.verdict == "ecartee"


def test_la_reserve_des_cases_nomme_le_mode_de_panne() -> None:
    """La preuve empirique de l'interdit n°6, citee la ou elle sert.

    Le mode de panne n'est pas « la case s'affiche mal » mais « le widget n'est
    pas peint du tout, et le moteur refuse d'en generer un ». La reserve doit
    porter cette nuance, sans quoi elle sera lue comme un detail cosmetique.
    """
    reserve = reserve_pour("case_a_cocher")
    assert "DEUX etats" in reserve
    assert "/Off" in reserve


def test_la_reserve_du_tu_impose_le_widget_et_non_le_parent() -> None:
    """L'interdit n°7 durci : /TU sur chaque widget, plus strict que la norme."""
    reserve = reserve_pour("intitule_accessible")
    assert "CHAQUE widget" in reserve
    assert "Firefox" in reserve


def test_ce_qui_n_est_pas_possible_rend_une_liste_utilisable() -> None:
    """Le modele est `office_capabilities` : la liste des refus, avec la raison."""
    refus = ce_qui_n_est_pas_possible()
    assert len(refus) >= 8
    for entree in refus:
        assert entree["motif"], f"{entree['identifiant']} sans motif"
        assert entree["source"], f"{entree['identifiant']} sans source"


def test_le_resume_compte_toutes_les_capacites() -> None:
    comptes = verdicts_par_famille()
    total = sum(sum(v.values()) for v in comptes.values())
    assert total == len(CAPACITES)


def test_une_reserve_demandee_pour_une_capacite_inconnue_rend_le_vide() -> None:
    """Un identifiant inconnu ne leve pas : il ne rend simplement rien.

    L'appelant est un outil qui recopie la reserve dans sa reponse ; le faire
    echouer sur un nom inconnu transformerait un renseignement manquant en
    panne.
    """
    assert reserve_pour("capacite_qui_n_existe_pas") == ""
