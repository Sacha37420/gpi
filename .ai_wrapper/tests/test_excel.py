"""Controleur Excel : cycle apercu / application, et refus de sortie de perimetre."""

from __future__ import annotations

from pathlib import Path

import pytest
from openpyxl import load_workbook

from aiw.config import Config
from aiw.controllers.excel import ExcelController
from aiw.errors import DocumentError, PathOutsideWorkspace
from aiw.security import WorkspaceGuard


@pytest.fixture
def excel(config: Config, guard: WorkspaceGuard) -> ExcelController:
    return ExcelController(config.excel, guard)


@pytest.fixture
def classeur(excel: ExcelController) -> str:
    excel.apply_create(excel.preview_create("suivi.xlsx", ["Donnees", "Synthese"]))
    excel.apply_write(
        excel.preview_write(
            "suivi.xlsx",
            "Donnees",
            "A1",
            [["Nom", "Quantite"], ["Vis", 10], ["Ecrou", 25]],
        )
    )
    return "suivi.xlsx"


def test_creation(excel: ExcelController, workspace: Path) -> None:
    preview = excel.preview_create("nouveau.xlsx", ["Feuille A"])
    assert "Creer" in preview.action
    result = excel.apply_create(preview)
    assert (workspace / "nouveau.xlsx").exists()
    assert result["sheets"] == ["Feuille A"]


def test_creation_signale_l_ecrasement(excel: ExcelController, classeur: str) -> None:
    preview = excel.preview_create(classeur, ["Vide"])
    assert "Remplacer" in preview.action
    assert any("perdu" in value for _, value in preview.details)


def test_lecture(excel: ExcelController, classeur: str) -> None:
    data = excel.read(classeur, "Donnees", "A1:B3")
    assert data["rows"][0] == ["Nom", "Quantite"]
    assert data["rows"][2] == ["Ecrou", 25]


def test_apercu_ecriture_montre_avant_apres(excel: ExcelController, classeur: str) -> None:
    preview = excel.preview_write(classeur, "Donnees", "B2", [[42]])
    assert "10" in preview.body and "42" in preview.body
    assert ("Cellules modifiees", "1") in preview.details


def test_ecriture_appliquee(excel: ExcelController, classeur: str, workspace: Path) -> None:
    excel.apply_write(excel.preview_write(classeur, "Donnees", "B2", [[42]]))
    workbook = load_workbook(workspace / classeur)
    assert workbook["Donnees"]["B2"].value == 42


def test_ecriture_refusee_si_le_fichier_a_change(
    excel: ExcelController, classeur: str, workspace: Path
) -> None:
    preview = excel.preview_write(classeur, "Donnees", "B2", [[42]])
    # Quelqu'un modifie le classeur pendant que l'utilisateur reflechit.
    workbook = load_workbook(workspace / classeur)
    workbook["Donnees"]["B3"] = 99
    workbook.save(workspace / classeur)
    with pytest.raises(DocumentError, match="a change depuis l'apercu"):
        excel.apply_write(preview)


def test_sauvegarde_avant_ecriture(excel: ExcelController, classeur: str) -> None:
    result = excel.apply_write(excel.preview_write(classeur, "Donnees", "B2", [[7]]))
    assert result["backup"] and result["backup"].startswith(".aiw-backups/")


def test_ajout_de_lignes(excel: ExcelController, classeur: str) -> None:
    result = excel.apply_append(excel.preview_append(classeur, "Donnees", [["Rondelle", 5]]))
    assert result["rows_appended"] == 1
    assert excel.read(classeur, "Donnees")["rows"][-1] == ["Rondelle", 5]


def test_lignes_de_largeur_inegale_refusees(excel: ExcelController, classeur: str) -> None:
    with pytest.raises(DocumentError, match="meme nombre de colonnes"):
        excel.preview_write(classeur, "Donnees", "A1", [["a", "b"], ["c"]])


def test_suppression_de_la_derniere_feuille_refusee(excel: ExcelController) -> None:
    excel.apply_create(excel.preview_create("unique.xlsx", ["Seule"]))
    with pytest.raises(DocumentError, match="derniere feuille"):
        excel.preview_sheet_op("unique.xlsx", "delete", "Seule")


def test_feuille_inconnue(excel: ExcelController, classeur: str) -> None:
    with pytest.raises(DocumentError, match="Feuille introuvable"):
        excel.read(classeur, "Inexistante")


def test_plage_trop_vaste(excel: ExcelController, classeur: str) -> None:
    excel.cfg.max_cells_per_read = 2
    with pytest.raises(DocumentError, match="trop vaste"):
        excel.read(classeur, "Donnees", "A1:B3")


def test_chemin_hors_perimetre(excel: ExcelController, outside: Path) -> None:
    with pytest.raises(PathOutsideWorkspace):
        excel.describe(str(outside / "ailleurs.xlsx"))


def test_extension_refusee(excel: ExcelController) -> None:
    with pytest.raises(PathOutsideWorkspace):
        excel.preview_create("fichier.txt")


def test_description_signale_les_formules(excel: ExcelController, classeur: str) -> None:
    excel.apply_write(excel.preview_write(classeur, "Donnees", "C2", [["=B2*2"]]))
    assert excel.read(classeur, "Donnees", "C2:C2", mode="formulas")["rows"] == [["=B2*2"]]


def _classeur_a_etendre(excel: ExcelController, classeur: str) -> None:
    excel.apply_write(
        excel.preview_write(
            classeur,
            "Donnees",
            "D2",
            [
                [
                    "=B2*2",
                    "=Donnees!$B$2+1",
                    42,
                    '=IF(B2="","Vide B2","Rempli")',
                ]
            ],
        )
    )


def test_extension_de_formule_incremente_les_references_relatives(
    excel: ExcelController, classeur: str
) -> None:
    _classeur_a_etendre(excel, classeur)
    excel.apply_extend_formula(excel.preview_extend_formula(classeur, "Donnees", "D2:G2", 2))
    formules = excel.read(classeur, "Donnees", "D2:G4", mode="formulas")["rows"]
    assert formules[1][0] == "=B3*2"
    assert formules[2][0] == "=B4*2"


def test_extension_de_formule_fige_les_references_a_dollar(
    excel: ExcelController, classeur: str
) -> None:
    _classeur_a_etendre(excel, classeur)
    excel.apply_extend_formula(excel.preview_extend_formula(classeur, "Donnees", "D2:G2", 2))
    formules = excel.read(classeur, "Donnees", "D2:G4", mode="formulas")["rows"]
    assert formules[1][1] == "=Donnees!$B$2+1"
    assert formules[2][1] == "=Donnees!$B$2+1"


def test_extension_de_formule_recopie_une_valeur_non_formule(
    excel: ExcelController, classeur: str
) -> None:
    _classeur_a_etendre(excel, classeur)
    excel.apply_extend_formula(excel.preview_extend_formula(classeur, "Donnees", "D2:G2", 2))
    valeurs = excel.read(classeur, "Donnees", "D2:G4", mode="values")["rows"]
    assert valeurs[1][2] == 42
    assert valeurs[2][2] == 42


def test_extension_de_formule_ne_touche_pas_les_chaines_litterales(
    excel: ExcelController, classeur: str
) -> None:
    _classeur_a_etendre(excel, classeur)
    excel.apply_extend_formula(excel.preview_extend_formula(classeur, "Donnees", "D2:G2", 1))
    formules = excel.read(classeur, "Donnees", "D2:G3", mode="formulas")["rows"]
    # Le B2 dans la condition est decale, celui dans la chaine litterale reste "Vide B2".
    assert formules[1][3] == '=IF(B3="","Vide B2","Rempli")'


def test_extension_de_formule_refuse_une_plage_multi_lignes(
    excel: ExcelController, classeur: str
) -> None:
    _classeur_a_etendre(excel, classeur)
    with pytest.raises(DocumentError, match="une seule ligne"):
        excel.preview_extend_formula(classeur, "Donnees", "D2:G3", 2)


def test_extension_de_formule_refuse_un_row_count_hors_bornes(
    excel: ExcelController, classeur: str
) -> None:
    _classeur_a_etendre(excel, classeur)
    with pytest.raises(DocumentError, match="row_count"):
        excel.preview_extend_formula(classeur, "Donnees", "D2:G2", 0)


# --------------------------------------------------------------- feuille graphique / formules matricielles


def _classeur_avec_chartsheet(workspace: Path) -> Path:
    """Une chartsheet realiste (avec un vrai graphique) plutot que vide.

    Une chartsheet sans graphique n'a pas de relation de dessin associee, ce
    qui declenche un bug du lecteur openpyxl installe (`rels.find` sur une
    liste) sans rapport avec le defaut teste ici -- une chartsheet reelle en a
    toujours un.
    """
    from openpyxl import Workbook
    from openpyxl.chart import BarChart, Reference

    wb = Workbook()
    donnees = wb.active
    donnees.title = "Donnees"
    for ligne in (("Categorie", "Valeur"), ("A", 1), ("B", 2)):
        donnees.append(ligne)

    graphique = BarChart()
    graphique.add_data(Reference(donnees, min_col=2, min_row=1, max_row=3), titles_from_data=True)
    feuille_graphique = wb.create_chartsheet(title="Graphique")
    feuille_graphique.add_chart(graphique)

    target = workspace / "avec_chartsheet.xlsx"
    wb.save(target)
    return target


def test_description_sur_feuille_graphique(excel: ExcelController, workspace: Path) -> None:
    """Une chartsheet n'a pas `max_row`/`max_column` : describe() ne doit pas planter dessus."""
    _classeur_avec_chartsheet(workspace)

    result = excel.describe("avec_chartsheet.xlsx")

    par_nom = {s["name"]: s for s in result["sheets"]}
    assert par_nom["Graphique"]["type"] == "chartsheet"
    assert par_nom["Graphique"]["rows"] is None
    assert par_nom["Donnees"]["type"] == "worksheet"
    assert any("chartsheet" in w for w in result["warnings"])


def test_lecture_refusee_sur_une_feuille_graphique(excel: ExcelController, workspace: Path) -> None:
    _classeur_avec_chartsheet(workspace)

    with pytest.raises(DocumentError, match="chartsheet"):
        excel.read("avec_chartsheet.xlsx", "Graphique")


def test_lecture_formule_matricielle_en_mode_formulas(
    excel: ExcelController, workspace: Path
) -> None:
    """Une formule matricielle doit ressortir comme du texte, pas comme un repr Python brut."""
    from openpyxl import Workbook
    from openpyxl.worksheet.formula import ArrayFormula

    wb = Workbook()
    ws = wb.active
    ws.title = "Donnees"
    ws["A1"] = 1
    ws["A2"] = 2
    ws["A3"] = 3
    ws["B1"] = ArrayFormula(ref="B1:B3", text="=SUM(A1:A3*2)")
    wb.save(workspace / "avec_matricielle.xlsx")

    result = excel.read("avec_matricielle.xlsx", "Donnees", "B1:B1", mode="formulas")

    assert result["rows"] == [["=SUM(A1:A3*2)"]]
