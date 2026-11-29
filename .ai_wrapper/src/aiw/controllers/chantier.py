"""Colle du chantier cartographique : lecture de la declaration, apercu, ecriture.

Ce code vivait dans le corps des outils `map_chantier_*`. Il en est sorti pour
une raison precise : un chantier doit pouvoir etre **rejoue sans agent**, par
la ligne de commande `aiw recette rejouer`, et deux copies de la sequence
apercu -> validation -> sauvegarde -> ecriture finiraient par diverger. Les
outils MCP et la recette appellent donc les memes fonctions.

Les deux invariants du depot tiennent ici comme avant :

1. chaque chemin -- source, voisin de `.shp`, sortie, fichier remplace --
   passe par `WorkspaceGuard.resolve()` ;
2. `appliquer()` n'est appelee qu'apres la validation de l'utilisateur ;
   l'apercu qu'elle suppose est construit par `preparer()`, qui n'ecrit rien.
   Ce module ne parle jamais au portail lui-meme.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import MappingConfig
from ..errors import MappingError
from ..mapping.chantier import (
    Chantier,
    ChantierConstruit,
    EtapeChantier,
    SortieChantier,
    SourceRaster,
    SourceVecteur,
    construire,
    corps_chantier,
    executer,
)
from ..mapping.chantier_graphe import graphe_depuis_structure
from ..mapping.chantiers_ouverts import RegistreChantiers
from ..mapping.travail import project_dir_depuis_environnement
from ..security.paths import BACKUP_DIRNAME, WorkspaceGuard

#: Plafonds d'une source : ils viennent de la configuration de l'utilisateur
#: (`mapping.max_features`, `max_raster_pixels`, `max_raster_bytes`,
#: `default_resampling_*`), **jamais d'un parametre d'outil**. Un plafond que
#: l'agent pourrait passer lui-meme serait un garde-fou qu'il releverait a sa
#: convenance -- et le message de refus renverrait a un reglage sans effet.
#: La methode de reechantillonnage d'une source se declare, elle, dans son
#: `spec` (`reechantillonnage`), qui est affiche a la validation.
_CLES_DE_PLAFOND = {
    "max_features": "mapping.max_features",
    "max_pixels": "mapping.max_raster_pixels",
    "max_bytes": "mapping.max_raster_bytes",
    "default_resampling": "mapping.default_resampling_continuous / _categorical",
}

#: Suffixes d'un shapefile a resoudre a cote du `.shp` principal, s'ils
#: existent -- meme liste et meme logique que
#: `tests/test_mapping_refonte_carte.py::_sidecars_shp`.
_SUFFIXES_SIDECARS_SHP = (".dbf", ".shx", ".prj")

_CLES_SOURCE_REQUISES = ("nom", "chemin", "display_path")
_CLES_ETAPE_REQUISES = ("nom_sortie", "famille", "operation", "entrees")
_CLES_SORTIE_REQUISES = ("layer_id", "chemin", "display_path")

#: Fichiers qu'une sortie ecrit a cote du fichier principal : un `.shp` en
#: porte quatre, une grille `.asc` son `.prj`. Remplacer le principal sans
#: sauvegarder ses voisins laisserait une sauvegarde inutilisable.
_VOISINS_DE_SORTIE = {
    ".shp": (".dbf", ".shx", ".prj", ".cpg"),
    ".asc": (".prj",),
}


def _sidecars_shp(guard: WorkspaceGuard, chemin: Any) -> dict[str, Any]:
    """Les voisins d'un `.shp` qui existent reellement, chacun resolu par le
    meme gardien que le fichier principal (invariant n1 du depot : aucun
    chemin n'atteint le disque sans passer par `resolve()`)."""
    sidecars: dict[str, Any] = {}
    for suffixe in _SUFFIXES_SIDECARS_SHP:
        candidat = chemin.with_suffix(suffixe)
        if not candidat.exists():
            continue
        sidecars[suffixe] = guard.resolve(
            guard.display(candidat), must_exist=True, must_be_file=True
        )
    return sidecars


def fichiers_remplaces(guard: WorkspaceGuard, chemin: Path) -> list[Path]:
    """Ce que l'ecriture de `chemin` remplacerait, chaque voisin resolu par le
    gardien (invariant n1 : aucun chemin n'atteint le disque sans `resolve()`)."""
    candidats = [chemin] + [
        chemin.with_suffix(s) for s in _VOISINS_DE_SORTIE.get(chemin.suffix.lower(), ())
    ]
    return [
        guard.resolve(guard.display(c), must_exist=True, must_be_file=True)
        for c in candidats
        if c.exists()
    ]


def sauvegarder(guard: WorkspaceGuard, fichiers: list[Path]) -> list[str]:
    """Copie chaque fichier remplace dans le dossier de sauvegarde, comme le
    font l'analyse et les documents Office. Sans condition : un fichier
    geographique remplace est souvent le seul releve qui existe."""
    horodatage = datetime.now().strftime("%Y%m%d-%H%M%S")
    copies: list[str] = []
    for fichier in fichiers:
        copie = guard.internal_dir(BACKUP_DIRNAME) / f"{fichier.stem}-{horodatage}{fichier.suffix}"
        shutil.copy2(fichier, copie)
        copies.append(guard.display(copie))
    return copies


def _source_depuis_dict(
    guard: WorkspaceGuard, reglages: MappingConfig, index: int, entree: Any
) -> Any:
    """Une `SourceVecteur`/`SourceRaster` depuis un dict caller-fourni --
    chemin deja resolu par le gardien de l'utilisateur avant d'atteindre le
    constructeur, qui n'en resout aucun lui-meme (voir `chantier.py`)."""
    if not isinstance(entree, dict):
        raise MappingError(
            f"Source #{index} : attendu un objet {{'nom', 'chemin', 'display_path', ...}}, "
            f"reçu {type(entree).__name__}."
        )
    manquantes = [c for c in _CLES_SOURCE_REQUISES if c not in entree]
    if manquantes:
        raise MappingError(
            f"Source #{index} : clé(s) manquante(s) {manquantes} "
            f"(obligatoires : {list(_CLES_SOURCE_REQUISES)})."
        )
    plafonds = [cle for cle in _CLES_DE_PLAFOND if cle in entree]
    if plafonds:
        raise MappingError(
            f"Source #{index} : {', '.join(plafonds)} ne se passe(nt) pas en paramètre. "
            "Les plafonds sont réglés par l'utilisateur dans sa configuration ("
            + ", ".join(_CLES_DE_PLAFOND[c] for c in plafonds)
            + ") : un garde-fou que l'agent fixerait lui-même n'en serait pas un.",
            hint="Retire ces clés. Si un plafond bloque réellement le travail, dis-le à "
            "l'utilisateur avec le compte réel rendu par le refus : c'est à lui de le "
            "relever dans ~/.aiw/config.json.",
        )

    nom = str(entree["nom"])
    display_path = str(entree["display_path"])
    role = str(entree.get("role", "donnee"))
    type_source = str(entree.get("type", "vecteur"))
    if type_source not in ("vecteur", "raster"):
        raise MappingError(
            f"Source '{nom}' : type {type_source!r} inconnu. Attendu 'vecteur' ou 'raster'."
        )

    chemin = guard.resolve(str(entree["chemin"]), must_exist=True, must_be_file=True)

    if type_source == "raster":
        try:
            return SourceRaster(
                nom=nom,
                chemin=chemin,
                display_path=display_path,
                spec=dict(entree.get("spec") or {}),
                max_pixels=reglages.max_raster_pixels,
                max_bytes=reglages.max_raster_bytes,
                default_resampling={
                    "continu": reglages.default_resampling_continuous,
                    "categoriel": reglages.default_resampling_categorical,
                },
                role=role,
            )
        except (TypeError, ValueError) as exc:
            raise MappingError(f"Source raster '{nom}' malformée : {exc}") from None

    kwargs: dict[str, Any] = {
        "nom": nom,
        "chemin": chemin,
        "display_path": display_path,
        "role": role,
        "max_features": reglages.max_features,
    }
    if "spec" in entree:
        kwargs["spec"] = entree["spec"]
    if chemin.suffix.lower() == ".shp":
        sidecars = _sidecars_shp(guard, chemin)
        if sidecars:
            kwargs["sidecars"] = sidecars

    try:
        return SourceVecteur(**kwargs)
    except (TypeError, ValueError) as exc:
        raise MappingError(f"Source vectorielle '{nom}' malformée : {exc}") from None


def _etape_depuis_dict(index: int, entree: Any) -> EtapeChantier:
    if not isinstance(entree, dict):
        raise MappingError(f"Étape #{index} : attendu un objet, reçu {type(entree).__name__}.")
    manquantes = [c for c in _CLES_ETAPE_REQUISES if c not in entree]
    if manquantes:
        raise MappingError(
            f"Étape #{index} : clé(s) manquante(s) {manquantes} "
            f"(obligatoires : {list(_CLES_ETAPE_REQUISES)})."
        )
    try:
        entrees = tuple(str(e) for e in entree["entrees"])
    except TypeError as exc:
        raise MappingError(
            f"Étape #{index} : 'entrees' doit être une liste de noms."
        ) from exc

    try:
        return EtapeChantier(
            nom_sortie=str(entree["nom_sortie"]),
            famille=str(entree["famille"]),
            operation=str(entree["operation"]),
            entrees=entrees,
            params=dict(entree.get("params") or {}),
            emprise=entree.get("emprise"),
        )
    except (TypeError, ValueError) as exc:
        raise MappingError(
            f"Étape #{index} ({entree.get('nom_sortie')!r}) malformée : {exc}"
        ) from None


def _sortie_depuis_dict(guard: WorkspaceGuard, entree: Any) -> SortieChantier:
    if not isinstance(entree, dict):
        raise MappingError(f"'sortie' doit être un objet, reçu {type(entree).__name__}.")
    manquantes = [c for c in _CLES_SORTIE_REQUISES if c not in entree]
    if manquantes:
        raise MappingError(
            f"'sortie' : clé(s) manquante(s) {manquantes} "
            f"(obligatoires : {list(_CLES_SORTIE_REQUISES)})."
        )
    chemin = guard.resolve(str(entree["chemin"]), must_exist=False)
    try:
        return SortieChantier(
            layer_id=str(entree["layer_id"]),
            chemin=chemin,
            display_path=str(entree["display_path"]),
            crs=entree.get("crs"),
        )
    except (TypeError, ValueError) as exc:
        raise MappingError(f"'sortie' malformée : {exc}") from None


def construire_chantier(
    guard: WorkspaceGuard,
    reglages: MappingConfig,
    registre: RegistreChantiers,
    working_crs: str,
    sources: list[dict[str, Any]],
    sortie: dict[str, Any],
    steps: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Lit la declaration, execute le chantier dans le dossier de travail,
    l'enregistre. Rien n'est ecrit chez l'utilisateur."""
    if not isinstance(sources, list):
        raise MappingError("'sources' doit être une liste d'objets.")
    if steps is not None and not isinstance(steps, list):
        raise MappingError("'steps' doit être une liste d'objets, ou absent.")
    sources_objets = tuple(
        _source_depuis_dict(guard, reglages, i, entree) for i, entree in enumerate(sources)
    )
    etapes_objets = tuple(
        _etape_depuis_dict(i, entree) for i, entree in enumerate(steps or [])
    )
    sortie_objet = _sortie_depuis_dict(guard, sortie)

    chantier = Chantier(
        working_crs=working_crs,
        sources=sources_objets,
        etapes=etapes_objets,
        sortie=sortie_objet,
    )
    construit = construire(
        chantier, guard, project_dir=project_dir_depuis_environnement()
    )
    chantier_id = registre.enregistrer(construit)
    return {
        "chantier_id": chantier_id,
        "texte": corps_chantier(construit),
        "graphe": graphe_depuis_structure(construit.structure),
        "empreinte": construit.empreinte,
        "alerte_travail": construit.alerte_travail,
    }


@dataclass
class ExecutionPreparee:
    """Ce que `preparer()` rend : l'apercu a soumettre, et de quoi ecrire.

    Un apercu, pas une requete de validation : comme les autres controleurs,
    celui-ci ne parle jamais au portail. C'est la couche qui l'appelle
    (`aiw.recettes.service`) qui soumet l'apercu, et elle seule.
    """

    chantier_id: str
    empreinte: str
    construit: ChantierConstruit
    action: str
    body: str
    graphe: dict[str, Any] | None


def preparer(
    guard: WorkspaceGuard, registre: RegistreChantiers, chantier_id: str, empreinte: str
) -> ExecutionPreparee:
    """L'apercu a montrer avant d'ecrire. N'ecrit rien."""
    construit = registre.get(chantier_id)
    remplaces = fichiers_remplaces(guard, construit.chantier.sortie.chemin)
    corps = corps_chantier(construit)
    if remplaces:
        corps = (
            "ATTENTION : fichier(s) existant(s) remplacé(s), sauvegardé(s) avant "
            "l'écriture -- " + ", ".join(guard.display(f) for f in remplaces) + "\n\n" + corps
        )
    return ExecutionPreparee(
        chantier_id=chantier_id,
        empreinte=empreinte,
        construit=construit,
        action=("REMPLACER " if remplaces else "Écrire ")
        + construit.chantier.sortie.display_path,
        body=corps,
        graphe=graphe_depuis_structure(construit.structure),
    )


def appliquer(
    guard: WorkspaceGuard, registre: RegistreChantiers, preparee: ExecutionPreparee
) -> dict[str, Any]:
    """Sauvegarde ce qui sera remplace, ecrit, retire le chantier du registre.

    A n'appeler qu'apres la validation de la requete de `preparer()`.
    """
    construit = preparee.construit
    # Relu apres la fenetre : un fichier apparu pendant qu'elle etait
    # ouverte serait sinon ecrase sans copie.
    sauvegardes = sauvegarder(guard, fichiers_remplaces(guard, construit.chantier.sortie.chemin))
    resultat = executer(construit, preparee.empreinte)
    registre.retirer(preparee.chantier_id)
    # Le chemin rendu est relatif au dossier autorise, comme partout ailleurs :
    # un chemin absolu ne dit rien de plus a l'agent, et il ne se rejoue pas.
    resultat["chemin"] = guard.display(Path(resultat["chemin"]))
    resultat["backup"] = sauvegardes or None
    return resultat


__all__ = [
    "ExecutionPreparee",
    "appliquer",
    "construire_chantier",
    "fichiers_remplaces",
    "preparer",
    "sauvegarder",
]
