"""Etat partage du serveur : configuration, portail de validation, controleurs.

Les controleurs sont construits paresseusement et **invalides** des que la
racine autorisee change : un controleur ne doit jamais survivre au dossier pour
lequel il a ete construit.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .analysis import ScratchSpace as AnalysisScratchSpace
from .analysis.plans_ouverts import RegistrePlans
from .approval import ApprovalGate, DialogApprovalGate, select_folder_dialog
from .approval.overlay import BrowserControlSession
from .approval.types import ApprovalRequest
from .audit import AuditLog
from .config import (
    Config,
    analysis_scratch_root,
    config_path,
    graphics_scratch_root,
    pdf_scratch_root,
    pdfdoc_scratch_root,
)
from .controllers.analysis import AnalysisController
from .controllers.analysis_plan import PlanAnalyseController
from .controllers.browser import BrowserController
from .controllers.excel import ExcelController
from .controllers.graphics import GraphicsController
from .controllers.images import ImageController
from .controllers.issues import IssuesController
from .controllers.mapping import MappingController
from .controllers.pdf import PdfController
from .controllers.powerpoint import PowerPointController
from .controllers.tables import TableStackController
from .controllers.text import TextController
from .controllers.web import WebController
from .controllers.word import WordController
from .errors import ConfigError, WorkspaceNotSelected
from .graphics import ScratchSpace as GraphicsScratchSpace
from .mapping.chantiers_ouverts import RegistreChantiers
from .pdf import ScratchSpace as PdfScratchSpace
from .recettes.declarations import RegistreDeclarations
from .security import CommandGuard, ScratchGuard, WorkspaceGuard
from .security.scratch import (
    GRAPHICS_SCRATCH_HINT,
    GRAPHICS_SCRATCH_ZONE,
    PDF_SCRATCH_HINT,
    PDF_SCRATCH_ZONE,
    PDFDOC_SCRATCH_HINT,
    PDFDOC_SCRATCH_ZONE,
)


class Runtime:
    def __init__(self, config: Config | None = None, gate: ApprovalGate | None = None) -> None:
        self.config = config or Config.load()
        #: Empreinte temporelle du fichier de configuration au chargement. Ce
        #: fichier est unique par machine et partage par toutes les sessions du
        #: serveur MCP (voir `workspace_drift`) : sans ce repere, une session ne
        #: peut pas savoir qu'une autre a change le dossier autorise entre-temps.
        self._config_mtime_at_load = self._current_config_mtime()
        self.audit = AuditLog(self.config.audit_path(), self.config.audit.enabled)
        self.gate: ApprovalGate = gate or DialogApprovalGate(self.config.approval, self.audit)
        self._guard: WorkspaceGuard | None = None
        self._excel: ExcelController | None = None
        self._word: WordController | None = None
        self._powerpoint: PowerPointController | None = None
        self._images: ImageController | None = None
        #: Session de controle navigateur en cours, si l'utilisateur en a accorde une.
        self.browser_control: BrowserControlSession | None = None
        self._text: TextController | None = None
        self._tables: TableStackController | None = None
        self._commands: CommandGuard | None = None
        self._browser: BrowserController | None = None
        self._web: WebController | None = None
        self._scratch: ScratchGuard | None = None
        self._analysis: AnalysisController | None = None
        #: Registre en memoire des plans d'analyse construits, et le
        #: controleur qui les construit et les ecrit (voir `analysis_plan()`).
        self._plans: RegistrePlans | None = None
        self._analysis_plan: PlanAnalyseController | None = None
        self._mapping: MappingController | None = None
        #: Registre en memoire des chantiers cartographiques construits
        #: (voir `chantiers()` plus bas) -- ne passe pas par `MappingController`,
        #: qui ne porte plus que le diagnostic (`map_status`) depuis la bascule.
        self._chantiers: RegistreChantiers | None = None
        #: Declarations des plans construits, gardees pour en faire une recette
        #: a l'execution (voir `aiw.recettes`).
        self._declarations: RegistreDeclarations | None = None
        self._pdf_scratch: ScratchGuard | None = None
        self._pdf: PdfController | None = None
        self._graphics_scratch: ScratchGuard | None = None
        self._graphics: GraphicsController | None = None
        self._pdfdoc_scratch: ScratchGuard | None = None
        self._issues: IssuesController | None = None
        #: Noms des outils reellement enregistres, renseignes par
        #: `aiw.tools.register_all`. Sert au module de signalement, qui refuse
        #: un rapport nommant un outil qui n'existe pas. Vide tant qu'aucun
        #: serveur n'a ete construit -- un controleur instancie a la main dans
        #: un test saute alors la verification plutot que de la deviner.
        self.tool_names: tuple[str, ...] = ()

    # ---------------------------------------------------------------- dossier autorise

    @property
    def workspace_selected(self) -> bool:
        return bool(self.config.workspace_root)

    @staticmethod
    def _current_config_mtime() -> float | None:
        try:
            return config_path().stat().st_mtime
        except OSError:
            return None

    def workspace_drift(self) -> dict[str, Any] | None:
        """Detecte si `~/.aiw/config.json` a change sur le disque depuis le chargement.

        Ce fichier est unique par machine et partage par toutes les sessions du
        serveur MCP : rien n'empeche une autre session (ou `aiw select-workspace`
        en ligne de commande) d'appeler `workspace_select` pendant que celle-ci
        tourne. Cette methode ne resynchronise rien -- elle le signale, plutot
        que de laisser cette session pretendre etre a jour silencieusement.

        Renvoie `None` quand rien n'a change, ou quand le fichier a change pour
        une raison qui ne concerne pas le dossier autorise.
        """
        current_mtime = self._current_config_mtime()
        if current_mtime is None or current_mtime == self._config_mtime_at_load:
            return None
        on_disk = Config.load()
        if on_disk.workspace_root == self.config.workspace_root:
            self._config_mtime_at_load = current_mtime
            return None
        return {
            "dossier_charge_par_cette_session": self.config.workspace_root,
            "dossier_actuel_sur_le_disque": on_disk.workspace_root,
            "message": (
                "Le fichier de configuration a change depuis le demarrage de cette "
                "session -- vraisemblablement un workspace_select appele par une autre "
                "session ou en ligne de commande. Cette session continue d'utiliser le "
                "dossier avec lequel elle a demarre ; appelle workspace_select ICI si "
                "l'utilisateur veut resynchroniser sur le dossier actuel."
            ),
        }

    def guard(self) -> WorkspaceGuard:
        if not self.config.workspace_root:
            raise WorkspaceNotSelected(
                "Aucun dossier de travail n'a ete choisi par l'utilisateur. "
                "Tant que ce choix n'est pas fait, aucun fichier ne peut etre lu ou "
                "ecrit et aucune commande ne peut etre lancee."
            )
        if self._guard is None:
            self._guard = WorkspaceGuard(self.config.workspace_root)
        return self._guard

    def scratch_guard(self) -> ScratchGuard:
        """Gardien du temporaire d'analyse, hors du dossier autorise.

        Ne passe pas par `guard()` : le temporaire doit pouvoir etre purge au
        demarrage, avant meme qu'un dossier ait ete choisi. La racine autorisee
        lui est transmise quand elle existe, pour qu'il refuse de s'installer
        dedans.
        """
        if self._scratch is None:
            self._scratch = ScratchGuard(analysis_scratch_root(), self.config.workspace_root)
        return self._scratch

    def pdf_scratch_guard(self) -> ScratchGuard:
        """Gardien du cache de transcription, hors du dossier autorise.

        Second temporaire, second gardien, et les deux s'ignorent. Celui-ci
        garde une particularite : ce qu'il contient a ete facture a la page, d'ou
        une retention en heures la ou les deux autres se comptent en minutes.
        """
        if self._pdf_scratch is None:
            self._pdf_scratch = ScratchGuard(
                pdf_scratch_root(),
                self.config.workspace_root,
                zone=PDF_SCRATCH_ZONE,
                hint=PDF_SCRATCH_HINT,
            )
        return self._pdf_scratch

    def graphics_scratch_guard(self) -> ScratchGuard:
        """Gardien du temporaire des figures, hors du dossier autorise.

        Troisieme temporaire, troisieme gardien, et les trois s'ignorent. Sa
        particularite tient a sa duree de vie plutot qu'a son contenu : il
        **n'est pas purge apres l'export**, parce qu'un jeu de figures se produit
        en serie pour un meme document et que deposer la troisieme ne doit pas
        emporter les neuf autres.
        """
        if self._graphics_scratch is None:
            self._graphics_scratch = ScratchGuard(
                graphics_scratch_root(),
                self.config.workspace_root,
                zone=GRAPHICS_SCRATCH_ZONE,
                hint=GRAPHICS_SCRATCH_HINT,
            )
        return self._graphics_scratch

    def pdfdoc_scratch_guard(self) -> ScratchGuard:
        """Gardien du temporaire des PDF fabriques, hors du dossier autorise.

        Quatrieme temporaire, quatrieme gardien, et les quatre s'ignorent. Sa
        racine voisine avec celle des transcriptions -- `<AIW_HOME>/pdf` est un
        prefixe de chaine de `<AIW_HOME>/pdfdoc` -- sans la recouvrir : le
        confinement compare des **composants** de chemin, pas des prefixes. Le
        libelle de zone le dit, pour qu'un refus n'envoie pas chercher du
        mauvais cote.

        Comme celui des figures, il **n'est pas purge apres l'export** : un jeu
        de documents se produit en serie pour un meme dossier, et deposer le
        troisieme sur douze ne dit rien des neuf autres.
        """
        if self._pdfdoc_scratch is None:
            self._pdfdoc_scratch = ScratchGuard(
                pdfdoc_scratch_root(),
                self.config.workspace_root,
                zone=PDFDOC_SCRATCH_ZONE,
                hint=PDFDOC_SCRATCH_HINT,
            )
        return self._pdfdoc_scratch

    def set_workspace(self, root: Path | str) -> Path:
        """Enregistre la racine autorisee et jette tous les controleurs existants."""
        resolved = Path(os.path.realpath(os.path.expanduser(str(root))))
        if not resolved.is_dir():
            raise ConfigError(f"Ce n'est pas un dossier : {resolved}")
        self.config.set_workspace(resolved)
        self.config.validate(config_path())
        self.config.save()
        # Cette ecriture est la notre : elle ne doit pas se signaler a elle-meme
        # comme un changement venu d'ailleurs au prochain `workspace_drift()`.
        self._config_mtime_at_load = self._current_config_mtime()
        self._guard = None
        # Le gardien du temporaire figure dans cette liste parce que son controle
        # de non-recouvrement porte sur la racine autorisee : garde apres un
        # changement de dossier, il validerait par rapport a l'ancienne.
        self._excel = self._word = self._powerpoint = self._text = self._tables = None
        self._commands = self._browser = self._web = None
        self._scratch = self._analysis = None
        self._mapping = None
        # Un `ChantierConstruit` deja en registre porte des chemins resolus
        # contre l'ANCIEN dossier autorise (`SortieChantier.chemin`, deja un
        # `Path` absolu) : le garder apres un changement de dossier laisserait
        # `map_chantier_executer` ecrire hors du perimetre desormais en
        # vigueur, sans jamais repasser par un gardien a jour.
        self._chantiers = None
        # Meme raison pour un plan d'analyse : son rapport serait ecrit sous un
        # chemin declare pour l'ancien dossier, et ses sources en viennent.
        self._plans = self._analysis_plan = None
        # Une declaration porte des chemins relatifs a l'ancien dossier : en
        # faire une recette du nouveau decrirait un travail qui n'y a pas eu lieu.
        self._declarations = None
        self._pdf_scratch = self._pdf = None
        self._graphics_scratch = self._graphics = None
        self._pdfdoc_scratch = None
        # Le module de signalement n'a pas de perimetre de fichiers, mais il
        # tient une copie de la configuration : gardee apres un changement de
        # dossier, elle ferait publier un etat perime.
        self._issues = None
        return resolved

    def select_workspace_interactively(self) -> Path | None:
        """Ouvre le selecteur natif. Seul l'utilisateur choisit le chemin."""
        chosen = select_folder_dialog(self.config.workspace_root or None)
        if not chosen:
            return None
        return self.set_workspace(chosen)

    # -------------------------------------------------------------------- controleurs

    def excel(self) -> ExcelController:
        if self._excel is None:
            self._excel = ExcelController(self.config.excel, self.guard())
        return self._excel

    def word(self) -> WordController:
        if self._word is None:
            self._word = WordController(self.config.word, self.guard())
        return self._word

    def powerpoint(self) -> PowerPointController:
        if self._powerpoint is None:
            self._powerpoint = PowerPointController(self.config.powerpoint, self.guard())
        return self._powerpoint

    def images(self) -> ImageController:
        """Preparation d'images. **Transverse aux trois formats**, donc a part.

        Une image sert Word, PowerPoint et les figures ; l'accrocher a l'un des
        trois controleurs l'aurait rendue introuvable depuis les deux autres.
        Il suit la configuration Word pour son activation, faute d'avoir une
        configuration a lui -- et parce que les deux ecrivent des fichiers du
        meme dossier autorise.
        """
        if self._images is None:
            self._images = ImageController(self.config.word, self.guard())
        return self._images

    def text(self) -> TextController:
        if self._text is None:
            self._text = TextController(self.guard())
        return self._text

    def tables(self) -> TableStackController:
        if self._tables is None:
            self._tables = TableStackController(self.guard())
        return self._tables

    def commands(self) -> CommandGuard:
        if self._commands is None:
            self._commands = CommandGuard(self.config.commands, self.guard())
        return self._commands

    def browser(self) -> BrowserController:
        if self._browser is None:
            self._browser = BrowserController(self.config.browser, self.guard())
        return self._browser

    def web(self) -> WebController:
        """Recuperation directe. Passe par `guard()` : le contenu recupere peut
        atterrir dans le dossier des telechargements, donc chez l'utilisateur."""
        if self._web is None:
            self._web = WebController(self.config.web, self.guard())
        return self._web

    def analysis(self) -> AnalysisController:
        if self._analysis is None:
            self._analysis = AnalysisController(
                self.config.analysis, self.guard(), self.scratch_guard()
            )
        return self._analysis

    def analysis_plans(self) -> RegistrePlans:
        """Registre en memoire des plans d'analyse construits, en attente
        d'`analysis_plan_executer` -- replique de `chantiers()`, pas partage."""
        if self._plans is None:
            self._plans = RegistrePlans()
        return self._plans

    def analysis_plan(self) -> PlanAnalyseController:
        if self._analysis_plan is None:
            self._analysis_plan = PlanAnalyseController(
                self.config.analysis, self.guard(), self.analysis_plans()
            )
        return self._analysis_plan

    def mapping(self) -> MappingController:
        if self._mapping is None:
            self._mapping = MappingController(self.config.mapping, self.guard())
        return self._mapping

    def chantiers(self) -> RegistreChantiers:
        """Registre en memoire des chantiers cartographiques construits.

        A distinguer de `mapping()` : celui-ci ne porte plus que le
        diagnostic (`map_status`) depuis la bascule ; celui-la porte les
        `ChantierConstruit` en attente de `map_chantier_executer`. Pas de
        garde de fichiers a construire ici -- le registre ne touche jamais le
        disque lui-meme, il ne fait que garder des objets deja construits par
        `chantier.construire()`.
        """
        if self._chantiers is None:
            self._chantiers = RegistreChantiers()
        return self._chantiers

    def declarations(self) -> RegistreDeclarations:
        """Declarations des plans construits et pas encore executes, toutes
        familles confondues -- de quoi ecrire la recette a l'execution."""
        if self._declarations is None:
            self._declarations = RegistreDeclarations()
        return self._declarations

    def pdf(self) -> PdfController:
        if self._pdf is None:
            self._pdf = PdfController(
                self.config.pdf, self.guard(), self.pdf_scratch_guard()
            )
        return self._pdf

    def graphics(self) -> GraphicsController:
        if self._graphics is None:
            self._graphics = GraphicsController(
                self.config.graphics, self.guard(), self.graphics_scratch_guard()
            )
        return self._graphics

    def issues(self) -> IssuesController:
        """Signalements. **Seul controleur a ne pas passer par `guard()`.**

        Il ne lit ni n'ecrit rien chez l'utilisateur : il n'a donc pas de
        perimetre de fichiers a faire respecter. La consequence importe --
        cette famille **fonctionne sans dossier autorise**, et c'est
        indispensable : « aucun dossier n'a ete choisi et je ne comprends pas
        pourquoi » est exactement ce qu'il faut pouvoir remonter.
        """
        if self._issues is None:
            self._issues = IssuesController(self.config, self.audit, self.tool_names)
        return self._issues

    # --------------------------------------------------------------- temporaire

    def purge_stale_scratch(self) -> list[str]:
        """Supprime au demarrage les executions trop vieilles des temporaires.

        Une execution interrompue par un arret du serveur n'a personne pour la
        nettoyer : sans ce passage, les temporaires ne font que grossir. Chacun a
        sa propre retention, et un module desactive n'est pas visite -- sa racine
        peut tres bien ne pas exister.

        Le dossier de travail du chantier cartographique (`aiw.mapping`)
        n'est pas purge ici : il n'a pas de retention par anciennete (to_do
        §9, arbitrage n6) -- limitation assumee, pas un oubli.
        """
        supprimees: list[str] = []
        if self.config.analysis.enabled:
            analyse = AnalysisScratchSpace(self.scratch_guard())
            supprimees += analyse.purge_older_than(
                self.config.analysis.scratch_retention_minutes
            )
        if self.config.pdf.enabled:
            transcriptions = PdfScratchSpace(self.pdf_scratch_guard())
            supprimees += transcriptions.purge_older_than(
                self.config.pdf.scratch_retention_minutes
            )
        if self.config.graphics.enabled:
            figures = GraphicsScratchSpace(self.graphics_scratch_guard())
            supprimees += figures.purge_older_than(
                self.config.graphics.scratch_retention_minutes
            )
        return supprimees

    # --------------------------------------------------------------------- validation

    async def approve(self, request: ApprovalRequest) -> dict[str, Any]:
        """Demande la validation humaine ; leve `ApprovalDenied` en cas de refus."""
        decision = await self.gate.require(request)
        return decision.to_dict()

    async def shutdown(self) -> None:
        if self._browser is not None:
            await self._browser.close()
        # Les executions d'exploration de l'analyse survivent a l'arret : rien ne
        # dit qu'elles ont servi, et la purge par anciennete les reprend au
        # demarrage suivant (`purge_stale_scratch`).
        if self._plans is not None:
            # Un plan abandonne peut retenir un rapport de plusieurs Mo : pas
            # de purge par anciennete, mais rien ne survit a l'arret.
            self._plans.clear()
        if self._chantiers is not None:
            # Un chantier construit mais jamais execute ni abandonne tiendrait
            # sinon indefiniment ses cartes chargees en memoire sur un serveur
            # long-vivant : voir la note de tete de `chantiers_ouverts.py`.
            # Pas de purge par anciennete pour ce registre -- limitation
            # assumee, documentee au registre du lot 5.
            self._chantiers.clear()
        if self._declarations is not None:
            self._declarations.clear()
        # Le cache des transcriptions n'est volontairement pas purge ici : il a
        # ete facture a la page, et il doit survivre a un redemarrage du serveur.
        # C'est la retention par anciennete qui s'en charge, et elle se compte en
        # heures.
        #
        # Le temporaire des figures non plus, pour une autre raison : aucune de
        # ses executions n'est jamais marquee terminee. Un jeu de figures se
        # produit en serie pour un meme document, et exporter la troisieme sur
        # douze ne dit rien des neuf autres. La retention seule reprend la place.
