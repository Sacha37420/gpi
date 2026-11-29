"""`ApprovalRequest.graphe` (arbitrage n°4, to_do de refonte cartographique) :
le champ ajouté pour porter la disposition d'un graphe de chantier, en plus du
texte qui reste seul à faire foi.

Ces tests portent uniquement sur `ApprovalRequest`/`to_payload()` — la
disposition elle-même est testée dans `test_mapping_refonte_chantier_graphe.py`
et le dessin dans `test_dialog_proc_graphe.py`.
"""

from __future__ import annotations

from aiw.approval.types import KIND_EXCEL, KIND_MAPPING, ApprovalRequest


def test_graphe_est_absent_par_defaut_pour_une_famille_qui_n_en_a_pas() -> None:
    """Excel, Word... ne déclarent jamais de graphe : le défaut ne doit rien
    changer à leur fenêtre."""
    requete = ApprovalRequest(kind=KIND_EXCEL, action="Écrire 3 cellules")
    assert requete.graphe is None
    assert requete.to_payload(timeout_seconds=60, allow_session=True)["graphe"] is None


def test_graphe_traverse_to_payload_sans_transformation() -> None:
    disposition = {"largeur": 400.0, "hauteur": 200.0, "noeuds": [], "aretes": []}
    requete = ApprovalRequest(kind=KIND_MAPPING, action="Exécuter le chantier", graphe=disposition)
    payload = requete.to_payload(timeout_seconds=60, allow_session=True)
    assert payload["graphe"] == disposition


def test_graphe_n_apparait_pas_dans_les_parametres_journalises() -> None:
    """Comme `body` : le journal d'audit enregistre la décision, pas l'aperçu.
    Un graphe peut porter des dizaines de libellés, et ce n'est pas ce que
    l'audit doit rejouer."""
    disposition = {"largeur": 400.0, "hauteur": 200.0, "noeuds": [{"id": "x"}], "aretes": []}
    requete = ApprovalRequest(kind=KIND_MAPPING, action="Exécuter le chantier", graphe=disposition)
    assert "graphe" not in requete.log_params()
