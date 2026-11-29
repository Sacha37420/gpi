"""Transcription PDF : la clef, l'envoi valide, le cache, la fiabilite.

Ce que ces tests garantissent, et qui ne doit jamais regresser :

* **aucun document ne part avant la validation** -- l'apercu ne joint rien, et
  tout ce qui peut echouer (format, taille, clef absente) echoue avant la
  fenetre plutot qu'apres ;
* **le document valide est celui qui part** : un fichier remplace entre la
  fenetre et l'envoi annule l'envoi ;
* **la clef ne sort jamais** -- ni dans une reponse d'outil, ni dans le
  manifeste, ni dans la trace de requete, ni dans un `repr` ;
* **un document deja transcrit n'est pas refacture** en silence ;
* **une transcription sans score de confiance se declare comme telle** : c'est
  ce qui distingue un texte verifie d'un texte seulement plausible.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path
from typing import Any

import pytest

import aiw
from aiw.approval.gate import DenyAllGate
from aiw.approval.types import KIND_PDF
from aiw.config import Config, PdfConfig, pdf_scratch_root
from aiw.controllers.pdf import PdfController
from aiw.errors import (
    ConfigError,
    FeatureDisabled,
    MissingCredential,
    OcrServiceError,
    PathOutsideWorkspace,
    PdfError,
)
from aiw.pdf import mistral, transcript
from aiw.pdf.scratch import ScratchSpace
from aiw.runtime import Runtime
from aiw.secrets import (
    MISTRAL_CONSOLE_URL,
    MISTRAL_ENV,
    MISTRAL_SECRET,
    Secret,
    clear_secret,
    describe_secret,
    read_secret,
    secrets_path,
    setup_steps,
    write_secret,
)
from aiw.security import ScratchGuard, WorkspaceGuard
from aiw.security.scratch import PDF_SCRATCH_HINT, PDF_SCRATCH_ZONE
from aiw.server import build_server

CLEF = "sk-test-0123456789abcdef"

# --------------------------------------------------------------------- outillage


def _page(index: int, texte: str = "Bonjour", confiance: float | None = 0.95) -> dict[str, Any]:
    page: dict[str, Any] = {
        "index": index,
        "markdown": texte,
        "images": [],
        "dimensions": {"dpi": 200, "height": 2200, "width": 1700},
    }
    if confiance is not None:
        page["confidence_scores"] = {
            "average_page_confidence_score": confiance,
            "minimum_page_confidence_score": confiance - 0.05,
        }
    return page


def _corps(pages: list[dict[str, Any]] | None = None, **extra: Any) -> bytes:
    charge = {
        "pages": pages if pages is not None else [_page(0), _page(1, "Seconde page")],
        "model": "mistral-ocr-2505",
        "usage_info": {"pages_processed": 2, "doc_size_bytes": 1234},
    }
    charge.update(extra)
    return json.dumps(charge).encode("utf-8")


def _transport(corps: bytes, journal: list[dict[str, Any]] | None = None) -> mistral.Transport:
    """Transport de test : aucune requete reelle, mais on sait ce qui serait parti."""

    def envoyer(url: str, headers: dict[str, str], body: bytes, timeout: int) -> bytes:
        if journal is not None:
            journal.append(
                {"url": url, "headers": headers, "payload": json.loads(body.decode("utf-8"))}
            )
        return corps

    return envoyer


def _explose(url: str, headers: dict[str, str], body: bytes, timeout: int) -> bytes:
    raise AssertionError(f"aucun document ne devait partir, or {url} a ete appele")


@pytest.fixture
def secrets_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isole le fichier de secrets : aucun test ne touche celui de la machine."""
    cible = tmp_path / "etat-aiw" / "secrets.json"
    monkeypatch.setenv("AIW_SECRETS", str(cible))
    monkeypatch.delenv(MISTRAL_ENV, raising=False)
    return cible


@pytest.fixture
def cle(secrets_file: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    monkeypatch.setenv(MISTRAL_ENV, CLEF)
    return CLEF


@pytest.fixture
def pdf_scratch(tmp_path: Path, workspace: Path) -> ScratchGuard:
    """Le gardien tel que `Runtime.pdf_scratch_guard()` le construit.

    La zone et l'indication en font partie : sans elles, un refus parlerait du
    temporaire d'analyse, et c'est justement ce que le test de cloisonnement
    verifie.
    """
    return ScratchGuard(
        tmp_path / "etat-aiw" / "pdf",
        workspace,
        zone=PDF_SCRATCH_ZONE,
        hint=PDF_SCRATCH_HINT,
    )


@pytest.fixture
def controller(pdf_scratch: ScratchGuard, guard: WorkspaceGuard) -> PdfController:
    return PdfController(PdfConfig(), guard, pdf_scratch, transport=_transport(_corps()))


@pytest.fixture
def document(workspace: Path) -> str:
    (workspace / "rapport.pdf").write_bytes(b"%PDF-1.7\nfaux contenu\n%%EOF")
    return "rapport.pdf"


# ------------------------------------------------------------------------ secrets


def test_l_environnement_prime_sur_le_fichier(secrets_file: Path, monkeypatch) -> None:
    """Surcharger le temps d'un essai ne doit rien reecrire sur le disque."""
    write_secret(MISTRAL_SECRET, "clef-du-fichier")
    monkeypatch.setenv(MISTRAL_ENV, "clef-de-l-environnement")
    secret = read_secret(MISTRAL_SECRET, MISTRAL_ENV)
    assert secret is not None
    assert secret.value == "clef-de-l-environnement"
    assert "environnement" in secret.origin


def test_repli_sur_le_fichier(secrets_file: Path) -> None:
    write_secret(MISTRAL_SECRET, "  clef-du-fichier  ")
    secret = read_secret(MISTRAL_SECRET, MISTRAL_ENV)
    assert secret is not None
    assert secret.value == "clef-du-fichier"
    assert secret.origin == str(secrets_path())


def test_absence_de_clef(secrets_file: Path) -> None:
    assert read_secret(MISTRAL_SECRET, MISTRAL_ENV) is None


def test_une_variable_vide_ne_compte_pas(secrets_file: Path, monkeypatch) -> None:
    """`set MISTRAL_API_KEY=` est la panne la plus courante, et la plus muette."""
    monkeypatch.setenv(MISTRAL_ENV, "   ")
    assert read_secret(MISTRAL_SECRET, MISTRAL_ENV) is None


def test_le_repr_masque_la_valeur() -> None:
    """Un `print` oublie ou une exception qui rend ses arguments suffirait."""
    assert CLEF not in repr(Secret(CLEF, "test"))
    assert "masque" in repr(Secret(CLEF, "test"))


def test_describe_ne_rend_que_la_longueur(secrets_file: Path, monkeypatch) -> None:
    monkeypatch.setenv(MISTRAL_ENV, CLEF)
    etat = describe_secret(MISTRAL_SECRET, MISTRAL_ENV)
    assert etat["configured"] is True
    assert etat["length"] == len(CLEF)
    assert CLEF not in json.dumps(etat)


def test_suppression(secrets_file: Path) -> None:
    write_secret(MISTRAL_SECRET, CLEF)
    assert clear_secret(MISTRAL_SECRET) is True
    assert clear_secret(MISTRAL_SECRET) is False


def test_une_clef_vide_est_refusee(secrets_file: Path) -> None:
    with pytest.raises(ConfigError, match="vide"):
        write_secret(MISTRAL_SECRET, "   ")


def test_le_fichier_de_secrets_refuse_le_dossier_autorise(
    workspace: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Un secret depose la serait lisible par tout ce que l'agent peut lancer."""
    monkeypatch.setenv("AIW_SECRETS", str(workspace / "secrets.json"))
    monkeypatch.setenv("AIW_CONFIG", str(tmp_path / "config.json"))
    cfg = Config()
    cfg.set_workspace(workspace)
    cfg.save(tmp_path / "config.json")

    with pytest.raises(ConfigError, match="dossier autorise"):
        write_secret(MISTRAL_SECRET, CLEF)


# ------------------------------------------------------------------ configuration


def test_valeurs_par_defaut() -> None:
    pdf = Config().pdf
    assert pdf.enabled is True
    assert pdf.require_approval_for_transcription is True
    assert pdf.confidence_scores_granularity == "page"
    assert pdf.include_image_base64 is False


@pytest.mark.parametrize(
    ("champ", "valeur", "motif"),
    [
        ("api_base", "http://api.mistral.ai", "https"),
        ("model", "  ", "model"),
        ("timeout_seconds", 0, "timeout_seconds"),
        ("max_source_bytes", 10, "max_source_bytes"),
        ("confidence_scores_granularity", "paragraphe", "confidence_scores_granularity"),
    ],
)
def test_valeurs_invalides_refusees(champ: str, valeur: object, motif: str) -> None:
    cfg = Config()
    setattr(cfg.pdf, champ, valeur)
    with pytest.raises(ConfigError, match=motif):
        cfg.validate()


def test_les_scores_peuvent_etre_coupes_explicitement() -> None:
    """`null` est une valeur valide : renoncer aux scores doit rester possible."""
    cfg = Config()
    cfg.pdf.confidence_scores_granularity = None
    cfg.validate()


def test_le_resume_ne_porte_aucune_clef(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(MISTRAL_ENV, CLEF)
    resume = Config().summary()["pdf"]
    assert CLEF not in json.dumps(resume)
    assert resume["scratch_root"] == str(pdf_scratch_root())


def test_le_temporaire_suit_aiw_home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("AIW_HOME", str(tmp_path / "ailleurs"))
    assert pdf_scratch_root() == tmp_path / "ailleurs" / "pdf"


# ------------------------------------------------------------------- confinement


def test_le_message_parle_du_bon_temporaire(pdf_scratch: ScratchGuard) -> None:
    """Trois perimetres : un refus doit dire lequel vient d'etre franchi."""
    with pytest.raises(PathOutsideWorkspace) as exc:
        pdf_scratch.resolve("../ailleurs.md")
    assert "transcriptions" in exc.value.message
    assert "pdf_status" in (exc.value.hint or "")


def test_un_run_id_invalide_est_une_erreur_pdf(pdf_scratch: ScratchGuard) -> None:
    space = ScratchSpace(pdf_scratch)
    with pytest.raises(PdfError, match="run_id"):
        space.run_dir("../..")


# ---------------------------------------------------------------- la requete


def test_la_requete_porte_le_document_et_ses_options() -> None:
    charge = mistral.build_payload(
        b"%PDF-1.7", "rapport.pdf", mistral.OcrOptions(model="m", pages=[0, 2])
    )
    assert charge["model"] == "m"
    assert charge["document"]["type"] == "document_url"
    assert charge["document"]["document_url"].startswith("data:application/pdf;base64,")
    assert charge["document"]["document_name"] == "rapport.pdf"
    assert charge["pages"] == [0, 2]
    assert charge["confidence_scores_granularity"] == "page"


def test_sans_scores_demandes_le_champ_disparait() -> None:
    charge = mistral.build_payload(
        b"x", "a.pdf", mistral.OcrOptions(confidence_scores_granularity=None)
    )
    assert "confidence_scores_granularity" not in charge


def test_la_clef_ne_figure_pas_dans_le_corps() -> None:
    """Elle voyage dans l'en-tete : le corps est journalise, pas l'en-tete."""
    charge = mistral.build_payload(b"x", "a.pdf", mistral.OcrOptions())
    assert CLEF not in json.dumps(charge)


def test_l_endpoint_se_compose_sans_double_barre() -> None:
    assert mistral.endpoint("https://api.mistral.ai/") == "https://api.mistral.ai/v1/ocr"


# ---------------------------------------------------------------- la reponse


def test_lecture_nominale() -> None:
    pages, modele, usage, avertissements = mistral.parse_response(
        json.loads(_corps().decode()), mistral.OcrOptions()
    )
    assert [p.index for p in pages] == [0, 1]
    assert pages[0].markdown == "Bonjour"
    assert pages[0].confidence_average == 0.95
    assert modele == "mistral-ocr-2505"
    assert usage["pages_processed"] == 2
    assert avertissements == []


def test_une_reponse_sans_pages_est_refusee() -> None:
    with pytest.raises(OcrServiceError, match="sans liste 'pages'"):
        mistral.parse_response({"model": "m"})


def test_zero_page_est_refuse() -> None:
    """Document vide, protege, ou selection qui ne designe rien : il faut le dire."""
    with pytest.raises(OcrServiceError, match="zero page"):
        mistral.parse_response({"pages": [], "model": "m"})


def test_une_page_sans_texte_est_signalee() -> None:
    _, _, _, avertissements = mistral.parse_response(
        {"pages": [_page(0, ""), _page(1)], "model": "m"}, mistral.OcrOptions()
    )
    assert any("sans aucun texte" in a for a in avertissements)


def test_scores_demandes_mais_absents_signales() -> None:
    """Le cas qui compte : la transcription reste lisible, mais rien ne la juge."""
    _, _, _, avertissements = mistral.parse_response(
        {"pages": [_page(0, confiance=None)], "model": "m"}, mistral.OcrOptions()
    )
    assert any("ne la presente pas comme verifiee" in a for a in avertissements)


def test_un_ecart_de_comptage_est_signale() -> None:
    charge = json.loads(_corps(pages=[_page(0)]).decode())
    _, _, _, avertissements = mistral.parse_response(charge, mistral.OcrOptions())
    assert any("peut-etre incomplete" in a for a in avertissements)


def test_usage_accepte_les_deux_noms() -> None:
    charge = {"pages": [_page(0)], "model": "m", "usage": {"pages_processed": 1}}
    _, _, usage, _ = mistral.parse_response(charge)
    assert usage["pages_processed"] == 1


def test_un_score_absent_ne_devient_pas_zero() -> None:
    """0.0 serait un score execrable, pas une absence de score."""
    pages, _, _, _ = mistral.parse_response({"pages": [_page(0, confiance=None)], "model": "m"})
    assert pages[0].confidence_average is None


def test_le_resume_de_confiance_distingue_moyenne_et_minimum() -> None:
    charge = {
        "pages": [_page(0, confiance=0.99), _page(1, confiance=0.41)],
        "model": "m",
        "usage_info": {"pages_processed": 2},
    }
    pages, modele, usage, _ = mistral.parse_response(charge)
    resultat = mistral.OcrResult(pages, modele, usage, 10, charge)
    resume = resultat.confidence_summary()
    assert resume["moyenne"] == pytest.approx(0.70, abs=0.01)
    assert resume["minimum"] == pytest.approx(0.36, abs=0.01)
    assert resume["pages_les_moins_sures"][0]["index"] == 1


# ------------------------------------------------------------------- l'apercu


def test_l_apercu_ne_joint_rien(
    pdf_scratch: ScratchGuard, guard: WorkspaceGuard, document: str, cle: str
) -> None:
    """L'invariant de la famille : rien ne sort avant la decision."""
    controleur = PdfController(PdfConfig(), guard, pdf_scratch, transport=_explose)
    apercu = controleur.preview_transcribe(document)
    assert "rapport.pdf" in apercu.action


def test_l_apercu_annonce_ce_qui_sort_et_ce_que_ca_coute(
    controller: PdfController, document: str, cle: str
) -> None:
    details = dict(controller.preview_transcribe(document).details)
    assert "api.mistral.ai" in details["Destinataire"]
    assert "a la page" in details["Facturation"]
    assert "PAS dans votre dossier" in details["Ce qui revient"]
    assert "score de confiance par page" in details["Fiabilite"]


def test_sans_clef_le_refus_precede_la_fenetre(
    pdf_scratch: ScratchGuard, guard: WorkspaceGuard, document: str, secrets_file: Path
) -> None:
    """Valider un envoi qui echouera ensuite habitue a des fenetres sans effet."""
    controleur = PdfController(PdfConfig(), guard, pdf_scratch, transport=_explose)
    with pytest.raises(MissingCredential):
        controleur.preview_transcribe(document)


def test_un_document_absent_ou_du_mauvais_format(
    controller: PdfController, workspace: Path, cle: str
) -> None:
    with pytest.raises(PathOutsideWorkspace):
        controller.preview_transcribe("notes.txt")
    with pytest.raises(PathOutsideWorkspace):
        controller.preview_transcribe("absent.pdf")


def test_un_document_vide(controller: PdfController, workspace: Path, cle: str) -> None:
    (workspace / "vide.pdf").write_bytes(b"")
    with pytest.raises(PdfError, match="vide"):
        controller.preview_transcribe("vide.pdf")


def test_un_document_trop_gros(
    pdf_scratch: ScratchGuard, guard: WorkspaceGuard, document: str, cle: str
) -> None:
    controleur = PdfController(
        PdfConfig(max_source_bytes=8), guard, pdf_scratch, transport=_explose
    )
    with pytest.raises(PdfError, match="Files API"):
        controleur.preview_transcribe(document)


# ------------------------------------------------------------------ l'envoi


def test_transcription_complete(
    controller: PdfController, document: str, cle: str, tmp_path: Path
) -> None:
    journal: list[dict[str, Any]] = []
    controller.transport = _transport(_corps(), journal)

    apercu = controller.preview_transcribe(document)
    resultat = controller.apply_transcribe(apercu)

    assert resultat["summary"]["pages"] == 2
    assert resultat["confidence"]["moyenne"] is not None
    assert resultat["apercu"].startswith("Bonjour")
    # La clef part bien -- dans l'en-tete, et nulle part ailleurs.
    assert journal[0]["headers"]["Authorization"] == f"Bearer {CLEF}"
    assert CLEF not in json.dumps(resultat)


def test_le_document_valide_est_celui_qui_part(
    controller: PdfController, workspace: Path, document: str, cle: str
) -> None:
    """Sinon un fichier remplace entre la fenetre et l'envoi sortirait sans etre vu."""
    apercu = controller.preview_transcribe(document)
    (workspace / "rapport.pdf").write_bytes(b"%PDF-1.7 AUTRE CONTENU")
    controller.transport = _explose

    with pytest.raises(PdfError, match="a change depuis l'apercu"):
        controller.apply_transcribe(apercu)


def test_le_cache_evite_de_repayer(
    controller: PdfController, document: str, cle: str
) -> None:
    apercu = controller.preview_transcribe(document)
    controller.apply_transcribe(apercu)

    with pytest.raises(PdfError, match="deja ete transcrit"):
        controller.preview_transcribe(document)


def test_force_permet_de_retranscrire(
    controller: PdfController, document: str, cle: str
) -> None:
    controller.apply_transcribe(controller.preview_transcribe(document))
    assert controller.preview_transcribe(document, force=True) is not None


def test_un_document_modifie_n_est_plus_le_meme(
    controller: PdfController, workspace: Path, document: str, cle: str
) -> None:
    """Le cache porte sur l'empreinte, pas sur le chemin."""
    controller.apply_transcribe(controller.preview_transcribe(document))
    (workspace / "rapport.pdf").write_bytes(b"%PDF-1.7 version corrigee")
    assert controller.preview_transcribe(document) is not None


def test_la_trace_de_requete_ne_porte_pas_le_document(
    controller: PdfController, document: str, cle: str
) -> None:
    """Son base64 pese plus que tout le reste et n'apprend rien."""
    resultat = controller.apply_transcribe(controller.preview_transcribe(document))
    trace = controller.scratch.resolve_in(resultat["run_id"], transcript.REQUEST_NAME)
    charge = json.loads(trace.read_text(encoding="utf-8"))
    assert charge["document"]["document_url"] == "(document retire de cette trace)"
    assert CLEF not in trace.read_text(encoding="utf-8")


def test_le_manifeste_ne_porte_pas_la_clef(
    controller: PdfController, document: str, cle: str
) -> None:
    resultat = controller.apply_transcribe(controller.preview_transcribe(document))
    manifeste = controller.scratch.resolve_in(resultat["run_id"], transcript.MANIFEST_NAME)
    assert CLEF not in manifeste.read_text(encoding="utf-8")


# ------------------------------------------------------------------- lecture


def test_lecture_paginee_par_les_caracteres(
    controller: PdfController, document: str, cle: str
) -> None:
    """Une page de tableau et une page de titre ne pesent pas la meme chose."""
    controller.transport = _transport(
        _corps(pages=[_page(0, "a" * 500), _page(1, "b" * 500), _page(2, "c" * 500)])
    )
    run_id = controller.apply_transcribe(controller.preview_transcribe(document))["run_id"]

    premier = controller.read(run_id, max_chars=600)
    assert [p["index"] for p in premier["pages"]] == [0]
    assert premier["next_page"] == 1

    suite = controller.read(run_id, page_start=1, max_chars=2000)
    assert [p["index"] for p in suite["pages"]] == [1, 2]
    assert suite["next_page"] is None


def test_une_page_trop_grosse_est_rendue_quand_meme(
    controller: PdfController, document: str, cle: str
) -> None:
    """Rendre zero page en disant « trop long » ferait tourner l'agent en rond."""
    controller.transport = _transport(_corps(pages=[_page(0, "a" * 5000)]))
    run_id = controller.apply_transcribe(controller.preview_transcribe(document))["run_id"]
    assert len(controller.read(run_id, max_chars=10)["pages"]) == 1


def test_la_lecture_rend_la_confiance_de_chaque_page(
    controller: PdfController, document: str, cle: str
) -> None:
    run_id = controller.apply_transcribe(controller.preview_transcribe(document))["run_id"]
    page = controller.read(run_id)["pages"][0]
    assert page["confidence_average"] == 0.95
    assert page["confidence_minimum"] == pytest.approx(0.90)


def test_une_confiance_faible_est_commentee(
    controller: PdfController, document: str, cle: str
) -> None:
    controller.transport = _transport(_corps(pages=[_page(0, "texte", confiance=0.41)]))
    run_id = controller.apply_transcribe(controller.preview_transcribe(document))["run_id"]
    avertissements = controller.read(run_id)["warnings"]
    assert any("sous le seuil" in a for a in avertissements)


def test_sans_score_la_lecture_le_dit(
    controller: PdfController, document: str, cle: str
) -> None:
    controller.transport = _transport(_corps(pages=[_page(0, "texte", confiance=None)]))
    run_id = controller.apply_transcribe(controller.preview_transcribe(document))["run_id"]
    assert any(
        "rien ne dit ce qu'elle vaut" in a for a in controller.read(run_id)["warnings"]
    )


def test_describe_donne_la_structure(
    controller: PdfController, document: str, cle: str
) -> None:
    run_id = controller.apply_transcribe(controller.preview_transcribe(document))["run_id"]
    detail = controller.describe(run_id)
    assert detail["totals"]["pages"] == 2
    assert detail["source"]["path"] == "rapport.pdf"


def test_une_execution_inconnue(controller: PdfController) -> None:
    with pytest.raises(PdfError, match="inconnue"):
        controller.describe("20200101-000000-abcd")


# -------------------------------------------------------------------- export


def test_export_et_conservation_du_cache(
    controller: PdfController, workspace: Path, document: str, cle: str
) -> None:
    """Contrairement a l'analyse, le cache survit : il a coute de l'argent."""
    run_id = controller.apply_transcribe(controller.preview_transcribe(document))["run_id"]

    apercu = controller.preview_write(run_id, "transcription.md")
    assert "reste" in dict(apercu.details)["Cache"]
    resultat = controller.apply_write(apercu)

    assert (workspace / "transcription.md").read_text(encoding="utf-8").startswith("<!-- page 0")
    assert resultat["run_id"] == run_id
    # Toujours relisible, sans nouvel appel.
    assert controller.read(run_id)["pages"]


def test_export_refuse_un_format_inattendu(
    controller: PdfController, document: str, cle: str
) -> None:
    run_id = controller.apply_transcribe(controller.preview_transcribe(document))["run_id"]
    with pytest.raises(PathOutsideWorkspace, match="Extension"):
        controller.preview_write(run_id, "transcription.docx")


def test_le_document_assemble_marque_les_pages() -> None:
    """Une citation tiree d'une transcription doit rester localisable."""
    charge = json.loads(_corps().decode())
    pages, modele, usage, _ = mistral.parse_response(charge)
    texte = transcript.assemble(mistral.OcrResult(pages, modele, usage, 1, charge))
    assert "<!-- page 0 -->" in texte
    assert "<!-- page 1 -->" in texte


# --------------------------------------------------------------------- etat


def test_status_repond_sans_clef(
    pdf_scratch: ScratchGuard, guard: WorkspaceGuard, secrets_file: Path
) -> None:
    etat = PdfController(PdfConfig(), guard, pdf_scratch).status()
    assert etat["credential"]["configured"] is False
    # L'avertissement ne recopie pas la marche a suivre : il renvoie a l'endroit
    # ou elle vit, pour qu'il n'y en ait qu'une version.
    assert any("setup_steps" in a for a in etat["warnings"])
    assert etat["credential"]["setup_steps"]


def test_status_affiche_l_aide_de_mise_en_place(
    pdf_scratch: ScratchGuard, guard: WorkspaceGuard, secrets_file: Path
) -> None:
    """Sans clef, l'agent doit avoir de quoi renseigner l'utilisateur.

    Les etapes sont rendues meme quand la clef est en place : elles servent aussi
    a la remplacer apres une revocation.
    """
    clef = PdfController(PdfConfig(), guard, pdf_scratch).status()["credential"]
    assert clef["setup_steps"] == setup_steps()
    assert clef["console_url"] == MISTRAL_CONSOLE_URL
    etapes = " ".join(clef["setup_steps"])
    assert "pdf_set_key" in etapes
    assert "set-mistral-key" in etapes


def test_status_repond_desactive(
    pdf_scratch: ScratchGuard, guard: WorkspaceGuard, secrets_file: Path
) -> None:
    controleur = PdfController(PdfConfig(enabled=False), guard, pdf_scratch)
    assert controleur.status()["enabled"] is False
    with pytest.raises(FeatureDisabled):
        controleur.list_scratch()


def test_status_annonce_les_outils_reellement_disponibles(
    controller: PdfController, secrets_file: Path
) -> None:
    """La liste annoncee doit etre celle des outils REELLEMENT enregistres.

    Ce test comparait auparavant `available_tools` a une liste recopiee a la
    main. Elle omettait `pdf_set_key`, et le test gelait donc l'oubli au lieu de
    le detecter : `pdf_status` annoncait sept outils quand huit etaient exposes,
    et la consigne « n'annonce que ce qui figure dans ces listes » se retournait
    contre l'agent. La reference est desormais le nom passe a `@guarded()`, qui
    est la ligne qui enregistre l'outil aupres du serveur MCP.
    """
    source = (
        Path(aiw.__file__).parent / "tools" / "pdf_tools.py"
    ).read_text(encoding="utf-8")
    enregistres = set(re.findall(r'@guarded\(runtime, "(pdf_[a-z_0-9]+)"\)', source))

    annonces = controller.status()["available_tools"]
    assert set(annonces) == enregistres, (
        f"annonces mais non enregistres : {sorted(set(annonces) - enregistres)} ; "
        f"enregistres mais non annonces : {sorted(enregistres - set(annonces))}"
    )
    assert len(annonces) == len(set(annonces)), "doublon dans available_tools"
    assert annonces[0] == "pdf_status", "pdf_status doit venir en tete : c'est le point d'entree"


def test_status_nomme_le_document_de_chaque_transcription(
    controller: PdfController, document: str, cle: str
) -> None:
    controller.apply_transcribe(controller.preview_transcribe(document))
    assert controller.status()["runs"][0]["source"] == "rapport.pdf"


def test_status_signale_des_scores_coupes(
    pdf_scratch: ScratchGuard, guard: WorkspaceGuard, secrets_file: Path
) -> None:
    config = PdfConfig(confidence_scores_granularity=None)
    etat = PdfController(config, guard, pdf_scratch).status()
    assert any("rien ne dira ce qu'elles valent" in a for a in etat["warnings"])


def test_purge_previent_du_cout(controller: PdfController, document: str, cle: str) -> None:
    run_id = controller.apply_transcribe(controller.preview_transcribe(document))["run_id"]
    resultat = controller.purge_scratch(run_id)
    assert any("facture a la page" in a for a in resultat["warnings"])


# ---------------------------------------------------------------- outils MCP


async def test_les_outils_pdf_s_enregistrent(runtime: Runtime) -> None:
    noms = {tool.name for tool in await build_server(runtime).list_tools()}
    assert {
        "pdf_status",
        "pdf_transcribe",
        "pdf_describe",
        "pdf_read",
        "pdf_transcription_write",
        "pdf_scratch_list",
        "pdf_scratch_purge",
    } <= noms


async def test_pdf_status_repond(runtime: Runtime, secrets_file: Path) -> None:
    assert await build_server(runtime).call_tool("pdf_status", {})


async def test_aucun_outil_n_accepte_de_clef(runtime: Runtime) -> None:
    """`guarded()` recopie les parametres dans le journal d'audit.

    Une clef passee en parametre y resterait en clair, durablement, sans que
    personne ne l'ait voulu. La signature doit donc rendre la chose impossible.
    """
    interdits = {"api_key", "key", "token", "secret", "authorization", "credential"}
    for outil in await build_server(runtime).list_tools():
        if not outil.name.startswith("pdf_"):
            continue
        # Le SDK MCP 2.0 a renomme `inputSchema` en `input_schema` ; le paquet
        # supporte les deux, ce test doit donc les supporter aussi.
        schema = getattr(outil, "input_schema", None)
        if schema is None:
            schema = outil.inputSchema
        champs = set(schema.get("properties") or {})
        assert not (champs & interdits), f"{outil.name} accepte un secret en parametre"


async def test_l_envoi_demande_une_validation_non_memorisable(
    runtime: Runtime, workspace: Path, cle: str
) -> None:
    """Chaque document qui sort est une decision a part."""
    (workspace / "rapport.pdf").write_bytes(b"%PDF-1.7 contenu")
    runtime.pdf().transport = _transport(_corps())

    await build_server(runtime).call_tool("pdf_transcribe", {"path": "rapport.pdf"})

    demande = runtime.gate.requests[-1]  # type: ignore[attr-defined]
    assert demande.kind == KIND_PDF
    assert demande.session_key is None
    assert demande.to_payload(timeout_seconds=60, allow_session=True)["allow_session"] is False


async def test_un_refus_n_envoie_rien(config: Config, workspace: Path, cle: str) -> None:
    (workspace / "rapport.pdf").write_bytes(b"%PDF-1.7 contenu")
    runtime = Runtime(config=config, gate=DenyAllGate())
    runtime.pdf().transport = _explose

    with pytest.raises(Exception, match="approval_denied"):
        await build_server(runtime).call_tool("pdf_transcribe", {"path": "rapport.pdf"})


async def test_sans_clef_l_outil_rend_un_code_reconnaissable(
    runtime: Runtime, workspace: Path, secrets_file: Path
) -> None:
    (workspace / "rapport.pdf").write_bytes(b"%PDF-1.7 contenu")
    with pytest.raises(Exception, match="missing_credential"):
        await build_server(runtime).call_tool("pdf_transcribe", {"path": "rapport.pdf"})


# ------------------------------------------------------------- invariants


def test_le_module_de_calcul_ignore_le_runtime_et_mcp() -> None:
    """`.ai_wrapper/src/aiw/pdf/` ne connait ni Runtime, ni portail, ni MCP.

    C'est ce qui rend verifiable en revue qu'aucun document ne peut partir sans
    fenetre : le paquet n'a pas de quoi en ouvrir une.
    """
    interdits = {"mcp", "runtime", "approval", "mcp_compat"}
    fautifs: list[str] = []
    for fichier in (Path(aiw.__file__).parent / "pdf").rglob("*.py"):
        arbre = ast.parse(fichier.read_text(encoding="utf-8"), filename=str(fichier))
        for noeud in ast.walk(arbre):
            noms: list[str] = []
            if isinstance(noeud, ast.Import):
                noms = [alias.name for alias in noeud.names]
            elif isinstance(noeud, ast.ImportFrom) and noeud.module:
                noms = noeud.module.split(".")
            if interdits & set(noms):
                fautifs.append(f"{fichier.name}: {noms}")
    assert not fautifs, f"le calcul ne doit pas connaitre ces modules : {fautifs}"


def test_le_portail_n_est_appele_qu_aux_deux_gestes_sortants() -> None:
    """Deux validations, et deux seulement : l'envoi et l'ecriture.

    Le jour ou un troisieme `approve_preview` apparait ici, c'est qu'un geste de
    plus sort du temporaire, et ce test le rendra visible.
    """
    racine = Path(aiw.__file__).parent
    for fichier in sorted((racine / "pdf").rglob("*.py")):
        source = fichier.read_text(encoding="utf-8")
        assert "approve_preview" not in source, fichier.name
        assert "ApprovalRequest" not in source, fichier.name

    outils = (racine / "tools" / "pdf_tools.py").read_text(encoding="utf-8")
    assert outils.count("approve_preview(") == 2


def test_le_controleur_separe_l_apercu_de_l_application() -> None:
    for nom in ("preview_transcribe", "apply_transcribe", "preview_write", "apply_write"):
        assert hasattr(PdfController, nom)


def test_aucune_bibliotheque_pdf_n_est_importee() -> None:
    """La passerelle ne lit pas le PDF : elle le transmet.

    Le jour ou pypdf ou PyMuPDF apparait ici, c'est que quelqu'un a commence a
    lire le document localement -- et la famille ne dit plus la meme chose.
    """
    # La liste couvre desormais les bibliotheques d'**ecriture** autant que
    # celles de lecture. Sans cet elargissement, la garde protegeait six noms
    # au lieu de la classe entiere : le jour ou la famille de fabrication a
    # retenu `reportlab`, rien n'aurait empeche ce repertoire-ci de l'importer
    # aussi, et la promesse « cette famille ne lit pas le document » serait
    # tombee par une porte que personne ne surveillait.
    lourds = {
        "pypdf",
        "PyPDF2",
        "fitz",
        "pymupdf",
        "pdfplumber",
        "pdfminer",
        "reportlab",
        "pikepdf",
        "fpdf",
        "fpdf2",
        "weasyprint",
        "pydyf",
        "pdfrw",
        "borb",
    }
    fautifs: list[str] = []
    for fichier in (Path(aiw.__file__).parent / "pdf").rglob("*.py"):
        arbre = ast.parse(fichier.read_text(encoding="utf-8"), filename=str(fichier))
        for noeud in ast.walk(arbre):
            noms: list[str] = []
            if isinstance(noeud, ast.Import):
                noms = [alias.name.split(".")[0] for alias in noeud.names]
            elif isinstance(noeud, ast.ImportFrom) and noeud.module:
                noms = [noeud.module.split(".")[0]]
            if lourds & set(noms):
                fautifs.append(f"{fichier.name}: {noms}")
    assert not fautifs, f"import d'une bibliotheque PDF : {fautifs}"


def test_aiw_pdf_n_importe_pas_le_paquet_de_fabrication() -> None:
    """Les deux familles PDF ne se parlent pas, et c'est leur interet.

    `aiw/pdf/` dit « le document sort de la machine » ; `aiw/pdfdoc/` dit
    l'inverse. Un import de l'un vers l'autre ferait dependre la premiere
    promesse de la seconde, et le jour ou la fabrication tirerait une
    bibliotheque PDF, ce repertoire-ci en dependrait sans qu'aucun import
    direct ne l'avoue.

    Le sens inverse est deja couvert : `aiw/pdfdoc/` n'a aucune raison
    d'importer la transcription, et sa propre garde reseau l'empeche de faire
    sortir quoi que ce soit.
    """
    fautifs: list[str] = []
    for fichier in sorted((Path(aiw.__file__).parent / "pdf").rglob("*.py")):
        arbre = ast.parse(fichier.read_text(encoding="utf-8"), filename=str(fichier))
        for noeud in ast.walk(arbre):
            noms: list[str] = []
            if isinstance(noeud, ast.Import):
                # `import aiw.pdfdoc` ou `import aiw.pdfdoc.verify`
                noms = [alias.name for alias in noeud.names]
            elif isinstance(noeud, ast.ImportFrom) and noeud.module:
                # Absolu (`from aiw.pdfdoc import x`) comme relatif
                # (`from ..pdfdoc import x`, dont le module vaut « pdfdoc »).
                noms = [noeud.module]
            for nom in noms:
                if nom == "pdfdoc" or nom.startswith("aiw.pdfdoc") or ".pdfdoc" in nom:
                    fautifs.append(f"{fichier.name}: {nom}")

    assert not fautifs, (
        "aiw/pdf/ importe le paquet de fabrication : les deux promesses "
        f"cesseraient d'etre independantes. {fautifs}"
    )
