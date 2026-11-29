"""Preparation d'un jeu de donnees : lecture, normalisation, confinement.

Le module entier est ignore si l'extra `analysis` n'est pas installe : la
passerelle doit fonctionner sans, et une suite rouge pour cette raison ne dirait
rien d'utile. La grammaire des expressions, elle, est testee sans pandas dans
`test_analysis_expressions.py`.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from aiw.analysis import INSTALL_COMMAND, dependencies_available
from aiw.config import AnalysisConfig
from aiw.controllers.analysis import AnalysisController
from aiw.errors import DatasetError, PathOutsideWorkspace
from aiw.security import ScratchGuard, WorkspaceGuard

# Sans l'extra `analysis`, ce module entier est ignore : la passerelle est censee
# fonctionner sans, et une suite rouge pour cette raison ne dirait rien d'utile.
# Le controle porte sur les cinq bibliotheques, pas seulement pandas : le
# controleur appelle `require_deps()`, qui les exige toutes.
pytestmark = pytest.mark.skipif(
    not dependencies_available(),
    reason=f"extra `analysis` absent : {INSTALL_COMMAND}",
)

CSV_FRANCAIS = (
    "Débit (m3/h);Temps [s];Site\n"
    "1,5;0,0;A\n"
    "2,25;0,5;B\n"
    "3,75;1,0;A\n"
    "4,0;1,5;B\n"
)


@pytest.fixture
def controller(tmp_path: Path, workspace: Path, guard: WorkspaceGuard) -> AnalysisController:
    scratch = ScratchGuard(tmp_path / "etat-aiw" / "analysis", workspace)
    return AnalysisController(AnalysisConfig(), guard, scratch)


@pytest.fixture
def csv_francais(workspace: Path) -> str:
    """CSV tel qu'Excel francais l'exporte : cp1252, `;`, virgule decimale."""
    (workspace / "mesures.csv").write_bytes(CSV_FRANCAIS.encode("cp1252"))
    return "mesures.csv"


@pytest.fixture
def classeur(workspace: Path) -> str:
    from openpyxl import Workbook

    livre = Workbook()
    notes = livre.active
    notes.title = "Notes"
    notes.append(["Ceci n'est pas le tableau"])

    mesures = livre.create_sheet("Mesures")
    mesures.append(["Essai 3 - juin", None])  # ligne 1 : un titre libre
    mesures.append([None, None])  # ligne 2 : vide
    mesures.append(["Temps", "Debit"])  # ligne 3 : le vrai en-tete
    for i in range(5):
        mesures.append([i * 0.5, 1.0 + i])
    livre.save(workspace / "essai.xlsx")
    return "essai.xlsx"


def _lire(controller: AnalysisController, run_id: str, nom: str) -> str:
    return controller.scratch.resolve_in(run_id, nom).read_text(encoding="utf-8")


def _journal(controller: AnalysisController, run_id: str) -> dict:
    return json.loads(_lire(controller, run_id, "prepare.log.json"))


def _schema(controller: AnalysisController, run_id: str) -> dict:
    return json.loads(_lire(controller, run_id, "dataset.schema.json"))


# ------------------------------------------------------------------- 1. le CSV


def test_csv_francais_devient_un_csv_normalise(
    controller: AnalysisController, csv_francais: str
) -> None:
    """cp1252 / `;` / virgule decimale -> UTF-8 / `,` / point decimal, sans perte."""
    resultat = controller.prepare(csv_francais)
    run_id = resultat["run_id"]

    assert _lire(controller, run_id, "dataset.csv") == (
        "debit_m3_h,temps_s,site\n"
        "1.5,0.0,A\n"
        "2.25,0.5,B\n"
        "3.75,1.0,A\n"
        "4.0,1.5,B\n"
    )


def test_le_fichier_ecrit_n_a_pas_de_bom(
    controller: AnalysisController, csv_francais: str
) -> None:
    """Un BOM colle un caractere invisible au nom de la premiere colonne."""
    run_id = controller.prepare(csv_francais)["run_id"]
    octets = controller.scratch.resolve_in(run_id, "dataset.csv").read_bytes()
    assert not octets.startswith(b"\xef\xbb\xbf")


def test_ce_qui_a_ete_devine_est_annonce(
    controller: AnalysisController, csv_francais: str
) -> None:
    resultat = controller.prepare(csv_francais)
    avertissements = " ".join(resultat["warnings"])
    assert "cp1252" in avertissements
    assert "';'" in avertissements
    assert "','" in avertissements


def test_la_source_n_est_pas_touchee(
    controller: AnalysisController, csv_francais: str, workspace: Path
) -> None:
    avant = (workspace / "mesures.csv").read_bytes()
    controller.prepare(csv_francais)
    assert (workspace / "mesures.csv").read_bytes() == avant


# --------------------------------------------------------------- 2. le classeur


def test_classeur_feuille_et_ligne_d_entete(
    controller: AnalysisController, classeur: str
) -> None:
    resultat = controller.prepare(classeur, {"sheet": "Mesures", "header_row": 3})
    assert [c["name"] for c in resultat["columns"]] == ["temps", "debit"]
    assert resultat["summary"]["n_rows"] == 5


def test_feuille_absente_liste_les_feuilles_reelles(
    controller: AnalysisController, classeur: str
) -> None:
    with pytest.raises(DatasetError) as exc:
        controller.prepare(classeur, {"sheet": "Absente"})
    assert "Mesures" in exc.value.message
    assert "Notes" in exc.value.message


def test_plage_restreint_les_colonnes(controller: AnalysisController, classeur: str) -> None:
    resultat = controller.prepare(classeur, {"sheet": "Mesures", "range": "A3:A8"})
    assert [c["name"] for c in resultat["columns"]] == ["temps"]
    assert resultat["summary"]["n_rows"] == 5


# ------------------------------------------------------------- 3. les colonnes


def test_renommage_typage_et_abandon(
    controller: AnalysisController, csv_francais: str
) -> None:
    resultat = controller.prepare(
        csv_francais,
        {
            "columns": {
                "Débit (m3/h)": {"name": "debit", "type": "float", "unit": "m3/h"},
                "Temps [s]": {"name": "temps", "type": "float", "role": "abscisse"},
                "Site": {"drop": True},
            }
        },
    )
    colonnes = {c["name"]: c for c in resultat["columns"]}
    assert set(colonnes) == {"debit", "temps"}
    assert colonnes["debit"]["unit"] == "m3/h"
    assert colonnes["debit"]["source_name"] == "Débit (m3/h)"
    assert colonnes["temps"]["role"] == "abscisse"


def test_keep_unlisted_columns_false(controller: AnalysisController, csv_francais: str) -> None:
    resultat = controller.prepare(
        csv_francais,
        {
            "columns": {"Débit (m3/h)": {"name": "debit", "type": "float"}},
            "keep_unlisted_columns": False,
        },
    )
    assert [c["name"] for c in resultat["columns"]] == ["debit"]


def test_deux_abscisses_refusees(controller: AnalysisController, csv_francais: str) -> None:
    with pytest.raises(DatasetError, match="abscisse"):
        controller.prepare(
            csv_francais,
            {
                "columns": {
                    "Débit (m3/h)": {"name": "debit", "type": "float", "role": "abscisse"},
                    "Temps [s]": {"name": "temps", "type": "float", "role": "abscisse"},
                }
            },
        )


def test_echec_de_conversion_journalise_avec_exemples(
    controller: AnalysisController, workspace: Path
) -> None:
    """Un « n/d » au milieu d'une colonne ne doit pas faire echouer l'etape."""
    (workspace / "trous.csv").write_text(
        "temps;debit\n0;1,5\n1;n/d\n2;3,5\n", encoding="utf-8"
    )
    resultat = controller.prepare(
        "trous.csv",
        {
            "columns": {"debit": {"type": "float"}, "temps": {"type": "float"}},
            "dropna": "none",
        },
    )
    conversions = _journal(controller, resultat["run_id"])["conversions"]
    debit = next(c for c in conversions if c["colonne"] == "debit")
    assert debit["echecs"] == 1
    assert debit["exemples"] == ["n/d"]


# ------------------------------------------------------------------ 4. derive


def test_expression_legitime_calculee(controller: AnalysisController, csv_francais: str) -> None:
    resultat = controller.prepare(
        csv_francais,
        {
            "columns": {"Débit (m3/h)": {"name": "debit", "type": "float"}},
            "keep_unlisted_columns": False,
            "derive": [{"name": "debit_m3s", "expr": "debit / 3600", "unit": "m3/s"}],
        },
    )
    assert "debit_m3s" in [c["name"] for c in resultat["columns"]]
    lignes = _lire(controller, resultat["run_id"], "dataset.csv").splitlines()
    assert lignes[0] == "debit,debit_m3s"
    assert lignes[1].startswith("1.5,0.0004166")


@pytest.mark.parametrize(
    "expr",
    [
        '__import__("os").system("dir")',
        "open('secret.txt')",
        "df.to_csv('fuite.csv')",
        "debit.values",
        "eval('1+1')",
    ],
)
def test_expression_malveillante_refusee(
    controller: AnalysisController, csv_francais: str, expr: str
) -> None:
    with pytest.raises(DatasetError, match="derive refusee"):
        controller.prepare(
            csv_francais,
            {
                "columns": {"Débit (m3/h)": {"name": "debit", "type": "float"}},
                "derive": [{"name": "x", "expr": expr}],
            },
        )


def test_aucun_fichier_ecrit_quand_l_expression_est_refusee(
    controller: AnalysisController, csv_francais: str
) -> None:
    """Le refus intervient avant l'ecriture : l'execution reste vide."""
    with pytest.raises(DatasetError):
        controller.prepare(
            csv_francais, {"derive": [{"name": "x", "expr": "__import__('os')"}]}
        )
    for info in controller.scratch.list_runs():
        assert info.file_count == 0


# ------------------------------------------------------------------ 5. filtres


def test_filtres_appliques_dans_l_ordre_et_comptes(
    controller: AnalysisController, csv_francais: str
) -> None:
    resultat = controller.prepare(
        csv_francais,
        {
            "columns": {
                "Débit (m3/h)": {"name": "debit", "type": "float"},
                "Site": {"name": "site", "type": "category"},
            },
            "filters": [
                {"column": "debit", "op": ">=", "value": 2.0},
                {"column": "site", "op": "in", "value": ["B"]},
            ],
        },
    )
    etapes = _journal(controller, resultat["run_id"])["filtres"]
    assert [e["lignes_avant"] for e in etapes] == [4, 3]
    assert [e["lignes_apres"] for e in etapes] == [3, 2]
    assert resultat["summary"]["n_rows"] == 2


def test_un_filtre_ne_peut_pas_porter_sur_une_colonne_derivee(
    controller: AnalysisController, csv_francais: str
) -> None:
    """Filtrer sur un resultat reviendrait a trier les donnees d'apres la conclusion.

    Le refus doit dire *pourquoi* et quoi faire a la place : sans cela l'agent
    lit « colonne absente » et croit a une faute de frappe.
    """
    with pytest.raises(DatasetError) as exc:
        controller.prepare(
            csv_francais,
            {
                "columns": {"Débit (m3/h)": {"name": "debit", "type": "float"}},
                "keep_unlisted_columns": False,
                "derive": [{"name": "double", "expr": "debit * 2"}],
                "filters": [{"column": "double", "op": ">", "value": 5.0}],
            },
        )
    assert "calculee par `derive`" in exc.value.message
    assert "where" in (exc.value.hint or "")


def test_les_filtres_voient_bien_la_donnee_d_origine(
    controller: AnalysisController, csv_francais: str
) -> None:
    """Meme spec, filtre porte sur la colonne source : accepte, et derive suit."""
    resultat = controller.prepare(
        csv_francais,
        {
            "columns": {"Débit (m3/h)": {"name": "debit", "type": "float"}},
            "keep_unlisted_columns": False,
            "derive": [{"name": "double", "expr": "debit * 2"}],
            "filters": [{"column": "debit", "op": ">", "value": 2.5}],
        },
    )
    # debit vaut 1,5 / 2,25 / 3,75 / 4,0 : deux lignes passent, et `double` est
    # calculee sur ce qui reste.
    assert resultat["summary"]["n_rows"] == 2
    lignes = _lire(controller, resultat["run_id"], "dataset.csv").splitlines()
    assert lignes == ["debit,double", "3.75,7.5", "4.0,8.0"]


def test_filtre_qui_vide_le_jeu_est_designe(
    controller: AnalysisController, csv_francais: str
) -> None:
    with pytest.raises(DatasetError) as exc:
        controller.prepare(
            csv_francais,
            {
                "columns": {"Débit (m3/h)": {"name": "debit", "type": "float"}},
                "filters": [
                    {"column": "debit", "op": ">=", "value": 2.0},
                    {"column": "debit", "op": ">", "value": 999.0},
                ],
            },
        )
    assert "999" in exc.value.message
    assert "4 -> 3" in exc.value.message


def test_operateur_de_filtre_inconnu(controller: AnalysisController, csv_francais: str) -> None:
    with pytest.raises(DatasetError, match="operateur"):
        controller.prepare(
            csv_francais, {"filters": [{"column": "site", "op": "=~", "value": "A"}]}
        )


# ------------------------------------------------------- 6. pas d'echantillonnage


def test_pas_regulier_detecte(controller: AnalysisController, csv_francais: str) -> None:
    resultat = controller.prepare(
        csv_francais,
        {"columns": {"Temps [s]": {"name": "temps", "type": "float", "role": "abscisse"}}},
    )
    uniforme = resultat["summary"]["uniform_sampling"]
    assert uniforme["column"] == "temps"
    assert uniforme["uniform"] is True
    assert uniforme["dt"] == pytest.approx(0.5)


def test_pas_irregulier_detecte(controller: AnalysisController, workspace: Path) -> None:
    (workspace / "trous.csv").write_text(
        "temps;valeur\n0;1\n0,5;2\n2,0;3\n2,5;4\n", encoding="utf-8"
    )
    resultat = controller.prepare(
        "trous.csv",
        {"columns": {"temps": {"type": "float", "role": "abscisse"}}},
    )
    assert resultat["summary"]["uniform_sampling"]["uniform"] is False


def test_sans_abscisse_pas_de_verdict(
    controller: AnalysisController, csv_francais: str
) -> None:
    resultat = controller.prepare(csv_francais)
    assert resultat["summary"]["uniform_sampling"]["column"] is None


def test_echantillonner_un_signal_declenche_un_avertissement_fort(
    controller: AnalysisController, csv_francais: str
) -> None:
    resultat = controller.prepare(
        csv_francais,
        {
            "columns": {"Débit (m3/h)": {"name": "debit", "type": "float", "role": "signal"}},
            "sample": {"max_rows": 2, "method": "systematic"},
        },
    )
    assert resultat["summary"]["sampling"]["applied"] is True
    assert any("ECHANTILLONNAGE SUR UN SIGNAL" in a for a in resultat["warnings"])


# ------------------------------------------------------------- 7. et 8. confinement


@pytest.mark.parametrize("chemin", ["../secret.txt", "~/mesures.csv", "//serveur/x.csv"])
def test_source_hors_dossier_autorise_refusee(
    controller: AnalysisController, chemin: str
) -> None:
    with pytest.raises(PathOutsideWorkspace):
        controller.prepare(chemin)


def test_source_absolue_hors_dossier_refusee(
    controller: AnalysisController, outside: Path
) -> None:
    with pytest.raises(PathOutsideWorkspace):
        controller.prepare(str(outside / "secret.txt"))


def test_extension_non_geree_liste_les_extensions(
    controller: AnalysisController, workspace: Path
) -> None:
    (workspace / "notes.md").write_text("# titre", encoding="utf-8")
    with pytest.raises(PathOutsideWorkspace, match="Extension"):
        controller.prepare("notes.md")


def test_rien_n_est_ecrit_dans_le_dossier_autorise(
    controller: AnalysisController, csv_francais: str, workspace: Path
) -> None:
    """L'invariant de la famille, verifie sur l'arborescence complete."""
    avant = sorted(str(p.relative_to(workspace)) for p in workspace.rglob("*"))

    resultat = controller.prepare(csv_francais)
    controller.describe(resultat["run_id"])

    apres = sorted(str(p.relative_to(workspace)) for p in workspace.rglob("*"))
    assert avant == apres


def test_le_jeu_est_ecrit_sous_la_racine_du_temporaire(
    controller: AnalysisController, csv_francais: str
) -> None:
    resultat = controller.prepare(csv_francais)
    racine = controller.scratch.guard.root
    for artefact in resultat["artifacts"]:
        assert (racine / artefact).is_file()


# --------------------------------------------------------------------- schema


def test_le_schema_porte_les_bornes_lues_par_la_regression(
    controller: AnalysisController, csv_francais: str
) -> None:
    """`strictly_positive` decide si `ln_x` a un domaine : il se calcule ici, pas plus tard."""
    resultat = controller.prepare(
        csv_francais,
        {"columns": {"Débit (m3/h)": {"name": "debit", "type": "float"}}},
    )
    debit = next(
        c for c in _schema(controller, resultat["run_id"])["columns"] if c["name"] == "debit"
    )
    assert debit["strictly_positive"] is True
    assert debit["has_zero"] is False
    assert debit["has_negative"] is False
    assert debit["min"] == pytest.approx(1.5)
    assert debit["max"] == pytest.approx(4.0)


def test_le_schema_retient_le_nom_d_origine(
    controller: AnalysisController, csv_francais: str
) -> None:
    resultat = controller.prepare(csv_francais)
    noms = {c["name"]: c["source_name"] for c in _schema(controller, resultat["run_id"])["columns"]}
    assert noms["debit_m3_h"] == "Débit (m3/h)"


def test_noms_qui_se_normalisent_pareil_sont_suffixes(
    controller: AnalysisController, workspace: Path
) -> None:
    """pandas dedoublonne deja les en-tetes identiques ; la collision reelle vient
    de deux noms differents que la normalisation rend identiques."""
    (workspace / "double.csv").write_text("A B;A-B\n1;2\n", encoding="utf-8")
    resultat = controller.prepare("double.csv")
    assert [c["name"] for c in resultat["columns"]] == ["a_b", "a_b_2"]
    assert any("a_b -> a_b_2" in avertissement for avertissement in resultat["warnings"])


# ------------------------------------------------------------------- describe


def test_describe_donne_les_correlations_les_plus_fortes(
    controller: AnalysisController, workspace: Path
) -> None:
    lignes = ["x;y;bruit"] + [f"{i};{2 * i};{(i * 7) % 5}" for i in range(30)]
    (workspace / "lien.csv").write_text("\n".join(lignes) + "\n", encoding="utf-8")

    run_id = controller.prepare("lien.csv")["run_id"]
    rapport = controller.describe(run_id)

    premiere = rapport["top_correlations"][0]
    assert {premiere["a"], premiere["b"]} == {"x", "y"}
    assert premiere["pearson"] == pytest.approx(1.0)
    assert {p["a"] for p in rapport["redundant_pairs"]} == {"x"}


def test_describe_signale_les_colonnes_inutiles(
    controller: AnalysisController, workspace: Path
) -> None:
    lignes = ["x;constante"] + [f"{i};7" for i in range(30)]
    (workspace / "plate.csv").write_text("\n".join(lignes) + "\n", encoding="utf-8")

    run_id = controller.prepare("plate.csv")["run_id"]
    rapport = controller.describe(run_id)
    motifs = {c["colonne"]: c["motif"] for c in rapport["columns_to_consider_dropping"]}
    assert "constante" in motifs.get("constante", "")


def test_describe_sur_un_jeu_non_prepare(controller: AnalysisController) -> None:
    run_id = controller.scratch.new_run()
    with pytest.raises(DatasetError, match="non prepare"):
        controller.describe(run_id)


def test_describe_liste_les_modalites_des_categories(
    controller: AnalysisController, csv_francais: str
) -> None:
    run_id = controller.prepare(
        csv_francais, {"columns": {"Site": {"name": "site", "type": "category"}}}
    )["run_id"]
    modalites = controller.describe(run_id)["categorical_modalities"]["site"]
    assert {m["valeur"]: m["n"] for m in modalites} == {"A": 2, "B": 2}


# ---------------------------------------------------------------- executions


def test_deux_jeux_dans_une_meme_execution(
    controller: AnalysisController, csv_francais: str
) -> None:
    """§3 compare deux signaux : ils doivent pouvoir coexister sans s'ecraser."""
    premier = controller.prepare(csv_francais)
    second = controller.prepare(csv_francais, dataset="entree", run_id=premier["run_id"])

    assert second["run_id"] == premier["run_id"]
    fichiers = {f["path"] for f in controller.list_scratch(premier["run_id"])["files"]}
    assert {"dataset.csv", "dataset-entree.csv"} <= fichiers


def test_run_id_inconnu_liste_les_executions_vivantes(
    controller: AnalysisController, csv_francais: str
) -> None:
    vivante = controller.prepare(csv_francais)["run_id"]
    with pytest.raises(Exception, match=vivante):
        controller.prepare(csv_francais, run_id="20200101-000000-abcd")


def test_nom_de_jeu_invalide(controller: AnalysisController, csv_francais: str) -> None:
    with pytest.raises(DatasetError, match="Nom de jeu"):
        controller.prepare(csv_francais, dataset="a" * 60)
