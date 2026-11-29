"""`dialog_proc._figures_du_graphe` : traduction pure d'un graphe déjà
positionné en primitives de dessin -- sans `tkinter`, donc sans affichage.

`_canvas_graphe` (qui, lui, importe `tkinter` et ouvre un vrai widget) n'est
pas testé ici, au même titre qu'aucun test existant n'ouvre `_tk_approval`
avec un affichage réel (voir `test_dialog_proc_encoding.py`) : la fenêtre
elle-même exige un serveur graphique que la suite ne suppose pas disponible.
Ce que ces tests verrouillent est ce que `_canvas_graphe` consomme -- si la
traduction est correcte, le dessin ne fait que rejouer des coordonnées déjà
bonnes.
"""

from __future__ import annotations

from typing import Any

from aiw.approval.dialog_proc import _figures_du_graphe


def _noeud(**kwargs: Any) -> dict[str, Any]:
    base = {"id": "n", "forme": "action", "lignes": ["texte"], "x": 10.0, "y": 20.0,
            "largeur": 190.0, "hauteur": 54.0}
    base.update(kwargs)
    return base


def test_graphe_vide_ne_produit_aucune_figure() -> None:
    assert _figures_du_graphe({}) == []
    assert _figures_du_graphe({"noeuds": [], "aretes": []}) == []


def test_un_noeud_produit_un_rectangle_et_un_texte() -> None:
    figures = _figures_du_graphe({"noeuds": [_noeud()], "aretes": []})
    kinds = [f["kind"] for f in figures]
    assert kinds.count("rect") == 1
    assert kinds.count("texte_noeud") == 1

    rect = next(f for f in figures if f["kind"] == "rect")
    assert (rect["x0"], rect["y0"], rect["x1"], rect["y1"]) == (10.0, 20.0, 200.0, 74.0)

    texte = next(f for f in figures if f["kind"] == "texte_noeud")
    assert texte["text"] == "texte"
    assert texte["x"] == 10.0 + 190.0 / 2
    assert texte["y"] == 20.0 + 54.0 / 2


def test_les_lignes_d_un_noeud_sont_jointes_par_un_saut_de_ligne() -> None:
    figures = _figures_du_graphe({"noeuds": [_noeud(lignes=["premiere", "seconde"])], "aretes": []})
    texte = next(f for f in figures if f["kind"] == "texte_noeud")
    assert texte["text"] == "premiere\nseconde"


def test_un_noeud_sans_coordonnee_numerique_est_ignore_sans_lever() -> None:
    figures = _figures_du_graphe({"noeuds": [_noeud(x="pas un nombre")], "aretes": []})
    assert figures == []


def test_un_noeud_sans_forme_connue_retombe_sur_la_couleur_action() -> None:
    # Aucune exception attendue meme pour une forme absente du catalogue --
    # cette fonction ne valide pas la forme, `flow.check_flow_shape` l'a deja
    # fait cote serveur : elle ne fait que choisir une couleur de repli.
    figures = _figures_du_graphe({"noeuds": [_noeud(forme="inconnue")], "aretes": []})
    assert any(f["kind"] == "rect" for f in figures)


def test_une_arete_produit_une_ligne_a_partir_de_ses_points() -> None:
    arete = {"libelle": "", "points": [[0.0, 0.0], [0.0, 50.0], [100.0, 50.0], [100.0, 100.0]]}
    figures = _figures_du_graphe({"noeuds": [], "aretes": [arete]})
    assert figures == [{"kind": "ligne", "points": [0.0, 0.0, 0.0, 50.0, 100.0, 50.0, 100.0, 100.0]}]


def test_une_arete_avec_libelle_ajoute_un_texte_a_son_milieu() -> None:
    arete = {"libelle": "34968 -> 34912", "points": [[0.0, 0.0], [10.0, 10.0]]}
    figures = _figures_du_graphe({"noeuds": [], "aretes": [arete]})
    textes = [f for f in figures if f["kind"] == "texte_arete"]
    assert len(textes) == 1
    assert textes[0]["text"] == "34968 -> 34912"


def test_une_arete_avec_moins_de_deux_points_est_ignoree() -> None:
    figures = _figures_du_graphe({"noeuds": [], "aretes": [{"libelle": "x", "points": [[0.0, 0.0]]}]})
    assert figures == []
