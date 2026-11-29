"""Colle du plan d'analyse : le gardien, le registre, la seule ecriture.

Ce controleur est le seul endroit ou un chemin du plan est resolu -- a chaque
usage, jamais memorise dans un objet du plan (danger n2 du to_do d'analyse) :

* les sources par `WorkspaceGuard.resolve()`, lues et jamais modifiees ;
* le rapport par le meme gardien, une premiere fois a la construction pour
  refuser tot un chemin hors du dossier autorise, une seconde a l'execution.

Aucune ecriture n'a lieu hors de `apply_executer()`, appelee par l'outil
seulement apres la validation de l'utilisateur (invariant n2 du depot).
"""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from ..analysis import require_deps
from ..analysis.dataset import SOURCE_SUFFIXES, lire_jeu, relire_comme_prepare
from ..analysis.plan import (
    DemandeResultats,
    EtapePlan,
    PlanAnalyse,
    SortiePlan,
    SourcePlan,
    construire,
    corps_plan,
    verifier_avant_ecriture,
)
from ..analysis.plan_catalogue import JeuEnMemoire
from ..analysis.plans_ouverts import RegistrePlans
from ..config import AnalysisConfig
from ..errors import AnalysisError, DocumentError, FeatureDisabled
from ..security.paths import BACKUP_DIRNAME, WorkspaceGuard
from ._common import bound_result
from .excel import Preview, file_digest

_CLES_SOURCE = ("nom", "chemin", "display_path")
_CLES_ETAPE = ("nom_sortie", "domaine", "operation", "entrees")


def _objet(entree: Any, quoi: str) -> dict[str, Any]:
    if not isinstance(entree, dict):
        raise AnalysisError(f"{quoi} : attendu un objet, recu {type(entree).__name__}.")
    return entree


def _cles(entree: dict[str, Any], requises: tuple[str, ...], quoi: str) -> None:
    manquantes = [c for c in requises if c not in entree]
    if manquantes:
        raise AnalysisError(
            f"{quoi} : cle(s) manquante(s) {manquantes} (obligatoires : {list(requises)})."
        )


def _liste_de_noms(valeur: Any, quoi: str) -> tuple[str, ...]:
    if not isinstance(valeur, list) or not all(isinstance(n, str) for n in valeur):
        raise AnalysisError(f"{quoi} : attendu une liste de noms.")
    return tuple(valeur)


def plan_depuis_dicts(
    sources: Any, etapes: Any, sortie: Any
) -> PlanAnalyse:
    """La declaration JSON de l'agent, transformee en `PlanAnalyse` valide.

    Rien n'est lu ni resolu ici : c'est la forme seule qui est verifiee.
    """
    if not isinstance(sources, list) or not isinstance(etapes, list):
        raise AnalysisError("`sources` et `etapes` doivent etre des listes d'objets.")

    objets_sources = []
    for i, brut in enumerate(sources):
        entree = _objet(brut, f"Source #{i}")
        _cles(entree, _CLES_SOURCE, f"Source #{i}")
        objets_sources.append(
            SourcePlan(
                nom=entree["nom"],
                chemin=entree["chemin"],
                display_path=str(entree["display_path"]),
                spec=entree.get("spec") or {},
            )
        )

    objets_etapes = []
    for i, brut in enumerate(etapes):
        entree = _objet(brut, f"Etape #{i}")
        _cles(entree, _CLES_ETAPE, f"Etape #{i}")
        objets_etapes.append(
            EtapePlan(
                nom_sortie=entree["nom_sortie"],
                domaine=str(entree["domaine"]),
                operation=str(entree["operation"]),
                entrees=_liste_de_noms(entree["entrees"], f"Etape #{i}, `entrees`"),
                params=entree.get("params") or {},
            )
        )

    sortie = _objet(sortie, "`sortie`")
    rapport = _objet(sortie.get("rapport"), "`sortie.rapport`")
    _cles(rapport, ("chemin", "display_path"), "`sortie.rapport`")
    demandes = []
    for i, brut in enumerate(sortie.get("resultats_rendus_a_l_agent") or []):
        demande = _objet(brut, f"`resultats_rendus_a_l_agent` #{i}")
        _cles(demande, ("etape", "champs"), f"`resultats_rendus_a_l_agent` #{i}")
        demandes.append(
            DemandeResultats(
                etape=str(demande["etape"]),
                champs=_liste_de_noms(
                    demande["champs"], f"`resultats_rendus_a_l_agent` #{i}, `champs`"
                ),
            )
        )

    return PlanAnalyse(
        sources=tuple(objets_sources),
        etapes=tuple(objets_etapes),
        sortie=SortiePlan(
            rapport_chemin=str(rapport["chemin"]),
            rapport_display_path=str(rapport["display_path"]),
            resultats=tuple(demandes),
        ),
    )


class PlanAnalyseController:
    """Construction et execution des plans d'analyse."""

    def __init__(
        self, config: AnalysisConfig, guard: WorkspaceGuard, registre: RegistrePlans
    ) -> None:
        self.config = config
        self.guard = guard
        self.registre = registre

    # ------------------------------------------------------------ construction

    def construire(self, sources: Any, etapes: Any, sortie: Any) -> dict[str, Any]:
        """Valide la forme, lit les sources, execute chaque etape, enregistre.

        Rien n'est ecrit chez l'utilisateur, aucune fenetre ne s'ouvre. Une
        erreur a n'importe quel point fait echouer le tout : aucun `plan_id`
        partiel n'est enregistre.
        """
        self._require_enabled()
        # La forme se verifie d'abord : c'est un refus pur, qui ne depend ni
        # des bibliotheques installees ni d'aucun fichier.
        plan = plan_depuis_dicts(sources, etapes, sortie)
        require_deps()
        # Refuser un rapport hors du dossier autorise *avant* de calculer :
        # decouvrir le refus apres dix minutes de recherche n'aide personne.
        self._cible(plan)

        jeux: dict[str, JeuEnMemoire] = {}
        for source in plan.sources:
            chemin = self.guard.resolve(
                source.chemin, must_exist=True, must_be_file=True, allowed_suffixes=SOURCE_SUFFIXES
            )
            lu = lire_jeu(
                chemin,
                source.display_path,
                source.spec,
                run_id="plan",
                dataset=source.nom,
                max_rows=self.config.max_rows,
                max_columns=self.config.max_columns,
                max_source_bytes=self.config.max_source_bytes,
                random_seed=self.config.random_seed,
            )
            jeux[source.nom] = JeuEnMemoire(
                nom=source.nom,
                frame=relire_comme_prepare(lu),
                schema=lu.schema,
                meta=lu.meta,
            )

        construit = construire(plan, jeux, self.config)
        plan_id = self.registre.enregistrer(construit)
        return {
            "plan_id": plan_id,
            "empreinte": construit.empreinte,
            "texte": corps_plan(construit),
            "resultats": self._borner(construit.resultats),
            "warnings": list(construit.warnings),
            "next_actions": [
                f"analysis_plan_executer(plan_id='{plan_id}', empreinte='{construit.empreinte}') "
                "pour ecrire le rapport chez l'utilisateur -- une seule fenetre de validation.",
                "Pour ajuster une etape, rappelle analysis_plan_construire avec le plan revise "
                "en entier : il n'existe pas d'ajout incremental.",
            ],
        }

    def _borner(self, resultats: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
        """Chaque etape bornee separement : une regression exhaustive ne doit pas
        evincer de la reponse les chiffres d'une autre etape."""
        if not resultats:
            return {}
        part = max(self.config.max_result_chars // (2 * len(resultats)), 500)
        return {nom: bound_result(dict(champs), part) for nom, champs in resultats.items()}

    # --------------------------------------------------------------- execution

    def _cible(self, plan: PlanAnalyse) -> Path:
        return self.guard.resolve(plan.sortie.rapport_chemin, allowed_suffixes=(".html",))

    def preview_executer(self, plan_id: str, empreinte: str) -> Preview:
        """Apercu de la seule ecriture du plan. L'empreinte est verifiee ici,
        avant la fenetre : demander d'approuver un plan perime n'aurait pas de
        sens."""
        self._require_enabled()
        construit = self.registre.get(plan_id)
        verifier_avant_ecriture(construit, empreinte)
        cible = self._cible(construit.plan)
        existe = cible.exists()
        details = [
            ("Fichier", self.guard.display(cible)),
            ("Taille", f"{construit.structure['sortie']['octets'] // 1024} Ko"),
            ("Sections", str(construit.structure["sortie"]["sections"])),
            ("Etapes", str(len(construit.plan.etapes))),
            ("Empreinte", construit.empreinte),
        ]
        if existe:
            details.append(
                ("Attention", "le fichier existe et sera remplace (sauvegarde prealable)")
            )
        return Preview(
            action=("REMPLACER" if existe else "Ecrire")
            + f" {self.guard.display(cible)} — rapport du plan d'analyse",
            details=details,
            body=corps_plan(construit),
            digest=file_digest(cible),
            payload={"plan_id": plan_id, "empreinte": empreinte, "path": str(cible)},
        )

    def apply_executer(self, preview: Preview) -> dict[str, Any]:
        """Ecrit le rapport deja assemble, puis retire le plan du registre.

        L'empreinte est reverifiee juste avant l'ecriture, et le fichier cible
        ne doit pas avoir change pendant la fenetre : deux questions
        differentes, deux verifications.
        """
        plan_id = preview.payload["plan_id"]
        construit = self.registre.get(plan_id)
        verifier_avant_ecriture(construit, preview.payload["empreinte"])

        cible = Path(preview.payload["path"])
        if file_digest(cible) != preview.digest:
            raise DocumentError(
                f"Le fichier {self.guard.display(cible)} a change depuis l'apercu valide "
                "par l'utilisateur. L'ecriture est annulee : relance analysis_plan_executer."
            )

        sauvegarde = None
        if cible.exists():
            horodatage = datetime.now().strftime("%Y%m%d-%H%M%S")
            copie = (
                self.guard.internal_dir(BACKUP_DIRNAME)
                / f"{cible.stem}-{horodatage}{cible.suffix}"
            )
            shutil.copy2(cible, copie)
            sauvegarde = self.guard.display(copie)

        self.guard.ensure_parent(cible)
        cible.write_text(construit.html, encoding="utf-8", newline="\n")
        self.registre.retirer(plan_id)
        return {
            "path": self.guard.display(cible),
            "bytes": cible.stat().st_size,
            "backup": sauvegarde,
            "resultats": self._borner(construit.resultats),
        }

    # ------------------------------------------------------------------ interne

    def _require_enabled(self) -> None:
        if not self.config.enabled:
            raise FeatureDisabled(
                "Le module d'analyse est desactive dans la configuration.",
                hint=(
                    "Passe analysis.enabled a true dans ~/.aiw/config.json puis relance "
                    "le serveur MCP. analysis_status repond meme desactive."
                ),
            )


__all__ = ["PlanAnalyseController", "plan_depuis_dicts"]
