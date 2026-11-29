"""Assemblage des documents HTML : gabarit unique, sans dependance de templating.

Trois regles portent ce fichier :

* **tout texte issu des donnees passe par `html.escape`.** Un nom de colonne
  contenant `<script>` vient du fichier de l'utilisateur, pas du module : il ne
  doit pas s'executer dans le navigateur de celui qui lit le rapport ;
* **plotly.js n'est integre qu'une fois.** La bibliotheque pese environ 3,5 Mo :
  l'inclure a chaque figure multiplierait la taille du document par leur nombre.
  C'est la seule optimisation qui compte vraiment, le reste du HTML est
  negligeable a cote ;
* **le document est autonome par defaut.** Aucune ressource externe, aucun
  appel reseau : un rapport qui ne s'ouvre qu'avec une connexion n'est pas un
  livrable.
"""

from __future__ import annotations

import html
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from ..errors import AnalysisError

#: Estimation de la taille d'un bloc de quatre figures, sans la bibliotheque.
#: Sert a refuser *avant* de generer un document qu'on ne pourrait pas ouvrir.
FIGURE_BLOCK_BYTES = 140_000

CSS = """
:root {
  --fond: #ffffff; --texte: #1a1a1a; --doux: #5a5f66; --trait: #d8dce1;
  --accent: #0072B2; --alerte: #D55E00; --surface: #f6f7f9;
}
:root:not([data-theme="light"]) { color-scheme: light dark; }
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --fond: #16181c; --texte: #e8eaed; --doux: #9aa0a6; --trait: #2f333a;
    --accent: #56B4E9; --alerte: #E69F00; --surface: #1e2126;
  }
}
:root[data-theme="dark"] {
  --fond: #16181c; --texte: #e8eaed; --doux: #9aa0a6; --trait: #2f333a;
  --accent: #56B4E9; --alerte: #E69F00; --surface: #1e2126;
}
* { box-sizing: border-box; }
body {
  margin: 0; background: var(--fond); color: var(--texte);
  font: 15px/1.6 system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
}
.enveloppe { max-width: 1180px; margin: 0 auto; padding: 2rem 1.25rem 4rem; }
header.barre { border-bottom: 2px solid var(--trait); padding-bottom: 1rem; margin-bottom: 1.5rem; }
header.barre h1 { margin: 0 0 .35rem; font-size: 1.6rem; }
.meta { color: var(--doux); font-size: .88rem; }
.meta span { margin-right: 1.2rem; white-space: nowrap; }
nav.sommaire {
  background: var(--surface); border: 1px solid var(--trait); border-radius: 8px;
  padding: .85rem 1.1rem; margin-bottom: 2rem;
}
nav.sommaire ol { margin: 0; padding-left: 1.2rem; }
nav.sommaire a { color: var(--accent); text-decoration: none; }
nav.sommaire a:hover { text-decoration: underline; }
section { margin-bottom: 2.5rem; scroll-margin-top: 1rem; }
section > h2 { font-size: 1.2rem; border-bottom: 1px solid var(--trait); padding-bottom: .3rem; }
details { border: 1px solid var(--trait); border-radius: 8px; padding: .6rem .9rem; margin: .6rem 0; }
details > summary { cursor: pointer; font-weight: 600; }
.defilant { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-size: .86rem; }
th, td { padding: .35rem .55rem; border-bottom: 1px solid var(--trait); text-align: right; }
th:first-child, td:first-child, td.texte, th.texte { text-align: left; }
th { position: sticky; top: 0; background: var(--surface); cursor: pointer; user-select: none; }
th::after { content: " \\2195"; color: var(--doux); font-size: .8em; }
th.sans-tri::after { content: ""; }
tr.ecarte td { color: var(--doux); }
.formule {
  background: var(--surface); border-left: 3px solid var(--accent);
  padding: .7rem .9rem; overflow-x: auto; font-family: ui-monospace, monospace;
  font-size: .9rem;
}
.reserve { border-left: 3px solid var(--alerte); padding: .5rem .9rem; margin: .5rem 0;
           background: var(--surface); }
.pagination { margin-top: .6rem; color: var(--doux); font-size: .85rem; }
.pagination button {
  background: var(--surface); color: var(--texte); border: 1px solid var(--trait);
  border-radius: 5px; padding: .2rem .6rem; cursor: pointer; margin-right: .4rem;
}
.grille { display: grid; grid-template-columns: repeat(auto-fit, minmax(420px, 1fr)); gap: .5rem; }
.grille > div { min-width: 0; }
footer { border-top: 1px solid var(--trait); padding-top: 1rem; color: var(--doux);
         font-size: .85rem; }
"""

#: Tri et pagination cote client. Volontairement court et sans bibliotheque :
#: un rapport autonome ne doit dependre de rien.
JS = """
document.querySelectorAll('table[data-triable] th:not(.sans-tri)').forEach((entete, colonne) => {
  entete.addEventListener('click', () => {
    const table = entete.closest('table');
    const corps = table.tBodies[0];
    const sens = entete.dataset.sens === 'asc' ? -1 : 1;
    table.querySelectorAll('th').forEach(t => delete t.dataset.sens);
    entete.dataset.sens = sens === 1 ? 'asc' : 'desc';
    const lignes = Array.from(corps.rows);
    lignes.sort((a, b) => {
      const va = a.cells[colonne].dataset.valeur ?? a.cells[colonne].textContent;
      const vb = b.cells[colonne].dataset.valeur ?? b.cells[colonne].textContent;
      const na = parseFloat(va), nb = parseFloat(vb);
      if (!isNaN(na) && !isNaN(nb)) return (na - nb) * sens;
      return String(va).localeCompare(String(vb)) * sens;
    });
    lignes.forEach(l => corps.appendChild(l));
    paginer(table);
  });
});
function paginer(table) {
  const taille = parseInt(table.dataset.pagination || '0', 10);
  if (!taille) return;
  const lignes = Array.from(table.tBodies[0].rows);
  const page = parseInt(table.dataset.page || '0', 10);
  lignes.forEach((l, i) => {
    l.style.display = (i >= page * taille && i < (page + 1) * taille) ? '' : 'none';
  });
  const zone = table.parentElement.querySelector('.pagination .etat');
  if (zone) zone.textContent = `page ${page + 1} / ${Math.ceil(lignes.length / taille)}`
    + ` — ${lignes.length} lignes`;
}
document.querySelectorAll('table[data-pagination]').forEach(table => {
  table.dataset.page = '0';
  const barre = table.parentElement.querySelector('.pagination');
  if (barre) {
    barre.querySelector('.precedent').addEventListener('click', () => {
      table.dataset.page = Math.max(0, parseInt(table.dataset.page, 10) - 1);
      paginer(table);
    });
    barre.querySelector('.suivant').addEventListener('click', () => {
      const max = Math.ceil(table.tBodies[0].rows.length
        / parseInt(table.dataset.pagination, 10)) - 1;
      table.dataset.page = Math.min(max, parseInt(table.dataset.page, 10) + 1);
      paginer(table);
    });
  }
  paginer(table);
});
"""


def e(valeur: Any) -> str:
    """Echappement, applique a **tout** ce qui vient des donnees."""
    return html.escape(str(valeur), quote=True)


def nombre(valeur: Any, chiffres: int = 4) -> str:
    """Nombre lisible, `—` quand il n'existe pas.

    Une case vide et un zero ne disent pas la meme chose : la premiere signifie
    « non calcule », le second « calcule, et nul ».
    """
    if valeur is None:
        return "—"
    try:
        flottant = float(valeur)
    except (TypeError, ValueError):
        return e(valeur)
    if flottant != flottant:  # NaN
        return "—"
    if flottant and (abs(flottant) >= 1e5 or abs(flottant) < 1e-4):
        return f"{flottant:.{chiffres}e}"
    return f"{flottant:.{chiffres}f}".rstrip("0").rstrip(".") or "0"


@dataclass
class Section:
    """Une section du document, ancree dans le sommaire."""

    ancre: str
    titre: str
    contenu: str
    replie: bool = False


@dataclass
class Document:
    """Un document en construction : ses sections, ses figures, son budget.

    **Un seul `Document` par rapport**, recu par chaque operation qui y ecrit
    (`rapporter()`), jamais instancie par elle : c'est ce qui garde plotly.js
    integre une seule fois, et un seul budget d'octets pour tout le document.
    """

    titre: str
    sous_titre: str = ""
    meta: list[tuple[str, str]] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)
    #: Plafond du document rendu, en octets. `None` : pas de plafond.
    plafond_octets: int | None = None
    #: Vrai tant que plotly.js n'a pas encore ete integre.
    _js_a_placer: bool = True
    #: Octets deja engages par les sections ajoutees -- mis a jour a chaque
    #: ajout, pour qu'une operation sache ce qui reste **avant** de produire
    #: une galerie de taille imprevisible.
    _octets: int = 0

    def ajouter(self, ancre: str, titre: str, contenu: str, *, replie: bool = False) -> None:
        self.sections.append(Section(ancre, titre, contenu, replie))
        self._octets += len(contenu.encode("utf-8"))

    @property
    def octets(self) -> int:
        return self._octets

    def octets_restants(self) -> float:
        if self.plafond_octets is None:
            return float("inf")
        return float(self.plafond_octets - self._octets)

    def reserver(self, estimation: int, quoi: str, *, hint: str | None = None) -> None:
        """Refuse **avant** de produire ce qui depasserait le budget restant."""
        restants = self.octets_restants()
        if estimation > restants:
            raise AnalysisError(
                f"{quoi} demanderait environ {estimation // (1024 * 1024)} Mo, au-dela "
                f"des {int(restants) // (1024 * 1024)} Mo qui restent dans le document.",
                hint=hint,
            )

    def figure(self, figure: Any, plotly_js: str = "inline") -> str:
        """Rend une figure, textes neutralises. La bibliotheque n'est integree
        qu'a la premiere."""
        import plotly.io as pio

        from .figures import neutraliser_textes

        if self._js_a_placer:
            inclusion: Any = "cdn" if plotly_js == "cdn" else True
            self._js_a_placer = False
        else:
            inclusion = False
        return pio.to_html(
            neutraliser_textes(figure),
            full_html=False,
            include_plotlyjs=inclusion,
            config={"displaylogo": False, "responsive": True},
        )

    def rendre_verifie(
        self,
        *,
        theme: str,
        warn_html_bytes: int,
        max_html_bytes: int | None = None,
        hint: str | None = None,
    ) -> tuple[str, list[str]]:
        """Rend le document et verifie sa taille : refus au-dela du plafond,
        avertissement au-dela du seuil. Refuser *avant* d'ecrire un document
        qu'on ne pourrait pas ouvrir.

        **La seule verification de taille du module** : tout rapport de plan
        passe par ici.
        """
        plafond = max_html_bytes if max_html_bytes is not None else self.plafond_octets
        rendu = self.rendre(theme=theme)
        taille = len(rendu.encode("utf-8"))
        if plafond is not None and taille > plafond:
            raise AnalysisError(
                f"Le document pese {taille // (1024 * 1024)} Mo, au-dela des "
                f"{plafond // (1024 * 1024)} Mo autorises.",
                hint=hint
                or "Passe `analysis.plotly_js` a 'cdn' pour un document leger -- au prix "
                "d'une lecture impossible hors ligne.",
            )
        avertissements: list[str] = []
        if taille > warn_html_bytes:
            avertissements.append(f"Document de {taille // (1024 * 1024)} Mo.")
        return rendu, avertissements

    def rendre(self, *, theme: str = "auto") -> str:
        sommaire = "\n".join(
            f'<li><a href="#{e(s.ancre)}">{e(s.titre)}</a></li>' for s in self.sections
        )
        corps = "\n".join(_rendre_section(s) for s in self.sections)
        meta = " ".join(f"<span>{e(cle)} : {e(valeur)}</span>" for cle, valeur in self.meta)
        attribut = ' data-theme="dark"' if theme == "sombre" else ""
        if theme == "clair":
            attribut = ' data-theme="light"'
        return (
            f"<!doctype html>\n<html lang=\"fr\"{attribut}>\n<head>\n"
            f'<meta charset="utf-8">\n'
            f'<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            f"<title>{e(self.titre)}</title>\n<style>{CSS}</style>\n</head>\n<body>\n"
            f'<div class="enveloppe">\n'
            f'<header class="barre"><h1>{e(self.titre)}</h1>'
            f'<div class="meta">{meta}</div></header>\n'
            f'<nav class="sommaire"><ol>{sommaire}</ol></nav>\n'
            f"{corps}\n"
            f"{_pied()}\n</div>\n<script>{JS}</script>\n</body>\n</html>\n"
        )


@dataclass(frozen=True)
class Rubriques:
    """Comment une operation nomme ses sections dans le document qu'elle partage.

    C'est ce qui permet une **seule** fonction de rendu par domaine : chaque
    etape d'un plan la rappelle avec son propre prefixe d'ancre et d'intitule
    (`pour_etape`), et deux etapes de meme domaine ne se marchent pas dessus.
    Sans prefixe, les sections sont numerotees (« 1. Criblage ») -- la forme
    qu'emploient les tests pour lire une section seule.
    """

    prefixe: str = ""
    etiquette: str = ""
    numeroter: bool = True

    @classmethod
    def pour_etape(cls, nom: str) -> Rubriques:
        return cls(prefixe=f"etape-{nom}-", etiquette=f"{nom} — ", numeroter=False)

    def ancre(self, cle: str) -> str:
        return f"{self.prefixe}{cle}"

    def titre(self, numero: int, texte: str) -> str:
        return f"{numero}. {texte}" if self.numeroter else f"{self.etiquette}{texte}"



def _rendre_section(section: Section) -> str:
    if section.replie:
        return (
            f'<section id="{e(section.ancre)}"><details><summary>{e(section.titre)}'
            f"</summary>{section.contenu}</details></section>"
        )
    return (
        f'<section id="{e(section.ancre)}"><h2>{e(section.titre)}</h2>'
        f"{section.contenu}</section>"
    )


def _pied() -> str:
    horodatage = datetime.now(timezone.utc).isoformat(timespec="seconds")
    return (
        f"<footer><strong>Reproduire</strong> — document produit le {e(horodatage)} par le "
        "module d'analyse de la passerelle aiw. Les reglages employes figurent dans "
        "l'en-tete ; a graine et reglages identiques, la meme source redonne le meme "
        "resultat.</footer>"
    )


def rapporter_regression(
    document: Document,
    resultat: dict[str, Any],
    *,
    rubriques: Rubriques,
    theme: str,
    plotly_js: str,
    max_plotted_models: int = 20,
) -> list[str]:
    """Les sept sections d'une regression, dans le document **recu**.

    **Le seul rendu d'un resultat de regression** (to_do §3.6) : il n'existe
    plus ni rapport solo ni rapport composite -- le plan est la seule voie
    vers un document, et les rubriques disent sous quel nom d'etape la
    section s'inscrit. Deux rendus du meme `ModelFit` -- l'un avec la galerie
    des modeles suivants, l'autre sans -- ne peuvent plus diverger.

    Le tableau du classement porte **tous** les modeles evalues, y compris les
    ecartes avec leur motif. C'est ce qui permet de verifier que le modele
    retenu n'a pas ete choisi parmi trois candidats, et de voir ce que le
    filtre a coute.
    """
    from .regression import explain, reserves

    avertissements: list[str] = []
    retenu = resultat["best"]
    variables = resultat["variables"]
    recherche = resultat["search"]
    design, y = resultat["design"], resultat["y"]
    r = rubriques

    document.ajouter(
        r.ancre("regle"),
        r.titre(1, "Comment le nombre de termes a ete borne"),
        f"<p>{e(resultat['k_max_rule'])}</p>"
        f"<p>{e(recherche['subsets_possible'])} sous-ensembles etaient possibles ; "
        + (
            "la recherche a ete exhaustive."
            if recherche["exhaustive"]
            else f"une recherche par faisceau de largeur {e(recherche['beam_width'])} en a "
            f"examine {e(recherche['models_evaluated'])}, "
            "<strong>l'optimum global n'est pas garanti</strong>."
        )
        + "</p>",
    )

    document.ajouter(
        r.ancre("criblage"),
        r.titre(2, "Criblage univarie"),
        _table_criblage(resultat),
    )

    classement, note = _table_classement(
        resultat, document.plafond_octets or _PLAFOND_PAR_DEFAUT
    )
    if note:
        avertissements.append(note)
    document.ajouter(r.ancre("classement"), r.titre(3, "Tous les modeles evalues"), classement)

    if retenu is None:
        document.ajouter(
            r.ancre("retenu"),
            r.titre(4, "Modele retenu"),
            "<p>Aucun modele ne survit au rejet des termes negligeables. Dans chaque "
            "combinaison essayee, au moins un terme est indistinguable de zero, sans "
            "effet utile, ou redondant avec les autres. C'est un resultat : ces "
            "variables n'expliquent pas la cible d'une facon qui se defende.</p>",
        )
    else:
        document.ajouter(
            r.ancre("retenu"),
            r.titre(4, "Modele retenu"),
            _bloc_modele(document, resultat, retenu, design, y, variables, theme, plotly_js),
        )

    _section_autres(
        document, resultat, design, y, variables, theme, plotly_js,
        max_plotted_models, avertissements, r,
    )

    document.ajouter(
        r.ancre("explication"),
        r.titre(6, "Explication"),
        "".join(f"<p>{e(phrase)}</p>" for phrase in explain(resultat, variables)),
    )

    reserves_html = ""
    if retenu is not None:
        reserves_html = "".join(
            f'<div class="reserve">{e(texte)}</div>' for texte in reserves(retenu, resultat)
        )
    reserves_html += "".join(
        f'<div class="reserve">{e(texte)}</div>' for texte in resultat["warnings"]
    )
    reserves_html += _domaine_validite(design)
    document.ajouter(r.ancre("reserves"), r.titre(7, "Reserves"), reserves_html)
    return avertissements


#: Plafond retenu quand le document n'en declare pas : celui de la configuration.
_PLAFOND_PAR_DEFAUT = 40 * 1024 * 1024


def _classification(comparaison: dict[str, Any]) -> bool:
    return comparaison.get("metrique") == "taux_erreur"


def _libelle_metrique(comparaison: dict[str, Any]) -> str:
    """Nom de la metrique, toujours accole au chiffre.

    « 0,08 » ne dit pas s'il s'agit d'une RMSE ou d'un taux d'erreur, et les
    deux ne se comparent pas. Le nom voyage donc avec le nombre, partout -- et
    il se lit dans `pipeline.LIBELLES_METRIQUE`, seule source de verite, plutot
    que d'etre redefini ici (§3.5).
    """
    from .pipeline import LIBELLES_METRIQUE

    return LIBELLES_METRIQUE[comparaison.get("metrique") or "rmse"]


def _synthese(comparaison: dict[str, Any]) -> str:
    """La branche retenue, ce qu'elle vaut, et les reserves les plus fortes --
    ce qu'un lecteur qui s'arrete la doit avoir lu."""
    retenue = comparaison["retenue"]
    reference = comparaison["reference_libelle"]
    if retenue is None:
        return (
            "<p><strong>Aucune branche n'apporte quelque chose.</strong> Aucune ne bat "
            f"{e(reference)}. C'est un resultat : ces variables n'expliquent pas "
            "cette cible d'une facon qui se defende.</p>"
            f"<p>{e(comparaison['motif'])}</p>"
        )

    entete = (
        _entete_classification(comparaison, retenue, reference)
        if _classification(comparaison)
        else _entete_regression(comparaison, retenue)
    )
    # Les trois reserves les plus fortes, pas la liste complete : une synthese
    # qui enumere dix reserves ne se lit plus.
    reserves = list(comparaison["warnings"])[:3]
    return entete + "".join(f'<div class="reserve">{e(r)}</div>' for r in reserves)


def _entete_classification(comparaison: dict[str, Any], retenue: Any, reference: str) -> str:
    """Le chiffre de la branche retenue, toujours a cote de celui de la reference.

    Un taux d'erreur seul ne dit rien : 5 % est excellent sur une cible
    equilibree et nul sur une cible ou 95 % des lignes sont negatives.
    """
    return (
        f"<p>Branche retenue : <strong>{e(retenue.nom)}</strong>. Taux d'erreur de "
        f"validation croisee {nombre(retenue.erreur_cv, 5)} "
        f"(± {nombre(retenue.erreur_cv_sd, 5)}), exactitude "
        f"{nombre(retenue.exactitude_cv, 4)}, {e(retenue.n_parametres)} "
        f"parametre(s) equivalents. Classe positive : "
        f"« {e(comparaison['positive_class'])} ».</p>"
        f"<p>{e(reference.capitalize())} se trompe "
        f"{nombre(comparaison['reference_erreur'], 5)} du temps ; la branche "
        f"retenue {nombre(retenue.erreur_cv, 5)}.</p>"
    )


def _entete_regression(comparaison: dict[str, Any], retenue: Any) -> str:
    gain = (
        comparaison["reference_erreur"] / retenue.erreur_cv if retenue.erreur_cv else None
    )
    return (
        f"<p>Branche retenue : <strong>{e(retenue.nom)}</strong>. "
        f"RMSE de validation croisee {nombre(retenue.erreur_cv, 5)} "
        f"(± {nombre(retenue.erreur_cv_sd, 5)}), R2 {nombre(retenue.r2_cv, 4)}, "
        f"{e(retenue.n_parametres)} parametre(s).</p>"
    ) + (
        f"<p>Le modele divise l'erreur par {gain:.2f} par rapport a la simple "
        "moyenne de la cible.</p>"
        if gain
        else ""
    )


def _table_decision(comparaison: dict[str, Any]) -> str:
    classification = _classification(comparaison)
    metrique = _libelle_metrique(comparaison)
    ordonnees = sorted(comparaison["branches"], key=lambda b: b.rang_simplicite)
    if classification:
        entetes = [
            "branche", "applicable", "parametres", "taux d'erreur cv", "ecart-type",
            "exactitude cv", "statut", "raison",
        ]
        lignes = [
            [
                b.nom,
                "oui" if b.applicable else "non",
                b.n_parametres if b.n_parametres is not None else "—",
                nombre(b.erreur_cv, 5),
                nombre(b.erreur_cv_sd, 5),
                nombre(b.exactitude_cv, 4),
                b.statut,
                b.raison or "—",
            ]
            for b in ordonnees
        ]
        textuelles = {0, 1, 6, 7}
    else:
        entetes = [
            "branche", "applicable", "parametres", "RMSE cv", "ecart-type",
            "MAE cv", "R2 cv", "AICc groupe", "statut", "raison",
        ]
        lignes = [
            [
                b.nom,
                "oui" if b.applicable else "non",
                b.n_parametres if b.n_parametres is not None else "—",
                nombre(b.erreur_cv, 5),
                nombre(b.erreur_cv_sd, 5),
                nombre(b.mae_cv, 5),
                nombre(b.r2_cv, 4),
                nombre(b.aicc, 1),
                b.statut,
                b.raison or "—",
            ]
            for b in ordonnees
        ]
        textuelles = {0, 1, 8, 9}

    classes = ["" if b.statut == "retenue" else "ecarte" for b in ordonnees]
    reference = (
        f"<p>Reference : {e(comparaison['reference_libelle'])}, {e(metrique)} "
        f"{nombre(comparaison['reference_erreur'], 5)}. Une branche qui ne la bat pas "
        "est declaree sans valeur.</p>"
        f"<p>{e(comparaison['regle_cible'])}</p>"
        + (
            "<p>Toutes les branches sont jugees sur la meme metrique. Les branches de "
            "regression y sont seuillees, seuil choisi dans le pli d'apprentissage ; "
            "l'automate, lui, rend directement une etiquette. L'AICc n'apparait pas : "
            "celui de §6 est gaussien et n'a pas de sens sur des etiquettes.</p>"
            if classification
            else ""
        )
    )
    return reference + table(
        entetes, lignes, triable=False, classes=classes, textuelles=textuelles
    )


def _donnees_comparees(comparaison: dict[str, Any]) -> str:
    """Sur quoi la comparaison a porte : variables, lignes, lignes retirees."""
    return (
        f"<p>Variables explicatives : {e(', '.join(comparaison['inputs']))}.</p>"
        f"<p>{e(comparaison['n'])} lignes exploitables"
        + (
            f", dont {e(comparaison['lignes_retirees'])} retirees de la comparaison "
            "faute d'etre predites par toutes les branches."
            if comparaison["lignes_retirees"]
            else "."
        )
        + "</p>"
    )


def _reproduire(comparaison: dict[str, Any]) -> str:
    """De quoi refaire la comparaison : les plis communs et les reglages.

    L'empreinte des sources et le plan lui-meme sont dans le texte montre a la
    validation ; ici, ce qui est propre a cette etape.
    """
    reglages = table(
        ["reglage", "valeur"],
        [[cle, str(valeur)] for cle, valeur in sorted(comparaison["settings"].items())],
        triable=False,
        textuelles={0, 1},
    )
    return (
        f"<p>Empreinte des decoupes de validation croisee : "
        f"<code>{e(comparaison['folds_fingerprint'])}</code> — les memes plis ont servi "
        "a toutes les branches.</p>" + reglages
    )


def _resume_branche(comparaison: dict[str, Any], branche: Any) -> tuple[str, bool]:
    """Le paragraphe d'une branche : son chiffre et son detail, ou sa raison."""
    if not branche.applicable:
        return f"<p><strong>Non applicable.</strong> {e(branche.raison)}</p>", True
    return (
        f"<p>Branche evaluee. {e(_libelle_metrique(comparaison))} cv "
        f"{nombre(branche.erreur_cv, 5)}, {e(branche.n_parametres)} parametre(s), "
        f"statut {e(branche.statut)}.</p>"
        + _detail_automate(branche)
        + _table_branche_classes(comparaison, branche),
        False,
    )


def rapporter_comparaison(
    document: Document, comparaison: dict[str, Any], *, ancre: str, titre: str
) -> None:
    """La section d'une etape `comparaison/comparer` dans un rapport de plan.

    Synthese, tableau de decision, une ligne par branche, justification --
    les donnees comparees et de quoi reproduire, reunies en une section
    ancree sur le nom de l'etape. Aucun modele detaille separement n'est
    recalcule : la synthese cite ce que la comparaison a note, rien d'autre.
    """
    blocs = [
        _synthese(comparaison),
        "<h3>Tableau de decision</h3>",
        _table_decision(comparaison),
        "<h3>Donnees</h3>",
        _donnees_comparees(comparaison),
        "<h3>Branches</h3>",
    ]
    for branche in sorted(comparaison["branches"], key=lambda b: b.rang_simplicite):
        contenu, _ = _resume_branche(comparaison, branche)
        blocs.append(f"<h4>{e(branche.nom)}</h4>{contenu}")
    blocs.append("<h3>Pourquoi ce choix</h3>")
    blocs.extend(
        f"<p>{e(phrase)}</p>"
        for phrase in [comparaison["motif"], *_pourquoi(comparaison)]
        if phrase
    )
    blocs.extend(["<h3>Reproduire</h3>", _reproduire(comparaison)])
    document.ajouter(ancre, titre, "".join(blocs))


def _detail_automate(branche: Any) -> str:
    """Ce que la branche automate coute, et en quelle monnaie.

    Sans la conversion `L_model / (0,5 log2 N)`, la colonne « parametres » du
    tableau de decision melangerait des bits et des parametres. Le rapport
    montre donc les deux nombres et la regle qui les relie.
    """
    if branche.nom != "automate" or not branche.detail:
        return ""
    detail = branche.detail
    occam = detail.get("occam") or {}
    lignes = [
        ["etats retenus", detail.get("n_states", "—")],
        ["plafond m_max", detail.get("m_max", "—")],
        ["motif de selection", detail.get("selection") or "—"],
        ["L_model (bits)", detail.get("L_model", "—")],
        ["parametres equivalents", detail.get("parametres_equivalents", "—")],
        ["regle", detail.get("regle_parametres", "—")],
        ["etats par pli", detail.get("etats_par_pli", [])],
        ["empreinte du modele", detail.get("model_hash") or "—"],
    ]
    if occam:
        lignes.extend(
            [
                ["budget d'Occam (bits)", occam.get("budget_bits", "—")],
                ["cout des seuils (bits)", occam.get("surcout_bits", "—")],
                ["m_occam", occam.get("m_occam", "—")],
            ]
        )
    return (
        "<p>La chaine entiere -- seuils compris -- est refaite dans chaque pli. Un "
        "seuil calcule une fois sur toutes les donnees donnerait un taux d'erreur "
        "optimiste et faux.</p>"
        + table(["propriete", "valeur"], lignes, triable=False, textuelles={0, 1})
    )


def rapporter_transformee(
    document: Document,
    prep: Any,
    resultat: dict[str, Any],
    *,
    rubriques: Rubriques,
    signal: dict[str, Any],
    abscisse: dict[str, Any],
    options: dict[str, Any],
    explication: list[str],
    theme: str,
    plotly_js: str,
) -> None:
    """La section d'une transformee : la figure deja fabriquee par
    `transform_figure()`, le resume chiffre, ce que le pretraitement a fait,
    et les reserves -- dont, pour Prony, le marquage experimental et l'erreur
    de reconstruction, jamais l'un sans l'autre."""
    from .figures import transform_figure

    figure = transform_figure(
        prep,
        resultat,
        label="",
        signal_name=signal["name"],
        abscissa_name=abscisse["name"],
        signal_unit=signal.get("unit") or "",
        abscissa_unit=abscisse.get("unit") or "",
        options=options,
        theme=theme,
    )
    resume = [
        [cle, valeur]
        for cle, valeur in resultat["summary"].items()
        if valeur is None or isinstance(valeur, str | int | float | bool)
    ]
    r = rubriques
    document.ajouter(
        r.ancre("transformee"),
        r.titre(1, f"Transformee de {resultat.get('kind', '')} — {signal['name']}"),
        "".join(f"<p>{e(phrase)}</p>" for phrase in explication)
        + document.figure(figure, plotly_js)
        + table(["grandeur", "valeur"], resume, triable=False, textuelles={0})
        + "".join(
            f'<div class="reserve">{e(a)}</div>' for a in resultat.get("warnings") or []
        ),
    )


def rapporter_transfert(
    document: Document,
    resultat: dict[str, Any],
    *,
    rubriques: Rubriques,
    entree: str,
    sortie: str,
    options: dict[str, Any],
    explication: list[str],
    theme: str,
    plotly_js: str,
) -> None:
    """La section d'une fonction de transfert : la figure de `transfer_figure()`,
    qui grise les bandes incoherentes au lieu de les supprimer, le resume et
    l'estimateur avec son motif."""
    from .figures import transfer_figure

    figure = transfer_figure(
        resultat,
        label="",
        input_name=entree,
        output_name=sortie,
        theme=theme,
        options=options,
    )
    resume = [
        [cle, valeur]
        for cle, valeur in resultat["summary"].items()
        if valeur is None or isinstance(valeur, str | int | float | bool)
    ]
    r = rubriques
    document.ajouter(
        r.ancre("transfert"),
        r.titre(1, f"Fonction de transfert — {entree} -> {sortie}"),
        "".join(f"<p>{e(phrase)}</p>" for phrase in explication)
        + document.figure(figure, plotly_js)
        + table(["grandeur", "valeur"], resume, triable=False, textuelles={0})
        + "".join(
            f'<div class="reserve">{e(a)}</div>' for a in resultat.get("warnings") or []
        ),
    )


def _table_branche_classes(comparaison: dict[str, Any], branche: Any = None) -> str:
    """Le detail de la branche « clusters », avec ce qu'elle n'est pas (§3.3) :
    une partition a k heuristique, sans les garanties de `clustering/cluster`."""
    from .pipeline import NOTE_CLUSTERS

    if branche is None:
        branche = next((b for b in comparaison["branches"] if b.nom == "clusters"), None)
    if branche is None or branche.nom != "clusters" or not branche.detail:
        return ""
    return (
        f'<div class="reserve">{e(NOTE_CLUSTERS)}</div>'
        f"<p>{e(branche.detail.get('regle_k_max_classe', ''))}</p>"
        f"<p>Classes par pli : {e(branche.detail.get('classes_par_pli', []))}. "
        "Le cout de la branche comprend la partition elle-meme : sans ce terme, une "
        "branche par classes gagne toujours, faute de payer ses degres de liberte.</p>"
    )


def _pourquoi(comparaison: dict[str, Any]) -> list[str]:
    phrases: list[str] = []
    for branche in sorted(comparaison["branches"], key=lambda b: b.rang_simplicite):
        if not branche.applicable:
            phrases.append(f"Branche « {branche.nom} » non applicable : {branche.raison}")
    retenue = comparaison["retenue"]
    if retenue is not None and retenue.erreur_cv:
        if _classification(comparaison):
            phrases.append(
                f"La branche retenue se trompe {retenue.erreur_cv:.6g} du temps, contre "
                f"{comparaison['reference_erreur']:.6g} pour "
                f"{comparaison['reference_libelle']}."
            )
        else:
            phrases.append(
                f"La branche retenue divise l'erreur par "
                f"{comparaison['reference_erreur'] / retenue.erreur_cv:.2f} par rapport "
                f"a la moyenne de la cible (ecart-type {comparaison['target_std']:.6g})."
            )
    phrases.append(
        "Limites communes : le modele n'est ajuste que sur l'etendue observee de chaque "
        "variable, l'extrapoler au-dela n'est couvert par aucune de ces statistiques ; "
        f"la comparaison porte sur {comparaison['n']} lignes ; et la reaffectation des "
        "classes conditionne l'usage de la branche qui en emploie."
    )
    return phrases


def rapporter_automate(
    document: Document,
    resultat: dict[str, Any],
    *,
    rubriques: Rubriques,
    theme: str,
    plotly_js: str,
) -> None:
    """Les huit sections de l'automate, dans le document **recu** -- le seul
    rendu d'un automate.

    L'encadrement figure **en tete** : « tout ce que A- accepte est positif,
    tout ce que A+ rejette est negatif, z % restent indetermines » est un
    resultat plus honnete qu'un taux de bonne classification, et il ne demande
    aucune hypothese supplementaire. Les trois regimes s'y exportent chacun
    avec sa forme canonique.
    """
    from .automaton_figures import automaton_figures

    occam = resultat["occam"]
    r = rubriques
    document.ajouter(r.ancre("synthese"), r.titre(1, "Synthese"), _synthese_automate(resultat))
    figures = automaton_figures(resultat, theme)

    document.ajouter(
        r.ancre("seuils"),
        r.titre(2, "Seuils et alphabet"),
        (document.figure(figures["seuils"], plotly_js) if "seuils" in figures else "")
        + _table_seuils(resultat)
        + _table_alphabet(resultat),
    )
    document.ajouter(
        r.ancre("trace"),
        r.titre(3, "Nombre d'etats"),
        f"<p>{e(resultat['retenu']['selection'])}</p>"
        + _table_occam(occam)
        + document.figure(figures["trace"], plotly_js),
    )
    document.ajouter(
        r.ancre("automate"),
        r.titre(4, "L'automate retenu"),
        document.figure(figures["diagramme"], plotly_js)
        + _table_transitions(resultat)
        + document.figure(figures["occupation"], plotly_js)
        + "<details><summary>Forme canonique (la reference)</summary>"
        + f'<div class="formule">{e(resultat["retenu"]["canonical"])}</div></details>'
        + "<details><summary>Graphviz</summary>"
        + f'<div class="formule">{e(resultat["retenu"]["dot"])}</div></details>',
    )
    document.ajouter(
        r.ancre("regimes"), r.titre(5, "Les trois regimes"), _section_regimes(resultat)
    )
    document.ajouter(
        r.ancre("garanties"), r.titre(6, "Garanties"), _section_garanties(resultat, occam)
    )
    document.ajouter(
        r.ancre("references"),
        r.titre(7, "Comparaison aux references"),
        document.figure(figures["references"], plotly_js),
    )
    document.ajouter(
        r.ancre("reserves"),
        r.titre(8, "Reserves"),
        "".join(f'<div class="reserve">{e(a)}</div>' for a in resultat["warnings"])
        or "<p>Aucune reserve declenchee.</p>",
    )


def _synthese_automate(resultat: dict[str, Any]) -> str:
    cadre = resultat.get("encadrement")
    morceaux = [
        f"<p>Automate a {e(resultat['retenu']['n_states'])} etats (puits compris), "
        f"empreinte <code>{e(resultat['retenu']['model_hash'])}</code>.</p>"
    ]
    if cadre:
        morceaux.append(
            "<p><strong>Encadrement.</strong> Tout ce que A- accepte est positif ; "
            "tout ce que A+ rejette est negatif ; "
            f"{100 * cadre['part_indecision']:.1f} % des observations restent "
            "indeterminees.</p>"
        )
        if cadre.get("identiques"):
            morceaux.append(
                "<p>A- et A+ coincident : la fonction est identifiee sans ambiguite "
                "sur les donnees observees. C'est le meilleur resultat possible.</p>"
            )
    certificat = resultat.get("certificat", {})
    if certificat.get("disponible"):
        morceaux.append(
            f"<p>Certificat par echantillon reserve : ±"
            f"{100 * certificat['demi_largeur']:.1f} % sur "
            f"{e(certificat['n_holdout'])} unites jamais utilisees pour un choix.</p>"
        )
    for avertissement in resultat["warnings"][:3]:
        morceaux.append(f'<div class="reserve">{e(avertissement)}</div>')
    return "".join(morceaux)


def _table_seuils(resultat: dict[str, Any]) -> str:
    lignes = []
    for variable, coupures in sorted(resultat["cuts"].items(), key=lambda kv: str(kv[0])):
        for coupe in coupures:
            lignes.append(
                [
                    resultat["inputs"][int(variable)]
                    if int(variable) < len(resultat["inputs"])
                    else str(variable),
                    nombre(coupe["threshold"], 6),
                    nombre(coupe["gain"], 5),
                    coupe["depth"],
                ]
            )
    return table(
        ["variable", "seuil", "gain d'information", "profondeur"], lignes, triable=False
    )


def _table_alphabet(resultat: dict[str, Any]) -> str:
    alphabet = resultat["alphabet"]
    candidates = resultat.get("alphabet_candidates") or []
    bloc = table(
        ["symbole", "signification"],
        [[i, s] for i, s in enumerate(alphabet.get("symbols", []))],
        triable=False,
        textuelles={1},
    )
    if candidates:
        bloc += (
            "<details><summary>Combinaisons candidates</summary>"
            + table(
                ["variables", "taille", "information mutuelle", "retenue", "raison"],
                [
                    [
                        ", ".join(c["variables"]),
                        c["size"],
                        nombre(c["mutual_information"], 5),
                        "oui" if c["retenue"] else "non",
                        c["raison"] or "—",
                    ]
                    for c in candidates
                ],
                triable=False,
                textuelles={0, 3, 4},
            )
            + "</details>"
        )
    return bloc


def _table_occam(occam: dict[str, Any]) -> str:
    lignes = [
        ["N (unites etiquetees)", occam["N"]],
        ["epsilon (ecart tolere)", occam["epsilon"]],
        ["delta (risque)", occam["delta"]],
        ["budget d'Occam (bits)", nombre(occam["budget_bits"], 1)],
        ["cout des seuils L_Sigma (bits)", occam["surcout_bits"]],
        ["m autorise par Occam", occam["m_occam"]],
        ["m autorise par l'evidence", occam["m_evidence"]],
        ["m autorise par la lisibilite", occam["m_lisibilite"]],
        ["m retenu comme plafond", occam["m_max"]],
    ]
    note = ""
    if occam["aucun_etat_justifiable"]:
        note = (
            "<p><strong>Aucun automate a etats n'est justifiable.</strong> Le budget "
            "de bits est epuise par la seule description des seuils. Seule une regle "
            "a seuil sans memoire se defend sur ces donnees. C'est un resultat, pas "
            "une panne.</p>"
        )
    return note + table(["grandeur", "valeur"], lignes, triable=False, textuelles={0})


def _table_transitions(resultat: dict[str, Any]) -> str:
    automate = resultat.get("automaton")
    if automate is None:
        return ""
    encoding = resultat.get("encoding")
    entetes = ["etat", "sortie", "visites"] + [
        encoding.describe(a)[:24] if encoding else f"symbole {a}"
        for a in range(automate.alphabet_size)
    ]
    lignes = []
    for q in range(automate.n_states):
        sortie = automate.labels[automate.outputs[q]] if automate.labels else automate.outputs[q]
        marque = " (puits)" if q == automate.sink else ""
        lignes.append(
            [f"{q}{marque}", sortie, automate.visits[q] if automate.visits else "—"]
            + [automate.delta[q][a] for a in range(automate.alphabet_size)]
        )
    return table(entetes, lignes, triable=False, textuelles={0, 1})


def _section_regimes(resultat: dict[str, Any]) -> str:
    lignes = []
    for nom, detail in sorted(resultat["regimes"].items()):
        matrice = detail["confusion"]
        lignes.append(
            [
                nom,
                detail["n_states"],
                matrice["vrais_positifs"],
                matrice["faux_positifs"],
                matrice["vrais_negatifs"],
                matrice["faux_negatifs"],
                nombre(matrice["precision"], 4),
                nombre(matrice["rappel"], 4),
                "oui" if detail["faisable"] else "non",
                detail.get("raison", "—"),
            ]
        )
    bloc = table(
        [
            "regime", "etats", "VP", "FP", "VN", "FN", "precision", "rappel",
            "faisable", "raison",
        ],
        lignes,
        triable=False,
        textuelles={0, 8, 9},
    )
    cadre = resultat.get("encadrement")
    if cadre:
        bloc += table(
            ["certainement positif", "indetermine", "certainement negatif"],
            [
                [
                    cadre["certainement_positif"],
                    cadre["indetermine"],
                    cadre["certainement_negatif"],
                ]
            ],
            triable=False,
            textuelles=set(),
        )
    # Les trois automates s'exportent : chacun avec sa forme canonique, qui est
    # la reference du modele (§3.4). R4 dit, par regime, ce qu'elle a trouve.
    for nom, detail in sorted(resultat["regimes"].items()):
        if "canonical" not in detail:
            continue
        support = detail.get("support") or []
        bloc += (
            f"<details><summary>Regime {e(nom)} — forme canonique"
            f" ({len(support)} etat(s) non soutenu(s))</summary>"
            f'<div class="formule">{e(detail["canonical"])}</div></details>'
        )
    support = resultat.get("support")
    if support:
        bloc += f'<div class="reserve">{e(support["R6"])}</div>'
    return bloc


def _section_garanties(resultat: dict[str, Any], occam: dict[str, Any]) -> str:
    certificat = resultat.get("certificat", {})
    morceaux = [
        "<p>Deux monnaies, et le module accepte les deux : <strong>soit on paie en "
        "longueur de description</strong> — la borne d'Occam ci-dessus — "
        "<strong>soit on paie en donnees mises de cote</strong>.</p>",
        f"<p>Garantie demandee : <code>{e(occam['garantie'])}</code>.</p>",
    ]
    if not certificat.get("disponible"):
        morceaux.append(
            f"<p>Aucun certificat par reservation : {e(certificat.get('raison', ''))}.</p>"
        )
        return "".join(morceaux)

    morceaux.append(f"<p>{e(certificat['note'])}</p>")
    morceaux.append(
        table(
            ["regime", "erreur sur la reserve", "borne superieure"],
            [
                [nom, nombre(m["erreur_holdout"], 4), nombre(m["borne_superieure"], 4)]
                for nom, m in sorted(certificat["mesures"].items())
            ],
            triable=False,
        )
    )
    morceaux.append(
        f"<p>Demi-largeur ±{100 * certificat['demi_largeur']:.1f} % sur "
        f"{e(certificat['n_holdout'])} unites, union sur "
        f"{e(certificat['n_modeles'])} modeles. Elle ne depend pas de la taille du "
        "modele : c'est ce qui la rend utile en pratique.</p>"
    )
    return "".join(morceaux)


def rapporter_partition(
    document: Document,
    resultat: dict[str, Any],
    *,
    rubriques: Rubriques,
    theme: str,
    plotly_js: str,
) -> None:
    """Les sections d'une partition, dans le document **recu** -- le seul
    rendu d'une partition.

    Quand aucune partition ne survit, les sections existent quand meme et
    disent pourquoi. « Aucune structure detectee » est un resultat, et il
    merite ses chiffres autant qu'une partition retenue.
    """
    from .clustering import explain
    from .figures import clustering_figures

    retenu = resultat["best"]
    prep = resultat["preparation"]
    r = rubriques

    document.ajouter(
        r.ancre("preparation"),
        r.titre(1, "Preparation"),
        f"<p>Colonnes retenues : {e(', '.join(prep['columns']))}.</p>"
        + "".join(f"<p>{e(note)}</p>" for note in prep["notes"])
        + (
            "<details><summary>Colonnes ecartees</summary>"
            + table(
                ["colonne", "motif"],
                [[d["column"], d["reason"]] for d in resultat["dqc"]["ecartees"]],
                triable=False,
                textuelles={0, 1},
            )
            + "</details>"
            if resultat["dqc"]["ecartees"]
            else ""
        )
        + f"<p>{e(resultat['k_max_rule'])}</p>",
    )

    figures = clustering_figures(resultat, theme)
    document.ajouter(
        r.ancre("candidats"),
        r.titre(2, "Candidats evalues"),
        document.figure(figures["choix_k"], plotly_js) + _table_candidats(resultat),
    )

    if retenu is None:
        document.ajouter(
            r.ancre("conclusion"),
            r.titre(3, "Conclusion"),
            "<p><strong>Aucune structure de groupes detectee.</strong> Tout jeu de "
            "donnees accepte une partition en k classes ; celles essayees ici ne font "
            "pas mieux qu'un jeu ou chaque colonne a ete permutee independamment. "
            "Il n'y a pas de groupes a decrire.</p>",
        )
    else:
        document.ajouter(
            r.ancre("choix"),
            r.titre(3, "Partition retenue"),
            f"<p>{e(resultat['selection_reason'])}</p>"
            + _table_classes(resultat)
            + '<div class="grille">'
            + f"<div>{document.figure(figures['projection'], plotly_js)}</div>"
            + f"<div>{document.figure(figures['silhouette'], plotly_js)}</div>"
            + "</div>"
            + document.figure(figures["centres"], plotly_js),
        )

    if "stabilite" in figures:
        document.ajouter(
            r.ancre("stabilite"),
            r.titre(4, "Stabilite"),
            document.figure(figures["stabilite"], plotly_js),
        )

    document.ajouter(
        r.ancre("explication"),
        r.titre(5, "Explication"),
        "".join(f"<p>{e(phrase)}</p>" for phrase in explain(resultat)),
    )
    document.ajouter(
        r.ancre("reserves"),
        r.titre(6, "Reserves"),
        "".join(f'<div class="reserve">{e(a)}</div>' for a in resultat["warnings"])
        or "<p>Aucune reserve declenchee.</p>",
    )


def _table_candidats(resultat: dict[str, Any]) -> str:
    candidats = sorted(resultat["candidates"], key=lambda c: -c.silhouette)
    lignes = [
        [
            c.algorithm,
            c.k,
            ", ".join(f"{k}={v}" for k, v in c.params.items()) or "—",
            nombre(c.silhouette, 4),
            nombre(c.null_threshold, 4),
            "—" if c.p_permutation is None else f"{nombre(c.p_permutation, 4)} ({c.n_permutations})",
            nombre(c.ari_mean, 3),
            c.min_size,
            nombre(c.calinski, 1),
            nombre(c.davies, 3),
            c.status,
            c.reason or "—",
        ]
        for c in candidats
    ]
    classes = [
        "ecarte" if c.elimine else ("" if c.status == "retenu" else "ecarte")
        for c in candidats
    ]
    return table(
        [
            "algorithme", "k", "parametres", "silhouette", "seuil du hasard (crible)",
            "p exacte (permutations)", "ARI stabilite", "plus petite classe", "Calinski-Harabasz",
            "Davies-Bouldin", "statut", "motif",
        ],
        lignes,
        classes=classes,
        textuelles={0, 2, 5, 10, 11},
    )


def _table_classes(resultat: dict[str, Any]) -> str:
    colonnes = resultat["preparation"]["columns"]
    lignes = []
    for classe in resultat["clusters"]:
        traits = " ; ".join(
            f"{d['variable']} {d['standardized_gap']:+.2f}"
            for d in classe["discriminantes"]
        )
        lignes.append(
            [
                classe["classe"],
                classe["effectif"],
                f"{100 * classe['part']:.1f} %",
                *[nombre(classe["centre_origine"][nom], 4) for nom in colonnes],
                traits,
            ]
        )
    return table(
        ["classe", "effectif", "part", *colonnes, "ce qui la distingue"],
        lignes,
        triable=False,
        textuelles={0, 2, len(colonnes) + 3},
    )


def _table_criblage(resultat: dict[str, Any]) -> str:
    lignes = [
        [
            ligne["name"],
            ", ".join(ligne["origin"]),
            ligne["function"],
            nombre(ligne["r2"], 5),
            ligne["status"],
            ligne["reason"],
        ]
        for ligne in resultat["screening"]
    ]
    classes = ["ecarte" if ligne["status"] == "ecartee" else "" for ligne in resultat["screening"]]
    rejets = resultat["features"]["rejected"]
    complement = ""
    if rejets:
        complement = (
            "<details><summary>Variables non construites "
            f"({len(rejets)})</summary>"
            + table(
                ["variable", "motif", "detail"],
                [[r["name"], r["reason"], r["detail"]] for r in rejets],
                triable=False,
                textuelles={0, 1, 2},
            )
            + "</details>"
        )
    return (
        table(
            ["variable", "origine", "fonction", "R2 simple", "statut", "motif"],
            lignes,
            pagination=200 if len(lignes) > 200 else 0,
            classes=classes,
            textuelles={0, 1, 2, 4, 5},
        )
        + complement
    )


def _table_classement(resultat: dict[str, Any], max_html_bytes: int) -> tuple[str, str]:
    """Tous les modeles evaluees, tries par AICc. Tronque si le fichier deviendrait
    inouvrable, et le dit."""
    modeles = sorted(resultat["models"], key=lambda m: (m.aicc if m.coefficients else 1e18))
    plafond = min(max(max_html_bytes // 250, 1000), 50_000)
    note = ""
    if len(modeles) > plafond:
        note = (
            f"Le classement porte sur {len(modeles)} modeles ; seuls les {plafond} "
            "meilleurs figurent au tableau du rapport, au-dela le document ne "
            "s'ouvrirait plus. Le decompte complet reste dans l'en-tete."
        )
        modeles = modeles[:plafond]

    meilleur = min((m.aicc for m in modeles if m.coefficients), default=0.0)
    lignes = []
    classes = []
    for modele in modeles:
        lignes.append(
            [
                " + ".join(modele.terms),
                modele.k,
                modele.status,
                modele.reject_reason or "—",
                modele.reject_term or "—",
                nombre(modele.aicc, 2),
                nombre(modele.aicc - meilleur if modele.coefficients else None, 2),
                nombre(modele.akaike_weight, 4),
                nombre(modele.r2_adj, 4),
                nombre(modele.rmse_cv, 5),
            ]
        )
        classes.append("ecarte" if modele.status == "ecarte" else "")
    return (
        (f"<p>{e(note)}</p>" if note else "")
        + table(
            [
                "termes", "k", "statut", "motif de rejet", "terme en cause",
                "AICc", "delta AICc", "poids d'Akaike", "R2 ajuste", "RMSE cv",
            ],
            lignes,
            pagination=100 if len(lignes) > 1000 else 0,
            classes=classes,
            textuelles={0, 2, 3, 4},
        ),
        note,
    )


def _bloc_modele(
    document: Document,
    resultat: dict[str, Any],
    modele: Any,
    design: Any,
    y: Any,
    variables: dict[str, Any],
    theme: str,
    plotly_js: str,
) -> str:
    from .figures import model_diagnostics

    cible = resultat["target"]
    clair = f"{cible} = {modele.coefficients[0]:.6g}" + "".join(
        f" {modele.coefficients[i]:+.6g}·{terme}"
        for i, terme in enumerate(modele.terms, start=1)
    )
    latex = f"{cible} = {modele.coefficients[0]:.6g}" + "".join(
        f" {modele.coefficients[i]:+.6g} \\cdot {variables[terme]['latex']}"
        for i, terme in enumerate(modele.terms, start=1)
        if terme in variables
    )

    lignes = [["(constante)", nombre(modele.coefficients[0], 6),
               nombre(modele.std_errors[0], 6), nombre(modele.t_values[0], 3),
               nombre(modele.p_values[0], 5),
               f"[{nombre(modele.ci_low[0], 5)} ; {nombre(modele.ci_high[0], 5)}]",
               "—", "—"]]
    for i, terme in enumerate(modele.terms, start=1):
        lignes.append(
            [
                terme,
                nombre(modele.coefficients[i], 6),
                nombre(modele.std_errors[i], 6),
                nombre(modele.t_values[i], 3),
                nombre(modele.p_values[i], 5),
                f"[{nombre(modele.ci_low[i], 5)} ; {nombre(modele.ci_high[i], 5)}]",
                nombre(modele.standardized[i], 4),
                nombre(modele.vif[i], 2),
            ]
        )

    qualite = table(
        ["R2", "R2 ajuste", "F", "p(F)", "RMSE", "MAE", "AIC", "AICc", "BIC", "RMSE cv"],
        [[
            nombre(modele.r2, 5), nombre(modele.r2_adj, 5), nombre(modele.f_stat, 2),
            nombre(modele.f_pvalue, 5), nombre(modele.rmse, 5), nombre(modele.mae, 5),
            nombre(modele.aic, 2), nombre(modele.aicc, 2), nombre(modele.bic, 2),
            nombre(modele.rmse_cv, 5),
        ]],
        triable=False,
        textuelles=set(),
    )

    figures = model_diagnostics(modele, design, y, cible=cible, theme=theme)
    grille = '<div class="grille">' + "".join(
        f"<div>{document.figure(f, plotly_js)}</div>" for f in figures
    ) + "</div>"

    return (
        f'<div class="formule">{e(clair)}</div>'
        f'<details><summary>Formule LaTeX</summary><div class="formule">{e(latex)}'
        "</div></details>"
        + table(
            ["terme", "coefficient", "erreur type", "t", "p", "IC 95 %",
             "coef. standardise", "VIF"],
            lignes,
            triable=False,
            textuelles={0, 5},
        )
        + qualite
        + grille
    )


def _section_autres(
    document: Document,
    resultat: dict[str, Any],
    design: Any,
    y: Any,
    variables: dict[str, Any],
    theme: str,
    plotly_js: str,
    max_plotted_models: int,
    avertissements: list[str],
    rubriques: Rubriques,
) -> None:
    """Les modeles suivants, en sections repliees.

    `max_plotted_models = 0` leve le plafond. La taille est alors estimee
    **avant** de generer, contre ce qui **reste** dans le document -- pas
    contre le plafond entier, qu'un plan a peut-etre deja en partie consomme :
    produire un document de plusieurs Go qu'aucun navigateur n'ouvrira n'aide
    personne.
    """
    survivants = sorted(
        (m for m in resultat["survivors"] if m is not resultat["best"]),
        key=lambda m: m.aicc,
    )
    if not survivants:
        return

    if max_plotted_models == 0:
        estimation = len(survivants) * FIGURE_BLOCK_BYTES
        document.reserver(
            estimation,
            f"`max_plotted_models: 0` (graphiques de {len(survivants)} modeles)",
            hint="Fixe `max_plotted_models` a un nombre raisonnable (20 par defaut) : "
            "au-dela du dixieme modele, les graphiques se ressemblent tous.",
        )
        avertissements.append(
            f"`max_plotted_models: 0` : les graphiques des {len(survivants)} modeles "
            f"retenus sont generes, soit environ {estimation // (1024 * 1024)} Mo."
        )
        montres = survivants
    else:
        montres = survivants[:max_plotted_models]

    blocs = []
    for rang, modele in enumerate(montres, start=2):
        blocs.append(
            f"<details><summary>Modele {rang} — {e(' + '.join(modele.terms))} "
            f"(AICc {nombre(modele.aicc, 2)}, R2 ajuste {nombre(modele.r2_adj, 4)})"
            "</summary>"
            + _bloc_modele(document, resultat, modele, design, y, variables, theme, plotly_js)
            + "</details>"
        )
    document.ajouter(
        rubriques.ancre("autres"),
        rubriques.titre(5, f"Les {len(montres)} modeles suivants"),
        f"<p>Classes par AICc croissant. {e(len(survivants))} modeles ont survecu au "
        f"filtre des termes negligeables ; les graphiques des {len(montres)} premiers "
        "sont ci-dessous.</p>" + "".join(blocs),
    )


def _domaine_validite(design: Any) -> str:
    """Bornes de chaque variable : extrapoler hors de cette boite n'est pas couvert."""
    lignes = []
    for nom in design.columns:
        colonne = design[nom]
        lignes.append([nom, nombre(colonne.min(), 5), nombre(colonne.max(), 5)])
    return (
        "<details><summary>Domaine de validite</summary>"
        "<p>Le modele n'est ajuste que sur l'etendue observee de chaque variable. "
        "L'extrapoler au-dela n'est couvert par aucune de ces statistiques.</p>"
        + table(["variable", "minimum", "maximum"], lignes, triable=False)
        + "</details>"
    )


def table(
    entetes: list[str],
    lignes: list[list[Any]],
    *,
    triable: bool = True,
    pagination: int = 0,
    classes: list[str] | None = None,
    textuelles: set[int] | None = None,
) -> str:
    """Tableau HTML, tout contenu echappe.

    `classes` porte une classe par ligne -- c'est ainsi que les modeles ecartes
    se distinguent des retenus sans qu'il faille lire la colonne « statut ».
    """
    textuelles = textuelles or {0}
    attributs = ""
    if triable:
        attributs += " data-triable"
    if pagination:
        attributs += f' data-pagination="{int(pagination)}"'

    tetes = "".join(
        f'<th class="{"texte" if i in textuelles else ""}">{e(t)}</th>'
        for i, t in enumerate(entetes)
    )
    corps = []
    for index, ligne in enumerate(lignes):
        classe = f' class="{e(classes[index])}"' if classes else ""
        cellules = "".join(
            f'<td class="{"texte" if i in textuelles else ""}"'
            f' data-valeur="{e(v)}">{e(v)}</td>'
            for i, v in enumerate(ligne)
        )
        corps.append(f"<tr{classe}>{cellules}</tr>")

    barre = ""
    if pagination:
        barre = (
            '<div class="pagination"><button class="precedent">precedent</button>'
            '<button class="suivant">suivant</button><span class="etat"></span></div>'
        )
    return (
        f'<div class="defilant"><table{attributs}><thead><tr>{tetes}</tr></thead>'
        f'<tbody>{"".join(corps)}</tbody></table>{barre}</div>'
    )
