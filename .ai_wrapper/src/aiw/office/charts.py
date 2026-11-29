"""Construction d'un graphique natif, pour Word comme pour PowerPoint.

Un graphique OOXML n'est pas une image : c'est une partie `chart1.xml` plus le
petit classeur Excel qui porte ses donnees, et c'est ce classeur qui permet a
l'utilisateur de rouvrir le graphique, de corriger un chiffre et de le voir se
redessiner. Coller une capture d'ecran a la place aurait l'air identique et ne
serait plus modifiable -- la difference ne se voit qu'au moment ou quelqu'un
essaie.

python-pptx sait construire cet ensemble ; python-docx ne le sait pas. Plutot que
de reecrire un generateur de `chart1.xml` -- plusieurs centaines de lignes dont
chaque erreur produit un document que Word « repare » en supprimant la figure --
on fabrique le graphique dans une presentation jetable, en memoire, puis on
transplante ses parties dans le document vise. Le generateur reste celui,
eprouve, de python-pptx, et le document Word recoit une figure identique a celle
qu'aurait produite Office.
"""

from __future__ import annotations

from io import BytesIO
from typing import Any

from pptx import Presentation
from pptx.chart.data import CategoryChartData, XyChartData
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.util import Emu

from ..errors import DocumentError
from .package import OoxmlPackage

#: Type demande -> type XL. Les libelles sont ceux d'un utilisateur, pas ceux du
#: format : « histogramme » est ce qu'Office appelle un graphique en colonnes.
CHART_TYPES: dict[str, Any] = {
    "histogramme": XL_CHART_TYPE.COLUMN_CLUSTERED,
    "histogramme_empile": XL_CHART_TYPE.COLUMN_STACKED,
    "barres": XL_CHART_TYPE.BAR_CLUSTERED,
    "barres_empilees": XL_CHART_TYPE.BAR_STACKED,
    "lignes": XL_CHART_TYPE.LINE,
    "lignes_marqueurs": XL_CHART_TYPE.LINE_MARKERS,
    "aires": XL_CHART_TYPE.AREA,
    "aires_empilees": XL_CHART_TYPE.AREA_STACKED,
    "secteurs": XL_CHART_TYPE.PIE,
    "anneau": XL_CHART_TYPE.DOUGHNUT,
    "radar": XL_CHART_TYPE.RADAR,
    "radar_marqueurs": XL_CHART_TYPE.RADAR_MARKERS,
    "nuage": XL_CHART_TYPE.XY_SCATTER,
    "nuage_lignes": XL_CHART_TYPE.XY_SCATTER_LINES,
}

#: Types qui n'affichent qu'une serie. En donner plusieurs ne provoque pas
#: d'erreur : Office trace la premiere et ignore les autres, silencieusement.
_SINGLE_SERIES = frozenset({"secteurs", "anneau"})

#: Types dont les abscisses sont des nombres et non des categories.
_XY_TYPES = frozenset({"nuage", "nuage_lignes"})

_LEGEND_POSITIONS = {
    "bas": XL_LEGEND_POSITION.BOTTOM,
    "haut": XL_LEGEND_POSITION.TOP,
    "gauche": XL_LEGEND_POSITION.LEFT,
    "droite": XL_LEGEND_POSITION.RIGHT,
}


def validate(kind: str, categories: list[Any], series: list[dict[str, Any]]) -> list[str]:
    """Verifie la coherence des donnees et rend les reserves a afficher.

    Un graphique dont une serie est plus courte que les categories ne provoque
    aucune erreur : Office complete par du vide, et la courbe s'arrete au milieu
    sans que rien ne le dise. Le refus est ici, avant l'ecriture.
    """
    if kind not in CHART_TYPES:
        raise DocumentError(
            f"Type de graphique inconnu : {kind!r}. Valeurs possibles : "
            f"{', '.join(sorted(CHART_TYPES))}."
        )
    if not categories:
        raise DocumentError(
            "`categories` est vide : un graphique sans abscisses n'a rien a tracer."
        )
    if not series:
        raise DocumentError("`series` est vide : un graphique sans serie n'a rien a tracer.")

    warnings: list[str] = []
    for position, item in enumerate(series):
        if not isinstance(item, dict) or "valeurs" not in item:
            raise DocumentError(
                f"La serie {position} doit etre un objet avec `nom` et `valeurs`."
            )
        values = item["valeurs"]
        if not isinstance(values, list):
            raise DocumentError(f"`valeurs` de la serie {position} doit etre une liste.")
        if len(values) != len(categories):
            raise DocumentError(
                f"La serie {position} ({item.get('nom') or 'sans nom'}) compte "
                f"{len(values)} valeur(s) pour {len(categories)} categorie(s). Office "
                "completerait par du vide sans le signaler : corrige les longueurs."
            )
        for value in values:
            if value is not None and not isinstance(value, (int, float)):
                raise DocumentError(
                    f"La serie {position} contient une valeur non numerique : "
                    f"{value!r}. Un graphique ne trace que des nombres."
                )

    if kind in _SINGLE_SERIES and len(series) > 1:
        warnings.append(
            f"Un graphique '{kind}' n'affiche qu'une serie : les {len(series) - 1} "
            "autres seront ignorees par Office, sans message. Choisis un histogramme "
            "ou des barres pour les comparer."
        )
    if kind in _XY_TYPES:
        non_numeric = [c for c in categories if not isinstance(c, (int, float))]
        if non_numeric:
            raise DocumentError(
                f"Un graphique '{kind}' porte des abscisses numeriques ; "
                f"{len(non_numeric)} categorie(s) n'en sont pas, a commencer par "
                f"{non_numeric[0]!r}. Utilise 'lignes' pour des abscisses textuelles."
            )
    missing = sum(1 for s in series for v in s["valeurs"] if v is None)
    if missing:
        warnings.append(
            f"{missing} valeur(s) manquante(s) : Office laisse un trou dans la courbe "
            "plutot que de relier les points voisins."
        )
    return warnings


def build_chart_package(
    *,
    kind: str,
    categories: list[Any],
    series: list[dict[str, Any]],
    title: str = "",
    legend: str | None = "bas",
    width_emu: int,
    height_emu: int,
) -> tuple[OoxmlPackage, str, str]:
    """Fabrique un graphique et rend `(paquet jetable, partie du graphique, hote)`.

    Le paquet renvoye n'est jamais enregistre : il ne sert qu'a fournir un
    sous-graphe de parties valide, que l'appelant transplante dans le document
    reel.
    """
    prs = Presentation()
    prs.slide_width = Emu(max(width_emu + 914400, 914400))
    prs.slide_height = Emu(max(height_emu + 914400, 914400))
    slide = prs.slides.add_slide(prs.slide_layouts[6])

    if kind in _XY_TYPES:
        data = XyChartData()
        for item in series:
            serie = data.add_series(str(item.get("nom") or ""))
            for x, y in zip(categories, item["valeurs"], strict=True):
                if y is not None:
                    serie.add_data_point(float(x), float(y))
    else:
        data = CategoryChartData()
        data.categories = [str(c) for c in categories]
        for item in series:
            data.add_series(
                str(item.get("nom") or ""),
                tuple(None if v is None else float(v) for v in item["valeurs"]),
            )

    frame = slide.shapes.add_chart(
        CHART_TYPES[kind], Emu(0), Emu(0), Emu(width_emu), Emu(height_emu), data
    )
    chart = frame.chart
    if title:
        chart.has_title = True
        chart.chart_title.text_frame.text = title
    else:
        chart.has_title = False
    if not legend:
        chart.has_legend = False
    else:
        if legend not in _LEGEND_POSITIONS:
            raise DocumentError(
                f"Position de legende inconnue : {legend!r}. Valeurs possibles : "
                f"{', '.join(sorted(_LEGEND_POSITIONS))}, ou une chaine vide pour aucune."
            )
        chart.has_legend = True
        chart.legend.position = _LEGEND_POSITIONS[legend]
        # Sans cela, Office reserve la place de la legende *dans* la zone de
        # trace : le graphique se retrecit d'un tiers sans qu'on l'ait demande.
        chart.legend.include_in_layout = False

    buffer = BytesIO()
    prs.save(buffer)
    pkg = OoxmlPackage.from_bytes(buffer.getvalue())

    slide_part = _first_slide(pkg)
    chart_part = None
    for rel in pkg.rels(slide_part).values():
        if rel.reltype.endswith("/chart") and rel.partname:
            chart_part = rel.partname
            break
    if chart_part is None:  # pragma: no cover - python-pptx garantit la relation
        raise DocumentError("Le graphique construit ne porte pas de partie chart.")
    return pkg, chart_part, slide_part


def _first_slide(pkg: OoxmlPackage) -> str:
    from .figures import slide_partnames

    slides = slide_partnames(pkg)
    if not slides:  # pragma: no cover - une presentation neuve en a toujours une
        raise DocumentError("Presentation jetable sans diapositive.")
    return slides[0]


__all__ = ["CHART_TYPES", "build_chart_package", "validate"]
