"""Le fichier de recette : forme, chemins relatifs, lecture et ecriture.

Une recette est un objet JSON :

```json
{
  "format": "aiw-recette",
  "version": 1,
  "famille": "analyse" | "cartographie" | "powerpoint",
  "titre": "...",
  "creee_le": "2026-09-30T10:00:00+00:00",
  "origine": "analysis_plan_executer",
  "declaration": { ... les arguments exacts de l'outil de construction ... },
  "controle": {
    "empreinte": "...",
    "sources": [{"nom": "...", "chemin": "...", "empreinte": "..."}]
  },
  "rejouer": "aiw recette rejouer recettes/....recette.json"
}
```

**Tout chemin d'une recette est relatif au dossier autorise**, ecrit avec des
`/`. C'est ce qui la rend rejouable : un chemin absolu ne survit ni a un
changement de machine, ni a un dossier autorise deplace. Un chemin absolu
fourni par l'agent -- que le gardien accepte s'il tombe dans le dossier -- est
donc **ramene au relatif** a l'enregistrement, et une recette qui porte un
chemin absolu, un `..` ou un `~` est refusee a la lecture, avant tout calcul.
"""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from ..controllers.excel import file_digest
from ..errors import AiwError, PathOutsideWorkspace
from ..security.paths import WorkspaceGuard

FORMAT = "aiw-recette"
VERSION = 1
SUFFIXE = ".recette.json"

FAMILLE_ANALYSE = "analyse"
FAMILLE_CARTOGRAPHIE = "cartographie"
FAMILLE_POWERPOINT = "powerpoint"
FAMILLES = (FAMILLE_ANALYSE, FAMILLE_CARTOGRAPHIE, FAMILLE_POWERPOINT)

#: Une recette est une declaration, pas un jeu de donnees : au-dela, ce n'est
#: plus une recette qu'on lit, et la lire en entier en memoire n'a pas de sens.
TAILLE_MAX_OCTETS = 2 * 1024 * 1024

_SCHEMA_URL = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*:")

#: Cles de premier niveau de la declaration, par famille : ce sont les
#: arguments de l'outil de construction, ni plus ni moins.
_CLES_DECLARATION: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # (obligatoires, facultatives)
    FAMILLE_ANALYSE: (("sources", "etapes", "sortie"), ()),
    FAMILLE_CARTOGRAPHIE: (("working_crs", "sources", "sortie"), ("steps",)),
    FAMILLE_POWERPOINT: (("path", "etapes"), ()),
}

#: Cles d'une etape PowerPoint qui designent un fichier du dossier autorise.
_CLES_CHEMIN_POWERPOINT = ("image_path",)


class RecetteError(AiwError):
    """Refus portant sur une recette : son fichier, sa forme, ses chemins, son rejeu."""

    code = "recette_error"
    hint = (
        "recette_lister (ou `aiw recette lister`) donne les recettes du dossier "
        "autorise et dit lesquelles sont illisibles ; la documentation `recettes` "
        "decrit leur format."
    )


# ------------------------------------------------------------------ chemins


@dataclass(frozen=True)
class ChampChemin:
    """Un chemin de la declaration : ou il est, comment le lire, comment le poser."""

    ou: str
    valeur: Any
    poser: Callable[[str], None]
    #: Nom de la source qu'il designe, s'il en designe une.
    source: str | None = None
    #: Vrai pour le fichier que l'execution ecrit.
    sortie: bool = False


def champs_chemin(famille: str, declaration: dict[str, Any]) -> Iterator[ChampChemin]:
    """Chaque chemin de fichier que porte la declaration, en place.

    Ne verifie pas la forme : une cle absente ou d'un mauvais type est
    simplement ignoree ici, et refusee plus tard par la construction, avec le
    message de la famille.
    """

    def poseur(conteneur: dict[str, Any], cle: str) -> Callable[[str], None]:
        def poser(valeur: str) -> None:
            conteneur[cle] = valeur

        return poser

    if famille in (FAMILLE_ANALYSE, FAMILLE_CARTOGRAPHIE):
        for i, source in enumerate(_liste(declaration.get("sources"))):
            if isinstance(source, dict) and "chemin" in source:
                yield ChampChemin(
                    ou=f"sources[{i}].chemin",
                    valeur=source["chemin"],
                    poser=poseur(source, "chemin"),
                    source=str(source.get("nom", i)),
                )
        sortie = declaration.get("sortie")
        if famille == FAMILLE_ANALYSE and isinstance(sortie, dict):
            sortie = sortie.get("rapport")
            ou = "sortie.rapport.chemin"
        else:
            ou = "sortie.chemin"
        if isinstance(sortie, dict) and "chemin" in sortie:
            yield ChampChemin(
                ou=ou, valeur=sortie["chemin"], poser=poseur(sortie, "chemin"), sortie=True
            )
    elif famille == FAMILLE_POWERPOINT:
        if "path" in declaration:
            yield ChampChemin(
                ou="path",
                valeur=declaration["path"],
                poser=poseur(declaration, "path"),
                sortie=True,
            )
        for i, etape in enumerate(_liste(declaration.get("etapes"))):
            if not isinstance(etape, dict):
                continue
            for cle in _CLES_CHEMIN_POWERPOINT:
                if cle in etape and etape[cle] is not None:
                    yield ChampChemin(
                        ou=f"etapes[{i}].{cle}", valeur=etape[cle], poser=poseur(etape, cle)
                    )


def _liste(valeur: Any) -> list[Any]:
    return valeur if isinstance(valeur, list) else []


def verifier_relatif(brut: Any, ou: str) -> str:
    """Refuse tout chemin qui ne serait pas relatif au dossier autorise.

    Controle de **forme**, sans toucher au disque : il s'applique a une recette
    lue, avant qu'aucun gardien ne la voie. Le gardien reste le seul juge du
    confinement au moment de l'usage ; ce controle-ci dit seulement, avec un
    message clair, qu'une recette n'a pas a porter de chemin absolu.
    """
    if not isinstance(brut, str) or not brut.strip():
        raise RecetteError(f"{ou} : un chemin relatif au dossier autorise est attendu.")
    texte = brut.strip()
    if _SCHEMA_URL.match(texte) and not PureWindowsPath(texte).drive:
        raise RecetteError(f"{ou} : {texte!r} est une URL, pas un chemin de fichier.")
    if texte.startswith("~"):
        raise RecetteError(f"{ou} : {texte!r} designe le profil de l'utilisateur.")
    windows = PureWindowsPath(texte)
    if windows.is_absolute() or windows.drive or windows.root or PurePosixPath(texte).is_absolute():
        raise RecetteError(
            f"{ou} : {texte!r} est un chemin absolu. Une recette ne porte que des "
            "chemins relatifs au dossier autorise.",
            hint="Remplace-le par son chemin relatif au dossier autorise (par exemple "
            "'donnees/releves.csv').",
        )
    if ".." in windows.parts:
        raise RecetteError(f"{ou} : {texte!r} remonte hors du dossier ('..').")
    return texte.replace("\\", "/")


def relatif(guard: WorkspaceGuard, brut: Any, ou: str) -> str:
    """Le chemin ramene au relatif, apres passage par le gardien.

    Un chemin absolu qui tombe dans le dossier autorise est accepte par le
    gardien ; c'est ici qu'il devient relatif, pour que la recette survive a un
    dossier deplace.

    Un chemin hors du dossier leve `PathOutsideWorkspace`, avec son code : le
    refus est le meme que celui que la famille aurait oppose, seulement dit
    plus tot et avec l'endroit de la declaration en cause.
    """
    if not isinstance(brut, str):
        raise RecetteError(f"{ou} : un chemin est attendu, recu {type(brut).__name__}.")
    try:
        chemin = guard.resolve(brut)
    except PathOutsideWorkspace as exc:
        raise PathOutsideWorkspace(f"{ou} : {exc.message}", hint=exc.hint) from None
    return guard.display(chemin)


def normaliser(guard: WorkspaceGuard, famille: str, declaration: dict[str, Any]) -> dict[str, Any]:
    """Une copie de la declaration dont chaque chemin est relatif au dossier.

    Une valeur qui n'est pas une chaine est laissee telle quelle : c'est a la
    famille de la refuser, avec son propre message.
    """
    if not isinstance(declaration, dict):
        raise RecetteError(f"Declaration {famille} : un objet est attendu.")
    copie = copy.deepcopy(declaration)
    for champ in list(champs_chemin(famille, copie)):
        if isinstance(champ.valeur, str):
            champ.poser(relatif(guard, champ.valeur, champ.ou))
    return copie


# ------------------------------------------------------------------ recette


@dataclass(frozen=True)
class Recette:
    famille: str
    declaration: dict[str, Any]
    titre: str = ""
    creee_le: str = ""
    origine: str = ""
    controle: dict[str, Any] = field(default_factory=dict)
    version: int = VERSION

    def sortie(self) -> str | None:
        """Le fichier que la recette ecrit, relatif au dossier autorise."""
        for champ in champs_chemin(self.famille, self.declaration):
            if champ.sortie:
                return str(champ.valeur)
        return None

    def sources(self) -> dict[str, str]:
        """Les sources nommees de la recette, et leur chemin."""
        return {
            champ.source: str(champ.valeur)
            for champ in champs_chemin(self.famille, self.declaration)
            if champ.source is not None
        }

    def to_dict(self, chemin_recette: str | None = None) -> dict[str, Any]:
        rendu: dict[str, Any] = {
            "format": FORMAT,
            "version": self.version,
            "famille": self.famille,
            "titre": self.titre,
            "creee_le": self.creee_le,
            "origine": self.origine,
            "declaration": self.declaration,
            "controle": self.controle,
        }
        if chemin_recette:
            rendu["rejouer"] = f"aiw recette rejouer {chemin_recette}"
        return rendu


def nouvelle(
    famille: str,
    declaration: dict[str, Any],
    *,
    origine: str,
    controle: dict[str, Any],
) -> Recette:
    """Une recette neuve, datee maintenant, pour une declaration deja normalisee."""
    sortie = next((c.valeur for c in champs_chemin(famille, declaration) if c.sortie), "?")
    return Recette(
        famille=famille,
        declaration=declaration,
        titre=f"{famille} -> {sortie}",
        creee_le=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        origine=origine,
        controle=controle,
    )


def depuis_dict(brut: Any, quoi: str = "La recette") -> Recette:
    """Valide la forme d'une recette lue. Ne touche pas au disque."""
    if not isinstance(brut, dict):
        raise RecetteError(f"{quoi} : un objet JSON est attendu, recu {type(brut).__name__}.")
    if brut.get("format") != FORMAT:
        raise RecetteError(
            f"{quoi} n'est pas une recette aiw : champ 'format' = {brut.get('format')!r}, "
            f"attendu {FORMAT!r}."
        )
    version = brut.get("version")
    if version != VERSION:
        raise RecetteError(
            f"{quoi} est au format version {version!r} ; cette passerelle lit la version "
            f"{VERSION}.",
            hint="Une recette d'une version plus recente demande une passerelle a jour ; "
            "une recette plus ancienne doit etre reconstruite par un nouveau travail.",
        )
    famille = brut.get("famille")
    if famille not in FAMILLES:
        raise RecetteError(
            f"{quoi} : famille {famille!r} inconnue. Familles rejouables : "
            f"{', '.join(FAMILLES)}."
        )
    declaration = brut.get("declaration")
    if not isinstance(declaration, dict):
        raise RecetteError(f"{quoi} : 'declaration' doit etre un objet.")
    obligatoires, facultatives = _CLES_DECLARATION[famille]
    manquantes = [c for c in obligatoires if c not in declaration]
    if manquantes:
        raise RecetteError(
            f"{quoi} : la declaration {famille} n'a pas {', '.join(manquantes)} "
            f"(obligatoires : {', '.join(obligatoires)})."
        )
    inconnues = sorted(set(declaration) - set(obligatoires) - set(facultatives))
    if inconnues:
        raise RecetteError(
            f"{quoi} : cle(s) inconnue(s) dans la declaration {famille} : "
            f"{', '.join(inconnues)}."
        )
    for champ in list(champs_chemin(famille, declaration)):
        champ.poser(verifier_relatif(champ.valeur, f"{quoi}, {champ.ou}"))
    controle = brut.get("controle") or {}
    if not isinstance(controle, dict):
        raise RecetteError(f"{quoi} : 'controle' doit etre un objet.")
    return Recette(
        famille=famille,
        declaration=declaration,
        titre=str(brut.get("titre") or ""),
        creee_le=str(brut.get("creee_le") or ""),
        origine=str(brut.get("origine") or ""),
        controle=controle,
    )


def resoudre_fichier(guard: WorkspaceGuard, chemin: str, *, doit_exister: bool) -> Path:
    """Le fichier de recette, par le gardien, avec son suffixe verifie.

    Le chemin se donne **relatif au dossier autorise**, comme tout chemin de
    recette : un chemin absolu est refuse avec un message qui le dit, plutot
    qu'accepte ici et refuse ailleurs.
    """
    if not isinstance(chemin, str) or not chemin.strip():
        raise RecetteError("Chemin de recette vide.")
    chemin = verifier_relatif(chemin, "Chemin de la recette")
    if not chemin.lower().endswith(SUFFIXE):
        raise RecetteError(
            f"{chemin!r} n'est pas un fichier de recette : le nom doit finir par {SUFFIXE}."
        )
    try:
        return guard.resolve(chemin, must_exist=doit_exister, must_be_file=True)
    except PathOutsideWorkspace as exc:
        raise RecetteError(f"Recette {chemin!r} : {exc.message}", hint=exc.hint) from None


def lire(guard: WorkspaceGuard, chemin: str) -> Recette:
    """Lit et valide une recette du dossier autorise."""
    fichier = resoudre_fichier(guard, chemin, doit_exister=True)
    affiche = guard.display(fichier)
    try:
        taille = fichier.stat().st_size
        if taille > TAILLE_MAX_OCTETS:
            raise RecetteError(
                f"Recette {affiche} : {taille} octets, au-dela du plafond de "
                f"{TAILLE_MAX_OCTETS} octets. Ce n'est vraisemblablement pas une recette."
            )
        texte = fichier.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise RecetteError(f"Recette {affiche} : le fichier n'est pas en UTF-8 ({exc}).") from None
    except OSError as exc:
        raise RecetteError(f"Recette {affiche} illisible : {exc}") from None
    try:
        brut = json.loads(texte)
    except json.JSONDecodeError as exc:
        raise RecetteError(
            f"Recette {affiche} : JSON invalide, ligne {exc.lineno}, colonne {exc.colno} "
            f"({exc.msg}).",
            hint="Corrige le fichier a cet endroit, ou supprime-le et refais le travail.",
        ) from None
    return depuis_dict(brut, f"La recette {affiche}")


def chemin_par_defaut(dossier: str, famille: str, sortie: str) -> str:
    """`<dossier>/<nom de la sortie>.<famille>.recette.json`, relatif au dossier.

    La famille est dans le nom : un rapport `bilan.html` et une carte
    `bilan.gpkg` ne doivent pas s'ecraser l'un l'autre.
    """
    racine = verifier_relatif(dossier, "recettes.dossier").rstrip("/")
    return f"{racine}/{PurePosixPath(sortie).stem}.{famille}{SUFFIXE}"


def ecrire(fichier: Path, recette: Recette, chemin_affiche: str) -> None:
    """Ecrit la recette de facon atomique. Le chemin vient deja du gardien."""
    fichier.parent.mkdir(parents=True, exist_ok=True)
    texte = json.dumps(recette.to_dict(chemin_affiche), indent=2, ensure_ascii=False) + "\n"
    temporaire = fichier.with_name(fichier.name + ".tmp")
    temporaire.write_text(texte, encoding="utf-8", newline="\n")
    temporaire.replace(fichier)


# ------------------------------------------------------------------ controle


def empreintes_sources(
    guard: WorkspaceGuard, famille: str, declaration: dict[str, Any]
) -> list[dict[str, Any]]:
    """L'empreinte de chaque source, telle qu'elle est lue maintenant.

    Une source absente ou hors du dossier rend `None` : ce n'est pas ici
    qu'elle est refusee, mais a la construction, avec le message de la famille.
    """
    empreintes = []
    for champ in champs_chemin(famille, declaration):
        if champ.source is None:
            continue
        try:
            fichier = guard.resolve(str(champ.valeur))
            empreinte = file_digest(fichier) if fichier.is_file() else None
        except (AiwError, OSError):
            empreinte = None
        empreintes.append({"nom": champ.source, "chemin": champ.valeur, "empreinte": empreinte})
    return empreintes


def ecarts(recette: Recette, actuelles: list[dict[str, Any]]) -> list[str]:
    """Ce qui a change dans les sources depuis l'enregistrement de la recette.

    Une source dont le fichier a change n'est pas une erreur -- rejouer une
    recette sur des donnees nouvelles est precisement l'usage -- mais cela se
    dit, dans la fenetre et dans le resultat.
    """
    enregistrees = {
        s.get("nom"): s for s in recette.controle.get("sources") or [] if isinstance(s, dict)
    }
    constats = []
    for source in actuelles:
        avant = enregistrees.get(source["nom"])
        if avant is None:
            continue
        if avant.get("chemin") != source["chemin"]:
            constats.append(
                f"source '{source['nom']}' remplacee : {avant.get('chemin')} -> {source['chemin']}"
            )
        elif source["empreinte"] is None:
            constats.append(f"source '{source['nom']}' introuvable : {source['chemin']}")
        elif avant.get("empreinte") and avant["empreinte"] != source["empreinte"]:
            constats.append(
                f"source '{source['nom']}' modifiee depuis la recette ({source['chemin']})"
            )
    return constats


# ------------------------------------------------------------------ parametres


def parametrer(
    recette: Recette, *, sources: dict[str, str] | None = None, sortie: str | None = None
) -> dict[str, Any]:
    """La declaration de la recette, sources ou sortie remplacees.

    Le remplacement porte le chemin **et** `display_path` quand la famille en a
    un : la fenetre montrerait sinon l'ancien nom sur le nouveau fichier.
    """
    declaration = copy.deepcopy(recette.declaration)
    champs = list(champs_chemin(recette.famille, declaration))
    connues = {c.source: c for c in champs if c.source is not None}

    for nom, chemin in (sources or {}).items():
        champ = connues.get(nom)
        if champ is None:
            disponibles = ", ".join(sorted(connues)) or "aucune"
            raise RecetteError(
                f"La recette n'a pas de source nommee {nom!r}. Sources remplacables : "
                f"{disponibles}."
            )
        nouveau = verifier_relatif(chemin, f"source {nom!r}")
        champ.poser(nouveau)
        _poser_affichage(recette.famille, declaration, champ, nouveau)

    if sortie is not None:
        champ_sortie = next((c for c in champs if c.sortie), None)
        if champ_sortie is None:
            raise RecetteError("Cette recette n'a pas de sortie a remplacer.")
        nouveau = verifier_relatif(sortie, "sortie")
        if PurePosixPath(nouveau).suffix.lower() != PurePosixPath(
            str(champ_sortie.valeur)
        ).suffix.lower():
            raise RecetteError(
                f"La sortie {nouveau!r} n'a pas l'extension de celle de la recette "
                f"({champ_sortie.valeur!r}) : le format produit ne change pas au rejeu."
            )
        champ_sortie.poser(nouveau)
        _poser_affichage(recette.famille, declaration, champ_sortie, nouveau)
    return declaration


def _poser_affichage(
    famille: str, declaration: dict[str, Any], champ: ChampChemin, chemin: str
) -> None:
    if famille == FAMILLE_POWERPOINT:
        return
    if champ.source is not None:
        for source in _liste(declaration.get("sources")):
            if isinstance(source, dict) and str(source.get("nom")) == champ.source:
                source["display_path"] = chemin
        return
    sortie = declaration.get("sortie")
    if famille == FAMILLE_ANALYSE and isinstance(sortie, dict):
        sortie = sortie.get("rapport")
    if isinstance(sortie, dict):
        sortie["display_path"] = chemin


__all__ = [
    "FAMILLES",
    "FORMAT",
    "SUFFIXE",
    "VERSION",
    "Recette",
    "RecetteError",
    "chemin_par_defaut",
    "depuis_dict",
    "ecarts",
    "ecrire",
    "empreintes_sources",
    "lire",
    "normaliser",
    "nouvelle",
    "parametrer",
    "relatif",
    "resoudre_fichier",
    "verifier_relatif",
]
