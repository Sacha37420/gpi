"""Erreurs du wrapper.

Chaque erreur porte un `code` stable : il est renvoye tel quel a l'agent IA dans
la reponse de l'outil MCP, ce qui lui permet de reagir (redemander une
validation, choisir un autre chemin) sans avoir a analyser un message libre.
"""

from __future__ import annotations


class AiwError(Exception):
    """Erreur metier du wrapper, sure a montrer a l'agent."""

    code = "aiw_error"
    #: Indication d'action renvoyee au modele avec l'erreur.
    hint: str | None = None

    def __init__(self, message: str, *, hint: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if hint is not None:
            self.hint = hint

    def to_dict(self) -> dict[str, str]:
        payload = {"code": self.code, "message": self.message}
        if self.hint:
            payload["hint"] = self.hint
        return payload


class ConfigError(AiwError):
    code = "config_error"


class WorkspaceNotSelected(AiwError):
    code = "workspace_not_selected"
    hint = (
        "Demande a l'utilisateur de lancer `aiw select-workspace` (ou l'outil "
        "workspace_select) pour choisir le dossier autorise. Aucun acces fichier "
        "n'est possible avant."
    )


class PathOutsideWorkspace(AiwError):
    code = "path_outside_workspace"
    hint = "Utilise un chemin situe dans le dossier autorise (voir workspace_status)."


class ForbiddenCommand(AiwError):
    code = "forbidden_command"
    hint = "Consulte command_policy pour la liste des programmes autorises."


class ApprovalDenied(AiwError):
    code = "approval_denied"
    hint = (
        "L'utilisateur a refuse. N'essaie pas de contourner : explique-lui ce que tu "
        "voulais faire et attends de nouvelles instructions."
    )


class ApprovalExpired(ApprovalDenied):
    """La fenetre s'est affichee et personne n'a repondu dans le delai.

    Sous-classe de `ApprovalDenied` : l'action est refusee, et tout ce qui
    rattrape un refus continue de la rattraper. Le code distinct sert a ne pas
    rapporter « l'utilisateur a refuse » quand il n'a rien decide.
    """

    code = "approval_expired"
    hint = (
        "Personne n'a repondu a la fenetre dans le delai : ce n'est pas un refus. "
        "Dis-le a l'utilisateur tel quel, et ne relance que s'il te le demande."
    )


class ApprovalUnavailable(AiwError):
    code = "approval_unavailable"
    hint = (
        "Aucun canal de validation n'est disponible sur cette machine ; l'action est "
        "refusee par defaut. L'utilisateur doit verifier `aiw doctor`."
    )


class BrowserError(AiwError):
    code = "browser_error"


class WebError(AiwError):
    """Refus de politique, panne reseau ou erreur de service sur une recuperation."""

    code = "web_error"
    hint = (
        "Appelle web_policy : il donne les schemas acceptes, les domaines autorises "
        "ou interdits, et les plafonds en vigueur. Une erreur de service est rendue "
        "telle quelle -- ne la contourne pas par une nouvelle tentative."
    )


class DocumentError(AiwError):
    code = "document_error"


class FeatureDisabled(AiwError):
    code = "feature_disabled"
    hint = "Cette famille d'outils est desactivee dans la configuration (~/.aiw/config.json)."


class AnalysisError(AiwError):
    code = "analysis_error"


class DatasetError(AnalysisError):
    code = "dataset_error"
    hint = "Appelle analysis_describe pour voir le schema reellement lu."


class PdfError(AiwError):
    code = "pdf_error"
    hint = (
        "Appelle pdf_status : il donne l'etat du module PDF, la presence de la clef "
        "d'API, les executions vivantes et les outils reellement disponibles."
    )


class MissingCredential(AiwError):
    """Aucune clef d'API disponible pour un service distant.

    Code distinct de `pdf_error` a dessein : c'est la seule panne de cette
    famille que l'agent ne peut pas reparer lui-meme, et il doit pouvoir la
    reconnaitre sans lire le message. Une clef ne se demande pas dans un
    parametre d'outil -- elle serait recopiee dans le journal d'audit -- et elle
    ne s'invente pas.
    """

    code = "missing_credential"
    hint = (
        "La clef d'API ne peut pas venir du modele. `pdf_status` affiche la marche a "
        "suivre dans `credential.setup_steps` : creer une clef sur "
        "https://console.mistral.ai/ , puis `aiw set-mistral-key`, puis relancer le "
        "serveur MCP."
    )


class OcrServiceError(PdfError):
    """Refus ou panne du service de transcription, rendu tel quel avec son code."""

    code = "ocr_service_error"
    hint = (
        "L'erreur du service est rendue telle quelle : ne la contourne pas par une "
        "nouvelle tentative. Une transcription partielle passee pour complete ne se "
        "voit nulle part."
    )


class IssueError(AiwError):
    """Refus portant sur un signalement : sa categorie, ses champs, son doublon."""

    code = "issue_error"
    hint = (
        "Appelle issue_status : il donne l'etat du module, la presence du jeton, le "
        "projet vise et les outils reellement disponibles. issue_catalog donne la "
        "structure fermee des signalements -- categories, champs, questions."
    )


class GitlabServiceError(IssueError):
    """Refus ou panne du service GitLab, rendu tel quel avec son code.

    Code distinct a dessein : un signalement refuse pour sa forme se corrige en
    reecrivant des champs, un signalement refuse par le service ne se corrige
    pas du tout par l'agent -- c'est un jeton, un droit ou un reseau, et les
    trois sont du ressort de l'utilisateur.
    """

    code = "gitlab_service_error"
    hint = (
        "L'erreur du service est rendue telle quelle : ne la contourne pas par une "
        "nouvelle tentative. Une creation d'issue rejouee apres un delai depasse produit "
        "un doublon que personne ne voit partir."
    )


class MappingError(AiwError):
    code = "mapping_error"
    hint = (
        "Appelle map_status : il donne l'etat du module cartographique, ses "
        "dependances, ses executions vivantes et les outils reellement disponibles."
    )


class LayerError(MappingError):
    code = "layer_error"
    hint = (
        "Une couche nait d'une source ou d'une operation sur des couches existantes, "
        "jamais d'une geometrie fournie par le modele. Reprends l'identifiant de couche "
        "rendu par l'outil qui l'a produite."
    )


class CrsError(MappingError):
    code = "crs_error"
    hint = (
        "Le systeme de coordonnees d'une donnee se lit dans le fichier ou se fait "
        "declarer par l'utilisateur : il ne se devine pas. Les codes et leur domaine de "
        "validite sont verifies dans la base EPSG de pyproj, jamais recites de memoire."
    )


class GraphicsError(AiwError):
    code = "graphics_error"
    hint = (
        "Appelle figure_status : il donne l'etat du module de figures, ses dependances, "
        "ses executions vivantes et les outils reellement disponibles."
    )


class FigureError(GraphicsError):
    """Refus portant sur une figure : sa grammaire, son identite, son contenu."""

    code = "figure_error"
    hint = (
        "Appelle figure_catalog : le catalogue est ferme, et ce qui n'y figure pas "
        "n'existe pas. Un besoin non couvert se signale a l'utilisateur plutot que de se "
        "contourner par un enchainement astucieux."
    )


class SeriesError(GraphicsError):
    """Refus portant sur les nombres d'une figure : leur origine ou leur forme.

    Code distinct a dessein : c'est la seule famille de refus de ce module qui
    protege la regle qui prime sur toutes les autres -- une figure dit d'ou
    viennent ses nombres. L'agent doit pouvoir la reconnaitre sans lire le
    message, parce que la reponse n'est jamais « recommence autrement » mais
    « designe un fichier, ou declare que tu les as saisis ».
    """

    code = "series_error"
    hint = (
        "Une serie entre par un fichier designe -- figure_data_describe donne ses "
        "colonnes reelles -- ou declaree litterale avec origine='utilisateur'. Le module "
        "ne calcule rien : une tendance, un lissage ou une moyenne viennent du module "
        "d'analyse et entrent comme une serie de plus."
    )


class RenderError(GraphicsError):
    """Refus ou panne du rendu image, qui a ses propres dependances."""

    code = "render_error"
    hint = (
        "Le rendu PNG demande le navigateur chromium de Playwright. Le HTML et le SVG, "
        "eux, sortent sans lui : propose-les plutot que d'abandonner la figure."
    )


class PdfDocError(AiwError):
    """Refus de la fabrication de PDF interactifs.

    Distinct de `PdfError`, qui appartient a la transcription : les deux
    familles portent des promesses opposees, et un agent qui recoit un code
    d'erreur doit savoir laquelle vient de refuser. Confondre les deux
    l'enverrait chercher une cle d'API pour un probleme de cadre trop petit.
    """

    code = "pdfdoc_error"
    hint = (
        "Appelle pdfdoc_status : il donne l'etat du module, ses dependances, ses "
        "executions vivantes et les outils reellement disponibles. Pour savoir ce qui "
        "est livrable et ce qui ne l'est pas -- avec la raison -- appelle "
        "pdfdoc_capabilities : il porte la matrice de portabilite des lecteurs."
    )


class InteractiveError(PdfDocError):
    """Refus portant sur la couche interactive : champ, lien, signet, ordre.

    Code distinct a dessein : c'est la famille de refus qui protege les regles
    qui priment sur les autres -- un document ne fait rien d'autre que
    s'afficher et se remplir, et il ne fait que ce que les lecteurs courants
    savent tous faire. L'agent doit la reconnaitre sans lire le message, parce
    que la reponse n'est jamais « recommence autrement » mais « cette capacite
    n'est pas livrable, et le catalogue dit pourquoi ».
    """

    code = "interactive_error"
    hint = (
        "Un champ porte toujours son intitule accessible, une URL un schema admis, un "
        "lien interne une page qui existe. Ce qu'un lecteur courant ne rend pas n'est "
        "pas livre : pdfdoc_capabilities donne la matrice et le motif de chaque refus."
    )


class BudgetError(PdfDocError):
    """Refus d'un texte qui ne tient pas dans l'emplacement qui l'accueille.

    Un PDF ne recalcule rien : ce qui depasse est coupe une fois pour toutes,
    chez tout le monde, sans message. Ce refus arrive donc **avant** l'ecriture,
    avec le compte reel -- jamais une troncature, jamais une reduction de corps
    decidee seule.
    """

    code = "budget_error"
    hint = (
        "Demande le budget de l'emplacement avant d'ecrire : il rend le nombre de "
        "signes admis et le regime qui l'a calcule. Raccourcis le texte, ou choisis un "
        "emplacement plus grand ; le module ne tronque pas a ta place."
    )
