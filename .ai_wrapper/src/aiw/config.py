"""Configuration persistante du wrapper.

Le fichier de configuration vit **hors du dossier de travail** (par defaut
``~/.aiw/config.json``). C'est un choix de securite : le dossier de travail est
justement la zone ou l'agent peut ecrire et executer des commandes. Si la
configuration y vivait, une commande autorisee pourrait elargir sa propre
autorisation. `Config.validate()` refuse d'ailleurs explicitement une
configuration situee sous la racine du dossier de travail.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypeVar

from .errors import ConfigError

CONFIG_VERSION = 1

#: Forme d'un code EPSG. Seule la **forme** se verifie ici : savoir si un code
#: existe, et jusqu'ou il est valable, se lit dans la base EPSG de `pyproj`,
#: qui est un extra optionnel et peut tres bien ne pas etre installe.
_EPSG_CODE_RE = re.compile(r"^EPSG:\d+$")

#: Programmes autorises par defaut. Volontairement centre sur l'outillage de
#: developpement. Les commandes destructives (`rm`, `del`, ...) en sont absentes :
#: c'est a l'utilisateur de les ajouter s'il les veut.
DEFAULT_ALLOWED_COMMANDS: tuple[str, ...] = (
    "git",
    "python",
    "python3",
    "pip",
    "pytest",
    "ruff",
    "black",
    "mypy",
    "node",
    "npm",
    "npx",
    "pnpm",
    "yarn",
    "tsc",
    "make",
    "go",
    "cargo",
    "rustc",
    "dotnet",
    "java",
    "mvn",
    "gradle",
    "rg",
    "grep",
    "fd",
    "ls",
    "dir",
    "mkdir",
    "cp",
    "mv",
)

#: Variables d'environnement transmises aux commandes. Tout le reste est retire,
#: pour eviter qu'un jeton present dans l'environnement de l'IDE ne fuite dans un
#: processus enfant.
DEFAULT_ENV_PASSTHROUGH: tuple[str, ...] = (
    "PATH",
    "PATHEXT",
    "SYSTEMROOT",
    "WINDIR",
    "COMSPEC",
    "TEMP",
    "TMP",
    "TMPDIR",
    "HOME",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMFILES",
    "PROGRAMFILES(X86)",
    "PROGRAMDATA",
    "PROGRAMW6432",
    "NUMBER_OF_PROCESSORS",
    "PROCESSOR_ARCHITECTURE",
    "OS",
    "LANG",
    "LC_ALL",
    "TZ",
    "TERM",
    "PYTHONIOENCODING",
    "PYTHONUTF8",
)

#: Meme si un nom figure dans `env_passthrough`, il est retire quand il ressemble
#: a un secret.
SECRET_ENV_MARKERS: tuple[str, ...] = (
    "TOKEN",
    "SECRET",
    "PASSWORD",
    "PASSWD",
    "APIKEY",
    "API_KEY",
    "CREDENTIAL",
    "PRIVATE_KEY",
    "SESSION",
    "COOKIE",
)

T = TypeVar("T")


def aiw_home() -> Path:
    """Repertoire d'etat du wrapper (`AIW_HOME` sinon `~/.aiw`)."""
    raw = os.environ.get("AIW_HOME")
    return Path(raw).expanduser() if raw else Path.home() / ".aiw"


def config_path() -> Path:
    """Chemin du fichier de configuration (`AIW_CONFIG` sinon `<AIW_HOME>/config.json`)."""
    raw = os.environ.get("AIW_CONFIG")
    return Path(raw).expanduser() if raw else aiw_home() / "config.json"


def analysis_scratch_root() -> Path:
    """Racine du temporaire du module d'analyse (`<AIW_HOME>/analysis`).

    Elle est derivee de `AIW_HOME` et non reglable dans le fichier de
    configuration : c'est ce qui la garde hors du dossier de travail par
    construction. Le module d'analyse y ecrit sans validation ; si l'utilisateur
    pouvait la deplacer par simple cle JSON, il pourrait la faire pointer dans sa
    propre zone sans s'en rendre compte. `ScratchGuard` refuse d'ailleurs cette
    situation au demarrage.
    """
    return aiw_home() / "analysis"


def mapping_scratch_root() -> Path:
    """Racine du temporaire du module cartographique (`<AIW_HOME>/mapping`).

    Meme raisonnement que pour `analysis_scratch_root()`, et meme refus de la
    rendre reglable par le fichier de configuration : le module y ecrit sans
    validation, donc elle doit rester hors du dossier de travail par
    construction. Elle est distincte de celle de l'analyse, et les deux
    s'ignorent : aucune couche ne va lire un jeu de donnees d'analyse, aucune
    analyse ne va lire une couche. Ce qui passe d'un module a l'autre passe par
    le dossier autorise, donc sous le regard de l'utilisateur.
    """
    return aiw_home() / "mapping"


def pdf_scratch_root() -> Path:
    """Racine du temporaire des transcriptions (`<AIW_HOME>/pdf`).

    Meme raisonnement que pour les deux autres temporaires, et meme refus de la
    rendre reglable par le fichier de configuration : le module y ecrit sans
    validation, donc elle doit rester hors du dossier de travail par
    construction.

    Ce temporaire-ci a une particularite : **ce qu'il contient a coute de
    l'argent**. Une transcription est facturee a la page ; la relire ne doit pas
    la repayer. C'est pourquoi sa retention se compte en heures la ou celle de
    l'analyse se compte en minutes.
    """
    return aiw_home() / "pdf"


def graphics_scratch_root() -> Path:
    """Racine du temporaire des figures (`<AIW_HOME>/graphics`).

    Meme raisonnement que pour les trois autres temporaires, et meme refus de la
    rendre reglable par le fichier de configuration : le module y ecrit sans
    validation, donc elle doit rester hors du dossier de travail par
    construction.

    Ce temporaire-ci a une particularite : **il n'est pas purge apres son geste
    de sortie**. Une carte est le bout d'une chaine ; un jeu de figures se
    produit en serie pour un meme document, et exporter la troisieme figure sur
    douze ne doit pas emporter les neuf autres. C'est la retention qui s'en
    charge, comme pour le cache des transcriptions -- pour une autre raison.
    """
    return aiw_home() / "graphics"


def pdfdoc_scratch_root() -> Path:
    """Racine du temporaire des PDF fabriques (`<AIW_HOME>/pdfdoc`).

    Cinquieme temporaire, meme raisonnement que les quatre autres et meme refus
    de le rendre reglable : le module y ecrit sans validation, donc sa racine
    doit rester hors du dossier de travail par construction.

    **Il n'est pas purge apres l'export**, et le motif est celui des figures
    plutot que celui de la cartographie. Une carte est le bout d'une chaine :
    quand elle est deposee, l'execution n'a plus d'objet. Un jeu de documents se
    produit en serie pour un meme dossier -- un rapport, ses trois annexes, deux
    variantes d'un formulaire -- et deposer le troisieme sur douze ne dit rien
    des neuf autres. Emporter les onze restants parce que le douzieme vient
    d'etre ecrit serait une perte silencieuse. C'est la retention qui reprend la
    place, ou `pdfdoc_scratch_purge` quand le dossier est fini.

    Le nom voisine avec celui du cache des transcriptions (`<AIW_HOME>/pdf`)
    sans le recouvrir : le confinement compare des composants de chemin, pas des
    prefixes de chaine, donc `pdf` et `pdfdoc` restent deux zones disjointes.
    """
    return aiw_home() / "pdfdoc"


def _build(cls: type[T], data: Any) -> T:
    """Instancie une dataclasse en ignorant les cles inconnues.

    Le fichier de configuration est ecrit a la main : une cle obsolete ou mal
    orthographiee ne doit pas empecher le serveur de demarrer.
    """
    if not isinstance(data, dict):
        return cls()  # type: ignore[call-arg]
    known = {f.name for f in fields(cls)}  # type: ignore[arg-type]
    return cls(**{k: v for k, v in data.items() if k in known})  # type: ignore[arg-type]


@dataclass
class ApprovalConfig:
    """Reglages du portail de validation humaine."""

    #: "auto" | "tk" | "windows" | "zenity" | "kdialog" | "osascript" | "console"
    backend: str = "auto"
    #: Delai avant refus automatique. Un dialogue jamais ferme ne doit pas figer
    #: l'agent. L'expiration refuse toujours, et se rapporte comme telle
    #: (`approval_expired`) : ce n'est pas une decision de l'utilisateur.
    timeout_seconds: int = 300
    #: Autorise la case "ne plus me demander" dans le dialogue.
    allow_session_scope: bool = True
    #: Duree d'une autorisation memorisee, en minutes. Une delegation sans fin
    #: n'en est plus une : passe ce delai, la validation est redemandee. Le
    #: dialogue graphique laisse l'utilisateur choisir parmi
    #: `session_ttl_choices` ; les backends qui ne savent pas afficher de
    #: selecteur retombent sur cette valeur.
    session_ttl_minutes: int = 10
    #: Durees proposees dans le selecteur, en minutes.
    session_ttl_choices: list[int] = field(default_factory=lambda: [1, 5, 10, 20])
    #: Taille max du corps affiche dans le dialogue (apercu de diff, valeurs...).
    max_body_chars: int = 12000
    #: Plafond de l'autovalidation, en minutes. L'utilisateur l'active en posant
    #: `AIW_AUTOVALIDATION=<minutes>` dans l'environnement du serveur -- jamais
    #: dans un fichier du dossier de travail, que l'agent peut ecrire. Ce plafond
    #: la ramene a une duree bornee : un blanc-seing sans fin n'est plus une
    #: delegation. Le defaut couvre une journee de travail.
    autovalidation_max_minutes: int = 480


@dataclass
class BrowserConfig:
    enabled: bool = True
    #: "chromium" | "firefox" | "webkit"
    engine: str = "chromium"
    #: Faux par defaut : l'utilisateur doit voir ce que l'agent manipule.
    headless: bool = False
    #: Exigence n1 du cahier des charges : *toute* action navigateur est validee.
    #: Passer a false ne dispense que les lectures (snapshot, texte, capture).
    require_approval_for_reads: bool = True
    #: Vide = tous les domaines http(s) sont proposables a la validation.
    allowed_domains: list[str] = field(default_factory=list)
    blocked_domains: list[str] = field(default_factory=list)
    navigation_timeout_ms: int = 30000
    max_text_chars: int = 40000
    max_snapshot_elements: int = 400
    viewport_width: int = 1280
    viewport_height: int = 900
    #: Limite de `browser_download`, pour eviter qu'une URL ne remplisse le disque.
    max_download_bytes: int = 50 * 1024 * 1024


@dataclass
class WebConfig:
    """Reglages de la recuperation directe d'une URL (`web_fetch`).

    Elle double le navigateur pour un usage precis : lire une page ou une
    reponse d'API sans lancer Chromium, sans rendu et sans JavaScript. Ce qu'elle
    ne fait pas est aussi important que ce qu'elle fait -- **GET seul, aucun
    en-tete fourni par le modele, aucun corps de requete** : une passerelle qui
    saurait poster un contenu arbitraire vers une URL arbitraire serait un canal
    de sortie pour tout ce qu'elle a le droit de lire.
    """

    enabled: bool = True
    #: Chaque recuperation ouvre une fenetre. Passer a false, c'est autoriser
    #: l'agent a joindre n'importe quel hote autorise sans que rien ne s'affiche.
    require_approval: bool = True
    #: Vide = tous les hotes http(s) sont proposables a la validation.
    allowed_domains: list[str] = field(default_factory=list)
    blocked_domains: list[str] = field(default_factory=list)
    #: Un service d'entreprise legitime vit souvent sur une adresse privee, et une
    #: mise au point se fait sur la boucle locale : ces hotes restent joignables,
    #: mais la fenetre de validation dit toujours qu'ils le sont.
    allow_private_hosts: bool = True
    #: Les adresses de lien local (169.254.0.0/16, fe80::/10) portent les services
    #: de metadonnees des fournisseurs de cloud. Elles ne sont jamais une cible
    #: legitime depuis un poste de travail, et c'est par elles que passe la
    #: variante la plus rentable de la falsification de requete cote serveur.
    allow_link_local: bool = False
    timeout_seconds: int = 30
    max_response_bytes: int = 20 * 1024 * 1024
    #: Au-dela, le texte rendu a l'agent est coupe -- mais le corps complet est
    #: alors ecrit dans le dossier des telechargements, et la reponse dit ou.
    max_text_chars: int = 40_000
    max_redirects: int = 5
    #: Vide = l'identite par defaut de la passerelle (`aiw.web.client.USER_AGENT`).
    user_agent: str = ""


@dataclass
class OfficeConfig:
    enabled: bool = True
    require_approval_for_writes: bool = True
    #: Copie horodatee dans `<workspace>/.aiw-backups/` avant chaque ecriture.
    backup_before_write: bool = True
    max_cells_per_read: int = 20000


@dataclass
class CommandsConfig:
    enabled: bool = True
    #: Le cahier des charges n'exige que le confinement ; la validation reste
    #: activee par defaut car une commande reste la capacite la plus large.
    require_approval: bool = True
    allowed: list[str] = field(default_factory=lambda: list(DEFAULT_ALLOWED_COMMANDS))
    timeout_seconds: int = 120
    max_output_bytes: int = 100_000
    #: Interdit `python -c "..."` & co : un script inline est invisible dans le
    #: depot, un fichier .py commite est relisible.
    block_inline_interpreter_code: bool = True
    #: Refuse un argument qui designe un chemin hors du dossier autorise.
    block_paths_outside_workspace_in_args: bool = True
    env_passthrough: list[str] = field(default_factory=lambda: list(DEFAULT_ENV_PASSTHROUGH))
    env_extra: dict[str, str] = field(default_factory=dict)


@dataclass
class AnalysisConfig:
    """Reglages du module d'analyse de donnees.

    Cette famille se comporte a l'envers des cinq autres : elle calcule et
    ecrit beaucoup, mais dans un temporaire a elle, hors du dossier autorise.
    Un seul geste est validable, l'ecriture du document final chez
    l'utilisateur. Les garde-fous ci-dessous ne protegent donc pas ses fichiers
    -- c'est le confinement qui s'en charge -- mais sa machine et le contexte de
    l'agent : un jeu de donnees trop gros, un rapport de plusieurs Go ou une
    reponse d'outil de 500 Ko sont trois facons de rendre la session
    inutilisable.
    """

    #: L'ecriture du rapport (`analysis_plan_executer`) est **toujours** validee
    #: et precedee d'une sauvegarde : il n'y a pas de reglage pour s'en passer.
    enabled: bool = True

    #: --- garde-fous de taille
    max_rows: int = 200_000  # au-dela : echantillonnage annonce
    max_columns: int = 200
    max_source_bytes: int = 200 * 1024 * 1024
    max_html_bytes: int = 40 * 1024 * 1024
    warn_html_bytes: int = 10 * 1024 * 1024
    #: Taille max du resume JSON renvoye au modele. Un rapport ne doit pas
    #: inonder le contexte de l'agent.
    max_result_chars: int = 20_000

    #: --- regression
    obs_per_term: int = 10  # k_max = n // obs_per_term
    max_terms: int = 5  # plafond dur
    screen_top_features: int = 40
    max_models: int = 200_000
    beam_width: int = 50
    alpha: float = 0.05  # seuil de p-value d'un terme negligeable
    beta_min: float = 0.02  # coefficient standardise minimal
    delta_r2_min: float = 0.001
    cv_folds: int = 5
    cv_repeats: int = 3
    max_plotted_models: int = 20  # 0 = pas de plafond

    #: --- clustering
    max_clusters: int = 8
    min_cluster_size: int = 20
    min_silhouette_gain: float = 0.02
    stability_draws: int = 20
    stability_ari_min: float = 0.70

    #: --- transformees
    default_window: str = "hann"
    laplace_sigma_count: int = 5
    coherence_min: float = 0.80

    #: --- rendu
    plotly_js: str = "inline"  # "inline" | "cdn"
    theme: str = "auto"  # "auto" | "clair" | "sombre"

    #: --- temporaire
    scratch_retention_minutes: int = 120
    random_seed: int = 20260821


#: Methodes de reechantillonnage qui n'inventent aucune valeur : la valeur rendue
#: est celle d'un pixel qui existe. Ce sont les seules admises sur un raster
#: categoriel -- moyenner une classe 3 et une classe 5 donne une classe 4 qui
#: n'existe pas, et rien en aval ne le signalerait.
RESAMPLING_CATEGORICAL: tuple[str, ...] = ("nearest",)

#: Methodes qui interpolent, donc reservees aux rasters continus.
RESAMPLING_INTERPOLATING: tuple[str, ...] = ("bilinear", "cubic")

RESAMPLING_METHODS: tuple[str, ...] = RESAMPLING_CATEGORICAL + RESAMPLING_INTERPOLATING


@dataclass
class MappingConfig:
    """Reglages du module cartographique.

    Il partage avec l'analyse sa facon de travailler -- calcul libre dans un
    dossier de travail a lui, une seule ecriture validee en bout de chaine,
    toujours precedee d'une sauvegarde du fichier remplace. Ses plafonds
    s'appliquent a chaque source d'un chantier et **ne se passent pas en
    parametre d'outil** : un garde-fou que l'agent fixerait lui-meme n'en
    serait pas un.

    Les valeurs absurdes se refusent au demarrage, dans `Config.validate()`.
    Les reglages de l'ancienne recuperation distante (pagination, delai,
    domaines bloques, geocodage) ont disparu avec elle : une cle restee dans
    `config.json` est ignoree sans bloquer le demarrage.
    """

    enabled: bool = True

    #: --- CRS de travail
    #: Toutes les couches d'une execution le partagent : melanger deux CRS dans
    #: une meme chaine d'operations est l'une des facons les plus courantes de
    #: produire une carte fausse. Le code est verifie -- comme son domaine de
    #: validite -- dans la base EPSG de `pyproj` au moment de s'en servir, jamais
    #: ici : ce fichier ne sait pas ce qu'un code EPSG veut dire.
    default_crs: str = "EPSG:2154"

    #: --- garde-fous vecteur
    #: Entites lues par source. Depassement refuse **avec le compte reel** dans
    #: le message : l'agent le rapporte a l'utilisateur au lieu de tatonner.
    max_features: int = 50_000

    #: --- garde-fous raster
    max_raster_pixels: int = 50_000_000
    max_raster_bytes: int = 200 * 1024 * 1024
    #: Methode appliquee a une source qui n'en declare pas dans son `spec`.
    default_resampling_continuous: str = "bilinear"
    default_resampling_categorical: str = "nearest"

    #: --- plafonds de contexte
    max_result_chars: int = 20_000


#: Granularites de score de confiance acceptees par le service d'OCR. `page` est
#: la seule qui ne gonfle pas la reponse : `word` y ajoute un score par mot, ce
#: qui multiplie sa taille sans rien apprendre de plus a qui lit une page.
CONFIDENCE_GRANULARITIES: tuple[str, ...] = ("page", "word", "block")


@dataclass
class PdfConfig:
    """Reglages de la transcription de documents PDF par le service d'OCR Mistral.

    Cette famille tient des deux autres : elle **calcule dans un temporaire a
    elle** comme l'analyse et la cartographie, et elle **sort vers un service
    distant** comme le navigateur. D'ou deux gestes valides et un seul secret :

    * l'envoi du document a Mistral -- c'est une donnee de l'utilisateur qui
      quitte sa machine, il doit le voir avant, pas apres ;
    * le depot de la transcription chez lui, en fin de chaine.

    La clef d'API ne figure pas ici, et c'est delibere : ce fichier est relu,
    copie, parfois versionne par erreur. Elle vit dans `<AIW_HOME>/secrets.json`
    ou dans l'environnement (voir `aiw.secrets`).
    """

    enabled: bool = True
    #: L'envoi du document au service distant. Passer a false, c'est laisser
    #: partir les documents de l'utilisateur sans qu'aucune fenetre ne s'ouvre.
    require_approval_for_transcription: bool = True
    #: Le depot de la transcription dans le dossier autorise.
    require_approval_for_writes: bool = True
    backup_before_write: bool = True

    #: --- service
    #: Hote fixe dans la configuration, jamais dans un parametre d'outil :
    #: l'agent ne choisit pas ou part le document.
    api_base: str = "https://api.mistral.ai"
    model: str = "mistral-ocr-latest"
    #: L'OCR d'un document de plusieurs centaines de pages est long : ce n'est
    #: pas le delai d'une requete ordinaire.
    timeout_seconds: int = 300

    #: --- garde-fous de taille
    #: Le document part encode en base64 dans le corps de la requete, ce qui le
    #: gonfle d'un tiers. Au-dela de ce plafond, la passerelle refuse plutot que
    #: de tenter : la route par la Files API du service n'est pas implementee.
    max_source_bytes: int = 20 * 1024 * 1024
    max_response_bytes: int = 100 * 1024 * 1024
    #: Plafond de la reponse JSON rendue au modele. La transcription complete vit
    #: dans le temporaire ; l'inonder de markdown ne lui apprendrait rien.
    max_result_chars: int = 20_000
    #: Nombre de caracteres de transcription rendus par defaut a `pdf_read`.
    default_read_chars: int = 8_000

    #: --- ce qu'on demande au service
    #: **Le reglage qui compte.** A `page`, chaque page revient avec son score de
    #: confiance moyen et minimal. Une page mal ocerisee rend un texte
    #: parfaitement fluide et faux : sans ces deux nombres, rien ne la distingue
    #: d'une bonne. Le mettre a `null` desactive les scores -- et interdit alors
    #: de presenter la transcription comme verifiee.
    confidence_scores_granularity: str | None = "page"
    #: Les images des pages ne sont pas rapatriees : leur base64 pese plus que
    #: tout le reste de la reponse, et le module ne les exploite pas.
    include_image_base64: bool = False
    #: En-tetes et pieds de page sortis du corps du texte, dans leurs propres
    #: champs : ils se repetent a chaque page et polluent la lecture.
    extract_header: bool = True
    extract_footer: bool = True

    #: --- temporaire
    #: En heures, non en minutes : une transcription a ete facturee a la page, la
    #: relire ne doit pas la repayer.
    scratch_retention_minutes: int = 1440


#: Themes de figure. `auto` laisse la page decider selon `prefers-color-scheme`
#: et rend les fonds transparents -- sauf pour un PNG, ou il se resout en `clair`
#: avec un fond opaque : une image transparente posee sur une diapositive sombre
#: donne du texte noir sur fond noir, et la perte ne se voit qu'a la projection.
FIGURE_THEMES: tuple[str, ...] = ("auto", "clair", "sombre")


@dataclass
class GraphicsConfig:
    """Reglages du module de figures.

    Il travaille comme l'analyse et la cartographie -- calcul libre dans un
    temporaire a lui, une seule ecriture validee -- et y ajoute deux natures de
    plafonds que ni l'une ni l'autre n'a :

    * ceux du **volume dessine**, parce qu'une serie de deux millions de points
      ou un logigramme de mille noeuds ne produisent pas une figure mais un
      fichier illisible que personne ne relira ;
    * ceux du **rendu image**, ou le nombre de pixels decide seul du temps de
      capture et de la memoire consommee par le navigateur.

    Un plafond depasse est un **refus avec le compte reel**, jamais un
    echantillonnage : une decimation silencieuse change ce qu'on voit sans que
    rien ne le montre.
    """

    enabled: bool = True
    #: L'export (`figure_export`) est toujours valide ; ce reglage ne regle que
    #: la sauvegarde d'un fichier remplace.
    backup_before_write: bool = True

    #: --- volume dessine
    #: Au-dela, refus avec le compte reel. Ce n'est pas une limite technique :
    #: c'est le seuil au-dela duquel une courbe ne se lit plus, et ou la bonne
    #: reponse est d'agreger en amont -- dans le classeur ou dans l'analyse --
    #: plutot que d'empiler des points invisibles.
    max_points_par_serie: int = 20_000
    max_series: int = 12
    max_noeuds: int = 120
    max_aretes: int = 300
    max_evenements: int = 200

    #: --- rendu image
    #: Le produit largeur x hauteur x echelle^2 est borne par `max_pixels` : ce
    #: sont les pixels reellement peints par le navigateur, et c'est eux qui
    #: coutent.
    largeur_px: int = 1280
    hauteur_px: int = 720
    echelle: int = 2
    max_pixels: int = 40_000_000
    render_timeout_seconds: int = 60

    #: --- page HTML
    #: `inline` integre plotly.js (~3,5 Mo) et rend la page lisible hors ligne ;
    #: `cdn` produit un fichier leger et inutilisable sans reseau. La valeur par
    #: defaut suit la doctrine du depot : une page s'ouvre chez quelqu'un
    #: d'autre, dans six mois, sans reseau.
    plotly_js: str = "inline"
    theme: str = "auto"

    #: --- plafonds de contexte
    max_result_chars: int = 20_000

    #: --- temporaire
    #: **Pas de purge apres l'export** (voir `graphics_scratch_root`) : c'est la
    #: retention qui reprend la place, et elle est plus longue que celle de
    #: l'analyse parce qu'un jeu de figures se produit sur la duree d'un
    #: document.
    scratch_retention_minutes: int = 240


@dataclass
class IssuesConfig:
    """Reglages de la remontee de signalements vers le depot de la passerelle.

    Cette famille est la seule qui parle de la passerelle elle-meme, et la
    seconde -- avec la transcription -- a faire sortir quelque chose de la
    machine. Sa forme suit celle d'Excel et de Word : **lecture libre,
    publication validee**. Chercher ce qui a deja ete signale doit rester
    gratuit, sans quoi personne ne le fera et le depot se remplira de doublons ;
    publier ouvre une fenetre, toujours, et jamais memorisable.

    Le jeton ne figure pas ici, et c'est delibere : ce fichier est relu, copie,
    parfois versionne par erreur. Il vit dans `<AIW_HOME>/secrets.json` ou dans
    l'environnement (voir `aiw.secrets`).
    """

    enabled: bool = True
    #: La publication d'une issue ou d'un commentaire. Passer a false, c'est
    #: laisser un agent ecrire sur un depot public sans qu'aucune fenetre ne
    #: s'ouvre. Il n'existe aucune raison legitime de le faire.
    require_approval_for_publish: bool = True
    #: La recherche. Faux par defaut, et c'est un choix : l'hote et le projet
    #: sont fixes par cette configuration, la requete est un GET, et ce qui en
    #: sort est une poignee de mots du titre. Une fenetre a chaque controle de
    #: doublon rendrait le controle systematique insupportable -- donc il ne
    #: serait plus fait.
    require_approval_for_search: bool = False

    #: --- destination
    #: Fixee ici, jamais dans un parametre d'outil : l'agent ne choisit pas ou
    #: part un signalement. Un outil de publication dont la cible serait un
    #: parametre serait un canal de sortie vers n'importe quel serveur.
    gitlab_base: str = "https://gitlab.cerema.fr"
    project: str = "groupe_batiment_idf/ai_wrapper"
    #: Une issue confidentielle n'est visible que des membres du projet. Vrai
    #: par defaut : un signalement porte le contexte de travail de quelqu'un, et
    #: la categorie qui decrit un garde-fou defaillant est de toute facon forcee
    #: a confidentielle, quel que soit ce reglage.
    confidential_by_default: bool = True

    #: --- garde-fous de taille
    #: Ce qui compte n'est pas le poids : c'est qu'un corps trop long ne se
    #: **relit** plus dans la fenetre de validation, et qu'une fenetre qu'on ne
    #: relit pas est une fenetre qu'on approuve.
    max_title_chars: int = 120
    max_field_chars: int = 1500
    max_body_chars: int = 12_000
    max_comment_chars: int = 2000
    max_response_bytes: int = 5 * 1024 * 1024
    max_result_chars: int = 20_000
    timeout_seconds: int = 30

    #: --- rapprochement des doublons
    search_limit: int = 20
    #: Au-dela, la publication est refusee en donnant le numero de l'issue
    #: existante. Entre 0 et 1.
    duplicate_similarity: float = 0.6

    #: --- annexes facultatives d'un signalement
    #: Nombre d'appels repris dans l'extrait de journal. Leurs **parametres ne
    #: sont jamais joints** : seuls le nom de l'outil, l'etat, la duree et le
    #: code d'erreur partent (voir `aiw.issues.render`).
    audit_tail_entries: int = 30


@dataclass
class PdfDocConfig:
    """Reglages de la fabrication de PDF interactifs.

    Le module travaille comme les figures -- calcul libre dans un temporaire a
    lui, une seule ecriture validee -- et y ajoute une contrainte qu'aucun autre
    n'a : **un PDF ne recalcule rien**. Ce qui depasse d'un cadre est coupe une
    fois pour toutes, chez tout le monde, sans message. Les plafonds ci-dessous
    ne sont donc pas des garde-fous de confort : ils sont ce qui remplace le
    recalcul dont le format ne dispose pas.

    Un plafond depasse est un **refus avec le compte reel**, jamais une
    troncature ni une reduction de corps decidee seule.
    """

    enabled: bool = True
    #: Seule ecriture validee du module : l'export chez l'utilisateur.
    require_approval_for_writes: bool = True
    backup_before_write: bool = True

    #: --- volume du document
    #: Au-dela, refus avec le compte reel. Un document de mille pages n'est pas
    #: refuse parce que le format le limite -- il ne le limite pas -- mais parce
    #: qu'aucune fenetre de validation ne montre mille pages, et qu'un livrable
    #: que personne ne relit est exactement ce que ce depot cherche a eviter.
    max_pages: int = 400
    max_champs: int = 400
    max_signets: int = 500
    #: Profondeur de l'arbre des signets. Au-dela, un plan ne se lit plus.
    max_profondeur_signets: int = 6

    #: --- contraste
    #: Seuils de WCAG 2.2, critere 1.4.3 : 4,5:1 pour le texte courant, 3:1
    #: au-dela de 18 pt (ou 14 pt gras). **Ils ne s'arrondissent pas** : 4,49:1
    #: ne satisfait pas 4,5:1, et le module affiche deux decimales.
    #:
    #: Reserve a dire plutot qu'a taire, et elle est portee par le catalogue :
    #: **ces seuils ne sont pas sources a une norme applicable au PDF.** WCAG
    #: vise le web ; PDF/UA ne porte aucune regle de couleur ; et le seuil que
    #: le RGAA applique a un document passe par une liste que la passerelle n'a
    #: pas lue. Le module refuse donc sur un seuil emprunte, et il le dit.
    contraste_texte: float = 4.5
    contraste_grand_texte: float = 3.0
    #: Au-dela, un corps compte comme « grand texte » au sens de 1.4.3. Ce n'est
    #: **pas** un plancher de lisibilite : s'en servir comme tel serait le
    #: contresens le plus courant sur ce critere.
    grand_texte_pt: float = 18.0

    #: --- plafonds de contexte
    max_result_chars: int = 20_000

    #: --- temporaire
    #: **Pas de purge apres l'export** (voir `pdfdoc_scratch_root`) : un jeu de
    #: documents se produit en serie, et deposer le troisieme sur douze ne doit
    #: pas emporter les neuf autres.
    retention_hours: int = 24


@dataclass
class AuditConfig:
    enabled: bool = True
    #: Vide = `<AIW_HOME>/audit.jsonl`
    path: str = ""


@dataclass
class RecettesConfig:
    """Enregistrement des travaux valides, pour les rejouer sans agent."""

    #: Faux : aucune recette n'est plus ecrite a l'execution d'un plan. Les
    #: recettes existantes restent rejouables.
    enregistrer: bool = True
    #: Dossier des recettes, **relatif au dossier autorise**. Un chemin absolu
    #: est refuse : il ne suivrait pas le dossier autorise quand il change.
    dossier: str = "recettes"


@dataclass
class Config:
    version: int = CONFIG_VERSION
    #: Dossier autorise, choisi par l'utilisateur. `None` = rien n'est permis.
    workspace_root: str | None = None
    workspace_selected_at: str | None = None
    approval: ApprovalConfig = field(default_factory=ApprovalConfig)
    browser: BrowserConfig = field(default_factory=BrowserConfig)
    web: WebConfig = field(default_factory=WebConfig)
    excel: OfficeConfig = field(default_factory=OfficeConfig)
    word: OfficeConfig = field(default_factory=OfficeConfig)
    powerpoint: OfficeConfig = field(default_factory=OfficeConfig)
    commands: CommandsConfig = field(default_factory=CommandsConfig)
    analysis: AnalysisConfig = field(default_factory=AnalysisConfig)
    mapping: MappingConfig = field(default_factory=MappingConfig)
    graphics: GraphicsConfig = field(default_factory=GraphicsConfig)
    pdf: PdfConfig = field(default_factory=PdfConfig)
    #: Voisin de `pdf` dans ce fichier comme dans la documentation : les deux
    #: familles portent des promesses opposees, et les lire l'une apres l'autre
    #: vaut mieux que de les separer par huit reglages sans rapport.
    pdfdoc: PdfDocConfig = field(default_factory=PdfDocConfig)
    issues: IssuesConfig = field(default_factory=IssuesConfig)
    recettes: RecettesConfig = field(default_factory=RecettesConfig)
    audit: AuditConfig = field(default_factory=AuditConfig)

    # ------------------------------------------------------------------ chargement

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Config:
        return cls(
            version=int(data.get("version", CONFIG_VERSION)),
            workspace_root=data.get("workspace_root") or None,
            workspace_selected_at=data.get("workspace_selected_at") or None,
            approval=_build(ApprovalConfig, data.get("approval")),
            browser=_build(BrowserConfig, data.get("browser")),
            web=_build(WebConfig, data.get("web")),
            excel=_build(OfficeConfig, data.get("excel")),
            word=_build(OfficeConfig, data.get("word")),
            powerpoint=_build(OfficeConfig, data.get("powerpoint")),
            commands=_build(CommandsConfig, data.get("commands")),
            analysis=_build(AnalysisConfig, data.get("analysis")),
            mapping=_build(MappingConfig, data.get("mapping")),
            graphics=_build(GraphicsConfig, data.get("graphics")),
            pdf=_build(PdfConfig, data.get("pdf")),
            pdfdoc=_build(PdfDocConfig, data.get("pdfdoc")),
            issues=_build(IssuesConfig, data.get("issues")),
            recettes=_build(RecettesConfig, data.get("recettes")),
            audit=_build(AuditConfig, data.get("audit")),
        )

    @classmethod
    def load(cls, path: Path | None = None) -> Config:
        target = path or config_path()
        if not target.exists():
            return cls()
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ConfigError(f"Configuration illisible ({target}) : {exc}") from exc
        if not isinstance(raw, dict):
            raise ConfigError(f"Configuration invalide ({target}) : un objet JSON est attendu.")
        cfg = cls.from_dict(raw)
        cfg.validate(target)
        return cfg

    # -------------------------------------------------------------- enregistrement

    def save(self, path: Path | None = None) -> Path:
        target = path or config_path()
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_dict(), indent=2, ensure_ascii=False) + "\n"
        # Ecriture atomique : une coupure ne doit pas laisser une configuration
        # tronquee, qui reviendrait a perdre le confinement au prochain demarrage.
        tmp = target.with_suffix(target.suffix + ".tmp")
        tmp.write_text(payload, encoding="utf-8")
        os.replace(tmp, target)
        if os.name != "nt":
            os.chmod(target, 0o600)
        return target

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    # ------------------------------------------------------------------ validation

    def validate(self, source: Path | None = None) -> None:
        if self.approval.timeout_seconds < 5:
            raise ConfigError("approval.timeout_seconds doit valoir au moins 5.")
        if self.approval.autovalidation_max_minutes < 1:
            raise ConfigError(
                "approval.autovalidation_max_minutes doit valoir au moins 1. Pour "
                "interdire l'autovalidation sur cette machine, ne definis pas "
                "AIW_AUTOVALIDATION dans l'environnement du serveur -- elle est "
                "inactive par defaut."
            )
        if self.browser.engine not in {"chromium", "firefox", "webkit"}:
            raise ConfigError("browser.engine doit valoir chromium, firefox ou webkit.")
        if self.commands.timeout_seconds < 1:
            raise ConfigError("commands.timeout_seconds doit etre positif.")

        # Meme raisonnement que pour les modules de calcul : une valeur absurde
        # doit se voir au demarrage, pas au premier appel reseau.
        if self.web.timeout_seconds < 1:
            raise ConfigError("web.timeout_seconds doit etre positif.")
        if self.web.max_response_bytes < 1024:
            raise ConfigError("web.max_response_bytes doit valoir au moins 1024.")
        if self.web.max_text_chars < 1000:
            raise ConfigError(
                "web.max_text_chars doit valoir au moins 1000 : en dessous, la reponse "
                "rendue a l'agent ne porte plus rien d'exploitable."
            )
        if not 0 <= self.web.max_redirects <= 10:
            raise ConfigError("web.max_redirects doit etre compris entre 0 et 10.")

        # Les bornes de l'analyse sont verifiees ici plutot qu'au moment du calcul :
        # une valeur absurde doit se voir au demarrage, pas apres vingt minutes de
        # recherche de modele.
        if self.analysis.obs_per_term < 3:
            raise ConfigError(
                "analysis.obs_per_term doit valoir au moins 3 : en dessous, un modele "
                "compte presque autant de termes que d'observations et n'apprend plus rien."
            )
        if not 1 <= self.analysis.max_terms <= 12:
            raise ConfigError("analysis.max_terms doit etre compris entre 1 et 12.")
        if not 2 <= self.analysis.max_clusters <= 30:
            raise ConfigError("analysis.max_clusters doit etre compris entre 2 et 30.")
        if self.analysis.cv_folds < 2:
            raise ConfigError(
                "analysis.cv_folds doit valoir au moins 2 : avec un seul pli, il n'y a "
                "pas de validation croisee."
            )
        if self.analysis.plotly_js not in {"inline", "cdn"}:
            raise ConfigError("analysis.plotly_js doit valoir 'inline' ou 'cdn'.")

        # Meme raisonnement pour la cartographie : un plafond absurde doit se
        # voir au demarrage, pas a la lecture de la premiere source.
        if not _EPSG_CODE_RE.match(self.mapping.default_crs.strip()):
            raise ConfigError(
                "mapping.default_crs doit s'ecrire 'EPSG:<code>'. Le code lui-meme et "
                "son domaine de validite sont verifies dans la base EPSG de pyproj au "
                "moment de projeter, pas ici."
            )
        if self.mapping.max_features < 1:
            raise ConfigError("mapping.max_features doit etre positif.")
        if self.mapping.max_raster_pixels < 1:
            raise ConfigError("mapping.max_raster_pixels doit etre positif.")
        if self.mapping.max_raster_bytes < 1024:
            raise ConfigError("mapping.max_raster_bytes doit valoir au moins 1024.")
        if self.mapping.default_resampling_continuous not in RESAMPLING_METHODS:
            raise ConfigError(
                "mapping.default_resampling_continuous doit valoir "
                f"{', '.join(RESAMPLING_METHODS)}."
            )
        if self.mapping.default_resampling_categorical not in RESAMPLING_CATEGORICAL:
            raise ConfigError(
                "mapping.default_resampling_categorical doit valoir "
                f"{', '.join(RESAMPLING_CATEGORICAL)} : une methode qui interpole "
                "fabrique des classes qui n'existent pas."
            )

        # Les figures : un plafond absurde doit se voir au demarrage, pas apres
        # qu'un navigateur a tente de peindre une image de deux gigapixels.
        if self.graphics.max_points_par_serie < 2:
            raise ConfigError(
                "graphics.max_points_par_serie doit valoir au moins 2 : en dessous, "
                "aucune courbe ne se trace."
            )
        for champ in ("max_series", "max_noeuds", "max_aretes", "max_evenements"):
            if getattr(self.graphics, champ) < 1:
                raise ConfigError(f"graphics.{champ} doit etre positif.")
        if self.graphics.largeur_px < 100 or self.graphics.hauteur_px < 100:
            raise ConfigError(
                "graphics.largeur_px et graphics.hauteur_px doivent valoir au moins 100 : "
                "en dessous, aucune etiquette n'est lisible."
            )
        if not 1 <= self.graphics.echelle <= 4:
            raise ConfigError(
                "graphics.echelle doit etre comprise entre 1 et 4. Au-dela, le poids de "
                "l'image croit comme le carre sans que rien ne devienne plus lisible."
            )
        if self.graphics.max_pixels < 10_000:
            raise ConfigError("graphics.max_pixels doit valoir au moins 10000.")

        # La fabrication de PDF : un reglage absurde doit se voir au demarrage,
        # pas apres qu'un document a ete ecrit avec des cadres impossibles.
        for champ in ("max_pages", "max_champs", "max_signets"):
            if getattr(self.pdfdoc, champ) < 1:
                raise ConfigError(f"pdfdoc.{champ} doit etre positif.")
        if not 1 <= self.pdfdoc.max_profondeur_signets <= 12:
            raise ConfigError(
                "pdfdoc.max_profondeur_signets doit etre comprise entre 1 et 12. "
                "Au-dela, un plan ne se lit plus, il se devine."
            )
        if self.pdfdoc.contraste_texte < 1 or self.pdfdoc.contraste_grand_texte < 1:
            raise ConfigError(
                "Un rapport de contraste vaut au moins 1:1 -- c'est le rapport d'une "
                "couleur avec elle-meme. Une valeur inferieure n'a pas de sens."
            )
        if self.pdfdoc.grand_texte_pt <= 0:
            raise ConfigError("pdfdoc.grand_texte_pt doit etre strictement positif.")
        if (
            self.graphics.largeur_px
            * self.graphics.hauteur_px
            * self.graphics.echelle**2
            > self.graphics.max_pixels
        ):
            raise ConfigError(
                "Les dimensions par defaut de graphics depassent deja graphics.max_pixels : "
                "tout rendu echouerait. Baisse largeur_px, hauteur_px ou echelle."
            )
        if self.graphics.render_timeout_seconds < 1:
            raise ConfigError("graphics.render_timeout_seconds doit etre positif.")
        if self.graphics.plotly_js not in {"inline", "cdn"}:
            raise ConfigError("graphics.plotly_js doit valoir 'inline' ou 'cdn'.")
        if self.graphics.theme not in FIGURE_THEMES:
            raise ConfigError(f"graphics.theme doit valoir {', '.join(FIGURE_THEMES)}.")

        # La transcription : un service distant, une facturation a la page, et un
        # secret. Trois raisons de refuser une valeur absurde au demarrage plutot
        # qu'au milieu d'un envoi.
        if not self.pdf.api_base.strip().lower().startswith("https://"):
            raise ConfigError(
                "pdf.api_base doit commencer par 'https://' : un document de "
                "l'utilisateur ne part pas en clair sur le reseau."
            )
        if not self.pdf.model.strip():
            raise ConfigError("pdf.model ne peut pas etre vide.")
        if self.pdf.timeout_seconds < 1:
            raise ConfigError("pdf.timeout_seconds doit etre positif.")
        if self.pdf.max_source_bytes < 1024:
            raise ConfigError("pdf.max_source_bytes doit valoir au moins 1024.")
        if self.pdf.max_response_bytes < 1024:
            raise ConfigError("pdf.max_response_bytes doit valoir au moins 1024.")
        if self.pdf.confidence_scores_granularity is not None and (
            self.pdf.confidence_scores_granularity not in CONFIDENCE_GRANULARITIES
        ):
            raise ConfigError(
                "pdf.confidence_scores_granularity doit valoir "
                f"{', '.join(CONFIDENCE_GRANULARITIES)}, ou null pour renoncer aux "
                "scores de confiance -- et donc a toute mesure de la fiabilite de la "
                "transcription."
            )

        # Les signalements : une destination absurde doit se voir au demarrage,
        # pas au moment ou quelqu'un valide une publication.
        if not self.issues.gitlab_base.strip().lower().startswith("https://"):
            raise ConfigError(
                "issues.gitlab_base doit commencer par 'https://' : le jeton d'acces "
                "voyage dans un en-tete de la requete, et un en-tete en clair sur le "
                "reseau est un jeton perdu."
            )
        if not self.issues.project.strip():
            raise ConfigError(
                "issues.project ne peut pas etre vide : sans projet, aucun signalement "
                "n'a de destination. Ecris-le comme dans l'URL du depot "
                "('groupe/projet'), ou donne son identifiant numerique."
            )
        if self.issues.timeout_seconds < 1:
            raise ConfigError("issues.timeout_seconds doit etre positif.")
        if not 20 <= self.issues.max_title_chars <= 255:
            raise ConfigError("issues.max_title_chars doit etre compris entre 20 et 255.")
        if self.issues.max_body_chars < 500:
            raise ConfigError(
                "issues.max_body_chars doit valoir au moins 500 : en dessous, aucun "
                "signalement complet ne passe et la famille ne sert plus a rien."
            )
        if not 0.0 <= self.issues.duplicate_similarity <= 1.0:
            raise ConfigError(
                "issues.duplicate_similarity doit etre compris entre 0 et 1. A 0, toute "
                "publication serait refusee comme doublon ; a 1, aucune ne le serait."
            )
        if self.issues.search_limit < 1:
            raise ConfigError("issues.search_limit doit etre positif.")
        if self.issues.audit_tail_entries < 0:
            raise ConfigError("issues.audit_tail_entries ne peut pas etre negatif.")

        # Le dossier des recettes vit dans le dossier autorise : un chemin
        # absolu ou qui remonte ne le suivrait pas, ou en sortirait.
        dossier = self.recettes.dossier.strip() if isinstance(self.recettes.dossier, str) else ""
        if (
            not dossier
            or dossier.startswith(("~", "/", "\\"))
            or Path(dossier).is_absolute()
            or Path(dossier).drive
            or ".." in Path(dossier).parts
        ):
            raise ConfigError(
                "recettes.dossier doit etre un chemin relatif au dossier autorise, sans "
                f"'..' ni lecteur (recu : {self.recettes.dossier!r})."
            )

        if self.workspace_root:
            root = Path(os.path.realpath(os.path.expanduser(self.workspace_root)))
            cfg_file = source or config_path()
            cfg_real = Path(os.path.realpath(cfg_file))
            if _is_within(cfg_real, root):
                raise ConfigError(
                    f"Le fichier de configuration ({cfg_real}) se trouve dans le dossier "
                    f"autorise ({root}). Une commande executee par l'agent pourrait alors "
                    "reecrire ses propres autorisations. Deplace la configuration ailleurs "
                    "(variable AIW_CONFIG) ou choisis un autre dossier de travail."
                )

    # --------------------------------------------------------------------- helpers

    def audit_path(self) -> Path:
        return Path(self.audit.path).expanduser() if self.audit.path else aiw_home() / "audit.jsonl"

    def set_workspace(self, root: Path) -> None:
        self.workspace_root = str(root)
        self.workspace_selected_at = datetime.now(timezone.utc).isoformat(timespec="seconds")

    def summary(self) -> dict[str, Any]:
        """Vue lisible renvoyee a l'agent par `workspace_status`."""
        return {
            "workspace_root": self.workspace_root,
            "workspace_selected_at": self.workspace_selected_at,
            "config_file": str(config_path()),
            "approval": {
                "backend": self.approval.backend,
                "timeout_seconds": self.approval.timeout_seconds,
                "session_scope_allowed": self.approval.allow_session_scope,
            },
            "browser": {
                "enabled": self.browser.enabled,
                "headless": self.browser.headless,
                "approval_required_for_reads": self.browser.require_approval_for_reads,
                "allowed_domains": self.browser.allowed_domains or ["(tous, sous validation)"],
                "blocked_domains": self.browser.blocked_domains,
            },
            "web": {
                "enabled": self.web.enabled,
                "approval_required": self.web.require_approval,
                "allowed_domains": self.web.allowed_domains or ["(tous, sous validation)"],
                "blocked_domains": self.web.blocked_domains,
                "allow_private_hosts": self.web.allow_private_hosts,
                "allow_link_local": self.web.allow_link_local,
                "max_response_bytes": self.web.max_response_bytes,
                "max_text_chars": self.web.max_text_chars,
                "timeout_seconds": self.web.timeout_seconds,
            },
            "excel": {
                "enabled": self.excel.enabled,
                "approval_required_for_writes": self.excel.require_approval_for_writes,
                "backup_before_write": self.excel.backup_before_write,
            },
            "word": {
                "enabled": self.word.enabled,
                "approval_required_for_writes": self.word.require_approval_for_writes,
                "backup_before_write": self.word.backup_before_write,
            },
            "powerpoint": {
                "enabled": self.powerpoint.enabled,
                "approval_required_for_writes": self.powerpoint.require_approval_for_writes,
                "backup_before_write": self.powerpoint.backup_before_write,
            },
            "commands": {
                "enabled": self.commands.enabled,
                "approval_required": self.commands.require_approval,
                "allowed": sorted(self.commands.allowed),
                "timeout_seconds": self.commands.timeout_seconds,
            },
            "analysis": {
                "enabled": self.analysis.enabled,
                "approval_required_for_writes": True,
                "max_rows": self.analysis.max_rows,
                "max_terms": self.analysis.max_terms,
                "max_clusters": self.analysis.max_clusters,
                "random_seed": self.analysis.random_seed,
                "scratch_root": str(analysis_scratch_root()),
            },
            "mapping": {
                "enabled": self.mapping.enabled,
                "approval_required_for_writes": True,
                "default_crs": self.mapping.default_crs,
                "max_features": self.mapping.max_features,
                "max_raster_pixels": self.mapping.max_raster_pixels,
                "max_raster_bytes": self.mapping.max_raster_bytes,
                "scratch_root": str(mapping_scratch_root()),
            },
            "graphics": {
                "enabled": self.graphics.enabled,
                "approval_required_for_writes": True,
                "max_points_par_serie": self.graphics.max_points_par_serie,
                "max_pixels": self.graphics.max_pixels,
                "theme": self.graphics.theme,
                "plotly_js": self.graphics.plotly_js,
                "scratch_root": str(graphics_scratch_root()),
            },
            "pdf": {
                "enabled": self.pdf.enabled,
                "approval_required_for_transcription": (
                    self.pdf.require_approval_for_transcription
                ),
                "approval_required_for_writes": self.pdf.require_approval_for_writes,
                "api_base": self.pdf.api_base,
                "model": self.pdf.model,
                "confidence_scores_granularity": self.pdf.confidence_scores_granularity,
                "max_source_bytes": self.pdf.max_source_bytes,
                "scratch_root": str(pdf_scratch_root()),
                # La clef elle-meme n'apparait nulle part : `pdf_status` dit
                # seulement si elle est presente et d'ou elle vient.
            },
            "issues": {
                "enabled": self.issues.enabled,
                "approval_required_for_publish": self.issues.require_approval_for_publish,
                "approval_required_for_search": self.issues.require_approval_for_search,
                "gitlab_base": self.issues.gitlab_base,
                "project": self.issues.project,
                "confidential_by_default": self.issues.confidential_by_default,
                "max_body_chars": self.issues.max_body_chars,
                "duplicate_similarity": self.issues.duplicate_similarity,
                # Le jeton non plus n'apparait nulle part : `issue_status` dit
                # seulement s'il est present, d'ou il vient et combien il compte
                # de caracteres.
            },
            "recettes": {
                "enregistrer": self.recettes.enregistrer,
                "dossier": self.recettes.dossier,
            },
        }


def _is_within(candidate: Path, root: Path) -> bool:
    """Vrai si `candidate` est `root` ou un descendant, insensible a la casse sous Windows."""
    c = os.path.normcase(str(candidate))
    r = os.path.normcase(str(root))
    return c == r or c.startswith(r.rstrip(os.sep) + os.sep)
