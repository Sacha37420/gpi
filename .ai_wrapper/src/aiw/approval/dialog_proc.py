"""Processus d'affichage des dialogues de validation.

Lance par `aiw.approval.gate`, jamais importe par le serveur MCP. Lit une
demande JSON sur `stdin`, affiche un dialogue **natif**, ecrit la reponse JSON
sur `stdout`.

Ce module n'utilise que la bibliotheque standard : il doit pouvoir s'afficher
meme si le reste de l'environnement est casse. Les differents dos d'ane sont
essayes dans l'ordre jusqu'a ce que l'un fonctionne :

===========  =========================================================
`tk`         Tkinter -- Windows, macOS, Linux (X11/Wayland). Seul dos
             d'ane capable d'afficher un apercu detaille scrollable.
`windows`    `MessageBoxW` via ctypes -- repli Windows sans Tkinter.
`osascript`  `display dialog` -- repli macOS.
`zenity`     Repli Linux GNOME.
`kdialog`    Repli Linux KDE.
`console`    Question sur le terminal (`/dev/tty` ou `CONIN$`), dernier
             recours pour une machine sans serveur graphique.
===========  =========================================================

Si aucun ne fonctionne, la reponse est une erreur -- et le parent **refuse**
l'action. L'absence de canal de validation n'autorise jamais rien.

**Un refus est un clic, jamais une panne.** `zenity` et `kdialog` rendent un
code non nul aussi bien quand l'utilisateur clique « Refuser » que quand ils
n'ont pas pu ouvrir de fenetre. Lire le seul code de retour faisait donc
d'un serveur lance sans acces a l'ecran une suite de « refus de
l'utilisateur » tombes en 100 ms -- inscrits au journal a son nom, et
presentes a l'agent comme une decision a respecter plutot qu'une panne a
signaler. `_exiger_un_ecran()` et `_panne_d_affichage()` separent les deux :
une panne rend ce dos d'ane indisponible, et le parent leve alors
`ApprovalUnavailable` -- l'action reste refusee, mais le motif est vrai.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from typing import Any

SESSION_LABEL = "Approuver pour la session"

#: Lignes de detail affichees dans la grille du dialogue Tk. La grille ne defile
#: pas ; au-dela, le surplus part dans le corps, qui defile. Un apercu d'export
#: cartographique porte une ligne par fichier, par reserve de format, par
#: litteral et par source : il n'a pas de plafond naturel, et sans celui-ci la
#: fenetre depasse l'ecran en emportant ses boutons avec elle.
_MAX_LIGNES_DETAIL = 14
_KIND_TITLES = {
    "navigateur": "Action navigateur",
    "excel": "Ecriture Excel",
    "word": "Ecriture Word",
    "powerpoint": "Ecriture PowerPoint",
    "commande": "Execution de commande",
    "fichier": "Ecriture de fichier texte",
    "cartographie": "Action cartographique",
}


class Unavailable(RuntimeError):
    """Ce dos d'ane ne peut pas s'afficher ici ; essayer le suivant."""


#: Codes de retour de `zenity` et `kdialog` qui correspondent a une fenetre
#: reellement affichee : 0 pour « Approuver » / « Oui » / « OK », 1 pour
#: « Refuser » / « Non » / « Annuler » ou la fermeture. Tout autre code --
#: -1 de zenity, 255, un signal (-6 quand Qt avorte faute d'ecran) -- est une
#: panne.
_CODES_D_UNE_FENETRE = frozenset({0, 1})

#: Ce qu'ecrivent GTK et Qt quand ils ne joignent aucun serveur d'affichage.
#: Leur code de retour vaut alors souvent 1, comme un clic sur « Refuser » :
#: c'est ce message, et lui seul, qui les distingue.
_ECRAN_INJOIGNABLE = re.compile(
    r"(cannot|could not|couldn't|unable to|failed to) (open|connect to) (the )?display",
    re.IGNORECASE,
)


def _exiger_un_ecran(nom: str) -> None:
    """Refuse de lancer un dialogue X11/Wayland sans serveur d'affichage.

    Sans `DISPLAY` ni `WAYLAND_DISPLAY`, `zenity` et `kdialog` echouent a coup
    sur ; le dire avant de les lancer rend le motif exact au lieu de le
    deduire d'un code de retour.
    """
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        raise Unavailable(
            f"{nom} : aucun affichage (ni DISPLAY ni WAYLAND_DISPLAY dans "
            "l'environnement du serveur aiw)"
        )


def _panne_d_affichage(nom: str, proc: subprocess.CompletedProcess[str]) -> None:
    """Leve `Unavailable` si le processus n'a pas pu afficher sa fenetre."""
    erreur = (proc.stderr or "").strip()
    if proc.returncode not in _CODES_D_UNE_FENETRE:
        raise Unavailable(
            f"{nom} s'est arrete avec le code {proc.returncode} sans afficher de fenetre"
            + (f" : {erreur[-300:]}" if erreur else "")
        )
    if _ECRAN_INJOIGNABLE.search(erreur):
        raise Unavailable(f"{nom} n'a pas pu joindre l'ecran : {erreur[-300:]}")


# --------------------------------------------------------------------- mise en forme


def _title(payload: dict[str, Any]) -> str:
    kind = str(payload.get("kind", "action"))
    return f"Validation requise - {_KIND_TITLES.get(kind, kind)}"


def _plain_text(payload: dict[str, Any], *, body_limit: int = 1500) -> str:
    """Version texte de la demande, pour les dos d'ane sans mise en page."""
    lines = [str(payload.get("action", ""))]
    details = payload.get("details") or []
    if details:
        lines.append("")
        for item in details:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                lines.append(f"{item[0]} : {item[1]}")
    body = str(payload.get("body") or "")
    if body:
        lines.append("")
        lines.append(body[:body_limit] + ("\n...[tronque]" if len(body) > body_limit else ""))
    if payload.get("risk") == "eleve":
        lines.append("")
        lines.append("[!] Risque eleve : cette action peut agir hors du perimetre attendu.")
    return "\n".join(lines)


# ------------------------------------------------------------------------------ Tk

#: Couleurs du graphe de chantier, par forme de noeud. Mêmes tons que le reste
#: du dialogue (`#1a4f8b` est deja l'accent normal, `#f6f7f9` le fond du corps
#: de texte) : le graphe est une aide posee dans la meme fenetre, pas un widget
#: etranger.
_COULEURS_NOEUD = {
    "debut": ("#eaf3ea", "#2e7d32"),
    "fin": ("#e8f0fa", "#1a4f8b"),
    "action": ("#f6f7f9", "#555555"),
}


def _figures_du_graphe(graphe: dict[str, Any]) -> list[dict[str, Any]]:
    """Traduit un graphe déjà positionné (`chantier_graphe.graphe_depuis_structure`)
    en une liste de primitives de dessin -- aucun import de `tkinter` ici, donc
    testable sans affichage.

    Ne lève jamais : une entree mal formee produit une liste partielle plutot
    que de faire echouer tout le dialogue (condition n°1 du §4.3 -- le texte
    doit rester lisible meme si le graphe se degrade).
    """
    figures: list[dict[str, Any]] = []
    for arete in graphe.get("aretes") or []:
        points = arete.get("points") or []
        plats = [coordonnee for point in points for coordonnee in point]
        if len(plats) >= 4:
            figures.append({"kind": "ligne", "points": plats})
            libelle = str(arete.get("libelle") or "").strip()
            if libelle:
                milieu = len(points) // 2
                cx, cy = points[milieu]
                figures.append({"kind": "texte_arete", "x": cx, "y": cy - 8, "text": libelle})

    for noeud in graphe.get("noeuds") or []:
        try:
            x, y = float(noeud["x"]), float(noeud["y"])
            largeur, hauteur = float(noeud["largeur"]), float(noeud["hauteur"])
        except (KeyError, TypeError, ValueError):
            continue
        remplissage, contour = _COULEURS_NOEUD.get(str(noeud.get("forme")), _COULEURS_NOEUD["action"])
        figures.append(
            {
                "kind": "rect",
                "x0": x,
                "y0": y,
                "x1": x + largeur,
                "y1": y + hauteur,
                "fill": remplissage,
                "outline": contour,
            }
        )
        lignes = noeud.get("lignes") or [""]
        figures.append(
            {
                "kind": "texte_noeud",
                "x": x + largeur / 2,
                "y": y + hauteur / 2,
                "text": "\n".join(str(ligne) for ligne in lignes),
                "width": max(1, int(largeur) - 16),
            }
        )
    return figures


def _canvas_graphe(parent: Any, graphe: dict[str, Any]) -> Any:
    """Un `tk.Canvas` scrollable peint depuis les primitives de `_figures_du_graphe`.

    C'est le seul endroit qui importe `tkinter` pour le graphe : le calcul de
    la disposition (rangs, ordre, positions) vient déjà fait du serveur --
    cette fonction ne fait que peindre des rectangles, des lignes et du texte a
    des coordonnees qu'elle n'a pas choisies.
    """
    import tkinter as tk

    largeur_totale = float(graphe.get("largeur") or 400.0)
    hauteur_totale = float(graphe.get("hauteur") or 260.0)

    cadre = tk.Frame(parent, bg="#ffffff")
    canvas = tk.Canvas(
        cadre,
        width=min(largeur_totale, 700.0),
        height=min(hauteur_totale, 320.0),
        scrollregion=(0, 0, largeur_totale, hauteur_totale),
        bg="#fbfbfc",
        highlightthickness=1,
        highlightbackground="#dddddd",
    )
    from tkinter import ttk

    vbar = ttk.Scrollbar(cadre, orient="vertical", command=canvas.yview)
    hbar = ttk.Scrollbar(cadre, orient="horizontal", command=canvas.xview)
    canvas.configure(yscrollcommand=vbar.set, xscrollcommand=hbar.set)
    canvas.grid(row=0, column=0, sticky="nsew")
    vbar.grid(row=0, column=1, sticky="ns")
    hbar.grid(row=1, column=0, sticky="ew")
    cadre.rowconfigure(0, weight=1)
    cadre.columnconfigure(0, weight=1)

    for figure in _figures_du_graphe(graphe):
        kind = figure["kind"]
        if kind == "rect":
            canvas.create_rectangle(
                figure["x0"], figure["y0"], figure["x1"], figure["y1"],
                fill=figure["fill"], outline=figure["outline"], width=1.4,
            )
        elif kind == "ligne":
            canvas.create_line(*figure["points"], fill="#555555", width=1.4, arrow="last")
        elif kind == "texte_noeud":
            canvas.create_text(
                figure["x"], figure["y"], text=figure["text"], width=figure["width"],
                justify="center", font=("TkDefaultFont", 9), fill="#111111",
            )
        elif kind == "texte_arete":
            canvas.create_text(
                figure["x"], figure["y"], text=figure["text"],
                font=("TkDefaultFont", 8), fill="#555555",
            )
    return cadre


def _tk_approval(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        import tkinter as tk
        from tkinter import ttk
    except ImportError as exc:  # pragma: no cover - depend de l'installation
        raise Unavailable(f"tkinter absent : {exc}") from exc

    try:
        root = tk.Tk()
    except Exception as exc:  # TclError, pas d'affichage disponible
        raise Unavailable(f"pas d'affichage graphique : {exc}") from exc

    high_risk = payload.get("risk") == "eleve"
    accent = "#b3261e" if high_risk else "#1a4f8b"
    outcome: dict[str, Any] = {
        "approved": False,
        "scope": "once",
        "reason": "Fenetre fermee sans reponse.",
    }

    root.title(_title(payload))
    root.minsize(560, 380)
    root.configure(bg="#ffffff")

    header = tk.Frame(root, bg=accent)
    header.pack(fill="x")
    tk.Label(
        header,
        text=_title(payload).upper(),
        bg=accent,
        fg="#ffffff",
        font=("TkDefaultFont", 10, "bold"),
        anchor="w",
        padx=14,
        pady=8,
    ).pack(fill="x")

    main = tk.Frame(root, bg="#ffffff", padx=14, pady=12)
    main.pack(fill="both", expand=True)

    tk.Label(
        main,
        text=str(payload.get("action", "")),
        bg="#ffffff",
        fg="#111111",
        font=("TkDefaultFont", 11, "bold"),
        wraplength=660,
        justify="left",
        anchor="w",
    ).pack(fill="x")

    details = [d for d in (payload.get("details") or []) if isinstance(d, (list, tuple))]
    # La grille ne defile pas : au-dela de ce nombre de lignes, le surplus part
    # dans le corps, qui defile. Un apercu d'export peut porter une ligne par
    # fichier, par reserve de format, par litteral et par source -- il n'y a pas
    # de plafond naturel, et la fenetre doit rester lisible sans en avoir un.
    visibles = details[:_MAX_LIGNES_DETAIL]
    surplus = details[_MAX_LIGNES_DETAIL:]

    body = str(payload.get("body") or "")
    if surplus:
        reste = "\n".join(f"{item[0]} : {item[1]}" for item in surplus)
        body = f"Suite des details ({len(surplus)} lignes)\n\n{reste}" + (
            f"\n\n{body}" if body else ""
        )

    if visibles:
        grid = tk.Frame(main, bg="#ffffff")
        grid.pack(fill="x", pady=(10, 0))
        for row, item in enumerate(visibles):
            tk.Label(
                grid,
                text=f"{item[0]} :",
                bg="#ffffff",
                fg="#555555",
                anchor="ne",
                width=16,
                justify="right",
            ).grid(row=row, column=0, sticky="ne", pady=1)
            tk.Label(
                grid,
                text=str(item[1]),
                bg="#ffffff",
                fg="#111111",
                anchor="nw",
                wraplength=520,
                justify="left",
            ).grid(row=row, column=1, sticky="nw", padx=(8, 0), pady=1)
        if surplus:
            tk.Label(
                grid,
                text=f"+ {len(surplus)} autre(s) ligne(s), dans le detail ci-dessous.",
                bg="#ffffff",
                fg="#555555",
                anchor="nw",
                justify="left",
            ).grid(row=len(visibles), column=1, sticky="nw", padx=(8, 0), pady=(4, 1))

    # Le graphe est une aide posee au-dessus du texte, jamais a sa place : si
    # le dessin echoue pour quelque raison que ce soit -- donnee malformee,
    # tkinter degrade -- la fenetre continue de montrer tout ce qu'il faut pour
    # decider (condition n°1, §4.3 du to_do de refonte cartographique).
    graphe = payload.get("graphe")
    if isinstance(graphe, dict) and graphe.get("noeuds"):
        with contextlib.suppress(Exception):
            tk.Label(
                main,
                text="Graphe du chantier",
                bg="#ffffff",
                fg="#555555",
                font=("TkDefaultFont", 9, "bold"),
                anchor="w",
            ).pack(fill="x", pady=(12, 2))
            _canvas_graphe(main, graphe).pack(fill="both", expand=True)

    if body:
        box = tk.Frame(main, bg="#ffffff")
        box.pack(fill="both", expand=True, pady=(12, 0))
        text = tk.Text(
            box,
            wrap="none",
            height=14,
            font="TkFixedFont",
            bg="#f6f7f9",
            fg="#111111",
            relief="solid",
            borderwidth=1,
        )
        vbar = ttk.Scrollbar(box, orient="vertical", command=text.yview)
        hbar = ttk.Scrollbar(box, orient="horizontal", command=text.xview)
        text.configure(yscrollcommand=vbar.set, xscrollcommand=hbar.set)
        text.grid(row=0, column=0, sticky="nsew")
        vbar.grid(row=0, column=1, sticky="ns")
        hbar.grid(row=1, column=0, sticky="ew")
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)
        text.insert("1.0", body)
        text.configure(state="disabled")

    if high_risk:
        tk.Label(
            main,
            text="Risque eleve : une fois lancee, cette action peut agir hors du "
            "perimetre attendu. La validation ne sera pas memorisee.",
            bg="#fdecea",
            fg="#7a1a12",
            wraplength=660,
            justify="left",
            anchor="w",
            padx=8,
            pady=6,
        ).pack(fill="x", pady=(10, 0))

    footer = tk.Frame(root, bg="#f1f2f4", padx=14, pady=10)
    # `before=main` place le pied de page **avant** le corps dans l'ordre
    # d'empaquetage, et `side="bottom"` l'ancre en bas. Tk alloue l'espace dans
    # cet ordre : les boutons sont donc servis les premiers et ne peuvent plus
    # etre pousses hors de l'ecran par un corps trop long. Sans cela, un apercu
    # d'une trentaine de lignes rend la fenetre inutilisable -- il ne reste que
    # la croix, qui compte comme un refus alors que personne n'a decide.
    footer.pack(side="bottom", fill="x", before=main)

    session_var = tk.BooleanVar(value=False)
    choices = [int(c) for c in payload.get("session_choices") or []] or [10]
    defaut = int(payload.get("session_minutes", choices[0]))
    duree_var = tk.StringVar(value=str(defaut if defaut in choices else choices[0]))

    if payload.get("allow_session"):
        ligne = tk.Frame(footer, bg="#f1f2f4")
        ligne.pack(side="top", fill="x", pady=(0, 8))
        tk.Checkbutton(
            ligne,
            text="Ne plus me demander pour cette cible pendant",
            variable=session_var,
            bg="#f1f2f4",
            anchor="w",
        ).pack(side="left")
        selecteur = ttk.Combobox(
            ligne,
            textvariable=duree_var,
            values=[str(c) for c in choices],
            width=4,
            state="readonly",
        )
        selecteur.pack(side="left", padx=(4, 4))
        tk.Label(ligne, text="minutes", bg="#f1f2f4").pack(side="left")

    countdown = tk.Label(footer, text="", bg="#f1f2f4", fg="#555555")
    countdown.pack(side="left")

    def finish(approved: bool, reason: str, *, expire: bool = False) -> None:
        outcome["approved"] = approved
        outcome["expire"] = expire
        outcome["scope"] = "session" if (approved and session_var.get()) else "once"
        if outcome["scope"] == "session":
            with contextlib.suppress(ValueError):
                outcome["session_minutes"] = int(duree_var.get())
        outcome["reason"] = reason
        root.destroy()

    approve_btn = tk.Button(
        footer,
        text="Approuver",
        width=14,
        command=lambda: finish(True, "Approuve par l'utilisateur."),
    )
    approve_btn.pack(side="right", padx=(8, 0))
    refuse_btn = tk.Button(
        footer,
        text="Refuser",
        width=14,
        command=lambda: finish(False, "Refuse par l'utilisateur."),
    )
    refuse_btn.pack(side="right")

    root.protocol("WM_DELETE_WINDOW", lambda: finish(False, "Fenetre fermee."))
    root.bind("<Escape>", lambda _e: finish(False, "Refuse (Echap)."))
    # Le bouton par defaut est *Refuser* : une frappe reflexe ne doit jamais
    # valider une action.
    refuse_btn.focus_set()

    remaining = int(payload.get("timeout_seconds", 300))

    def tick() -> None:
        nonlocal remaining
        if remaining <= 0:
            finish(False, "Delai depasse sans reponse : refus automatique.", expire=True)
            return
        countdown.configure(text=f"Refus automatique dans {remaining // 60:d}:{remaining % 60:02d}")
        remaining -= 1
        root.after(1000, tick)

    tick()

    root.update_idletasks()
    ecran_w, ecran_h = root.winfo_screenwidth(), root.winfo_screenheight()
    # La taille est **bornee a l'ecran**, et pas seulement positionnee : une
    # fenetre plus haute que l'ecran laisse ses boutons hors d'atteinte, et une
    # validation qu'on ne peut pas donner n'est pas une validation.
    width = min(root.winfo_width(), int(ecran_w * 0.9))
    height = min(root.winfo_height(), int(ecran_h * 0.85))
    x = max(0, (ecran_w - width) // 2)
    y = max(0, (ecran_h - height) // 3)
    root.geometry(f"{width}x{height}+{x}+{y}")
    root.maxsize(ecran_w, ecran_h)
    root.resizable(True, True)
    root.attributes("-topmost", True)
    root.lift()
    with contextlib.suppress(Exception):  # certains gestionnaires de fenetres refusent
        root.focus_force()
    root.mainloop()

    return {"ok": True, "backend": "tk", **outcome}


def _tk_folder(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        import tkinter as tk
        from tkinter import filedialog
    except ImportError as exc:  # pragma: no cover
        raise Unavailable(f"tkinter absent : {exc}") from exc
    try:
        root = tk.Tk()
    except Exception as exc:
        raise Unavailable(f"pas d'affichage graphique : {exc}") from exc
    root.withdraw()
    root.attributes("-topmost", True)
    chosen = filedialog.askdirectory(
        title="Choisir le dossier dans lequel l'IA sera autorisee a travailler",
        initialdir=payload.get("initial") or os.path.expanduser("~"),
        mustexist=True,
    )
    root.destroy()
    return {"ok": True, "backend": "tk", "path": chosen or ""}


# ------------------------------------------------------------------------- Windows


def _windows_approval(payload: dict[str, Any]) -> dict[str, Any]:
    if sys.platform != "win32":
        raise Unavailable("dos d'ane reserve a Windows")
    import ctypes

    mb_yesno = 0x00000004
    mb_iconwarning = 0x00000030
    mb_defbutton2 = 0x00000100  # le bouton par defaut est "Non"
    mb_systemmodal = 0x00001000
    mb_setforeground = 0x00010000
    mb_topmost = 0x00040000
    flags = mb_yesno | mb_iconwarning | mb_defbutton2
    flags |= mb_systemmodal | mb_setforeground | mb_topmost

    text = _plain_text(payload) + "\n\nAutoriser cette action ?"
    ret = ctypes.windll.user32.MessageBoxW(None, text, _title(payload), flags)  # type: ignore[attr-defined]
    approved = ret == 6  # IDYES
    return {
        "ok": True,
        "backend": "windows-messagebox",
        "approved": approved,
        "scope": "once",
        "reason": "Approuve." if approved else "Refuse.",
    }


def _windows_folder(payload: dict[str, Any]) -> dict[str, Any]:
    # Sans Tkinter, il n'existe pas de selecteur de dossier accessible en pur
    # ctypes sans reimplementer IFileDialog. On bascule sur la saisie console.
    raise Unavailable("selecteur de dossier natif indisponible sans tkinter")


# --------------------------------------------------------------------------- macOS


def _osascript_approval(payload: dict[str, Any]) -> dict[str, Any]:
    exe = shutil.which("osascript")
    if not exe:
        raise Unavailable("osascript introuvable")
    text = _plain_text(payload, body_limit=800).replace("\\", "\\\\").replace('"', '\\"')
    title = _title(payload).replace('"', "'")
    script = (
        f'display dialog "{text}" with title "{title}" '
        'buttons {"Refuser", "Approuver"} default button "Refuser" with icon caution'
    )
    proc = subprocess.run([exe, "-e", script], capture_output=True, text=True)
    # Les deux boutons sont des boutons ordinaires : un clic, meme sur
    # « Refuser », rend 0. Un code non nul hors annulation (-128, Echap) est une
    # panne de `osascript`, pas une decision.
    if proc.returncode != 0 and "-128" not in (proc.stderr or ""):
        raise Unavailable(
            f"osascript s'est arrete avec le code {proc.returncode} : "
            f"{(proc.stderr or '').strip()[-300:]}"
        )
    approved = proc.returncode == 0 and "Approuver" in (proc.stdout or "")
    return {
        "ok": True,
        "backend": "osascript",
        "approved": approved,
        "scope": "once",
        "reason": "Approuve." if approved else "Refuse ou annule.",
    }


def _osascript_folder(payload: dict[str, Any]) -> dict[str, Any]:
    exe = shutil.which("osascript")
    if not exe:
        raise Unavailable("osascript introuvable")
    script = (
        'POSIX path of (choose folder with prompt '
        '"Choisir le dossier autorise pour l\'IA")'
    )
    proc = subprocess.run([exe, "-e", script], capture_output=True, text=True)
    return {"ok": True, "backend": "osascript", "path": (proc.stdout or "").strip()}


# --------------------------------------------------------------------------- Linux


def _zenity_approval(payload: dict[str, Any]) -> dict[str, Any]:
    exe = shutil.which("zenity")
    if not exe:
        raise Unavailable("zenity introuvable")
    _exiger_un_ecran("zenity")
    args = [
        exe, "--question", "--no-markup", "--width", "760", "--height", "460",
        "--title", _title(payload),
        "--text", _plain_text(payload, body_limit=3000),
        "--ok-label", "Approuver", "--cancel-label", "Refuser", "--default-cancel",
    ]
    if payload.get("allow_session"):
        args += ["--extra-button", SESSION_LABEL]
    proc = subprocess.run(args, capture_output=True, text=True)
    _panne_d_affichage("zenity", proc)
    out = (proc.stdout or "").strip()
    if out == SESSION_LABEL:
        return {
            "ok": True, "backend": "zenity", "approved": True, "scope": "session",
            "reason": "Approuve pour la session.",
        }
    approved = proc.returncode == 0
    return {
        "ok": True, "backend": "zenity", "approved": approved, "scope": "once",
        "reason": "Approuve." if approved else "Refuse ou ferme.",
    }


def _zenity_folder(payload: dict[str, Any]) -> dict[str, Any]:
    exe = shutil.which("zenity")
    if not exe:
        raise Unavailable("zenity introuvable")
    _exiger_un_ecran("zenity")
    args = [exe, "--file-selection", "--directory", "--title",
            "Choisir le dossier autorise pour l'IA"]
    if payload.get("initial"):
        args += ["--filename", str(payload["initial"]).rstrip("/") + "/"]
    proc = subprocess.run(args, capture_output=True, text=True)
    _panne_d_affichage("zenity", proc)
    return {"ok": True, "backend": "zenity", "path": (proc.stdout or "").strip()}


def _kdialog_approval(payload: dict[str, Any]) -> dict[str, Any]:
    exe = shutil.which("kdialog")
    if not exe:
        raise Unavailable("kdialog introuvable")
    _exiger_un_ecran("kdialog")
    proc = subprocess.run(
        [exe, "--title", _title(payload), "--warningyesno",
         _plain_text(payload, body_limit=2000)],
        capture_output=True,
        text=True,
    )
    _panne_d_affichage("kdialog", proc)
    approved = proc.returncode == 0
    return {
        "ok": True, "backend": "kdialog", "approved": approved, "scope": "once",
        "reason": "Approuve." if approved else "Refuse.",
    }


def _kdialog_folder(payload: dict[str, Any]) -> dict[str, Any]:
    exe = shutil.which("kdialog")
    if not exe:
        raise Unavailable("kdialog introuvable")
    _exiger_un_ecran("kdialog")
    proc = subprocess.run(
        [exe, "--getexistingdirectory", payload.get("initial") or os.path.expanduser("~")],
        capture_output=True,
        text=True,
    )
    _panne_d_affichage("kdialog", proc)
    return {"ok": True, "backend": "kdialog", "path": (proc.stdout or "").strip()}


# ------------------------------------------------------------------------- console


def _open_tty() -> tuple[Any, Any]:
    """Terminal reel. Surtout pas `stdout` : il transporte la reponse JSON."""
    try:
        if os.name == "nt":
            return open("CONIN$", encoding="utf-8"), open("CONOUT$", "w", encoding="utf-8")
        return open("/dev/tty", encoding="utf-8"), open("/dev/tty", "w", encoding="utf-8")
    except OSError as exc:
        raise Unavailable(f"aucun terminal interactif : {exc}") from exc


def _console_approval(payload: dict[str, Any]) -> dict[str, Any]:
    fin, fout = _open_tty()
    with fin, fout:
        fout.write("\n" + "=" * 72 + "\n")
        fout.write(_title(payload) + "\n")
        fout.write("=" * 72 + "\n")
        fout.write(_plain_text(payload, body_limit=4000) + "\n")
        options = "[o]ui / [n]on" + (" / [s]ession" if payload.get("allow_session") else "")
        fout.write(f"\nAutoriser ? {options} (defaut : non) > ")
        fout.flush()
        answer = (fin.readline() or "").strip().lower()
    if answer in {"s", "session"} and payload.get("allow_session"):
        return {"ok": True, "backend": "console", "approved": True, "scope": "session",
                "reason": "Approuve pour la session."}
    approved = answer in {"o", "oui", "y", "yes"}
    return {"ok": True, "backend": "console", "approved": approved, "scope": "once",
            "reason": "Approuve." if approved else "Refuse (ou reponse vide)."}


def _console_folder(payload: dict[str, Any]) -> dict[str, Any]:
    fin, fout = _open_tty()
    with fin, fout:
        fout.write("\nChemin du dossier autorise pour l'IA (vide = annuler) > ")
        fout.flush()
        answer = (fin.readline() or "").strip().strip('"')
    return {"ok": True, "backend": "console", "path": answer}


def _console_secret(payload: dict[str, Any]) -> dict[str, Any]:
    """Repli sans interface graphique : saisie masquee dans le terminal.

    `getpass` lit sur le terminal reel et ecrit son invite ailleurs que sur
    `stdout` -- ce qui compte ici, puisque `stdout` transporte la reponse JSON.
    """
    from getpass import getpass

    _, fout = _open_tty()
    with fout:
        fout.write("\n" + "=" * 72 + "\n")
        fout.write(_secret_title(payload) + "\n")
        fout.write("=" * 72 + "\n")
        fout.write(_secret_text(payload) + "\n")
        fout.flush()
    try:
        valeur = getpass(f"{payload.get('label') or 'Secret'} (rien ne s'affiche) : ")
    except (EOFError, KeyboardInterrupt):
        return {"ok": True, "backend": "console", "cancelled": True, "secret": ""}
    return {"ok": True, "backend": "console", "cancelled": not valeur.strip(), "secret": valeur}


# -------------------------------------------------------------------------- secret


def _secret_title(payload: dict[str, Any]) -> str:
    return str(payload.get("titre") or "Enregistrer un secret")


def _secret_text(payload: dict[str, Any]) -> str:
    """Ce que l'utilisateur doit lire avant de coller quoi que ce soit.

    Trois renseignements, et ils comptent tous les trois : a quoi sert ce
    secret, ou il sera ecrit, et le fait qu'il ne repartira jamais vers l'agent.
    Sans le troisieme, coller une clef dans une fenetre ouverte par une IA est
    un acte de foi.
    """
    lignes = [str(payload.get("usage") or "")]
    chemin = str(payload.get("destination") or "")
    if chemin:
        lignes.append(f"Sera enregistre dans : {chemin}")
    lignes.append(
        "Cette valeur n'est jamais rendue a l'assistant, ni ecrite dans le "
        "journal d'audit. Elle ne se relit pas : elle se remplace ou s'efface."
    )
    return "\n\n".join(ligne for ligne in lignes if ligne)


def _tk_secret(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        import tkinter as tk
    except ImportError as exc:  # pragma: no cover
        raise Unavailable(f"tkinter absent : {exc}") from exc
    try:
        root = tk.Tk()
    except Exception as exc:
        raise Unavailable(f"pas d'affichage graphique : {exc}") from exc

    outcome: dict[str, Any] = {"cancelled": True, "secret": ""}
    root.title(_secret_title(payload))
    root.attributes("-topmost", True)
    root.resizable(False, False)

    cadre = tk.Frame(root, padx=18, pady=16)
    cadre.pack(fill="both", expand=True)
    tk.Label(
        cadre,
        text=_secret_text(payload),
        justify="left",
        wraplength=560,
        anchor="w",
    ).pack(fill="x")
    tk.Label(cadre, text=str(payload.get("label") or "Secret"), anchor="w").pack(
        fill="x", pady=(14, 2)
    )

    # `show="*"` est le point de toute la fenetre : une clef saisie en clair
    # pendant un partage d'ecran est une fuite, et la demonstration est
    # justement le cas ou l'on configure une passerelle devant temoins.
    champ = tk.Entry(cadre, show="*", width=64)
    champ.pack(fill="x")
    champ.focus_set()

    def valider(_event: Any = None) -> None:
        valeur = champ.get()
        outcome["secret"] = valeur
        outcome["cancelled"] = not valeur.strip()
        root.destroy()

    def annuler(_event: Any = None) -> None:
        outcome["secret"] = ""
        outcome["cancelled"] = True
        root.destroy()

    boutons = tk.Frame(cadre)
    boutons.pack(fill="x", pady=(16, 0))
    tk.Button(boutons, text="Annuler", width=14, command=annuler).pack(side="right")
    tk.Button(boutons, text="Enregistrer", width=14, command=valider).pack(
        side="right", padx=(0, 8)
    )
    root.bind("<Return>", valider)
    root.bind("<Escape>", annuler)
    root.protocol("WM_DELETE_WINDOW", annuler)
    with contextlib.suppress(Exception):  # certains gestionnaires de fenetres refusent
        root.focus_force()
    root.mainloop()
    return {"ok": True, "backend": "tk", **outcome}


def _windows_secret(payload: dict[str, Any]) -> dict[str, Any]:
    # Comme pour le selecteur de dossier : il n'existe pas de champ masque
    # accessible en pur ctypes sans reimplementer une fenetre. On bascule sur la
    # saisie console, qui masque aussi.
    raise Unavailable("champ de saisie masque indisponible sans tkinter")


def _osascript_secret(payload: dict[str, Any]) -> dict[str, Any]:
    exe = shutil.which("osascript")
    if not exe:
        raise Unavailable("osascript introuvable")
    texte = _secret_text(payload).replace("\\", "\\\\").replace('"', '\\"')
    titre = _secret_title(payload).replace('"', "'")
    script = (
        f'display dialog "{texte}" with title "{titre}" '
        'default answer "" with hidden answer '
        'buttons {"Annuler", "Enregistrer"} default button "Enregistrer"'
    )
    proc = subprocess.run([exe, "-e", script], capture_output=True, text=True)
    if proc.returncode != 0:
        return {"ok": True, "backend": "osascript", "cancelled": True, "secret": ""}
    # `text returned:<valeur>` arrive en fin de sortie ; la valeur peut contenir
    # des virgules, donc on coupe sur la premiere occurrence seulement.
    sortie = (proc.stdout or "").strip()
    marqueur = "text returned:"
    valeur = sortie.split(marqueur, 1)[1] if marqueur in sortie else ""
    return {
        "ok": True,
        "backend": "osascript",
        "cancelled": not valeur.strip(),
        "secret": valeur,
    }


def _zenity_secret(payload: dict[str, Any]) -> dict[str, Any]:
    exe = shutil.which("zenity")
    if not exe:
        raise Unavailable("zenity introuvable")
    _exiger_un_ecran("zenity")
    proc = subprocess.run(
        [
            exe, "--entry", "--hide-text", "--width", "640",
            "--title", _secret_title(payload),
            "--text", _secret_text(payload),
            "--ok-label", "Enregistrer", "--cancel-label", "Annuler",
        ],
        capture_output=True,
        text=True,
    )
    _panne_d_affichage("zenity", proc)
    valeur = (proc.stdout or "").rstrip("\n")
    cancelled = proc.returncode != 0 or not valeur.strip()
    return {"ok": True, "backend": "zenity", "cancelled": cancelled, "secret": valeur}


def _kdialog_secret(payload: dict[str, Any]) -> dict[str, Any]:
    exe = shutil.which("kdialog")
    if not exe:
        raise Unavailable("kdialog introuvable")
    _exiger_un_ecran("kdialog")
    proc = subprocess.run(
        [exe, "--title", _secret_title(payload), "--password", _secret_text(payload)],
        capture_output=True,
        text=True,
    )
    _panne_d_affichage("kdialog", proc)
    valeur = (proc.stdout or "").rstrip("\n")
    cancelled = proc.returncode != 0 or not valeur.strip()
    return {"ok": True, "backend": "kdialog", "cancelled": cancelled, "secret": valeur}


# ------------------------------------------------------------------------ pilotage

_APPROVAL: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "tk": _tk_approval,
    "windows": _windows_approval,
    "osascript": _osascript_approval,
    "zenity": _zenity_approval,
    "kdialog": _kdialog_approval,
    "console": _console_approval,
}

_FOLDER: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "tk": _tk_folder,
    "windows": _windows_folder,
    "osascript": _osascript_folder,
    "zenity": _zenity_folder,
    "kdialog": _kdialog_folder,
    "console": _console_folder,
}


_SECRET: dict[str, Callable[[dict[str, Any]], dict[str, Any]]] = {
    "tk": _tk_secret,
    "windows": _windows_secret,
    "osascript": _osascript_secret,
    "zenity": _zenity_secret,
    "kdialog": _kdialog_secret,
    "console": _console_secret,
}

_MODES: dict[str, dict[str, Callable[[dict[str, Any]], dict[str, Any]]]] = {
    "folder": _FOLDER,
    "secret": _SECRET,
}


def backend_chain(explicit: str | None) -> list[str]:
    if explicit and explicit != "auto":
        return [explicit]
    chain = ["tk"]
    if sys.platform == "win32":
        chain.append("windows")
    elif sys.platform == "darwin":
        chain.append("osascript")
    else:
        chain += ["zenity", "kdialog"]
    chain.append("console")
    return chain


def run(payload: dict[str, Any]) -> dict[str, Any]:
    table = _MODES.get(str(payload.get("mode") or ""), _APPROVAL)
    problems: list[str] = []
    for name in backend_chain(payload.get("backend")):
        handler = table.get(name)
        if handler is None:
            problems.append(f"{name}: dos d'ane inconnu")
            continue
        try:
            return handler(payload)
        except Unavailable as exc:
            problems.append(f"{name}: {exc}")
        except Exception as exc:  # noqa: BLE001 - on essaie le suivant, on trace
            problems.append(f"{name}: {type(exc).__name__}: {exc}")
    return {
        "ok": False,
        "error": "no_backend",
        "message": "Aucun dialogue affichable. " + " | ".join(problems),
    }


def main() -> int:
    # Le parent (gate.py) force l'UTF-8 des deux cotes du tube (`encoding="utf-8"`
    # sur `subprocess.run`) ; sans ce reconfigure ici, ce processus lit/ecrit sur
    # stdin/stdout avec l'encodage par defaut de la locale (cp1252 sur un Windows
    # francais), et un chemin accentue choisi dans le selecteur ressort corrompu
    # cote parent -- un dossier legitime se voit alors refuse.
    with contextlib.suppress(Exception):  # deja reconfigure, ou flux non reconfigurable (tests)
        sys.stdin.reconfigure(encoding="utf-8")
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError as exc:
        result: dict[str, Any] = {"ok": False, "error": "bad_payload", "message": str(exc)}
    else:
        result = run(payload if isinstance(payload, dict) else {})
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
