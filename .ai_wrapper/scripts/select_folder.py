#!/usr/bin/env python3
"""Ouvre un selecteur de dossier et ecrit le chemin choisi sur stdout.

Ce script ne fait que **demander**. Il n'installe rien, ne configure rien et
n'ecrit aucun fichier : c'est ce qui permet de l'appeler depuis n'importe ou
sans se demander ce qu'il va toucher. L'orchestration, elle, vit dans
`integrate.bat` et `integrate.sh` -- en batch et en shell a dessein, parce que
ces deux-la ne sont pas lancables depuis un agent.

Meme partage des flux que `find_python.py`, et pour la meme raison : **stdout ne
porte que le chemin**, tout le reste part sur stderr. L'appelant lit donc une
ligne, sans avoir a demeler un message d'un resultat.

Codes de sortie :
    0  un dossier a ete choisi, son chemin est sur stdout ;
    1  l'utilisateur a annule -- ce n'est pas une erreur, et rien ne doit
       s'afficher comme telle ;
    2  aucun selecteur n'est disponible sur cette machine.

La distinction entre 1 et 2 est le seul renseignement utile ici : une annulation
se respecte en silence, une absence de selecteur demande une action. Les
confondre ferait afficher « installation interrompue » a quelqu'un qui vient
simplement de cliquer sur Annuler.
"""

from __future__ import annotations

import sys

_SANS_TKINTER = """\
[!!] tkinter est absent de cet interpreteur : aucune fenetre de selection ne
     peut s'ouvrir.

     Indiquez le dossier directement en argument :
         {usage}

     Ou prenez une distribution qui embarque tkinter (installateur python.org,
     WinPython, `uv python install 3.12`). Sous Debian ou Ubuntu :
         sudo apt install python3-tk
"""


def choisir(titre: str, usage: str) -> int:
    try:
        import tkinter
        from tkinter import filedialog
    except Exception:
        sys.stderr.write(_SANS_TKINTER.format(usage=usage))
        return 2

    try:
        racine = tkinter.Tk()
    except Exception as exc:
        # Pas d'affichage disponible : session SSH sans X11, service, conteneur.
        # Le cas est distinct d'un tkinter absent, mais appelle la meme reponse.
        sys.stderr.write(f"[!!] Aucun affichage graphique disponible : {exc}\n\n")
        sys.stderr.write(f"     Indiquez le dossier en argument :\n         {usage}\n")
        return 2

    racine.withdraw()
    # Sans cela la fenetre s'ouvre derriere le terminal sous Windows et sous
    # macOS, et l'installation parait figee alors qu'elle attend un clic.
    racine.attributes("-topmost", True)
    try:
        choix = filedialog.askdirectory(title=titre, mustexist=True)
    finally:
        racine.destroy()

    if not choix:
        sys.stderr.write("[--] Selection annulee.\n")
        return 1

    sys.stdout.write(choix)
    return 0


def main() -> int:
    titre = sys.argv[1] if len(sys.argv) > 1 else "Choisissez un dossier"
    usage = sys.argv[2] if len(sys.argv) > 2 else "<commande> <chemin-du-depot>"
    return choisir(titre, usage)


if __name__ == "__main__":
    raise SystemExit(main())
