"""
Tests de la carte inverse « colonne de saisie -> sorties » et du choix des
kinds à recalculer (to_do_recalcul.md §6.2 et §7, lots 4 et 5).

Les deux lectures de base de `KindErrorResolver` (les trois tables de méthode,
le graphe de dépendances) sont remplacées par des doublures en mémoire ; tout
le reste du chemin est le code réel — la fermeture transitive, le mapping de
sortie, l'inversion, le point fixe sur les colonnes partagées. Ce n'est pas une
preuve en base, mais c'est la logique entière.

Ce qui est gardé, et pourquoi :

1. **La remontée est transitive.** Une colonne de saisie lue par une cellule
   intermédiaire, jamais exposée en sortie, doit tout de même désigner
   l'indicateur qui en dépend. Un graphe à un seul niveau laisserait passer
   l'essentiel des formules réelles.
2. **Une saisie que rien ne lit ne déclenche rien.** C'est le gain visé par le
   §7 ; c'est aussi le résultat qu'un bug rendrait silencieusement faux (en
   recalculant trop, donc sans symptôme).
3. **Une sortie partagée tire tous ses écrivains, jusqu'au point fixe.** La
   divergence de la Phase 4 venait de là : le dernier kind exécuté gagne.
4. **Le doute recalcule.** Analyse en échec, ou kind sans aucune sortie : le
   kind est retenu, jamais écarté. C'est l'invariant le plus important du
   fichier — s'en tromper laisse un indicateur périmé à l'écran.
5. **Les cycles ne font pas tomber la lecture.** `topological_sort` les
   rejette ; ici on les traverse, comme `_closure`, parce qu'un kind mal
   importé ne doit pas empêcher une saisie.

Exécution, depuis `backend/` :
    python run_pure_tests.py pyabcd.api.v1.Excel.test_dependances_inverses
"""

import unittest

from . import dependances_inverses as di
from . import error_dependencies as ed
from . import kind_analysis_cache


def _input(ref, nom):
    return ref, {"excel_simple_name": ref, "name": nom}


def _ref(cellule):
    """Une formule qui ne fait que lire une cellule — assez pour une dépendance."""
    return {"function": "SUM", "arguments": [cellule]}


#: kind 1 — « surface » traverse une cellule intermédiaire avant l'indicateur
#:   « Score ». « Commentaire » existe dans la table des inputs mais aucune
#:   formule ne la cite : c'est le champ libre du §7.
#: kind 2 — écrit le MÊME indicateur « Score » que le kind 1 (colonne de sortie
#:   partagée), depuis une autre saisie.
#: kind 3 — indépendant des deux autres.
#: kind 4 — deux cellules qui se référencent l'une l'autre (cycle).
#: kind 5 — aucune sortie du tout.
KINDS = {
    1: {
        "inputs": dict([_input("sheet_Inputs!A2", "Surface"),
                        _input("sheet_Inputs!Z9", "Commentaire")]),
        "datas": {"sheet_Data!C1": {"excel_simple_name": "sheet_Data!C1"}},
        "indicators": {"sheet_Ind!I1": {"excel_simple_name": "sheet_Ind!I1", "name": "Score"}},
        "calculs": {"sheet_Data!C1": _ref("sheet_Inputs!A2"),
                    "sheet_Ind!I1": _ref("sheet_Data!C1")},
        "deps": {"sheet_Data!C1": set(), "sheet_Ind!I1": {"sheet_Data!C1"}},
    },
    2: {
        "inputs": dict([_input("sheet_Inputs!A3", "Hauteur")]),
        "datas": {},
        "indicators": {"sheet_Ind!I1": {"excel_simple_name": "sheet_Ind!I1", "name": "Score"}},
        "calculs": {"sheet_Ind!I1": _ref("sheet_Inputs!A3")},
        "deps": {"sheet_Ind!I1": set()},
    },
    3: {
        "inputs": dict([_input("sheet_Inputs!A4", "Epaisseur")]),
        "datas": {},
        "indicators": {"sheet_Ind!I2": {"excel_simple_name": "sheet_Ind!I2", "name": "Autre"}},
        "calculs": {"sheet_Ind!I2": _ref("sheet_Inputs!A4")},
        "deps": {"sheet_Ind!I2": set()},
    },
    4: {
        "inputs": dict([_input("sheet_Inputs!A5", "Boucle")]),
        "datas": {"sheet_Data!D1": {"excel_simple_name": "sheet_Data!D1"},
                  "sheet_Data!D2": {"excel_simple_name": "sheet_Data!D2"}},
        "indicators": {"sheet_Ind!I3": {"excel_simple_name": "sheet_Ind!I3", "name": "Cyclique"}},
        "calculs": {"sheet_Data!D1": _ref("sheet_Data!D2"),
                    "sheet_Data!D2": _ref("sheet_Inputs!A5"),
                    "sheet_Ind!I3": _ref("sheet_Data!D1")},
        # D1 <-> D2 : `topological_sort` lèverait, la lecture doit tenir.
        "deps": {"sheet_Data!D1": {"sheet_Data!D2"}, "sheet_Data!D2": {"sheet_Data!D1"},
                 "sheet_Ind!I3": {"sheet_Data!D1"}},
    },
    5: {"inputs": {}, "datas": {}, "indicators": {}, "calculs": {}, "deps": {}},
}

KIND_ILLISIBLE = 99


def _tables(kind_id):
    if kind_id == KIND_ILLISIBLE:
        raise RuntimeError("tables de méthode illisibles")
    k = KINDS[kind_id]
    return {"inputs": k["inputs"], "datas": k["datas"], "indicators": k["indicators"]}


def _graphe(kind_id):
    if kind_id == KIND_ILLISIBLE:
        raise RuntimeError("graphe illisible")
    k = KINDS[kind_id]
    return {
        cellule: {"calculation": calc, "deps": set(k["deps"].get(cellule, ())),
                  "source": "indicator" if cellule in k["indicators"] else "data",
                  "row": {}}
        for cellule, calc in k["calculs"].items()
    }


class BaseDoublee(unittest.TestCase):
    """Les doublures posées, et la mémoire du cache vidée entre deux tests."""

    def setUp(self):
        self._originaux = (ed._load_tables, ed.build_dependency_graph)
        ed._load_tables, ed.build_dependency_graph = _tables, _graphe
        kind_analysis_cache.invalider()  # la carte est mémorisée par kind
        self.addCleanup(self._rendre)

    def _rendre(self):
        ed._load_tables, ed.build_dependency_graph = self._originaux
        kind_analysis_cache.invalider()


class LaCarteInverse(BaseDoublee):

    def test_la_remontee_est_transitive(self):
        carte = di.carte(1)
        self.assertEqual(carte["sorties_par_input"].get("surface"),
                         {("indicator", "score")},
                         "« surface » doit mener à l'indicateur à travers la "
                         "cellule intermédiaire")
        self.assertEqual(carte["sorties"], {("indicator", "score")})

    def test_une_cellule_intermediaire_n_est_pas_une_sortie(self):
        self.assertNotIn("sheet_Data!C1",
                         [cellule for _cible, cellule in di.carte(1)["sorties"]])

    def test_une_colonne_que_rien_ne_lit_est_absente(self):
        self.assertIsNone(di.carte(1)["sorties_par_input"].get("commentaire"))

    def test_un_cycle_ne_fait_pas_tomber_la_lecture(self):
        self.assertEqual(di.carte(4)["sorties_par_input"].get("boucle"),
                         {("indicator", "cyclique")})

    def test_la_carte_est_memorisee_par_kind(self):
        appels = []

        def _graphe_compte(kind_id):
            appels.append(kind_id)
            return _graphe(kind_id)

        ed.build_dependency_graph = _graphe_compte
        di.carte(3)
        di.carte(3)
        self.assertEqual(appels, [3], "une seule construction pour deux demandes")
        kind_analysis_cache.invalider(3)
        di.carte(3)
        self.assertEqual(appels, [3, 3], "un réimport la refait")


class LesKindsATraiter(BaseDoublee):

    def test_seul_le_lecteur_de_la_colonne_est_retenu(self):
        self.assertEqual(di.kinds_touches([1, 2, 3], {"epaisseur"}), ([3], []))

    def test_deux_colonnes_sans_sortie_partagee(self):
        # « hauteur » ne conviendrait pas ici : son kind partage une sortie,
        # cf. test_une_sortie_partagee_tire_tous_ses_ecrivains.
        self.assertEqual(di.kinds_touches([1, 2, 3, 4], {"epaisseur", "boucle"}),
                         ([3, 4], []))

    def test_une_colonne_que_rien_ne_lit_ne_declenche_rien(self):
        self.assertEqual(di.kinds_touches([1, 2, 3], {"commentaire"}), ([], []))

    def test_aucune_colonne_ne_declenche_rien(self):
        self.assertEqual(di.kinds_touches([1, 2, 3], set()), ([], []))

    def test_un_kind_hors_du_groupe_n_est_jamais_ajoute(self):
        self.assertEqual(di.kinds_touches([3], {"surface"}), ([], []))

    def test_une_sortie_partagee_tire_tous_ses_ecrivains(self):
        # Le kind 2 ne lit pas « surface » : il est pourtant recalculé, parce
        # qu'il écrit le même indicateur que le kind 1 et que le dernier
        # exécuté gagne (divergence de la Phase 4).
        kinds, reserves = di.kinds_touches([1, 2, 3], {"surface"})
        self.assertEqual(kinds, [1, 2])
        self.assertEqual(len(reserves), 1, "l'élargissement est dit, pas silencieux")
        self.assertIn("kind_id=2", reserves[0])

    def test_l_inventaire_retrouve_les_colonnes_partagees(self):
        self.assertEqual(di.colonnes_de_sortie_partagees([1, 2, 3]),
                         {("indicator", "score"): [1, 2]})

    def test_une_analyse_en_echec_fait_recalculer_le_kind(self):
        kinds, reserves = di.kinds_touches([3, KIND_ILLISIBLE], {"epaisseur"})
        self.assertEqual(kinds, [3, KIND_ILLISIBLE])
        self.assertTrue(any(f"kind_id={KIND_ILLISIBLE}" in r for r in reserves))

    def test_un_kind_sans_sortie_est_retenu(self):
        # Des tables vides ne doivent jamais se lire comme « rien ne dépend de
        # cette colonne » : la première hypothèse coûte du temps, la seconde
        # laisse un indicateur périmé à l'écran.
        kinds, reserves = di.kinds_touches([5], {"surface"})
        self.assertEqual(kinds, [5])
        self.assertTrue(any("kind_id=5" in r for r in reserves))

    def test_un_kind_cyclique_est_traite_normalement(self):
        self.assertEqual(di.kinds_touches([4], {"boucle"}), ([4], []))
