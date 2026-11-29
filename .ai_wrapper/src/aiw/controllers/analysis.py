"""Colle du module d'analyse, cote exploration : gardiens, limites, etat.

Depuis la refonte (to_do_analysis_refonte.md), ce controleur ne calcule plus
rien et n'ecrit plus rien chez l'utilisateur. Il porte l'**exploration** :

* `prepare` lit une source du dossier autorise -- sans jamais y ecrire -- et
  depose un jeu normalise dans le temporaire du module, par `ScratchGuard` ;
* `describe` en rend le schema, les correlations et les colonnes a ecarter ;
* `status`, `list_scratch`, `purge_scratch` gerent ce temporaire.

Tout calcul et tout rapport passent par le plan d'analyse
(`controllers/analysis_plan.py`), qui lit ses propres sources et ecrit son
rapport sous une seule validation. Les methodes de calcul par `run_id` qui
vivaient ici -- transformees, transfert, regression, partition, automate,
comparaison, ecriture de rapport -- ont ete retirees avec leurs outils.
"""

from __future__ import annotations

from typing import Any

from ..analysis import (
    INSTALL_COMMAND,
    ScratchSpace,
    missing_dependencies,
    require_deps,
)
from ..analysis.dataset import (
    SOURCE_SUFFIXES,
    DatasetPaths,
    dataset_filenames,
    describe_dataset,
    normalize_dataset_name,
    prepare_dataset,
)
from ..config import AnalysisConfig
from ..errors import FeatureDisabled
from ..security.paths import WorkspaceGuard
from ..security.scratch import ScratchGuard
from ._common import bound_result

#: Outils reellement disponibles. Annonce par `status()` pour que l'agent
#: n'invente pas un appel qui n'existe pas -- ni ne ressuscite un des sept
#: outils retires avec la refonte.
AVAILABLE_TOOLS: tuple[str, ...] = (
    "analysis_status",
    "analysis_prepare",
    "analysis_describe",
    "analysis_plan_construire",
    "analysis_plan_executer",
    "analysis_scratch_list",
    "analysis_scratch_purge",
)

#: Les outils retires, nommes pour que `status()` puisse dire ou est passe
#: leur travail plutot que de laisser l'agent les chercher.
OUTILS_RETIRES: dict[str, str] = {
    "analysis_transform": "etape transformee/fourier|laplace|abel d'un plan",
    "analysis_transfer_function": "etape transformee/transfer d'un plan",
    "analysis_regression": "etape regression/regress d'un plan",
    "analysis_clustering": "etape clustering/cluster d'un plan",
    "analysis_automaton": "etape automate/automaton d'un plan",
    "analysis_full": "etape comparaison/comparer d'un plan",
    "analysis_report_write": "analysis_plan_executer",
}


class AnalysisController:
    """Etat du module d'analyse, exploration d'un jeu, gestion du temporaire."""

    def __init__(
        self,
        config: AnalysisConfig,
        guard: WorkspaceGuard,
        scratch: ScratchGuard,
    ) -> None:
        self.config = config
        self.guard = guard
        self.scratch = ScratchSpace(scratch)

    # ------------------------------------------------------------------------ etat

    def status(self) -> dict[str, Any]:
        """Ce que le modele ne peut pas deviner sur l'installation.

        Ne leve jamais : c'est le seul outil qui doit repondre alors meme que le
        module est desactive ou que rien n'est installe. Repondre « erreur » a
        la question « es-tu disponible ? » n'aide personne.
        """
        absents = missing_dependencies()
        runs = [info.to_dict() for info in self.scratch.list_runs()]

        warnings: list[str] = []
        next_actions: list[str] = []
        if not self.config.enabled:
            warnings.append(
                "Le module d'analyse est desactive : passe analysis.enabled a true dans "
                "~/.aiw/config.json puis relance le serveur MCP."
            )
        if absents:
            warnings.append(
                f"Bibliotheques absentes : {', '.join(absents)}. Le calcul est "
                f"indisponible tant que `{INSTALL_COMMAND}` n'a pas ete lance dans le "
                "depot ai_wrapper. Les quatre autres familles d'outils fonctionnent sans."
            )
        next_actions.append(
            "Explorer un fichier : analysis_prepare puis analysis_describe. Calculer et "
            "produire un rapport : analysis_plan_construire puis analysis_plan_executer."
        )
        if runs:
            next_actions.append(
                "analysis_scratch_list(run_id=...) pour voir les fichiers d'une execution, "
                "analysis_scratch_purge(run_id=...) pour la supprimer."
            )

        payload: dict[str, Any] = {
            "step": "status",
            "enabled": self.config.enabled,
            "dependencies": {
                "installed": not absents,
                "missing": absents,
                "install_command": INSTALL_COMMAND,
            },
            "scratch_root": str(self.scratch.guard.root),
            "scratch_retention_minutes": self.config.scratch_retention_minutes,
            "runs": runs,
            "limits": self._limits(),
            "random_seed": self.config.random_seed,
            "available_tools": list(AVAILABLE_TOOLS),
            "retired_tools": dict(OUTILS_RETIRES),
            "warnings": warnings,
            "next_actions": next_actions,
        }
        return bound_result(payload, self.config.max_result_chars)

    def _limits(self) -> dict[str, Any]:
        """Plafonds effectifs, y compris ceux qui dependent du jeu de donnees."""
        return {
            "max_rows": self.config.max_rows,
            "max_columns": self.config.max_columns,
            "max_source_bytes": self.config.max_source_bytes,
            "max_result_chars": self.config.max_result_chars,
            "max_terms": self.config.max_terms,
            "obs_per_term": self.config.obs_per_term,
            # k_max ne se connait qu'une fois n connu : on donne la regle, pas
            # un nombre qui serait faux pour tous les jeux sauf un.
            "k_max_rule": (
                f"k_max = min({self.config.max_terms}, n // {self.config.obs_per_term})"
            ),
            "max_clusters": self.config.max_clusters,
            "max_plotted_models": self.config.max_plotted_models,
            "max_html_bytes": self.config.max_html_bytes,
            "warn_html_bytes": self.config.warn_html_bytes,
        }

    # ----------------------------------------------------------------- exploration

    def _dataset_paths(self, run_id: str, dataset: str) -> DatasetPaths:
        """Les quatre fichiers d'un jeu, tous resolus par le gardien du temporaire."""
        noms = dataset_filenames(dataset)
        chemins = {cle: self.scratch.resolve_in(run_id, nom) for cle, nom in noms.items()}
        for chemin in chemins.values():
            self.scratch.guard.ensure_parent(chemin)
        return DatasetPaths(**chemins)

    def prepare(
        self,
        source: str,
        spec: dict[str, Any] | None = None,
        dataset: str = "principal",
        run_id: str = "",
    ) -> dict[str, Any]:
        """Lit une source de l'utilisateur et depose le jeu normalise dans le temporaire.

        Lit dans le dossier autorise sans jamais y ecrire : la source passe par
        `WorkspaceGuard.resolve()`, tout ce qui est produit par
        `ScratchGuard.resolve()`.
        """
        self._require_enabled()
        require_deps()

        nom_jeu = normalize_dataset_name(dataset)
        chemin_source = self.guard.resolve(
            source, must_exist=True, must_be_file=True, allowed_suffixes=SOURCE_SUFFIXES
        )

        # Un run_id vide ouvre une execution ; sinon on se greffe sur une
        # existante, pour decrire deux fichiers cote a cote.
        identifiant = self.scratch.new_run() if not run_id.strip() else run_id.strip()
        self.scratch.run_dir(identifiant)

        chemins = self._dataset_paths(identifiant, nom_jeu)
        schema = prepare_dataset(
            chemin_source,
            self.guard.display(chemin_source),
            spec,
            run_id=identifiant,
            dataset=nom_jeu,
            paths=chemins,
            max_rows=self.config.max_rows,
            max_columns=self.config.max_columns,
            max_source_bytes=self.config.max_source_bytes,
            random_seed=self.config.random_seed,
        )

        payload = {
            "run_id": identifiant,
            "step": "prepare",
            "dataset": nom_jeu,
            "summary": {
                "source": schema["source"]["display_path"],
                "n_rows": schema["n_rows"],
                "n_rows_source": schema["n_rows_source"],
                "n_columns": len(schema["columns"]),
                "sampling": schema["sampling"],
                "uniform_sampling": schema["uniform_sampling"],
            },
            # Les statistiques completes vivent dans dataset.schema.json : les
            # renvoyer ici remplirait le contexte de l'agent de nombres qu'il ne
            # lira pas.
            "columns": [
                {
                    "name": c["name"],
                    "source_name": c["source_name"],
                    "type": c["type"],
                    "role": c["role"],
                    "unit": c["unit"],
                    "n_missing": c["n_missing"],
                }
                for c in schema["columns"]
            ],
            "warnings": schema["warnings"],
            "artifacts": chemins.artifacts(self.scratch.guard.display),
            "next_actions": [
                f"analysis_describe(run_id='{identifiant}') pour les correlations et les "
                "colonnes a ecarter.",
                "Pour calculer : analysis_plan_construire, avec cette meme source et cette "
                "meme `spec` dans `sources` -- le run_id ne sert qu'a l'exploration.",
            ],
        }
        return bound_result(payload, self.config.max_result_chars)

    def describe(
        self, run_id: str, dataset: str = "principal", top_pairs: int = 30
    ) -> dict[str, Any]:
        """Schema, correlations et colonnes problematiques d'un jeu deja prepare."""
        self._require_enabled()
        require_deps()

        nom_jeu = normalize_dataset_name(dataset)
        self.scratch.run_dir(run_id)
        rapport = describe_dataset(self._dataset_paths(run_id, nom_jeu), top_pairs=top_pairs)
        schema = rapport["schema"]

        payload = {
            "run_id": run_id.strip(),
            "step": "describe",
            "dataset": nom_jeu,
            "summary": {
                "source": schema["source"]["display_path"],
                "n_rows": rapport["n_rows"],
                "n_columns": len(schema["columns"]),
                "n_correlation_pairs": rapport["n_correlation_pairs"],
            },
            "columns": schema["columns"],
            "top_correlations": rapport["top_correlations"],
            "redundant_pairs": rapport["redundant_pairs"],
            "categorical_modalities": rapport["categorical_modalities"],
            "columns_to_consider_dropping": rapport["columns_to_consider_dropping"],
            "warnings": list(schema.get("warnings") or []),
            "next_actions": [
                "Les colonnes signalees redondantes ou quasi-constantes n'apportent rien a "
                "une regression : ecarte-les avec `columns.<nom>.drop` dans la `spec` de la "
                "source du plan, ou laisse le `dqc` de l'etape les filtrer.",
            ],
        }
        return bound_result(payload, self.config.max_result_chars)

    # ------------------------------------------------------------------ temporaire

    def list_scratch(self, run_id: str = "") -> dict[str, Any]:
        """Executions du temporaire, ou fichiers de l'une d'elles."""
        self._require_enabled()
        if not run_id.strip():
            payload: dict[str, Any] = {
                "step": "scratch_list",
                "scratch_root": str(self.scratch.guard.root),
                "runs": [info.to_dict() for info in self.scratch.list_runs()],
                "warnings": [],
                "next_actions": [
                    "Rappelle analysis_scratch_list avec un run_id pour voir ses fichiers."
                ],
            }
            return bound_result(payload, self.config.max_result_chars)

        fichiers = self.scratch.list_files(run_id)
        payload = {
            "step": "scratch_list",
            "run_id": run_id.strip(),
            "scratch_root": str(self.scratch.guard.root),
            "files": fichiers,
            "file_count": len(fichiers),
            "warnings": [],
            "next_actions": [
                "Les fichiers du temporaire ne sont pas dans le dossier autorise : "
                "l'utilisateur les ouvre lui-meme s'il le souhaite."
            ],
        }
        return bound_result(payload, self.config.max_result_chars)

    def purge_scratch(self, run_id: str) -> dict[str, Any]:
        """Supprime une execution du temporaire.

        Sans validation : rien de ce qui vit la n'appartient a l'utilisateur.
        """
        self._require_enabled()
        resultat = self.scratch.purge_run(run_id)
        return {
            "step": "scratch_purge",
            **resultat,
            "warnings": [],
            "next_actions": ["analysis_status pour la liste des executions restantes."],
        }

    # --------------------------------------------------------------------- interne

    def _require_enabled(self) -> None:
        if not self.config.enabled:
            raise FeatureDisabled(
                "Le module d'analyse est desactive dans la configuration.",
                hint=(
                    "Passe analysis.enabled a true dans ~/.aiw/config.json puis relance "
                    "le serveur MCP. analysis_status repond meme desactive."
                ),
            )
