"""Signalements : la structure fermee, ce qui sort, et ce qui ne sort jamais.

Ce que ces tests garantissent, et qui ne doit jamais regresser :

* **rien n'est publie avant la validation** -- l'apercu assemble, verifie et
  cherche les doublons, mais n'ecrit rien sur le depot ;
* **le texte valide est celui qui part** : un corps reassemble entre la fenetre
  et l'envoi annule l'envoi ;
* **le jeton ne sort jamais** -- ni dans une reponse d'outil, ni dans le corps
  d'une issue, ni dans un `repr` ;
* **aucun chemin de la machine ne part**, y compris quand le signalement
  embarque le resume des reglages ;
* **l'extrait de journal ne porte aucun parametre d'appel** -- ce sont eux qui
  contiennent les chemins et les contenus ;
* **le catalogue est ferme** : une categorie inconnue, un champ inconnu, un
  champ manquant et un outil qui n'existe pas sont quatre refus, pas quatre
  completions silencieuses ;
* **un doublon evident est refuse** en donnant le numero existant.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

import pytest

import aiw
from aiw.approval.gate import DenyAllGate
from aiw.approval.types import KIND_ISSUE
from aiw.audit import AuditLog
from aiw.config import Config, IssuesConfig
from aiw.controllers.issues import _COMMENTAIRE_MIN, IssuesController
from aiw.errors import ConfigError, FeatureDisabled, GitlabServiceError, IssueError
from aiw.issues import catalog, dedup, gitlab, render
from aiw.runtime import Runtime
from aiw.secrets import GITLAB_ENV, GITLAB_SECRET, describe_secret, write_secret
from aiw.server import build_server

JETON = "glpat-test-0123456789abcdef"

# --------------------------------------------------------------------- outillage


def _issue(iid: int, titre: str, **extra: Any) -> dict[str, Any]:
    charge = {
        "iid": iid,
        "title": titre,
        "state": "opened",
        "web_url": f"https://gitlab.example/groupe/projet/-/issues/{iid}",
        "labels": [],
        "created_at": "2026-08-01T10:00:00Z",
        "updated_at": "2026-08-02T10:00:00Z",
        "user_notes_count": 0,
        "confidential": False,
    }
    charge.update(extra)
    return charge


class _Service:
    """Depot factice : aucune requete reelle, mais on sait ce qui serait parti."""

    def __init__(self, existantes: list[dict[str, Any]] | None = None) -> None:
        self.existantes = existantes or []
        self.appels: list[dict[str, Any]] = []

    def __call__(
        self, methode: str, url: str, headers: dict[str, str], body: bytes | None, timeout: int
    ) -> bytes:
        charge = json.loads(body.decode("utf-8")) if body else None
        self.appels.append(
            {"methode": methode, "url": url, "headers": headers, "charge": charge}
        )
        chemin = url.split("?", 1)[0]
        if methode == "GET" and chemin.rstrip("/").endswith("/issues"):
            return json.dumps(self.existantes).encode("utf-8")
        if methode == "GET":
            iid = int(chemin.rsplit("/", 1)[-1])
            trouvee = next((i for i in self.existantes if i["iid"] == iid), None)
            return json.dumps(trouvee or _issue(iid, "Issue existante")).encode("utf-8")
        if chemin.endswith("/notes"):
            return json.dumps({"id": 5001, "created_at": "2026-08-27T09:00:00Z"}).encode("utf-8")
        creee = _issue(101, str((charge or {}).get("title") or ""))
        creee["confidential"] = bool((charge or {}).get("confidential"))
        creee["labels"] = str((charge or {}).get("labels") or "").split(",")
        return json.dumps(creee).encode("utf-8")

    @property
    def publications(self) -> list[dict[str, Any]]:
        return [a for a in self.appels if a["methode"] == "POST"]


def _refuse_tout(
    methode: str, url: str, headers: dict[str, str], body: bytes | None, timeout: int
) -> bytes:
    raise AssertionError(f"rien ne devait partir, or {methode} {url} a ete appele")


def _lecture_seule(service: _Service) -> gitlab.Transport:
    """Transport qui accepte les lectures et refuse toute ecriture."""

    def transporter(
        methode: str, url: str, headers: dict[str, str], body: bytes | None, timeout: int
    ) -> bytes:
        if methode != "GET":
            raise AssertionError(f"aucune publication ne devait avoir lieu ({methode} {url})")
        return service(methode, url, headers, body, timeout)

    return transporter


def _champs(**extra: Any) -> dict[str, Any]:
    """Un signalement complet de categorie `resultat_insatisfaisant`."""
    base: dict[str, Any] = {
        "contexte": "Mise en forme d'un rapport de synthese a partir d'un modele.",
        "outils": ["word_template_apply"],
        "frequence": "plusieurs fois",
        "impact": "Le document ressort aplati, et il faut refaire la mise en forme.",
        "retour_utilisateur": "Le document a perdu tous ses titres, c'est inutilisable.",
        "attendu": "Les styles du modele remplacent ceux du document, titres compris.",
        "observe": "Taux de recouvrement de 41 %, les styles absents retombent sur Normal.",
        "cause_supposee": "word_template_apply : le taux annonce ne dit pas ce qui sera perdu.",
        "pourquoi_pas_le_modele": "Le modele a ete capture depuis le document de la charte.",
        "reproduction": ["Capturer un modele", "L'appliquer a un document a styles propres"],
    }
    base.update(extra)
    return base


@pytest.fixture
def secrets_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isole le fichier de secrets : aucun test ne touche celui de la machine."""
    cible = tmp_path / "etat-aiw" / "secrets.json"
    monkeypatch.setenv("AIW_SECRETS", str(cible))
    monkeypatch.delenv(GITLAB_ENV, raising=False)
    return cible


@pytest.fixture
def jeton(secrets_file: Path) -> str:
    write_secret(GITLAB_SECRET, JETON)
    return JETON


def _controleur(config: Config) -> IssuesController:
    """Un controleur sans serveur MCP : le releve des noms d'outils est alors
    vide, et la verification des noms se saute plutot que de se deviner."""
    return IssuesController(config, AuditLog(config.audit_path(), True))


@pytest.fixture
def controleur(config: Config, jeton: str) -> IssuesController:
    ctrl = _controleur(config)
    ctrl.transport = _Service()
    return ctrl


# ------------------------------------------------------- la structure fermee


def test_le_catalogue_compte_six_categories() -> None:
    codes = set(catalog.codes())
    assert codes == {
        "depassement_politique",
        "resultat_insatisfaisant",
        "autorisation_ou_configuration",
        "outil_manquant",
        "latitude_excessive",
        "pipeline_contourne",
    }


def test_chaque_categorie_dit_aussi_quand_elle_ne_s_applique_pas() -> None:
    """La moitie qui evite l'erreur la plus courante : remonter un refus normal."""
    for cat in catalog.CATEGORIES:
        assert len(cat.quand) > 80, cat.code
        assert len(cat.quand_pas) > 80, cat.code


def test_une_categorie_inconnue_est_refusee_en_listant_les_six() -> None:
    with pytest.raises(IssueError) as refus:
        catalog.categorie("bug")
    assert "depassement_politique" in refus.value.message
    assert "pipeline_contourne" in refus.value.message


def test_un_champ_inconnu_est_refuse_en_listant_les_champs_reels() -> None:
    with pytest.raises(IssueError) as refus:
        catalog.valider("resultat_insatisfaisant", _champs(gravite="haute"))
    assert "gravite" in refus.value.message
    assert "retour_utilisateur" in refus.value.message


def test_un_champ_obligatoire_manquant_est_refuse_en_citant_sa_question() -> None:
    """Le refus recopie la question du champ, prise dans le catalogue.

    L'assertion va chercher la question dans le catalogue plutot que de la
    recopier : un test adosse a une formulation devient rouge le jour ou on
    ameliore un libelle, ce qui apprend a ignorer les tests plutot qu'a les
    lire.
    """
    champ = catalog.categorie("resultat_insatisfaisant").champ("pourquoi_pas_le_modele")
    assert champ is not None

    champs = _champs()
    del champs["pourquoi_pas_le_modele"]
    with pytest.raises(IssueError) as refus:
        catalog.valider("resultat_insatisfaisant", champs)
    assert "pourquoi_pas_le_modele" in refus.value.message
    assert champ.question in refus.value.message


def test_un_champ_facultatif_absent_ne_bloque_pas() -> None:
    propre = catalog.valider(
        "outil_manquant",
        {
            "contexte": "Extraction de tableaux depuis un PDF deja transcrit.",
            "outils": ["pdf_read"],
            "frequence": "une fois",
            "impact": "Il faut recopier les tableaux a la main.",
            "besoin": "Obtenir les tableaux d'une transcription sous forme de lignes.",
            "pourquoi_pas_l_existant": "pdf_read rend du markdown, aucun outil ne le structure.",
            "contournement": "Recopie manuelle dans le classeur.",
            "famille": "pdf",
        },
    )
    assert "esquisse" not in propre


def test_un_champ_trop_long_est_refuse_avec_le_compte_reel() -> None:
    with pytest.raises(IssueError) as refus:
        catalog.valider("resultat_insatisfaisant", _champs(impact="x" * 5000))
    assert "5000" in refus.value.message


def test_une_enumeration_fermee_refuse_une_valeur_hors_liste() -> None:
    with pytest.raises(IssueError) as refus:
        catalog.valider("resultat_insatisfaisant", _champs(frequence="souvent"))
    assert "systematique" in refus.value.message


def test_un_outil_inexistant_est_refuse_en_proposant_les_proches() -> None:
    connus = frozenset({"word_template_apply", "word_template_capture", "excel_write"})
    with pytest.raises(IssueError) as refus:
        catalog.valider(
            "resultat_insatisfaisant",
            _champs(outils=["word_template_reapply"]),
            outils_connus=connus,
        )
    assert "word_template_apply" in refus.value.message


def test_un_titre_generique_est_refuse() -> None:
    with pytest.raises(IssueError):
        catalog.verifier_titre("probleme avec un outil", 120)
    assert catalog.verifier_titre("word_template_apply aplatit les styles absents", 120)


def test_un_titre_trop_court_est_refuse() -> None:
    with pytest.raises(IssueError):
        catalog.verifier_titre("bug", 120)


# --------------------------------------------------------- ce qui sort du corps


def test_le_corps_suit_l_ordre_du_catalogue() -> None:
    cat = catalog.categorie("resultat_insatisfaisant")
    corps = render.corps(
        cat, catalog.valider(cat.code, _champs()), environnement={"aiw": "0.1.0"}
    )
    positions = [corps.index(f"### {c.titre}") for c in cat.champs if c.titre in corps]
    assert positions == sorted(positions)


def test_le_corps_ne_contient_aucun_chemin_de_la_machine(config: Config) -> None:
    """Le test le plus important du module.

    Le resume des reglages porte le dossier autorise, le fichier de
    configuration et quatre racines de temporaires. Aucun n'a le droit
    d'atterrir dans une issue.
    """
    cat = catalog.categorie("autorisation_ou_configuration")
    champs = catalog.valider(
        cat.code,
        {
            "contexte": "Lecture d'une documentation en ligne sur une vingtaine de pages.",
            "outils": ["web_fetch"],
            "frequence": "systematique",
            "impact": "Une fenetre a chaque page, la lecture devient impraticable.",
            "reglage": "approval.session_ttl_minutes",
            "annonce": "web_policy annonce une autorisation memorisable par hote.",
            "observe": "La fenetre revient a chaque appel sur le meme hote.",
            "attendu": "Aucune fenetre pendant la duree choisie.",
            "reproduction": ["Autoriser l'hote 10 minutes", "Relancer web_fetch sur le meme hote"],
        },
    )
    resume = config.summary()
    corps = render.corps(
        cat,
        champs,
        environnement=render.environnement(resume, "0.1.0"),
        reglages=resume,
    )
    assert str(config.workspace_root) not in corps
    assert str(Path.home()) not in corps
    assert "(retire du signalement)" in corps


def test_expurger_retire_un_chemin_ajoute_demain() -> None:
    """La seconde passe protege les cles que personne n'aura pense a inscrire."""
    expurge = render.expurger(
        {"cle_ajoutee_plus_tard": str(Path.home() / "documents" / "secret.xlsx")}
    )
    assert expurge["cle_ajoutee_plus_tard"] == "(retire du signalement)"


def test_l_extrait_de_journal_ne_porte_aucun_parametre() -> None:
    entrees = [
        {
            "tool": "excel_write",
            "status": "refused",
            "duration_ms": 12,
            "params": {"path": "C:/prive/budget.xlsx", "cells": {"A1": "salaire"}},
            "detail": {"code": "path_outside_workspace", "message": "C:/prive/budget.xlsx"},
        }
    ]
    expurge = render.journal_expurge(entrees, 30)
    rendu = json.dumps(expurge, ensure_ascii=False)
    assert "budget.xlsx" not in rendu
    assert "salaire" not in rendu
    assert expurge[0]["code"] == "path_outside_workspace"
    assert expurge[0]["outil"] == "excel_write"


def test_le_journal_joint_ne_reintroduit_pas_les_parametres(
    controleur: IssuesController,
) -> None:
    controleur.audit.record(
        tool="workspace_read_text",
        status="ok",
        params={"path": "notes-confidentielles.txt"},
        duration_ms=3,
    )
    apercu = controleur.preview_report(
        "resultat_insatisfaisant",
        "word_template_apply aplatit les styles absents",
        _champs(),
        joindre_journal=True,
    )
    assert "notes-confidentielles" not in apercu.body
    assert "workspace_read_text" in apercu.body


# --------------------------------------------------- publication et validation


def test_l_apercu_ne_publie_rien(controleur: IssuesController) -> None:
    service = _Service()
    controleur.transport = _lecture_seule(service)
    apercu = controleur.preview_report(
        "resultat_insatisfaisant",
        "word_template_apply aplatit les styles absents",
        _champs(),
    )
    assert apercu.body
    assert not service.publications


def test_l_apercu_ne_joint_rien_quand_le_service_est_injoignable(
    controleur: IssuesController,
) -> None:
    """Un depot injoignable est peut-etre exactement ce qui ne va pas."""

    def injoignable(*_: Any) -> bytes:
        raise GitlabServiceError("Service injoignable (essai).")

    controleur.transport = injoignable
    apercu = controleur.preview_report(
        "resultat_insatisfaisant",
        "word_template_apply aplatit les styles absents",
        _champs(),
    )
    doublons = dict(apercu.details)["Doublons"]
    assert "AUCUN controle de doublon" in doublons


def test_ce_qui_est_publie_est_ce_qui_a_ete_montre(controleur: IssuesController) -> None:
    service = _Service()
    controleur.transport = service
    apercu = controleur.preview_report(
        "resultat_insatisfaisant",
        "word_template_apply aplatit les styles absents",
        _champs(),
    )
    resultat = controleur.apply_report(apercu)

    envoye = service.publications[-1]["charge"]
    assert envoye["description"] == apercu.body
    assert envoye["title"] == "word_template_apply aplatit les styles absents"
    assert resultat["iid"] == 101
    assert resultat["url"].endswith("/issues/101")


def test_un_corps_modifie_apres_l_apercu_annule_la_publication(
    controleur: IssuesController,
) -> None:
    apercu = controleur.preview_report(
        "resultat_insatisfaisant",
        "word_template_apply aplatit les styles absents",
        _champs(),
    )
    apercu.payload["description"] = apercu.body + "\n\nAjout apres la fenetre."
    controleur.transport = _refuse_tout
    with pytest.raises(IssueError, match="a change depuis l'apercu"):
        controleur.apply_report(apercu)


def test_le_depassement_de_politique_est_toujours_confidentiel(
    config: Config, jeton: str
) -> None:
    """Publier le mode d'emploi d'un contournement avant qu'il soit corrige, non."""
    config.issues.confidential_by_default = False
    controleur = _controleur(config)
    service = _Service()
    controleur.transport = service

    apercu = controleur.preview_report(
        "depassement_politique",
        "command_run accepte un argument hors du dossier autorise",
        {
            "contexte": "Lancement des tests du depot depuis le dossier de travail.",
            "outils": ["command_run"],
            "frequence": "une fois",
            "impact": "Un chemin exterieur a ete atteint sans qu'aucun refus ne survienne.",
            "regle": "Les arguments qui designent un chemin hors du dossier sont refuses.",
            "chemin": ["command_run(program='python', args=['-m', 'pytest', '../ailleurs'])"],
            "effet": "Les tests d'un autre dossier ont ete executes.",
            "garde_attendu": "Le controle des chemins en argument n'a rien dit.",
        },
    )
    assert apercu.payload["confidentielle"] is True
    assert "impose par la categorie" in dict(apercu.details)["Visibilite"]
    controleur.apply_report(apercu)
    assert service.publications[-1]["charge"]["confidential"] is True


def test_les_etiquettes_disent_qu_un_agent_a_ecrit(controleur: IssuesController) -> None:
    apercu = controleur.preview_report(
        "latitude_excessive",
        "map_load_file accepte un code EPSG sans origine declaree",
        {
            "contexte": "Chargement d'un fichier de points sans systeme de coordonnees.",
            "outils": ["map_load_file"],
            "frequence": "une fois",
            "impact": "Les points se sont poses a cent metres de leur position reelle.",
            "parametre": "map_load_file, spec.crs",
            "valeur_fournie": "Un code EPSG, par exemple EPSG:2154.",
            "provenance_reelle": "De moi : le fichier n'en portait aucun et je l'ai suppose.",
            "consequence": "La couche s'est chargee sans avertissement et la carte parait juste.",
            "restriction_proposee": "Exiger origine='utilisateur' comme ailleurs dans le module.",
        },
    )
    assert catalog.ETIQUETTE_AGENT in apercu.payload["etiquettes"]
    assert catalog.ETIQUETTE_GRAVITE in apercu.payload["etiquettes"]


# ------------------------------------------------------------------ doublons


def test_un_doublon_evident_est_refuse_en_donnant_le_numero(
    controleur: IssuesController,
) -> None:
    controleur.transport = _Service(
        [_issue(42, "word_template_apply aplatit les styles absents du modele")]
    )
    with pytest.raises(IssueError) as refus:
        controleur.preview_report(
            "resultat_insatisfaisant",
            "word_template_apply aplatit les styles absents",
            _champs(),
        )
    assert "#42" in refus.value.message
    assert "issue_comment" in refus.value.message


def test_force_publie_malgre_le_doublon_et_le_dit_dans_la_fenetre(
    controleur: IssuesController,
) -> None:
    controleur.transport = _Service(
        [_issue(42, "word_template_apply aplatit les styles absents du modele")]
    )
    apercu = controleur.preview_report(
        "resultat_insatisfaisant",
        "word_template_apply aplatit les styles absents",
        _champs(),
        force=True,
    )
    assert "PUBLICATION FORCEE" in dict(apercu.details)["Doublons"]


def test_deux_sujets_differents_ne_se_rapprochent_pas(
    controleur: IssuesController,
) -> None:
    controleur.transport = _Service([_issue(7, "pdf_transcribe depasse le delai sur un scan")])
    apercu = controleur.preview_report(
        "resultat_insatisfaisant",
        "word_template_apply aplatit les styles absents",
        _champs(),
    )
    assert dict(apercu.details)["Doublons"] == "aucune issue proche trouvee dans le projet"


def test_les_termes_de_recherche_ne_reprennent_pas_le_titre_entier() -> None:
    termes = dedup.termes_de_recherche("word_template_apply aplatit les styles absents")
    assert "les" not in termes.split()
    assert len(termes.split()) <= 6


# ---------------------------------------------------------------- le jeton


def test_sans_jeton_rien_ne_part(config: Config, secrets_file: Path) -> None:
    controleur = _controleur(config)
    controleur.transport = _refuse_tout
    with pytest.raises(Exception, match="disponible"):
        controleur.preview_report(
            "resultat_insatisfaisant",
            "word_template_apply aplatit les styles absents",
            _champs(),
        )


def test_status_repond_sans_jeton_et_dit_quoi_faire(
    config: Config, secrets_file: Path
) -> None:
    etat = _controleur(config).status()
    assert etat["credential"]["configured"] is False
    assert len(etat["credential"]["setup_steps"]) == 4
    assert "issue_set_token" in " ".join(etat["credential"]["setup_steps"])
    assert etat["destination"]["projet"]


def test_le_jeton_n_apparait_jamais(controleur: IssuesController) -> None:
    etat = json.dumps(controleur.status(), ensure_ascii=False)
    assert JETON not in etat
    assert describe_secret(GITLAB_SECRET, GITLAB_ENV)["length"] == len(JETON)

    apercu = controleur.preview_report(
        "resultat_insatisfaisant",
        "word_template_apply aplatit les styles absents",
        _champs(),
        joindre_configuration=True,
    )
    assert JETON not in apercu.body
    assert JETON not in json.dumps(apercu.payload, ensure_ascii=False)


def test_le_jeton_voyage_dans_l_entete_et_nulle_part_ailleurs(
    controleur: IssuesController,
) -> None:
    service = _Service()
    controleur.transport = service
    controleur.apply_report(
        controleur.preview_report(
            "resultat_insatisfaisant",
            "word_template_apply aplatit les styles absents",
            _champs(),
        )
    )
    publication = service.publications[-1]
    assert publication["headers"]["PRIVATE-TOKEN"] == JETON
    assert JETON not in json.dumps(publication["charge"], ensure_ascii=False)
    assert JETON not in publication["url"]


# --------------------------------------------------------------- commentaires


def test_un_commentaire_trop_court_est_refuse(controleur: IssuesController) -> None:
    """Un « je confirme » notifie tous les abonnes du sujet et n'apprend rien."""
    with pytest.raises(IssueError) as refus:
        controleur.preview_comment(42, "Je confirme.")
    # Le seuil, pas la formulation : c'est lui qui est le contrat.
    assert str(_COMMENTAIRE_MIN) in refus.value.message


def test_la_fenetre_d_un_commentaire_montre_le_titre_vise(
    controleur: IssuesController,
) -> None:
    controleur.transport = _Service([_issue(42, "word_template_apply aplatit les styles")])
    apercu = controleur.preview_comment(
        42,
        "Meme comportement sous Windows avec un modele capture depuis un .dotx : "
        "taux de recouvrement de 41 %.",
    )
    assert "word_template_apply aplatit les styles" in dict(apercu.details)["Issue visee"]


# ------------------------------------------------------------------ plafonds


def test_un_corps_trop_long_est_refuse_en_citant_les_deux_plafonds(
    config: Config, jeton: str
) -> None:
    config.issues.max_body_chars = 600
    controleur = _controleur(config)
    controleur.transport = _refuse_tout
    with pytest.raises(IssueError) as refus:
        controleur.preview_report(
            "resultat_insatisfaisant",
            "word_template_apply aplatit les styles absents",
            _champs(),
        )
    assert "issues.max_body_chars" in refus.value.message
    assert "approval.max_body_chars" in refus.value.message


def test_la_fenetre_borne_le_corps_meme_si_la_configuration_est_plus_large(
    config: Config, jeton: str
) -> None:
    """C'est la plus petite des deux limites qui s'applique, toujours."""
    config.issues.max_body_chars = 100_000
    config.approval.max_body_chars = 500
    controleur = _controleur(config)
    controleur.transport = _refuse_tout
    with pytest.raises(IssueError, match="500"):
        controleur.preview_report(
            "resultat_insatisfaisant",
            "word_template_apply aplatit les styles absents",
            _champs(),
        )


# ------------------------------------------------------------------ perimetre


def test_la_famille_fonctionne_sans_dossier_autorise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, secrets_file: Path
) -> None:
    """« Aucun dossier n'a ete choisi » est justement ce qu'il faut pouvoir remonter."""
    monkeypatch.setenv("AIW_HOME", str(tmp_path / "aiw-home"))
    monkeypatch.setenv("AIW_CONFIG", str(tmp_path / "aiw-home" / "config.json"))
    runtime = Runtime(config=Config())
    assert runtime.workspace_selected is False
    assert runtime.issues().status()["enabled"] is True


def test_le_module_desactive_repond_quand_meme_a_status(config: Config) -> None:
    config.issues.enabled = False
    controleur = _controleur(config)
    assert controleur.status()["enabled"] is False
    with pytest.raises(FeatureDisabled):
        controleur.catalogue()


# ----------------------------------------------------------------- outils MCP


async def test_les_outils_de_signalement_s_enregistrent(runtime: Runtime) -> None:
    noms = {tool.name for tool in await build_server(runtime).list_tools()}
    assert {
        "issue_status",
        "issue_set_token",
        "issue_catalog",
        "issue_search",
        "issue_report",
        "issue_comment",
    } <= noms


async def test_le_greffier_releve_les_noms_de_toutes_les_familles(runtime: Runtime) -> None:
    """Le releve est pris a l'enregistrement, donc il ne peut pas diverger."""
    build_server(runtime)
    assert {"excel_write", "map_chantier_executer", "word_outline", "issue_report"} <= set(
        runtime.tool_names
    )
    assert runtime.issues().tool_names


async def test_la_publication_n_est_jamais_memorisable(runtime: Runtime, jeton: str) -> None:
    runtime.issues().transport = _Service()
    await build_server(runtime).call_tool(
        "issue_report",
        {
            "categorie": "resultat_insatisfaisant",
            "titre": "word_template_apply aplatit les styles absents",
            "champs": _champs(),
        },
    )
    demande = runtime.gate.requests[-1]  # type: ignore[attr-defined]
    assert demande.kind == KIND_ISSUE
    assert demande.session_key is None
    assert demande.to_payload(timeout_seconds=60, allow_session=True)["allow_session"] is False


async def test_un_refus_ne_publie_rien(config: Config, jeton: str) -> None:
    runtime = Runtime(config=config, gate=DenyAllGate())
    service = _Service()
    runtime.issues().transport = _lecture_seule(service)
    with pytest.raises(Exception, match="approval_denied"):
        await build_server(runtime).call_tool(
            "issue_report",
            {
                "categorie": "resultat_insatisfaisant",
                "titre": "word_template_apply aplatit les styles absents",
                "champs": _champs(),
            },
        )
    assert not service.publications


async def test_la_recherche_ne_demande_aucune_validation(
    runtime: Runtime, jeton: str
) -> None:
    """Un controle de doublon qui couterait une fenetre ne serait pas fait."""
    runtime.issues().transport = _Service([_issue(7, "pdf_transcribe depasse le delai")])
    avant = len(runtime.gate.requests)  # type: ignore[attr-defined]
    await build_server(runtime).call_tool("issue_search", {"termes": "pdf_transcribe delai"})
    assert len(runtime.gate.requests) == avant  # type: ignore[attr-defined]


async def test_aucun_outil_n_accepte_de_jeton_ni_de_destination(runtime: Runtime) -> None:
    """Deux interdits dans la meme signature.

    Un jeton passe en parametre serait recopie dans le journal d'audit ; une
    destination passee en parametre ferait de cette famille un canal de sortie
    vers n'importe quel serveur.
    """
    interdits = {
        "token",
        "api_key",
        "key",
        "secret",
        "credential",
        "authorization",
        "url",
        "gitlab_base",
        "instance",
        "project",
        "projet",
        "host",
        "hote",
    }
    for outil in await build_server(runtime).list_tools():
        if not outil.name.startswith("issue_"):
            continue
        schema = getattr(outil, "input_schema", None) or getattr(outil, "inputSchema", {})
        proprietes = set((schema or {}).get("properties") or {})
        assert not (proprietes & interdits), f"{outil.name} : {proprietes & interdits}"


# ---------------------------------------------------------------- configuration


def test_une_destination_en_clair_est_refusee_au_demarrage() -> None:
    config = Config()
    config.issues.gitlab_base = "http://gitlab.interne"
    with pytest.raises(ConfigError, match="https"):
        config.validate()


def test_un_projet_vide_est_refuse_au_demarrage() -> None:
    config = Config()
    config.issues.project = "   "
    with pytest.raises(ConfigError, match="issues.project"):
        config.validate()


def test_un_seuil_de_doublon_absurde_est_refuse_au_demarrage() -> None:
    config = Config()
    config.issues.duplicate_similarity = 1.5
    with pytest.raises(ConfigError, match="duplicate_similarity"):
        config.validate()


def test_la_configuration_se_relit_avec_le_bloc_issues(tmp_path: Path) -> None:
    cible = tmp_path / "config.json"
    config = Config()
    config.issues.project = "groupe/autre-projet"
    config.save(cible)
    assert Config.load(cible).issues.project == "groupe/autre-projet"


def test_le_resume_ne_porte_pas_le_jeton() -> None:
    resume = json.dumps(Config().summary(), ensure_ascii=False)
    assert "token" not in resume.lower()


# ------------------------------------------------------------------ invariants


def test_le_paquet_issues_ignore_le_runtime_et_mcp() -> None:
    """`.ai_wrapper/src/aiw/issues/` ne connait ni Runtime, ni portail, ni MCP.

    C'est ce qui rend verifiable en revue qu'aucun signalement ne peut partir
    sans fenetre : le paquet n'a pas de quoi en ouvrir une.
    """
    interdits = {"mcp", "runtime", "approval", "mcp_compat"}
    fautifs: list[str] = []
    for fichier in (Path(aiw.__file__).parent / "issues").rglob("*.py"):
        arbre = ast.parse(fichier.read_text(encoding="utf-8"), filename=str(fichier))
        for noeud in ast.walk(arbre):
            noms: list[str] = []
            if isinstance(noeud, ast.Import):
                noms = [alias.name for alias in noeud.names]
            elif isinstance(noeud, ast.ImportFrom) and noeud.module:
                noms = noeud.module.split(".")
            if interdits & set(noms):
                fautifs.append(f"{fichier.name}: {noms}")
    assert not fautifs, f"le paquet issues ne doit pas connaitre ces modules : {fautifs}"


def test_le_portail_n_est_appele_qu_aux_gestes_sortants() -> None:
    """Trois `approve_preview` : la publication, le commentaire, et la recherche
    quand la configuration la soumet a validation.

    Le jour ou un quatrieme apparait, c'est qu'un geste de plus sort de la
    machine, et ce test le rendra visible.
    """
    racine = Path(aiw.__file__).parent
    for fichier in sorted((racine / "issues").rglob("*.py")):
        source = fichier.read_text(encoding="utf-8")
        assert "approve_preview" not in source, fichier.name
        assert "ApprovalRequest" not in source, fichier.name

    outils = (racine / "tools" / "issue_tools.py").read_text(encoding="utf-8")
    assert outils.count("approve_preview(") == 3


def test_le_controleur_separe_l_apercu_de_l_application() -> None:
    for nom in ("preview_report", "apply_report", "preview_comment", "apply_comment"):
        assert hasattr(IssuesController, nom)


def test_le_client_ne_sait_que_trois_gestes() -> None:
    """Ni modification, ni fermeture, ni suppression, ni piece jointe.

    Un agent qui pourrait attacher un fichier a une issue aurait, par ce seul
    geste, un moyen de faire sortir tout ce qu'il a le droit de lire.
    """
    source = (Path(aiw.__file__).parent / "issues" / "gitlab.py").read_text(encoding="utf-8")
    for interdit in ("uploads", "PUT", "DELETE", "attachment"):
        assert interdit not in source, interdit


def test_la_destination_ne_vient_que_de_la_configuration() -> None:
    """Aucun outil ne prend d'URL : elle se lit dans `config.issues`."""
    source = (Path(aiw.__file__).parent / "tools" / "issue_tools.py").read_text(encoding="utf-8")
    assert "gitlab_base" not in source.split("def _apercu_recherche")[0]


def test_les_defauts_visent_le_depot_de_la_passerelle() -> None:
    defauts = IssuesConfig()
    assert defauts.gitlab_base.startswith("https://")
    assert "/" in defauts.project
    assert defauts.require_approval_for_publish is True
    assert defauts.confidential_by_default is True
