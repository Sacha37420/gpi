"""Le budget d'un cadre : ce qui tient, ce qui deborde, et ce qu'on dit quand on
ne sait pas.

Comme pour le lecteur, **aucune police du systeme n'est lue** : les polices sont
fabriquees par le test, avec des chasses connues, ce qui rend les attendus
exacts au lieu d'approximatifs.

Le test qui compte le plus est `test_un_budget_sans_geometrie_ne_rend_aucun_nombre` :
c'est lui qui garde la regle « une largeur inconnue n'est pas une largeur de
zero ».
"""

from __future__ import annotations

from pathlib import Path

import pytest
from tests.test_typo_metrique import fabriquer_police

from aiw.typo import Police, points_en_emu, pouces_en_emu
from aiw.typo.budget import (
    MARGES_DEFAUT_EMU,
    Boite,
    Mesureur,
    budget_de_cadre,
    budget_indisponible,
    corps_maximal,
    decouper,
    depassements,
)


@pytest.fixture
def police_reguliere(tmp_path: Path) -> Police:
    """Une police ou chaque caractere fait exactement un demi-em.

    Des chasses egales rendent les attendus calculables a la main : a 20 points,
    chaque signe fait 10 points, donc 127 000 EMU pour treize signes.
    """
    lettres = "abcdefghijklmnopqrstuvwxyz -/"
    fichier = fabriquer_police(
        tmp_path / "reguliere.ttf",
        famille="Reguliere",
        chasses=dict.fromkeys(lettres, 1024),
        ascender=1638,
        descender=-410,
        line_gap=0,
    )
    return Police(fichier)


def _boite(largeur_pouces: float, hauteur_pouces: float, **kwargs: object) -> Boite:
    return Boite(
        largeur_emu=pouces_en_emu(largeur_pouces),
        hauteur_emu=pouces_en_emu(hauteur_pouces),
        **kwargs,  # type: ignore[arg-type]
    )


# ------------------------------------------------------------------ la boite


def test_les_marges_sont_deduites_de_la_largeur_utile() -> None:
    boite = _boite(10.0, 5.0)
    assert boite.largeur_utile_emu == pouces_en_emu(10.0) - 2 * 91_440
    assert boite.hauteur_utile_emu == pouces_en_emu(5.0) - 2 * 45_720


def test_les_marges_par_defaut_sont_annoncees_comme_supposees() -> None:
    """Le piege du « DEFAUT CODE » : 91 440 est plausible, donc dangereux.

    python-pptx rend cette valeur sans avoir consulte le masque. Ici elle est
    rendue aussi, mais **accompagnee de son origine** : l'appelant sait qu'on a
    suppose. C'est toute la difference entre un defaut et un mensonge poli.
    """
    boite = _boite(10.0, 5.0)
    assert boite.marges_origine == "defaut_declare"
    assert boite.marges_emu == MARGES_DEFAUT_EMU
    budget = budget_de_cadre(boite, Mesureur("Absente"), 20.0)
    assert any("Marges internes non lues" in h for h in budget["hypotheses"])


def test_des_marges_lues_ne_declenchent_aucune_hypothese() -> None:
    boite = _boite(
        10.0,
        5.0,
        marges_emu={"gauche": 0, "droite": 0, "haute": 0, "basse": 0},
        marges_origine="lues",
    )
    budget = budget_de_cadre(boite, Mesureur("Absente"), 20.0)
    assert not any("Marges internes" in h for h in budget["hypotheses"])
    assert boite.largeur_utile_emu == pouces_en_emu(10.0)


def test_une_origine_de_marges_inconnue_est_refusee() -> None:
    with pytest.raises(ValueError, match="marges_origine"):
        _boite(10.0, 5.0, marges_origine="inventee")


@pytest.mark.parametrize(
    ("ajustement", "attendu"),
    [
        ("aucun", "sortira du cadre"),
        ("forme_s_adapte", "recouvrir ses voisines"),
        ("texte_se_reduit", "prochaine edition"),
        (None, "non resolu"),
    ],
)
def test_la_consequence_d_un_depassement_depend_de_l_ajustement(
    ajustement: str | None, attendu: str
) -> None:
    """La meme liste de debordements ne veut pas dire la meme chose."""
    boite = _boite(10.0, 5.0, ajustement_automatique=ajustement)
    assert attendu in boite.consequence_du_depassement


# ------------------------------------------------------------------ le budget


def test_le_budget_compte_les_lignes_depuis_la_police(police_reguliere: Police) -> None:
    """hhea rend (1638 + 410) / 2048 = 1,0 exactement : un corps = une ligne."""
    mesureur = Mesureur("Reguliere", police_reguliere)
    facteur, origine = mesureur.facteur_hauteur_de_ligne()
    assert facteur == pytest.approx(1.0)
    assert origine == "police"

    # Hauteur utile de 2 pouces = 144 pt ; a 20 pt la ligne, 7 lignes tiennent.
    boite = _boite(10.0, 2.0 + 2 * 0.05)
    budget = budget_de_cadre(boite, mesureur, 20.0)
    assert budget["regime"] == "exact"
    assert budget["lignes_tenables"] == 7


def test_sans_police_le_budget_bascule_en_estime_et_le_dit() -> None:
    budget = budget_de_cadre(_boite(10.0, 5.0), Mesureur("PoliceAbsente"), 20.0)
    assert budget["regime"] == "estime"
    assert budget["origine"] == "chasses_generiques"
    assert budget["incertitude_relative_pct"] == 40.37
    assert budget["police_employee"] is None
    assert "40 %" in budget["mention"]
    assert any("Hauteur de ligne prise a 1,2" in h for h in budget["hypotheses"])


def test_le_budget_rend_sa_chaine_de_reference(police_reguliere: Police) -> None:
    """« 45 signes » ne se verifie pas sans savoir sur quoi la chasse a ete calibree."""
    budget = budget_de_cadre(_boite(10.0, 5.0), Mesureur("R", police_reguliere), 20.0)
    assert budget["chaine_de_reference"]
    assert budget["signes_par_ligne"] > 0


def test_un_budget_sans_geometrie_ne_rend_aucun_nombre() -> None:
    """La regle qui prime : une largeur inconnue n'est pas une largeur de zero.

    Pas d'ordre de grandeur, pas de « a peu pres quarante ». Ce qui est rendu a
    la place doit permettre d'agir : ce qui manque, et par ou passer.
    """
    budget = budget_de_cadre(None, Mesureur("Absente"), 20.0)
    assert budget["regime"] == "indisponible"
    assert budget["lignes_tenables"] is None
    assert budget["signes_par_ligne"] is None
    assert budget["signes_tenables"] is None
    assert budget["boite_utile"] is None
    assert budget["non_resolu"], "un null sans motif se lit comme une panne"
    assert len(budget["que_faire"]) >= 2


def test_une_boite_de_largeur_nulle_est_indisponible_et_non_zero() -> None:
    boite = Boite(largeur_emu=0, hauteur_emu=pouces_en_emu(5.0))
    assert budget_de_cadre(boite, Mesureur("A"), 20.0)["regime"] == "indisponible"


def test_le_repli_et_la_comparaison_relative_sont_transmis() -> None:
    """Les rapports geometriques restent vrais sans aucune metrique."""
    budget = budget_indisponible(
        Mesureur("A"),
        20.0,
        motifs=["geometrie non resolvable"],
        comparaison_relative=[{"idx": 0, "part_de_la_largeur_pct": 91.4}],
    )
    assert budget["comparaison_relative"][0]["part_de_la_largeur_pct"] == 91.4


# ------------------------------------------------------------------ le decoupage


def test_le_decoupage_coupe_au_trait_d_union(police_reguliere: Police) -> None:
    mesureur = Mesureur("R", police_reguliere)
    # A 20 pt, chaque signe fait 10 pt ; une largeur utile de 6 signes force la
    # coupure a l'interieur du mot compose.
    coupe = decouper("aaa-bbbbbb", points_en_emu(60.0), mesureur, 20.0)
    assert coupe["lignes"][0].endswith("-"), "le trait d'union reste sur sa ligne"
    assert len(coupe["lignes"]) >= 2


def test_le_decoupage_ne_fabrique_aucun_espace(police_reguliere: Police) -> None:
    """Recoller les lignes doit rendre le texte d'origine, au signe pres."""
    mesureur = Mesureur("R", police_reguliere)
    texte = "aaa-bbb ccc/ddd"
    coupe = decouper(texte, points_en_emu(60.0), mesureur, 20.0)
    recolle = ""
    for ligne in coupe["lignes"]:
        if recolle and not recolle.endswith(("-", "/")):
            recolle += " "
        recolle += ligne
    assert recolle == texte


def test_un_mot_plus_large_que_la_boite_deborde_et_se_signale(
    police_reguliere: Police,
) -> None:
    """Il n'est pas tranche : une cesure au milieu d'un identifiant technique le
    rendrait meconnaissable."""
    mesureur = Mesureur("R", police_reguliere)
    coupe = decouper("abcdefghij", points_en_emu(30.0), mesureur, 20.0)
    assert coupe["lignes"] == ["abcdefghij"]
    assert coupe["trop_larges"] == ["abcdefghij"]


def test_les_caracteres_absents_remontent_du_decoupage(tmp_path: Path) -> None:
    police = Police(fabriquer_police(tmp_path / "trou.ttf", chasses={"a": 1000}))
    coupe = decouper("a a", pouces_en_emu(5.0), Mesureur("T", police), 20.0)
    assert coupe["absents"] == [" "]


def test_l_espace_fine_insecable_ne_coupe_pas_et_survit(tmp_path: Path) -> None:
    """Le piege du francais, et il casse deux fois.

    `str.split()` traite U+202F comme un blanc ordinaire : il couperait la ligne
    exactement la ou la typographie francaise l'interdit -- avant `;` `:` `!`
    `?` `»` -- **et** remplacerait le caractere par une espace ordinaire au
    recollage. Le texte ressortirait modifie sans que rien ne le signale.
    """
    police = Police(
        fabriquer_police(
            tmp_path / "fr.ttf", chasses={"a": 1000, "b": 1000, " ": 300, "?": 500}
        )
    )
    mesureur = Mesureur("Fr", police)
    coupe = decouper("aaa ?", pouces_en_emu(5.0), mesureur, 20.0)
    assert coupe["lignes"] == ["aaa ?"], "l'espace fine ne doit pas couper"
    assert " " in coupe["lignes"][0], "elle doit survivre au decoupage"
    assert coupe["absents"] == []


def test_l_espace_insecable_ordinaire_ne_coupe_pas_non_plus(tmp_path: Path) -> None:
    police = Police(
        fabriquer_police(tmp_path / "nb.ttf", chasses={"a": 1000, " ": 500})
    )
    coupe = decouper("a a", pouces_en_emu(5.0), Mesureur("Nb", police), 20.0)
    assert coupe["lignes"] == ["a a"]


# ------------------------------------------------------------- les debordements


def test_les_debordements_sont_une_liste_jamais_un_booleen(
    police_reguliere: Police,
) -> None:
    mesureur = Mesureur("R", police_reguliere)
    boite = _boite(2.0, 0.6)
    trouves = depassements("a " * 200, boite, mesureur, 20.0, ou="diapositive 3 / idx 1")
    assert isinstance(trouves, list)
    assert trouves, "un texte manifestement trop long doit deborder"
    premier = trouves[0]
    assert premier["lignes_posees"] > premier["lignes_tenables"]
    assert premier["signes_poses"] > 0
    assert premier["depassement_emu"] > 0
    assert premier["regime"] == "exact"
    assert premier["ou"].startswith("diapositive 3")


def test_un_texte_qui_tient_ne_produit_aucun_debordement(
    police_reguliere: Police,
) -> None:
    mesureur = Mesureur("R", police_reguliere)
    assert depassements("abc", _boite(10.0, 5.0), mesureur, 20.0) == []


def test_le_texte_d_un_debordement_est_tronque(police_reguliere: Police) -> None:
    """La liste complete des textes n'apprendrait rien et pesrait sur la reponse."""
    mesureur = Mesureur("R", police_reguliere)
    trouves = depassements("a " * 300, _boite(2.0, 0.6), mesureur, 20.0)
    assert all(len(d["texte"]) <= 80 for d in trouves)


# ------------------------------------------------------------- le corps maximal


def test_le_corps_maximal_est_calcule_et_non_devine(police_reguliere: Police) -> None:
    """Ce qu'on propose a la place d'un fontScale : un corps qui se voit."""
    mesureur = Mesureur("R", police_reguliere)
    resultat = corps_maximal("abc abc", _boite(4.0, 1.0), mesureur)
    assert resultat["corps_max_points"] is not None
    assert "fontScale" in resultat["reserve"]
    # Le corps retenu tient, celui juste au-dessus ne tient plus.
    boite = _boite(4.0, 1.0)
    assert depassements("abc abc", boite, mesureur, resultat["corps_max_points"]) == []


def test_un_texte_trop_long_rend_un_corps_maximal_nul(police_reguliere: Police) -> None:
    """Le distinguer d'un probleme de corps : c'est un probleme de longueur."""
    mesureur = Mesureur("R", police_reguliere)
    resultat = corps_maximal("abcde " * 400, _boite(1.0, 0.3), mesureur)
    assert resultat["corps_max_points"] is None
    assert "longueur" in resultat["reserve"]


def test_aucun_font_scale_n_est_jamais_propose(police_reguliere: Police) -> None:
    """Introspection : le module ne doit exposer aucun moyen d'ecrire une echelle."""
    import aiw.typo.budget as module

    noms = [n for n in dir(module) if not n.startswith("_")]
    assert not [n for n in noms if "scale" in n.lower() or "autofit" in n.lower()]
