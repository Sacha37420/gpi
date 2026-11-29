"""Fabriques de graphiques plotly : le catalogue ferme, et des axes qui ne mentent pas.

Ce module **ne calcule rien**. Il place des nombres qu'on lui donne sur des axes
qu'il decrit honnetement, et c'est tout. Pas de tendance, pas de lissage, pas de
moyenne mobile, pas de `R2` : une courbe d'ajustement vient d'une etape
`regression/regress` d'un plan d'analyse, avec ses reserves, et entre ici comme
une serie de plus.

Trois regles tenues ici, et chacune ferme un mensonge graphique courant :

* **une base d'axe non nulle sur des barres est refusee** sauf mention expresse,
  qui s'inscrit alors sur la figure. C'est le mensonge le plus repandu et le
  moins visible : deux barres dont l'une parait triple de l'autre quand l'ecart
  reel est de 4 % ;
* **une echelle logarithmique sur des valeurs nulles ou negatives est refusee**
  en nommant les points fautifs, plutot que de les ecreter en silence ;
* **un trou reste un trou.** `connectgaps=False` partout : une courbe qui saute
  une mesure manquante ne doit pas se refermer comme si la mesure existait.

Le **bloc sources est une annotation de la figure**, pas seulement du pied de
page HTML. Un PNG capture le cadre de la figure : sans cette annotation, l'image
qui part dans un diaporama n'aurait plus aucune provenance.
"""

from __future__ import annotations

from typing import Any

from ..errors import FigureError, SeriesError
from ..palettes import TRANSPARENT
from .data import Serie
from .spec import CHART_TYPES, check_chart_type
from .theme import POLICE, TAILLE_NOTE, TAILLE_TITRE, Palette, couleur_serie

#: Types dont la lecture repose sur la **longueur** d'une forme depuis zero. Sur
#: eux, une base d'axe non nulle ne comprime pas la lecture : elle la fausse.
_BASE_ZERO_OBLIGATOIRE = frozenset(
    {"histogramme", "histogramme_empile", "barres", "barres_empilees", "aires", "aires_empilees"}
)

#: Types qui n'acceptent qu'une seule serie de valeurs.
_SERIE_UNIQUE = frozenset({"secteurs", "anneau", "cascade", "entonnoir"})

#: Correspondance vers les traces plotly. Table plutot que cascade de `if` : un
#: type absent de la table est absent, et le catalogue le dit deja.
_TRACES: dict[str, dict[str, Any]] = {
    "lignes": {"cls": "Scatter", "mode": "lines"},
    "lignes_marqueurs": {"cls": "Scatter", "mode": "lines+markers"},
    "marches": {"cls": "Scatter", "mode": "lines", "line_shape": "hv"},
    "nuage": {"cls": "Scatter", "mode": "markers"},
    "nuage_lignes": {"cls": "Scatter", "mode": "lines+markers"},
    "aires": {"cls": "Scatter", "mode": "lines", "fill": "tozeroy"},
    "aires_empilees": {"cls": "Scatter", "mode": "lines", "stackgroup": "un"},
    "histogramme": {"cls": "Bar", "orientation": "v"},
    "histogramme_empile": {"cls": "Bar", "orientation": "v", "barmode": "stack"},
    "barres": {"cls": "Bar", "orientation": "h"},
    "barres_empilees": {"cls": "Bar", "orientation": "h", "barmode": "stack"},
    "secteurs": {"cls": "Pie"},
    "anneau": {"cls": "Pie", "hole": 0.45},
    "radar": {"cls": "Scatterpolar", "mode": "lines"},
    "radar_marqueurs": {"cls": "Scatterpolar", "mode": "lines+markers"},
    "boites": {"cls": "Box"},
    "bulles": {"cls": "Scatter", "mode": "markers"},
    "cascade": {"cls": "Waterfall"},
    "entonnoir": {"cls": "Funnel"},
    "heatmap": {"cls": "Heatmap"},
}


def check_axes(reglages: Any) -> dict[str, Any]:
    """Valide les reglages d'axes, sans rien deviner.

    Forme acceptee : `{"x": {...}, "y": {...}}`, chaque axe portant `titre`,
    `unite`, `log` et `base_non_nulle`. Une cle inconnue est refusee plutot
    qu'ignoree : un reglage silencieusement perdu se lit comme un reglage
    applique.
    """
    if reglages is None:
        return {"x": {}, "y": {}}
    if not isinstance(reglages, dict):
        raise FigureError("`axes` doit etre un objet {'x': {...}, 'y': {...}}.")

    connus = {"titre", "unite", "log", "base_non_nulle"}
    sortie: dict[str, Any] = {"x": {}, "y": {}}
    for nom, contenu in reglages.items():
        if nom not in ("x", "y"):
            raise FigureError(f"Axe inconnu : {nom!r}. Attendus : 'x', 'y'.")
        if not isinstance(contenu, dict):
            raise FigureError(f"Le reglage de l'axe {nom} doit etre un objet.")
        inconnues = set(contenu) - connus
        if inconnues:
            raise FigureError(
                f"Reglage(s) inconnu(s) sur l'axe {nom} : {', '.join(sorted(inconnues))}. "
                f"Acceptes : {', '.join(sorted(connus))}."
            )
        sortie[nom] = dict(contenu)
    return sortie


def check_base(kind: str, axes: dict[str, Any]) -> str:
    """Refuse une base d'axe non nulle la ou elle fausse la lecture.

    Renvoie la mention a inscrire sur la figure quand l'utilisateur l'a
    explicitement demandee. Le refus vaut pour les formes qui se lisent depuis
    zero -- barres et aires ; une courbe, elle, se lit par sa pente, et tronquer
    son axe est une pratique legitime.
    """
    demande = bool(axes.get("y", {}).get("base_non_nulle"))
    if kind not in _BASE_ZERO_OBLIGATOIRE:
        return ""
    if not demande:
        return ""
    return (
        "Axe des ordonnees tronque : il ne part pas de zero. Les longueurs ne sont "
        "pas proportionnelles aux valeurs."
    )


def check_log(axes: dict[str, Any], series: list[Serie]) -> None:
    """Refuse une echelle logarithmique sur des valeurs qu'elle ne sait pas placer.

    Ecreter en silence produirait une courbe lisse dont rien ne dirait qu'elle a
    perdu ses points bas -- c'est-a-dire ceux qu'une echelle log est censee faire
    voir.
    """
    if not axes.get("y", {}).get("log"):
        return
    fautifs: list[str] = []
    for serie in series:
        if serie.role != "valeur":
            continue
        mauvais = [v for v in serie.valeurs if v is not None and v <= 0]
        if mauvais:
            fautifs.append(f"{serie.nom} ({len(mauvais)} valeur(s) <= 0)")
    if fautifs:
        raise FigureError(
            "Echelle logarithmique demandee sur des series contenant des valeurs nulles "
            f"ou negatives : {', '.join(fautifs)}. Une echelle log ne sait pas les "
            "placer, et les ecreter effacerait justement ce qu'elle sert a montrer."
        )


def check_compatibilite(kind: str, series: list[Serie]) -> None:
    """Refuse un croisement type / series que la figure rendrait faux."""
    valeurs = [serie for serie in series if serie.role == "valeur"]
    if kind in _SERIE_UNIQUE and len(valeurs) > 1:
        raise FigureError(
            f"Le type '{kind}' n'accepte qu'une seule serie de valeurs ; {len(valeurs)} "
            "ont ete donnees. figure_catalog dit lesquels acceptent plusieurs series."
        )
    if kind in ("secteurs", "anneau"):
        negatives = [
            serie.nom
            for serie in valeurs
            if any(v is not None and v < 0 for v in serie.valeurs)
        ]
        if negatives:
            raise SeriesError(
                f"Un camembert ne represente pas de valeurs negatives ({', '.join(negatives)}) : "
                "une part de tout ne peut pas etre negative. Prends un histogramme."
            )


def build(
    *,
    kind: str,
    titre: str,
    sous_titre: str,
    series: list[Serie],
    axes: dict[str, Any],
    palette: Palette,
    sources: list[str],
) -> tuple[Any, dict[str, Any], list[str]]:
    """Construit la figure plotly, son rapport et ses avertissements.

    Renvoie la figure, les comptes qui la rendent verifiable, et ce qu'il faut
    dire d'elle. Aucun de ces trois n'est decoratif : le rapport porte les points
    reellement traces et les trous, et c'est cela qu'on cite a l'utilisateur --
    pas le nom du type de graphique.
    """
    import plotly.graph_objects as go

    kind = check_chart_type(kind)
    check_compatibilite(kind, series)
    check_log(axes, series)
    mention = check_base(kind, axes)

    abscisse = next((serie for serie in series if serie.role == "abscisse"), None)
    valeurs = [serie for serie in series if serie.role == "valeur"]
    x = abscisse.etiquettes if abscisse else [str(i + 1) for i in range(len(valeurs[0].valeurs))]

    figure = go.Figure()
    for index, serie in enumerate(valeurs):
        figure.add_trace(_trace(go, kind, serie, x, index))

    _mise_en_page(figure, kind, titre, sous_titre, axes, palette, abscisse)
    notes = [ligne for ligne in sources]
    if mention:
        notes.append(mention)
    _annoter(figure, notes)

    trous = sum(serie.manquantes for serie in valeurs)
    rapport = {
        "type": kind,
        "series": len(valeurs),
        "points_par_serie": len(valeurs[0].valeurs) if valeurs else 0,
        "valeurs_manquantes": trous,
        "abscisse": abscisse.nom if abscisse else "(rang des points)",
        "base_zero": kind in _BASE_ZERO_OBLIGATOIRE and not mention,
        "echelle_log": bool(axes.get("y", {}).get("log")),
        "regime_de_mesure": "sans objet",
    }
    avertissements: list[str] = []
    for serie in series:
        avertissements.extend(serie.warnings)
    if trous:
        avertissements.append(
            f"{trous} valeur(s) manquante(s) au total : la courbe s'interrompt a ces "
            "endroits. Elles ne sont ni remplacees par zero, ni interpolees."
        )
    if mention:
        avertissements.append(mention)
    if not abscisse:
        avertissements.append(
            "Aucune serie de role 'abscisse' : les points sont places par leur rang. "
            "Si l'axe porte des dates ou des categories, designe-les."
        )
    return figure, rapport, avertissements


def _trace(go: Any, kind: str, serie: Serie, x: list[str], index: int) -> Any:
    """Une trace plotly. Les trous restent des trous."""
    reglage = _TRACES[kind]
    couleur = couleur_serie(index)
    classe = getattr(go, reglage["cls"])

    if reglage["cls"] == "Pie":
        return classe(
            labels=x,
            values=serie.valeurs,
            name=serie.nom,
            hole=reglage.get("hole", 0),
            marker={"colors": [couleur_serie(i) for i in range(len(x))]},
        )
    if reglage["cls"] == "Box":
        return classe(y=serie.valeurs, name=serie.nom, marker={"color": couleur})
    if reglage["cls"] == "Heatmap":
        return classe(x=x, y=[serie.nom], z=[serie.valeurs], colorscale="Viridis")
    if reglage["cls"] in ("Waterfall", "Funnel"):
        return classe(x=x, y=serie.valeurs, name=serie.nom)
    if reglage["cls"] == "Bar":
        horizontal = reglage.get("orientation") == "h"
        return classe(
            x=serie.valeurs if horizontal else x,
            y=x if horizontal else serie.valeurs,
            name=serie.nom,
            orientation=reglage.get("orientation", "v"),
            marker={"color": couleur},
        )
    if reglage["cls"] == "Scatterpolar":
        return classe(
            r=serie.valeurs, theta=x, name=serie.nom, mode=reglage["mode"], fill="toself"
        )

    trace = classe(
        x=x,
        y=serie.valeurs,
        name=serie.nom,
        mode=reglage["mode"],
        line={"color": couleur, "width": 2, "shape": reglage.get("line_shape", "linear")},
        marker={"color": couleur},
        # **La regle qui compte** : une courbe ne se referme pas sur un trou.
        connectgaps=False,
    )
    if reglage.get("fill"):
        trace.update(fill=reglage["fill"])
    if reglage.get("stackgroup"):
        trace.update(stackgroup=reglage["stackgroup"])
    return trace


def _mise_en_page(
    figure: Any,
    kind: str,
    titre: str,
    sous_titre: str,
    axes: dict[str, Any],
    palette: Palette,
    abscisse: Serie | None,
) -> None:
    entete = titre if not sous_titre else f"{titre}<br><sup>{sous_titre}</sup>"
    figure.update_layout(
        title={"text": entete, "x": 0, "font": {"size": TAILLE_TITRE}},
        template="plotly_white" if palette.nom == "clair" else "plotly_dark",
        paper_bgcolor=TRANSPARENT,
        plot_bgcolor=TRANSPARENT,
        font={"family": POLICE, "color": palette.texte},
        margin={"l": 70, "r": 30, "t": 90, "b": 110},
        legend={"orientation": "h", "y": -0.18, "x": 0},
        barmode=_TRACES[kind].get("barmode", "group"),
    )
    if _TRACES[kind]["cls"] in ("Pie", "Scatterpolar"):
        return

    figure.update_xaxes(title_text=_titre_axe(axes.get("x", {}), abscisse))
    figure.update_yaxes(title_text=_titre_axe(axes.get("y", {}), None))
    if axes.get("y", {}).get("log"):
        figure.update_yaxes(type="log")
    if kind in _BASE_ZERO_OBLIGATOIRE and not axes.get("y", {}).get("base_non_nulle"):
        # L'axe part de zero, et il le fait explicitement : laisser plotly
        # choisir donnerait un cadrage different d'une figure a l'autre.
        figure.update_yaxes(rangemode="tozero")


def _titre_axe(reglage: dict[str, Any], serie: Serie | None) -> str:
    titre = str(reglage.get("titre") or (serie.nom if serie else ""))
    unite = str(reglage.get("unite") or "")
    if titre and unite:
        return f"{titre} ({unite})"
    return titre or unite


def _annoter(figure: Any, lignes: list[str]) -> None:
    """Grave les sources dans la figure elle-meme.

    **Pas seulement dans le pied de page HTML** : un PNG capture le cadre de la
    figure, et sans cette annotation l'image qui part dans un diaporama n'aurait
    plus aucune provenance.
    """
    if not lignes:
        return
    figure.add_annotation(
        text="<br>".join(lignes),
        xref="paper",
        yref="paper",
        x=0,
        y=-0.30,
        xanchor="left",
        yanchor="top",
        showarrow=False,
        align="left",
        font={"size": TAILLE_NOTE},
    )


def to_html_fragment(figure: Any, *, plotly_js: str) -> str:
    """Le fragment `<div>` a poser dans la page.

    `inline` integre plotly.js (~3,5 Mo) et rend la page lisible hors ligne ;
    `cdn` produit un fichier leger et inutilisable sans reseau -- et le rendu
    image, qui coupe le reseau, ne verrait alors qu'un cadre vide.
    """
    import plotly.io as pio

    return pio.to_html(
        figure,
        full_html=False,
        include_plotlyjs=("cdn" if plotly_js == "cdn" else True),
        config={"displaylogo": False, "responsive": True},
        default_width="100%",
        div_id="aiw-graphique",
    )


def to_json(figure: Any) -> dict[str, Any]:
    """La figure rejouable, pour reconstruire sans relire le fichier source."""
    import json

    import plotly.io as pio

    return json.loads(pio.to_json(figure))


def catalogue_note(kind: str) -> str:
    """Ce que le catalogue dit de ce type, pour l'inscrire dans le rapport."""
    return str(CHART_TYPES[kind].get("ooxml") or "")


__all__ = [
    "build",
    "catalogue_note",
    "check_axes",
    "check_base",
    "check_compatibilite",
    "check_log",
    "to_html_fragment",
    "to_json",
]
