"""Colle du module PDF : la clef, le dossier de l'utilisateur, le temporaire.

Seul objet de la famille a connaitre les trois en meme temps, et c'est donc ici
qu'est tenue la regle qui la distingue des autres :

* **le document sort de la machine**, comme une action navigateur -- une fenetre
  s'ouvre avant l'envoi, pas apres ;
* **la transcription vit dans un temporaire**, comme l'analyse -- elle
  n'appartient pas encore a l'utilisateur, donc rien a valider pour l'y ecrire ;
* **son depot chez lui est valide**, comme une ecriture Word.

Deux gestes valides, donc, et c'est deux de plus que l'analyse. La raison tient
en une phrase : ce module fait sortir une donnee de l'utilisateur, et une donnee
sortie ne revient pas.

`preview_transcribe()` **ne joint rien** : il decrit, verifie, et rend un apercu.
Aucun octet ne part tant que l'utilisateur n'a pas decide. C'est la meme
separation que partout ailleurs dans le depot, et elle porte ici la garantie la
plus lourde de toutes.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..config import PdfConfig, pdf_scratch_root
from ..errors import DocumentError, FeatureDisabled, MissingCredential, PdfError
from ..pdf import PDF_SUFFIXES, ScratchSpace, mistral, transcript
from ..secrets import (
    MISTRAL_CONSOLE_URL,
    MISTRAL_ENV,
    MISTRAL_SECRET,
    describe_secret,
    read_secret,
    setup_steps,
)
from ..security.paths import BACKUP_DIRNAME, WorkspaceGuard
from ..security.scratch import ScratchGuard
from ._common import bound_result
from .excel import Preview, file_digest

#: Outils reellement disponibles. Annonce par `status()` pour que l'agent
#: n'invente pas un appel qui n'existe pas.
AVAILABLE_TOOLS: tuple[str, ...] = (
    "pdf_status",
    "pdf_set_key",
    "pdf_transcribe",
    "pdf_describe",
    "pdf_read",
    "pdf_transcription_write",
    "pdf_scratch_list",
    "pdf_scratch_purge",
)

#: Extensions acceptees pour le depot de la transcription chez l'utilisateur.
EXPORT_SUFFIXES: tuple[str, ...] = (".md", ".txt")

#: Longueur de l'extrait rendu apres une transcription. Assez pour voir si l'OCR
#: a mordu sur le document, trop peu pour remplir le contexte de l'agent.
_APERCU_CHARS = 600


class PdfController:
    """Etat du module PDF, envoi valide, cache de transcription, export valide."""

    def __init__(
        self,
        config: PdfConfig,
        guard: WorkspaceGuard,
        scratch: ScratchGuard,
        transport: mistral.Transport | None = None,
    ) -> None:
        self.config = config
        self.guard = guard
        self.scratch = ScratchSpace(scratch)
        #: Injecte par les tests : la mecanique doit se verifier sans reseau et
        #: sans clef.
        self.transport = transport

    # ------------------------------------------------------------------------ etat

    def set_credential(self) -> dict[str, Any]:
        """Ouvre la fenetre de saisie de la clef, puis l'enregistre.

        **Ne prend et ne rend aucune valeur de secret.** L'agent declenche
        l'ouverture ; l'utilisateur saisit dans une fenetre servie par un
        processus separe ; la valeur va droit au magasin. Ce qui remonte ici
        n'est qu'un chemin et un etat -- de quoi confirmer, jamais de quoi s'en
        servir.
        """
        from ..secrets import prompt_and_store

        chemin = prompt_and_store(
            MISTRAL_SECRET,
            titre="Clef d'API Mistral",
            label="Clef d'API",
            usage=(
                "Cette clef sert a la transcription de PDF par OCR. Elle est lue par "
                "la passerelle au moment d'envoyer un document au service, et par "
                "rien d'autre."
            ),
        )
        if chemin is None:
            return {
                "step": "set_credential",
                "enregistree": False,
                "raison": "Saisie annulee par l'utilisateur. Rien n'a ete ecrit.",
                "credential": describe_secret(MISTRAL_SECRET, MISTRAL_ENV),
            }
        etat = describe_secret(MISTRAL_SECRET, MISTRAL_ENV)
        warnings: list[str] = []
        if etat["origin"] and str(etat["origin"]).endswith("(environnement)"):
            warnings.append(
                f"La variable {MISTRAL_ENV} est definie dans l'environnement du "
                "serveur et **prime sur le fichier**. La clef qui vient d'etre "
                "enregistree ne servira que si cette variable disparait."
            )
        return {
            "step": "set_credential",
            "enregistree": True,
            "fichier": str(chemin),
            "credential": etat,
            "warnings": warnings,
            "note": (
                "Relance le serveur MCP pour qu'il la voie. La valeur n'est ni"
                " rendue ici, ni journalisee, et elle ne se relit pas : elle se"
                " remplace ou s'efface (`aiw set-mistral-key --remove`)."
            ),
        }

    def status(self) -> dict[str, Any]:
        """Ce que le modele ne peut pas deviner. Ne leve jamais.

        Seul outil du module qui reponde meme desactive et meme sans clef :
        repondre « erreur » a la question « peux-tu transcrire ? » n'aide
        personne, alors que la reponse utile est « oui, mais il manque la clef,
        et voici comment l'utilisateur la met en place ».
        """
        clef = describe_secret(MISTRAL_SECRET, MISTRAL_ENV)
        warnings: list[str] = []
        next_actions: list[str] = []

        if not self.config.enabled:
            warnings.append(
                "Le module PDF est desactive : passe pdf.enabled a true dans "
                "~/.aiw/config.json puis relance le serveur MCP."
            )
        if not clef["configured"]:
            warnings.append(
                "Aucune clef d'API : la transcription est indisponible. Elle ne peut "
                "pas venir de toi ; `credential.setup_steps` dit comment la mettre en "
                "place."
            )
        if not self.config.confidence_scores_granularity:
            warnings.append(
                "Les scores de confiance sont desactives "
                "(pdf.confidence_scores_granularity = null). Les transcriptions "
                "resteront lisibles, mais rien ne dira ce qu'elles valent."
            )

        runs = self._inventaire()
        if runs:
            next_actions.append(
                "pdf_read(run_id=...) relit une transcription du cache sans rien "
                "repayer. pdf_scratch_purge(run_id=...) la supprime."
            )

        payload: dict[str, Any] = {
            "step": "status",
            "enabled": self.config.enabled,
            "credential": {
                **clef,
                "console_url": MISTRAL_CONSOLE_URL,
                # Rendues meme quand la clef est en place : elles servent aussi a
                # la remplacer apres une revocation.
                "setup_steps": setup_steps(),
            },
            "service": {
                "endpoint": mistral.endpoint(self.config.api_base),
                "model": self.config.model,
                "confidence_scores_granularity": self.config.confidence_scores_granularity,
                "envoi": (
                    "le document entier part chez le prestataire, encode dans la "
                    "requete, avec son nom de fichier"
                ),
            },
            "limits": {
                "max_source_bytes": self.config.max_source_bytes,
                "max_response_bytes": self.config.max_response_bytes,
                "max_result_chars": self.config.max_result_chars,
                "timeout_seconds": self.config.timeout_seconds,
            },
            "billing": (
                "La facturation est a la page, et le nombre de pages n'est connu "
                "qu'apres l'appel : la passerelle ne lit pas le PDF localement. Un "
                "document deja porteur d'une couche texte est transcrit -- et facture "
                "-- comme un scan."
            ),
            "scratch_root": str(pdf_scratch_root()),
            "scratch_retention_minutes": self.config.scratch_retention_minutes,
            "runs": runs,
            "available_tools": list(AVAILABLE_TOOLS),
            "warnings": warnings,
            "next_actions": next_actions,
        }
        return bound_result(payload, self.config.max_result_chars)

    def _inventaire(self) -> list[dict[str, Any]]:
        """Transcriptions en cache, avec le document dont chacune vient.

        Le manifeste est lu au mieux : une execution a moitie ecrite -- serveur
        arrete pendant un envoi -- ne doit pas faire echouer l'etat du module.
        """
        runs: list[dict[str, Any]] = []
        for info in self.scratch.list_runs():
            entree = info.to_dict()
            try:
                manifeste = self._manifest(info.run_id)
            except (PdfError, OSError, json.JSONDecodeError):
                entree["source"] = None
                entree["incomplete"] = True
            else:
                entree["source"] = (manifeste.get("source") or {}).get("path")
                entree["pages"] = (manifeste.get("totals") or {}).get("pages")
                entree["confidence"] = (manifeste.get("confidence") or {}).get("moyenne")
            runs.append(entree)
        return runs

    # --------------------------------------------------- transcription (validee)

    def preview_transcribe(
        self, path: str, pages: list[int] | None = None, force: bool = False
    ) -> Preview:
        """Decrit l'envoi sans rien transmettre.

        Tout ce qui peut echouer est verifie **ici** : le format, la taille, la
        presence de la clef. Ouvrir une fenetre pour une action qui echouera
        ensuite sur une clef manquante ferait valider l'utilisateur pour rien, et
        l'habituerait a des fenetres sans consequence.
        """
        self._require_enabled()
        cible = self._source_path(path)
        octets = cible.stat().st_size
        empreinte = file_digest(cible)

        if octets == 0:
            raise PdfError(f"{self.guard.display(cible)} est vide : rien a transcrire.")
        if octets > self.config.max_source_bytes:
            raise PdfError(
                f"{self.guard.display(cible)} pese {octets // 1024} Ko, au-dela des "
                f"{self.config.max_source_bytes // 1024} Ko autorises "
                "(pdf.max_source_bytes). Le document part encode dans la requete, ce "
                "qui le gonfle d'un tiers ; la route par la Files API du service, qui "
                "accepte davantage, n'est pas implementee dans la passerelle. "
                "Transcris une partie des pages avec `pages`, ou signale-le a "
                "l'utilisateur.",
            )

        # La clef n'est pas lue pour etre affichee : seulement pour constater
        # qu'elle existe avant d'ouvrir une fenetre.
        self._credential()

        deja = None if force else self._transcription_existante(empreinte)
        if deja is not None:
            raise PdfError(
                f"Ce document a deja ete transcrit dans l'execution {deja} et son "
                "contenu n'a pas change depuis. Relis-la avec "
                f"pdf_read(run_id='{deja}') : c'est gratuit et immediat. Une nouvelle "
                "transcription serait refacturee a la page -- passe `force=True` "
                "seulement si l'utilisateur la demande explicitement.",
                hint="pdf_describe(run_id=...) donne la structure de la transcription en cache.",
            )

        selection = (
            f"{len(pages)} page(s) : {', '.join(str(p) for p in pages[:12])}"
            + (" ..." if pages and len(pages) > 12 else "")
            if pages
            else "tout le document"
        )
        details = [
            ("Document", f"{self.guard.display(cible)} ({octets // 1024} Ko)"),
            ("Destinataire", mistral.endpoint(self.config.api_base)),
            ("Modele", self.config.model),
            ("Pages envoyees", selection),
            (
                "Ce qui part",
                "le contenu du document et son nom de fichier, encodes dans la requete",
            ),
            (
                "Facturation",
                "a la page, chez le prestataire. Le nombre de pages n'est connu "
                "qu'apres l'appel : la passerelle ne lit pas le PDF ici.",
            ),
            (
                "Ce qui revient",
                "une transcription markdown deposee dans le dossier temporaire de la "
                "passerelle, PAS dans votre dossier. Son ecriture chez vous sera "
                "demandee separement.",
            ),
        ]
        if self.config.confidence_scores_granularity:
            details.append(
                (
                    "Fiabilite",
                    "un score de confiance par page est demande, et sera rendu avec "
                    "la transcription",
                )
            )
        else:
            details.append(
                (
                    "Fiabilite",
                    "AUCUN score de confiance demande : rien ne dira ce que vaut la "
                    "transcription (pdf.confidence_scores_granularity)",
                )
            )

        return Preview(
            action=f"Envoyer {self.guard.display(cible)} a {self._hote()} pour transcription",
            details=details,
            body=(
                "Ce document quitte votre machine. Il sera lu par un service tiers, "
                "qui applique sa propre politique de conservation.\n\n"
                f"Fichier   : {self.guard.display(cible)}\n"
                f"Taille    : {octets} octets\n"
                f"Empreinte : {empreinte}\n"
                f"Service   : {mistral.endpoint(self.config.api_base)}\n"
                f"Pages     : {selection}"
            ),
            digest=empreinte,
            payload={
                "path": str(cible),
                "display": self.guard.display(cible),
                "bytes": octets,
                "pages": list(pages) if pages else None,
            },
        )

    def apply_transcribe(self, preview: Preview) -> dict[str, Any]:
        """Envoie le document valide, une fois, et range ce qui revient."""
        cible = Path(preview.payload["path"])
        pages = preview.payload.get("pages")

        # Le document approuve doit etre celui qui part. Sans ce controle, un
        # fichier remplace entre la fenetre et l'envoi ferait sortir un contenu
        # que personne n'a vu -- et l'utilisateur croirait avoir valide l'autre.
        if file_digest(cible) != preview.digest:
            raise PdfError(
                f"{preview.payload['display']} a change depuis l'apercu valide par "
                "l'utilisateur. L'envoi est annule : refais un apercu."
            )

        contenu = cible.read_bytes()
        options = mistral.OcrOptions(
            model=self.config.model,
            pages=pages,
            include_image_base64=self.config.include_image_base64,
            extract_header=self.config.extract_header,
            extract_footer=self.config.extract_footer,
            confidence_scores_granularity=self.config.confidence_scores_granularity,
        )
        resultat = mistral.transcribe(
            contenu,
            cible.name,
            api_key=self._credential(),
            api_base=self.config.api_base,
            options=options,
            timeout_seconds=self.config.timeout_seconds,
            max_response_bytes=self.config.max_response_bytes,
            transport=self.transport,
        )

        run_id = self.scratch.new_run()
        manifeste = transcript.build_manifest(
            resultat,
            run_id=run_id,
            source_path=preview.payload["display"],
            source_bytes=preview.payload["bytes"],
            source_digest=preview.digest,
            endpoint=mistral.endpoint(self.config.api_base),
            requested_model=self.config.model,
            requested_pages=pages,
            confidence_granularity=self.config.confidence_scores_granularity,
        )
        self._ecrire_execution(run_id, resultat, manifeste, options, cible.name)

        avertissements = list(resultat.warnings) + transcript.confidence_note(manifeste)
        premiere = resultat.pages[0]
        payload = {
            "run_id": run_id,
            "step": "transcribe",
            "source": preview.payload["display"],
            "summary": {
                "pages": len(resultat.pages),
                "chars": resultat.total_chars,
                "images": manifeste["totals"]["images"],
                "tables": manifeste["totals"]["tables"],
                "model": resultat.model,
                "elapsed_ms": resultat.elapsed_ms,
                "usage": resultat.usage,
            },
            "confidence": manifeste["confidence"],
            "apercu": premiere.markdown[:_APERCU_CHARS],
            "warnings": avertissements,
            "artifacts": self._artefacts(run_id),
            "next_actions": [
                f"pdf_read(run_id='{run_id}') lit la transcription page par page, "
                "depuis le cache et sans rien repayer.",
                f"pdf_transcription_write(run_id='{run_id}', path='...') la depose chez "
                "l'utilisateur -- c'est le seul geste qui ecrit dans son dossier, et il "
                "demande une validation.",
                "Cite la confiance moyenne ET minimale avec la transcription : une "
                "moyenne elevee ne dit rien de la page ou l'OCR a decroche.",
            ],
        }
        return bound_result(payload, self.config.max_result_chars)

    def _ecrire_execution(
        self,
        run_id: str,
        resultat: mistral.OcrResult,
        manifeste: dict[str, Any],
        options: mistral.OcrOptions,
        filename: str,
    ) -> None:
        """Depose pages, document assemble, manifeste et traces dans le temporaire.

        Tous les chemins passent par `resolve_in()`, donc par le gardien : aucun
        n'est construit a la main, y compris ceux des pages dont le nombre n'est
        connu qu'ici.
        """
        for page in resultat.pages:
            chemin = self.scratch.resolve_in(run_id, transcript.page_filename(page.index))
            self.scratch.guard.ensure_parent(chemin)
            chemin.write_text(page.markdown, encoding="utf-8", newline="\n")

        document = self.scratch.resolve_in(run_id, transcript.DOCUMENT_NAME)
        document.write_text(transcript.assemble(resultat), encoding="utf-8", newline="\n")

        self._ecrire_json(run_id, transcript.MANIFEST_NAME, manifeste)
        # La reponse brute : c'est elle qui permet de diagnostiquer un ecart entre
        # la passerelle et l'API sans refaire -- donc sans repayer -- l'appel.
        self._ecrire_json(run_id, transcript.RESPONSE_NAME, resultat.raw)
        # La requete **sans le document** : son base64 pese plus que tout le reste
        # et n'apprend rien qu'on ne sache deja.
        envoyee = mistral.build_payload(b"", filename, options)
        envoyee["document"]["document_url"] = "(document retire de cette trace)"
        self._ecrire_json(run_id, transcript.REQUEST_NAME, envoyee)

    def _artefacts(self, run_id: str) -> list[str]:
        """Les quatre fichiers de tete d'une transcription, chemins du temporaire.

        Les pages n'y figurent pas : elles se comptent par dizaines, et le
        manifeste les liste deja une par une. Ces chemins sont **hors du dossier
        autorise** -- ils se donnent a l'utilisateur, ils ne se relisent pas avec
        les outils fichiers.
        """
        noms = (
            transcript.DOCUMENT_NAME,
            transcript.MANIFEST_NAME,
            transcript.RESPONSE_NAME,
            transcript.REQUEST_NAME,
        )
        return [
            self.scratch.guard.display(self.scratch.resolve_in(run_id, nom)) for nom in noms
        ]

    def _ecrire_json(self, run_id: str, nom: str, contenu: Any) -> None:
        chemin = self.scratch.resolve_in(run_id, nom)
        self.scratch.guard.ensure_parent(chemin)
        chemin.write_text(
            json.dumps(contenu, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
            newline="\n",
        )

    # ------------------------------------------------------ lecture du cache

    def describe(self, run_id: str) -> dict[str, Any]:
        """Structure d'une transcription en cache : pages, poids, fiabilite."""
        self._require_enabled()
        manifeste = self._manifest(run_id)
        payload = {
            "run_id": manifeste["run_id"],
            "step": "describe",
            "source": manifeste["source"],
            "service": manifeste["service"],
            "usage": manifeste["usage"],
            "totals": manifeste["totals"],
            "confidence": manifeste["confidence"],
            "pages": manifeste["pages"],
            "warnings": list(manifeste.get("warnings") or [])
            + transcript.confidence_note(manifeste),
            "next_actions": [
                f"pdf_read(run_id='{manifeste['run_id']}', page_start=...) pour le texte."
            ],
        }
        return bound_result(payload, self.config.max_result_chars)

    def read(
        self,
        run_id: str,
        page_start: int = 0,
        page_limit: int = 0,
        max_chars: int = 0,
    ) -> dict[str, Any]:
        """Texte d'une transcription, page par page, borne en caracteres."""
        self._require_enabled()
        manifeste = self._manifest(run_id)
        budget = max_chars if max_chars > 0 else self.config.default_read_chars

        retenues, suivante, notes = transcript.plan_read(
            manifeste, page_start=page_start, page_limit=page_limit, max_chars=budget
        )

        pages: list[dict[str, Any]] = []
        for entree in retenues:
            chemin = self.scratch.resolve_in(run_id, str(entree["file"]))
            try:
                texte = chemin.read_text(encoding="utf-8")
            except OSError as exc:
                notes.append(f"Page {entree['index']} illisible dans le cache : {exc}")
                continue
            pages.append(
                {
                    "index": entree["index"],
                    "chars": entree["chars"],
                    "confidence_average": entree.get("confidence_average"),
                    "confidence_minimum": entree.get("confidence_minimum"),
                    "header": entree.get("header") or "",
                    "footer": entree.get("footer") or "",
                    "markdown": texte,
                }
            )

        payload = {
            "run_id": manifeste["run_id"],
            "step": "read",
            "source": (manifeste.get("source") or {}).get("path"),
            "pages": pages,
            "total_pages": manifeste["totals"]["pages"],
            "next_page": suivante,
            "confidence": manifeste["confidence"],
            "warnings": notes + transcript.confidence_note(manifeste),
            "next_actions": [],
        }
        if suivante is not None:
            payload["next_actions"].append(
                f"pdf_read(run_id='{manifeste['run_id']}', page_start={suivante}) "
                "pour la suite."
            )
        return bound_result(payload, self.config.max_result_chars)

    # ----------------------------------------------------------- export (valide)

    def preview_write(self, run_id: str, path: str) -> Preview:
        """Apercu du seul geste qui ecrit la transcription chez l'utilisateur."""
        self._require_enabled()
        manifeste = self._manifest(run_id)
        source = self.scratch.resolve_in(run_id, transcript.DOCUMENT_NAME, must_exist=True)
        cible = self.guard.resolve(path, allowed_suffixes=EXPORT_SUFFIXES)

        contenu = source.read_text(encoding="utf-8")
        confiance = manifeste["confidence"]
        existe = cible.exists()

        details = [
            ("Fichier", self.guard.display(cible)),
            ("Origine", (manifeste.get("source") or {}).get("path") or "?"),
            (
                "Contenu",
                f"{manifeste['totals']['pages']} page(s), "
                f"{manifeste['totals']['chars']} caracteres",
            ),
            (
                "Fiabilite",
                (
                    f"confiance moyenne {confiance['moyenne']:.2f}, "
                    f"minimale {confiance['minimum']:.2f}"
                    if confiance.get("moyenne") is not None
                    and confiance.get("minimum") is not None
                    else "aucun score de confiance : rien ne dit ce que vaut ce texte"
                ),
            ),
            (
                "Cache",
                "la transcription reste dans le dossier temporaire apres cette "
                "ecriture : la relire ne repaiera rien.",
            ),
        ]
        if existe:
            details.append(
                ("Attention", "le fichier existe et sera remplace (sauvegarde prealable)")
            )

        return Preview(
            action=("REMPLACER" if existe else "Ecrire")
            + f" {self.guard.display(cible)} — transcription",
            details=details,
            body=contenu[:3000],
            digest=file_digest(cible),
            payload={
                "run_id": manifeste["run_id"],
                "source": str(source),
                "path": str(cible),
            },
        )

    def apply_write(self, preview: Preview) -> dict[str, Any]:
        """Depose la transcription chez l'utilisateur. Ne purge pas le cache."""
        cible = Path(preview.payload["path"])
        source = Path(preview.payload["source"])

        if file_digest(cible) != preview.digest:
            raise DocumentError(
                f"Le fichier {self.guard.display(cible)} a change depuis l'apercu "
                "valide par l'utilisateur. L'ecriture est annulee : refais un apercu."
            )

        sauvegarde = None
        if cible.exists() and self.config.backup_before_write:
            horodatage = datetime.now().strftime("%Y%m%d-%H%M%S")
            copie = (
                self.guard.internal_dir(BACKUP_DIRNAME)
                / f"{cible.stem}-{horodatage}{cible.suffix}"
            )
            shutil.copy2(cible, copie)
            sauvegarde = self.guard.display(copie)

        self.guard.ensure_parent(cible)
        cible.write_text(source.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")

        return {
            "path": self.guard.display(cible),
            "bytes": cible.stat().st_size,
            "backup": sauvegarde,
            "run_id": preview.payload["run_id"],
            "scratch": "conserve : la transcription reste relisible sans nouvel appel",
        }

    # ------------------------------------------------------------------ temporaire

    def list_scratch(self, run_id: str = "") -> dict[str, Any]:
        """Transcriptions en cache, ou fichiers de l'une d'elles."""
        self._require_enabled()
        if not run_id.strip():
            payload: dict[str, Any] = {
                "step": "scratch_list",
                "scratch_root": str(self.scratch.guard.root),
                "runs": self._inventaire(),
                "warnings": [],
                "next_actions": [
                    "Rappelle pdf_scratch_list avec un run_id pour voir ses fichiers."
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
                "Ces chemins sont hors du dossier autorise : ils ne se lisent pas avec "
                "workspace_read_text. Utilise pdf_read, ou donne le chemin a "
                "l'utilisateur."
            ],
        }
        return bound_result(payload, self.config.max_result_chars)

    def purge_scratch(self, run_id: str) -> dict[str, Any]:
        """Supprime une transcription du cache. Sans validation.

        Rien de ce qui vit la n'appartient a l'utilisateur -- mais la supprimer
        veut dire repayer pour la retrouver, et c'est ce que le message rappelle.
        """
        self._require_enabled()
        resultat = self.scratch.purge_run(run_id)
        return {
            "step": "scratch_purge",
            **resultat,
            "warnings": [
                "Transcription supprimee. La retrouver demandera un nouvel envoi au "
                "service, facture a la page."
            ],
            "next_actions": ["pdf_status pour la liste des transcriptions restantes."],
        }

    # --------------------------------------------------------------------- interne

    def _require_enabled(self) -> None:
        if not self.config.enabled:
            raise FeatureDisabled(
                "Le module PDF est desactive dans la configuration.",
                hint=(
                    "Passe pdf.enabled a true dans ~/.aiw/config.json puis relance le "
                    "serveur MCP. pdf_status repond meme desactive."
                ),
            )

    def _source_path(self, path: str) -> Path:
        return self.guard.resolve(
            path, must_exist=True, must_be_file=True, allowed_suffixes=PDF_SUFFIXES
        )

    def _credential(self) -> str:
        """La clef, ou un refus qui dit a l'utilisateur -- pas a l'agent -- quoi faire."""
        secret = read_secret(MISTRAL_SECRET, MISTRAL_ENV)
        if secret is None:
            raise MissingCredential(
                "Aucune clef d'API Mistral n'est disponible : ni dans "
                f"{MISTRAL_ENV}, ni dans le fichier de secrets. La transcription est "
                "impossible."
            )
        return secret.value

    def _hote(self) -> str:
        return urlsplit(self.config.api_base).hostname or self.config.api_base

    def _manifest(self, run_id: str) -> dict[str, Any]:
        """Manifeste d'une transcription, ou un refus qui dit ce qui manque."""
        chemin = self.scratch.resolve_in(run_id, transcript.MANIFEST_NAME)
        if not chemin.exists():
            self.scratch.run_dir(run_id)  # leve si l'execution n'existe pas du tout
            raise PdfError(
                f"L'execution {run_id.strip()} existe mais ne porte pas de manifeste : "
                "elle a ete interrompue avant la fin de l'ecriture. Purge-la avec "
                f"pdf_scratch_purge(run_id='{run_id.strip()}') et refais la "
                "transcription."
            )
        try:
            return json.loads(chemin.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise PdfError(f"Manifeste illisible pour {run_id.strip()} : {exc}") from exc

    def _transcription_existante(self, empreinte: str | None) -> str | None:
        """Execution deja en cache pour ce document exact, s'il y en a une.

        La comparaison porte sur l'empreinte du fichier, pas sur son chemin : un
        document renomme reste le meme document, et le retranscrire le
        refacturerait pour rien.
        """
        if not empreinte:
            return None
        for info in self.scratch.list_runs():
            try:
                manifeste = self._manifest(info.run_id)
            except (PdfError, OSError, json.JSONDecodeError):
                continue
            if (manifeste.get("source") or {}).get("digest") == empreinte:
                return info.run_id
        return None
