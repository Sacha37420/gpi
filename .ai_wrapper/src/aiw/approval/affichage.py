"""Retrouver l'ecran de l'utilisateur quand le client MCP ne l'a pas transmis.

Le serveur aiw est lance par son client (Claude Code, Mistral Vibe, un IDE)
comme un processus enfant, et n'herite que de l'environnement que ce client
lui donne. Certains le filtrent : `DISPLAY` et `WAYLAND_DISPLAY` manquent
alors, et plus aucune fenetre -- validation, supervision, navigateur -- ne
peut s'afficher, alors que l'utilisateur est assis devant sa session
graphique.

Le reglage par le client (`env = {...}` dans sa configuration) ne tient pas :
`XAUTHORITY` porte sous Wayland/mutter un suffixe aleatoire qui change a
chaque ouverture de session, et une valeur recopiee dans un gabarit serait
fausse des la reconnexion suivante, et fausse d'emblee sur une autre machine.

**Ce module ne devine rien.** Il ne complete que ce qu'il **constate** : une
socket d'affichage qui existe, appartient a l'utilisateur courant, et qui est
**la seule** de son espece. Deux sessions Wayland ouvertes, deux serveurs X
du meme utilisateur : il ne choisit pas, et le dit. Une variable deja
definie n'est jamais remplacee -- le client qui l'a transmise sait mieux.

Ce que ca ouvre, et ce que ca n'ouvre pas : l'environnement complete est
celui du serveur, donc des fenetres de validation, de la supervision et du
navigateur pilote. `command_run` n'en herite pas -- il ne transmet qu'une
liste blanche de variables, dont aucune d'affichage.
"""

from __future__ import annotations

import os
import re
import stat
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

#: Les variables que ce module peut completer, et elles seules.
VARIABLES_D_AFFICHAGE = ("DISPLAY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "XAUTHORITY")

_SOCKET_WAYLAND = re.compile(r"^wayland-\d+$")
_SOCKET_X11 = re.compile(r"^X(\d+)$")
_AUTORISATION_MUTTER = ".mutter-Xwaylandauth."


@dataclass
class Affichage:
    """Ce qui a ete retrouve, et pourquoi le reste ne l'a pas ete."""

    ajouts: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _est_socket_a(chemin: Path, uid: int) -> bool:
    try:
        etat = chemin.lstat()
    except OSError:
        return False
    return stat.S_ISSOCK(etat.st_mode) and etat.st_uid == uid


def _est_fichier_a(chemin: Path, uid: int) -> bool:
    try:
        etat = chemin.lstat()
    except OSError:
        return False
    return stat.S_ISREG(etat.st_mode) and etat.st_uid == uid


def _lister(dossier: Path) -> list[Path]:
    try:
        return sorted(dossier.iterdir())
    except OSError:
        return []


def retrouver_affichage(
    env: Mapping[str, str],
    *,
    plateforme: str | None = None,
    uid: int | None = None,
    racine_runtime: Path = Path("/run/user"),
    dossier_x11: Path = Path("/tmp/.X11-unix"),
    domicile: Path | None = None,
) -> Affichage:
    """Ce qu'il faudrait ajouter a `env` pour joindre l'ecran. N'ecrit rien.

    N'agit que sous Linux, et seulement quand ni `DISPLAY` ni
    `WAYLAND_DISPLAY` ne sont definis : l'un des deux present, le client a
    transmis l'acces a l'ecran et on ne le corrige pas.
    """
    resultat = Affichage()
    plateforme = plateforme or sys.platform
    if not plateforme.startswith("linux"):
        return resultat
    if env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"):
        return resultat

    uid = os.getuid() if uid is None else uid
    domicile = Path(env.get("HOME") or Path.home()) if domicile is None else domicile

    runtime: Path | None = None
    if env.get("XDG_RUNTIME_DIR"):
        runtime = Path(env["XDG_RUNTIME_DIR"])
    else:
        candidat = racine_runtime / str(uid)
        try:
            if candidat.is_dir() and candidat.stat().st_uid == uid:
                runtime = candidat
                resultat.ajouts["XDG_RUNTIME_DIR"] = str(candidat)
        except OSError:
            pass
    if runtime is None:
        resultat.notes.append(
            f"aucun dossier de session ({racine_runtime}/{uid}) : pas de Wayland retrouvable"
        )

    if runtime is not None:
        wayland = [
            p for p in _lister(runtime) if _SOCKET_WAYLAND.match(p.name) and _est_socket_a(p, uid)
        ]
        if len(wayland) == 1:
            resultat.ajouts["WAYLAND_DISPLAY"] = wayland[0].name
        elif len(wayland) > 1:
            resultat.notes.append(
                "plusieurs sessions Wayland (" + ", ".join(p.name for p in wayland)
                + ") : aucune n'est choisie"
            )

    x11 = [p for p in _lister(dossier_x11) if _SOCKET_X11.match(p.name) and _est_socket_a(p, uid)]
    if len(x11) == 1:
        numero = _SOCKET_X11.match(x11[0].name).group(1)  # type: ignore[union-attr]
        resultat.ajouts["DISPLAY"] = f":{numero}"
        if not env.get("XAUTHORITY"):
            mutter = [
                p
                for p in (_lister(runtime) if runtime is not None else [])
                if p.name.startswith(_AUTORISATION_MUTTER) and _est_fichier_a(p, uid)
            ]
            classique = domicile / ".Xauthority"
            if len(mutter) == 1:
                resultat.ajouts["XAUTHORITY"] = str(mutter[0])
            elif len(mutter) > 1:
                resultat.notes.append(
                    "plusieurs autorisations Xwayland : XAUTHORITY n'est pas choisi"
                )
            elif _est_fichier_a(classique, uid):
                resultat.ajouts["XAUTHORITY"] = str(classique)
    elif len(x11) > 1:
        resultat.notes.append(
            "plusieurs serveurs X de cet utilisateur (" + ", ".join(p.name for p in x11)
            + ") : DISPLAY n'est pas choisi"
        )

    if not ({"DISPLAY", "WAYLAND_DISPLAY"} & resultat.ajouts.keys()):
        # Sans ecran, un XDG_RUNTIME_DIR seul ne sert a rien : on ne touche a rien.
        resultat.ajouts.clear()
        resultat.notes.append("aucune session graphique de cet utilisateur retrouvee")
    return resultat


def completer_affichage() -> Affichage:
    """Complete `os.environ` du serveur avec ce que `retrouver_affichage` a constate.

    Appele une fois, au demarrage : les fenetres, la supervision et le
    navigateur heritent ensuite de cet environnement.
    """
    affichage = retrouver_affichage(os.environ)
    for nom, valeur in affichage.ajouts.items():
        os.environ.setdefault(nom, valeur)
    return affichage
