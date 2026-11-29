"""Controleur de navigateur, base sur Playwright.

Modele d'interaction : l'agent ne fabrique pas de selecteurs CSS. Il demande un
*snapshot*, qui numerote les elements interactifs visibles (`e1`, `e2`, ...) en
posant un attribut `data-aiw-ref` dans le DOM, puis agit sur une reference. Un
selecteur invente par un modele est ainsi impossible, et la reference affichee
dans le dialogue de validation designe exactement l'element qui sera clique.

Les references sont invalidees a chaque navigation : il faut refaire un snapshot.

Plusieurs fenetres : une page peut en ouvrir d'autres (`window.open`, lien en
`target=_blank`). Le controleur les suit toutes ; celle qu'une action vient
d'ouvrir devient la fenetre active, et la fermeture de la fenetre active ramene
sur la plus recente des fenetres encore ouvertes.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import url2pathname

from ..config import BrowserConfig
from ..errors import BrowserError, FeatureDisabled
from ..security.paths import DOWNLOAD_DIRNAME, WorkspaceGuard

_REF_RE = re.compile(r"^e\d{1,5}$")
#: `https://exemple.fr` -- schema suivi d'une autorite.
_AUTHORITY_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")
#: `javascript:`, `data:`, `about:` -- schema opaque. Le deux-points ne doit pas
#: etre suivi d'un chiffre, sans quoi `localhost:8080` serait pris pour un schema.
_OPAQUE_SCHEME_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*):(?!\d)")

#: Recense les elements interactifs, leur donne une reference stable et renvoie
#: de quoi decrire la page a l'agent.
_SNAPSHOT_JS = r"""
(maxElements) => {
  const SEL = [
    'a[href]', 'button', 'input:not([type="hidden"])', 'select', 'textarea',
    'summary', '[contenteditable="true"]', '[onclick]',
    '[role="button"]', '[role="link"]', '[role="checkbox"]', '[role="radio"]',
    '[role="tab"]', '[role="menuitem"]', '[role="combobox"]', '[role="textbox"]',
    '[role="switch"]', '[role="option"]', '[tabindex]:not([tabindex="-1"])'
  ].join(',');

  document.querySelectorAll('[data-aiw-ref]').forEach(e => e.removeAttribute('data-aiw-ref'));

  const name = (el) => {
    const byId = (ids) => (ids || '').split(/\s+/)
      .map(id => (document.getElementById(id) || {}).innerText || '')
      .join(' ').trim();
    const candidates = [
      el.getAttribute('aria-label'),
      byId(el.getAttribute('aria-labelledby')),
      el.id ? byId(el.id) : '',
      el.labels && el.labels.length ? Array.from(el.labels).map(l => l.innerText).join(' ') : '',
      el.getAttribute('placeholder'),
      el.getAttribute('title'),
      el.getAttribute('alt'),
      el.tagName === 'INPUT' && (el.type === 'submit' || el.type === 'button') ? el.value : '',
      (el.innerText || '').trim()
    ];
    for (const c of candidates) {
      if (c && c.trim()) return c.trim().replace(/\s+/g, ' ').slice(0, 160);
    }
    return '';
  };

  const visible = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return false;
    const s = window.getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && parseFloat(s.opacity || '1') > 0.05;
  };

  const out = [];
  let n = 0;
  for (const el of document.querySelectorAll(SEL)) {
    if (out.length >= maxElements) break;
    if (!visible(el)) continue;
    const ref = 'e' + (++n);
    el.setAttribute('data-aiw-ref', ref);
    const r = el.getBoundingClientRect();
    const item = {
      ref,
      tag: el.tagName.toLowerCase(),
      role: el.getAttribute('role') || null,
      type: el.getAttribute('type') || null,
      name: name(el),
      disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true',
      inViewport: r.top < window.innerHeight && r.bottom > 0
    };
    if (el.tagName === 'A' && el.href) item.href = el.href.slice(0, 300);
    if ('value' in el && el.type !== 'password') {
      const v = String(el.value == null ? '' : el.value);
      if (v) item.value = v.slice(0, 120);
    }
    if (el.type === 'password') item.value = '(masque)';
    if (el.tagName === 'SELECT') {
      item.options = Array.from(el.options).slice(0, 40).map(o => o.value || o.text);
    }
    if (typeof el.checked === 'boolean') item.checked = el.checked;
    out.push(item);
  }
  return {
    url: location.href,
    title: document.title,
    elements: out,
    truncated: out.length >= maxElements
  };
}
"""


class BrowserController:
    """Enveloppe minimale et confinee autour de Playwright."""

    def __init__(self, cfg: BrowserConfig, guard: WorkspaceGuard) -> None:
        self.cfg = cfg
        self.guard = guard
        self._playwright: Any = None
        self._browser: Any = None
        self._context: Any = None
        self._page: Any = None
        self._downloads: list[str] = []
        #: Taches de sauvegarde de telechargement en cours. `ensure_future` ne
        #: garde pas de reference forte : sans cet ensemble, la tache serait
        #: eligible au garbage-collector avant sa fin (piege classique d'asyncio),
        #: ce qui romprait silencieusement la garantie "tout telechargement
        #: atterrit dans le dossier autorise".
        self._background_tasks: set[Any] = set()
        #: Reponse posee a l'avance pour le PROCHAIN dialogue natif (alert/
        #: confirm/prompt/beforeunload) ; consommee des qu'un dialogue survient.
        self._dialog_policy: dict[str, Any] | None = None
        #: Frame cible du dernier snapshot()/read_text() explicite. Les clics et
        #: saisies suivants s'y localisent -- une page a frames (vieille
        #: application en <FRAMESET>) n'a aucun element sur son document
        #: principal, tout vit dans les documents des frames. Remis a None des
        #: qu'on navigue : les references qu'il portait n'existent plus.
        self._active_frame: Any = None
        #: Dernier dialogue traite, attache au resultat de l'action qui l'a
        #: declenche puis efface -- voir `_attach_dialog`.
        self._last_dialog: dict[str, Any] | None = None
        #: Toutes les fenetres (pages) ouvertes du contexte, dans l'ordre
        #: d'ouverture. `_page` est l'une d'elles : la fenetre active.
        self._pages: list[Any] = []
        #: Fenetres ouvertes ou fermees depuis la derniere action, rapportees
        #: dans le resultat de l'action suivante -- voir `_report_windows`.
        self._window_events: list[tuple[str, Any, str]] = []

    # ------------------------------------------------------------------ cycle de vie

    @property
    def started(self) -> bool:
        return self._page is not None

    async def ensure_started(self) -> None:
        if not self.cfg.enabled:
            raise FeatureDisabled("Le controle du navigateur est desactive dans la configuration.")
        if self._page is not None:
            if self._current_page() is not None:
                return
            # Toutes les fenetres ont ete fermees (par l'utilisateur, ou par la
            # page elle-meme) : on repart d'un navigateur neuf plutot que de
            # garder une reference morte qui ferait echouer chaque outil.
            await self.close()
        try:
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise BrowserError(
                "Playwright n'est pas installe. Lance : pip install playwright "
                "&& python -m playwright install chromium"
            ) from exc

        self._playwright = await async_playwright().start()
        engine = getattr(self._playwright, self.cfg.engine)
        try:
            self._browser = await engine.launch(headless=self.cfg.headless)
        except Exception as exc:
            await self.close()
            raise BrowserError(
                f"Impossible de lancer {self.cfg.engine} : {exc}. "
                "Les navigateurs sont-ils installes (python -m playwright install) ?"
            ) from exc
        self._context = await self._browser.new_context(
            accept_downloads=True,
            viewport={"width": self.cfg.viewport_width, "height": self.cfg.viewport_height},
        )
        self._context.set_default_timeout(self.cfg.navigation_timeout_ms)
        self._context.on("download", self._on_download)
        self._context.on("dialog", self._on_dialog)
        self._page = await self._context.new_page()
        self._track_page(self._page)
        # Ecoute posee apres la creation de la premiere page : seules les
        # fenetres ouvertes ensuite -- par la page, ou par l'utilisateur -- sont
        # rapportees comme nouvelles.
        self._context.on("page", self._on_page)

    def _track_page(self, page: Any) -> None:
        if any(p is page for p in self._pages):
            return
        self._pages.append(page)
        page.on("close", self._on_page_close)

    def _on_page(self, page: Any) -> None:
        """Une fenetre vient de s'ouvrir (`window.open`, `target=_blank`...)."""
        if any(p is page for p in self._pages):
            return
        self._track_page(page)
        self._window_events.append(("ouverte", page, ""))

    def _on_page_close(self, page: Any) -> None:
        """Une fenetre s'est fermee : si c'etait l'active, on se rabat sur une autre."""
        self._pages = [p for p in self._pages if p is not page]
        self._window_events.append(("fermee", page, getattr(page, "url", "") or ""))
        if page is self._page and self._pages:
            self._page = self._pages[-1]
            self._active_frame = None

    def _on_download(self, download: Any) -> None:
        """Les telechargements atterrissent dans le dossier autorise, nulle part ailleurs."""
        target = self.guard.internal_dir(DOWNLOAD_DIRNAME) / Path(
            download.suggested_filename or "telechargement"
        ).name
        self._downloads.append(self.guard.display(target))
        # save_as est asynchrone ; on le programme sans bloquer le rappel, mais on
        # garde une reference le temps de la sauvegarde (voir _background_tasks).
        task = asyncio.ensure_future(download.save_as(str(target)))
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    def _on_dialog(self, dialog: Any) -> None:
        """Repond immediatement a un alert/confirm/prompt/beforeunload JavaScript.

        Playwright bloque la page tant qu'aucun `accept()`/`dismiss()` n'est
        appele, et l'agent n'a aucune fenetre pour repondre une fois le
        dialogue affiche : la reponse vient donc d'un reglage pose a l'avance
        par `browser_handle_dialog` (voir `set_dialog_policy`). Sans reglage,
        le dialogue est rejete par defaut -- jamais laisse en attente.
        """
        policy = self._dialog_policy
        self._dialog_policy = None  # ne sert qu'une fois
        if policy is not None:
            action = policy["action"]
            prompt_text = policy.get("prompt_text")
            origine = "reglage explicite pose par browser_handle_dialog."
        else:
            action = "dismiss"
            prompt_text = None
            origine = "rejet automatique : aucun reglage n'avait ete pose avec browser_handle_dialog."
        self._last_dialog = {
            "type": dialog.type,
            "message": dialog.message,
            "valeur_par_defaut": dialog.default_value or None,
            "reponse": "accepter" if action == "accept" else "rejeter",
            "texte_soumis": prompt_text if action == "accept" else None,
            "origine": origine,
        }
        coro = dialog.accept(prompt_text or "") if action == "accept" else dialog.dismiss()
        task = asyncio.ensure_future(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    def set_dialog_policy(self, action: str, prompt_text: str | None = None) -> None:
        """Pose la reponse au prochain dialogue natif. Valable une seule fois."""
        if action not in {"accept", "dismiss"}:
            raise BrowserError("`action` doit valoir 'accept' ou 'dismiss'.")
        self._dialog_policy = {"action": action, "prompt_text": prompt_text}

    def _attach_dialog(self, result: dict[str, Any]) -> dict[str, Any]:
        """Joint au resultat le dialogue traite pendant l'action, s'il y en a eu un."""
        if self._last_dialog is not None:
            result["dialogue"] = self._last_dialog
            self._last_dialog = None
        return result

    async def close(self) -> dict[str, Any]:
        for obj, method in (
            (self._context, "close"),
            (self._browser, "close"),
            (self._playwright, "stop"),
        ):
            if obj is None:
                continue
            with contextlib.suppress(Exception):  # une fermeture ne doit jamais lever
                await getattr(obj, method)()
        self._playwright = self._browser = self._context = self._page = None
        self._pages = []
        self._window_events = []
        self._active_frame = None
        return {"closed": True}

    # ------------------------------------------------------------------- politique URL

    def check_url(self, url: str, *, bypass_domain_policy: bool = False) -> str:
        """Normalise et verifie une URL avant navigation.

        `bypass_domain_policy` leve les listes blanche et noire de domaines, et
        uniquement elles : c'est ce que l'utilisateur delegue explicitement le
        temps d'une session de controle supervisee. La validation de schema et
        le confinement des `file://` au dossier autorise restent appliques --
        les lever ouvrirait la lecture de tout le disque, ce qui n'a rien a voir
        avec un choix de domaine.

        Le completement implicite en `https://` ne s'applique qu'a une chaine
        **sans schema**. Sans cette distinction, `javascript:alert(1)` deviendrait
        `https://javascript:alert(1)` et passerait le filtre de schemas.
        `localhost:8080/x` reste bien un hote suivi d'un port : un deux-points
        suivi de chiffres n'est pas un schema.
        """
        if not isinstance(url, str) or not url.strip():
            raise BrowserError("URL vide.")
        candidate = url.strip()

        if _AUTHORITY_SCHEME_RE.match(candidate):
            pass  # schema hierarchique explicite (http://, https://, file://)
        elif (opaque := _OPAQUE_SCHEME_RE.match(candidate)) is not None:
            found = opaque.group(1).lower()
            if found not in {"http", "https", "file", "about"}:
                raise BrowserError(
                    f"Schema d'URL refuse : {found!r}. Seuls http, https, about:blank et "
                    "les fichiers du dossier autorise sont acceptes."
                )
        else:
            candidate = "https://" + candidate

        parsed = urlparse(candidate)
        scheme = parsed.scheme.lower()

        if scheme == "about":
            if candidate not in {"about:blank"}:
                raise BrowserError("Seule l'URL interne about:blank est autorisee.")
            return candidate
        if scheme == "file":
            # Un fichier local n'est ouvrable que s'il est dans le dossier autorise.
            # `url2pathname`, pas `lstrip("/")` : retirer la barre rendait un chemin
            # POSIX absolu (`/tmp/x`) relatif a la racine (`<racine>/tmp/x`), donc
            # introuvable ; sous Windows, `/C:/x` devient bien `C:\x`.
            try:
                local = url2pathname(parsed.path)
            except OSError as exc:
                # Sous Windows, `url2pathname` leve sur un chemin a deux lettres de
                # lecteur (`/C:/a/%2e%2e/C:/b`) : refus propre plutot qu'une
                # exception brute qui ne dit pas quoi corriger.
                raise BrowserError(f"URL de fichier mal formee : {url!r} ({exc}).") from exc
            resolved = self.guard.resolve(local, must_exist=True)
            return resolved.as_uri()
        if scheme not in {"http", "https"}:
            raise BrowserError(
                f"Schema d'URL refuse : {scheme!r}. Seuls http, https et les fichiers "
                "du dossier autorise sont acceptes."
            )

        host = (parsed.hostname or "").lower()
        if not host:
            raise BrowserError(f"URL sans nom de domaine : {url!r}")
        if bypass_domain_policy:
            return candidate
        if _domain_matches(host, self.cfg.blocked_domains):
            raise BrowserError(f"Le domaine {host} figure dans la liste noire de la configuration.")
        if self.cfg.allowed_domains and not _domain_matches(host, self.cfg.allowed_domains):
            raise BrowserError(
                f"Le domaine {host} n'est pas dans la liste blanche "
                f"({', '.join(self.cfg.allowed_domains)})."
            )
        return candidate

    # ---------------------------------------------------------------------- lectures

    async def state(self) -> dict[str, Any]:
        if self._page is None:
            return {"started": False}
        page = self._current_page()
        if page is None:
            return {
                "started": False,
                "note": (
                    "Toutes les fenetres du navigateur pilote ont ete fermees. "
                    "browser_navigate en relancera un."
                ),
                "downloads": list(self._downloads),
            }
        return {
            "started": True,
            "url": page.url,
            "title": await _safe_title(page),
            "downloads": list(self._downloads),
            "fenetres": await self._describe_pages(),
        }

    async def _describe_pages(self) -> list[dict[str, Any]]:
        return [
            {"index": i, "url": p.url, "title": await _safe_title(p), "active": p is self._page}
            for i, p in enumerate(self._open_pages())
        ]

    async def switch_page(self, index: int) -> dict[str, Any]:
        """Fait d'une autre fenetre ouverte la fenetre active, et l'amene au premier plan."""
        self._require_page()
        pages = self._open_pages()
        if not isinstance(index, int) or not 0 <= index < len(pages):
            raise BrowserError(
                f"Fenetre {index!r} inconnue : {len(pages)} fenetre(s) ouverte(s), "
                f"index de 0 a {len(pages) - 1}. Voir `fenetres` dans browser_state."
            )
        self._page = pages[index]
        self._active_frame = None
        with contextlib.suppress(Exception):
            await self._page.bring_to_front()
        return {
            "active": index,
            "url": self._page.url,
            "title": await _safe_title(self._page),
            "fenetres": await self._describe_pages(),
        }

    async def list_frames(self) -> dict[str, Any]:
        """Enumere les frames de la page courante -- vide pour une page normale.

        Une page qui n'a que le frame principal reste transparente aux autres
        methodes : rien a cibler. Un `frame_count` > 1 signale une application
        a base de `<FRAMESET>`/`<iframe>`, ou `snapshot()`/`read_text()` sur le
        document principal ne verront jamais le contenu -- il faut alors passer
        `frame` (nom exact, ou fragment de son URL) aux methodes qui l'acceptent.
        """
        page = self._require_page()
        frames = page.frames
        return {
            "url": page.url,
            "frame_count": len(frames),
            "frames": [
                {
                    "index": i,
                    "name": fr.name or None,
                    "url": fr.url,
                    "is_main": fr == page.main_frame,
                }
                for i, fr in enumerate(frames)
            ],
        }

    def _resolve_frame(self, identifier: str) -> Any:
        """Trouve un frame par nom exact, sinon par fragment unique de son URL."""
        page = self._require_page()
        frames = page.frames
        for fr in frames:
            if fr.name == identifier:
                return fr
        matches = [fr for fr in frames if identifier in (fr.url or "")]
        if len(matches) == 1:
            return matches[0]
        available = ", ".join(f"{fr.name or '(sans nom)'}={fr.url}" for fr in frames) or "(aucun)"
        if len(matches) > 1:
            raise BrowserError(
                f"Plusieurs frames correspondent a {identifier!r}. Frames disponibles : {available}"
            )
        raise BrowserError(
            f"Aucun frame ne correspond a {identifier!r}. Frames disponibles : {available}"
        )

    async def snapshot(self, frame: str | None = None) -> dict[str, Any]:
        page = self._require_page()
        target = self._resolve_frame(frame) if frame else page
        try:
            data = await target.evaluate(_SNAPSHOT_JS, self.cfg.max_snapshot_elements)
        except Exception as exc:
            raise BrowserError(f"Analyse de la page impossible : {exc}") from exc
        data["element_count"] = len(data.get("elements", []))
        if frame:
            data["url"] = target.url
        self._active_frame = target if frame else None
        return data

    async def read_text(self, selector: str | None = None, frame: str | None = None) -> dict[str, Any]:
        page = self._require_page()
        target = self._resolve_frame(frame) if frame else page
        if selector is not None and not isinstance(selector, str):
            raise BrowserError("Le selecteur doit etre une chaine.")
        try:
            if selector:
                text = await target.locator(selector).first.inner_text()
            else:
                text = await target.evaluate("() => document.body ? document.body.innerText : ''")
        except Exception as exc:
            raise BrowserError(f"Lecture du texte impossible : {exc}") from exc
        text = text or ""
        truncated = len(text) > self.cfg.max_text_chars
        return {
            "url": target.url if frame else page.url,
            "title": await page.title(),
            "text": text[: self.cfg.max_text_chars],
            "truncated": truncated,
            "total_chars": len(text),
        }

    async def read_html(self, selector: str | None = None, frame: str | None = None) -> dict[str, Any]:
        """Renvoie le HTML serialise du DOM actuel (page, frame ou element).

        Ce n'est pas une vue source statique : Playwright serialise le DOM tel
        qu'il est au moment de l'appel, contenu injecte par JavaScript compris.
        A utiliser quand `snapshot()` ne detecte aucun element interactif alors
        que la page affiche visiblement quelque chose -- un widget qui n'utilise
        aucune des balises/roles reconnus, ou une page a frames pas encore
        ciblee avec `frame`.
        """
        page = self._require_page()
        target = self._resolve_frame(frame) if frame else page
        if selector is not None and not isinstance(selector, str):
            raise BrowserError("Le selecteur doit etre une chaine.")
        try:
            if selector:
                html = await target.locator(selector).first.evaluate("(el) => el.outerHTML")
            else:
                html = await target.content()
        except Exception as exc:
            raise BrowserError(f"Lecture du HTML impossible : {exc}") from exc
        html = html or ""
        truncated = len(html) > self.cfg.max_text_chars
        return {
            "url": target.url if frame else page.url,
            "title": await page.title(),
            "html": html[: self.cfg.max_text_chars],
            "truncated": truncated,
            "total_chars": len(html),
        }

    async def screenshot(self, path: str | None, full_page: bool = False) -> dict[str, Any]:
        page = self._require_page()
        if path:
            target = self.guard.resolve(path, allowed_suffixes=(".png",))
        else:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            target = self.guard.internal_dir(DOWNLOAD_DIRNAME) / f"capture-{stamp}.png"
        self.guard.ensure_parent(target)
        await page.screenshot(path=str(target), full_page=full_page)
        return {
            "path": self.guard.display(target),
            "size_bytes": target.stat().st_size,
            "url": page.url,
        }

    # ---------------------------------------------------------------------- actions

    async def navigate(self, url: str) -> dict[str, Any]:
        await self.ensure_started()
        page = self._require_page()
        checked = self.check_url(url)
        self._active_frame = None
        try:
            response = await page.goto(checked, wait_until="domcontentloaded")
        except Exception as exc:
            raise BrowserError(f"Navigation impossible vers {checked} : {exc}") from exc
        return await self._finish({
            "url": page.url,
            "title": await _safe_title(page),
            "http_status": response.status if response else None,
        })

    async def click(self, ref: str) -> dict[str, Any]:
        page = self._require_page()
        locator = self._locator(ref)
        try:
            await locator.click(timeout=self.cfg.navigation_timeout_ms)
        except Exception as exc:
            raise BrowserError(f"Clic impossible sur {ref} : {exc}") from exc
        await self._settle()
        return await self._finish({"clicked": ref, "url": page.url, "title": await _safe_title(page)})

    async def fill(self, ref: str, text: str, submit: bool = False) -> dict[str, Any]:
        page = self._require_page()
        locator = self._locator(ref)
        if not isinstance(text, str):
            raise BrowserError("Le texte a saisir doit etre une chaine.")
        try:
            await locator.fill(text, timeout=self.cfg.navigation_timeout_ms)
            if submit:
                await locator.press("Enter")
        except Exception as exc:
            raise BrowserError(f"Saisie impossible dans {ref} : {exc}") from exc
        await self._settle()
        return await self._finish({"filled": ref, "submitted": submit, "url": page.url})

    async def press_key(self, key: str, ref: str | None = None) -> dict[str, Any]:
        page = self._require_page()
        if not isinstance(key, str) or not key or len(key) > 40:
            raise BrowserError(f"Touche invalide : {key!r}")
        try:
            if ref:
                await self._locator(ref).press(key)
            else:
                await page.keyboard.press(key)
        except Exception as exc:
            raise BrowserError(f"Appui sur '{key}' impossible : {exc}") from exc
        await self._settle()
        return await self._finish({"pressed": key, "url": page.url})

    async def select_option(self, ref: str, values: list[str]) -> dict[str, Any]:
        locator = self._locator(ref)
        if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
            raise BrowserError("`values` doit etre une liste de chaines.")
        try:
            selected = await locator.select_option(values)
        except Exception as exc:
            raise BrowserError(f"Selection impossible dans {ref} : {exc}") from exc
        await self._settle()
        return await self._finish({"ref": ref, "selected": selected})

    async def scroll(self, direction: str = "down", amount: int = 1) -> dict[str, Any]:
        page = self._require_page()
        if direction not in {"up", "down", "top", "bottom"}:
            raise BrowserError("direction doit valoir up, down, top ou bottom.")
        amount = max(1, min(int(amount), 20))
        js = {
            "down": f"() => window.scrollBy(0, window.innerHeight * {amount} * 0.9)",
            "up": f"() => window.scrollBy(0, -window.innerHeight * {amount} * 0.9)",
            "top": "() => window.scrollTo(0, 0)",
            "bottom": "() => window.scrollTo(0, document.body.scrollHeight)",
        }[direction]
        await page.evaluate(js)
        return {"scrolled": direction}

    async def go_back(self) -> dict[str, Any]:
        page = self._require_page()
        self._active_frame = None
        await page.go_back(wait_until="domcontentloaded")
        return await self._finish({"url": page.url, "title": await _safe_title(page)})

    async def download(self, url: str) -> dict[str, Any]:
        """Recupere une URL telle quelle, sans passer par une visionneuse du navigateur.

        Certains contenus (les PDF notamment) sont interceptes par le navigateur,
        qui les affiche dans un onglet au lieu de declencher l'evenement
        `download` gere par `_on_download`. Cette methode contourne l'affichage :
        elle recupere les octets via le contexte de requetes de Playwright, sans
        dependre d'une page ouverte ni de son rendu.
        """
        await self.ensure_started()
        checked = self.check_url(url)
        try:
            response = await self._context.request.get(checked)
        except Exception as exc:
            raise BrowserError(f"Telechargement impossible depuis {checked} : {exc}") from exc
        if not response.ok:
            raise BrowserError(f"Le serveur a repondu {response.status} pour {checked}.")
        body = await response.body()
        if len(body) > self.cfg.max_download_bytes:
            raise BrowserError(
                f"Fichier trop volumineux ({len(body)} octets, limite "
                f"{self.cfg.max_download_bytes})."
            )
        target = self.guard.internal_dir(DOWNLOAD_DIRNAME) / _download_filename(checked, response.headers)
        target.write_bytes(body)
        self._downloads.append(self.guard.display(target))
        return {
            "path": self.guard.display(target),
            "size_bytes": len(body),
            "url": checked,
            "content_type": response.headers.get("content-type", ""),
        }

    # ---------------------------------------------------------------------- interne

    def _require_page(self) -> Any:
        if self._page is None:
            raise BrowserError(
                "Aucun navigateur ouvert. Utilise d'abord browser_navigate "
                "(qui demandera une validation)."
            )
        page = self._current_page()
        if page is None:
            raise BrowserError(
                "Toutes les fenetres du navigateur pilote ont ete fermees. "
                "browser_navigate en relancera un (et demandera une validation)."
            )
        return page

    def _open_pages(self) -> list[Any]:
        pages = [p for p in self._pages if not _is_closed(p)]
        if not pages and self._page is not None and not _is_closed(self._page):
            pages = [self._page]  # page posee sans passer par ensure_started (tests)
        return pages

    def _current_page(self) -> Any:
        """La fenetre active si elle est ouverte, sinon la plus recente encore ouverte.

        `None` quand plus aucune fenetre n'est ouverte.
        """
        if self._page is not None and not _is_closed(self._page):
            return self._page
        pages = self._open_pages()
        if not pages:
            return None
        self._page = pages[-1]
        self._active_frame = None
        return self._page

    async def _finish(self, result: dict[str, Any]) -> dict[str, Any]:
        """Joint au resultat d'une action le dialogue traite et les fenetres ouvertes ou fermees."""
        self._attach_dialog(result)
        return await self._report_windows(result)

    async def _report_windows(self, result: dict[str, Any]) -> dict[str, Any]:
        """Bascule sur la fenetre qu'une action vient d'ouvrir, et le dit.

        Sans cette bascule, une fenetre ouverte par `window.open` (un
        formulaire de confirmation, typiquement) resterait hors d'atteinte :
        tous les outils continueraient de viser l'ancienne page.
        """
        events, self._window_events = self._window_events, []
        if not events:
            return result
        opened = [p for kind, p, _ in events if kind == "ouverte" and not _is_closed(p)]
        closed = [url for kind, _, url in events if kind == "fermee"]
        if opened:
            new = opened[-1]
            with contextlib.suppress(Exception):  # une page lente reste utilisable
                await new.wait_for_load_state("domcontentloaded", timeout=5000)
            self._page = new
            self._active_frame = None
            with contextlib.suppress(Exception):
                await new.bring_to_front()
            result["fenetre"] = {
                "evenement": "nouvelle fenetre ouverte, elle est desormais la fenetre active",
                "url": new.url,
                "title": await _safe_title(new),
                "fenetres_ouvertes": len(self._open_pages()),
            }
        if closed:
            current = self._current_page()
            result["fenetres_fermees"] = closed
            result["fenetre_active"] = (
                {"url": current.url, "title": await _safe_title(current)}
                if current is not None
                else None
            )
        return result

    def _locator(self, ref: str) -> Any:
        """Localise par reference de snapshot, jamais par selecteur libre.

        Cherche dans le frame vise par le dernier `snapshot(frame=...)` s'il y
        en a un : c'est la que l'attribut `data-aiw-ref` a ete pose.
        """
        if not isinstance(ref, str) or not _REF_RE.match(ref):
            raise BrowserError(
                f"Reference d'element invalide : {ref!r}. Utilise une reference "
                "renvoyee par browser_snapshot (forme 'e12')."
            )
        root = self._active_frame or self._require_page()
        return root.locator(f'[data-aiw-ref="{ref}"]').first

    async def _settle(self) -> None:
        """Laisse la page se stabiliser sans jamais faire echouer l'action."""
        with contextlib.suppress(Exception):  # un timeout ici n'est pas une erreur
            await self._require_page().wait_for_load_state("domcontentloaded", timeout=5000)
        # Une fenetre ouverte par l'action (window.open apres un alert, par
        # exemple) peut arriver juste apres le clic : on lui laisse un instant
        # pour que `_report_windows` la voie dans le resultat de CETTE action.
        if not self._window_events:
            await asyncio.sleep(_POPUP_GRACE_SECONDS)


#: Delai laisse apres une action pour qu'une fenetre qu'elle ouvre soit vue.
_POPUP_GRACE_SECONDS = 0.5


def _is_closed(page: Any) -> bool:
    """`page.is_closed()` si l'objet le propose ; un objet qui ne le propose pas est ouvert."""
    is_closed = getattr(page, "is_closed", None)
    return bool(is_closed()) if callable(is_closed) else False


async def _safe_title(page: Any) -> str:
    """Titre de la page, ou chaine vide si elle s'est fermee entre-temps."""
    try:
        return await page.title()
    except Exception:
        return ""


_CONTENT_DISPOSITION_RE = re.compile(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)\"?", re.IGNORECASE)


def _download_filename(url: str, headers: dict[str, str]) -> str:
    """Deduit un nom de fichier surs a partir de l'en-tete ou de l'URL.

    `Path(...).name` isole le nom de fichier de tout chemin fabrique par le
    serveur (Content-Disposition) : meme un en-tete malveillant du type
    `filename="../../evil.pdf"` n'en tire que `evil.pdf`.
    """
    disposition = headers.get("content-disposition", "")
    match = _CONTENT_DISPOSITION_RE.search(disposition)
    candidate = match.group(1).strip() if match else ""
    if not candidate:
        candidate = Path(urlparse(url).path).name
    if not candidate:
        candidate = f"telechargement-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    return Path(candidate).name


def _domain_matches(host: str, patterns: list[str]) -> bool:
    """`example.com` couvre `example.com` et ses sous-domaines, pas `notexample.com`."""
    for raw in patterns:
        pattern = raw.strip().lower().lstrip("*.")
        if not pattern:
            continue
        if host == pattern or host.endswith("." + pattern):
            return True
    return False
