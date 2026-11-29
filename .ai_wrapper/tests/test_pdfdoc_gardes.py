"""Les gardes de la famille `pdfdoc_*`, ecrites avant le reste du module.

Elles sont quatre, et elles ne se valent pas : deux tiennent par la **forme des
outils**, deux par le **resultat produit**. Une consigne en langage naturel se
contourne ; une signature qui n'a pas le parametre, non -- et un fichier qui ne
contient pas la cle, non plus.

Ce fichier porte les gardes n°2 (octets produits) et n°3 (reseau). La garde n°1
(schemas MCP) vit avec les outils qu'elle inspecte, et la n°4 (portabilite) avec
le banc qui rend les documents : une garde qui n'a rien a inspecter est une
garde qu'on croit avoir.
"""

from __future__ import annotations

import ast
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

import aiw
from aiw.pdfdoc.bench import chromium_complet_status, moteurs
from aiw.pdfdoc.verify import CLES_BANNIES, cles_bannies_dans_les_octets, controler
from aiw.runtime import Runtime
from aiw.server import build_server
from aiw.tools.pdfdoc_tools import AVAILABLE_TOOLS

#: Bibliotheques par lesquelles quelque chose pourrait sortir de la machine.
#: `urllib` y figure entier plutot que `urllib.request` seul : le test ne garde
#: que le premier segment d'un import, et viser le sous-module laisserait passer
#: `import urllib.request` sous une autre forme.
RESEAU = {"httpx", "requests", "urllib", "socket", "http", "ftplib", "telnetlib", "asyncio"}

#: `asyncio` merite son mot : il n'ouvre pas de connexion a lui seul, mais il
#: est le vehicule habituel d'un client reseau, et ce paquet n'a aucune raison
#: d'etre asynchrone. L'y interdire coute zero et ferme une porte d'avance.

RACINE_PDFDOC = Path(aiw.__file__).parent / "pdfdoc"


def _modules_nommes(fichier: Path) -> set[str]:
    """Premier segment de chaque module importe par un fichier, imports relatifs exclus."""
    arbre = ast.parse(fichier.read_text(encoding="utf-8"), filename=str(fichier))
    noms: set[str] = set()
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Import):
            noms |= {alias.name.split(".")[0] for alias in noeud.names}
        elif isinstance(noeud, ast.ImportFrom) and noeud.module and noeud.level == 0:
            noms.add(noeud.module.split(".")[0])
    return noms


def test_le_paquet_ne_nomme_aucune_bibliotheque_reseau() -> None:
    """Garde n°3 : la symetrique de celle qui tient `aiw/pdf/` a l'ecart.

    `aiw/pdf/` promet de ne pas lire le document ; ce paquet-ci promet de ne
    rien faire sortir. Les deux promesses sont opposees et tiennent par le meme
    moyen : un parcours d'arbre syntaxique qui echoue sur un nom, pas une phrase
    dans une docstring.
    """
    fichiers = sorted(RACINE_PDFDOC.rglob("*.py"))
    assert fichiers, "aucun fichier sous aiw/pdfdoc/ : ce test n'a rien verifie."

    fautifs: list[str] = []
    for fichier in fichiers:
        interdits = RESEAU & _modules_nommes(fichier)
        if interdits:
            fautifs.append(f"{fichier.name}: {sorted(interdits)}")

    assert not fautifs, (
        "ce module ne joint jamais le reseau, et c'est ce qui le distingue de "
        f"la famille de transcription : {fautifs}"
    )


def test_la_liste_des_cles_bannies_couvre_les_trois_familles_d_interdits() -> None:
    """Garde n°2, premier volet : la liste elle-meme, et son exhaustivite.

    Un test qui relit les octets ne vaut que ce que vaut la liste qu'il cherche.
    Celle-ci est verrouillee ici pour qu'un retrait soit un geste visible en
    revue, jamais un oubli.
    """
    attendues = {
        "/JavaScript",
        "/JS",
        "/AA",
        "/SubmitForm",
        "/Launch",
        "/GoToR",
        "/XFA",
        "/RichMedia",
        "/NeedAppearances",
    }
    assert set(CLES_BANNIES) == attendues, (
        "la liste des cles bannies a change. Un retrait doit etre justifie : "
        "chacune ferme du code execute chez le destinataire, une action "
        "sortante, un format que seul Acrobat rend, ou un champ vide chez qui "
        "recoit le document."
    )


def test_une_cle_bannie_est_trouvee_dans_les_octets() -> None:
    """Garde n°2, deuxieme volet : le balayage voit ce qu'il doit voir."""
    octets = b"<< /Type /Catalog /AcroForm << /NeedAppearances true >> >>"
    assert cles_bannies_dans_les_octets(octets) == ["/NeedAppearances"]

    action = b"<< /S /SubmitForm /F (https://exemple.test/collecte) >>"
    assert cles_bannies_dans_les_octets(action) == ["/SubmitForm"]


def test_un_nom_voisin_ne_declenche_pas_la_garde() -> None:
    """Garde n°2, troisieme volet : pas de faux positif sur un nom voisin.

    `/AA` ne doit pas se declencher sur `/AAPL_Quelquechose`. Un test qui crie
    au loup finit desactive, et c'est ainsi qu'une garde meurt -- on ne la
    contourne pas, on cesse de la croire.
    """
    assert cles_bannies_dans_les_octets(b"<< /AAPL_Extension 1 /JSName (x) >>") == []


def test_le_controle_dit_toujours_sous_quel_regime_il_a_parle() -> None:
    """Garde n°2, quatrieme volet : jamais un booleen seul.

    « Conforme » sans son regime laisserait croire que tout a ete regarde. Le
    balayage brut ne voit pas dans un flux d'objets compresse, et cette reserve
    doit voyager avec le resultat.
    """
    rapport = controler(b"%PDF-1.7\n<< /Type /Catalog >>\n")
    assert rapport["conforme"] is True
    assert rapport["cles_bannies"] == []
    assert rapport["regime"] in {"octets", "structure"}
    assert isinstance(rapport["reserve"], str) and rapport["reserve"]


def test_le_controle_refuse_un_document_porteur_d_une_cle_bannie() -> None:
    """Garde n°2, cinquieme volet : le rapport nomme la cle, il ne compte pas."""
    rapport = controler(b"%PDF-1.7\n<< /OpenAction << /S /JavaScript /JS (app.alert) >> >>\n")
    assert rapport["conforme"] is False
    assert rapport["cles_bannies"] == ["/JS", "/JavaScript"]


# --------------------------------------------------------------- garde n°1 : schemas MCP

#: Noms de parametre par lesquels du code, une action ou une adresse de
#: soumission pourraient entrer. La garde porte sur la **forme des outils** :
#: une consigne se contourne, une signature qui n'a pas le parametre, non.
NOMS_INTERDITS = {
    "js",
    "javascript",
    "script",
    "code",
    "action",
    "actions",
    "submit",
    "submit_url",
    "submiturl",
    "url_de_soumission",
    "xfa",
    "needappearances",
    "need_appearances",
    "openaction",
    "open_action",
    "launch",
    "aa",
}

#: Aucune structure libre n'est admise dans cette famille -- pas d'exception,
#: contrairement a la cartographie qui en tolere cinq. C'est un choix : le
#: module est neuf, et une liste blanche vide est la seule qui ne s'allonge pas.
STRUCTURES_AUTORISEES: frozenset[str] = frozenset()


def _schema(outil: Any) -> dict[str, Any]:
    """Schema JSON d'un outil, quelle que soit la generation du SDK MCP.

    **L'attribut est `input_schema` en serpent** ; la forme camel n'est qu'un
    alias de serialisation du modele. Un `getattr(outil, "inputSchema", {})` ne
    leverait pas : il rendrait `{}`, et la garde inspecterait le vide en se
    declarant satisfaite. On lit donc le bon attribut, et on retombe sur la
    forme camel **sans valeur par defaut** -- une absence doit lever, pas se
    taire.
    """
    schema = getattr(outil, "input_schema", None)
    if schema is None:
        schema = outil.inputSchema
    return schema


def _noms_de_champs(noeud: Any) -> Iterator[str]:
    """Tous les noms de champs du schema, imbrications et `$defs` compris."""
    if isinstance(noeud, dict):
        for cle, valeur in noeud.items():
            if cle == "properties" and isinstance(valeur, dict):
                yield from valeur
            yield from _noms_de_champs(valeur)
    elif isinstance(noeud, list):
        for element in noeud:
            yield from _noms_de_champs(element)


def _branches(prop: dict[str, Any]) -> list[dict[str, Any]]:
    """Variantes d'un schema de parametre, `anyOf` d'un type optionnel compris."""
    branches = [prop]
    for cle in ("anyOf", "oneOf", "allOf"):
        for variante in prop.get(cle) or []:
            if isinstance(variante, dict):
                branches.extend(_branches(variante))
    return branches


def _est_structure_libre(prop: dict[str, Any]) -> bool:
    """Vrai si le parametre accepte un objet ou une liste sans schema contraint."""
    for branche in _branches(prop):
        if branche.get("$ref"):
            continue
        type_ = branche.get("type")
        if type_ == "object":
            contraint = bool(branche.get("properties")) or isinstance(
                branche.get("additionalProperties"), dict
            )
            if not contraint:
                return True
        if type_ == "array":
            items = branche.get("items")
            if not isinstance(items, dict) or not (items.get("type") or items.get("$ref")):
                return True
            if _est_structure_libre(items):
                return True
    return False


async def test_la_garde_des_schemas_lit_reellement_les_schemas(runtime: Runtime) -> None:
    """Le garde-fou a deux etages, et il vient d'un vrai accident.

    Une garde d'introspection peut **passer au vert en n'inspectant rien** : il
    suffit que l'attribut lu n'existe pas et qu'un `getattr` avec valeur par
    defaut rende un dictionnaire vide. Le test parcourt alors zero champ et se
    declare satisfait -- et personne ne le remarque, puisqu'il est vert.

    D'ou deux etages, verifies sur **toute** l'instance et non sur la seule
    famille : au moins dix outils, et au moins dix schemas portant reellement
    des proprietes. Le premier prouve que les outils sont la, le second que
    l'extraction les lit.
    """
    outils = await build_server(runtime).list_tools()
    assert len(outils) >= 10, f"{len(outils)} outils : l'instance n'est pas peuplee."

    porteurs = [o for o in outils if (_schema(o).get("properties") or {})]
    assert len(porteurs) >= 10, (
        f"{len(porteurs)} schemas porteurs de proprietes sur {len(outils)} outils : "
        "l'extraction ne lit plus les schemas, la garde ne mesure donc plus rien."
    )


async def test_aucun_outil_pdfdoc_n_accepte_de_code_ni_d_action(runtime: Runtime) -> None:
    """Garde n°1 : la moitie de la regle qui tient par la forme des outils.

    Un PDF interactif est un programme autant qu'un document. Ce test echoue le
    jour ou quelqu'un ajoute « juste pour depanner » un petit script de calcul,
    une adresse de soumission, ou une structure libre par laquelle un
    dictionnaire PDF brut entrerait.
    """
    outils = [t for t in await build_server(runtime).list_tools() if t.name.startswith("pdfdoc_")]
    assert outils, "aucun outil pdfdoc_* enregistre : ce test n'a rien verifie."

    fautes: list[str] = []
    for outil in outils:
        schema = _schema(outil)
        for nom in _noms_de_champs(schema):
            if nom.lower().replace("-", "_") in NOMS_INTERDITS:
                fautes.append(
                    f"{outil.name} : le champ '{nom}' ferait entrer du code, une action "
                    "ou une adresse de soumission dans un document."
                )
        for nom, prop in (schema.get("properties") or {}).items():
            if nom in STRUCTURES_AUTORISEES or not isinstance(prop, dict):
                continue
            if _est_structure_libre(prop):
                fautes.append(
                    f"{outil.name} : le parametre '{nom}' accepte un objet ou une liste "
                    "sans schema contraint ; une structure PDF brute y passerait."
                )

    assert not fautes, "interdits de la fabrication de PDF franchis :\n" + "\n".join(fautes)


async def test_l_etat_annonce_les_outils_reellement_exposes(runtime: Runtime) -> None:
    """Un outil annonce mais absent pousse un modele a inventer un appel.

    Et l'inverse -- un outil expose mais tu -- le laisse ignorer une capacite
    qui existe. Les deux listes doivent coincider exactement.
    """
    exposes = {
        t.name for t in await build_server(runtime).list_tools() if t.name.startswith("pdfdoc_")
    }
    assert exposes == set(AVAILABLE_TOOLS), (
        f"annonces par pdfdoc_status : {sorted(AVAILABLE_TOOLS)} ; "
        f"reellement exposes : {sorted(exposes)}"
    )
    assert AVAILABLE_TOOLS[0] == "pdfdoc_status", (
        "l'outil d'etat vient en tete de la liste, comme dans les quatre autres "
        "familles a temporaire : c'est le premier a appeler."
    )


# ------------------------------------------------------- garde n°4 : portabilite

def test_le_banc_refuse_la_coquille_headless(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Garde n°4, premier volet : l'angle mort qui ferait passer le banc a vide.

    **La visionneuse PDF de Chrome n'est pas dans le moteur : c'est une
    extension interne de Chromium.** Or `playwright install chromium` peut ne
    poser que la coquille headless, qui enrobe le module `//content` et ne
    contient pas `//chrome`. Un banc lance dessus ouvre quelque chose, capture
    une image, et **ne constate rien** : il fabrique une preuve de portabilite
    qui n'en est pas une, et elle est verte.

    Ce motif est ecrit ici plutot que dans un commentaire de code parce que
    c'est exactement le genre de raison qu'on perd et qu'on repaie : quelqu'un
    verra un jour une sonde « trop stricte » et l'alignera sur celle des
    figures, qui accepte les deux binaires **et qui a raison** de le faire.
    """
    registre = tmp_path / "navigateurs"
    (registre / "chromium_headless_shell-1200").mkdir(parents=True)
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(registre))

    etat = chromium_complet_status()
    assert etat["disponible"] is False, (
        "la coquille headless a ete prise pour le build complet : le banc "
        "capturerait des images sans jamais ouvrir la visionneuse PDF."
    )
    assert etat["coquille_seule"] is True
    assert etat["commande"] == "python -m playwright install chromium"


def test_le_banc_reconnait_le_chromium_complet(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Garde n°4, deuxieme volet : la sonde ne refuse pas tout non plus.

    Une sonde qui ne dirait jamais oui serait aussi inutile qu'une sonde qui
    dit toujours oui -- et beaucoup plus facile a ecrire par accident.
    """
    registre = tmp_path / "navigateurs"
    (registre / "chromium-1234").mkdir(parents=True)
    (registre / "chromium_headless_shell-1234").mkdir()
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(registre))

    etat = chromium_complet_status()
    assert etat["disponible"] is True
    assert etat["versions"] == ["chromium-1234"]
    assert etat["coquille_seule"] is False
    assert etat["commande"] is None


def test_le_banc_declare_les_moteurs_manquants(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Garde n°4, troisieme volet : un moteur absent se **declare**, il ne disparait pas.

    C'est l'exigence du §9 du lot : « si PDF.js n'est pas atteignable, le test
    le declare au lieu de disparaitre -- un test qui s'ignore en silence est un
    test qu'on croit avoir ». Le banc rend donc une entree **par moteur
    automatisable**, presente ou non, avec la commande a lancer quand il manque.
    """
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(tmp_path / "vide"))

    etat = moteurs()
    automatisables = etat["automatisables"]
    assert isinstance(automatisables, list)
    assert len(automatisables) == 2, "un moteur automatisable a disparu de la declaration"
    for moteur in automatisables:
        assert moteur["disponible"] is False
        assert moteur["commande"], f"{moteur['moteur']} absent sans commande d'installation"
        assert moteur["motif"], f"{moteur['moteur']} absent sans motif"

    assert etat["verifie_sur"] == 0
    assert etat["nombre_automatisables"] == 2
    assert etat["moteurs_de_la_matrice"] == 3
    assert "0 moteur(s) sur 2" in etat["reserve"]


def test_les_trois_nombres_du_banc_se_lisent(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Garde n°4, quatrieme volet : « partiellement verifie » ne se lit pas.

    Trois nombres -- verifie sur / automatisables / decrits par la matrice --
    disent exactement ce qui a ete eprouve. Une formule qualitative laisse
    croire a une couverture qu'on n'a pas.
    """
    registre = tmp_path / "navigateurs"
    (registre / "chromium-1234").mkdir(parents=True)
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(registre))

    etat = moteurs()
    assert etat["verifie_sur"] == 1
    assert "1 moteur(s) sur 2" in etat["reserve"]
    assert etat["acrobat"]["disponible"] is False
    assert etat["acrobat"]["motif"], "Acrobat sans motif : son absence doit etre expliquee"


# --------------------------------------------- l'etage que personne ne traverse

#: Arguments a passer a chaque outil pour l'appeler **par le chemin MCP reel**,
#: une entree par forme de parametre acceptee.
#:
#: **Tout outil `pdfdoc_*` absent de cette table fait echouer le test**, et c'est
#: le coeur du dispositif : sans cela, un outil neuf serait livre sans avoir
#: jamais ete appele, et le test resterait vert en ne verifiant rien de lui.
APPELS_PAR_OUTIL: dict[str, list[dict[str, Any]]] = {
    "pdfdoc_status": [{}],
    "pdfdoc_capabilities": [{}],
}


async def test_chaque_outil_est_appele_par_le_chemin_mcp_reel(runtime: Runtime) -> None:
    """Un etage qu'aucun test ne traverse est un etage dont on ne sait rien.

    **Ce test vient d'un defaut reel, constate ailleurs dans ce chantier** : un
    outil livre avec seize tests verts echouait a **chacun** de ses appels
    reels. Les tests appelaient les modeles, ou le controleur ; aucun
    n'appelait l'outil. Le defaut vivait dans le decorateur qui les relie --
    `guarded()` recopie les parametres dans le journal d'audit, qui les
    serialise en JSON, et un parametre pydantic ne l'est pas. `json.dumps`
    levait **apres** que le travail etait fait.

    Le nombre de tests des etages voisins n'y change rien : c'est le franchissement
    de l'etage qui manque, pas sa couverture. D'ou cette regle, qui vaut pour
    tout outil expose : **appele au moins une fois comme un agent l'appelle**,
    avec un parametre de chaque forme qu'il accepte.

    Ici les deux outils n'ont aucun parametre. C'est precisement le cas ou l'on
    croit n'avoir rien a verifier -- et ou l'on decouvre que l'appel traverse
    quand meme le portail, le journal et la serialisation du resultat.
    """
    outils = {
        t.name for t in await build_server(runtime).list_tools() if t.name.startswith("pdfdoc_")
    }
    assert outils == set(APPELS_PAR_OUTIL), (
        "un outil pdfdoc_* n'a aucun appel reel declare (ou l'inverse). "
        f"exposes : {sorted(outils)} ; declares : {sorted(APPELS_PAR_OUTIL)}"
    )

    serveur = build_server(runtime)
    for nom, jeux in sorted(APPELS_PAR_OUTIL.items()):
        assert jeux, f"{nom} : aucune forme d'appel declaree"
        for arguments in jeux:
            resultat = await serveur.call_tool(nom, arguments)
            assert resultat, f"{nom}{arguments} n'a rien rendu"


async def test_le_resultat_de_chaque_outil_est_serialisable(runtime: Runtime) -> None:
    """Le corollaire : ce qui revient doit pouvoir voyager jusqu'au client.

    Un objet non serialisable dans une **reponse** echoue au meme endroit qu'un
    parametre non serialisable dans le journal -- apres coup, et avec un message
    qui ne nomme pas l'outil fautif.
    """
    serveur = build_server(runtime)
    for nom, jeux in sorted(APPELS_PAR_OUTIL.items()):
        for arguments in jeux:
            resultat = await serveur.call_tool(nom, arguments)
            charge = getattr(resultat, "structured_content", None)
            if charge is None and isinstance(resultat, tuple):
                charge = resultat[-1]

            # Sans cette assertion, un `charge` a None passerait la ligne
            # suivante sans rien prouver -- `json.dumps(None)` reussit. C'est
            # le meme motif que la garde qui inspectait le vide : un silence
            # qui ressemble a un succes. On exige donc de **voir** quelque
            # chose avant de verifier qu'il voyage.
            assert isinstance(charge, dict) and charge, (
                f"{nom} n'a rendu aucune charge utile exploitable ({type(charge).__name__}) : "
                "la serialisation n'aurait rien verifie."
            )
            json.dumps(charge, ensure_ascii=False)


def test_la_sonde_du_module_de_figures_reste_permissive() -> None:
    """Garde n°4, cinquieme volet : ne pas durcir ce qui va bien.

    Le module de figures se contente de la coquille headless, et il a raison :
    il ne montre jamais de fenetre. Durcir sa sonde pour satisfaire le banc PDF
    casserait un module qui fonctionne. Les deux sondes coexistent, et ce test
    empeche qu'on les fusionne par souci d'economie.
    """
    from aiw.graphics import _CHROMIUM_PREFIXES

    assert "chromium_headless_shell-" in _CHROMIUM_PREFIXES, (
        "la sonde des figures a ete durcie : elle n'a pas a l'etre, et un poste "
        "qui n'a que la coquille perdrait figure_render sans raison."
    )
