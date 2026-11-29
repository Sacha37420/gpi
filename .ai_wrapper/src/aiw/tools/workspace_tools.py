"""Outils de perimetre : etat, selection du dossier autorise, lecture confinee."""

from __future__ import annotations

import asyncio
import codecs
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import Field

from ..approval.types import KIND_TEXT
from ..errors import PathOutsideWorkspace
from ..runtime import Runtime
from ._common import approve_preview, guarded, with_decision

MAX_TEXT_CHARS = 200_000

#: Taille des blocs de lecture. Le fichier n'est jamais charge en entier : seuls
#: un bloc et la fenetre demandee occupent la memoire.
_CHUNK_BYTES = 262_144


def _read_text_window(path: Path, offset: int, max_chars: int) -> tuple[str, int, bool]:
    """Renvoie `(fenetre, total_caracteres, binaire)` sans tout charger en memoire.

    Le fichier est parcouru par blocs et decode au fil de l'eau, ce qui permet de
    lire un fichier de plusieurs centaines de Mo a memoire bornee. Le parcours va
    jusqu'au bout meme quand la fenetre est pleine : c'est ce qui permet de
    renvoyer un `total_chars` exact, donc de paginer sans deviner.
    """
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    window: list[str] = []
    remaining = max_chars
    total = 0
    first = True

    with path.open("rb") as handle:
        while True:
            chunk = handle.read(_CHUNK_BYTES)
            if first:
                # Meme heuristique que precedemment : un octet nul dans les
                # premiers Ko designe un binaire, qu'on refuse de decoder.
                if b"\x00" in chunk[:8192]:
                    return "", 0, True
                first = False
            text = decoder.decode(chunk, final=not chunk)
            if text:
                begin = offset - total
                total += len(text)
                if remaining > 0 and begin < len(text):
                    piece = text[max(begin, 0) :][:remaining]
                    window.append(piece)
                    remaining -= len(piece)
            if not chunk:
                break

    return "".join(window), total, False


def register(mcp: Any, runtime: Runtime) -> None:
    @mcp.tool()
    @guarded(runtime, "workspace_status")
    async def workspace_status() -> dict[str, Any]:
        """Etat du perimetre autorise et des regles en vigueur.

        A APPELER EN PREMIER dans une session. Renvoie le dossier choisi par
        l'utilisateur, les familles d'outils actives, et ce qui exige une
        validation humaine. Si aucun dossier n'est defini, aucun autre outil de
        fichier ou de commande ne fonctionnera.
        """
        summary = runtime.config.summary()
        summary["workspace_selected"] = runtime.workspace_selected
        summary["audit_log"] = str(runtime.config.audit_path())
        # L'autovalidation est le seul reglage qui fasse **disparaitre** les
        # fenetres : c'est donc le seul dont l'agent doive pouvoir rendre compte,
        # puisque l'utilisateur ne le verra plus a l'ecran. `getattr` parce que
        # le portail est un Protocol -- un test peut en injecter un autre.
        etat_auto = getattr(runtime.gate, "autovalidation_status", None)
        if callable(etat_auto):
            summary["autovalidation"] = etat_auto()
        drift = runtime.workspace_drift()
        if drift is not None:
            summary["alerte_dossier_modifie_ailleurs"] = drift
        if not runtime.workspace_selected:
            summary["next_step"] = (
                "Demande a l'utilisateur d'appeler workspace_select (une fenetre de "
                "selection de dossier s'ouvrira sur sa machine)."
            )
        return summary

    @mcp.tool()
    @guarded(runtime, "workspace_select")
    async def workspace_select() -> dict[str, Any]:
        """Ouvre sur la machine de l'utilisateur la fenetre de choix du dossier autorise.

        L'outil ne prend aucun argument : le chemin est choisi **par l'utilisateur
        dans un selecteur natif**, jamais propose par l'IA. C'est la seule facon
        de definir ou d'elargir le perimetre. Prevenir l'utilisateur avant
        l'appel : une fenetre va s'ouvrir et l'attendre.
        """
        chosen = await asyncio.to_thread(runtime.select_workspace_interactively)
        if chosen is None:
            return {
                "selected": False,
                "message": "L'utilisateur a annule la selection. Le perimetre est inchange.",
            }
        return {
            "selected": True,
            "workspace_root": str(chosen),
            "message": "Nouveau dossier autorise. Les chemins des autres outils y sont relatifs.",
        }

    @mcp.tool()
    @guarded(runtime, "workspace_list")
    async def workspace_list(
        path: Annotated[
            str, Field(description="Chemin relatif au dossier autorise. '.' pour la racine.")
        ] = ".",
    ) -> dict[str, Any]:
        """Liste le contenu d'un dossier situe dans le perimetre autorise. Lecture seule."""
        guard = runtime.guard()
        target = guard.resolve(path, must_exist=True, must_be_dir=True)
        return {
            "path": guard.display(target),
            "workspace_root": str(guard.root),
            "entries": guard.list_dir(target),
        }

    @mcp.tool()
    @guarded(runtime, "workspace_read_text")
    async def workspace_read_text(
        path: Annotated[str, Field(description="Chemin du fichier, relatif au dossier autorise.")],
        offset: Annotated[
            int,
            Field(
                description=(
                    "Caractere de depart. 0 pour le debut ; pour la suite, reprends la "
                    "valeur de `next_offset` renvoyee par l'appel precedent."
                ),
                ge=0,
            ),
        ] = 0,
        max_chars: Annotated[
            int, Field(description="Nombre maximum de caracteres renvoyes.", ge=1, le=MAX_TEXT_CHARS)
        ] = 40000,
    ) -> dict[str, Any]:
        """Lit un fichier texte du perimetre autorise. Lecture seule, aucune validation requise.

        **Les gros fichiers se lisent en plusieurs appels.** Quand `next_offset`
        n'est pas `null`, il reste du texte : rappelle l'outil avec cette valeur
        en `offset` jusqu'a ce qu'il vaille `null`. `total_chars` donne la taille
        totale des le premier appel, il n'y a donc rien a deviner.

        Refuse les fichiers binaires. Pour un .xlsx utilise excel_read, pour un
        .docx utilise word_read.
        """
        guard = runtime.guard()
        target = guard.resolve(path, must_exist=True, must_be_file=True)
        text, total, binary = await asyncio.to_thread(
            _read_text_window, target, offset, max_chars
        )
        if binary:
            raise PathOutsideWorkspace(
                f"{guard.display(target)} semble binaire. Utilise excel_read ou word_read "
                "selon le format."
            )
        consumed = offset + len(text)
        return {
            "path": guard.display(target),
            "text": text,
            "offset": offset,
            "returned_chars": len(text),
            "total_chars": total,
            "truncated": consumed < total,
            "next_offset": consumed if consumed < total else None,
        }

    @mcp.tool()
    @guarded(runtime, "workspace_write_text")
    async def workspace_write_text(
        path: Annotated[
            str, Field(description="Chemin du fichier a ecrire, relatif au dossier autorise.")
        ],
        content: Annotated[str, Field(description="Contenu texte complet a ecrire.")],
        append: Annotated[
            bool,
            Field(
                description=(
                    "False (defaut) : ecrit le fichier, en remplacant tout contenu "
                    "existant. True : ajoute a la fin d'un fichier existant."
                )
            ),
        ] = False,
    ) -> dict[str, Any]:
        """Ecrit un fichier texte dans le perimetre autorise. **Demande une validation.**

        C'est la voie prevue pour deposer un script avant de l'executer avec
        `command_run` : la politique des commandes refuse le code inline
        (`python -c`), precisement pour que ce qui s'execute ait ete lisible et
        approuve. L'apercu presente le contenu **integral** ; un texte trop long
        pour etre lu en entier est refuse plutot que tronque.

        Refuse les extensions Office et binaires (.xlsx, .docx, .pdf...) qui ont
        leurs propres outils. Un fichier existant est sauvegarde avant d'etre
        remplace.
        """
        controller = runtime.text()
        preview = await asyncio.to_thread(
            controller.preview_write, path, content, append=append
        )
        decision = await approve_preview(runtime, KIND_TEXT, preview)
        return with_decision(await asyncio.to_thread(controller.apply_write, preview), decision)

    @mcp.tool()
    @guarded(runtime, "workspace_stack_tables")
    async def workspace_stack_tables(
        sources: Annotated[
            list[str],
            Field(description="Fichiers a empiler, dans l'ordre, relatifs au dossier autorise (2 a 50)."),
        ],
        sortie: Annotated[str, Field(description="Fichier produit (.csv, .txt, .tsv, .dat).")],
        separateur: Annotated[str, Field(description="Separateur de champs des sources.")] = ";",
        prefixe_commentaire: Annotated[
            str, Field(description="Les lignes qui commencent par ce prefixe ne sont pas des donnees.")
        ] = "#",
        entete: Annotated[
            Literal["premiere_ligne", "apres_marqueur", "aucune"],
            Field(
                description=(
                    "Ou lire les noms de colonnes : 'premiere_ligne' (premiere ligne hors "
                    "commentaires), 'apres_marqueur' (ligne de commentaire qui suit celle "
                    "contenant `marqueur_entete`), 'aucune'."
                )
            ),
        ] = "premiere_ligne",
        marqueur_entete: Annotated[
            str, Field(description="Texte de la ligne de commentaire qui precede l'en-tete.")
        ] = "",
        cle: Annotated[
            str, Field(description="Colonne qui ne doit porter aucun doublon. Vide = pas de controle.")
        ] = "",
    ) -> dict[str, Any]:
        """Empile des fichiers texte tabulaires de meme format en un seul. **Demande une validation.**

        Pour reunir les morceaux d'une meme extraction -- une commande livree en
        plusieurs tranches, un export pagine -- sans passer par un script.
        Aucune valeur n'est transformee : chaque ligne de donnees est recopiee
        telle quelle, dans l'ordre des sources ; les lignes de commentaire ne
        sont pas reprises, le separateur final d'une ligne est retire.

        Refuse, en citant les cas : des en-tetes differents d'un fichier a
        l'autre, une ligne au mauvais nombre de champs, un doublon sur `cle`.
        Les ecarts entre blocs de commentaires (une date d'extraction, un
        niveau different...) ne sont pas refuses mais montres dans l'apercu :
        lis-les avant d'annoncer que les fichiers « vont ensemble ».
        """
        controller = runtime.tables()
        preview = await asyncio.to_thread(
            controller.preview_stack,
            sources,
            sortie,
            separateur=separateur,
            prefixe_commentaire=prefixe_commentaire,
            entete=entete,
            marqueur_entete=marqueur_entete or None,
            cle=cle or None,
        )
        decision = await approve_preview(runtime, KIND_TEXT, preview)
        return with_decision(await asyncio.to_thread(controller.apply_stack, preview), decision)

    @mcp.tool()
    @guarded(runtime, "audit_tail")
    async def audit_tail(
        limit: Annotated[int, Field(description="Nombre d'evenements.", ge=1, le=200)] = 30,
    ) -> dict[str, Any]:
        """Derniers evenements du journal d'audit : appels, validations et refus.

        Utile pour repondre a "qu'est-ce que tu as fait ?" ou pour comprendre
        pourquoi une action a ete bloquee.
        """
        return {"path": str(runtime.config.audit_path()), "events": runtime.audit.tail(limit)}
