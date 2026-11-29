"""Construire, executer sous validation, enregistrer, rejouer : un seul chemin.

Les outils MCP (`analysis_plan_*`, `map_chantier_*`, `pptx_plan_*`,
`recette_*`) et la ligne de commande `aiw recette` appellent **ces**
fonctions. C'est ce qui garantit qu'une recette rejouee sans agent passe par
exactement la meme construction, la meme fenetre et la meme ecriture qu'un
travail conduit par l'agent : il n'existe pas de seconde sequence qui pourrait
deriver de la premiere.

Chaque famille est decrite par un adaptateur a trois gestes -- construire,
preparer (la requete de validation, sans rien ecrire), abandonner. Le reste --
la fenetre, le sort du plan sur un refus, l'ecriture de la recette -- est
commun.

Invariants du depot, tels qu'ils s'appliquent ici :

1. chaque chemin, y compris celui de la recette, passe par
   `WorkspaceGuard.resolve()` ;
2. rien n'est ecrit avant `runtime.approve()` -- la recette pas plus que le
   resultat. La fenetre dit qu'une recette sera enregistree, et ou.

Ce module n'importe rien de `aiw.tools` au chargement : les outils l'importent,
et l'inverse ferait un cycle quand la ligne de commande le charge en premier.
"""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..approval.types import KIND_MAPPING, KIND_POWERPOINT, KIND_TEXT, ApprovalRequest
from ..errors import AiwError, ApprovalDenied, ApprovalExpired, DocumentError
from ..security.paths import BACKUP_DIRNAME
from . import format as fmt
from .declarations import DeclarationEnAttente

if TYPE_CHECKING:
    from ..runtime import Runtime

#: Rendu a la place d'une decision quand la configuration ne demande pas de
#: validation (`powerpoint.require_approval_for_writes = false`).
APPROBATION_NON_REQUISE = {"approved": True, "scope": "not_required", "backend": "policy"}

#: Au-dela, `recette_lister` s'arrete : un dossier de recettes n'en porte pas
#: des milliers, et une liste qui le ferait ne se lirait plus.
MAX_RECETTES_LISTEES = 200


# ================================================================ adaptateurs


@dataclass
class Construction:
    """Un plan construit : son identifiant, son empreinte, la reponse de l'outil."""

    famille: str
    ident: str
    empreinte: str
    reponse: dict[str, Any]


@dataclass
class Preparation:
    """Ce qu'il faut pour executer un plan construit.

    `request` vaut `None` quand la configuration ne demande aucune validation.
    `appliquer` ecrit ; elle n'est appelee qu'apres la validation.
    """

    request: ApprovalRequest | None
    appliquer: Callable[[], dict[str, Any]]


class _Adaptateur:
    famille: str
    #: Nom de l'outil qui construit, pour les messages.
    outil_construction: str

    def construire(self, runtime: Runtime, declaration: dict[str, Any]) -> Construction:
        raise NotImplementedError

    def preparer(self, runtime: Runtime, ident: str, empreinte: str) -> Preparation:
        raise NotImplementedError

    def abandonner(self, runtime: Runtime, ident: str) -> None:
        raise NotImplementedError


class _Analyse(_Adaptateur):
    famille = fmt.FAMILLE_ANALYSE
    outil_construction = "analysis_plan_construire"

    def construire(self, runtime: Runtime, declaration: dict[str, Any]) -> Construction:
        reponse = runtime.analysis_plan().construire(
            declaration["sources"], declaration["etapes"], declaration["sortie"]
        )
        return Construction(self.famille, reponse["plan_id"], reponse["empreinte"], reponse)

    def preparer(self, runtime: Runtime, ident: str, empreinte: str) -> Preparation:
        controleur = runtime.analysis_plan()
        preview = controleur.preview_executer(ident, empreinte)
        request = ApprovalRequest(
            kind=KIND_TEXT,
            action=preview.action,
            details=list(preview.details),
            body=preview.body,
            session_key=None,
        )
        return Preparation(request, lambda: controleur.apply_executer(preview))

    def abandonner(self, runtime: Runtime, ident: str) -> None:
        runtime.analysis_plans().retirer(ident)


class _Cartographie(_Adaptateur):
    famille = fmt.FAMILLE_CARTOGRAPHIE
    outil_construction = "map_chantier_construire"

    def construire(self, runtime: Runtime, declaration: dict[str, Any]) -> Construction:
        from ..controllers.chantier import construire_chantier

        reponse = construire_chantier(
            runtime.guard(),
            runtime.config.mapping,
            runtime.chantiers(),
            declaration["working_crs"],
            declaration["sources"],
            declaration["sortie"],
            declaration.get("steps"),
        )
        return Construction(self.famille, reponse["chantier_id"], reponse["empreinte"], reponse)

    def preparer(self, runtime: Runtime, ident: str, empreinte: str) -> Preparation:
        from ..controllers import chantier

        guard, registre = runtime.guard(), runtime.chantiers()
        preparee = chantier.preparer(guard, registre, ident, empreinte)
        request = ApprovalRequest(
            kind=KIND_MAPPING,
            action=preparee.action,
            body=preparee.body,
            graphe=preparee.graphe,
            session_key=None,
        )
        return Preparation(request, lambda: chantier.appliquer(guard, registre, preparee))

    def abandonner(self, runtime: Runtime, ident: str) -> None:
        runtime.chantiers().retirer(ident)


class _PowerPoint(_Adaptateur):
    famille = fmt.FAMILLE_POWERPOINT
    outil_construction = "pptx_plan_add"

    def construire(self, runtime: Runtime, declaration: dict[str, Any]) -> Construction:
        charges = charges_powerpoint(declaration["etapes"])
        reponse = runtime.powerpoint().plan_add(declaration["path"], charges)
        # Un plan PowerPoint n'a pas d'empreinte : il est resimule contre le
        # document a chaque apercu, et c'est l'empreinte du fichier qui garde
        # l'ecriture.
        return Construction(self.famille, reponse["plan_id"], "", reponse)

    def preparer(self, runtime: Runtime, ident: str, empreinte: str) -> Preparation:
        from ..tools._common import document_session_key

        controleur = runtime.powerpoint()
        preview = controleur.preview_plan(ident)
        request = None
        if runtime.config.powerpoint.require_approval_for_writes:
            request = ApprovalRequest(
                kind=KIND_POWERPOINT,
                action=preview.action,
                details=list(preview.details),
                body=preview.body,
                session_key=document_session_key(preview),
            )
        return Preparation(request, lambda: controleur.apply_plan(preview))

    def abandonner(self, runtime: Runtime, ident: str) -> None:
        runtime.powerpoint().plans.oublier(ident)


_ADAPTATEURS: dict[str, _Adaptateur] = {
    a.famille: a for a in (_Analyse(), _Cartographie(), _PowerPoint())
}


def _adaptateur(famille: str) -> _Adaptateur:
    try:
        return _ADAPTATEURS[famille]
    except KeyError:
        raise fmt.RecetteError(
            f"Famille {famille!r} non rejouable. Familles : {', '.join(_ADAPTATEURS)}."
        ) from None


def declaration_powerpoint(path: str, etapes: list[Any]) -> dict[str, Any]:
    """La declaration d'un plan PowerPoint, telle que l'agent l'a ecrite.

    Les operations sont gardees **sous leur forme exposee** (`ajouter_image`,
    pas `add_image`) : au rejeu, elles repassent par le meme schema pydantic
    et la meme traduction que l'outil, et une recette retouchee a la main est
    refusee exactement comme un appel fautif le serait.
    """
    return {
        "path": path,
        "etapes": [
            e.model_dump(mode="json") if hasattr(e, "model_dump") else dict(e) for e in etapes
        ],
    }


def charges_powerpoint(etapes: Any) -> list[dict[str, Any]]:
    """Les etapes exposees, validees par le schema de l'outil, traduites pour
    le controleur -- par la meme fonction que `pptx_plan_add`."""
    from pydantic import TypeAdapter, ValidationError

    from ..tools.powerpoint_models import OperationPowerPoint
    from ..tools.powerpoint_tools import _charge_de_controleur

    if not isinstance(etapes, list) or not etapes:
        raise DocumentError("Un plan PowerPoint porte une liste d'etapes non vide.")
    try:
        operations = TypeAdapter(list[OperationPowerPoint]).validate_python(etapes)
    except ValidationError as exc:
        erreurs = "; ".join(
            f"etape {'.'.join(str(p) for p in e['loc'])} : {e['msg']}" for e in exc.errors()[:5]
        )
        raise DocumentError(f"Etapes PowerPoint invalides -- {erreurs}") from None
    return [_charge_de_controleur(op) for op in operations]


# ================================================================ construire


def construire(
    runtime: Runtime,
    famille: str,
    declaration: dict[str, Any],
    *,
    garder_declaration: bool = True,
) -> Construction:
    """Construit un plan depuis sa declaration. Synchrone : a appeler dans un thread.

    La declaration est d'abord **normalisee** -- chaque chemin ramene au
    relatif par le gardien -- et c'est elle que la famille construit : la
    recette decrit donc exactement ce qui a ete calcule.
    """
    adaptateur = _adaptateur(famille)
    guard = runtime.guard()
    normalisee = fmt.normaliser(guard, famille, declaration)
    construction = adaptateur.construire(runtime, normalisee)
    if garder_declaration:
        controle = {
            "empreinte": construction.empreinte or None,
            "sources": fmt.empreintes_sources(guard, famille, normalisee),
        }
        runtime.declarations().poser(
            famille, construction.ident, DeclarationEnAttente(normalisee, controle)
        )
    return construction


# ================================================================ executer


@dataclass
class _CibleRecette:
    fichier: Path
    affiche: str
    existe: bool


def _cible_recette(runtime: Runtime, famille: str, attente: DeclarationEnAttente) -> _CibleRecette:
    guard = runtime.guard()
    sortie = next(
        (c.valeur for c in fmt.champs_chemin(famille, attente.declaration) if c.sortie), None
    )
    if not isinstance(sortie, str):
        raise fmt.RecetteError("La declaration n'a pas de sortie : pas de nom pour la recette.")
    relatif = fmt.chemin_par_defaut(runtime.config.recettes.dossier, famille, sortie)
    fichier = fmt.resoudre_fichier(guard, relatif, doit_exister=False)
    return _CibleRecette(fichier=fichier, affiche=guard.display(fichier), existe=fichier.exists())


def _ecrire_recette(
    runtime: Runtime,
    famille: str,
    attente: DeclarationEnAttente,
    cible: _CibleRecette,
    origine: str,
) -> dict[str, Any]:
    """Ecrit la recette. **N'echoue jamais** : le travail est deja ecrit.

    Un echec ici -- disque plein, fichier verrouille -- ne doit pas faire
    passer pour rate un travail qui a reussi. Il est rendu dans le resultat,
    avec ce qu'il faut faire.
    """
    guard = runtime.guard()
    sauvegarde = None
    try:
        if cible.fichier.exists():
            horodatage = datetime.now().strftime("%Y%m%d-%H%M%S")
            copie = guard.internal_dir(BACKUP_DIRNAME) / (
                f"{cible.fichier.name.removesuffix(fmt.SUFFIXE)}-{horodatage}{fmt.SUFFIXE}"
            )
            shutil.copy2(cible.fichier, copie)
            sauvegarde = guard.display(copie)
        recette = fmt.nouvelle(
            famille, attente.declaration, origine=origine, controle=attente.controle
        )
        guard.ensure_parent(cible.fichier)
        fmt.ecrire(cible.fichier, recette, cible.affiche)
    except (OSError, AiwError) as exc:
        message = exc.message if isinstance(exc, AiwError) else f"{type(exc).__name__}: {exc}"
        return {
            "enregistree": False,
            "chemin": cible.affiche,
            "erreur": message,
            "a_faire": (
                "Le travail lui-meme est ecrit ; seule sa recette manque. Dis-le a "
                "l'utilisateur : sans recette, le refaire demandera de repasser par un agent."
            ),
        }
    return {
        "enregistree": True,
        "chemin": cible.affiche,
        "backup": sauvegarde,
        "rejouer": f"aiw recette rejouer {cible.affiche}",
    }


async def executer(
    runtime: Runtime,
    famille: str,
    ident: str,
    empreinte: str,
    *,
    origine: str,
    details: list[tuple[str, str]] | None = None,
    enregistrer_recette: bool = True,
) -> dict[str, Any]:
    """Soumet un plan construit a la validation, l'ecrit, enregistre sa recette.

    Sort du plan selon l'issue de la fenetre, comme avant ce module :

    * **refus** (`approval_denied`) -- le plan est retire : l'utilisateur l'a
      vu et ecarte, le garder ne servirait qu'a le rejouer contre son avis ;
    * **expiration** ou **fenetre impossible** -- le plan reste, soumissible
      de nouveau avec le meme identifiant : personne n'a rien decide.
    """
    adaptateur = _adaptateur(famille)
    preparation = await asyncio.to_thread(adaptateur.preparer, runtime, ident, empreinte)

    registre = runtime.declarations()
    attente = registre.obtenir(famille, ident) if enregistrer_recette else None
    cible: _CibleRecette | None = None
    probleme_recette: str | None = None
    if attente is not None and runtime.config.recettes.enregistrer:
        try:
            cible = await asyncio.to_thread(_cible_recette, runtime, famille, attente)
        except AiwError as exc:
            # Une recette qu'on ne sait pas ou poser ne bloque pas le travail :
            # la fenetre le dit, et l'utilisateur decide en le sachant.
            probleme_recette = exc.message

    if preparation.request is not None:
        request = preparation.request
        request.details = list(request.details) + list(details or [])
        if cible is not None:
            request.details.append(
                (
                    "Recette",
                    f"{cible.affiche} -- "
                    + ("REMPLACEE (sauvegarde prealable)" if cible.existe else "enregistree")
                    + ", rejouable par `aiw recette rejouer`",
                )
            )
        elif probleme_recette:
            request.details.append(("Recette", f"NON enregistree : {probleme_recette}"))
        try:
            decision = await runtime.approve(request)
        except ApprovalExpired:
            raise
        except ApprovalDenied:
            adaptateur.abandonner(runtime, ident)
            registre.retirer(famille, ident)
            raise
    else:
        decision = dict(APPROBATION_NON_REQUISE)

    resultat = await asyncio.to_thread(preparation.appliquer)
    registre.retirer(famille, ident)
    if cible is not None and attente is not None:
        resultat["recette"] = await asyncio.to_thread(
            _ecrire_recette, runtime, famille, attente, cible, origine
        )
    elif probleme_recette:
        resultat["recette"] = {"enregistree": False, "erreur": probleme_recette}
    return {"ok": True, **resultat, "approval": decision}


# ================================================================ rejouer


async def rejouer(
    runtime: Runtime,
    chemin: str,
    *,
    sources: dict[str, str] | None = None,
    sortie: str | None = None,
    origine: str,
) -> dict[str, Any]:
    """Reconstruit une recette et l'execute, sous une seule fenetre.

    Le rejeu n'ecrit pas de nouvelle recette : celle qu'on rejoue existe deja,
    et un rejeu sur d'autres sources ne doit pas l'ecraser en silence.

    Tout plan construit pour ce rejeu est abandonne s'il n'aboutit pas, quelle
    qu'en soit la raison : son identifiant n'a ete rendu a personne, et
    personne ne pourrait le resoumettre. Rejouer de nouveau reconstruit tout.
    """
    guard = runtime.guard()
    fichier = fmt.resoudre_fichier(guard, chemin, doit_exister=True)
    affiche = guard.display(fichier)
    recette = await asyncio.to_thread(fmt.lire, guard, affiche)
    declaration = fmt.parametrer(recette, sources=sources, sortie=sortie)
    actuelles = await asyncio.to_thread(
        fmt.empreintes_sources, guard, recette.famille, declaration
    )
    constats = fmt.ecarts(recette, actuelles)

    adaptateur = _adaptateur(recette.famille)
    try:
        construction = await asyncio.to_thread(
            construire, runtime, recette.famille, declaration, garder_declaration=False
        )
    except AiwError as exc:
        raise fmt.RecetteError(
            f"La recette {affiche} n'a pas pu etre reconstruite -- [{exc.code}] {exc.message}",
            hint=exc.hint
            or "Corrige la cause ci-dessus (source absente, colonne renommee...) puis rejoue.",
        ) from None
    except Exception as exc:  # noqa: BLE001 - la ligne de commande n'a pas d'autre filet
        raise fmt.RecetteError(
            f"La recette {affiche} n'a pas pu etre reconstruite -- erreur inattendue "
            f"{type(exc).__name__}: {exc}",
            hint="Signale-le avec issue_report : une recette valide ne devrait jamais "
            "produire d'erreur interne.",
        ) from None

    details = [("Recette rejouee", affiche)]
    details += [("Ecart", constat) for constat in constats] or [
        ("Sources", "identiques a l'enregistrement de la recette")
    ]
    try:
        resultat = await executer(
            runtime,
            recette.famille,
            construction.ident,
            construction.empreinte,
            origine=origine,
            details=details,
            enregistrer_recette=False,
        )
    except BaseException:
        adaptateur.abandonner(runtime, construction.ident)
        raise
    resultat["recette"] = {
        "chemin": affiche,
        "rejouee": True,
        "famille": recette.famille,
        "ecarts": constats,
    }
    return resultat


# ================================================================ lister


def lister(runtime: Runtime) -> dict[str, Any]:
    """Les recettes du dossier des recettes, lisibles ou non. Lecture seule.

    Une recette illisible n'interrompt pas la liste : elle y figure avec son
    erreur, pour que l'utilisateur sache laquelle reparer.
    """
    guard = runtime.guard()
    dossier_relatif = fmt.verifier_relatif(runtime.config.recettes.dossier, "recettes.dossier")
    dossier = guard.resolve(dossier_relatif)
    rendu: dict[str, Any] = {
        "dossier": dossier_relatif,
        "enregistrement": runtime.config.recettes.enregistrer,
        "recettes": [],
    }
    if not dossier.is_dir():
        rendu["note"] = (
            "Aucune recette : le dossier n'existe pas encore. Une recette y est ecrite a "
            "chaque execution validee d'un plan d'analyse, d'un chantier "
            "cartographique ou d'un plan PowerPoint."
        )
        return rendu
    fichiers = sorted(p for p in dossier.rglob(f"*{fmt.SUFFIXE}") if p.is_file())
    for fichier in fichiers[:MAX_RECETTES_LISTEES]:
        affiche = guard.display(fichier)
        try:
            recette = fmt.lire(guard, affiche)
        except AiwError as exc:
            rendu["recettes"].append({"chemin": affiche, "lisible": False, "erreur": exc.message})
            continue
        rendu["recettes"].append(
            {
                "chemin": affiche,
                "lisible": True,
                "famille": recette.famille,
                "titre": recette.titre,
                "creee_le": recette.creee_le,
                "sortie": recette.sortie(),
                "sources": recette.sources(),
                "rejouer": f"aiw recette rejouer {affiche}",
            }
        )
    if len(fichiers) > MAX_RECETTES_LISTEES:
        rendu["tronque"] = f"{len(fichiers)} recettes, {MAX_RECETTES_LISTEES} listees."
    return rendu


__all__ = [
    "APPROBATION_NON_REQUISE",
    "Construction",
    "charges_powerpoint",
    "construire",
    "declaration_powerpoint",
    "executer",
    "lister",
    "rejouer",
]
