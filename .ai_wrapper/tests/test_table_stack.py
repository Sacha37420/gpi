"""Empilement de tables texte (`workspace_stack_tables`).

Le controleur ne transforme aucune valeur : ces tests verifient qu'il recopie
les lignes telles quelles, qu'il refuse ce qui ne s'empile pas proprement en le
citant, et que l'ecriture reverifie les empreintes de l'apercu.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from aiw.controllers.tables import TableStackController
from aiw.errors import DocumentError, PathOutsideWorkspace
from aiw.security import WorkspaceGuard

ENTETE_DRIAS = """#-----------------------------------------------------------------
# Date d'extraction : {date}
#-----------------------------------------------------------------
# Modele     : Q50
# Niveaux de rechauffement :
#     {niveau} : Niveau de rechauffement
# Format des enregistrements
# Point;Latitude;Longitude;Niveau;NORTR_yr;
#-----------------------------------------------------------------
"""


def _drias(
    workspace: Path, nom: str, lignes: list[str], *, date: str = "30/09", niveau: str = "GWL15"
) -> str:
    contenu = ENTETE_DRIAS.format(date=date, niveau=niveau) + "\n".join(lignes) + "\n"
    (workspace / nom).write_text(contenu, encoding="latin-1")
    return nom


@pytest.fixture
def tables(guard: WorkspaceGuard) -> TableStackController:
    return TableStackController(guard)


def _empiler_drias(tables: TableStackController, sources: list[str], **kwargs):
    return tables.preview_stack(
        sources,
        "fusion.csv",
        entete="apres_marqueur",
        marqueur_entete="Format des enregistrements",
        **kwargs,
    )


def test_empile_des_tranches_drias_sans_toucher_aux_valeurs(
    tables: TableStackController, workspace: Path
) -> None:
    a = _drias(workspace, "a.txt", ["139;41.3373;9.1495;GWL15;68.2;", "281;41.4149;9.0628;GWL15;66.5;"])
    b = _drias(workspace, "b.txt", ["8042;45.5327;-1.095;GWL15;10.7;"], date="01/10")

    preview = _empiler_drias(tables, [a, b], cle="Point")
    result = tables.apply_stack(preview)

    ecrit = (workspace / "fusion.csv").read_text(encoding="utf-8").splitlines()
    assert ecrit == [
        "Point;Latitude;Longitude;Niveau;NORTR_yr",
        "139;41.3373;9.1495;GWL15;68.2",
        "281;41.4149;9.0628;GWL15;66.5",
        "8042;45.5327;-1.095;GWL15;10.7",
    ]
    assert result["lignes"] == 3
    assert result["par_fichier"] == {"a.txt": 2, "b.txt": 1}
    assert result["backup"] is None


def test_l_apercu_montre_les_ecarts_de_commentaires_sans_refuser(
    tables: TableStackController, workspace: Path
) -> None:
    a = _drias(workspace, "a.txt", ["1;0;0;GWL15;1"])
    b = _drias(workspace, "b.txt", ["2;0;0;GWL20;1"], niveau="GWL20")

    preview = _empiler_drias(tables, [a, b])

    assert "GWL20" in preview.body
    assert any("ecart" in valeur for _, valeur in preview.details)


def test_doublon_sur_la_cle_refuse_en_le_citant(tables: TableStackController, workspace: Path) -> None:
    a = _drias(workspace, "a.txt", ["139;0;0;GWL15;1"])
    b = _drias(workspace, "b.txt", ["139;0;0;GWL15;2"])

    with pytest.raises(DocumentError, match="Point=139 dans a.txt et b.txt"):
        _empiler_drias(tables, [a, b], cle="Point")


def test_cle_inconnue_liste_les_colonnes_reelles(tables: TableStackController, workspace: Path) -> None:
    a = _drias(workspace, "a.txt", ["1;0;0;GWL15;1"])
    b = _drias(workspace, "b.txt", ["2;0;0;GWL15;1"])

    with pytest.raises(DocumentError, match="Colonnes reelles : Point, Latitude"):
        _empiler_drias(tables, [a, b], cle="point_id")


def test_entetes_differents_refuses(tables: TableStackController, workspace: Path) -> None:
    (workspace / "a.csv").write_text("x;y\n1;2\n", encoding="utf-8")
    (workspace / "b.csv").write_text("x;z\n3;4\n", encoding="utf-8")

    with pytest.raises(DocumentError, match="En-tetes differents"):
        tables.preview_stack(["a.csv", "b.csv"], "fusion.csv")


def test_ligne_au_mauvais_nombre_de_champs_refusee(tables: TableStackController, workspace: Path) -> None:
    (workspace / "a.csv").write_text("x;y\n1;2\n", encoding="utf-8")
    (workspace / "b.csv").write_text("x;y\n3;4;5\n", encoding="utf-8")

    with pytest.raises(DocumentError, match="b.csv, ligne de donnees 1 : 3 champs au lieu de 2"):
        tables.preview_stack(["a.csv", "b.csv"], "fusion.csv")


def test_marqueur_introuvable_refuse(tables: TableStackController, workspace: Path) -> None:
    (workspace / "a.csv").write_text("# rien\n1;2\n", encoding="utf-8")
    (workspace / "b.csv").write_text("# rien\n3;4\n", encoding="utf-8")

    with pytest.raises(DocumentError, match="Format des enregistrements"):
        tables.preview_stack(
            ["a.csv", "b.csv"],
            "fusion.csv",
            entete="apres_marqueur",
            marqueur_entete="Format des enregistrements",
        )


def test_sans_entete_le_premier_nombre_de_champs_fait_reference(
    tables: TableStackController, workspace: Path
) -> None:
    (workspace / "a.csv").write_text("1;2\n", encoding="utf-8")
    (workspace / "b.csv").write_text("3;4\n", encoding="utf-8")

    tables.apply_stack(tables.preview_stack(["a.csv", "b.csv"], "fusion.csv", entete="aucune"))

    assert (workspace / "fusion.csv").read_text(encoding="utf-8") == "1;2\n3;4\n"


def test_la_sortie_ne_peut_pas_etre_une_source(tables: TableStackController, workspace: Path) -> None:
    (workspace / "a.csv").write_text("x\n1\n", encoding="utf-8")
    (workspace / "b.csv").write_text("x\n2\n", encoding="utf-8")

    with pytest.raises(DocumentError, match="l'une des sources"):
        tables.preview_stack(["a.csv", "b.csv"], "a.csv")


def test_une_seule_source_refusee(tables: TableStackController, workspace: Path) -> None:
    (workspace / "a.csv").write_text("x\n1\n", encoding="utf-8")

    with pytest.raises(DocumentError, match="entre 2 et"):
        tables.preview_stack(["a.csv"], "fusion.csv")


def test_extension_non_tabulaire_refusee(tables: TableStackController, workspace: Path) -> None:
    (workspace / "a.csv").write_text("x\n1\n", encoding="utf-8")
    (workspace / "b.json").write_text("{}", encoding="utf-8")

    with pytest.raises(DocumentError, match="extension"):
        tables.preview_stack(["a.csv", "b.json"], "fusion.csv")


def test_source_hors_du_dossier_autorise_refusee(
    tables: TableStackController, workspace: Path, outside: Path
) -> None:
    (workspace / "a.csv").write_text("x\n1\n", encoding="utf-8")
    (outside / "b.csv").write_text("x\n2\n", encoding="utf-8")

    with pytest.raises(PathOutsideWorkspace):
        tables.preview_stack(["a.csv", str(outside / "b.csv")], "fusion.csv")


def test_source_modifiee_apres_l_apercu_annule_l_ecriture(
    tables: TableStackController, workspace: Path
) -> None:
    (workspace / "a.csv").write_text("x\n1\n", encoding="utf-8")
    (workspace / "b.csv").write_text("x\n2\n", encoding="utf-8")
    preview = tables.preview_stack(["a.csv", "b.csv"], "fusion.csv")

    (workspace / "b.csv").write_text("x\n99\n", encoding="utf-8")

    with pytest.raises(DocumentError, match="a change depuis l'apercu"):
        tables.apply_stack(preview)
    assert not (workspace / "fusion.csv").exists()


def test_une_sortie_existante_est_sauvegardee_avant_remplacement(
    tables: TableStackController, workspace: Path
) -> None:
    (workspace / "a.csv").write_text("x\n1\n", encoding="utf-8")
    (workspace / "b.csv").write_text("x\n2\n", encoding="utf-8")
    (workspace / "fusion.csv").write_text("ancien\n", encoding="utf-8")

    preview = tables.preview_stack(["a.csv", "b.csv"], "fusion.csv")
    result = tables.apply_stack(preview)

    assert preview.action.startswith("REMPLACER")
    assert result["backup"] is not None
    assert (workspace / "fusion.csv").read_text(encoding="utf-8") == "x\n1\n2\n"


def test_encodage_latin1_detecte_et_rendu(tables: TableStackController, workspace: Path) -> None:
    (workspace / "a.csv").write_bytes("lieu\nCréteil\n".encode("latin-1"))
    (workspace / "b.csv").write_text("lieu\nÉvry\n", encoding="utf-8")

    result = tables.apply_stack(tables.preview_stack(["a.csv", "b.csv"], "fusion.csv"))

    assert result["encodages"] == {"a.csv": "cp1252", "b.csv": "utf-8"}
    assert (workspace / "fusion.csv").read_text(encoding="utf-8") == "lieu\nCréteil\nÉvry\n"
