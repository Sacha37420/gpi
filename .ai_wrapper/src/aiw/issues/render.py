"""Assemblage du corps d'un signalement, et **expurgation de ce qui l'accompagne**.

Le seul endroit du module ou se decide ce qui quitte la machine. Trois regles y
tiennent, et elles sont testees une par une :

1. **Le corps ne contient que ce que l'agent a ecrit dans des champs nommes**,
   plus deux annexes facultatives et bornees. Rien n'est ajoute en douce.
2. **Aucun chemin de la machine ne sort.** Ni le dossier autorise, ni le
   repertoire personnel, ni le chemin du fichier de configuration, ni les
   racines des temporaires. Un chemin dit ou quelqu'un travaille et comment sa
   machine est rangee ; ca n'aide personne a corriger un outil.
3. **L'extrait de journal ne porte jamais les parametres des appels.** Le
   journal d'audit recopie les parametres de chaque appel : ce sont eux qui
   contiennent les chemins, les extraits de texte, les valeurs de cellules. Ce
   qui part ici, c'est la **forme** de la sequence -- quel outil, quel etat,
   combien de temps -- et c'est ce qui sert au diagnostic.

Cette derniere regle est la raison d'etre du module. Une issue qui embarquerait
le journal brut serait, a elle seule, le canal de sortie que le reste de la
passerelle passe son temps a refuser.
"""

from __future__ import annotations

import json
import os
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .catalog import Categorie

#: Cles de la configuration qui portent un chemin de la machine. Retirees du
#: bloc de reglages, remplacees par une mention -- retirer sans le dire ferait
#: croire au mainteneur que le reglage n'existe pas.
_CLES_A_RETIRER: frozenset[str] = frozenset(
    {
        "workspace_root",
        "workspace_selected_at",
        "config_file",
        "scratch_root",
        "audit_log",
        "secrets_file",
        "path",
    }
)

_RETIRE = "(retire du signalement)"

#: Entete de l'extrait de journal. Les colonnes disent ce qui en est absent.
_ENTETE_JOURNAL = (
    "| # | outil | etat | duree (ms) | code |\n|---|---|---|---|---|"
)


def preambule() -> str:
    """Ce qu'un mainteneur doit savoir avant de lire le reste."""
    return (
        "> Signalement produit par la passerelle **aiw**, a la demande de l'agent qui "
        "l'utilise, et **publie apres relecture et validation** par la personne devant "
        "sa machine.\n>\n"
        "> Les champs suivent la structure fermee de `issue_catalog`. Aucun chemin de "
        "la machine, aucun contenu de fichier et aucun parametre d'appel n'y figure : "
        "ils sont retires a l'assemblage, pas au jugement de l'agent."
    )


def corps(
    cat: Categorie,
    champs: dict[str, Any],
    *,
    environnement: dict[str, Any],
    reglages: dict[str, Any] | None = None,
    journal: list[dict[str, Any]] | None = None,
) -> str:
    """Le corps markdown, dans l'ordre du catalogue.

    L'ordre vient de la categorie et non du dictionnaire recu : deux
    signalements de meme categorie se lisent alors dans le meme ordre, ce qui
    est la moitie de l'interet d'une structure fermee.
    """
    morceaux: list[str] = [preambule(), ""]

    for champ in cat.champs:
        valeur = champs.get(champ.nom)
        if valeur in (None, "", []):
            continue
        morceaux.append(f"### {champ.titre}")
        if champ.liste:
            morceaux.extend(f"{n}. {ligne}" for n, ligne in enumerate(valeur, start=1))
        else:
            morceaux.append(str(valeur))
        morceaux.append("")

    morceaux.append("### Environnement")
    morceaux.append(_bloc_json(environnement))
    morceaux.append("")

    if reglages is not None:
        morceaux.append("### Reglages en vigueur")
        morceaux.append(
            "Chemins retires. Ce bloc dit comment la passerelle est reglee, pas ou "
            "elle travaille."
        )
        morceaux.append(_bloc_json(expurger(reglages)))
        morceaux.append("")

    if journal is not None:
        morceaux.append("### Derniers appels")
        morceaux.append(
            "Forme de la sequence seulement : **les parametres des appels ne sont pas "
            "joints**. Ce sont eux qui portent les chemins et les contenus."
        )
        morceaux.append(_table_journal(journal))
        morceaux.append("")

    return "\n".join(morceaux).strip() + "\n"


def environnement(config_summary: dict[str, Any], version: str) -> dict[str, Any]:
    """Ce que la machine peut dire d'elle sans dire qui elle est.

    Version, systeme, interpreteur, et **quelles familles sont actives** -- ce
    dernier point est souvent la reponse au signalement lui-meme. Ni nom de
    machine, ni nom d'utilisateur, ni chemin : `platform.node()` et
    `getpass.getuser()` n'apparaissent nulle part ici, et c'est delibere.
    """
    familles = {
        nom: bool(bloc.get("enabled"))
        for nom, bloc in sorted(config_summary.items())
        if isinstance(bloc, dict) and "enabled" in bloc
    }
    approbation = config_summary.get("approval") or {}
    return {
        "aiw": version,
        "systeme": f"{platform.system()} {platform.release()}",
        "python": sys.version.split()[0],
        "familles_actives": familles,
        "validation": {
            "backend": approbation.get("backend"),
            "timeout_seconds": approbation.get("timeout_seconds"),
            "session_scope_allowed": approbation.get("session_scope_allowed"),
        },
        "dossier_autorise": bool(config_summary.get("workspace_root")),
        "horodatage": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def expurger(valeur: Any) -> Any:
    """Retire des reglages tout ce qui designe un endroit de la machine.

    Deux passes, et les deux comptent. La premiere retire les cles connues pour
    porter un chemin. La seconde relit **toutes** les chaines restantes et
    retire celles qui ressemblent a un chemin absolu : une cle ajoutee demain
    dans la configuration ne doit pas faire fuir un chemin parce que personne
    n'aura pense a l'inscrire dans la liste.
    """
    if isinstance(valeur, dict):
        return {
            cle: (_RETIRE if cle in _CLES_A_RETIRER else expurger(val))
            for cle, val in valeur.items()
        }
    if isinstance(valeur, list):
        return [expurger(v) for v in valeur]
    if isinstance(valeur, str) and _ressemble_a_un_chemin(valeur):
        return _RETIRE
    return valeur


def _ressemble_a_un_chemin(texte: str) -> bool:
    """Vrai pour un chemin absolu, un chemin personnel, ou un chemin Windows.

    Volontairement large : le cout d'un faux positif est une valeur remplacee
    par une mention dans un bloc de diagnostic, le cout d'un faux negatif est
    un chemin publie.
    """
    brut = texte.strip()
    if not brut or len(brut) > 400:
        return False
    if brut.startswith("~"):
        return True
    if brut.startswith("/") and len(brut) > 1:
        return True
    if len(brut) > 2 and brut[1] == ":" and brut[2] in "\\/" and brut[0].isalpha():
        return True
    maison = str(Path.home())
    return bool(maison) and os.path.normcase(maison) in os.path.normcase(brut)


def journal_expurge(entrees: list[dict[str, Any]], limite: int) -> list[dict[str, Any]]:
    """La forme des derniers appels, sans un seul de leurs parametres.

    Quatre renseignements par ligne, et pas un de plus : le nom de l'outil,
    l'etat, la duree, et le code d'erreur quand il y en a un. C'est assez pour
    voir une sequence qui derape ; ce n'est jamais assez pour reconstituer ce
    sur quoi elle portait.
    """
    retenues: list[dict[str, Any]] = []
    for entree in entrees[-limite:] if limite > 0 else entrees:
        if not isinstance(entree, dict):
            continue
        retenues.append(
            {
                "outil": str(entree.get("tool") or "?"),
                "etat": str(entree.get("status") or "?"),
                "duree_ms": entree.get("duration_ms"),
                "code": _code_erreur(entree.get("detail")),
            }
        )
    return retenues


def _code_erreur(detail: Any) -> str:
    """Le code stable d'un refus, jamais son message.

    Le message d'un refus cite volontiers le chemin ou le contenu qui l'a
    provoque -- c'est ce qui le rend utile a l'agent, et impubliable ici.
    """
    if isinstance(detail, dict):
        code = detail.get("code")
        return str(code) if code else ""
    return ""


def _table_journal(entrees: list[dict[str, Any]]) -> str:
    if not entrees:
        return "_Aucun appel enregistre._"
    lignes = [_ENTETE_JOURNAL]
    for numero, entree in enumerate(entrees, start=1):
        duree = entree.get("duree_ms")
        lignes.append(
            f"| {numero} | `{entree.get('outil', '?')}` | {entree.get('etat', '?')} | "
            f"{duree if duree is not None else ''} | {entree.get('code') or ''} |"
        )
    return "\n".join(lignes)


def _bloc_json(valeur: Any) -> str:
    return "```json\n" + json.dumps(valeur, ensure_ascii=False, indent=2) + "\n```"


__all__ = [
    "corps",
    "environnement",
    "expurger",
    "journal_expurge",
    "preambule",
]
