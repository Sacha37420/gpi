"""Seuils, alphabet, automate : structure, forme canonique, comptabilite en bits.

Le test le plus utile de ce fichier est `test_le_budget_d_occam_reproduit_la_table`.
La borne de la section 4.3 de la specification y est publiee avec ses valeurs
numeriques : les recalculer et les confronter verifie la formule contre une
source exterieure, et non contre elle-meme.

Vient ensuite le determinisme. L'etape entiere repose sur l'idee que deux
executions sur les memes donnees produisent le meme objet, au bit pres. Une
regle de departage oubliee ne se voit pas autrement.
"""

from __future__ import annotations

import pytest

from aiw.analysis import INSTALL_COMMAND, dependencies_available
from aiw.errors import AnalysisError

pytestmark = pytest.mark.skipif(
    not dependencies_available(),
    reason=f"extra `analysis` absent : {INSTALL_COMMAND}",
)


def _automate(frame, schema, cible, entrees, options, reglages):
    """La chaine complete, par l'objet de domaine -- ce que fait une etape de plan."""
    from aiw.analysis.automaton_learn import OperationAutomate

    return OperationAutomate(
        target=cible, inputs=tuple(entrees), options=dict(options or {}), reglages=dict(reglages)
    ).executer(frame, schema).resultat


# ------------------------------------------------------------------- entropie


def test_entropie_des_cas_connus() -> None:
    from aiw.analysis.thresholds import entropy

    assert entropy([0, 0, 0, 0]) == pytest.approx(0.0)
    assert entropy([0, 0, 1, 1]) == pytest.approx(1.0)
    assert entropy([0, 1, 2, 3]) == pytest.approx(2.0)


def test_le_gain_d_une_coupure_parfaite_vaut_l_entropie() -> None:
    import numpy as np

    from aiw.analysis.thresholds import information_gain

    y = np.array([0, 0, 1, 1])
    assert information_gain(y, np.array([True, True, False, False])) == pytest.approx(1.0)
    assert information_gain(y, np.array([True, False, True, False])) == pytest.approx(0.0)


# ---------------------------------------------------------- points-frontieres


def test_les_points_frontieres_ne_retiennent_que_les_changements() -> None:
    """Chercher ailleurs couterait plus cher pour le meme optimum."""
    from aiw.analysis.thresholds import boundary_points

    valeurs = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    etiquettes = [0, 0, 0, 1, 1, 1]
    assert boundary_points(valeurs, etiquettes) == [3.5]


def test_aucune_frontiere_quand_l_etiquette_ne_change_pas() -> None:
    from aiw.analysis.thresholds import boundary_points

    assert boundary_points([1.0, 2.0, 3.0], [1, 1, 1]) == []
    assert boundary_points([5.0], [0]) == []


def test_une_valeur_portant_deux_classes_est_une_frontiere() -> None:
    from aiw.analysis.thresholds import boundary_points

    frontieres = boundary_points([1.0, 1.0, 2.0, 3.0], [0, 1, 1, 1])
    assert 1.5 in frontieres


# ------------------------------------------------------------------- MDLP


def test_mdlp_trouve_le_seuil_plante() -> None:
    import numpy as np

    from aiw.analysis.thresholds import mdlp_cuts

    rng = np.random.default_rng(0)
    x = rng.uniform(0.0, 10.0, 400)
    y = (x >= 6.0).astype(int)

    coupures = mdlp_cuts(x, y, variable=0)
    assert len(coupures) == 1
    assert coupures[0].threshold == pytest.approx(6.0, abs=0.1)
    assert coupures[0].gain > 0.9


def test_mdlp_ne_coupe_pas_du_bruit() -> None:
    """Le critere d'arret n'a aucun parametre libre : c'est pour cela qu'il tient."""
    import numpy as np

    rng = np.random.default_rng(1)
    from aiw.analysis.thresholds import mdlp_cuts

    x = rng.uniform(0.0, 10.0, 300)
    y = rng.integers(0, 2, 300)
    assert mdlp_cuts(x, y, variable=0) == []


def test_mdlp_plafonne_les_coupures() -> None:
    import numpy as np

    from aiw.analysis.thresholds import mdlp_cuts

    x = np.linspace(0.0, 10.0, 600)
    y = (np.floor(x) % 2).astype(int)  # de nombreuses alternances
    coupures = mdlp_cuts(x, y, variable=0, max_cuts=3)
    assert len(coupures) <= 3
    # Les seuils rendus sont tries : c'est ce que suppose l'encodage en symboles.
    assert [c.threshold for c in coupures] == sorted(c.threshold for c in coupures)


def test_mdlp_est_deterministe() -> None:
    import numpy as np

    from aiw.analysis.thresholds import mdlp_cuts

    rng = np.random.default_rng(3)
    x = rng.uniform(0.0, 10.0, 300)
    y = ((x >= 3.0) & (x < 7.0)).astype(int)
    premier = [c.to_dict() for c in mdlp_cuts(x, y, 0)]
    second = [c.to_dict() for c in mdlp_cuts(x, y, 0)]
    assert premier == second


# ------------------------------------------------------------------ alphabet


def _jeu_deux_variables(n=400, graine=7):
    """Structure a seuil sur deux variables, avec information marginale.

    Un OU et non un OU exclusif : le XOR ne laisse aucune information a chaque
    variable prise seule, et la discretisation univariee ne peut alors rien
    voir -- c'est une limitation reelle de la conception, testee plus bas.
    """
    import numpy as np

    rng = np.random.default_rng(graine)
    x1 = rng.uniform(0.0, 10.0, n)
    x2 = rng.uniform(0.0, 10.0, n)
    inutile = rng.uniform(0.0, 10.0, n)
    y = ((x1 >= 5.0) | (x2 >= 7.0)).astype(int)
    return np.column_stack([x1, x2, inutile]), y


def test_l_alphabet_retient_les_variables_informatives() -> None:
    from aiw.analysis.thresholds import all_cuts, build_alphabet

    matrice, y = _jeu_deux_variables()
    noms = ["x1", "x2", "inutile"]
    coupures = all_cuts(matrice, y, noms)
    alphabet, candidates = build_alphabet(matrice, y, coupures, noms)

    assert set(alphabet.names) == {"x1", "x2"}
    assert alphabet.size <= 8
    assert alphabet.mutual_information > 0.5
    # Le tableau complet des candidates rend le choix verifiable.
    assert any(c["retenue"] for c in candidates)
    assert len(candidates) >= 2


def test_l_alphabet_numerote_en_ordre_lexicographique() -> None:
    import numpy as np

    from aiw.analysis.thresholds import Alphabet

    alphabet = Alphabet(variables=(0, 1), cuts=((5.0,), (3.0, 7.0)), names=("a", "b"))
    assert alphabet.size == 2 * 3

    matrice = np.array([[1.0, 1.0], [1.0, 5.0], [1.0, 9.0], [9.0, 1.0]])
    assert list(alphabet.encode(matrice)) == [0, 1, 2, 3]
    assert alphabet.symbol([9.0, 9.0]) == 5


def test_la_description_d_un_symbole_est_lisible() -> None:
    from aiw.analysis.thresholds import Alphabet

    alphabet = Alphabet(variables=(0,), cuts=((3.4,),), names=("x2",))
    assert alphabet.describe(0) == "x2 < 3.4"
    assert alphabet.describe(1) == "x2 >= 3.4"


def test_l_alphabet_refuse_quand_rien_ne_separe() -> None:
    import numpy as np

    from aiw.analysis.thresholds import build_alphabet

    with pytest.raises(AnalysisError, match="MDL"):
        build_alphabet(np.zeros((10, 2)), np.zeros(10), {}, ["a", "b"])


def test_une_structure_purement_interactive_echappe_a_la_discretisation() -> None:
    """Limitation reelle de la conception, et le message doit la nommer.

    Sur un OU exclusif, chaque variable prise seule est rigoureusement sans
    information : MDLP ne trouve aucune coupure, et la chaine s'arrete. Ce n'est
    pas un defaut du critere, c'est ce que la discretisation univariee ne peut
    pas voir -- et l'utilisateur doit apprendre quoi faire a la place.
    """
    import numpy as np

    from aiw.analysis.thresholds import all_cuts, build_alphabet

    rng = np.random.default_rng(7)
    x1 = rng.uniform(0.0, 10.0, 400)
    x2 = rng.uniform(0.0, 10.0, 400)
    y = ((x1 >= 5.0) ^ (x2 >= 5.0)).astype(int)
    matrice = np.column_stack([x1, x2])

    assert all_cuts(matrice, y, ["x1", "x2"]) == {}
    with pytest.raises(AnalysisError) as exc:
        build_alphabet(matrice, y, {}, ["x1", "x2"])
    assert "exclusif" in (exc.value.hint or "")
    assert "colonne derivee" in (exc.value.hint or "")


def test_le_choix_d_alphabet_est_deterministe() -> None:
    from aiw.analysis.thresholds import all_cuts, build_alphabet

    matrice, y = _jeu_deux_variables()
    noms = ["x1", "x2", "inutile"]
    coupures = all_cuts(matrice, y, noms)
    premier, _ = build_alphabet(matrice, y, coupures, noms)
    second, _ = build_alphabet(matrice, y, coupures, noms)
    assert premier.to_dict() == second.to_dict()


# --------------------------------------------------------------- l'automate


def _automate_trois_etats():
    from aiw.analysis.automaton import Automaton

    # Reconnait les mots contenant au moins deux fois le symbole 1.
    return Automaton(
        n_states=3,
        alphabet_size=2,
        delta=[[0, 1], [1, 2], [2, 2]],
        outputs=[0, 0, 1],
        labels=("negatif", "positif"),
    )


def test_l_automate_lit_une_suite() -> None:
    automate = _automate_trois_etats()
    assert automate.predict_sequence([0, 0, 0]) == 0
    assert automate.predict_sequence([1, 0, 1]) == 1
    # Le chemin d'etats, lu pas a pas : la sortie se lit sur chacun.
    assert [automate.outputs[e] for e in automate.run([1, 1])[1:]] == [0, 1]


def test_une_transition_manquante_est_refusee() -> None:
    """`delta` doit etre totale : c'est ce qui permet de garantir quelque chose
    sur une entree jamais vue."""
    from aiw.analysis.automaton import Automaton

    with pytest.raises(AnalysisError, match="totale"):
        Automaton(n_states=2, alphabet_size=2, delta=[[0], [1, 0]], outputs=[0, 1])


def test_la_minimisation_fusionne_les_etats_equivalents() -> None:
    from aiw.analysis.automaton import Automaton

    # Deux etats indiscernables : meme sortie, memes transitions.
    automate = Automaton(
        n_states=3,
        alphabet_size=2,
        delta=[[1, 2], [1, 2], [1, 2]],
        outputs=[0, 1, 1],
        labels=("n", "p"),
    )
    minimal = automate.minimise()
    assert minimal.n_states == 2


def test_la_minimisation_ne_touche_pas_a_un_automate_deja_minimal() -> None:
    automate = _automate_trois_etats()
    assert automate.minimise().n_states == 3


def test_deux_automates_du_meme_langage_donnent_le_meme_hachage() -> None:
    """C'est ce qui rend le hachage significatif plutot que decoratif."""
    from aiw.analysis.automaton import Automaton

    direct = _automate_trois_etats()
    # Le meme langage — « au moins deux fois le symbole 1 » — avec l'etat
    # absorbant duplique et les indices permutes : 0 = debut, 2 = un seul 1,
    # 1 et 3 = les deux copies de l'etat acceptant.
    detourne = Automaton(
        n_states=4,
        alphabet_size=2,
        delta=[[0, 2], [3, 3], [2, 1], [1, 1]],
        outputs=[0, 1, 0, 1],
        labels=("negatif", "positif"),
    )
    assert (
        direct.minimise().canonical().model_hash()
        == detourne.minimise().canonical().model_hash()
    )


def test_la_renumerotation_suit_le_parcours_en_largeur() -> None:
    from aiw.analysis.automaton import Automaton

    automate = Automaton(
        n_states=3,
        alphabet_size=2,
        delta=[[2, 2], [0, 0], [1, 1]],
        outputs=[0, 1, 0],
    )
    canonique = automate.canonical()
    # q0 reste 0 ; son unique successeur devient 1 ; le suivant 2.
    assert canonique.delta[0] == [1, 1]
    assert canonique.delta[1] == [2, 2]


def test_les_etats_inatteignables_disparaissent() -> None:
    from aiw.analysis.automaton import Automaton

    automate = Automaton(
        n_states=3,
        alphabet_size=1,
        delta=[[0], [1], [2]],
        outputs=[0, 1, 1],
    )
    assert automate.canonical().n_states == 1


def test_la_forme_canonique_se_relit_et_se_diffe() -> None:
    from aiw.analysis.thresholds import Alphabet

    automate = _automate_trois_etats().canonical()
    alphabet = Alphabet(variables=(0,), cuts=((3.4,),), names=("x2",))
    texte = automate.canonical_text(alphabet)

    assert "0: negatif" in texte
    assert "x2 >= 3.4" in texte
    assert texte.count("-->") == 3 * 2
    # Deux appels, le meme octet.
    assert texte == automate.canonical_text(alphabet)


def test_le_dot_est_produit_en_plus() -> None:
    automate = _automate_trois_etats()
    dot = automate.to_dot()
    assert dot.startswith("digraph automate {")
    assert dot.count("->") == 3 * 2 + 1  # transitions plus la fleche d'entree


# ------------------------------------------------- comptabilite en bits


def test_la_longueur_du_modele_detaille_ses_termes() -> None:
    from aiw.analysis.automaton import model_length

    longueurs = model_length(
        n_states=4, alphabet_size=4, n_classes=2, n_guards=3,
        n_variables=5, cuts_per_variable=4,
    )
    # 4 etats, 4 symboles, ceil(log2 5) = 3 bits par case.
    assert longueurs["L_delta"] == 4 * 4 * 3
    assert longueurs["L_lambda"] == 4 * 1
    assert longueurs["L_sigma"] == 3 * (3 + 2 + 1)
    assert longueurs["L_model"] == sum(
        longueurs[c] for c in ("L_delta", "L_lambda", "L_sigma", "L_meta")
    )


def test_les_seuils_sont_payes() -> None:
    """`L_Sigma` n'est pas facultatif : sans lui la borne d'Occam est decorative.

    Les seuils sont choisis sur les donnees. Ne pas payer leur description
    reviendrait a ignorer un choix fait avec l'information meme qu'on pretend
    borner.
    """
    from aiw.analysis.automaton import model_length

    sans = model_length(4, 4, 2, n_guards=0, n_variables=5, cuts_per_variable=4)
    avec = model_length(4, 4, 2, n_guards=3, n_variables=5, cuts_per_variable=4)
    assert avec["L_model"] > sans["L_model"]
    assert sans["L_sigma"] == 0


def test_un_modele_sans_erreur_coute_presque_rien_a_decrire() -> None:
    from aiw.analysis.automaton import data_length

    parfait = data_length(1000, 0, 2)
    fautif = data_length(1000, 50, 2)
    assert parfait < fautif
    assert parfait == 10  # ceil(log2 1001), rien d'autre a coder


def test_le_budget_d_occam_reproduit_la_table_publiee() -> None:
    """Confrontation a la source : la specification publie ces valeurs.

    Les recalculer verifie la formule contre quelque chose d'exterieur au code,
    et non contre le code lui-meme.
    """
    from aiw.analysis.automaton import occam_budget

    attendus = {
        (500, 0.10): 10,
        (1000, 0.10): 25,
        (1000, 0.15): 61,
        (1000, 0.20): 111,
        (2000, 0.15): 125,
        (2000, 0.20): 226,
        (5000, 0.10): 140,
        (5000, 0.15): 320,
        (10000, 0.10): 284,
        (10000, 0.15): 645,
    }
    for (n, epsilon), attendu in attendus.items():
        assert occam_budget(n, epsilon, 0.05) == pytest.approx(attendu, abs=1.0)


def test_un_petit_echantillon_n_autorise_aucun_etat() -> None:
    """« m max = 0 » est un resultat, pas une panne."""
    from aiw.analysis.automaton import max_states_for_budget, occam_budget

    budget = occam_budget(500, 0.10, 0.05)  # 10 bits
    assert max_states_for_budget(budget, alphabet_size=4, n_classes=2, overhead_bits=34) == 0


def test_le_budget_croit_avec_les_donnees() -> None:
    from aiw.analysis.automaton import max_states_for_budget, occam_budget

    petit = max_states_for_budget(occam_budget(2000, 0.15, 0.05), 4, 2, 34)
    grand = max_states_for_budget(occam_budget(10000, 0.15, 0.05), 4, 2, 34)
    assert 0 < petit < grand
    # Le plafond de lisibilite reste le dernier mot.
    assert grand <= 12


def test_le_certificat_par_reservation_ne_depend_pas_du_modele() -> None:
    """C'est la seconde monnaie : payer en donnees plutot qu'en bits.

    `sqrt((ln 3 + ln 20) / 2000) = 0,0452`, soit ±4,5 %. La specification
    illustre ce cas par « ±4,3 % », ce qui correspond a une union sur **deux**
    modeles et non trois : c'est le chiffre d'illustration qui est en decalage
    avec sa propre formule, pas le calcul. On teste la formule.
    """
    from aiw.analysis.automaton import holdout_bound

    assert holdout_bound(1000, 0.05, 3) == pytest.approx(0.0452, abs=0.0005)
    assert holdout_bound(1000, 0.05, 2) == pytest.approx(0.0430, abs=0.0005)
    assert holdout_bound(4000, 0.05, 3) < holdout_bound(1000, 0.05, 3)


def test_le_plafond_par_evidence() -> None:
    from aiw.analysis.automaton import evidence_cap

    # 2 000 franchissements, alphabet de 4, dix par case : 50 etats possibles,
    # mais le plafond de lisibilite tranchera plus loin.
    assert evidence_cap(2000, 4, 10) == 50
    assert evidence_cap(100, 4, 10) == 2


# --------------------------------------------------- APTA et fusion d'etats


def _mots(regle, n=200, longueur=4, alphabet=2):
    """Les `n` premieres suites d'une longueur donnee, etiquetees par `regle`.

    `n` est un **plafond** : il ne peut y avoir plus de `alphabet ** longueur`
    suites distinctes. Un appelant qui compte sur un nombre exact doit le
    verifier, faute de quoi son test mesure autre chose que ce qu'il croit.
    """
    import itertools

    from aiw.analysis.automaton_learn import Sample

    suites = list(itertools.product(range(alphabet), repeat=longueur))[:n]
    return [
        Sample(symbols=suite, label=int(regle(suite)), identifier=f"s{i:04d}")
        for i, suite in enumerate(suites)
    ]


def _au_moins_deux_uns(suite) -> bool:
    return sum(suite) >= 2


def test_l_apta_memorise_chaque_prefixe() -> None:
    from aiw.analysis.automaton_learn import Sample, build_apta

    echantillons = [
        Sample((0, 0), 0, "a"),
        Sample((0, 1), 1, "b"),
        Sample((1,), 1, "c"),
    ]
    apta = build_apta(echantillons, alphabet_size=2)

    # racine, "0", "00", "01", "1"
    assert apta.n_states == 5
    assert apta.depth == 2
    assert apta.visits[0] == 3


def test_l_apta_refuse_de_grossir_indefiniment() -> None:
    from aiw.analysis import automaton_learn
    from aiw.analysis.automaton_learn import Sample, build_apta

    limite = automaton_learn.MAX_APTA_STATES
    automaton_learn.MAX_APTA_STATES = 5
    try:
        echantillons = [Sample(tuple(range(2)) * 5, 0, "a")]
        with pytest.raises(AnalysisError) as exc:
            build_apta(echantillons, alphabet_size=2)
        assert "Tronque les sequences" in (exc.value.hint or "")
    finally:
        automaton_learn.MAX_APTA_STATES = limite


def test_les_conflits_sont_detectes_et_comptes() -> None:
    """Deux suites identiques d'etiquettes contraires rendent tout DFA fautif."""
    from aiw.analysis.automaton_learn import Sample, detect_conflicts

    echantillons = [
        Sample((0, 1), 0, "a"),
        Sample((0, 1), 1, "b"),
        Sample((1, 1), 1, "c"),
    ]
    conflits = detect_conflicts(echantillons)

    assert conflits["n_conflicts"] == 1
    assert conflits["conflicts_share"] == pytest.approx(2 / 3)
    assert conflits["examples"][0]["labels"] == [0, 1]


def test_aucun_conflit_sur_des_donnees_coherentes() -> None:
    from aiw.analysis.automaton_learn import detect_conflicts

    assert detect_conflicts(_mots(_au_moins_deux_uns))["n_conflicts"] == 0


def test_la_fusion_retrouve_l_automate_plante() -> None:
    """Identification exacte : sans bruit, la structure connue doit ressortir."""
    from aiw.analysis.automaton_learn import learn_trace, select_step

    echantillons = _mots(_au_moins_deux_uns, longueur=5)
    _, trace = learn_trace(echantillons, alphabet_size=2, strategy="edsm")

    parfaits = [etape for etape in trace if etape.errors == 0]
    assert parfaits, "aucun automate sans erreur sur des donnees sans bruit"
    plus_petit = min(parfaits, key=lambda e: e.n_states)
    # Trois etats utiles plus le puits, que la minimisation peut absorber.
    assert plus_petit.n_states <= 4

    retenu, motif = select_step(trace, m_max=12)
    assert retenu.errors == 0
    assert "L_total" in motif


def test_la_trace_va_du_plus_fin_au_plus_grossier() -> None:
    from aiw.analysis.automaton_learn import learn_trace

    echantillons = _mots(_au_moins_deux_uns, longueur=4)
    _, trace = learn_trace(echantillons, alphabet_size=2, strategy="edsm")

    assert len(trace) >= 2
    assert trace[0].n_states >= trace[-1].n_states
    # Le modele coute de moins en moins cher, les donnees de plus en plus.
    assert trace[0].l_model > trace[-1].l_model


def test_rpni_et_edsm_donnent_des_traces_deterministes() -> None:
    from aiw.analysis.automaton_learn import learn_trace

    echantillons = _mots(_au_moins_deux_uns, longueur=4)
    for strategie in ("rpni", "edsm", "mdl"):
        _, premiere = learn_trace(echantillons, 2, strategy=strategie)
        _, seconde = learn_trace(echantillons, 2, strategy=strategie)
        assert [e.to_dict() for e in premiere] == [e.to_dict() for e in seconde]
        assert premiere[-1].automaton.canonical_text() == seconde[-1].automaton.canonical_text()


def test_une_strategie_inconnue_est_refusee() -> None:
    from aiw.analysis.automaton_learn import learn_trace

    with pytest.raises(AnalysisError, match="Strategie"):
        learn_trace(_mots(_au_moins_deux_uns), 2, strategy="magique")


# ------------------------------------------------------------------ regimes


def test_le_regime_sans_faux_positifs_n_accepte_que_du_vrai() -> None:
    """Garantie structurelle : vraie sur toute entree, y compris jamais vue."""
    import itertools

    from aiw.analysis.automaton_learn import POSITIF, learn_trace, select_step

    echantillons = _mots(_au_moins_deux_uns, longueur=4)
    _, trace = learn_trace(
        echantillons, 2, strategy="rpni", regime="sans_faux_positifs"
    )
    retenu, _ = select_step(trace, m_max=12)

    # Toutes les entrees de longueur 5 : la moitie n'a jamais ete vue.
    for suite in itertools.product(range(2), repeat=5):
        if retenu.automaton.predict_sequence(suite) == POSITIF:
            assert _au_moins_deux_uns(suite), f"faux positif sur {suite}"


def test_le_regime_sans_faux_negatifs_ne_rejette_que_du_faux() -> None:
    import itertools

    from aiw.analysis.automaton_learn import POSITIF, learn_trace, select_step

    echantillons = _mots(_au_moins_deux_uns, longueur=4)
    _, trace = learn_trace(
        echantillons, 2, strategy="rpni", regime="sans_faux_negatifs"
    )
    retenu, _ = select_step(trace, m_max=12)

    for suite in itertools.product(range(2), repeat=5):
        if retenu.automaton.predict_sequence(suite) != POSITIF:
            assert not _au_moins_deux_uns(suite), f"faux negatif sur {suite}"


def test_l_encadrement_mesure_la_part_d_indecision() -> None:
    """Le resultat le plus utile de l'etape, et le plus honnete."""
    from aiw.analysis.automaton_learn import encadrement, learn_trace, select_step

    echantillons = _mots(_au_moins_deux_uns, longueur=4)
    _, trace_moins = learn_trace(echantillons, 2, strategy="rpni", regime="sans_faux_positifs")
    _, trace_plus = learn_trace(echantillons, 2, strategy="rpni", regime="sans_faux_negatifs")
    a_moins, _ = select_step(trace_moins, m_max=12)
    a_plus, _ = select_step(trace_plus, m_max=12)

    cadre = encadrement(a_moins.automaton, a_plus.automaton, echantillons)

    # L(A-) inclus dans L(A+) : aucune incoherence possible.
    assert cadre["incoherences"] == 0
    assert 0.0 <= cadre["part_indecision"] <= 1.0
    total = (
        cadre["certainement_positif"]
        + cadre["certainement_negatif"]
        + cadre["indetermine"]
    )
    assert total == len(echantillons)


# ------------------------------------------------- decoupes deterministes


def test_l_echantillon_reserve_se_decoupe_par_identifiant_trie() -> None:
    """Jamais un tirage : le lecteur du rapport doit pouvoir le refaire a la main."""
    from aiw.analysis.automaton_learn import split_holdout

    # Longueur 5 : 32 suites possibles, donc les 20 demandees existent bien.
    echantillons = _mots(_au_moins_deux_uns, n=20, longueur=5)
    assert len(echantillons) == 20
    apprentissage, reserve = split_holdout(echantillons, 0.25)

    assert len(reserve) == 5
    assert {e.identifier for e in apprentissage} & {e.identifier for e in reserve} == set()
    # Deterministe : les derniers identifiants dans l'ordre trie.
    assert sorted(e.identifier for e in reserve) == sorted(
        e.identifier for e in echantillons
    )[-5:]

    encore, _ = split_holdout(echantillons, 0.25)
    assert [e.identifier for e in encore] == [e.identifier for e in apprentissage]


def test_les_plis_sont_construits_par_identifiant_modulo_k() -> None:
    from aiw.analysis.automaton_learn import deterministic_folds

    echantillons = _mots(_au_moins_deux_uns, n=20, longueur=5)
    assert len(echantillons) == 20
    plis = deterministic_folds(echantillons, 5)

    assert len(plis) == 5
    assert sorted(i for pli in plis for i in pli) == list(range(20))
    assert plis == deterministic_folds(echantillons, 5)


def test_les_decoupes_refusent_des_parametres_absurdes() -> None:
    from aiw.analysis.automaton_learn import deterministic_folds, split_holdout

    echantillons = _mots(_au_moins_deux_uns, n=10, longueur=3)
    with pytest.raises(AnalysisError, match="holdout_share"):
        split_holdout(echantillons, 1.5)
    with pytest.raises(AnalysisError, match="cv_folds"):
        deterministic_folds(echantillons, 1)


# ------------------------------------------------------------- selection


def test_la_selection_recule_vers_moins_d_etats_a_une_erreur_type() -> None:
    """Le nombre d'etats n'est jamais choisi sur l'erreur d'apprentissage."""
    from aiw.analysis.automaton_learn import learn_trace, select_step

    echantillons = _mots(_au_moins_deux_uns, longueur=4)
    _, trace = learn_trace(echantillons, 2, strategy="edsm")
    tailles = sorted({etape.n_states for etape in trace})

    # Erreur de validation plate : la regle a 1 SE doit prendre le plus petit.
    notes = {taille: (0.10, 0.02) for taille in tailles}
    retenu, motif = select_step(trace, m_max=12, erreurs_validation=notes)
    assert retenu.n_states == min(tailles)
    assert "une erreur type" in motif


def test_un_plafond_inatteignable_rend_quand_meme_un_modele() -> None:
    """Refuser serait transformer un verdict theorique en panne technique.

    Quand aucun cran de la trace ne descend sous le plafond, le module rend le
    plus petit disponible **et dit que la garantie ne le couvre pas**. Une
    exception aurait laisse l'appelant sans resultat la ou il y a un resultat,
    simplement moins bien garanti.
    """
    from aiw.analysis.automaton_learn import learn_trace, select_step

    echantillons = _mots(_au_moins_deux_uns, longueur=4)
    _, trace = learn_trace(echantillons, 2, strategy="edsm")
    gros = [e for e in trace if e.n_states > 3]

    retenu, motif = select_step(gros, m_max=1)
    assert retenu.n_states == min(e.n_states for e in gros)
    assert "ne couvre donc pas" in motif


def test_un_plafond_nul_rend_la_regle_sans_memoire() -> None:
    from aiw.analysis.automaton_learn import learn_trace, select_step

    echantillons = _mots(_au_moins_deux_uns, longueur=4)
    _, trace = learn_trace(echantillons, 2, strategy="edsm")

    retenu, motif = select_step(trace, m_max=0)
    assert retenu.n_states == min(e.n_states for e in trace)
    assert "sans memoire" in motif
    assert "pas une panne" not in motif  # le message reste factuel


def test_une_trace_vide_est_refusee() -> None:
    from aiw.analysis.automaton_learn import select_step

    with pytest.raises(AnalysisError, match="Trace vide"):
        select_step([], m_max=5)


# -------------------------------------------------------------- references


def test_la_reference_sans_memoire_et_la_classe_majoritaire() -> None:
    """Si l'automate ne bat pas la regle sans memoire, la memoire ne sert a rien."""
    from aiw.analysis.automaton_learn import majority_error, memoryless_error

    echantillons = _mots(_au_moins_deux_uns, longueur=4)
    majoritaire = majority_error(echantillons)
    sans_memoire = memoryless_error(echantillons, 2)

    assert 0.0 < majoritaire <= 0.5
    # Le dernier symbole seul ne suffit pas a compter les uns : la regle sans
    # memoire se trompe, et c'est bien ce qui justifie un automate ici.
    assert sans_memoire > 0.0


def test_la_matrice_de_confusion() -> None:
    from aiw.analysis.automaton_learn import confusion, learn_trace, select_step

    echantillons = _mots(_au_moins_deux_uns, longueur=4)
    _, trace = learn_trace(echantillons, 2, strategy="edsm")
    retenu, _ = select_step(trace, m_max=12)
    matrice = confusion(retenu.automaton, echantillons)

    assert (
        matrice["vrais_positifs"]
        + matrice["faux_positifs"]
        + matrice["vrais_negatifs"]
        + matrice["faux_negatifs"]
        == len(echantillons)
    )
    assert 0.0 <= matrice["erreur"] <= 1.0


def test_l_equivalent_parametres_rend_les_monnaies_comparables() -> None:
    from aiw.analysis.automaton_learn import bits_to_parameters

    # 100 bits sur 1 000 unites : 0,5 log2(1000) = 4,98 bits par parametre.
    assert bits_to_parameters(100, 1000) == pytest.approx(20.08, abs=0.1)
    assert bits_to_parameters(100, 1) == 100.0


# ------------------------------------------------------- la chaine complete


def _schema(*noms: str, cible: str = "y") -> dict:
    colonnes = [
        {"name": nom, "type": "float", "is_constant": False, "missing_share": 0.0}
        for nom in noms
    ]
    colonnes.append({"name": cible, "type": "int", "is_constant": False, "missing_share": 0.0})
    return {"columns": colonnes}


def _jeu_statique(n=400, graine=11):
    """`y = 1` si `x1 >= 5` et `x2 >= 3` : structure a seuil, lisible."""
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(graine)
    x1 = rng.uniform(0.0, 10.0, n)
    x2 = rng.uniform(0.0, 10.0, n)
    y = ((x1 >= 5.0) & (x2 >= 3.0)).astype(int)
    return pd.DataFrame({"x1": x1, "x2": x2, "y": y}), _schema("x1", "x2")


REGLAGES = {"max_states": 12}

#: `garantie: "holdout"` plutot que le defaut. Avec trois cents unites, la borne
#: d'Occam n'autorise qu'un seul etat -- c'est le resultat correct de la theorie
#: (« de l'ordre de 5 000 sequences pour une douzaine d'etats »), et c'est
#: precisement pourquoi la specification prevoit une seconde monnaie. Ces tests
#: portent sur la mecanique de la chaine ; le plafond d'Occam a le sien.
OPTIONS = {"mode": "statique", "cv_folds": 3, "garantie": "holdout"}


def test_la_chaine_statique_retrouve_la_regle() -> None:

    frame, schema = _jeu_statique()
    resultat = _automate(
        frame, schema, "y", [], OPTIONS, REGLAGES
    )

    assert resultat["mode"] == "statique"
    assert resultat["references"]["automate"] < 0.05
    assert resultat["retenu"]["model_hash"]
    assert "x1" in resultat["retenu"]["canonical"] or "x2" in resultat["retenu"]["canonical"]


def test_l_echantillon_reserve_ne_touche_jamais_l_apprentissage() -> None:
    """Toute reutilisation casserait la borne : c'est une propriete, pas une consigne."""

    frame, schema = _jeu_statique()
    resultat = _automate(
        frame, schema, "y", [], {**OPTIONS, "holdout_share": 0.25}, REGLAGES
    )

    apprentissage = set(resultat["identifiants_apprentissage"])
    reserve = set(resultat["identifiants_reserve"])
    assert reserve
    assert apprentissage & reserve == set()
    assert resultat["n_holdout"] == len(reserve)
    assert resultat["certificat"]["disponible"] is True
    assert resultat["certificat"]["n_modeles"] == 3


def test_le_certificat_borne_l_erreur_vraie() -> None:

    frame, schema = _jeu_statique()
    resultat = _automate(
        frame, schema, "y", [], OPTIONS, REGLAGES
    )
    certificat = resultat["certificat"]

    for mesure in certificat["mesures"].values():
        assert mesure["borne_superieure"] >= mesure["erreur_holdout"]
        assert mesure["borne_superieure"] <= 1.0
    assert "aucun choix" in certificat["note"]


def test_la_chaine_est_refaite_dans_chaque_pli() -> None:

    frame, schema = _jeu_statique()
    resultat = _automate(
        frame, schema, "y", [], {**OPTIONS, "cv_folds": 4}, REGLAGES
    )
    validation = resultat["references"]["validation_croisee"]

    assert validation["disponible"] is True
    assert validation["n_plis"] >= 2
    assert "refaits dans chaque pli" in validation["note"]


def test_le_mode_sequentiel_exige_un_identifiant() -> None:

    frame, schema = _jeu_statique(n=100)
    with pytest.raises(AnalysisError) as exc:
        _automate(frame, schema, "y", [], {"mode": "sequentiel"}, REGLAGES)
    assert "sequence_id" in exc.value.message
    assert "statique" in (exc.value.hint or "")


def test_un_petit_jeu_conclut_qu_aucun_etat_n_est_justifiable() -> None:
    """« m max = 0 » est un resultat, pas une panne : il doit rendre une regle.

    Avec soixante unites et une exigence de plus ou moins 10 %, le budget
    d'Occam est epuise par la seule description des seuils. Le module doit
    rendre la regle sans memoire **et** le dire, avec les trois nombres du
    calcul -- pas lever une erreur.
    """

    frame, schema = _jeu_statique(n=60)
    resultat = _automate(
        frame, schema, "y", [],
        {"mode": "statique", "cv_folds": 3, "bound_epsilon": 0.10, "garantie": "occam"},
        REGLAGES,
    )

    occam = resultat["occam"]
    assert occam["epsilon"] == 0.10
    assert occam["delta"] == 0.05
    assert occam["N"] > 0
    assert occam["budget_bits"] < occam["surcout_bits"] + 10
    assert occam["aucun_etat_justifiable"] is True
    assert occam["m_max"] == 0

    avertissements = " ".join(resultat["warnings"])
    assert "AUCUN AUTOMATE A ETATS" in avertissements
    assert str(occam["N"]) in avertissements
    # Un resultat est quand meme rendu.
    assert resultat["retenu"]["n_states"] >= 1
    assert "sans memoire" in resultat["retenu"]["selection"]


def test_le_resultat_est_deterministe() -> None:
    """Deux executions, le meme objet -- au hachage pres, qui est le meme."""

    frame, schema = _jeu_statique()
    premier = _automate(frame, schema, "y", [], OPTIONS, REGLAGES)
    second = _automate(frame, schema, "y", [], OPTIONS, REGLAGES)

    assert premier["retenu"]["model_hash"] == second["retenu"]["model_hash"]
    assert premier["retenu"]["canonical"] == second["retenu"]["canonical"]
    assert premier["trace"] == second["trace"]
    assert premier["references"] == second["references"]


def test_aucune_structure_n_est_annoncee_comme_telle() -> None:
    """Etiquettes independantes des entrees : la memoire d'etat n'apporte rien."""
    import numpy as np
    import pandas as pd


    rng = np.random.default_rng(5)
    n = 300
    frame = pd.DataFrame(
        {
            "x1": rng.uniform(0.0, 10.0, n),
            "x2": rng.uniform(0.0, 10.0, n),
            "y": rng.integers(0, 2, n),
        }
    )
    with pytest.raises(AnalysisError, match="MDL"):
        _automate(frame, _schema("x1", "x2"), "y", [], {"mode": "statique"}, REGLAGES)


def test_les_trois_regimes_sont_rendus() -> None:

    frame, schema = _jeu_statique()
    resultat = _automate(
        frame, schema, "y", [], OPTIONS, REGLAGES
    )

    assert set(resultat["regimes"]) == {
        "sans_faux_positifs", "sans_faux_negatifs", "equilibre",
    }
    strict = resultat["regimes"]["sans_faux_positifs"]
    assert strict["confusion"]["faux_positifs"] == 0
    assert resultat["regimes"]["sans_faux_negatifs"]["confusion"]["faux_negatifs"] == 0


def test_l_encadrement_figure_au_resultat() -> None:

    frame, schema = _jeu_statique()
    resultat = _automate(
        frame, schema, "y", [], OPTIONS, REGLAGES
    )
    cadre = resultat["encadrement"]

    assert cadre is not None
    assert cadre["incoherences"] == 0
    assert 0.0 <= cadre["part_indecision"] <= 1.0


def test_la_comparaison_aux_references_conclut_sur_la_memoire() -> None:

    frame, schema = _jeu_statique()
    resultat = _automate(
        frame, schema, "y", [], OPTIONS, REGLAGES
    )
    references = resultat["references"]

    assert 0.0 <= references["classe_majoritaire"] <= 1.0
    assert isinstance(references["memoire_justifiee"], bool)
    if not references["memoire_justifiee"]:
        assert any("MEMOIRE D'ETAT" in a for a in resultat["warnings"])


def test_une_cible_a_trois_valeurs_exige_une_classe_positive() -> None:
    import numpy as np
    import pandas as pd


    rng = np.random.default_rng(3)
    n = 200
    x = rng.uniform(0.0, 10.0, n)
    frame = pd.DataFrame({"x1": x, "x2": x * 2, "y": (x // 4).astype(int)})
    with pytest.raises(AnalysisError) as exc:
        _automate(frame, _schema("x1", "x2"), "y", [], {"mode": "statique"}, REGLAGES)
    assert "positive_class" in exc.value.message


def test_les_bornes_refusent_des_parametres_absurdes() -> None:
    from aiw.analysis.automaton import holdout_bound, occam_budget

    with pytest.raises(AnalysisError):
        occam_budget(0, 0.1, 0.05)
    with pytest.raises(AnalysisError):
        occam_budget(100, 0.1, 1.5)
    with pytest.raises(AnalysisError):
        holdout_bound(0, 0.05)


# --------------------------------------------------- figures et rapport


def test_les_figures_de_l_automate_sont_disposees_sans_hasard() -> None:
    """La disposition du diagramme se calcule : niveau BFS et rang canonique.

    Un placement tire au sort donnerait deux dessins differents pour le meme
    automate, et le lecteur croirait a deux modeles.
    """
    from aiw.analysis.automaton_figures import automaton_figures

    frame, schema = _jeu_statique(n=200)
    resultat = _automate(frame, schema, "y", [], OPTIONS, REGLAGES)

    premier = automaton_figures(resultat, "clair")
    second = automaton_figures(resultat, "clair")
    assert set(premier) >= {"trace", "diagramme", "occupation", "references"}
    assert premier["diagramme"].to_json() == second["diagramme"].to_json()


def test_le_rapport_de_l_automate_ouvre_sur_l_encadrement() -> None:
    """L'encadrement d'abord : plus honnete qu'un taux de bonne classification."""
    from aiw.analysis.report import Document, Rubriques, rapporter_automate

    frame, schema = _jeu_statique(n=200)
    resultat = _automate(frame, schema, "y", [], OPTIONS, REGLAGES)
    document = Document(titre="automate")
    rapporter_automate(document, resultat, rubriques=Rubriques(), theme="auto", plotly_js="cdn")
    html = document.rendre()

    # L'encadrement ouvre le document, avant toute autre section.
    assert document.sections[0].titre.endswith("Synthese")
    assert "Synthese" in html
    assert "Garanties" in html
    # Les trois nombres du plafond d'Occam, meme quand il n'autorise rien.
    # Sans apostrophe dans les libelles cherches : le rendu des tableaux echappe
    # le HTML, et « d'Occam » y devient « d&#x27;Occam ».
    for libelle in ("m autorise par Occam", "L_Sigma", "m retenu comme plafond"):
        assert libelle in html
    # La forme canonique est la reference du modele : elle figure au document.
    assert resultat["retenu"]["model_hash"] in html


# L'outil `analysis_automaton` a ete retire avec la refonte : les trois regimes
# exportes, le resume porteur des garanties et l'etape de plan sont verifies
# dans `test_analysis_automaton_refonte.py`.
