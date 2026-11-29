#!/usr/bin/env python3
"""Installe la passerelle `aiw` dans un depot tiers, et sait l'en retirer.

Trois familles de fichiers, trois regles de fusion, et c'est tout le sujet :

* **crees** -- ils n'appartiennent qu'a la passerelle et ne peuvent pas entrer
  en collision, parce qu'ils vivent sous `.ai_wrapper/` ou portent le prefixe
  `ai_wrapper_`. On les copie ; on les supprime a la desinstallation. Ce qui
  part de `.ai_wrapper/`, c'est ce que **git suit** dans la source : un depot de
  travail porte des sorties d'essai, et elles n'ont rien a faire chez l'hote.
* **blocs** -- un fichier texte partage avec le projet hote (`CLAUDE.md`,
  `AGENTS.md`, `README.md`, `.gitignore`). La passerelle n'y possede qu'une
  **region delimitee** par deux sentinelles. Le fichier reste celui de l'hote.
* **cles** -- une configuration structuree (`.claude/settings.json`). La
  passerelle n'y possede que des cles nommees, jamais le fichier entier.

Pourquoi des sentinelles et non des reperes a substituer : un repere disparait
une fois substitue, et la frontiere avec est perdue. A la mise a jour suivante,
plus rien ne dit ou finit la part de la passerelle et ou commence celle du
projet. Une region delimitee, elle, se remplace, se retire, et se relit. Et
surtout, **un depot hote normal n'a aucun repere a substituer** : il a son
propre `CLAUDE.md`, ecrit avant que la passerelle n'existe. C'est le cas
frequent, et c'est celui qu'un mecanisme a reperes ne couvre pas.

Le manifeste `.ai_wrapper.json` vit a la **racine de l'hote**, pas dans
`.ai_wrapper/` : une mise a jour remplace ce dossier en entier, et un manifeste
range dedans mourrait avec ce qu'il sert a remplacer. Il porte une empreinte par
entree, qui dit si l'hote y a touche depuis. A la mise a jour, la reponse ne
change pas ce qu'on fait -- tout ce qui est a la passerelle est remplace, et ce
que la source ne fournit plus est retire -- mais elle change ce qu'on **dit** :
une retouche remplacee est annoncee, jamais effacee en silence. Au retrait, en
revanche, un fichier retouche est conserve.

Ce script ne s'execute **pas** depuis un agent : `configure.py`, `integrate.py`
et `install.*` sont refuses par la politique des commandes. Mettre a jour un
dispositif de contrainte depuis l'agent qu'il contraint n'a pas de sens, et la
fenetre de validation afficherait « executer python integrate.py » plutot que
« reecrire vos hooks ».

Usage :
    python .ai_wrapper/scripts/integrate.py <depot-cible>
    python .ai_wrapper/scripts/integrate.py <depot-cible> --check
    python .ai_wrapper/scripts/integrate.py <depot-cible> --update
    python .ai_wrapper/scripts/integrate.py <depot-cible> --uninstall
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

#: Racine du depot **source**, celui qui porte la passerelle a installer.
SOURCE = Path(__file__).resolve().parents[2]

#: Nom du dossier de charge utile, cote source comme cote cible.
CHARGE = ".ai_wrapper"

#: Manifeste, a la racine de l'hote. Frere de `.ai_wrapper/`, pas son enfant.
MANIFESTE = ".ai_wrapper.json"

#: Marqueur d'installation, lu par les deux hooks de confinement pour savoir
#: s'ils gouvernent une passerelle *installee* (ou l'ecriture sur la politique
#: est refusee) ou une passerelle *en cours de developpement* (ou c'est le
#: travail). Ecrit ici, jamais dans le depot source.
MARQUEUR_INSTALL = f"{CHARGE}/.installed"

#: Ce qui ne suit pas la charge utile, en plus de tout ce que git ne suit pas.
#: `.venv` parce qu'il pese des centaines de Mo et depend de la machine ; les
#: caches parce qu'ils se recreent ; `to_do/` parce que ce sont les notes de
#: travail de la passerelle, sans objet chez quelqu'un d'autre -- et celui-la
#: est versionne, donc ce filtre-ci reste le seul a l'ecarter.
EXCLUSIONS = ("__pycache__", ".venv", ".pytest_cache", ".ruff_cache", ".installed", "to_do")

#: Fichiers qui vivent dans un dossier impose par un outil tiers. Ils ne
#: peuvent pas descendre sous `.ai_wrapper/` sans que l'outil cesse de les
#: lire, donc c'est leur **nom** qui evite la collision. Copies tels quels.
CREES = (
    ".claude/hooks/ai_wrapper_block_shell.py",
    ".claude/hooks/ai_wrapper_confine_files.py",
    ".claude/commands/ai_wrapper/ami4.md",
    ".claude/commands/ai_wrapper/thermique.md",
    ".vibe/hooks/ai_wrapper_block_shell.py",
    ".vibe/hooks/ai_wrapper_confine_files.py",
    ".vibe/agents/ai_wrapper_ami4.toml",
    ".vibe/agents/ai_wrapper_thermique.toml",
    ".vibe/prompts/ai_wrapper_ami4.md",
    ".vibe/prompts/ai_wrapper_thermique.md",
    ".github/prompts/ai_wrapper_ami4.prompt.md",
    ".github/prompts/ai_wrapper_thermique.prompt.md",
)


class Bloc:
    """Une region delimitee dans un fichier texte partage avec l'hote.

    `commentaire` differe selon le format : un `.gitignore` ne connait pas les
    commentaires HTML, un Markdown ne doit pas afficher un `#` en plein texte.
    `position` decide ou poser la region quand elle n'existe pas encore -- en
    tete pour un `.gitignore`, ou les regles se lisent de haut en bas et ou
    l'hote attend les siennes en premier ; en fin pour un Markdown, ou le
    contenu de l'hote doit rester ce qu'on lit d'abord.
    """

    def __init__(self, cible: str, source: str, style: str, position: str) -> None:
        self.cible = cible
        self.source = source
        self.style = style
        self.position = position

    @property
    def debut(self) -> str:
        note = "genere par .ai_wrapper/scripts/integrate.py -- ne pas editer a l'interieur"
        if self.style == "html":
            return f"<!-- BEGIN ai_wrapper : {note} -->"
        return f"# BEGIN ai_wrapper : {note}"

    @property
    def fin(self) -> str:
        return "<!-- END ai_wrapper -->" if self.style == "html" else "# END ai_wrapper"

    # Les sentinelles se **retrouvent** par motif, jamais par egalite avec le
    # texte ci-dessus. Reformuler la note qu'elles portent rendrait sinon
    # invisibles tous les blocs deja poses chez les hotes : la mise a jour
    # suivante en ajouterait un second au lieu de remplacer le premier, et la
    # desinstallation n'en retirerait aucun. Seuls `BEGIN ai_wrapper` et
    # `END ai_wrapper` sont contractuels.
    @property
    def motif_debut(self) -> re.Pattern[str]:
        if self.style == "html":
            return re.compile(r"<!--\s*BEGIN ai_wrapper\b.*?-->", re.S)
        return re.compile(r"^#\s*BEGIN ai_wrapper\b.*$", re.M)

    @property
    def motif_fin(self) -> re.Pattern[str]:
        if self.style == "html":
            return re.compile(r"<!--\s*END ai_wrapper\b.*?-->", re.S)
        return re.compile(r"^#\s*END ai_wrapper\b.*$", re.M)


#: Les quatre fichiers partages. `README.md` et `.gitignore` ont leur propre
#: extrait parce qu'il n'existe rien a reprendre ailleurs ; les trois fichiers
#: d'agent, eux, sont **lus dans ce depot-ci** -- ils sont la source unique des
#: regles, et en tenir une seconde copie garantirait qu'elles divergent.
BLOCS = (
    Bloc("CLAUDE.md", "CLAUDE.md", "html", "fin"),
    Bloc("AGENTS.md", "AGENTS.md", "html", "fin"),
    Bloc(".github/copilot-instructions.md", ".github/copilot-instructions.md", "html", "fin"),
    Bloc("README.md", f"{CHARGE}/scripts/extraits/readme.md", "html", "fin"),
    Bloc(".gitignore", f"{CHARGE}/scripts/extraits/gitignore.txt", "diese", "debut"),
)


# --------------------------------------------------------------------- outils


def empreinte(texte: str) -> str:
    """SHA-256 du texte normalise en fins de ligne LF.

    Sans normalisation, un `git checkout` sous Windows (`core.autocrlf`)
    changerait toutes les empreintes et ferait croire que l'hote a tout
    modifie -- donc un refus d'ecrire partout, pour rien.
    """
    return hashlib.sha256(texte.replace("\r\n", "\n").encode("utf-8")).hexdigest()


def empreinte_fichier(chemin: Path) -> str:
    """Empreinte d'un fichier, **lu en octets**.

    La charge utile n'est pas garantie textuelle : un classeur d'exemple, une
    image de gabarit, et `read_text` leverait `UnicodeDecodeError` en pleine
    installation. On normalise quand meme les fins de ligne, pour la meme raison
    que ci-dessus ; sur un binaire la substitution ne trouve rien et ne coute
    qu'un parcours.
    """
    if not chemin.is_file():
        return ""
    return hashlib.sha256(chemin.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def lire(chemin: Path) -> str:
    return chemin.read_text(encoding="utf-8") if chemin.is_file() else ""


def ecrire(chemin: Path, texte: str) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_text(texte, encoding="utf-8")


def corps_des_regles(texte: str) -> str:
    """Le corps d'un fichier d'agent, sans son titre ni sa note de modele.

    Ces fichiers sont ecrits pour **ce depot-ci** : ils s'ouvrent sur un `#` de
    niveau 1 et sur un encadre expliquant comment les reprendre ailleurs. Injecter
    ce debut dans le `CLAUDE.md` d'un hote y poserait un second titre de premier
    niveau et une consigne d'installation devenue sans objet, puisqu'elle vient
    d'etre executee.
    """
    lignes = texte.splitlines()
    for i, ligne in enumerate(lignes):
        if ligne.startswith("## "):
            return "\n".join(lignes[i:]).strip() + "\n"
    return texte.strip() + "\n"


# ---------------------------------------------------------------------- blocs


def bornes(texte: str, bloc: Bloc) -> tuple[int, int] | None:
    """(debut du marqueur ouvrant, fin du marqueur fermant), ou None.

    Les deux marqueurs sont cherches par motif ; un fermant qui precederait
    l'ouvrant designe un fichier abime, et on prefere ne rien y toucher plutot
    que de decouper au hasard.
    """
    ouvrant = bloc.motif_debut.search(texte)
    fermant = bloc.motif_fin.search(texte)
    if not ouvrant or not fermant or fermant.start() < ouvrant.end():
        return None
    return ouvrant.start(), fermant.end()


def extraire_bloc(texte: str, bloc: Bloc) -> str | None:
    """Le contenu entre les deux sentinelles, ou None si le bloc est absent."""
    situe = bornes(texte, bloc)
    if situe is None:
        return None
    ouvrant = bloc.motif_debut.search(texte)
    fermant = bloc.motif_fin.search(texte)
    assert ouvrant and fermant  # garanti par `bornes`
    return texte[ouvrant.end() : fermant.start()].strip("\n")


def poser_bloc(texte: str, bloc: Bloc, contenu: str) -> str:
    """Remplace la region si elle existe, la pose sinon. Idempotent."""
    region = f"{bloc.debut}\n{contenu.strip()}\n{bloc.fin}"

    situe = bornes(texte, bloc)
    if situe is not None:
        return texte[: situe[0]] + region + texte[situe[1] :]

    if not texte.strip():
        return region + "\n"
    if bloc.position == "debut":
        return region + "\n\n" + texte.lstrip("\n")
    return texte.rstrip("\n") + "\n\n" + region + "\n"


def retirer_bloc(texte: str, bloc: Bloc) -> str:
    """Retire la region et les lignes vides qu'elle laisserait derriere elle."""
    situe = bornes(texte, bloc)
    if situe is None:
        return texte
    reste = texte[: situe[0]].rstrip("\n") + "\n" + texte[situe[1] :].lstrip("\n")
    return reste.strip("\n") + "\n" if reste.strip() else ""


def contenu_du_bloc(bloc: Bloc) -> str:
    """Ce que la region doit porter, lu dans le depot source."""
    texte = lire(SOURCE / bloc.source)
    if not texte:
        raise SystemExit(f"[!!] Source de bloc introuvable : {bloc.source}")
    # Les trois fichiers d'agent sont des documents complets ; les deux extraits
    # sont deja ecrits pour etre inseres.
    return corps_des_regles(texte) if bloc.source == bloc.cible else texte.strip() + "\n"


# ----------------------------------------------------------------------- cles
#
# La fusion par cles complete est le lot suivant. Ce qui est fait ici est le
# strict necessaire pour que la promesse tienne : chez un hote qui a **deja**
# un `settings.json`, `configure.py` ne toucherait a rien (il ne cree que ce
# qui manque), et la passerelle s'installerait sans aucune de ses regles. Une
# installation qui s'annonce reussie et n'applique rien est la pire panne
# possible pour un dispositif de securite : elle echoue *ouverte*.

#: Cles de `.claude/settings.json` que la passerelle possede. Tout le reste du
#: fichier appartient a l'hote et n'est jamais touche.
DENY_AIW = ("Bash", "PowerShell", "BashOutput", "KillShell", "WebFetch", "WebSearch")
ALLOW_AIW = ("mcp__aiw",)


def fusionner_settings(cible: Path) -> list[str]:
    """Ajoute les regles de la passerelle sans retirer celles de l'hote.

    Rend la liste des cles reellement modifiees, pour le manifeste : c'est elle
    qui permettra a `--uninstall` de retirer ce qu'on a pose, et **seulement**
    ce qu'on a pose.
    """
    chemin = cible / ".claude" / "settings.json"
    existait = chemin.is_file()
    data = json.loads(lire(chemin) or "{}")
    if not isinstance(data, dict):
        raise SystemExit(f"[!!] {chemin} n'est pas un objet JSON.")

    gabarit = json.loads(lire(SOURCE / CHARGE / "scripts" / "templates" / "claude-settings.json"))

    posees: list[str] = []

    # Sans cette activation, le serveur declare dans `.mcp.json` n'est pas
    # charge : l'agent tourne avec ses hooks et ses refus, mais sans aucun outil
    # `aiw`. La panne echoue fermee, donc elle n'est pas dangereuse -- elle est
    # simplement muette, et personne ne fait le lien entre « aucun outil aiw » et
    # une cle absente d'un fichier que l'installeur vient d'ecrire.
    #
    # `configure.py` ne la posait pas non plus : il recree les fichiers
    # **absents** depuis le gabarit, et celui-ci existe des que la fusion
    # ci-dessous a tourne.
    serveurs = data.setdefault("enabledMcpjsonServers", [])
    if not isinstance(serveurs, list):
        raise SystemExit(f"[!!] enabledMcpjsonServers n'est pas une liste dans {chemin}.")
    if "aiw" not in serveurs:
        serveurs.append("aiw")
        posees.append("enabledMcpjsonServers[aiw]")

    # Celle-ci vaut pour **tous** les serveurs MCP du projet, pas seulement le
    # notre : la poser chez un hote qui en declare d'autres les activerait au
    # passage, ce qui n'est pas a nous d'en decider. On ne l'ecrit donc que dans
    # un fichier qui n'existait pas -- celui-la est le notre, et le gabarit en
    # est la reference.
    if not existait and "enableAllProjectMcpServers" in gabarit:
        data["enableAllProjectMcpServers"] = gabarit["enableAllProjectMcpServers"]
        posees.append("enableAllProjectMcpServers")

    permissions = data.setdefault("permissions", {})

    for nom, valeurs in (("deny", DENY_AIW), ("allow", ALLOW_AIW)):
        liste = permissions.setdefault(nom, [])
        if not isinstance(liste, list):
            raise SystemExit(f"[!!] permissions.{nom} n'est pas une liste dans {chemin}.")
        for valeur in valeurs:
            if valeur not in liste:
                liste.append(valeur)
                posees.append(f"permissions.{nom}[{valeur}]")

    # Les deux entrees de hook viennent du gabarit plutot que d'etre reecrites
    # ici : le gabarit est la reference de structure, et `configure.py` sait
    # deja les reconcilier par `matcher`. On se contente de les faire exister.
    entrees = data.setdefault("hooks", {}).setdefault("PreToolUse", [])
    if not isinstance(entrees, list):
        raise SystemExit(f"[!!] hooks.PreToolUse n'est pas une liste dans {chemin}.")

    connus = {e.get("matcher") for e in entrees if isinstance(e, dict)}
    for entree in gabarit.get("hooks", {}).get("PreToolUse", []):
        if entree.get("matcher") not in connus:
            entrees.append(entree)
            posees.append(f"hooks.PreToolUse[{entree.get('matcher')}]")

    if posees:
        ecrire(chemin, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return posees


# ------------------------------------------------------------------- manifeste


def horodatage() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def lire_manifeste(cible: Path) -> dict:
    texte = lire(cible / MANIFESTE)
    if not texte:
        return {}
    try:
        data = json.loads(texte)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"[!!] {MANIFESTE} est illisible : {exc}") from exc
    return data if isinstance(data, dict) else {}


def ecrire_manifeste(cible: Path, manifeste: dict) -> None:
    ecrire(cible / MANIFESTE, json.dumps(manifeste, indent=2, ensure_ascii=False) + "\n")


# ------------------------------------------------------------------ la charge


def _charge_suivie_par_git() -> list[str] | None:
    """Les fichiers de `.ai_wrapper/` que git suit dans la source, ou None.

    Rend None -- et l'appelant retombe sur un parcours du disque -- quand git est
    absent, quand la source n'est pas un depot, ou quand elle n'en est pas la
    racine. Un chemin rendu par `ls-files` est relatif a cette racine, et il
    faut donc l'avoir verifiee avant de s'en servir.
    """
    def git(*args: str) -> str | None:
        # `encoding` explicite : git ecrit ses chemins en UTF-8, et le decodage
        # par defaut suit la locale -- cp1252 sous Windows. Un nom accentue y
        # devenait illisible, le fichier n'etait pas copie, puis la mise a jour
        # le retirait chez l'hote comme obsolete.
        try:
            fini = subprocess.run(
                ["git", "-C", str(SOURCE), *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return None
        return fini.stdout if fini.returncode == 0 else None

    sommet = git("rev-parse", "--show-toplevel")
    if sommet is None or Path(sommet.strip() or ".").resolve() != SOURCE:
        return None
    suivis = git("ls-files", "-z", "--", CHARGE)
    return None if suivis is None else [p for p in suivis.split("\0") if p]


def copier_charge(cible: Path) -> list[str]:
    """Copie `.ai_wrapper/` du depot source vers l'hote. Rend les chemins poses.

    Ce qui est copie est ce que **git suit**, pas ce qui traine sur le disque.
    La difference n'est pas theorique : un depot de travail porte des sorties
    d'essai -- classeurs, `.gpkg`, rapports -- que le parcours du disque
    emportait chez l'hote, ou elles entraient au manifeste avec leur empreinte
    et devenaient indiscernables de la charge utile. `EXCLUSIONS` ne pouvait pas
    les couvrir : elle nomme des dossiers connus, alors que le probleme est la
    classe entiere des fichiers non suivis.

    Le repli sur le disque reste, pour une source qui n'est pas un clone -- une
    archive decompressee, typiquement. Il est annonce, parce qu'il ne donne pas
    la meme garantie.
    """
    relatifs = _charge_suivie_par_git()
    if relatifs is None:
        print("[--] Source non identifiee comme depot git : copie du dossier tel qu'il est")
        print("     sur le disque, fichiers non suivis compris.")
        racine = SOURCE / CHARGE
        relatifs = [s.relative_to(SOURCE).as_posix() for s in racine.rglob("*")]

    poses: list[str] = []
    for relatif in sorted(relatifs):
        if any(part in EXCLUSIONS for part in Path(relatif).parts):
            continue
        source = SOURCE / relatif
        # Un fichier suivi par git peut avoir ete supprime du disque sans que la
        # suppression soit encore validee : il n'y a rien a copier.
        if not source.is_file():
            continue
        destination = cible / relatif
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        poses.append(relatif)
    return poses


def copier_crees(cible: Path) -> list[str]:
    poses: list[str] = []
    for relatif in CREES:
        source = SOURCE / relatif
        if not source.is_file():
            continue
        destination = cible / relatif
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        poses.append(relatif)
    return poses


# --------------------------------------------------------------------- modes


def installer(cible: Path, *, mise_a_jour: bool) -> int:
    ancien = lire_manifeste(cible)
    if ancien and not mise_a_jour:
        print(f"[!!] La passerelle est deja installee dans {cible}.")
        print("     Utilisez --update pour la mettre a jour, --uninstall pour la retirer.")
        return 1
    if not ancien and mise_a_jour:
        print(f"[!!] Aucun {MANIFESTE} dans {cible} : rien a mettre a jour.")
        return 1

    # Releve AVANT la copie : apres, l'empreinte ne dit plus rien.
    retouches = _retouches_par_l_hote(cible, ancien) if mise_a_jour else []

    crees = copier_charge(cible) + copier_crees(cible)
    print(f"[ok] charge utile : {len(crees)} fichier(s)")

    # La charge utile est **remplacee**, retouches de l'hote comprises. C'est un
    # choix : une retouche conservee a chaque mise a jour devient une divergence
    # qui s'accumule, et plus rien ne garantit que l'hote tourne sur la version
    # qu'il croit avoir. Une correction utile se fait dans le depot source, d'ou
    # elle repart vers tous les hotes. On le dit, fichier par fichier : l'hote
    # versionne ces fichiers, et `git diff` y montre ce qui vient d'etre remplace.
    ecrases = [p for p in retouches if p in crees]
    if ecrases:
        print(f"[--] {len(ecrases)} fichier(s) retouche(s) depuis l'installation, remplace(s) :")
        for relatif in ecrases:
            print(f"     {relatif}")
        print("     `git diff` montre ce qui a ete remplace ; a reporter dans la source si utile.")

    # Elagage des orphelins : un fichier pose par une version anterieure mais
    # absent de la version courante ne doit pas rester. Sans cela, une mise a
    # jour n'ajoute jamais que du fichier -- un hook renomme, un module
    # supprime en amont, un prompt retire y survivraient indefiniment. C'est le
    # manifeste precedent qui dit ce qui etait a nous ; on ne touche a rien
    # d'autre.
    if mise_a_jour:
        supprimes = _elaguer_orphelins(cible, ancien, crees, retouches)
        if supprimes:
            print(f"[ok] {len(supprimes)} fichier(s) obsolete(s) retire(s)")

    blocs: list[dict] = []
    anciens_blocs = {b["path"]: b for b in ancien.get("blocks", [])}

    for bloc in BLOCS:
        chemin = cible / bloc.cible
        texte = lire(chemin)
        contenu = contenu_du_bloc(bloc)

        # Une retouche **a l'interieur** de la region est remplacee, comme celles
        # de la charge utile : la region appartient a la passerelle (sa
        # sentinelle le dit), et la garder ferait survivre une ancienne version
        # des regles. On le signale ; le reste du fichier, lui, n'est pas touche.
        precedent = anciens_blocs.get(bloc.cible)
        actuel = extraire_bloc(texte, bloc)
        if (
            mise_a_jour
            and precedent
            and actuel is not None
            and empreinte(actuel) != precedent.get("sha256")
        ):
            print(f"[--] {bloc.cible} : bloc retouche depuis l'installation, remplace.")

        ecrire(chemin, poser_bloc(texte, bloc, contenu))
        blocs.append(
            {"path": bloc.cible, "position": bloc.position, "sha256": empreinte(contenu.strip())}
        )
        print(f"[ok] bloc pose : {bloc.cible}")

    cles = fusionner_settings(cible)
    if cles:
        print(f"[ok] .claude/settings.json : {len(cles)} cle(s) posee(s)")
    else:
        print("[--] .claude/settings.json : deja conforme")

    ecrire(cible / MARQUEUR_INSTALL, "")

    ecrire_manifeste(
        cible,
        {
            "version": 1,
            "installed_at": ancien.get("installed_at", horodatage()),
            "updated_at": horodatage(),
            "payload_dir": CHARGE,
            "created": [{"path": p, "sha256": empreinte_fichier(cible / p)} for p in crees],
            "blocks": blocs,
            "keys": [{"path": ".claude/settings.json", "owns": cles or ancien_cles(ancien)}],
        },
    )
    print(f"[ok] manifeste ecrit : {MANIFESTE}")

    _avertir_config_suivie(cible)
    _avertir_charge_ignoree(cible, crees + [MARQUEUR_INSTALL, MANIFESTE])

    print()
    print("Il reste une etape, et elle vous appartient :")
    print(f"    python {CHARGE}/scripts/configure.py")
    print("Elle inscrit les chemins de cette machine dans les fichiers de")
    print("configuration. Sans elle, les hooks ne se lancent pas.")
    return 0


def _retouches_par_l_hote(cible: Path, ancien: dict) -> list[str]:
    """Fichiers du manifeste precedent dont l'empreinte a change depuis."""
    return [
        e["path"]
        for e in ancien.get("created", [])
        if (cible / e["path"]).is_file() and empreinte_fichier(cible / e["path"]) != e["sha256"]
    ]


def _elaguer_orphelins(cible: Path, ancien: dict, crees: list[str], retouches: list[str]) -> list[str]:
    """Retire les fichiers d'une version anterieure absents de la version courante.

    Rend les chemins supprimes. Un orphelin est retire **meme retouche par
    l'hote**, pour la meme raison que la charge utile est remplacee : un fichier
    que la source ne fournit plus, garde parce que quelqu'un l'avait modifie,
    est precisement le genre de reste d'une ancienne version qui finit par
    diverger sans bruit. Le retrait est annonce, et l'hote versionne ce fichier :
    `git` le rend si besoin.

    Ne compare que ce que le manifeste precedent declarait : `.venv`, les
    fichiers que l'hote a ajoutes sous `.ai_wrapper/`, tout ce qui n'a jamais
    ete a nous n'est jamais candidat.
    """
    connus_avant = {e["path"] for e in ancien.get("created", [])}
    orphelins = sorted(connus_avant - set(crees))

    supprimes: list[str] = []
    for relatif in orphelins:
        chemin = cible / relatif
        if not chemin.is_file():
            continue
        chemin.unlink()
        supprimes.append(relatif)
        note = " (retouche par l'hote)" if relatif in retouches else ""
        print(f"[ok] obsolete retire : {relatif}{note}")
    # Un dossier qui ne portait que des fichiers retires ne doit pas rester vide.
    for relatif in supprimes:
        dossier = (cible / relatif).parent
        while dossier != cible and dossier.is_dir():
            with contextlib.suppress(OSError):
                dossier.rmdir()
            if dossier.exists():
                break
            dossier = dossier.parent
    return supprimes


#: Les cinq fichiers que `configure.py` ecrit et que le bloc `.gitignore` pose
#: chez l'hote demande d'ignorer. Ils portent des chemins absolus de machine.
CONFIG_LOCALE = (
    ".claude/settings.json",
    ".mcp.json",
    ".vscode/mcp.json",
    ".vibe/config.toml",
    ".vibe/hooks.toml",
)


#: Ce que `pip install -e` regenere a chaque installation. Suivi par git, il
#: apparait modifie apres chaque `install.*`, sur chaque machine.
METADONNEES_PIP = f"{CHARGE}/src/ai_wrapper.egg-info"


def _git_hote(cible: Path, *args: str, entree: str | None = None) -> str | None:
    """Sortie d'une commande git dans l'hote, ou None si git ne repond pas.

    L'hote n'est peut-etre pas un depot, et ce n'est pas une condition de
    l'installation : les controles qui s'appuient ici se taisent alors.
    """
    try:
        fini = subprocess.run(
            ["git", "-C", str(cible), *args],
            input=entree,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    # `check-ignore` sort en 1 quand rien n'est ignore : ce n'est pas un echec.
    return fini.stdout if fini.returncode in (0, 1) else None


def _avertir_config_suivie(cible: Path) -> None:
    """Signale les fichiers propres a la machine que l'hote versionnait deja.

    Le bloc `.gitignore` que nous posons n'a **aucun effet sur un fichier deja
    suivi** : il restera suivi, et `configure.py` va y ecrire le chemin absolu
    d'un interpreteur, propre a cette machine. Le prochain commit le fera
    voyager, et cassera la passerelle sur toutes les autres -- un venv Linux et
    un venv Windows n'ont meme pas la meme arborescence. C'est le genre de detail
    qu'on ne decouvre que sur le poste de quelqu'un d'autre.
    """
    sortie = _git_hote(cible, "ls-files", "--", *CONFIG_LOCALE, METADONNEES_PIP)
    suivis = [p for p in (sortie or "").splitlines() if p.strip()]
    if not suivis:
        return

    print()
    print(f"[!!] {len(suivis)} fichier(s) propre(s) a la machine sont suivis par git ici :")
    for suivi in suivis:
        print(f"     {suivi}")
    print("     Le bloc .gitignore ne les desuit pas, et l'installation va les reecrire")
    print("     avec les chemins de CETTE machine. Pour qu'ils cessent de voyager,")
    print("     sans les effacer du disque :")
    cibles = sorted({METADONNEES_PIP if s.startswith(METADONNEES_PIP + "/") else s for s in suivis})
    print("         git rm -r --cached " + " ".join(cibles))


def _avertir_charge_ignoree(cible: Path, poses: list[str]) -> None:
    """Signale les fichiers poses que le `.gitignore` de l'hote empeche de versionner.

    Ils existent ici, mais ne suivront pas le clone. Le cas qui compte est celui
    des hooks : un projet qui ignore `.claude/` en entier -- c'est courant --
    perd `.claude/hooks/ai_wrapper_*.py`, alors que `configure.py` recree sur
    l'autre machine un `settings.json` qui les appelle. Un hook dont le script
    manque fait sortir Python en 2, et Claude Code **bloque** alors tous les
    outils fichiers. Rien d'autre ne le dit a l'installation.

    Un fichier deja suivi n'est pas signale : `check-ignore` ne rapporte que ce
    qui est a la fois ignore et hors de l'index.
    """
    sortie = _git_hote(cible, "check-ignore", "-v", "-z", "--stdin", entree="\0".join(poses) + "\0")
    if not sortie:
        return
    champs = sortie.split("\0")
    # -v -z : source, ligne, motif, chemin -- quatre champs par fichier. En mode
    # verbeux, git rapporte aussi un chemin dont la derniere regle est une
    # exception `!` : celui-la n'est justement PAS ignore.
    ignores = [
        (champs[i + 3], f"{champs[i]}:{champs[i + 1]} {champs[i + 2]}")
        for i in range(0, len(champs) - 3, 4)
        if not champs[i + 2].startswith("!")
    ]
    if not ignores:
        return

    print()
    print(f"[!!] {len(ignores)} fichier(s) de la passerelle sont IGNORES par git dans ce depot :")
    for chemin, regle in ignores:
        print(f"     {chemin}    ({regle})")
    print("     Ils ne suivront pas le clone. Sur une autre machine, les hooks declares")
    print("     manqueront et Claude Code bloquera les outils fichiers. Git ne re-inclut")
    print("     jamais un fichier dont le dossier parent est ignore : remplacez une regle")
    print("     comme `.claude/` par `.claude/*`, suivie d'exceptions, par exemple :")
    print("         !.claude/hooks/")
    print("         .claude/hooks/*")
    print("         !.claude/hooks/ai_wrapper_*.py")
    print("         !.claude/commands/")
    print("         .claude/commands/*")
    print("         !.claude/commands/ai_wrapper/")


def ancien_cles(ancien: dict) -> list[str]:
    """Les cles deja possedees, quand une mise a jour n'en pose aucune de plus."""
    for entree in ancien.get("keys", []):
        if entree.get("path") == ".claude/settings.json":
            return entree.get("owns", [])
    return []


def verifier(cible: Path) -> int:
    """N'ecrit rien. Sort en 1 si l'installation a derive."""
    manifeste = lire_manifeste(cible)
    if not manifeste:
        print(f"[!!] Aucun {MANIFESTE} dans {cible} : la passerelle n'y est pas installee.")
        return 1

    soucis: list[str] = []

    for entree in manifeste.get("created", []):
        chemin = cible / entree["path"]
        if not chemin.is_file():
            soucis.append(f"absent : {entree['path']}")
        elif empreinte_fichier(chemin) != entree["sha256"]:
            soucis.append(f"modifie : {entree['path']}")

    connus = {b.cible: b for b in BLOCS}
    for entree in manifeste.get("blocks", []):
        bloc = connus.get(entree["path"])
        if bloc is None:
            continue
        actuel = extraire_bloc(lire(cible / entree["path"]), bloc)
        if actuel is None:
            soucis.append(f"bloc retire : {entree['path']}")
        elif empreinte(actuel) != entree["sha256"]:
            soucis.append(f"bloc modifie : {entree['path']}")

    if not (cible / MARQUEUR_INSTALL).exists():
        soucis.append(f"marqueur absent : {MARQUEUR_INSTALL}")

    if soucis:
        print(f"[--] {len(soucis)} ecart(s) constate(s) :")
        for souci in soucis:
            print(f"     {souci}")
        print()
        print("     --update remplacera les fichiers et les blocs modifies ou absents")
        print("     par la version de la source.")
        return 1

    print(f"[ok] installation conforme au manifeste ({manifeste.get('updated_at')}).")
    return 0


def desinstaller(cible: Path) -> int:
    manifeste = lire_manifeste(cible)
    if not manifeste:
        print(f"[!!] Aucun {MANIFESTE} dans {cible} : rien a retirer.")
        return 1

    gardes: list[str] = []
    for entree in manifeste.get("created", []):
        chemin = cible / entree["path"]
        if not chemin.is_file():
            continue
        # Un fichier que l'hote a modifie n'est pas a nous : le supprimer
        # effacerait son travail sans le lui demander.
        if empreinte_fichier(chemin) != entree["sha256"]:
            gardes.append(entree["path"])
            continue
        chemin.unlink()

    connus = {b.cible: b for b in BLOCS}
    for entree in manifeste.get("blocks", []):
        bloc = connus.get(entree["path"])
        chemin = cible / entree["path"]
        if bloc is None or not chemin.is_file():
            continue
        ecrire(chemin, retirer_bloc(lire(chemin), bloc))

    chemin = cible / ".claude" / "settings.json"
    if chemin.is_file():
        data = json.loads(lire(chemin) or "{}")
        permissions = data.get("permissions", {})
        for entree in manifeste.get("keys", []):
            for cle in entree.get("owns", []):
                if cle.startswith("permissions."):
                    nom, valeur = cle[len("permissions.") :].split("[", 1)
                    liste = permissions.get(nom, [])
                    valeur = valeur.rstrip("]")
                    if valeur in liste:
                        liste.remove(valeur)
                elif cle.startswith("enabledMcpjsonServers["):
                    serveur = cle[len("enabledMcpjsonServers[") : -1]
                    liste = data.get("enabledMcpjsonServers", [])
                    if isinstance(liste, list) and serveur in liste:
                        liste.remove(serveur)
                elif cle == "enableAllProjectMcpServers":
                    data.pop(cle, None)
                elif cle.startswith("hooks.PreToolUse["):
                    matcher = cle[len("hooks.PreToolUse[") : -1]
                    # `setdefault` plutot qu'un acces direct : l'hote a pu
                    # retirer la cle entre l'installation et le retrait, et une
                    # desinstallation ne doit pas s'interrompre sur une
                    # `KeyError` en laissant la moitie du travail faite.
                    hooks = data.setdefault("hooks", {})
                    entrees = hooks.get("PreToolUse", [])
                    hooks["PreToolUse"] = [
                        e for e in entrees if not (isinstance(e, dict) and e.get("matcher") == matcher)
                    ]
        ecrire(chemin, json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    # L'environnement virtuel n'est pas au manifeste -- il est cree par
    # l'installeur, pas copie -- mais il est sans ambiguite le notre, et il pese
    # plusieurs centaines de Mo. Le marqueur non plus n'y est pas : c'est lui qui
    # dit aux hooks qu'ils gouvernent une installation.
    shutil.rmtree(cible / CHARGE / ".venv", ignore_errors=True)
    (cible / MARQUEUR_INSTALL).unlink(missing_ok=True)
    (cible / MANIFESTE).unlink(missing_ok=True)

    # Le dossier de charge utile n'est PAS efface en bloc. Un `rmtree` emportait
    # les fichiers que la boucle ci-dessus venait d'epargner parce que l'hote les
    # avait modifies : ils etaient annonces conserves, et supprimes. Il emportait
    # aussi ce que l'hote avait pu deposer la de son propre chef. On retire donc
    # fichier par fichier -- c'est deja fait -- puis on elague les dossiers
    # devenus vides, ce qui fait disparaitre `.ai_wrapper/` en entier dans le cas
    # normal, et le laisse debout avec exactement ce qui n'etait pas a nous
    # sinon.
    _elaguer_dossiers_vides(cible / CHARGE)

    print("[ok] passerelle retiree.")
    if gardes:
        print(f"[--] {len(gardes)} fichier(s) conserve(s), modifies depuis l'installation :")
        for garde in gardes:
            print(f"     {garde}")
    if (cible / CHARGE).exists():
        print(f"[--] {CHARGE}/ subsiste : il porte encore des fichiers qui ne sont pas a nous.")
    print("     Les dossiers .claude/, .vibe/ et .github/ sont laisses en place.")
    if etat_trust_vibe(cible):
        print(f"[--] Le dossier reste approuve dans Mistral Vibe ({TRUST_FILE}).")
        print("     A retirer a la main : cette liste est un reglage de la machine, pas du depot.")
    return 0


def _elaguer_dossiers_vides(racine: Path) -> None:
    """Supprime les dossiers vides sous `racine`, puis `racine` si elle l'est."""
    if not racine.is_dir():
        return
    for dossier, _, _ in os.walk(racine, topdown=False):
        # `OSError` = non vide : il reste quelque chose qui n'est pas a nous.
        with contextlib.suppress(OSError):
            Path(dossier).rmdir()


#: Liste des dossiers approuves de Mistral Vibe. Lue seulement pour dire, au
#: retrait, qu'il y reste une entree -- ce fichier vit dans le profil de
#: l'utilisateur, hors du depot, et une desinstallation n'a pas a y ecrire.
TRUST_FILE = Path.home() / ".vibe" / "trusted_folders.toml"


def etat_trust_vibe(cible: Path) -> bool:
    """Vrai si le `.vibe` de la cible figure encore dans les dossiers approuves.

    Seule la liste `trusted` est lue : une entree dans `untrusted` dit
    exactement le contraire, et la signaler comme un reliquat serait faux.
    """
    try:
        texte = TRUST_FILE.read_text(encoding="utf-8")
    except OSError:
        return False
    # Ancre en debut de ligne : sans elle, `untrusted = [...]` correspondrait
    # aussi, puisqu'il se termine par le meme mot.
    bloc = re.search(r"^[ \t]*trusted[ \t]*=[ \t]*\[(.*?)\]", texte, re.S | re.M)
    if not bloc:
        return False
    vise = os.path.normcase(os.path.normpath(os.path.realpath(cible / ".vibe")))
    # Les chaines TOML de base partagent les regles d'echappement du JSON.
    return any(
        os.path.normcase(os.path.normpath(json.loads(t))) == vise
        for t in re.findall(r'"(?:[^"\\]|\\.)*"', bloc.group(1))
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Installe la passerelle aiw dans un depot tiers.")
    parser.add_argument("cible", help="Racine du depot ou installer la passerelle.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="N'ecrit rien ; sort en 1 si derive.")
    mode.add_argument("--update", action="store_true", help="Met a jour une installation existante.")
    mode.add_argument("--uninstall", action="store_true", help="Retire la passerelle.")
    args = parser.parse_args()

    cible = Path(args.cible).expanduser().resolve()
    if not cible.is_dir():
        print(f"[!!] Dossier introuvable : {cible}")
        return 2
    if cible == SOURCE:
        print("[!!] La cible est le depot source lui-meme.")
        print("     La passerelle s'y developpe ; elle ne s'y installe pas.")
        return 2

    if args.check:
        return verifier(cible)
    if args.uninstall:
        return desinstaller(cible)
    return installer(cible, mise_a_jour=args.update)


if __name__ == "__main__":
    raise SystemExit(main())
