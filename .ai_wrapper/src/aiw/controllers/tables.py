"""Empilement de fichiers texte tabulaires dans le dossier autorise.

Un geste frequent -- reunir en un seul fichier les morceaux d'une meme
extraction : une commande decoupee en tranches, un export pagine -- qui n'avait
aucun outil. Il passait par un script, donc par une fenetre qui ne montrait que
« executer python fusion.py ». Ici l'apercu montre ce qui compte : les en-tetes
compares, le nombre de lignes par fichier, les doublons, les ecarts entre les
blocs de commentaires et le debut du fichier produit.

Aucune valeur n'est transformee : chaque ligne de donnees est recopiee telle
quelle, seul le separateur final eventuel est retire. Ce qui ne s'empile pas
proprement -- en-tetes differents, ligne au mauvais nombre de champs, doublon
sur la cle -- est refuse en le citant, jamais corrige en silence.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ..errors import DocumentError
from ..security.paths import BACKUP_DIRNAME, WorkspaceGuard
from .excel import Preview, file_digest

#: Formats texte tabulaires acceptes en entree comme en sortie.
STACKABLE_SUFFIXES = (".csv", ".txt", ".tsv", ".dat")

#: Modes de lecture de l'en-tete.
ENTETE_MODES = ("premiere_ligne", "apres_marqueur", "aucune")

MAX_SOURCES = 50
#: Les sources sont chargees en memoire : au-dela, l'empilement est refuse.
MAX_TOTAL_BYTES = 200 * 1024 * 1024
#: Lignes du fichier produit montrees dans l'apercu.
APERCU_LIGNES = 8
#: Nombre d'exemples cites dans un refus ou un ecart.
MAX_CITES = 5


@dataclass
class _Table:
    display: str
    path: Path
    digest: str | None
    encodage: str
    colonnes: list[str] | None
    commentaires: list[str]
    lignes: list[str]


def _decode(raw: bytes) -> tuple[str, str]:
    """UTF-8 d'abord, puis Windows-1252, puis Latin-1 -- qui ne peut pas echouer."""
    for encodage in ("utf-8-sig", "cp1252"):
        try:
            return raw.decode(encodage), "utf-8" if encodage == "utf-8-sig" else encodage
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1"), "latin-1"


class TableStackController:
    """Empile des tables texte de meme format, toujours precede d'un apercu."""

    def __init__(self, guard: WorkspaceGuard) -> None:
        self.guard = guard

    # ------------------------------------------------------------------ lecture

    def _lire(
        self,
        path: Path,
        *,
        separateur: str,
        prefixe_commentaire: str,
        entete: str,
        marqueur_entete: str | None,
        retirer_separateur_final: bool,
    ) -> _Table:
        display = self.guard.display(path)
        texte, encodage = _decode(path.read_bytes())

        def nettoyer(ligne: str) -> str:
            ligne = ligne.rstrip("\r\n")
            if retirer_separateur_final and ligne.endswith(separateur):
                ligne = ligne[: -len(separateur)]
            return ligne

        commentaires: list[str] = []
        donnees: list[str] = []
        for ligne in texte.splitlines():
            if prefixe_commentaire and ligne.startswith(prefixe_commentaire):
                commentaires.append(ligne)
            elif ligne.strip():
                donnees.append(nettoyer(ligne))

        colonnes: list[str] | None = None
        if entete == "premiere_ligne":
            if not donnees:
                raise DocumentError(f"{display} ne contient aucune ligne hors commentaires.")
            colonnes = donnees.pop(0).split(separateur)
        elif entete == "apres_marqueur":
            index = next(
                (i for i, c in enumerate(commentaires) if marqueur_entete and marqueur_entete in c),
                None,
            )
            if index is None or index + 1 >= len(commentaires):
                raise DocumentError(
                    f"{display} : aucune ligne de commentaire contenant {marqueur_entete!r} "
                    "suivie d'une ligne d'en-tete."
                )
            brute = commentaires[index + 1][len(prefixe_commentaire) :].strip()
            colonnes = nettoyer(brute).split(separateur)

        return _Table(
            display=display,
            path=path,
            digest=file_digest(path),
            encodage=encodage,
            colonnes=colonnes,
            commentaires=commentaires,
            lignes=donnees,
        )

    # ------------------------------------------------------------------ apercu

    def preview_stack(
        self,
        sources: list[str],
        sortie: str,
        *,
        separateur: str = ";",
        prefixe_commentaire: str = "#",
        entete: str = "premiere_ligne",
        marqueur_entete: str | None = None,
        cle: str | None = None,
        retirer_separateur_final: bool = True,
    ) -> Preview:
        if not separateur:
            raise DocumentError("Le separateur ne peut pas etre vide.")
        if entete not in ENTETE_MODES:
            raise DocumentError(f"`entete` doit valoir l'un de : {', '.join(ENTETE_MODES)}.")
        if entete == "apres_marqueur" and not marqueur_entete:
            raise DocumentError("`entete='apres_marqueur'` exige `marqueur_entete`.")
        if entete == "apres_marqueur" and not prefixe_commentaire:
            raise DocumentError("`entete='apres_marqueur'` exige un `prefixe_commentaire`.")
        if cle and entete == "aucune":
            raise DocumentError("Une `cle` se designe par un nom de colonne : impossible sans en-tete.")
        if not 2 <= len(sources) <= MAX_SOURCES:
            raise DocumentError(
                f"Il faut entre 2 et {MAX_SOURCES} fichiers a empiler ({len(sources)} recus)."
            )

        chemins: list[Path] = []
        for source in sources:
            path = self.guard.resolve(source, must_exist=True, must_be_file=True)
            if path.suffix.lower() not in STACKABLE_SUFFIXES:
                raise DocumentError(
                    f"{self.guard.display(path)} : extension {path.suffix or '(aucune)'} non prise en "
                    f"charge. Formats acceptes : {', '.join(STACKABLE_SUFFIXES)}."
                )
            if path in chemins:
                raise DocumentError(f"{self.guard.display(path)} figure deux fois dans les sources.")
            chemins.append(path)

        cible = self.guard.resolve(sortie, must_exist=False)
        if cible.suffix.lower() not in STACKABLE_SUFFIXES:
            raise DocumentError(
                f"Sortie {self.guard.display(cible)} : extension non prise en charge. "
                f"Formats acceptes : {', '.join(STACKABLE_SUFFIXES)}."
            )
        if cible in chemins:
            raise DocumentError("Le fichier de sortie ne peut pas etre l'une des sources.")

        total = sum(p.stat().st_size for p in chemins)
        if total > MAX_TOTAL_BYTES:
            raise DocumentError(
                f"Sources de {total} octets au total, au-dela des {MAX_TOTAL_BYTES} "
                "empilables en memoire."
            )

        tables = [
            self._lire(
                p,
                separateur=separateur,
                prefixe_commentaire=prefixe_commentaire,
                entete=entete,
                marqueur_entete=marqueur_entete,
                retirer_separateur_final=retirer_separateur_final,
            )
            for p in chemins
        ]
        reference = tables[0]

        # En-tetes : tous identiques a celui du premier fichier, ou refus.
        for table in tables[1:]:
            if table.colonnes != reference.colonnes:
                raise DocumentError(
                    f"En-tetes differents : {reference.display} a {reference.colonnes}, "
                    f"{table.display} a {table.colonnes}. Rien n'est empile."
                )

        # Nombre de champs : celui de l'en-tete, ou de la premiere ligne sans en-tete.
        attendu = len(reference.colonnes) if reference.colonnes else None
        ecarts: list[str] = []
        for table in tables:
            for numero, ligne in enumerate(table.lignes, start=1):
                n = len(ligne.split(separateur))
                if attendu is None:
                    attendu = n
                if n != attendu:
                    ecarts.append(
                        f"{table.display}, ligne de donnees {numero} : {n} champs au lieu de {attendu}"
                    )
        if ecarts:
            raise DocumentError(
                f"{len(ecarts)} ligne(s) n'ont pas le bon nombre de champs, rien n'est empile. "
                + " ; ".join(ecarts[:MAX_CITES])
            )

        # Cle : colonne existante, sans doublon d'un fichier a l'autre ni dans un meme fichier.
        if cle:
            assert reference.colonnes is not None
            if cle not in reference.colonnes:
                raise DocumentError(
                    f"Colonne cle {cle!r} inconnue. Colonnes reelles : {', '.join(reference.colonnes)}."
                )
            position = reference.colonnes.index(cle)
            vus: dict[str, str] = {}
            doublons: list[str] = []
            for table in tables:
                for ligne in table.lignes:
                    valeur = ligne.split(separateur)[position]
                    if valeur in vus:
                        doublons.append(f"{cle}={valeur} dans {vus[valeur]} et {table.display}")
                    else:
                        vus[valeur] = table.display
            if doublons:
                raise DocumentError(
                    f"{len(doublons)} doublon(s) sur la cle {cle!r}, rien n'est empile. "
                    + " ; ".join(doublons[:MAX_CITES])
                )

        # Commentaires : ecarts rapportes, pas refuses (une date d'extraction differe legitimement).
        ecarts_commentaires: list[str] = []
        for table in tables[1:]:
            differents = [c for c in table.commentaires if c not in reference.commentaires]
            manquants = [c for c in reference.commentaires if c not in table.commentaires]
            for c in differents[:MAX_CITES]:
                ecarts_commentaires.append(f"{table.display} a : {c}")
            for c in manquants[:MAX_CITES]:
                ecarts_commentaires.append(f"{table.display} n'a pas : {c}")

        lignes = [ligne for table in tables for ligne in table.lignes]
        entete_sortie = [separateur.join(reference.colonnes)] if reference.colonnes else []
        contenu = "\n".join(entete_sortie + lignes) + "\n"

        existe = cible.exists()
        action = ("REMPLACER" if existe else "Creer") + (
            f" {self.guard.display(cible)} en empilant {len(tables)} fichiers ({len(lignes)} lignes)"
        )
        details: list[tuple[str, str]] = [("Sortie", self.guard.display(cible))]
        for table in tables:
            details.append((table.display, f"{len(table.lignes)} lignes ({table.encodage})"))
        details += [
            ("Colonnes", separateur.join(reference.colonnes) if reference.colonnes else "(pas d'en-tete)"),
            ("Total", f"{len(lignes)} lignes de donnees, {attendu or 0} champs chacune"),
            ("Cle", f"{cle} : aucun doublon" if cle else "(aucune verification de doublon demandee)"),
            (
                "Commentaires",
                "identiques d'un fichier a l'autre"
                if not ecarts_commentaires
                else f"{len(ecarts_commentaires)} ecart(s) avec {reference.display}, voir le detail",
            ),
            ("Ecrit en", "UTF-8 ; lignes de commentaire non reprises ; valeurs recopiees telles quelles"),
        ]
        if existe:
            details.append(
                ("Attention", "le fichier existant sera remplace (une sauvegarde est faite avant)")
            )

        corps = ["Debut du fichier produit :", *contenu.splitlines()[: APERCU_LIGNES + 1]]
        if ecarts_commentaires:
            corps += ["", f"Ecarts de commentaires avec {reference.display} :", *ecarts_commentaires]

        return Preview(
            action=action,
            details=details,
            body="\n".join(corps),
            digest=file_digest(cible),
            payload={
                "path": str(cible),
                "contenu": contenu,
                "sources": [(str(t.path), t.digest) for t in tables],
                "resume": {
                    "lignes": len(lignes),
                    "colonnes": reference.colonnes,
                    "par_fichier": {t.display: len(t.lignes) for t in tables},
                    "encodages": {t.display: t.encodage for t in tables},
                    "cle": cle,
                    "ecarts_commentaires": ecarts_commentaires,
                },
            },
        )

    # ---------------------------------------------------------------- ecriture

    def apply_stack(self, preview: Preview) -> dict[str, Any]:
        cible = Path(preview.payload["path"])
        for chemin, digest in preview.payload["sources"]:
            if file_digest(Path(chemin)) != digest:
                raise DocumentError(
                    f"La source {self.guard.display(Path(chemin))} a change depuis l'apercu valide. "
                    "L'empilement est annule : refais un apercu."
                )
        if file_digest(cible) != preview.digest:
            raise DocumentError(
                f"Le fichier {self.guard.display(cible)} a change depuis l'apercu valide. "
                "L'empilement est annule : refais un apercu."
            )

        backup = self._backup(cible)
        self.guard.ensure_parent(cible)
        try:
            with cible.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(preview.payload["contenu"])
        except PermissionError as exc:
            raise DocumentError(
                f"Ecriture impossible dans {self.guard.display(cible)} : le fichier est "
                "probablement ouvert dans une autre application. Ferme-le et reessaie."
            ) from exc

        return {"path": self.guard.display(cible), **preview.payload["resume"], "backup": backup}

    def _backup(self, path: Path) -> str | None:
        if not path.exists():
            return None
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        target = self.guard.internal_dir(BACKUP_DIRNAME) / f"{path.stem}-{stamp}{path.suffix}"
        shutil.copy2(path, target)
        return self.guard.display(target)
