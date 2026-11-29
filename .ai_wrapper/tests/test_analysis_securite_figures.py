"""Point de securite du §3.6, etape 3 du §8 : a tester, pas a supposer --
puis sa fermeture, a l'etape 4.

Les titres et noms de trace Plotly sont construits par interpolation de chaines
qui peuvent venir de l'utilisateur -- `label` choisi par l'agent, unites et noms
declares dans le `spec`, **valeurs** d'une cible categorielle reprises dans les
etiquettes de l'automate -- sans passer par `html.escape`, alors qu'ils sont
serialises dans le meme document que les tableaux proteges.

Deux questions distinctes, et les tests ne repondent qu'a la premiere :

1. **Sortie du bloc `<script>`** -- une chaine contenant `</script>` ou `<!--`
   peut-elle refermer le script qui porte le JSON de la figure et injecter du
   HTML actif dans le document ? C'est verifiable sur les octets produits.
2. **Pseudo-HTML de Plotly** -- Plotly.js interprete un sous-ensemble de
   balises dans ses textes (`<b>`, `<a href>`...) au moment du rendu. Ce
   comportement vit dans le navigateur. Depuis l'etape 4, la question est
   fermee **en amont** : `neutraliser_textes()` echappe tout texte de figure
   avant la serialisation, et ne restaure que `<br>`, `<b>` et `<extra>`,
   ecrites par le module. Les derniers tests verifient cette fermeture sur le
   JSON produit -- pas l'affichage, qui reste celui de Plotly.js.
"""

from __future__ import annotations

import re

import pytest

from aiw.analysis import INSTALL_COMMAND, dependencies_available

pytestmark = pytest.mark.skipif(
    not dependencies_available(),
    reason=f"extra `analysis` absent : {INSTALL_COMMAND}",
)

HOSTILE = '</script><script>alert("xss")</script><!--<img src=x onerror=alert(1)>'
ANODIN = "signal"


def _scripts(html: str) -> int:
    return len(re.findall(r"<script\b", html, flags=re.IGNORECASE))


#: Les formes sous lesquelles la chaine hostile arrive **neutralisee** : echappee
#: en HTML dans un tableau, ou, dans le JSON d'une figure, `<` et `/` codes
#: `<` et `/` -- constate sur la serialisation de Plotly, et c'est ce
#: qui empeche `</script>` de refermer le bloc qui porte la figure.
_FORMES_NEUTRES = (
    "&lt;/script&gt;",
    "\\u003c\\u002fscript\\u003e",
    # Depuis l'etape 4 : les textes d'une figure sont echappes **avant** la
    # serialisation (`neutraliser_textes`), puis Plotly code le `/` -- et
    # laisse `&` tel quel, constate sur la sortie.
    "&lt;\\u002fscript&gt;",
)


def _sans_evasion(html: str) -> None:
    # Le test n'a de valeur que si la chaine hostile atteint reellement le
    # document : sans cela, il passerait sur un rendu qui l'aurait perdue.
    assert "alert" in html, "la chaine hostile n'atteint pas le document"
    assert any(forme in html for forme in _FORMES_NEUTRES)
    assert '</script><script>alert("xss")' not in html
    assert "<!--<img" not in html
    assert "<img src=x onerror" not in html


def _figure_transformee(nom: str) -> str:
    import numpy as np

    from aiw.analysis.figures import transform_figure
    from aiw.analysis.report import Document
    from aiw.analysis.transforms import transform

    t = np.arange(256) * 0.01
    prep, resultat = transform(t, np.sin(2 * np.pi * 5 * t), "fourier", {})
    figure = transform_figure(
        prep,
        resultat,
        label=nom,
        signal_name=nom,
        abscissa_name=nom,
        signal_unit=nom,
        abscissa_unit=nom,
    )
    return Document(titre="t").figure(figure, plotly_js="cdn")


def test_une_figure_de_transformee_ne_laisse_rien_sortir_du_script() -> None:
    html = _figure_transformee(HOSTILE)
    _sans_evasion(html)
    assert _scripts(html) == _scripts(_figure_transformee(ANODIN))


def _rapport_automate(valeur: str) -> str:
    import numpy as np
    import pandas as pd

    from aiw.analysis.automaton_learn import OperationAutomate
    from aiw.analysis.report import Document, Rubriques, rapporter_automate

    rng = np.random.default_rng(11)
    x1 = rng.uniform(0.0, 10.0, 300)
    x2 = rng.uniform(0.0, 10.0, 300)
    y = np.where((x1 >= 5.0) & (x2 >= 3.0), valeur, "autre")
    schema = {
        "columns": [
            {"name": "x1", "type": "float", "is_constant": False, "missing_share": 0.0},
            {"name": "x2", "type": "float", "is_constant": False, "missing_share": 0.0},
            {"name": "y", "type": "category", "is_constant": False, "missing_share": 0.0},
        ]
    }
    resultat = OperationAutomate(
        target="y",
        options={"mode": "statique", "cv_folds": 3, "garantie": "holdout", "positive_class": valeur},
        reglages={"max_states": 12},
    ).executer(pd.DataFrame({"x1": x1, "x2": x2, "y": y}), schema).resultat
    document = Document(titre="automate")
    rapporter_automate(document, resultat, rubriques=Rubriques(), theme="auto", plotly_js="cdn")
    return document.rendre()


def test_une_valeur_de_cible_hostile_dans_le_rapport_d_automate() -> None:
    """Les etiquettes de l'automate reprennent la valeur brute de la cible :
    elles vont dans les tableaux (echappes) **et** dans les figures."""
    html = _rapport_automate(HOSTILE)
    _sans_evasion(html)
    assert _scripts(html) == _scripts(_rapport_automate("oui"))


def test_un_lien_venu_des_donnees_est_neutralise_avant_plotly() -> None:
    """Le cas que l'etape 3 laissait ouvert : une valeur `<a href=...>` ne
    doit pas devenir un lien dans le rapport."""
    import plotly.graph_objects as go

    from aiw.analysis.figures import neutraliser_textes

    lien = '<a href="https://exemple.invalid">cliquez</a>'
    figure = go.Figure(
        [go.Bar(x=[lien, "b"], y=[1, 2], name=lien, hovertemplate="%{x}<br>%{y}<extra></extra>")]
    )
    figure.update_layout(title=lien)
    neutre = neutraliser_textes(figure)
    assert neutre["layout"]["title"]["text"].startswith("&lt;a href=")
    assert neutre["data"][0]["name"].startswith("&lt;a href=")
    assert neutre["data"][0]["x"][0].startswith("&lt;a href=")
    # Les balises que le module ecrit lui-meme survivent.
    assert neutre["data"][0]["hovertemplate"] == "%{x}<br>%{y}<extra></extra>"


def test_le_gabarit_n_est_pas_parcouru() -> None:
    import plotly.graph_objects as go

    from aiw.analysis.figures import neutraliser_textes

    figure = go.Figure(layout={"template": "plotly_white", "title": "a & b"})
    neutre = neutraliser_textes(figure)
    assert neutre["layout"]["title"]["text"] == "a &amp; b"
    assert neutre["layout"]["template"] == figure.to_plotly_json()["layout"]["template"]


def test_toute_figure_du_module_passe_par_la_neutralisation() -> None:
    """Un seul chemin fait d'une figure du HTML : `Document.figure()`, qui
    neutralise. `write_figure()`, le fichier de figure autonome des anciens
    outils, est parti avec eux ; aucun autre `to_html` ne doit apparaitre."""
    import ast
    from pathlib import Path

    import aiw

    racine = Path(aiw.__file__).parent / "analysis"
    appels = []
    for fichier in racine.glob("*.py"):
        for noeud in ast.walk(ast.parse(fichier.read_text(encoding="utf-8"))):
            if isinstance(noeud, ast.Call) and getattr(noeud.func, "attr", "") == "to_html":
                premier = noeud.args[0] if noeud.args else None
                appels.append((fichier.name, ast.unparse(premier) if premier else ""))
    assert sorted(appels) == [("report.py", "neutraliser_textes(figure)")]


def test_le_document_echappe_titres_ancres_meta_et_tableaux() -> None:
    from aiw.analysis.report import Document, table

    document = Document(titre=HOSTILE, meta=[(HOSTILE, HOSTILE)])
    document.ajouter(HOSTILE, HOSTILE, table([HOSTILE], [[HOSTILE]]))
    html = document.rendre()
    _sans_evasion(html)
    assert _scripts(html) == 1  # le seul script du gabarit (tri des tableaux)
