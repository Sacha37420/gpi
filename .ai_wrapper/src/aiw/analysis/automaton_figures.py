"""Figures de l'automate : seuils, trace de fusion, diagramme d'etats.

Toutes sont **deterministes, disposition comprise**. Plotly ne dispose pas de
graphes : la position de chaque etat est donc calculee explicitement, ce qui a
l'avantage d'etre reproductible au pixel pres -- deux executions sur les memes
donnees donnent le meme dessin, et un diff sur l'image a un sens.

La figure centrale est la **trace de fusion**. Elle doit se lire seule : elle
*est* l'explication du nombre d'etats. Le coude d'une courbe d'inertie ne prouve
rien -- il en existe toujours un -- alors que voir `L_model` decroitre pendant
que `L_data` monte, et leur somme passer par un minimum, montre exactement ou le
compromis se fait et pourquoi.
"""

from __future__ import annotations

from typing import Any

from .figures import TRANSPARENT, couleur, template_for


def _mise_en_page(theme: str, titre: str, hauteur: int = 400) -> dict[str, Any]:
    return {
        "title": titre,
        "template": template_for(theme),
        "paper_bgcolor": TRANSPARENT,
        "plot_bgcolor": TRANSPARENT,
        "height": hauteur,
        "margin": {"l": 75, "r": 60, "t": 60, "b": 60},
    }


def automaton_figures(resultat: dict[str, Any], theme: str = "auto") -> dict[str, Any]:
    """Les figures qui portent l'argument, dans l'ordre de lecture."""
    figures: dict[str, Any] = {
        "trace": _figure_trace(resultat, theme),
        "diagramme": _figure_diagramme(resultat, theme),
        "occupation": _figure_occupation(resultat, theme),
        "references": _figure_references(resultat, theme),
    }
    seuils = _figure_seuils(resultat, theme)
    if seuils is not None:
        figures["seuils"] = seuils
    return figures


def _figure_trace(resultat: dict[str, Any], theme: str) -> Any:
    """`L_model`, `L_data` et leur somme le long de la trace de fusion.

    Les marqueurs verticaux disent tout : le plafond d'Occam, le minimum de
    `L_total`, et le nombre d'etats retenu. La zone au-dela du plafond est
    grisee et annotee -- ce qui s'y trouve n'est pas garanti.
    """
    import plotly.graph_objects as go

    trace = resultat["trace"]
    if not trace:
        return go.Figure()

    etats = [etape["n_states"] for etape in trace]
    figure = go.Figure(
        [
            go.Scatter(
                x=etats,
                y=[etape["L_model"] for etape in trace],
                name="L_model (description du modele)",
                mode="lines+markers",
                stackgroup="bits",
                line={"color": couleur(0), "width": 1},
            ),
            go.Scatter(
                x=etats,
                y=[etape["L_data"] for etape in trace],
                name="L_data (description des erreurs)",
                mode="lines+markers",
                stackgroup="bits",
                line={"color": couleur(1), "width": 1},
            ),
            go.Scatter(
                x=etats,
                y=[etape["L_total"] for etape in trace],
                name="L_total",
                mode="lines+markers",
                line={"color": couleur(3), "width": 2.5},
            ),
        ]
    )

    occam = resultat.get("occam", {})
    minimum = min(trace, key=lambda e: e["L_total"])
    reperes = [
        (occam.get("m_occam"), "plafond d'Occam", couleur(6)),
        (minimum["n_states"], "minimum de L_total", couleur(2)),
        (resultat.get("retenu", {}).get("n_states"), "retenu", couleur(3)),
    ]
    for position, texte, teinte in reperes:
        if position:
            figure.add_vline(
                x=position,
                line={"color": teinte, "width": 1, "dash": "dash"},
                annotation_text=texte,
                annotation_position="top",
            )

    plafond = occam.get("m_occam")
    if plafond and max(etats) > plafond:
        figure.add_vrect(
            x0=plafond,
            x1=max(etats),
            fillcolor="rgba(127,127,127,0.15)",
            line_width=0,
            annotation_text="au-dela du budget garanti",
            annotation_position="top right",
        )

    figure.update_layout(
        **_mise_en_page(theme, "Trace de fusion : ou se fait le compromis", 440),
        hovermode="x unified",
        legend={"orientation": "h", "y": -0.18, "x": 0},
    )
    figure.update_xaxes(title_text="nombre d'etats m", dtick=1)
    figure.update_yaxes(title_text="bits")
    return figure


def _disposition(automate: Any) -> dict[int, tuple[float, float]]:
    """Position de chaque etat : niveau de parcours en largeur, rang centre.

    Calculee et non tiree : c'est ce qui rend le dessin reproductible au pixel
    pres, et donc comparable d'une execution a l'autre.
    """
    from collections import deque

    niveaux: dict[int, int] = {0: 0}
    file = deque([0])
    while file:
        etat = file.popleft()
        for symbole in range(automate.alphabet_size):
            cible = automate.delta[etat][symbole]
            if cible not in niveaux:
                niveaux[cible] = niveaux[etat] + 1
                file.append(cible)

    par_niveau: dict[int, list[int]] = {}
    for etat in sorted(niveaux):
        par_niveau.setdefault(niveaux[etat], []).append(etat)

    positions: dict[int, tuple[float, float]] = {}
    for niveau, etats in sorted(par_niveau.items()):
        for rang, etat in enumerate(etats):
            positions[etat] = (float(niveau), rang - (len(etats) - 1) / 2.0)
    return positions


def _figure_diagramme(resultat: dict[str, Any], theme: str) -> Any:
    """Le diagramme d'etats, dispose explicitement.

    Les etiquettes d'aretes ne sont portees que si le graphe reste lisible ;
    au-dela elles passent dans la table de transition, qui les rend toutes.
    """
    import numpy as np
    import plotly.graph_objects as go

    automate = resultat.get("automaton")
    if automate is None:
        return go.Figure()

    encoding = resultat.get("encoding")
    positions = _disposition(automate)
    figure = go.Figure()

    n_aretes = automate.n_states * automate.alphabet_size
    etiqueter = n_aretes <= 40
    annotations = []

    for etat in range(automate.n_states):
        if etat not in positions:
            continue
        x0, y0 = positions[etat]
        for symbole in range(automate.alphabet_size):
            cible = automate.delta[etat][symbole]
            if cible not in positions:
                continue
            x1, y1 = positions[cible]
            if etat == cible:
                # Boucle : un arc de rayon fixe au-dessus du noeud.
                angles = np.linspace(0, 2 * np.pi, 40)
                figure.add_trace(
                    go.Scatter(
                        x=x0 + 0.16 * np.cos(angles),
                        y=y0 + 0.28 + 0.16 * np.sin(angles),
                        mode="lines",
                        line={"color": couleur(6), "width": 1},
                        hoverinfo="skip",
                        showlegend=False,
                    )
                )
                continue
            decalage = 0.15 * symbole
            milieu = ((x0 + x1) / 2, (y0 + y1) / 2 + decalage)
            figure.add_trace(
                go.Scatter(
                    x=[x0, milieu[0], x1],
                    y=[y0, milieu[1], y1],
                    mode="lines",
                    line={"color": couleur(6), "width": 1},
                    hoverinfo="skip",
                    showlegend=False,
                )
            )
            annotations.append(
                {
                    "x": x0 + 0.85 * (x1 - x0),
                    "y": y0 + 0.85 * (y1 - y0),
                    "ax": x0,
                    "ay": y0,
                    "xref": "x",
                    "yref": "y",
                    "axref": "x",
                    "ayref": "y",
                    "showarrow": True,
                    "arrowhead": 2,
                    "arrowsize": 1,
                    "arrowwidth": 1,
                    "arrowcolor": couleur(6),
                    "text": "",
                }
            )
            if etiqueter and encoding is not None:
                annotations.append(
                    {
                        "x": milieu[0],
                        "y": milieu[1],
                        "text": encoding.describe(symbole)[:28],
                        "showarrow": False,
                        "font": {"size": 9},
                        "bgcolor": "rgba(255,255,255,0.55)",
                    }
                )

    visites = automate.visits or [1] * automate.n_states
    figure.add_trace(
        go.Scatter(
            x=[positions[q][0] for q in sorted(positions)],
            y=[positions[q][1] for q in sorted(positions)],
            mode="markers+text",
            marker={
                "size": [14 + 8 * np.log1p(visites[q]) for q in sorted(positions)],
                "color": [couleur(automate.outputs[q]) for q in sorted(positions)],
                "line": {
                    "width": [3 if q == 0 else 1 for q in sorted(positions)],
                    "color": "#1a1a1a",
                },
            },
            text=[str(q) for q in sorted(positions)],
            textposition="middle center",
            customdata=[
                [
                    visites[q],
                    automate.labels[automate.outputs[q]] if automate.labels else "",
                    "puits" if q == automate.sink else "etat",
                ]
                for q in sorted(positions)
            ],
            hovertemplate=(
                "etat %{text} (%{customdata[2]})<br>visites %{customdata[0]}"
                "<br>sortie %{customdata[1]}<extra></extra>"
            ),
            showlegend=False,
        )
    )

    figure.update_layout(**_mise_en_page(theme, "Diagramme d'etats", 460))
    figure.layout.annotations = annotations
    figure.update_xaxes(showgrid=False, zeroline=False, showticklabels=False)
    figure.update_yaxes(showgrid=False, zeroline=False, showticklabels=False)
    return figure


def _figure_occupation(resultat: dict[str, Any], theme: str) -> Any:
    """Effectif par etat : un etat maigre se voit immediatement.

    C'est la figure qui rend visibles les regles de support -- un etat visite
    trois fois ne decrit pas une regle, il decrit trois trajectoires.
    """
    import plotly.graph_objects as go

    automate = resultat.get("automaton")
    if automate is None or not automate.visits:
        return go.Figure()

    etats = list(range(automate.n_states))
    figure = go.Figure(
        [
            go.Bar(
                x=etats,
                y=automate.visits,
                marker={"color": [couleur(automate.outputs[q]) for q in etats]},
                hovertemplate="etat %{x}<br>%{y} visites<extra></extra>",
            )
        ]
    )
    # Le seuil reellement applique par la regle R4 -- plus un repli a 20 qu'aucun
    # calcul n'appliquait : une figure qui affiche un seuil doit afficher celui-la.
    seuil = int(resultat["min_visits_per_state"])
    figure.add_hline(
        y=seuil,
        line={"color": couleur(3), "width": 1, "dash": "dash"},
        annotation_text=f"seuil de soutien ({seuil})",
    )
    figure.update_layout(**_mise_en_page(theme, "Occupation des etats", 340), showlegend=False)
    figure.update_xaxes(title_text="etat", dtick=1)
    figure.update_yaxes(title_text="visites")
    return figure


def _figure_references(resultat: dict[str, Any], theme: str) -> Any:
    """Comparaison aux references. La conclusion se lit dessus, pas en note.

    Si l'automate ne bat pas la regle sans memoire, la memoire d'etat n'est pas
    justifiee -- et c'est la premiere chose que le lecteur doit voir.
    """
    import plotly.graph_objects as go

    references = resultat.get("references", {})
    noms = ["classe majoritaire", "regle sans memoire", "automate"]
    valeurs = [
        references.get("classe_majoritaire"),
        references.get("sans_memoire"),
        references.get("automate"),
    ]
    validation = references.get("validation_croisee") or {}
    if validation.get("disponible"):
        noms.append("automate (validation croisee)")
        valeurs.append(validation.get("erreur_moyenne"))

    figure = go.Figure(
        [
            go.Bar(
                x=noms,
                y=valeurs,
                marker={"color": [couleur(6), couleur(1), couleur(0), couleur(2)][: len(noms)]},
                hovertemplate="%{x}<br>erreur %{y:.4f}<extra></extra>",
            )
        ]
    )
    titre = "Comparaison aux references"
    if references.get("memoire_justifiee") is False:
        titre += " — la memoire d'etat n'est pas justifiee"
    figure.update_layout(**_mise_en_page(theme, titre, 340), showlegend=False)
    figure.update_yaxes(title_text="taux d'erreur", rangemode="tozero")
    return figure


def _figure_seuils(resultat: dict[str, Any], theme: str) -> Any | None:
    """Gain d'information de chaque coupure retenue.

    La spec demande en plus la distribution de chaque variable avec ses seuils
    en traits verticaux ; elle demande des donnees brutes que le resultat ne
    transporte pas. Le gain, lui, dit deja *pourquoi ces coupures-la*.
    """
    import plotly.graph_objects as go

    coupures = resultat.get("cuts") or {}
    if not coupures:
        return None

    entrees = resultat.get("inputs") or []
    noms: list[str] = []
    gains: list[float] = []
    for variable in sorted(coupures, key=str):
        indice = int(variable)
        # Le nom de la colonne, jamais son indice : « v2 >= 3,1 » n'est pas une
        # regle qu'un lecteur du rapport puisse verifier.
        nom = entrees[indice] if indice < len(entrees) else f"v{indice}"
        for coupe in coupures[variable]:
            noms.append(f"{nom} >= {coupe['threshold']:.4g}")
            gains.append(coupe["gain"])
    if not noms:
        return None

    figure = go.Figure(
        [
            go.Bar(
                x=gains,
                y=noms,
                orientation="h",
                marker={"color": couleur(0)},
                hovertemplate="%{y}<br>gain %{x:.4f} bit<extra></extra>",
            )
        ]
    )
    figure.update_layout(
        **_mise_en_page(theme, "Coupures retenues et leur gain d'information", 320),
        showlegend=False,
    )
    figure.update_xaxes(title_text="gain d'information (bits)")
    return figure


__all__ = ["automaton_figures"]
