"""Fenetre de supervision du controle navigateur delegue.

Processus separe, lance par `overlay.py`. Il affiche, par-dessus toutes les
fenetres, ce que l'agent fait du navigateur, et offre un bouton pour reprendre
la main immediatement.

Protocole, en JSON une ligne par message :

* sortie : `{"ready": true}` des que la fenetre est affichee -- sans ce message
  le controle n'est pas accorde ;
* entree : `{"action": "..."}` a chaque action de l'agent ;
* sortie : `{"revoked": true, "reason": "..."}` quand l'utilisateur reprend la
  main, `{"expired": true}` a l'echeance.

La fenetre est volontairement sans bordure et toujours au-dessus : elle ne doit
pas pouvoir etre masquee par la fenetre qu'elle surveille. Le texte est blanc
cerne de noir pour rester lisible quel que soit le fond.
"""

from __future__ import annotations

import contextlib
import json
import queue
import sys
import threading
import time
from typing import Any

#: Couleur rendue transparente sous Windows. Un magenta pur n'apparait dans
#: aucun theme, donc rien d'utile ne devient invisible par accident.
_TRANSPARENT = "#ff00ff"
_LARGEUR = 560
_HAUTEUR = 300
_MARGE = 24
#: Nombre d'actions conservees a l'ecran.
_HISTORIQUE = 8


def _emit(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _compte_a_rebours(restant: int) -> str:
    """Duree restante, lisible a l'echelle ou elle est affichee.

    Le controle navigateur se compte en minutes, l'autovalidation peut se
    compter en heures : `1439:59` se lit comme un temps de course, pas comme
    « il reste presque une journee ».
    """
    heures, reste = divmod(restant, 3600)
    minutes, secondes = divmod(reste, 60)
    if heures:
        return f"{heures} h {minutes:02d} min"
    return f"{minutes}:{secondes:02d}"


def _lire_entree(fil: queue.Queue) -> None:
    """Lit les annonces du serveur jusqu'a fermeture du tube."""
    for ligne in sys.stdin:
        ligne = ligne.strip()
        if not ligne:
            continue
        try:
            fil.put(json.loads(ligne))
        except json.JSONDecodeError:
            continue
    fil.put({"stdin_closed": True})


def main() -> int:
    try:
        payload = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
    except json.JSONDecodeError:
        payload = {}
    minutes = int(payload.get("minutes", 10))
    # Les libelles viennent de l'appelant : le controle navigateur et
    # l'autovalidation ne supervisent pas la meme chose, et une fenetre qui
    # annoncerait le navigateur pendant qu'on ecrit un classeur mentirait sur ce
    # qu'elle montre.
    titre = str(payload.get("titre") or "aiw - controle navigateur")
    entete = str(payload.get("entete") or "L'agent pilote le navigateur")

    try:
        import tkinter as tk
    except Exception as exc:  # noqa: BLE001 - remonte au serveur, qui refusera
        _emit({"ready": False, "error": f"tkinter absent : {exc}"})
        return 2

    root = tk.Tk()
    root.title(titre)
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    ecran = root.winfo_screenwidth()
    root.geometry(f"{_LARGEUR}x{_HAUTEUR}+{max(0, ecran - _LARGEUR - _MARGE)}+{_MARGE}")

    # Le fond disparait la ou c'est possible ; ailleurs on retombe sur une
    # fenetre semi-opaque, ce qui reste lisible et non bloquant.
    fond = _TRANSPARENT
    try:
        root.attributes("-transparentcolor", _TRANSPARENT)
    except tk.TclError:
        fond = "#101014"
        with contextlib.suppress(tk.TclError):
            root.attributes("-alpha", 0.82)

    canvas = tk.Canvas(root, width=_LARGEUR, height=_HAUTEUR, bg=fond, highlightthickness=0)
    canvas.pack(fill="both", expand=True)

    etat: dict[str, Any] = {"actions": [], "fin": time.monotonic() + minutes * 60, "clos": False}

    def texte_ombre(x: int, y: int, contenu: str, taille: int, gras: bool = False) -> None:
        """Ecrit en blanc cerne de noir : lisible sur n'importe quel fond."""
        police = ("Segoe UI", taille, "bold" if gras else "normal")
        for dx, dy in ((-2, 0), (2, 0), (0, -2), (0, 2), (-1, -1), (1, 1), (-1, 1), (1, -1)):
            canvas.create_text(
                x + dx, y + dy, text=contenu, fill="black", font=police, anchor="nw", width=_LARGEUR - 40
            )
        canvas.create_text(
            x, y, text=contenu, fill="white", font=police, anchor="nw", width=_LARGEUR - 40
        )

    def revoquer(raison: str) -> None:
        if etat["clos"]:
            return
        etat["clos"] = True
        _emit({"revoked": True, "reason": raison})
        root.destroy()

    def redessiner() -> None:
        canvas.delete("all")
        restant = max(0, int(etat["fin"] - time.monotonic()))

        texte_ombre(20, 16, entete, 13, gras=True)
        texte_ombre(
            20,
            42,
            f"Reprise automatique de la main dans {_compte_a_rebours(restant)}",
            10,
        )

        y = 76
        if etat["actions"]:
            for ligne in etat["actions"][-_HISTORIQUE:]:
                texte_ombre(20, y, f"• {ligne}", 10)
                y += 22
        else:
            texte_ombre(20, y, "• (aucune action pour l'instant)", 10)

        # Bouton dessine sur le canvas : un widget classique ne s'affiche pas
        # correctement sur un fond rendu transparent.
        haut = _HAUTEUR - 52
        canvas.create_rectangle(
            20, haut, 250, haut + 34, fill="#8b1a1a", outline="white", width=2, tags="stop"
        )
        canvas.create_text(
            135,
            haut + 17,
            text="Reprendre la main",
            fill="white",
            font=("Segoe UI", 11, "bold"),
            tags="stop",
        )
        canvas.tag_bind("stop", "<Button-1>", lambda _e: revoquer("Revoque par l'utilisateur."))

        if restant <= 0:
            etat["clos"] = True
            _emit({"expired": True})
            root.destroy()

    def battement() -> None:
        if etat["clos"]:
            return
        try:
            while True:
                message = fil.get_nowait()
                if message.get("stdin_closed"):
                    # Le serveur a disparu : plus personne a superviser.
                    revoquer("Le serveur a ferme la liaison.")
                    return
                if message.get("action"):
                    etat["actions"].append(str(message["action"]))
        except queue.Empty:
            pass
        redessiner()
        root.after(250, battement)

    fil: queue.Queue = queue.Queue()
    threading.Thread(target=_lire_entree, args=(fil,), daemon=True).start()

    root.protocol("WM_DELETE_WINDOW", lambda: revoquer("Fenetre fermee."))
    root.bind("<Escape>", lambda _e: revoquer("Revoque au clavier (Echap)."))

    redessiner()
    root.update_idletasks()
    root.update()
    _emit({"ready": True})

    root.after(250, battement)
    root.mainloop()

    if not etat["clos"]:
        _emit({"revoked": True, "reason": "Fenetre disparue."})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
