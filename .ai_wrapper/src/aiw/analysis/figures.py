"""Fabriques de figures Plotly : conventions communes a tout le module.

Un module de fabriques, et non des appels Plotly disperses dans le code de
calcul, pour une raison simple : les conventions de trace font partie de
l'honnetete du resultat. Une classe qui change de couleur d'un graphique a
l'autre, un axe tronque sans mention, une amplitude fenetree non corrigee --
chacun de ces details transforme une lecture juste en lecture fausse, et aucun
ne se voit sur la figure.

Trois regles tenues ici :

* **la palette est unique et accessible** (Okabe-Ito), et une serie garde sa
  couleur d'un graphique a l'autre du meme document ;
* **les graduations affichent les vraies valeurs.** La convention
  « amplitude en haut, phase en bas » comprime deux grandeurs sur un axe : les
  etiquettes portent donc l'amplitude reelle et la phase reelle en degres, pas
  la coordonnee interne ;
* **chaque figure dit ce qu'on a fait aux donnees.** Fenetre, correction de
  gain, echelle, reechantillonnage : une note de bas de figure, toujours.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from typing import Any

from ..palettes import OKABE_ITO, TRANSPARENT

#: Palette categorielle Okabe-Ito : lisible en deuteranopie et en protanopie.
#: Le jaune arrive tard, il passe mal sur fond clair.
#:
#: Elle vit dans `aiw.palettes`, partagee avec les cartes : une classe qui
#: change de couleur entre la figure d'une analyse et la carte du meme travail
#: se lit comme deux classes differentes.
PALETTE: tuple[str, ...] = OKABE_ITO

#: Au-dela de cette dynamique, l'echelle lineaire ecrase tout sauf le maximum.
DB_THRESHOLD_DB = 40.0

#: Au-dela de deux decades, l'axe des pulsations se lit mieux en logarithmique.
LOG_X_DECADES = 2.0


def couleur(index: int) -> str:
    return PALETTE[index % len(PALETTE)]


#: Les seules balises de mise en forme que ce module ecrit lui-meme dans ses
#: textes Plotly. Tout le reste est echappe, y compris quand ces memes balises
#: arrivent d'une donnee : elles ne font que du gras ou un saut de ligne.
_BALISES_DU_MODULE = re.compile(r"&lt;(/?)(br|b|extra)&gt;")


def neutraliser_textes(figure: Any) -> dict[str, Any]:
    """La figure en JSON, **tout texte echappe** avant que Plotly.js ne le lise.

    Plotly.js interprete un sous-ensemble de HTML dans ses textes (titres,
    legendes, etiquettes d'axe, infobulles) : `<a href>`, `<span style>`...
    Un nom de colonne, une unite ou une valeur de cible viennent du fichier de
    l'utilisateur ; les laisser passer ferait d'une donnee un lien dans le
    rapport (to_do §3.6, etape 3). Echapper ici, au seul point ou une figure
    devient du HTML, ferme la question par construction plutot que par
    discipline a chaque interpolation.

    Seules `<br>`, `<b>` et `<extra>` sont restaurees -- celles que ce module
    ecrit. Le gabarit (`layout.template`) n'est pas parcouru : il ne vient pas
    des donnees.
    """
    donnees = figure.to_plotly_json() if hasattr(figure, "to_plotly_json") else dict(figure)
    return _echapper(donnees, gabarit=False)


def _echapper(valeur: Any, *, gabarit: bool) -> Any:
    if isinstance(valeur, str):
        if gabarit:
            return valeur
        return _BALISES_DU_MODULE.sub(r"<\1\2>", html.escape(valeur, quote=False))
    if isinstance(valeur, dict):
        return {
            cle: (v if cle == "template" else _echapper(v, gabarit=gabarit))
            for cle, v in valeur.items()
        }
    if isinstance(valeur, list | tuple):
        return [_echapper(v, gabarit=gabarit) for v in valeur]
    if _est_tableau_de_texte(valeur):
        return [_echapper(v, gabarit=gabarit) for v in valeur.tolist()]
    return valeur


def _est_tableau_de_texte(valeur: Any) -> bool:
    """Un tableau numpy d'objets ou de chaines (categories d'un axe)."""
    genre = getattr(getattr(valeur, "dtype", None), "kind", None)
    return genre in {"O", "U", "S"}


def template_for(theme: str) -> str:
    """Gabarit Plotly correspondant au theme demande.

    En `auto`, le clair est retenu et les fonds sont transparents : c'est la
    page HTML qui decide, et elle suit `prefers-color-scheme`.
    """
    return "plotly_dark" if theme == "sombre" else "plotly_white"


# ------------------------------------------------- amplitude en haut, phase en bas


@dataclass
class ComplexAxis:
    """Convention de trace d'une grandeur complexe sur un axe unique.

    L'amplitude occupe la moitie haute, la phase la moitie basse. C'est une
    compression de deux grandeurs sur une coordonnee : elle n'est acceptable que
    parce que les graduations, elles, portent les vraies valeurs. Sans le
    `ticktext`, l'axe mentirait.
    """

    scale: str  # "lin" | "db"
    a_ref: float
    a_disp_max: float
    dynamic_range_db: float
    phi_min: float
    phi_max: float
    unit: str = ""
    tickvals: list[float] = field(default_factory=list)
    ticktext: list[str] = field(default_factory=list)

    def amplitude_y(self, amplitude: Any) -> Any:
        """Amplitude reelle -> coordonnee de trace, dans `[0, a_disp_max]`."""
        import numpy as np

        valeurs = np.asarray(amplitude, dtype="float64")
        if self.scale == "lin":
            return valeurs
        with np.errstate(divide="ignore", invalid="ignore"):
            db = 20.0 * np.log10(np.abs(valeurs) / self.a_ref)
        db = np.nan_to_num(db, nan=-self.dynamic_range_db, neginf=-self.dynamic_range_db)
        return np.clip(db, -self.dynamic_range_db, None) + self.dynamic_range_db

    def phase_y(self, phase: Any) -> Any:
        """Phase reelle (radians) -> coordonnee de trace, dans `[-a_disp_max, 0]`."""
        import numpy as np

        valeurs = np.asarray(phase, dtype="float64")
        etendue = self.phi_max - self.phi_min
        if etendue <= 0:
            return np.zeros_like(valeurs)
        return -self.a_disp_max * (valeurs - self.phi_min) / etendue

    @property
    def zero_phase_y(self) -> float:
        """Ou se trouve la phase nulle, pour y poser un repere."""
        etendue = self.phi_max - self.phi_min
        if etendue <= 0:
            return 0.0
        return float(-self.a_disp_max * (0.0 - self.phi_min) / etendue)

    @property
    def amplitude_label(self) -> str:
        return "amplitude (dB)" if self.scale == "db" else f"amplitude ({self.unit or 'unite'})"


def complex_axis(
    amplitudes: list[Any],
    phases: list[Any],
    *,
    scale: str = "auto",
    dynamic_range_db: float = 80.0,
    unwrap: bool = True,
    unit: str = "",
) -> tuple[ComplexAxis, list[Any]]:
    """Prepare la convention amplitude/phase pour un jeu de traces.

    Renvoie la convention et les phases eventuellement depliees. Le depliage est
    fait ici plutot que par chaque appelant : une phase repliee a plus ou moins
    pi est illisible sur une reponse en frequence, et deux traces depliees
    differemment ne se comparent pas.
    """
    import numpy as np

    if not amplitudes:
        raise ValueError("complex_axis demande au moins une trace.")

    empilees = np.concatenate([np.abs(np.asarray(a, dtype="float64")).ravel() for a in amplitudes])
    positives = empilees[empilees > 0]
    a_ref = float(np.max(empilees)) if empilees.size else 1.0
    if a_ref <= 0:
        a_ref = 1.0

    if scale == "auto":
        dynamique = (
            20.0 * np.log10(a_ref / float(np.min(positives))) if positives.size else 0.0
        )
        scale = "db" if dynamique > DB_THRESHOLD_DB else "lin"
    if scale not in {"lin", "db"}:
        raise ValueError(f"amplitude_scale vaut '{scale}', attendu 'lin' ou 'db'.")

    depliees = [
        np.unwrap(np.asarray(p, dtype="float64")) if unwrap else np.asarray(p, dtype="float64")
        for p in phases
    ]
    if depliees:
        toutes = np.concatenate([p.ravel() for p in depliees])
        phi_min, phi_max = float(np.min(toutes)), float(np.max(toutes))
    else:
        phi_min, phi_max = -np.pi, np.pi
    if phi_max - phi_min < 1e-12:
        phi_min, phi_max = phi_min - 0.5, phi_max + 0.5

    a_disp_max = dynamic_range_db if scale == "db" else a_ref
    axe = ComplexAxis(
        scale=scale,
        a_ref=a_ref,
        a_disp_max=float(a_disp_max),
        dynamic_range_db=dynamic_range_db,
        phi_min=phi_min,
        phi_max=phi_max,
        unit=unit,
    )
    _build_ticks(axe)
    return axe, depliees


def _build_ticks(axe: ComplexAxis) -> None:
    """Cinq graduations d'amplitude, cinq de phase, toutes en vraies valeurs."""
    import numpy as np

    vals: list[float] = []
    texts: list[str] = []

    for y in np.linspace(0.0, axe.a_disp_max, 5):
        vals.append(float(y))
        if axe.scale == "db":
            texts.append(f"{y - axe.dynamic_range_db:.0f} dB")
        else:
            texts.append(f"{y:.3g}")

    etendue = axe.phi_max - axe.phi_min
    for y in np.linspace(-axe.a_disp_max, 0.0, 5):
        if abs(y) < 1e-12:
            continue  # deja pose par l'amplitude : une seule etiquette a zero
        vals.append(float(y))
        phi = axe.phi_min + etendue * (-y / axe.a_disp_max)
        texts.append(f"{np.degrees(phi):.0f}°")

    axe.tickvals = vals
    axe.ticktext = texts


# ------------------------------------------------------------- figure §2


def _omega_ticks(omega: Any, log_x: bool) -> tuple[list[float], list[str]]:
    """Graduations portant la pulsation **et** la frequence.

    La specification demande « un second jeu de graduations en Hz ». Un second
    axe superpose demanderait une trace fantome pour s'afficher ; deux lignes
    dans la meme etiquette donnent la meme lecture sans cette fragilite.
    """
    import numpy as np

    fini = np.asarray(omega, dtype="float64")
    fini = fini[np.isfinite(fini) & (fini > 0)] if log_x else fini[np.isfinite(fini)]
    if fini.size == 0:
        return [], []
    if log_x:
        positions = np.geomspace(float(fini.min()), float(fini.max()), 6)
    else:
        positions = np.linspace(float(fini.min()), float(fini.max()), 6)
    vals = [float(p) for p in positions]
    texts = [f"{p:.3g}<br>{p / (2 * np.pi):.3g} Hz" for p in positions]
    return vals, texts


def _should_log_x(omega: Any) -> bool:
    import numpy as np

    positives = np.asarray(omega, dtype="float64")
    positives = positives[positives > 0]
    if positives.size < 2:
        return False
    decades = np.log10(float(positives.max()) / float(positives.min()))
    return bool(decades > LOG_X_DECADES)


def transform_figure(
    prep: Any,
    resultat: dict[str, Any],
    *,
    label: str,
    signal_name: str,
    abscissa_name: str,
    signal_unit: str = "",
    abscissa_unit: str = "",
    options: dict[str, Any] | None = None,
    theme: str = "auto",
) -> Any:
    """Figure d'une etape `transformee/fourier|laplace|abel`.

    Ligne 1 : le signal d'origine, le signal effectivement transforme, et la
    fenetre elle-meme sur un axe secondaire borne 0-1. Voir la fenetre est le
    seul moyen de comprendre pourquoi les bords du spectre se comportent comme
    ils le font.

    Ligne 2 : la transformee. Ligne 3 en prime pour Laplace multi-sigma : la
    carte de `|L(sigma + j omega)|`.
    """
    import numpy as np
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    options = dict(options or {})
    kind = resultat.get("kind", "")
    sigmas = resultat.get("sigma") or []
    carte = kind == "laplace" and len(sigmas) >= 3 and "spectrum" in resultat
    lignes = 3 if carte else 2
    hauteurs = [0.30, 0.40, 0.30] if carte else [0.45, 0.55]

    figure = make_subplots(
        rows=lignes,
        cols=1,
        shared_xaxes=False,
        row_heights=hauteurs,
        vertical_spacing=0.11,
        specs=[[{"secondary_y": True}], *[[{}] for _ in range(lignes - 1)]],
        subplot_titles=_titres(kind, label, signal_name, carte),
    )

    _row_signal(figure, prep, signal_name, abscissa_name, signal_unit, abscissa_unit, go)

    if resultat.get("summary", {}).get("method") == "prony":
        # Prony ne produit pas de spectre mais un modele : ce qu'il faut voir,
        # c'est l'ecart entre le signal et sa reconstruction.
        _row_prony(figure, resultat, abscissa_name, abscissa_unit, signal_unit, go)
    elif resultat.get("complex"):
        _row_complex(figure, resultat, options, signal_unit, go, np)
    else:
        _row_real(figure, resultat, abscissa_unit, signal_unit, go)

    if carte:
        _row_heatmap(figure, resultat, go, np)

    figure.update_layout(
        template=template_for(theme),
        paper_bgcolor=TRANSPARENT,
        plot_bgcolor=TRANSPARENT,
        hovermode="x unified",
        height=320 * lignes,
        margin={"l": 90, "r": 40, "t": 70, "b": 90},
        legend={"orientation": "h", "y": -0.08, "x": 0},
    )
    figure.add_annotation(
        text=_note(prep, resultat),
        xref="paper",
        yref="paper",
        x=0,
        y=-0.13,
        showarrow=False,
        align="left",
        font={"size": 11},
    )
    return figure


def _titres(kind: str, label: str, signal_name: str, carte: bool) -> list[str]:
    tete = label or f"{kind.capitalize()} - {signal_name}"
    titres = [f"{tete} : signal et fenetre", f"{tete} : transformee"]
    if carte:
        titres.append("|L(sigma + j omega)| : carte du plan complexe")
    return titres


def _row_signal(
    figure: Any,
    prep: Any,
    signal_name: str,
    abscissa_name: str,
    signal_unit: str,
    abscissa_unit: str,
    go: Any,
) -> None:
    axe_x = f"{abscissa_name} ({abscissa_unit})" if abscissa_unit else abscissa_name
    axe_y = f"{signal_name} ({signal_unit})" if signal_unit else signal_name

    figure.add_trace(
        go.Scatter(
            x=prep.x,
            y=prep.y_raw,
            name="signal mesure",
            line={"color": couleur(0), "width": 1.6},
        ),
        row=1,
        col=1,
        secondary_y=False,
    )
    figure.add_trace(
        go.Scatter(
            x=prep.x,
            y=prep.y,
            name="signal transforme (detrende x fenetre)",
            line={"color": couleur(1), "width": 1.0},
        ),
        row=1,
        col=1,
        secondary_y=False,
    )
    figure.add_trace(
        go.Scatter(
            x=prep.x,
            y=prep.window,
            name=f"fenetre {prep.window_name}",
            line={"color": couleur(6), "width": 1.2, "dash": "dot"},
            opacity=0.5,
            hoverinfo="skip",
        ),
        row=1,
        col=1,
        secondary_y=True,
    )
    figure.update_xaxes(title_text=axe_x, row=1, col=1)
    figure.update_yaxes(title_text=axe_y, row=1, col=1, secondary_y=False)
    figure.update_yaxes(
        title_text="fenetre", range=[0, 1.05], row=1, col=1, secondary_y=True, showgrid=False
    )
    figure.add_annotation(
        text=(
            f"{prep.window_name} | CG={prep.cg:.4f} | NG={prep.ng:.4f}<br>"
            f"N={prep.n} | T={prep.duration:.6g} | fs={prep.fs:.6g}"
        ),
        xref="x domain",
        yref="y domain",
        x=1,
        y=1,
        xanchor="right",
        yanchor="top",
        showarrow=False,
        align="right",
        font={"size": 10},
        row=1,
        col=1,
    )


def _row_complex(
    figure: Any, resultat: dict[str, Any], options: dict[str, Any], unite: str, go: Any, np: Any
) -> None:
    omega = np.asarray(resultat["omega"], dtype="float64")
    amplitudes = resultat["amplitude"]
    phases = resultat["phase"]
    if amplitudes.ndim == 1:
        amplitudes = amplitudes[None, :]
        phases = phases[None, :]
    noms = (
        [f"sigma = {s:.4g}" for s in resultat.get("sigma", [])]
        if resultat.get("sigma")
        else ["transformee"]
    )

    axe, depliees = complex_axis(
        list(amplitudes),
        list(phases),
        scale=str(options.get("amplitude_scale") or "auto"),
        dynamic_range_db=float(options.get("dynamic_range_db", 80.0)),
        unwrap=options.get("unwrap", True) is not False,
        unit=unite,
    )

    log_x = options.get("log_x")
    log_x = _should_log_x(omega) if log_x is None else bool(log_x)

    for index, (amplitude, phase) in enumerate(zip(amplitudes, depliees, strict=True)):
        nom = noms[index] if index < len(noms) else f"trace {index + 1}"
        donnees = np.stack(
            [np.asarray(amplitude, dtype="float64"), np.degrees(phase), omega / (2 * np.pi)],
            axis=-1,
        )
        gabarit = (
            "<b>%{fullData.name}</b><br>"
            "omega %{x:.6g} rad/s | f %{customdata[2]:.6g} Hz<br>"
            "amplitude %{customdata[0]:.6g}<br>"
            "phase %{customdata[1]:.2f}<extra></extra>"
        )
        figure.add_trace(
            go.Scatter(
                x=omega,
                y=axe.amplitude_y(amplitude),
                name=nom,
                legendgroup=nom,
                customdata=donnees,
                hovertemplate=gabarit,
                line={"color": couleur(index), "width": 1.6},
            ),
            row=2,
            col=1,
        )
        figure.add_trace(
            go.Scatter(
                x=omega,
                y=axe.phase_y(phase),
                name=f"{nom} (phase)",
                legendgroup=nom,
                showlegend=False,
                customdata=donnees,
                hovertemplate=gabarit,
                line={"color": couleur(index), "width": 1.1, "dash": "dash"},
            ),
            row=2,
            col=1,
        )

    vals, texts = _omega_ticks(omega, log_x)
    figure.update_xaxes(
        title_text="pulsation omega (rad/s) et frequence (Hz)",
        type="log" if log_x else "linear",
        tickvals=vals or None,
        ticktext=texts or None,
        row=2,
        col=1,
    )
    figure.update_yaxes(
        title_text=f"{axe.amplitude_label} / phase (deg)",
        tickvals=axe.tickvals,
        ticktext=axe.ticktext,
        range=[-axe.a_disp_max * 1.05, axe.a_disp_max * 1.05],
        row=2,
        col=1,
    )
    # Separation amplitude / phase, puis repere de la phase nulle.
    figure.add_hline(y=0.0, line={"width": 1}, row=2, col=1)
    figure.add_hline(
        y=axe.zero_phase_y, line={"width": 1, "dash": "dot"}, row=2, col=1
    )
    # Positions en coordonnees de domaine : la moitie haute porte l'amplitude,
    # la moitie basse la phase, quel que soit le numero d'axe attribue par
    # `make_subplots`.
    for texte, position, ancrage in (("amplitude", 0.94, "top"), ("phase", 0.06, "bottom")):
        figure.add_annotation(
            text=texte,
            xref="x domain",
            yref="y domain",
            x=0,
            y=position,
            xanchor="left",
            yanchor=ancrage,
            showarrow=False,
            font={"size": 10},
            row=2,
            col=1,
        )


def _row_real(
    figure: Any, resultat: dict[str, Any], abscissa_unit: str, signal_unit: str, go: Any
) -> None:
    """Abel rend un resultat reel : une courbe, pas de convention amplitude/phase."""
    nom = resultat.get("output_name", "transformee")
    figure.add_trace(
        go.Scatter(
            x=resultat["x"],
            y=resultat["values"],
            name=nom,
            line={"color": couleur(2), "width": 1.8},
        ),
        row=2,
        col=1,
    )
    # La projection se lit le long de la corde, le profil le long du rayon :
    # deux grandeurs differentes qui partagent la meme grille.
    direct = resultat.get("summary", {}).get("direction") == "forward"
    axe_x = "position laterale y" if direct else "rayon r"
    if abscissa_unit:
        axe_x = f"{axe_x} ({abscissa_unit})"
    figure.update_xaxes(title_text=axe_x, row=2, col=1)
    figure.update_yaxes(
        title_text=f"{nom} ({signal_unit})" if signal_unit else nom, row=2, col=1
    )


def _row_prony(
    figure: Any,
    resultat: dict[str, Any],
    abscissa_name: str,
    abscissa_unit: str,
    signal_unit: str,
    go: Any,
) -> None:
    """Prony ajuste un modele : ce qui compte est l'ecart au signal mesure."""
    resume = resultat.get("summary", {})
    figure.add_trace(
        go.Scatter(
            x=resultat["x"],
            y=resultat["reconstruction"],
            name=f"modele de Prony (ordre {resume.get('order')})",
            line={"color": couleur(3), "width": 1.6},
        ),
        row=2,
        col=1,
    )
    axe_x = f"{abscissa_name} ({abscissa_unit})" if abscissa_unit else abscissa_name
    figure.update_xaxes(title_text=axe_x, row=2, col=1)
    figure.update_yaxes(
        title_text=f"reconstruction ({signal_unit})" if signal_unit else "reconstruction",
        row=2,
        col=1,
    )
    poles = ", ".join(
        f"{p['re']:.4g}{p['im']:+.4g}j" for p in resultat.get("poles", [])[:6]
    )
    figure.add_annotation(
        text=(
            f"erreur de reconstruction {100 * (resume.get('reconstruction_error') or 0):.2f} %"
            f"<br>poles : {poles or '(aucun)'}"
        ),
        xref="x domain",
        yref="y domain",
        x=1,
        y=1,
        xanchor="right",
        yanchor="top",
        showarrow=False,
        align="right",
        font={"size": 10},
        row=2,
        col=1,
    )


def _row_heatmap(figure: Any, resultat: dict[str, Any], go: Any, np: Any) -> None:
    module = np.abs(np.asarray(resultat["spectrum"]))
    plancher = float(np.max(module)) * 1e-6 or 1e-12
    figure.add_trace(
        go.Heatmap(
            x=np.asarray(resultat["omega"], dtype="float64"),
            y=np.asarray(resultat["sigma"], dtype="float64"),
            z=np.log10(np.maximum(module, plancher)),
            colorscale="Viridis",
            colorbar={"title": "log10 |L|", "len": 0.28, "y": 0.14},
            hovertemplate=(
                "omega %{x:.6g} rad/s<br>sigma %{y:.6g}<br>log10|L| %{z:.3f}<extra></extra>"
            ),
        ),
        row=3,
        col=1,
    )
    figure.update_xaxes(title_text="pulsation omega (rad/s)", row=3, col=1)
    figure.update_yaxes(title_text="sigma (1/s)", row=3, col=1)


def _note(prep: Any, resultat: dict[str, Any]) -> str:
    """Ce qui a ete fait aux donnees, sous la figure. Jamais optionnel."""
    resume = resultat.get("summary", {})
    morceaux = [f"Traitements : {', '.join(prep.steps) or 'aucun'}."]
    if resume.get("correction"):
        morceaux.append(f"Correction d'amplitude : {resume['correction']}.")
    if resume.get("scaling"):
        morceaux.append(f"Normalisation : {resume['scaling']}.")
    if resume.get("method"):
        morceaux.append(f"Methode : {resume['method']}.")
    for avertissement in resultat.get("warnings", [])[:2]:
        morceaux.append(avertissement)
    return "<br>".join(morceaux)


# ------------------------------------------------------------- figure §3


def transfer_figure(
    resultat: dict[str, Any],
    *,
    label: str,
    input_name: str,
    output_name: str,
    theme: str = "auto",
    options: dict[str, Any] | None = None,
) -> Any:
    """Figure d'une fonction de transfert : entrees, `H`, et fiabilite.

    Trois lignes qui doivent se lire ensemble. La derniere n'est pas un
    supplement : sans la coherence, les deux premieres presentent une courbe
    lisse dont rien ne dit si elle decrit le systeme ou le bruit.
    """
    import numpy as np
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    options = dict(options or {})
    resume = resultat["summary"]
    omega = np.asarray(resultat["omega"], dtype="float64")
    omega_plein = 2.0 * np.pi * np.asarray(resultat["frequency_full"], dtype="float64")

    figure = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.4, 0.4, 0.2],
        vertical_spacing=0.06,
        subplot_titles=(
            f"{input_name} et {output_name} : spectres",
            f"H = {output_name} / {input_name}",
            "coherence" if resultat.get("coherence") is not None else "niveau de l'entree",
        ),
    )

    _transfer_row_signaux(figure, resultat, omega_plein, input_name, output_name, go, np)
    axe_h = _transfer_row_h(figure, resultat, omega, options, go, np)
    _transfer_row_fiabilite(figure, resultat, omega, resume, go, np)

    log_x = options.get("log_x")
    positifs = omega[omega > 0]
    log_x = bool(positifs.size > 1) if log_x is None else bool(log_x)
    vals, texts = _omega_ticks(omega_plein, log_x)
    figure.update_xaxes(type="log" if log_x else "linear", row=1, col=1)
    figure.update_xaxes(type="log" if log_x else "linear", row=2, col=1)
    figure.update_xaxes(
        title_text="pulsation omega (rad/s) et frequence (Hz)",
        type="log" if log_x else "linear",
        tickvals=vals or None,
        ticktext=texts or None,
        row=3,
        col=1,
    )

    titre = label or f"{output_name} / {input_name}"
    segments = resume.get("segments")
    figure.update_layout(
        title={
            "text": (
                f"{titre} — estimateur {resume['estimator']}, fenetre "
                f"{resume['window']}, nperseg {resume.get('nperseg') or '—'}, "
                f"{segments} segment(s)"
            ),
            "x": 0,
            "font": {"size": 14},
        },
        template=template_for(theme),
        paper_bgcolor=TRANSPARENT,
        plot_bgcolor=TRANSPARENT,
        hovermode="x unified",
        height=980,
        margin={"l": 90, "r": 40, "t": 90, "b": 100},
        legend={"orientation": "h", "y": -0.12, "x": 0},
    )
    figure.add_annotation(
        text=_transfer_note(resultat, axe_h),
        xref="paper",
        yref="paper",
        x=0,
        y=-0.2,
        showarrow=False,
        align="left",
        font={"size": 11},
    )
    return figure


def _transfer_row_signaux(
    figure: Any, resultat: dict[str, Any], omega: Any, entree: str, sortie: str, go: Any, np: Any
) -> None:
    """`F` et `G` sur une reference d'amplitude **commune**.

    Normaliser chaque courbe separement effacerait exactement le rapport que
    `H` mesure : les deux spectres partagent donc la meme reference en dB.
    """
    spectre_f = np.asarray(resultat["spectrum_input"])
    spectre_g = np.asarray(resultat["spectrum_output"])
    axe, depliees = complex_axis(
        [np.abs(spectre_f), np.abs(spectre_g)],
        [np.angle(spectre_f), np.angle(spectre_g)],
        scale="db",
    )
    for index, (nom, spectre, phase) in enumerate(
        ((entree, spectre_f, depliees[0]), (sortie, spectre_g, depliees[1]))
    ):
        amplitude = np.abs(spectre)
        donnees = np.stack([amplitude, np.degrees(phase), omega / (2 * np.pi)], axis=-1)
        gabarit = (
            "<b>%{fullData.name}</b><br>omega %{x:.6g} rad/s | f %{customdata[2]:.6g} Hz<br>"
            "amplitude %{customdata[0]:.6g}<br>phase %{customdata[1]:.2f}<extra></extra>"
        )
        figure.add_trace(
            go.Scatter(
                x=omega,
                y=axe.amplitude_y(amplitude),
                name=nom,
                legendgroup=nom,
                customdata=donnees,
                hovertemplate=gabarit,
                line={"color": couleur(index), "width": 1.4},
            ),
            row=1,
            col=1,
        )
        figure.add_trace(
            go.Scatter(
                x=omega,
                y=axe.phase_y(phase),
                name=f"{nom} (phase)",
                legendgroup=nom,
                showlegend=False,
                customdata=donnees,
                hovertemplate=gabarit,
                line={"color": couleur(index), "width": 1.0, "dash": "dash"},
            ),
            row=1,
            col=1,
        )
    figure.update_yaxes(
        title_text="amplitude (dB, reference commune) / phase (deg)",
        tickvals=axe.tickvals,
        ticktext=axe.ticktext,
        range=[-axe.a_disp_max * 1.05, axe.a_disp_max * 1.05],
        row=1,
        col=1,
    )
    figure.add_hline(y=0.0, line={"width": 1}, row=1, col=1)


def _transfer_row_h(
    figure: Any, resultat: dict[str, Any], omega: Any, options: dict[str, Any], go: Any, np: Any
) -> Any:
    resume = resultat["summary"]
    amplitude = np.asarray(resultat["amplitude"], dtype="float64")
    phase = np.asarray(resultat["phase"], dtype="float64")
    utilisable = np.asarray(resultat["usable"], dtype=bool)

    axe, depliees = complex_axis(
        [amplitude],
        [phase],
        scale=str(options.get("amplitude_scale") or "auto"),
        dynamic_range_db=float(options.get("dynamic_range_db", 80.0)),
        unwrap=options.get("unwrap", True) is not False,
    )
    donnees = np.stack(
        [amplitude, np.degrees(depliees[0]), omega / (2 * np.pi), utilisable.astype(float)],
        axis=-1,
    )
    gabarit = (
        "<b>H</b><br>omega %{x:.6g} rad/s | f %{customdata[2]:.6g} Hz<br>"
        "|H| %{customdata[0]:.6g}<br>phase %{customdata[1]:.2f}<extra></extra>"
    )
    figure.add_trace(
        go.Scatter(
            x=omega,
            y=axe.amplitude_y(amplitude),
            name="|H|",
            customdata=donnees,
            hovertemplate=gabarit,
            line={"color": couleur(2), "width": 1.8},
        ),
        row=2,
        col=1,
    )
    figure.add_trace(
        go.Scatter(
            x=omega,
            y=axe.phase_y(depliees[0]),
            name="phase de H",
            customdata=donnees,
            hovertemplate=gabarit,
            line={"color": couleur(2), "width": 1.2, "dash": "dash"},
        ),
        row=2,
        col=1,
    )

    # Hors bande en fond grise : ce qui n'est pas exploitable doit se voir avant
    # d'etre lu, pas apres. La borne basse est ramenee a la premiere pulsation
    # non nulle, sinon un axe logarithmique recevrait un `log(0)`.
    positifs = omega[omega > 0]
    plancher = float(positifs[0]) if positifs.size else 0.0
    for debut, fin in _plages(omega, ~utilisable):
        figure.add_vrect(
            x0=max(debut, plancher),
            x1=max(fin, plancher),
            fillcolor="rgba(127,127,127,0.18)",
            line_width=0,
            row=2,
            col=1,
        )
    if np.any(~utilisable):
        figure.add_annotation(
            text="zones grisees : coherence insuffisante ou entree trop faible",
            xref="x domain",
            yref="y domain",
            x=0.99,
            y=0.02,
            xanchor="right",
            yanchor="bottom",
            showarrow=False,
            font={"size": 10},
            row=2,
            col=1,
        )

    if resume.get("resonant") and resume.get("f0_hz"):
        omega0 = 2.0 * np.pi * float(resume["f0_hz"])
        figure.add_vline(
            x=omega0, line={"width": 1, "dash": "dot", "color": couleur(3)}, row=2, col=1
        )

    ajustement = resultat.get("fit")
    if ajustement is not None:
        reponse = np.asarray(ajustement["response"])
        figure.add_trace(
            go.Scatter(
                x=omega[utilisable],
                y=axe.amplitude_y(np.abs(reponse)),
                name=(
                    f"modele d'ordre {ajustement['order']} "
                    f"(ecart RMS {100 * ajustement['rms_error']:.1f} %)"
                ),
                line={"color": couleur(4), "width": 1.4, "dash": "dot"},
            ),
            row=2,
            col=1,
        )

    figure.update_yaxes(
        title_text=f"{axe.amplitude_label} / phase (deg)",
        tickvals=axe.tickvals,
        ticktext=axe.ticktext,
        range=[-axe.a_disp_max * 1.05, axe.a_disp_max * 1.05],
        row=2,
        col=1,
    )
    figure.add_hline(y=0.0, line={"width": 1}, row=2, col=1)
    figure.add_hline(y=axe.zero_phase_y, line={"width": 1, "dash": "dot"}, row=2, col=1)
    return axe


def _transfer_row_fiabilite(
    figure: Any, resultat: dict[str, Any], omega: Any, resume: dict[str, Any], go: Any, np: Any
) -> None:
    coherence = resultat.get("coherence")
    if coherence is not None:
        seuil = float(resume["coherence_min_threshold"])
        figure.add_trace(
            go.Scatter(
                x=omega,
                y=np.asarray(coherence, dtype="float64"),
                name="coherence gamma^2",
                line={"color": couleur(5), "width": 1.4},
                fill="tozeroy",
                fillcolor="rgba(86,180,233,0.15)",
            ),
            row=3,
            col=1,
        )
        figure.add_hline(
            y=seuil, line={"width": 1, "dash": "dash", "color": couleur(3)}, row=3, col=1
        )
        figure.update_yaxes(title_text="gamma^2", range=[0, 1.02], row=3, col=1)
        return

    # Sans segments, pas de coherence : on montre ce qui reste, le niveau de
    # l'entree, et on dit pourquoi plutot que de laisser une case vide.
    niveau = np.asarray(resultat["input_level"], dtype="float64")
    maximum = float(np.max(niveau)) or 1.0
    figure.add_trace(
        go.Scatter(
            x=omega,
            y=niveau / maximum,
            name="|F| normalisee",
            line={"color": couleur(5), "width": 1.4},
        ),
        row=3,
        col=1,
    )
    figure.add_hline(
        y=float(resume["regularization"]),
        line={"width": 1, "dash": "dash", "color": couleur(3)},
        row=3,
        col=1,
    )
    figure.update_yaxes(title_text="|F| / max|F|", type="log", row=3, col=1)
    figure.add_annotation(
        text="coherence non calculable : trop peu de segments (voir les avertissements)",
        xref="x domain",
        yref="y domain",
        x=0.99,
        y=0.95,
        xanchor="right",
        yanchor="top",
        showarrow=False,
        font={"size": 10},
        row=3,
        col=1,
    )


def _plages(x: Any, masque: Any) -> list[tuple[float, float]]:
    """Intervalles contigus ou `masque` est vrai, en coordonnees de `x`."""
    import numpy as np

    plages: list[tuple[float, float]] = []
    debut: int | None = None
    for i, actif in enumerate(np.asarray(masque, dtype=bool)):
        if actif and debut is None:
            debut = i
        elif not actif and debut is not None:
            plages.append((float(x[debut]), float(x[i - 1])))
            debut = None
    if debut is not None:
        plages.append((float(x[debut]), float(x[-1])))
    return plages


def _transfer_note(resultat: dict[str, Any], axe: ComplexAxis) -> str:
    resume = resultat["summary"]
    bande = resume.get("usable_band_hz")
    morceaux = [f"Estimateur : {resume['estimator_reason']}"]
    if bande:
        morceaux.append(
            f"Bande utilisable : {bande[0]:.4g} - {bande[1]:.4g} Hz "
            f"({100 * (resume.get('usable_share') or 0):.0f} % du spectre)."
        )
    else:
        morceaux.append(resume.get("reason", "Aucune bande utilisable."))
    morceaux.append(
        f"Amplitude de H en {'dB' if axe.scale == 'db' else 'echelle lineaire'} ; "
        f"phase depliee, graduations en degres."
    )
    for avertissement in resultat.get("warnings", [])[:2]:
        morceaux.append(avertissement)
    return "<br>".join(morceaux)


# ------------------------------------------------------- figures §4 (diagnostic)


def model_diagnostics(
    modele: Any,
    design: Any,
    y: Any,
    *,
    cible: str,
    theme: str = "auto",
) -> list[Any]:
    """Les quatre graphiques qui disent si un modele tient.

    Chacun repond a une question que le `R^2` ne pose pas :

    * **observe contre predit** -- le modele suit-il les donnees sur toute leur
      etendue, ou seulement au milieu ? La premiere bissectrice est tracee : un
      nuage qui s'en ecarte aux extremes signale une forme manquante ;
    * **residus contre valeurs predites** -- l'erreur est-elle de meme ampleur
      partout ? Un entonnoir signale une heteroscedasticite que les erreurs
      types ne prennent pas en compte ;
    * **droite de Henry** -- les residus sont-ils normaux ? Les intervalles de
      confiance en dependent ;
    * **contributions standardisees** -- quel terme fait reellement le travail ?
      Un coefficient brut ne se compare pas d'une variable a l'autre.
    """
    import numpy as np
    import plotly.graph_objects as go
    from scipy import stats

    valeurs = np.asarray(y, dtype="float64")
    matrice = np.column_stack(
        [np.ones(len(design))] + [design[t].to_numpy(dtype="float64") for t in modele.terms]
    )
    predites = matrice @ np.asarray(modele.coefficients, dtype="float64")
    residus = valeurs - predites
    gabarit = template_for(theme)
    commun = {
        "template": gabarit,
        "paper_bgcolor": TRANSPARENT,
        "plot_bgcolor": TRANSPARENT,
        "height": 330,
        "margin": {"l": 70, "r": 30, "t": 50, "b": 55},
        "showlegend": False,
    }

    # 1. observe contre predit
    borne = [float(min(valeurs.min(), predites.min())), float(max(valeurs.max(), predites.max()))]
    observe = go.Figure(
        [
            go.Scatter(
                x=predites,
                y=valeurs,
                mode="markers",
                marker={"color": couleur(0), "size": 5, "opacity": 0.65},
                name="observations",
                hovertemplate="predit %{x:.6g}<br>observe %{y:.6g}<extra></extra>",
            ),
            go.Scatter(
                x=borne,
                y=borne,
                mode="lines",
                line={"color": couleur(6), "width": 1, "dash": "dash"},
                name="y = x",
                hoverinfo="skip",
            ),
        ]
    )
    observe.update_layout(title=f"{cible} : observe contre predit", **commun)
    observe.update_xaxes(title_text="valeur predite")
    observe.update_yaxes(title_text="valeur observee")

    # 2. residus contre valeurs predites
    residuel = go.Figure(
        [
            go.Scatter(
                x=predites,
                y=residus,
                mode="markers",
                marker={"color": couleur(1), "size": 5, "opacity": 0.65},
                hovertemplate="predit %{x:.6g}<br>residu %{y:.6g}<extra></extra>",
            )
        ]
    )
    residuel.add_hline(y=0.0, line={"width": 1, "dash": "dash", "color": couleur(6)})
    residuel.update_layout(title="Residus contre valeurs predites", **commun)
    residuel.update_xaxes(title_text="valeur predite")
    residuel.update_yaxes(title_text="residu")

    # 3. droite de Henry
    ordonnes = np.sort(residus)
    quantiles = stats.norm.ppf((np.arange(1, ordonnes.size + 1) - 0.5) / ordonnes.size)
    pente = float(np.std(ordonnes))
    henry = go.Figure(
        [
            go.Scatter(
                x=quantiles,
                y=ordonnes,
                mode="markers",
                marker={"color": couleur(2), "size": 5, "opacity": 0.65},
                hovertemplate="quantile theorique %{x:.4g}<br>residu %{y:.6g}<extra></extra>",
            ),
            go.Scatter(
                x=quantiles,
                y=quantiles * pente + float(np.mean(ordonnes)),
                mode="lines",
                line={"color": couleur(6), "width": 1, "dash": "dash"},
                hoverinfo="skip",
            ),
        ]
    )
    titre_henry = "Droite de Henry des residus"
    if modele.shapiro_p is not None:
        titre_henry += f" (Shapiro-Wilk p = {modele.shapiro_p:.3g})"
    henry.update_layout(title=titre_henry, **commun)
    henry.update_xaxes(title_text="quantile theorique")
    henry.update_yaxes(title_text="residu ordonne")

    # 4. contributions standardisees
    noms = list(modele.terms)
    contributions = [modele.standardized[i] for i in range(1, len(noms) + 1)]
    ordre = np.argsort([abs(c) for c in contributions])
    barres = go.Figure(
        [
            go.Bar(
                x=[contributions[i] for i in ordre],
                y=[noms[i] for i in ordre],
                orientation="h",
                marker={"color": [couleur(0 if contributions[i] >= 0 else 3) for i in ordre]},
                hovertemplate="%{y}<br>coefficient standardise %{x:.4f}<extra></extra>",
            )
        ]
    )
    barres.update_layout(title="Contribution standardisee par terme", **commun)
    barres.update_xaxes(title_text="beta x sigma(x) / sigma(y)")
    return [observe, residuel, henry, barres]


# ------------------------------------------------------- figures §5 (partition)


def clustering_figures(resultat: dict[str, Any], theme: str = "auto") -> dict[str, Any]:
    """Les cinq figures qui disent si une partition tient.

    Chacune repond a une question distincte, et la quatrieme est la seule qui
    dise ce que les classes *sont* -- les quatre autres disent seulement si
    elles existent.
    """
    figures: dict[str, Any] = {"choix_k": _figure_choix_k(resultat, theme)}
    if resultat.get("best") is not None:
        figures["projection"] = _figure_projection(resultat, theme)
        figures["silhouette"] = _figure_silhouette(resultat, theme)
        figures["centres"] = _figure_centres(resultat, theme)
    stabilite = _figure_stabilite(resultat, theme)
    if stabilite is not None:
        figures["stabilite"] = stabilite
    return figures


def _mise_en_page(theme: str, titre: str, hauteur: int = 380) -> dict[str, Any]:
    return {
        "title": titre,
        "template": template_for(theme),
        "paper_bgcolor": TRANSPARENT,
        "plot_bgcolor": TRANSPARENT,
        "height": hauteur,
        "margin": {"l": 75, "r": 55, "t": 55, "b": 60},
    }


def _figure_choix_k(resultat: dict[str, Any], theme: str) -> Any:
    """Inertie et silhouette contre `k`, avec le seuil de la reference nulle.

    Le coude de l'inertie seul est un mauvais juge -- il en existe toujours un.
    Superposer la silhouette et la ligne du hasard montre d'un coup d'oeil si le
    coude correspond a quelque chose.
    """
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots

    figure = make_subplots(specs=[[{"secondary_y": True}]])
    candidats = [c for c in resultat["candidates"] if c.k >= 2]
    algorithmes = sorted({c.algorithm for c in candidats})

    for index, algorithme in enumerate(algorithmes):
        serie = sorted(
            (c for c in candidats if c.algorithm == algorithme), key=lambda c: c.k
        )
        figure.add_trace(
            go.Scatter(
                x=[c.k for c in serie],
                y=[c.silhouette for c in serie],
                name=f"{algorithme} — silhouette",
                mode="lines+markers",
                line={"color": couleur(index), "width": 2},
            ),
            secondary_y=False,
        )
        figure.add_trace(
            go.Scatter(
                x=[c.k for c in serie],
                y=[c.inertia for c in serie],
                name=f"{algorithme} — inertie",
                mode="lines",
                line={"color": couleur(index), "width": 1, "dash": "dot"},
                opacity=0.55,
            ),
            secondary_y=True,
        )

    retenu = resultat.get("best")
    if retenu is not None:
        figure.add_trace(
            go.Scatter(
                x=[retenu.k],
                y=[retenu.silhouette],
                name="retenu",
                mode="markers",
                marker={"color": couleur(3), "size": 15, "symbol": "star"},
            ),
            secondary_y=False,
        )
        if retenu.null_threshold is not None:
            figure.add_hline(
                y=retenu.null_threshold,
                line={"color": couleur(6), "width": 1, "dash": "dash"},
                annotation_text="seuil du hasard (donnees permutees)",
                annotation_position="bottom right",
            )

    figure.update_layout(
        **_mise_en_page(theme, "Choix du nombre de classes"),
        hovermode="x unified",
        legend={"orientation": "h", "y": -0.18, "x": 0},
    )
    figure.update_xaxes(title_text="nombre de classes k", dtick=1)
    figure.update_yaxes(title_text="silhouette", secondary_y=False)
    figure.update_yaxes(title_text="inertie intra-classe", secondary_y=True, showgrid=False)
    return figure


def _figure_projection(resultat: dict[str, Any], theme: str) -> Any:
    """Nuage projete en deux dimensions, colore par classe, avec ellipses a 2 sigma.

    L'ACP est retenue par defaut parce qu'elle **preserve les distances** dans
    les directions qu'elle montre. Une projection qui les deforme -- t-SNE, UMAP
    -- produit des amas visuels qui ne correspondent a rien et ne justifie
    jamais une partition a elle seule.
    """
    import numpy as np
    import plotly.graph_objects as go
    from sklearn.decomposition import PCA

    matrice = np.asarray(resultat["matrix"], dtype="float64")
    etiquettes = np.asarray(resultat["best"].labels)
    if matrice.shape[1] > 2:
        acp = PCA(n_components=2)
        projete = acp.fit_transform(matrice)
        parts = acp.explained_variance_ratio_
        titres = (
            f"composante 1 ({100 * parts[0]:.1f} % de variance)",
            f"composante 2 ({100 * parts[1]:.1f} %)",
        )
    else:
        projete = matrice
        colonnes = resultat["preparation"]["columns"]
        titres = (colonnes[0], colonnes[1] if len(colonnes) > 1 else "")

    figure = go.Figure()
    for index, classe in enumerate(sorted(set(int(v) for v in etiquettes))):
        dedans = etiquettes == classe
        nom = "bruit" if classe < 0 else f"classe {classe}"
        teinte = "#9aa0a6" if classe < 0 else couleur(index)
        figure.add_trace(
            go.Scatter(
                x=projete[dedans, 0],
                y=projete[dedans, 1],
                mode="markers",
                name=f"{nom} ({int(np.sum(dedans))})",
                marker={"color": teinte, "size": 5, "opacity": 0.7},
            )
        )
        if classe < 0 or int(np.sum(dedans)) < 3:
            continue
        centre = projete[dedans].mean(axis=0)
        ellipse = _ellipse(projete[dedans], centre, np)
        figure.add_trace(
            go.Scatter(
                x=ellipse[0],
                y=ellipse[1],
                mode="lines",
                line={"color": teinte, "width": 1.5},
                showlegend=False,
                hoverinfo="skip",
            )
        )
        figure.add_trace(
            go.Scatter(
                x=[centre[0]],
                y=[centre[1]],
                mode="markers",
                marker={"color": teinte, "size": 13, "symbol": "x"},
                showlegend=False,
                hoverinfo="skip",
            )
        )

    figure.update_layout(**_mise_en_page(theme, "Projection des classes", 480))
    figure.update_xaxes(title_text=titres[0])
    figure.update_yaxes(title_text=titres[1])
    return figure


def _ellipse(points: Any, centre: Any, np: Any, sigmas: float = 2.0) -> tuple[Any, Any]:
    """Contour de covariance a `sigmas` ecarts-types."""
    covariance = np.cov(points, rowvar=False)
    valeurs, vecteurs = np.linalg.eigh(covariance)
    valeurs = np.maximum(valeurs, 0.0)
    angle = np.linspace(0.0, 2.0 * np.pi, 80)
    cercle = np.column_stack([np.cos(angle), np.sin(angle)])
    contour = cercle * (sigmas * np.sqrt(valeurs)) @ vecteurs.T + centre
    return contour[:, 0], contour[:, 1]


def _figure_silhouette(resultat: dict[str, Any], theme: str) -> Any:
    """Silhouette de chaque point, groupee par classe.

    C'est le graphique qui montre immediatement une classe mal separee : une
    moyenne convenable peut cacher une classe entiere sous zero.
    """
    import numpy as np
    import plotly.graph_objects as go
    from sklearn.metrics import silhouette_samples

    matrice = np.asarray(resultat["matrix"], dtype="float64")
    etiquettes = np.asarray(resultat["best"].labels)
    utiles = etiquettes >= 0
    valeurs = silhouette_samples(matrice[utiles], etiquettes[utiles])
    classes = etiquettes[utiles]

    figure = go.Figure()
    position = 0
    ticks: list[float] = []
    libelles: list[str] = []
    for index, classe in enumerate(sorted(set(int(v) for v in classes))):
        dedans = classes == classe
        triees = np.sort(valeurs[dedans])[::-1]
        figure.add_trace(
            go.Bar(
                x=triees,
                y=np.arange(position, position + triees.size),
                orientation="h",
                name=f"classe {classe}",
                marker={"color": couleur(index)},
                hovertemplate=f"classe {classe}<br>silhouette %{{x:.3f}}<extra></extra>",
            )
        )
        ticks.append(position + triees.size / 2)
        libelles.append(f"classe {classe}")
        position += triees.size + max(int(0.02 * valeurs.size), 3)

    figure.add_vline(
        x=float(np.mean(valeurs)),
        line={"color": couleur(6), "width": 1, "dash": "dash"},
        annotation_text=f"moyenne {float(np.mean(valeurs)):.3f}",
    )
    figure.update_layout(
        **_mise_en_page(theme, "Silhouette de chaque observation", 480),
        bargap=0.0,
        showlegend=False,
    )
    figure.update_xaxes(title_text="silhouette")
    figure.update_yaxes(tickvals=ticks, ticktext=libelles, title_text="")
    return figure


def _figure_centres(resultat: dict[str, Any], theme: str) -> Any:
    """Coordonnees paralleles des centres, en ecarts standardises.

    Le graphique d'interpretation : il dit ce que les classes *sont*, la ou les
    autres disent seulement qu'elles existent. Les valeurs sont standardisees
    pour que des variables d'unites differentes se lisent sur un meme axe.
    """
    import numpy as np
    import plotly.graph_objects as go

    colonnes = resultat["preparation"]["columns"]
    original = np.asarray(resultat["original"], dtype="float64")
    etiquettes = np.asarray(resultat["best"].labels)
    moyenne = original.mean(axis=0)
    ecart = np.where(original.std(axis=0) > 1e-12, original.std(axis=0), 1.0)

    figure = go.Figure()
    total = float(etiquettes.size)
    for index, classe in enumerate(sorted(set(int(v) for v in etiquettes if v >= 0))):
        dedans = etiquettes == classe
        centre = (original[dedans].mean(axis=0) - moyenne) / ecart
        part = float(np.sum(dedans)) / total
        figure.add_trace(
            go.Scatter(
                x=colonnes,
                y=centre,
                mode="lines+markers",
                name=f"classe {classe} ({100 * part:.0f} %)",
                line={"color": couleur(index), "width": 1.5 + 5.0 * part},
                hovertemplate="%{x}<br>%{y:+.2f} ecart-type<extra></extra>",
            )
        )
    figure.add_hline(y=0.0, line={"color": couleur(6), "width": 1, "dash": "dash"})
    figure.update_layout(
        **_mise_en_page(theme, "Centres des classes, en ecarts standardises", 420),
        legend={"orientation": "h", "y": -0.25, "x": 0},
    )
    figure.update_yaxes(title_text="ecart au centre global (ecarts-types)")
    return figure


def _figure_stabilite(resultat: dict[str, Any], theme: str) -> Any | None:
    """Distribution des ARI de sous-echantillonnage, par candidat.

    Une moyenne de 0,75 obtenue par moities de 1,0 et 0,5 ne decrit pas le meme
    algorithme qu'une moyenne de 0,75 bien groupee. La boite le montre, la
    moyenne seule le cache.
    """
    import plotly.graph_objects as go

    avec_scores = [c for c in resultat["candidates"] if c.ari_scores]
    if not avec_scores:
        return None

    figure = go.Figure()
    for index, candidat in enumerate(avec_scores):
        figure.add_trace(
            go.Box(
                y=candidat.ari_scores,
                name=f"{candidat.algorithm} k={candidat.k}",
                marker={"color": couleur(index)},
                boxpoints="all",
                jitter=0.4,
            )
        )
    figure.add_hline(
        y=float(resultat["settings"]["stability_ari_min"]),
        line={"color": couleur(3), "width": 1, "dash": "dash"},
        annotation_text="seuil de stabilite",
    )
    figure.update_layout(
        **_mise_en_page(theme, "Stabilite : ARI sur sous-echantillons de 80 %", 400),
        showlegend=False,
    )
    figure.update_yaxes(title_text="ARI", range=[-0.05, 1.05])
    return figure
