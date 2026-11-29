"""Recuperation directe d'une URL : politique, plafonds, portee de l'autorisation.

Ce que ces tests garantissent, et qui ne doit jamais regresser :

* **aucune requete ne part avant la validation** -- l'apercu ne joint rien, et un
  refus laisse le transport intact ;
* l'autorisation memorisable porte sur l'**hote**, et une redirection hors hote
  est refusee : sans ce couple, une autorisation muette pour un hote vaudrait
  pour n'importe quel autre ;
* les adresses de lien local sont refusees par defaut -- c'est par elles que
  passent les jetons d'identite des fournisseurs de cloud ;
* un contenu trop long n'est jamais rendu tronque en silence.
"""

from __future__ import annotations

import urllib.error
from pathlib import Path
from typing import Any

import pytest

from aiw.approval.gate import DenyAllGate
from aiw.approval.types import KIND_WEB
from aiw.config import Config, WebConfig
from aiw.controllers.web import WebController
from aiw.errors import ConfigError, FeatureDisabled, WebError
from aiw.runtime import Runtime
from aiw.security import WorkspaceGuard
from aiw.server import build_server
from aiw.web import client
from aiw.web.hosts import (
    classify,
    domain_matches,
    host_of,
    is_link_local,
    is_loopback,
    is_private_host,
)

# --------------------------------------------------------------------- outillage


def _response(
    url: str = "https://exemple.fr/page",
    *,
    body: bytes = b"bonjour",
    status: int = 200,
    content_type: str = "text/plain; charset=utf-8",
    charset: str = "utf-8",
    headers: dict[str, str] | None = None,
) -> client.Response:
    return client.Response(
        url=url,
        status=status,
        body=body,
        content_type=content_type,
        charset=charset,
        headers=headers or {},
        elapsed_ms=12,
    )


def _transport(reponse: client.Response, journal: list[str] | None = None) -> client.Transport:
    """Transport de test : aucune requete reelle, mais on sait s'il a ete appele."""

    def envoyer(url: str, headers: dict[str, str], limits: client.FetchLimits) -> client.Response:
        if journal is not None:
            journal.append(url)
        return reponse

    return envoyer


def _explose(url: str, headers: dict[str, str], limits: client.FetchLimits) -> client.Response:
    raise AssertionError(f"aucune requete ne devait partir, or {url} a ete demandee")


@pytest.fixture
def web(guard: WorkspaceGuard) -> WebController:
    return WebController(WebConfig(), guard)


# ------------------------------------------------------------ classement des hotes


@pytest.mark.parametrize(
    ("host", "patterns", "attendu"),
    [
        ("exemple.fr", ["exemple.fr"], True),
        ("docs.exemple.fr", ["exemple.fr"], True),
        ("docs.exemple.fr", ["*.exemple.fr"], True),
        ("piegeexemple.fr", ["exemple.fr"], False),
        ("exemple.fr.mechant.com", ["exemple.fr"], False),
        ("exemple.fr", [], False),
        ("exemple.fr", ["  "], False),
    ],
)
def test_un_motif_de_domaine_couvre_les_sous_domaines_et_rien_d_autre(
    host: str, patterns: list[str], attendu: bool
) -> None:
    """Sans le point, `exemple.fr` autoriserait `piegeexemple.fr`."""
    assert domain_matches(host, patterns) is attendu


@pytest.mark.parametrize(
    "host", ["localhost", "127.0.0.1", "127.0.0.53", "::1", "app.localhost", "0.0.0.0"]
)
def test_boucle_locale_reconnue(host: str) -> None:
    assert is_loopback(host) is True


@pytest.mark.parametrize("host", ["169.254.169.254", "169.254.0.1", "fe80::1"])
def test_lien_local_reconnu(host: str) -> None:
    """C'est l'adresse des metadonnees de cloud : jamais une cible legitime ici."""
    assert is_link_local(host) is True
    assert classify(host) == "lien local"


@pytest.mark.parametrize(
    "host", ["10.0.0.5", "192.168.1.1", "172.16.0.1", "172.31.255.254", "nas.local"]
)
def test_reseau_local_reconnu(host: str) -> None:
    assert is_private_host(host) is True


@pytest.mark.parametrize("host", ["exemple.fr", "8.8.8.8", "172.32.0.1"])
def test_internet_reste_internet(host: str) -> None:
    assert is_private_host(host) is False
    assert classify(host) == "internet"


def test_host_of_normalise_la_casse() -> None:
    assert host_of("HTTPS://Docs.Exemple.FR/Page") == "docs.exemple.fr"
    assert host_of("pas une url") == ""


# --------------------------------------------------------------- politique d'URL


@pytest.mark.parametrize(
    ("url", "motif"),
    [
        ("", "vide"),
        ("   ", "vide"),
        ("exemple.fr/page", "sans schema"),
        ("ftp://exemple.fr/x", "Schema refuse"),
        ("file:///etc/passwd", "Schema refuse"),
        ("javascript:alert(1)", "Schema refuse"),
        ("https:///page", "sans nom d'hote"),
    ],
)
def test_urls_refusees(web: WebController, url: str, motif: str) -> None:
    with pytest.raises(WebError, match=motif):
        web.check_url(url)


def test_pas_de_completement_implicite_du_schema(web: WebController) -> None:
    """Completer en https reviendrait a choisir l'hote a la place de l'agent.

    `javascript:alert(1)` complete deviendrait `https://javascript:alert(1)`, et
    un deux-points suivi d'un port n'est pas un schema : la seule facon de ne
    jamais se tromper est d'exiger l'adresse entiere.
    """
    with pytest.raises(WebError, match="Ecris l'adresse en entier"):
        web.check_url("exemple.fr")


def test_liste_noire_refusee(guard: WorkspaceGuard) -> None:
    controleur = WebController(WebConfig(blocked_domains=["exemple.fr"]), guard)
    with pytest.raises(WebError, match="liste noire"):
        controleur.check_url("https://docs.exemple.fr/page")


def test_liste_blanche_exclusive(guard: WorkspaceGuard) -> None:
    controleur = WebController(WebConfig(allowed_domains=["exemple.fr"]), guard)
    assert controleur.check_url("https://docs.exemple.fr/x")[1] == "docs.exemple.fr"
    with pytest.raises(WebError, match="liste blanche"):
        controleur.check_url("https://autre.fr/x")


def test_lien_local_refuse_par_defaut(web: WebController) -> None:
    with pytest.raises(WebError, match="lien local"):
        web.check_url("http://169.254.169.254/latest/meta-data/")


def test_lien_local_ouvrable_par_configuration(guard: WorkspaceGuard) -> None:
    controleur = WebController(WebConfig(allow_link_local=True), guard)
    assert controleur.check_url("http://169.254.169.254/x")[1] == "169.254.169.254"


def test_reseau_local_joignable_mais_signale(web: WebController) -> None:
    """Un service d'entreprise vit souvent sur une adresse privee : on le dit, on ne refuse pas."""
    apercu = web.preview_fetch("http://192.168.1.10:8080/api", label="etat du service")
    details = dict(apercu.details)
    assert "reseau local" in details["Hote"]
    assert "Attention" in details


def test_reseau_local_refusable_par_configuration(guard: WorkspaceGuard) -> None:
    controleur = WebController(WebConfig(allow_private_hosts=False), guard)
    with pytest.raises(WebError, match="reseau local"):
        controleur.check_url("http://192.168.1.10/x")


def test_le_fragment_est_retire(web: WebController) -> None:
    """Il n'est jamais envoye au serveur : l'afficher ferait croire a autre chose."""
    cible, _ = web.check_url("https://exemple.fr/doc?a=1#section-3")
    assert cible == "https://exemple.fr/doc?a=1"


def test_un_chemin_vide_devient_la_racine(web: WebController) -> None:
    assert web.check_url("https://exemple.fr")[0] == "https://exemple.fr/"


def test_famille_desactivee(guard: WorkspaceGuard) -> None:
    controleur = WebController(WebConfig(enabled=False), guard)
    with pytest.raises(FeatureDisabled):
        controleur.check_url("https://exemple.fr/x")
    # web_policy doit repondre meme desactive : c'est son role.
    assert controleur.policy()["enabled"] is False


# ------------------------------------------------------------------------ apercu


def test_l_apercu_ne_joint_rien(guard: WorkspaceGuard) -> None:
    """L'invariant de la famille : rien ne part avant la decision.

    Meme une requete « juste pour verifier que l'URL repond » ferait sortir
    l'information que l'utilisateur n'a pas encore autorisee : l'existence de la
    requete elle-meme.
    """
    controleur = WebController(WebConfig(), guard, transport=_explose)
    controleur.preview_fetch("https://exemple.fr/page", label="lecture")


def test_l_apercu_annonce_la_portee_par_hote(web: WebController) -> None:
    apercu = web.preview_fetch("https://docs.exemple.fr/api", label="lire la doc OCR")
    details = dict(apercu.details)
    assert apercu.payload["host"] == "docs.exemple.fr"
    assert "TOUTES les URL de docs.exemple.fr" in details["Portee"]
    assert "GET" in details["Methode"]
    assert "docs.exemple.fr uniquement" in details["Redirections"]
    assert apercu.body == "lire la doc OCR"


def test_un_label_vide_se_voit_dans_la_fenetre(web: WebController) -> None:
    """Approuver sans savoir pourquoi n'est pas approuver."""
    apercu = web.preview_fetch("https://exemple.fr/x")
    assert "n'a pas dit pourquoi" in apercu.body


def test_une_url_tres_longue_est_raccourcie_dans_le_titre(web: WebController) -> None:
    apercu = web.preview_fetch("https://exemple.fr/" + "a" * 400)
    assert len(apercu.action) < 200
    # ... mais l'URL entiere reste lisible dans le detail.
    assert len(dict(apercu.details)["URL"]) > 400


# --------------------------------------------------------------------- execution


def test_recuperation_nominale(web: WebController) -> None:
    web.transport = _transport(_response(body="café".encode()))
    apercu = web.preview_fetch("https://exemple.fr/page", label="test")
    resultat = web.apply_fetch(apercu)

    assert resultat["status"] == 200
    assert resultat["text"] == "café"
    assert resultat["truncated"] is False
    assert resultat["saved_to"] is None
    assert resultat["host"] == "exemple.fr"


def test_texte_trop_long_coupe_mais_conserve(guard: WorkspaceGuard, workspace: Path) -> None:
    """Un contenu coupe en silence ne se distingue pas d'un contenu complet."""
    controleur = WebController(WebConfig(max_text_chars=10), guard)
    controleur.transport = _transport(_response(body=b"x" * 5000))
    resultat = controleur.apply_fetch(
        controleur.preview_fetch("https://exemple.fr/gros.txt", label="test")
    )

    assert resultat["truncated"] is True
    assert len(resultat["text"]) == 10
    assert resultat["total_chars"] == 5000
    assert resultat["saved_to"] == ".aiw-downloads/gros.txt"
    assert (workspace / ".aiw-downloads" / "gros.txt").read_bytes() == b"x" * 5000
    assert any("complet est dans" in a for a in resultat["warnings"])
    assert any("workspace_read_text" in a for a in resultat["next_actions"])


def test_contenu_binaire_enregistre_jamais_rendu(web: WebController, workspace: Path) -> None:
    web.transport = _transport(
        _response(
            url="https://exemple.fr/doc/rapport.pdf",
            body=b"%PDF-1.7 ...",
            content_type="application/pdf",
            charset="",
        )
    )
    resultat = web.apply_fetch(
        web.preview_fetch("https://exemple.fr/doc/rapport.pdf", label="rapport")
    )

    assert resultat["text"] == ""
    assert resultat["saved_to"] == ".aiw-downloads/rapport.pdf"
    assert (workspace / ".aiw-downloads" / "rapport.pdf").exists()
    assert any("non textuel" in a for a in resultat["warnings"])


def test_deux_recuperations_ne_s_ecrasent_pas(web: WebController, workspace: Path) -> None:
    """`.../export?date=hier` et `.../export?date=aujourdhui` portent le meme nom."""
    web.transport = _transport(
        _response(url="https://exemple.fr/export", body=b"\x00\x01", content_type="", charset="")
    )
    premier = web.apply_fetch(web.preview_fetch("https://exemple.fr/export?d=1"))
    second = web.apply_fetch(web.preview_fetch("https://exemple.fr/export?d=2"))

    assert premier["saved_to"] != second["saved_to"]
    assert len(list((workspace / ".aiw-downloads").iterdir())) == 2


def test_une_reponse_venue_d_un_autre_hote_est_abandonnee(web: WebController) -> None:
    """Ceinture et bretelles : le client refuse deja, on reverifie l'URL finale."""
    web.transport = _transport(_response(url="https://ailleurs.fr/page"))
    apercu = web.preview_fetch("https://exemple.fr/page", label="test")
    with pytest.raises(WebError, match="ailleurs.fr"):
        web.apply_fetch(apercu)


# ------------------------------------------------------------------- le client


@pytest.mark.parametrize(
    ("content_type", "attendu"),
    [
        ("text/html; charset=utf-8", True),
        ("application/json", True),
        ("application/vnd.api+json", True),
        ("image/png", False),
        ("application/pdf", False),
    ],
)
def test_types_textuels(content_type: str, attendu: bool) -> None:
    assert _response(content_type=content_type).is_textual is attendu


def test_sans_type_annonce_on_tranche_sur_le_contenu() -> None:
    assert _response(body=b"bonjour", content_type="").is_textual is True
    assert _response(body=b"\x00\x01\x02", content_type="").is_textual is False


def test_encodage_non_declare_signale() -> None:
    texte, encodage, avertissements = _response(body=b"caf\xc3\xa9", charset="").text()
    assert texte == "café"
    assert encodage == "utf-8"
    assert any("n'a pas declare d'encodage" in a for a in avertissements)


def test_encodage_inconnu_retombe_sur_utf8() -> None:
    _, encodage, avertissements = _response(charset="latin-42").text()
    assert encodage == "utf-8"
    assert any("inconnu" in a for a in avertissements)


@pytest.mark.parametrize(
    ("url", "headers", "attendu"),
    [
        ("https://x.fr/a/rapport.pdf", {}, "rapport.pdf"),
        (
            "https://x.fr/download?id=42",
            {"content-disposition": 'attachment; filename="carte-icu.pdf"'},
            "carte-icu.pdf",
        ),
        (
            "https://x.fr/x",
            {"content-disposition": 'attachment; filename="../../evil.pdf"'},
            "evil.pdf",
        ),
        (
            "https://x.fr/x",
            {"content-disposition": "attachment; filename*=UTF-8''rapport%20final.pdf"},
            "rapport final.pdf",
        ),
    ],
)
def test_nom_de_fichier(url: str, headers: dict[str, str], attendu: str) -> None:
    assert client.filename_for(url, headers) == attendu


def test_nom_de_fichier_de_repli_horodate() -> None:
    assert client.filename_for("https://exemple.fr/", {}).startswith("page-")


def test_une_redirection_hors_hote_est_refusee() -> None:
    """Sans ce refus, un `302` suffirait a detourner une autorisation memorisee."""
    vues: list[str] = []
    handler = client._SameHostRedirect("exemple.fr", vues)
    with pytest.raises(WebError, match="ailleurs.fr"):
        handler.redirect_request(None, None, 302, "Found", {}, "https://ailleurs.fr/x")
    assert vues == []


def test_une_erreur_http_est_rendue_avec_son_code(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un 500 masque par trois tentatives devient un contenu partiel qui n'a l'air de rien."""

    def ouvrir(*_args: Any, **_kwargs: Any) -> Any:
        raise urllib.error.HTTPError("https://exemple.fr/x", 503, "Service Unavailable", {}, None)

    monkeypatch.setattr(
        "urllib.request.build_opener", lambda *a: type("O", (), {"open": ouvrir})()
    )
    with pytest.raises(WebError, match="503"):
        client.fetch("https://exemple.fr/x", client.FetchLimits())


class _Entetes(dict):
    """Ce qu'`urllib` rend : un dictionnaire qui sait aussi dire son encodage."""

    def get_content_charset(self) -> str:
        return "utf-8"


class _ReponseUrllib:
    """Reponse minimale, qui rend toujours autant d'octets qu'on lui en demande."""

    status = 200
    headers = _Entetes({"Content-Type": "text/plain"})

    def read(self, taille: int) -> bytes:
        return b"x" * taille

    def geturl(self) -> str:
        return "https://exemple.fr/x"

    def __enter__(self) -> Any:
        return self

    def __exit__(self, *_exc: Any) -> None:
        return None


def test_une_reponse_trop_grosse_est_refusee_pas_tronquee(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On lit un octet de plus que le plafond : c'est ce qui permet de le dire."""
    monkeypatch.setattr(
        "urllib.request.build_opener",
        lambda *_a: type("O", (), {"open": lambda self, *a, **k: _ReponseUrllib()})(),
    )
    with pytest.raises(WebError, match="refusee plutot que tronquee"):
        client.fetch("https://exemple.fr/x", client.FetchLimits(max_response_bytes=100))


# ------------------------------------------------------------------ configuration


def test_valeurs_par_defaut() -> None:
    web = Config().web
    assert web.enabled is True
    assert web.require_approval is True
    assert web.allow_link_local is False
    assert web.allow_private_hosts is True


@pytest.mark.parametrize(
    ("champ", "valeur", "motif"),
    [
        ("timeout_seconds", 0, "timeout_seconds"),
        ("max_response_bytes", 10, "max_response_bytes"),
        ("max_text_chars", 10, "max_text_chars"),
        ("max_redirects", 11, "max_redirects"),
        ("max_redirects", -1, "max_redirects"),
    ],
)
def test_valeurs_invalides_refusees(champ: str, valeur: object, motif: str) -> None:
    cfg = Config()
    setattr(cfg.web, champ, valeur)
    with pytest.raises(ConfigError, match=motif):
        cfg.validate()


def test_aller_retour_disque(tmp_path: Path, workspace: Path) -> None:
    cfg = Config()
    cfg.set_workspace(workspace)
    cfg.web.blocked_domains = ["interdit.fr"]
    cible = tmp_path / "config.json"
    cfg.save(cible)
    assert Config.load(cible).web.blocked_domains == ["interdit.fr"]


def test_le_resume_annonce_la_politique() -> None:
    resume = Config().summary()["web"]
    assert resume["allowed_domains"] == ["(tous, sous validation)"]
    assert resume["allow_link_local"] is False


# ---------------------------------------------------------------- outils MCP


async def test_les_outils_web_s_enregistrent(runtime: Runtime) -> None:
    noms = {tool.name for tool in await build_server(runtime).list_tools()}
    assert {"web_fetch", "web_policy"} <= noms


async def test_web_policy_repond(runtime: Runtime) -> None:
    assert await build_server(runtime).call_tool("web_policy", {})


async def test_l_autorisation_porte_sur_l_hote(runtime: Runtime) -> None:
    """C'est ce qui permet de lire vingt pages d'un site sans vingt fenetres."""
    runtime.web().transport = _transport(_response(url="https://docs.exemple.fr/a"))
    await build_server(runtime).call_tool(
        "web_fetch", {"url": "https://docs.exemple.fr/a", "label": "doc"}
    )

    demande = runtime.gate.requests[-1]  # type: ignore[attr-defined]
    assert demande.kind == KIND_WEB
    assert demande.session_key == "docs.exemple.fr"
    # Une portee memorisable exige un risque normal : "eleve" l'interdirait.
    assert demande.risk == "normal"
    assert demande.to_payload(timeout_seconds=60, allow_session=True)["allow_session"] is True


async def test_un_refus_n_envoie_aucune_requete(config: Config) -> None:
    """Le refus doit intervenir avant le reseau, pas apres."""
    runtime = Runtime(config=config, gate=DenyAllGate())
    runtime.web().transport = _explose

    with pytest.raises(Exception, match="approval_denied"):
        await build_server(runtime).call_tool(
            "web_fetch", {"url": "https://exemple.fr/x", "label": "test"}
        )


async def test_sans_validation_requise_la_requete_part_seule(config: Config) -> None:
    """Le reglage existe ; ce test dit exactement ce qu'il coute."""
    config.web.require_approval = False
    runtime = Runtime(config=config, gate=DenyAllGate())
    journal: list[str] = []
    runtime.web().transport = _transport(_response(), journal)

    await build_server(runtime).call_tool("web_fetch", {"url": "https://exemple.fr/page"})
    assert journal == ["https://exemple.fr/page"]


async def test_une_url_refusee_devient_un_message_exploitable(runtime: Runtime) -> None:
    runtime.web().transport = _explose
    with pytest.raises(Exception, match="web_error"):
        await build_server(runtime).call_tool("web_fetch", {"url": "ftp://exemple.fr/x"})


def test_le_controleur_separe_l_apercu_de_l_application() -> None:
    """C'est cette separation qui rend l'invariant verifiable en revue."""
    assert hasattr(WebController, "preview_fetch")
    assert hasattr(WebController, "apply_fetch")


def test_le_portail_n_est_appele_qu_a_un_seul_endroit() -> None:
    """Une seconde validation dans cette famille signifierait un second geste sortant."""
    import aiw

    racine = Path(aiw.__file__).parent
    for fichier in sorted((racine / "web").rglob("*.py")):
        source = fichier.read_text(encoding="utf-8")
        assert "approve_preview" not in source, fichier.name
        assert "ApprovalRequest" not in source, fichier.name

    outils = (racine / "tools" / "web_tools.py").read_text(encoding="utf-8")
    assert outils.count("approve_preview(") == 1


def test_aucun_verbe_autre_que_get() -> None:
    """Poster un corps arbitraire vers une URL arbitraire serait un canal de sortie.

    La fenetre de validation ne montrerait qu'une URL d'apparence anodine, et le
    contenu envoye n'y figurerait pas.
    """
    import aiw

    source = (Path(aiw.__file__).parent / "web" / "client.py").read_text(encoding="utf-8")
    for verbe in ('method="POST"', 'method="PUT"', 'method="DELETE"', 'method="PATCH"'):
        assert verbe not in source
    assert 'method="GET"' in source
