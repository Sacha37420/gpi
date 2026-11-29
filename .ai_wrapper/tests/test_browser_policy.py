"""Politique d'URL du controleur navigateur.

`check_url` est pur : il ne demarre aucun navigateur. Ces tests couvrent donc la
partie la plus exposee du controleur sans dependre de Playwright.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from aiw.config import BrowserConfig
from aiw.controllers.browser import BrowserController, _domain_matches, _download_filename
from aiw.errors import BrowserError, PathOutsideWorkspace
from aiw.security import WorkspaceGuard


@pytest.fixture
def browser(guard: WorkspaceGuard) -> BrowserController:
    return BrowserController(BrowserConfig(), guard)


class _FakeDownload:
    """Imite l'objet `Download` de Playwright sans lancer de navigateur."""

    def __init__(self, filename: str) -> None:
        self.suggested_filename = filename
        self.saved_to: str | None = None

    async def save_as(self, path: str) -> None:
        self.saved_to = path


class _FakeDialog:
    """Imite `Dialog` de Playwright sans lancer de navigateur."""

    def __init__(self, type_: str, message: str, default_value: str = "") -> None:
        self.type = type_
        self.message = message
        self.default_value = default_value
        self.accepted_with: str | None = None
        self.dismissed = False

    async def accept(self, prompt_text: str = "") -> None:
        self.accepted_with = prompt_text

    async def dismiss(self) -> None:
        self.dismissed = True


class _FakeAPIResponse:
    """Imite `APIResponse` de Playwright (retour de `context.request.get`)."""

    def __init__(
        self,
        *,
        ok: bool = True,
        status: int = 200,
        headers: dict[str, str] | None = None,
        content: bytes = b"contenu",
    ) -> None:
        self.ok = ok
        self.status = status
        self.headers = headers or {}
        self._content = content

    async def body(self) -> bytes:
        return self._content


class _FakeRequestContext:
    def __init__(self, response: _FakeAPIResponse) -> None:
        self._response = response
        self.requested_url: str | None = None

    async def get(self, url: str) -> _FakeAPIResponse:
        self.requested_url = url
        return self._response


class _FakeBrowserContext:
    """Le seul membre de `BrowserContext` dont `download()` a besoin."""

    def __init__(self, response: _FakeAPIResponse) -> None:
        self.request = _FakeRequestContext(response)


def test_schema_ajoute_quand_il_manque(browser: BrowserController) -> None:
    assert browser.check_url("exemple.fr/page") == "https://exemple.fr/page"


def test_hote_avec_port_n_est_pas_un_schema(browser: BrowserController) -> None:
    """`localhost:8080` doit rester un hote, pas etre lu comme le schema `localhost:`."""
    assert browser.check_url("localhost:8080/api") == "https://localhost:8080/api"


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "data:text/html,<script>alert(1)</script>",
        "mailto:cible@exemple.fr",
        "vbscript:msgbox(1)",
        "chrome://settings",
        "ftp://exemple.fr/fichier",
    ],
)
def test_schemas_refuses(browser: BrowserController, url: str) -> None:
    with pytest.raises(BrowserError, match="[Ss]chema"):
        browser.check_url(url)


def test_about_blank_seul_autorise(browser: BrowserController) -> None:
    assert browser.check_url("about:blank") == "about:blank"
    with pytest.raises(BrowserError):
        browser.check_url("about:config")


def test_fichier_local_dans_le_dossier_autorise(
    browser: BrowserController, workspace: Path
) -> None:
    resultat = browser.check_url((workspace / "notes.txt").as_uri())
    assert resultat.startswith("file:///")


def test_fichier_local_hors_dossier_refuse(browser: BrowserController, outside: Path) -> None:
    with pytest.raises(PathOutsideWorkspace):
        browser.check_url((outside / "secret.txt").as_uri())


def test_fichier_local_remontee_encodee_refusee(
    browser: BrowserController, workspace: Path, outside: Path
) -> None:
    """Le chemin d'une URL `file:` est decode (`%2e%2e` -> `..`) avant d'etre
    confine : la remontee encodee doit etre refusee comme la remontee en clair."""
    # Remonter jusqu'a la racine du lecteur, puis redescendre vers `ailleurs`
    # SANS repeter la lettre de lecteur : `str(outside)` en tete du suffixe
    # donnait sous Windows une URL a deux `C:`, rejetee par `url2pathname`
    # avant meme que le confinement ne soit teste.
    redescente = "/".join((outside / "secret.txt").parts[1:])
    remontee = "/%2e%2e" * len(workspace.parts) + "/" + redescente
    with pytest.raises(PathOutsideWorkspace):
        browser.check_url(workspace.as_uri() + remontee)


@pytest.mark.skipif(sys.platform != "win32", reason="seul url2pathname de Windows leve sur deux lecteurs")
def test_url_de_fichier_mal_formee_refusee_proprement(browser: BrowserController) -> None:
    """Deux lettres de lecteur dans le chemin : refus lisible, jamais une exception brute."""
    with pytest.raises(BrowserError):
        browser.check_url("file:///C:/a/%2e%2e/C:/b/secret.txt")


def test_url_vide(browser: BrowserController) -> None:
    with pytest.raises(BrowserError, match="vide"):
        browser.check_url("   ")


def test_liste_noire(guard: WorkspaceGuard) -> None:
    controller = BrowserController(BrowserConfig(blocked_domains=["reseaux-sociaux.fr"]), guard)
    with pytest.raises(BrowserError, match="liste noire"):
        controller.check_url("https://www.reseaux-sociaux.fr/profil")
    assert controller.check_url("https://exemple.fr")


def test_liste_blanche(guard: WorkspaceGuard) -> None:
    controller = BrowserController(BrowserConfig(allowed_domains=["intranet.local"]), guard)
    assert controller.check_url("https://appli.intranet.local/x")
    with pytest.raises(BrowserError, match="liste blanche"):
        controller.check_url("https://exemple.fr")


@pytest.mark.parametrize(
    ("hote", "motifs", "attendu"),
    [
        ("exemple.fr", ["exemple.fr"], True),
        ("www.exemple.fr", ["exemple.fr"], True),
        ("exemple.fr.attaquant.fr", ["exemple.fr"], False),
        ("pasexemple.fr", ["exemple.fr"], False),
        ("a.b.exemple.fr", ["*.exemple.fr"], True),
        ("exemple.fr", [], False),
    ],
)
def test_correspondance_de_domaine(hote: str, motifs: list[str], attendu: bool) -> None:
    """Un sous-domaine correspond ; un domaine qui *contient* le motif, non."""
    assert _domain_matches(hote, motifs) is attendu


def test_navigateur_non_demarre(browser: BrowserController) -> None:
    assert browser.started is False


async def test_telechargement_garde_une_reference_de_tache(
    browser: BrowserController, workspace: Path
) -> None:
    """`_on_download` doit garder une reference forte a sa tache de sauvegarde :

    `asyncio.ensure_future` seul ne le fait pas, et la tache serait alors
    eligible au garbage-collector avant d'avoir fini d'ecrire le fichier.
    """
    download = _FakeDownload("rapport.pdf")
    browser._on_download(download)
    assert len(browser._background_tasks) == 1

    await asyncio.gather(*browser._background_tasks)

    assert download.saved_to is not None
    assert Path(download.saved_to).name == "rapport.pdf"
    assert browser._background_tasks == set()


# --------------------------------------------------------------------- browser_download


def test_nom_de_fichier_depuis_content_disposition() -> None:
    headers = {"content-disposition": 'attachment; filename="carte-icu.pdf"'}
    assert _download_filename("https://exemple.fr/download?id=42", headers) == "carte-icu.pdf"


def test_nom_de_fichier_repli_sur_l_url_sans_en_tete() -> None:
    assert _download_filename("https://exemple.fr/dossiers/rapport.pdf", {}) == "rapport.pdf"


def test_nom_de_fichier_neutralise_un_chemin_dans_l_en_tete() -> None:
    """Un Content-Disposition hostile ne doit pas pouvoir viser un dossier parent."""
    headers = {"content-disposition": 'attachment; filename="../../evil.pdf"'}
    assert _download_filename("https://exemple.fr/x", headers) == "evil.pdf"


def test_nom_de_fichier_repli_genere_si_rien_n_est_exploitable() -> None:
    assert _download_filename("https://exemple.fr/", {}).startswith("telechargement-")


async def test_telechargement_ecrit_dans_le_dossier_autorise(browser: BrowserController) -> None:
    browser._page = object()  # court-circuite ensure_started() : pas de vrai navigateur
    contenu = b"%PDF-1.4 faux contenu"
    browser._context = _FakeBrowserContext(_FakeAPIResponse(content=contenu))

    result = await browser.download("https://exemple.fr/dossiers/rapport.pdf")

    assert result["path"] == ".aiw-downloads/rapport.pdf"
    assert result["size_bytes"] == len(contenu)
    assert browser._downloads == [".aiw-downloads/rapport.pdf"]
    saved = browser.guard.internal_dir(".aiw-downloads") / "rapport.pdf"
    assert saved.read_bytes() == contenu


async def test_telechargement_refuse_si_statut_erreur(browser: BrowserController) -> None:
    browser._page = object()
    browser._context = _FakeBrowserContext(_FakeAPIResponse(ok=False, status=404))
    with pytest.raises(BrowserError, match="404"):
        await browser.download("https://exemple.fr/absent.pdf")


async def test_telechargement_refuse_si_trop_volumineux(guard: WorkspaceGuard) -> None:
    controller = BrowserController(BrowserConfig(max_download_bytes=4), guard)
    controller._page = object()
    controller._context = _FakeBrowserContext(_FakeAPIResponse(content=b"beaucoup trop long"))
    with pytest.raises(BrowserError, match="volumineux"):
        await controller.download("https://exemple.fr/gros.pdf")


async def test_telechargement_respecte_la_liste_noire(guard: WorkspaceGuard) -> None:
    controller = BrowserController(BrowserConfig(blocked_domains=["interdit.fr"]), guard)
    controller._page = object()
    controller._context = _FakeBrowserContext(_FakeAPIResponse())
    with pytest.raises(BrowserError, match="liste noire"):
        await controller.download("https://interdit.fr/x.pdf")


# --------------------------------------------------------------------- dialogues natifs


async def test_dialogue_rejete_par_defaut_sans_reglage(browser: BrowserController) -> None:
    """Sans `browser_handle_dialog` prealable, un dialogue est rejete -- jamais laisse en attente."""
    dialog = _FakeDialog("confirm", "Voulez-vous continuer ?")
    browser._on_dialog(dialog)
    await asyncio.gather(*browser._background_tasks)

    assert dialog.dismissed is True
    assert dialog.accepted_with is None
    assert browser._last_dialog is not None
    assert browser._last_dialog["reponse"] == "rejeter"
    assert browser._last_dialog["type"] == "confirm"
    assert "aucun reglage" in browser._last_dialog["origine"]


async def test_dialogue_accepte_selon_le_reglage_pose(browser: BrowserController) -> None:
    browser.set_dialog_policy("accept", "mon texte")
    dialog = _FakeDialog("prompt", "Entrez une valeur")
    browser._on_dialog(dialog)
    await asyncio.gather(*browser._background_tasks)

    assert dialog.accepted_with == "mon texte"
    assert browser._last_dialog is not None
    assert browser._last_dialog["reponse"] == "accepter"
    assert browser._last_dialog["texte_soumis"] == "mon texte"
    assert "reglage explicite" in browser._last_dialog["origine"]


async def test_le_reglage_de_dialogue_ne_sert_qu_une_fois(browser: BrowserController) -> None:
    browser.set_dialog_policy("accept")
    browser._on_dialog(_FakeDialog("alert", "premier"))
    await asyncio.gather(*browser._background_tasks)
    assert browser._dialog_policy is None

    deuxieme = _FakeDialog("alert", "second")
    browser._on_dialog(deuxieme)
    await asyncio.gather(*browser._background_tasks)
    assert deuxieme.dismissed is True  # retombe sur le rejet par defaut, le reglage etait consomme


def test_set_dialog_policy_refuse_une_action_invalide(browser: BrowserController) -> None:
    with pytest.raises(BrowserError, match="accept"):
        browser.set_dialog_policy("peut-etre")


def test_attach_dialog_joint_puis_efface(browser: BrowserController) -> None:
    browser._last_dialog = {"type": "alert", "message": "x"}
    result = browser._attach_dialog({"ok": True})

    assert result["dialogue"] == {"type": "alert", "message": "x"}
    assert browser._last_dialog is None
    assert "dialogue" not in browser._attach_dialog({"ok": True})


# --------------------------------------------------------------------- frames (pages en FRAMESET)


class _FakeLocator:
    def __init__(self, selector: str) -> None:
        self.selector = selector

    @property
    def first(self) -> _FakeLocator:
        return self

    async def inner_text(self) -> str:
        return f"texte:{self.selector}"

    async def evaluate(self, script: str) -> str:
        return f"<span>{self.selector}</span>"


class _FakeFrame:
    """Imite `Frame`/`Page` de Playwright sans lancer de navigateur."""

    def __init__(
        self,
        name: str | None = None,
        url: str = "https://exemple.fr/",
        evaluate_return: object = None,
        content_return: str = "<html></html>",
    ) -> None:
        self.name = name
        self.url = url
        self.evaluate_return = evaluate_return
        self.content_return = content_return

    async def evaluate(self, script: str, arg: object = None) -> object:
        return self.evaluate_return

    async def content(self) -> str:
        return self.content_return

    def locator(self, selector: str) -> _FakeLocator:
        return _FakeLocator(selector)


class _FakePage(_FakeFrame):
    def __init__(self, frames: list[_FakeFrame] | None = None, title: str = "Titre") -> None:
        super().__init__(url="https://exemple.fr/principale")
        self.frames = frames or [self]
        self.main_frame = self.frames[0]
        self._title_value = title

    async def title(self) -> str:
        return self._title_value


async def test_list_frames_sur_page_sans_frameset(browser: BrowserController) -> None:
    """Une page normale n'a que le frame principal -- rien a cibler."""
    browser._page = _FakePage()

    result = await browser.list_frames()

    assert result["frame_count"] == 1
    assert result["frames"][0]["is_main"] is True


async def test_list_frames_reperage_frameset(browser: BrowserController) -> None:
    menu = _FakeFrame(name="menu", url="https://exemple.fr/menu.jsp")
    contenu = _FakeFrame(name="rubrique", url="https://exemple.fr/catalogue.jsp")
    page = _FakePage(frames=[_FakeFrame(url="https://exemple.fr/principale"), menu, contenu])
    browser._page = page

    result = await browser.list_frames()

    assert result["frame_count"] == 3
    noms = [f["name"] for f in result["frames"]]
    assert noms == [None, "menu", "rubrique"]


def test_resolve_frame_par_nom_exact(browser: BrowserController) -> None:
    menu = _FakeFrame(name="menu", url="https://exemple.fr/menu.jsp")
    browser._page = _FakePage(frames=[_FakeFrame(), menu])

    assert browser._resolve_frame("menu") is menu


def test_resolve_frame_par_fragment_d_url_unique(browser: BrowserController) -> None:
    contenu = _FakeFrame(name=None, url="https://exemple.fr/catalogueProduitWebIHM/index.jsp")
    browser._page = _FakePage(frames=[_FakeFrame(), contenu])

    assert browser._resolve_frame("catalogueProduit") is contenu


def test_resolve_frame_introuvable_liste_les_disponibles(browser: BrowserController) -> None:
    browser._page = _FakePage(frames=[_FakeFrame(name="menu", url="https://exemple.fr/menu.jsp")])

    with pytest.raises(BrowserError, match="menu"):
        browser._resolve_frame("absent")


def test_resolve_frame_ambigu_refuse(browser: BrowserController) -> None:
    a = _FakeFrame(url="https://exemple.fr/a/reporting.jsp")
    b = _FakeFrame(url="https://exemple.fr/b/reporting.jsp")
    browser._page = _FakePage(frames=[_FakeFrame(), a, b])

    with pytest.raises(BrowserError, match="Plusieurs frames"):
        browser._resolve_frame("reporting")


async def test_snapshot_sur_un_frame_cible_pose_le_frame_actif(browser: BrowserController) -> None:
    donnees = {"url": "ignoree", "title": "t", "elements": [{"ref": "e1"}], "truncated": False}
    contenu = _FakeFrame(name="rubrique", url="https://exemple.fr/catalogue.jsp", evaluate_return=donnees)
    browser._page = _FakePage(frames=[_FakeFrame(), contenu])

    result = await browser.snapshot(frame="rubrique")

    assert result["element_count"] == 1
    assert result["url"] == "https://exemple.fr/catalogue.jsp"
    assert browser._active_frame is contenu


async def test_snapshot_sans_frame_reinitialise_le_frame_actif(browser: BrowserController) -> None:
    page = _FakePage()
    page.evaluate_return = {"elements": []}
    browser._page = page
    browser._active_frame = _FakeFrame(name="rubrique")

    await browser.snapshot()

    assert browser._active_frame is None


async def test_read_text_cible_le_frame_demande(browser: BrowserController) -> None:
    contenu = _FakeFrame(
        name="rubrique", url="https://exemple.fr/catalogue.jsp", evaluate_return="texte du frame"
    )
    browser._page = _FakePage(frames=[_FakeFrame(), contenu])

    result = await browser.read_text(frame="rubrique")

    assert result["text"] == "texte du frame"
    assert result["url"] == "https://exemple.fr/catalogue.jsp"


async def test_read_html_page_entiere(browser: BrowserController) -> None:
    browser._page = _FakePage()
    browser._page.content_return = "<FRAMESET>...</FRAMESET>"

    result = await browser.read_html()

    assert result["html"] == "<FRAMESET>...</FRAMESET>"
    assert result["truncated"] is False


async def test_read_html_tronque_a_la_limite_configuree(guard: WorkspaceGuard) -> None:
    controller = BrowserController(BrowserConfig(max_text_chars=10), guard)
    controller._page = _FakePage()
    controller._page.content_return = "0123456789ABCDEF"

    result = await controller.read_html()

    assert result["html"] == "0123456789"
    assert result["truncated"] is True
    assert result["total_chars"] == 16


async def test_read_html_avec_selecteur_renvoie_l_element(browser: BrowserController) -> None:
    browser._page = _FakePage()

    result = await browser.read_html(selector="#logo")

    assert result["html"] == "<span>#logo</span>"


def test_locator_cible_le_frame_actif_apres_snapshot_cible(browser: BrowserController) -> None:
    contenu = _FakeFrame(name="rubrique")
    browser._page = _FakePage(frames=[_FakeFrame(), contenu])
    browser._active_frame = contenu

    locator = browser._locator("e3")

    assert locator.selector == '[data-aiw-ref="e3"]'


# --------------------------------------------------------------------- fenetres (pop-up)


class _FakeWindow:
    """Imite une `Page` de Playwright qui peut s'ouvrir, se fermer et passer au premier plan."""

    def __init__(self, url: str, title: str = "") -> None:
        self.url = url
        self._title = title
        self.closed = False
        self.brought_to_front = False
        self.handlers: dict[str, object] = {}

    def is_closed(self) -> bool:
        return self.closed

    def on(self, event: str, handler: object) -> None:
        self.handlers[event] = handler

    async def title(self) -> str:
        if self.closed:
            raise RuntimeError("Target page, context or browser has been closed")
        return self._title

    async def wait_for_load_state(self, state: str, timeout: int = 0) -> None:
        return None

    async def bring_to_front(self) -> None:
        self.brought_to_front = True


def _avec_fenetre_principale(browser: BrowserController) -> _FakeWindow:
    principale = _FakeWindow("https://exemple.fr/panier", "Panier")
    browser._page = principale
    browser._track_page(principale)
    return principale


async def test_popup_ouverte_par_une_action_devient_la_fenetre_active(
    browser: BrowserController,
) -> None:
    _avec_fenetre_principale(browser)
    browser._active_frame = _FakeFrame(name="rubrique")
    popup = _FakeWindow("https://exemple.fr/confirmation", "Confirmation")

    browser._on_page(popup)
    result = await browser._finish({"clicked": "e5"})

    assert browser._page is popup
    assert popup.brought_to_front is True
    assert browser._active_frame is None  # les references de l'ancienne fenetre n'ont plus cours
    assert result["fenetre"]["url"] == "https://exemple.fr/confirmation"
    assert result["fenetre"]["title"] == "Confirmation"
    assert result["fenetre"]["fenetres_ouvertes"] == 2


async def test_fermeture_de_la_popup_ramene_sur_la_fenetre_precedente(
    browser: BrowserController,
) -> None:
    principale = _avec_fenetre_principale(browser)
    popup = _FakeWindow("https://exemple.fr/confirmation", "Confirmation")
    browser._on_page(popup)
    await browser._finish({})

    popup.closed = True
    browser._on_page_close(popup)
    result = await browser._finish({"clicked": "e1"})

    assert browser._page is principale
    assert result["fenetres_fermees"] == ["https://exemple.fr/confirmation"]
    assert result["fenetre_active"] == {"url": "https://exemple.fr/panier", "title": "Panier"}


async def test_une_action_sans_nouvelle_fenetre_ne_rapporte_rien(browser: BrowserController) -> None:
    _avec_fenetre_principale(browser)

    result = await browser._finish({"clicked": "e1"})

    assert "fenetre" not in result
    assert "fenetres_fermees" not in result


def test_la_premiere_page_n_est_pas_rapportee_comme_popup(browser: BrowserController) -> None:
    principale = _avec_fenetre_principale(browser)

    browser._on_page(principale)  # evenement "page" tardif pour la page deja suivie

    assert browser._window_events == []


async def test_state_liste_les_fenetres_ouvertes(browser: BrowserController) -> None:
    _avec_fenetre_principale(browser)
    browser._on_page(_FakeWindow("https://exemple.fr/confirmation", "Confirmation"))

    state = await browser.state()

    assert [f["url"] for f in state["fenetres"]] == [
        "https://exemple.fr/panier",
        "https://exemple.fr/confirmation",
    ]
    assert [f["active"] for f in state["fenetres"]] == [True, False]


async def test_state_signale_que_toutes_les_fenetres_sont_fermees(browser: BrowserController) -> None:
    """Une page morte ne doit plus faire echouer browser_state (TargetClosedError)."""
    principale = _avec_fenetre_principale(browser)
    principale.closed = True
    browser._on_page_close(principale)

    state = await browser.state()

    assert state["started"] is False
    assert "fermees" in state["note"]


def test_require_page_explique_quoi_faire_quand_tout_est_ferme(browser: BrowserController) -> None:
    principale = _avec_fenetre_principale(browser)
    principale.closed = True
    browser._on_page_close(principale)

    with pytest.raises(BrowserError, match="browser_navigate"):
        browser._require_page()


def test_page_active_fermee_sans_evenement_se_rabat_sur_une_autre(browser: BrowserController) -> None:
    """Meme si l'evenement "close" n'est pas encore arrive, une page fermee n'est plus visee."""
    principale = _avec_fenetre_principale(browser)
    popup = _FakeWindow("https://exemple.fr/confirmation")
    browser._on_page(popup)
    browser._page = popup
    popup.closed = True

    assert browser._require_page() is principale


async def test_switch_page_bascule_et_amene_au_premier_plan(browser: BrowserController) -> None:
    principale = _avec_fenetre_principale(browser)
    popup = _FakeWindow("https://exemple.fr/confirmation", "Confirmation")
    browser._on_page(popup)
    await browser._finish({})
    assert browser._page is popup

    result = await browser.switch_page(0)

    assert browser._page is principale
    assert principale.brought_to_front is True
    assert result["active"] == 0


async def test_switch_page_refuse_un_index_inconnu(browser: BrowserController) -> None:
    _avec_fenetre_principale(browser)

    with pytest.raises(BrowserError, match="inconnue"):
        await browser.switch_page(3)


async def test_ensure_started_ne_garde_pas_une_page_morte(browser: BrowserController) -> None:
    """Toutes les fenetres fermees : ensure_started repart de zero au lieu de garder la reference morte."""
    principale = _avec_fenetre_principale(browser)
    principale.closed = True
    browser._on_page_close(principale)
    fermetures: list[bool] = []

    async def close_espion() -> dict[str, bool]:
        fermetures.append(True)
        raise RuntimeError("arret du test avant le lancement d'un vrai navigateur")

    browser.close = close_espion  # type: ignore[method-assign]

    with pytest.raises(RuntimeError, match="arret du test"):
        await browser.ensure_started()
    assert fermetures == [True]


async def test_navigate_reinitialise_le_frame_actif(browser: BrowserController) -> None:
    """Les references posees dans un frame n'existent plus apres une navigation."""
    browser._page = _FakePage()
    browser._active_frame = _FakeFrame(name="rubrique")

    with pytest.raises(BrowserError):  # _FakePage n'a pas de vrai goto() ; seul l'effet de bord compte
        await browser.navigate("https://exemple.fr/")

    assert browser._active_frame is None
