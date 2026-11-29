"""Executions datees dans un dossier temporaire : creation, inventaire, purge.

Deux familles d'outils calculent hors du dossier de l'utilisateur -- l'analyse
de donnees et la cartographie -- et toutes deux organisent leur travail en
**executions** : un sous-dossier de la racine du temporaire, designe par un
`run_id`, ou vit tout ce qui est produit avant le seul geste valide de fin de
chaine.

Cette mecanique est ecrite ici une fois pour les deux. Deux copies auraient fini
par diverger, et c'est precisement le genre de divergence qui ne se voit pas :
une purge qui ne remonte plus une execution, un identifiant accepte d'un cote et
refuse de l'autre.

Le `run_id` porte sa propre date de creation -- `AAAAMMJJ-HHMMSS-xxxx`, en UTC --
plutot que de la ranger dans un fichier de metadonnees a cote. La purge par
anciennete doit fonctionner apres un arret brutal du serveur, donc sans dependre
d'un fichier qui n'a peut-etre jamais ete ecrit ; et lire une date sur un nom de
dossier ne peut pas echouer a mi-chemin.

Le suffixe aleatoire evite la collision entre deux executions lancees dans la
meme seconde.
"""

from __future__ import annotations

import re
import secrets
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .errors import AiwError
from .security.scratch import ScratchGuard

#: Forme d'un identifiant d'execution. Verifiee avant toute resolution : elle
#: donne un message d'erreur utile la ou le gardien ne dirait que « hors zone ».
RUN_ID_PATTERN = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}$")

_STAMP_FORMAT = "%Y%m%d-%H%M%S"

#: Longueur du suffixe aleatoire, en octets tires. Quatre caracteres
#: hexadecimaux : assez pour departager deux executions lancees dans la meme
#: seconde, assez court pour qu'un humain le relise dans un chemin.
_SUFFIX_BYTES = 2

#: Exemple cite dans les messages d'erreur, pour que l'agent voie la forme
#: attendue sans avoir a la deviner.
_RUN_ID_EXAMPLE = "20260821-142233-a7f2"


@dataclass(frozen=True)
class RunInfo:
    """Ce qu'on peut dire d'une execution sans ouvrir ses fichiers."""

    run_id: str
    created_at: str
    age_minutes: float
    size_bytes: int
    file_count: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def check_run_id(
    run_id: str,
    *,
    error: type[AiwError],
    hint: str | None,
    origin: str,
) -> str:
    """Refuse tout ce qui n'a pas la forme d'un identifiant d'execution.

    Premiere barriere seulement : le gardien refuserait de toute facon `../..`,
    mais avec un message parlant de confinement la ou le probleme est simplement
    que l'agent a invente un identifiant. `origin` nomme le module dans le
    message, pour que les deux temporaires ne se confondent pas en diagnostic.
    """
    candidate = run_id.strip() if isinstance(run_id, str) else ""
    if not RUN_ID_PATTERN.match(candidate):
        raise error(
            f"Identifiant d'execution invalide : {run_id!r}. Un run_id ressemble a "
            f"'{_RUN_ID_EXAMPLE}' et est cree par {origin}, jamais ecrit a la main.",
            hint=hint,
        )
    return candidate


def new_run_id() -> str:
    """Identifiant d'une execution ouverte maintenant, en UTC."""
    stamp = datetime.now(timezone.utc).strftime(_STAMP_FORMAT)
    return f"{stamp}-{secrets.token_hex(_SUFFIX_BYTES)}"


def run_created_at(run_id: str) -> datetime:
    """Date de creation lue sur l'identifiant lui-meme, en UTC."""
    return datetime.strptime(run_id[:15], _STAMP_FORMAT).replace(tzinfo=timezone.utc)


def count_and_size(path: Path) -> tuple[int, int]:
    """Nombre de fichiers et taille cumulee sous `path`, en un seul parcours.

    Le parcours part d'un chemin deja resolu par le gardien : les descendants
    qu'il produit en heritent, ils ne sont pas reconstruits a la main.
    """
    files = 0
    octets = 0
    for child in path.rglob("*"):
        try:
            if child.is_file():
                files += 1
                octets += child.stat().st_size
        except OSError:
            # Fichier disparu ou illisible en cours de parcours : une taille
            # approchee vaut mieux qu'un diagnostic qui echoue.
            continue
    return files, octets


class RunSpace:
    """Cycle de vie des executions d'un module dans son temporaire.

    Ne construit aucun chemin a la main : tout part de `ScratchGuard.resolve()`,
    y compris les suppressions.

    Une sous-classe fixe `error`, `hint` et `origin` -- l'erreur metier du
    module, la marche a suivre attachee a ses refus, et la facon dont il se nomme
    en francais. C'est ce qui permet a un refus de dire *quel* temporaire a ete
    franchi, la ou un message commun laisserait l'agent chercher.
    """

    #: Erreur metier du module (`AnalysisError`, `MappingError`...).
    error: type[AiwError] = AiwError
    #: Marche a suivre attachee aux refus.
    hint: str | None = None
    #: Module cite dans les messages, tel qu'il se dit en francais.
    origin: str = "le module"

    def __init__(self, guard: ScratchGuard) -> None:
        self.guard = guard
        #: Executions creees pendant cette session du serveur.
        self._session: list[str] = []

    # --------------------------------------------------------------------- creation

    def new_run(self) -> str:
        """Cree une execution vide et renvoie son identifiant."""
        run_id = new_run_id()
        self.guard.resolve(run_id).mkdir(parents=True, exist_ok=True)
        self._session.append(run_id)
        return run_id

    def check(self, run_id: str) -> str:
        """Identifiant nettoye, ou refus qui dit ce qu'un run_id est."""
        return check_run_id(run_id, error=self.error, hint=self.hint, origin=self.origin)

    def run_dir(self, run_id: str, *, must_exist: bool = True) -> Path:
        """Dossier d'une execution, confine et verifie."""
        checked = self.check(run_id)
        target = self.guard.resolve(checked, must_be_dir=True)
        if must_exist and not target.exists():
            # Lister les executions vivantes evite un aller-retour : l'agent a
            # souvent simplement recopie un run_id d'un echange precedent, deja
            # purge depuis.
            vivants = [info.run_id for info in self.list_runs()]
            reste = (
                f" Executions vivantes : {', '.join(vivants)}."
                if vivants
                else " Aucune execution vivante : elles disparaissent passe leur delai"
                " de retention."
            )
            raise self.error(f"Execution inconnue : {checked}.{reste}", hint=self.hint)
        return target

    def resolve_in(self, run_id: str, relative: str, **kwargs: Any) -> Path:
        """Chemin d'un fichier dans une execution, confine au temporaire.

        Le nom relatif est reconcatene *avant* resolution, pour qu'un `..` glisse
        dans `relative` soit refuse par le gardien comme n'importe quelle autre
        evasion.
        """
        checked = self.check(run_id)
        if not isinstance(relative, str) or not relative.strip():
            raise self.error(
                "Chemin de fichier vide dans l'execution. Donne un nom relatif, "
                "par exemple 'donnees/jeu.csv'.",
                hint=self.hint,
            )
        return self.guard.resolve(f"{checked}/{relative.strip()}", **kwargs)

    # ---------------------------------------------------------------------- lecture

    def list_runs(self) -> list[RunInfo]:
        """Executions vivantes, de la plus recente a la plus ancienne.

        Les entrees dont le nom n'est pas un `run_id` sont ignorees plutot que
        signalees : le temporaire appartient au module, mais supprimer ou meme
        commenter ce qu'on n'a pas ecrit soi-meme n'est pas son affaire.
        """
        runs: list[RunInfo] = []
        for child in self.guard.root.iterdir():
            if not child.is_dir() or not RUN_ID_PATTERN.match(child.name):
                continue
            runs.append(self._describe(child.name, child))
        return sorted(runs, key=lambda info: info.run_id, reverse=True)

    def list_files(self, run_id: str, *, limit: int = 200) -> list[dict[str, Any]]:
        """Fichiers d'une execution, chemins relatifs a l'execution."""
        root = self.run_dir(run_id)
        entries: list[dict[str, Any]] = []
        for child in sorted(root.rglob("*"), key=lambda p: str(p).lower()):
            if len(entries) >= limit:
                break
            try:
                if not child.is_file():
                    continue
                size = child.stat().st_size
            except OSError:
                continue
            entries.append(
                {
                    "path": str(child.relative_to(root)).replace("\\", "/"),
                    "size_bytes": size,
                }
            )
        return entries

    def _describe(self, run_id: str, path: Path) -> RunInfo:
        created = run_created_at(run_id)
        age = (datetime.now(timezone.utc) - created).total_seconds() / 60.0
        files, octets = count_and_size(path)
        return RunInfo(
            run_id=run_id,
            created_at=created.isoformat(timespec="seconds"),
            age_minutes=round(max(age, 0.0), 1),
            size_bytes=octets,
            file_count=files,
        )

    # ---------------------------------------------------------------------- purges

    def purge_run(self, run_id: str) -> dict[str, Any]:
        """Supprime une execution. Erreur si elle n'existe pas."""
        target = self.run_dir(run_id)
        freed = self.guard.purge(target)
        checked = self.check(run_id)
        if checked in self._session:
            self._session.remove(checked)
        return {"run_id": checked, "removed": True, "freed_bytes": freed}

    def purge_older_than(self, minutes: int) -> list[str]:
        """Supprime les executions plus vieilles que `minutes`.

        Appelee au demarrage du serveur : une execution interrompue n'a personne
        pour la nettoyer, et sans cela le temporaire ne fait que grossir.
        """
        if minutes <= 0:
            return []
        supprimees: list[str] = []
        for info in self.list_runs():
            if info.age_minutes <= minutes:
                continue
            self.purge_run(info.run_id)
            supprimees.append(info.run_id)
        return supprimees


__all__ = [
    "RUN_ID_PATTERN",
    "RunInfo",
    "RunSpace",
    "check_run_id",
    "count_and_size",
    "new_run_id",
    "run_created_at",
]
