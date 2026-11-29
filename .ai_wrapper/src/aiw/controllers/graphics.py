"""Colle du module de figures : les deux gardiens, les limites, la validation.

Le controleur ne calcule pas et ne dessine pas : il resout les chemins par un
gardien, appelle le paquet `aiw/graphics/`, et expose `preview_*` / `apply_*`
separement pour que la validation soit verifiable en revue. C'est le meme
partage que pour l'analyse et la cartographie.
"""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from ..config import FIGURE_THEMES, GraphicsConfig
from ..errors import FeatureDisabled, FigureError, RenderError
from ..graphics import (
    CHROMIUM_INSTALL_COMMAND,
    INSTALL_COMMAND,
    ScratchSpace,
    charts,
    chromium_status,
    data,
    flow,
    missing_chart_dependencies,
    missing_render_dependencies,
    raster,
    require_chart_deps,
    store,
    timeline,
)
from ..graphics import card as theme_card
from ..graphics import export as export_tools
from ..graphics import svg as svg_tools
from ..graphics.lineage import (
    SOURCE_FICHIER,
    SOURCE_LITTERALE,
    SOURCE_REDACTION,
    Lineage,
    check_exportable,
    literal_summary,
    sources_block,
)
from ..graphics.page import page as build_page
from ..graphics.spec import catalog_summary
from ..graphics.theme import resolve as resolve_theme
from ..palettes import PALETTES
from ..security.paths import BACKUP_DIRNAME, WorkspaceGuard
from ..security.scratch import ScratchGuard
from ._common import bound_result
from .excel import Preview, file_digest

#: Outils reellement disponibles a ce stade. Annonce par `status()` : un outil
#: annonce mais absent est exactement ce qui pousse un modele a inventer un
#: appel, puis a broder sur son resultat.
AVAILABLE_TOOLS: tuple[str, ...] = (
    "figure_status",
    "figure_catalog",
    "figure_data_describe",
    "figure_chart",
    "figure_flow",
    "figure_timeline",
    "figure_list",
    "figure_describe",
    "figure_render",
    "figure_export",
    "figure_scratch_list",
    "figure_scratch_purge",
)

#: Familles de figures reellement produites a ce stade. Les logigrammes et les
#: frises arrivent aux lots suivants : les annoncer ferait proposer un appel qui
#: n'existe pas.
AVAILABLE_FAMILIES: tuple[str, ...] = ("graphique", "logigramme", "frise")


class GraphicsController:
    """Etat du module de figures, catalogue ferme, cycle de vie du temporaire."""

    def __init__(
        self,
        config: GraphicsConfig,
        guard: WorkspaceGuard,
        scratch: ScratchGuard,
    ) -> None:
        self.config = config
        self.guard = guard
        self.scratch = ScratchSpace(scratch)

    # ---------------------------------------------------------------------- etat

    def status(self) -> dict[str, Any]:
        """Ce que le modele ne peut pas deviner sur l'installation.

        Ne leve jamais : c'est le seul outil qui doit repondre alors meme que le
        module est desactive ou que rien n'est installe. Repondre « erreur » a la
        question « es-tu disponible ? » n'aide personne.

        Il dit surtout **laquelle des trois familles est disponible**, parce
        qu'elles ne dependent pas des memes choses : les logigrammes et les
        frises n'exigent rien, les graphiques exigent `plotly`, et le rendu PNG
        exige le navigateur de Playwright, qui ne s'installe pas par `pip`.
        """
        sans_graphiques = missing_chart_dependencies()
        sans_pilote = missing_render_dependencies()
        navigateur = chromium_status()
        runs = [info.to_dict() for info in self.scratch.list_runs()]

        warnings: list[str] = []
        next_actions: list[str] = []

        if not self.config.enabled:
            warnings.append(
                "Le module de figures est desactive : passe graphics.enabled a true "
                "dans ~/.aiw/config.json puis relance le serveur MCP."
            )
        if sans_graphiques:
            warnings.append(
                f"Les graphiques de donnees sont indisponibles : {', '.join(sans_graphiques)} "
                f"manque(nt). Lance `{INSTALL_COMMAND}` dans le depot ai_wrapper. Les "
                "logigrammes et les frises fonctionnent sans."
            )
        if sans_pilote:
            warnings.append(
                f"Le rendu image est indisponible : {', '.join(sans_pilote)} manque(nt). "
                f"`{INSTALL_COMMAND}` le reinstalle. Le HTML et le SVG sortent sans lui."
            )
        elif not navigateur["chromium"]:
            warnings.append(
                "Le rendu image est indisponible : aucun chromium dans le registre de "
                f"Playwright ({navigateur['registre']}). Il ne s'installe pas par pip -- "
                f"demande a l'utilisateur de lancer `{CHROMIUM_INSTALL_COMMAND}`. Le HTML "
                "et le SVG, eux, sortent sans navigateur : propose-les plutot que "
                "d'abandonner la figure."
            )

        warnings.append(
            "Une figure n'est pas un resultat : ce module ne calcule RIEN -- ni tendance, "
            "ni lissage, ni moyenne mobile, ni R2. Une courbe d'ajustement vient du "
            "module d'analyse et entre comme une serie de plus."
        )
        warnings.append(
            "Dans un document Word ou une presentation, un graphique NATIF "
            "(word_add_chart, pptx_figure_op (ajouter_graphique)) est meilleur qu'une image : ses donnees "
            "partent avec lui et il reste modifiable. figure_catalog dit quels types ont "
            "un equivalent OOXML."
        )
        manquantes = sorted({"graphique", "logigramme", "frise"} - set(AVAILABLE_FAMILIES))
        if manquantes:
            warnings.append(
                f"Familles pas encore livrees : {', '.join(manquantes)}. Ne propose ni "
                "figure_flow ni figure_timeline tant qu'ils ne figurent pas dans "
                "available_tools -- un outil annonce mais absent fait inventer un appel."
            )
        if runs:
            next_actions.append(
                "figure_scratch_list(run_id=...) pour voir les fichiers d'une execution, "
                "figure_scratch_purge(run_id=...) pour la supprimer."
            )

        payload: dict[str, Any] = {
            "step": "status",
            "enabled": self.config.enabled,
            "families": {
                # Les trois se degradent separement : une seule ligne « installe :
                # non » ferait croire que rien ne marche.
                "graphiques": not sans_graphiques,
                "logigrammes": True,
                "frises": True,
                "rendu_image": not sans_pilote and bool(navigateur["chromium"]),
                "livrees": list(AVAILABLE_FAMILIES),
            },
            "dependencies": {
                "charts_missing": sans_graphiques,
                "render_missing": sans_pilote,
                "install_command": INSTALL_COMMAND,
                "chromium": navigateur,
            },
            "scratch_root": str(self.scratch.guard.root),
            "scratch_retention_minutes": self.config.scratch_retention_minutes,
            # Le seul temporaire du depot qui ne soit pas purge apres sa sortie :
            # un jeu de figures se produit en serie pour un meme document.
            "scratch_purged_after_export": False,
            "runs": runs,
            "theme": self.config.theme,
            "themes": list(FIGURE_THEMES),
            "palettes": {famille: sorted(jeux) for famille, jeux in PALETTES.items()},
            "limits": self._limits(),
            "available_tools": list(AVAILABLE_TOOLS),
            "warnings": warnings,
            "next_actions": next_actions,
        }
        return bound_result(payload, self.config.max_result_chars)

    def _limits(self) -> dict[str, Any]:
        """Plafonds en vigueur, tels qu'ils seront opposes aux appels.

        Les annoncer evite le tatonnement : un depassement est un refus avec le
        compte reel, jamais un echantillonnage silencieux.
        """
        return {
            "max_points_par_serie": self.config.max_points_par_serie,
            "max_series": self.config.max_series,
            "max_noeuds": self.config.max_noeuds,
            "max_aretes": self.config.max_aretes,
            "max_evenements": self.config.max_evenements,
            "largeur_px": self.config.largeur_px,
            "hauteur_px": self.config.hauteur_px,
            "echelle": self.config.echelle,
            "max_pixels": self.config.max_pixels,
            "render_timeout_seconds": self.config.render_timeout_seconds,
            "plotly_js": self.config.plotly_js,
            "max_result_chars": self.config.max_result_chars,
        }

    # ------------------------------------------------------------------ catalogue

    def catalog(self) -> dict[str, Any]:
        """Le catalogue ferme : ce qui existe, et ce que chaque sortie coute."""
        self._require_enabled()
        payload: dict[str, Any] = {
            "step": "catalog",
            **catalog_summary(),
            "palettes": {famille: sorted(jeux) for famille, jeux in PALETTES.items()},
            "themes": list(FIGURE_THEMES),
            "warnings": [
                "Le catalogue est ferme : ce qui n'y figure pas n'existe pas. Un besoin "
                "non couvert se signale a l'utilisateur plutot que de se contourner.",
                "`equivalent_ooxml` renseigne veut dire qu'un graphique NATIF existe cote "
                "Office : dans un document Word ou une presentation, prefere-le. Une image "
                "n'y est justifiee que pour un logigramme, une frise, ou un type absent "
                "d'OOXML.",
            ],
            "next_actions": [],
        }
        return bound_result(payload, self.config.max_result_chars)

    # ------------------------------------------------------------------- figures

    def _paths(self, run_id: str, figure_id: str) -> store.FigurePaths:
        """Chemins d'une figure, tous rendus par le gardien du temporaire."""
        relatifs = store.relative_paths(figure_id)
        chemins = store.FigurePaths(
            **{
                nom: self.scratch.resolve_in(run_id, relatif)
                for nom, relatif in relatifs.items()
            }
        )
        self.scratch.guard.ensure_parent(chemins.meta)
        return chemins

    def _write(
        self,
        run_id: str,
        figure_id: str,
        *,
        famille: str,
        titre: str,
        sous_titre: str,
        texte_de_remplacement: str,
        svg: str | None,
        figure_json: dict[str, Any] | None,
        corps_html: str,
        lignee: Lineage,
        rapport: dict[str, Any],
        warnings: list[str],
        theme: str,
    ) -> dict[str, Any]:
        """Ecrit une figure dans le temporaire. Aucune fenetre.

        Point de passage unique des trois familles : c'est ici que la page
        autonome est assemblee et que la lignee est scellee, donc ici -- et non
        dans chaque fabrique -- que le bloc sources devient non desactivable.
        """
        nom = store.normalize_figure_id(figure_id)
        palette, suit = resolve_theme(theme)
        html = build_page(
            titre=titre,
            sous_titre=sous_titre,
            corps=corps_html,
            texte_de_remplacement=texte_de_remplacement,
            palette=palette,
            suit_le_lecteur=suit,
            lineage=lignee,
        )
        chemins = self._paths(run_id, nom)
        return store.write_figure(
            chemins,
            figure_id=nom,
            famille=famille,
            titre=titre,
            sous_titre=sous_titre,
            texte_de_remplacement=texte_de_remplacement,
            svg=svg,
            figure_json=figure_json,
            html=html,
            lineage=lignee,
            rapport=rapport,
            warnings=warnings,
            theme=theme,
        )

    def build_theme_card(
        self, run_id: str = "", figure_id: str = "carte_de_controle", theme: str = ""
    ) -> dict[str, Any]:
        """Ecrit la carte de controle du theme dans le temporaire.

        **Sans outil MCP correspondant**, et c'est delibere : cette figure ne
        represente aucune donnee, et l'exposer inviterait a la poser dans un
        document ou elle n'aurait rien a faire. Elle existe pour eprouver la
        chaine complete -- theme, SVG, page, ecriture, export -- avant qu'une
        famille de figures soit livree.
        """
        self._require_enabled()
        theme = theme or self.config.theme
        run = run_id.strip() or self.scratch.new_run()
        titre = "Carte de controle des jetons de style"
        svg, rapport, lignee, avertissements = theme_card.build(titre, theme=theme)

        meta = self._write(
            run,
            figure_id,
            famille="controle",
            titre=titre,
            sous_titre=f"theme demande : {theme}",
            texte_de_remplacement=(
                "Carte de controle des jetons de style : huit couleurs de serie, les "
                "niveaux de trait et de texte, et la teinte des donnees absentes."
            ),
            svg=svg,
            figure_json={"famille": "controle", "theme": theme, "rapport": rapport},
            corps_html=svg,
            lignee=lignee,
            rapport=rapport,
            warnings=avertissements,
            theme=theme,
        )
        return {"run_id": run, **store.summary(meta)}

    def list_figures(self, run_id: str) -> dict[str, Any]:
        """Figures d'une execution : famille, titre, rendu, avertissements."""
        self._require_enabled()
        dossier = self.scratch.run_dir(run_id)
        figures = store.list_figures(dossier)
        payload: dict[str, Any] = {
            "step": "list",
            "run_id": run_id.strip(),
            "figures": figures,
            "figure_count": len(figures),
            "warnings": [],
            "next_actions": [
                "figure_describe(run_id=..., figure_id=...) pour ce qu'une figure porte.",
                "Les fichiers vivent hors du dossier autorise : figure_export les depose "
                "chez l'utilisateur, sous validation.",
            ]
            if figures
            else ["Aucune figure dans cette execution."],
        }
        return bound_result(payload, self.config.max_result_chars)

    def describe_figure(self, run_id: str, figure_id: str) -> dict[str, Any]:
        """Ce qu'une figure porte : lignee, litteraux, rapport, avertissements."""
        self._require_enabled()
        meta = store.read_meta(self._paths(run_id, figure_id).meta)
        lignee = Lineage.from_dict(meta.get("lineage"))
        payload: dict[str, Any] = {
            "step": "describe",
            "run_id": run_id.strip(),
            **store.summary(meta),
            "sous_titre": meta.get("sous_titre"),
            "texte_de_remplacement": meta.get("texte_de_remplacement"),
            "lineage": lignee.to_dict(),
            "literals": literal_summary(lignee),
            "rapport": meta.get("rapport"),
            "artifacts": self._paths(run_id, figure_id).artifacts(self.scratch.guard.display),
            "next_actions": [],
        }
        return bound_result(payload, self.config.max_result_chars)

    # ---------------------------------------------------- graphiques de donnees

    def _lire_table(self, chemin: str, feuille: str = "") -> data.Table:
        """Lit une table du dossier autorise. **Jamais modifiee.**

        Passe par le gardien : c'est le seul endroit du module ou un chemin de
        l'utilisateur est resolu en lecture, et le paquet de calcul n'en resout
        aucun lui-meme.
        """
        resolu = self.guard.resolve(
            chemin,
            must_exist=True,
            must_be_file=True,
            allowed_suffixes=data.READABLE_SUFFIXES,
        )
        return data.read_table(resolu, feuille)

    def describe_data(self, chemin: str, feuille: str = "") -> dict[str, Any]:
        """Colonnes reelles d'un fichier, **sans ses valeurs**.

        L'absence de valeurs est le point : un outil de description qui les
        recracherait en clair inviterait l'agent a les recopier en litteraux
        plutot qu'a designer la colonne -- c'est-a-dire a contourner ce que ce
        module protege.
        """
        self._require_enabled()
        table = self._lire_table(chemin, feuille)
        payload: dict[str, Any] = {
            "step": "data_describe",
            "chemin": self.guard.display(table.chemin),
            "feuille": table.feuille,
            "lignes": table.lignes,
            "colonnes": [colonne.to_dict() for colonne in table.colonnes],
            "lecture": {"encodage": table.encodage, "separateur": table.separateur},
            "warnings": table.warnings,
            "next_actions": [
                "Designe les colonnes par leur nom dans figure_chart : "
                "{'du_fichier': {'chemin': ..., 'colonne': ...}}. Ne recopie pas les "
                "valeurs -- un litteral doit etre declare, compte et affiche.",
                "La colonne qui porte l'axe se designe avec role='abscisse'.",
            ],
        }
        return bound_result(payload, self.config.max_result_chars)

    def build_chart(
        self,
        *,
        run_id: str,
        figure_id: str,
        type_de_graphique: str,
        titre: str,
        texte_de_remplacement: str,
        series: Any,
        axes: Any = None,
        sous_titre: str = "",
        theme: str = "",
    ) -> dict[str, Any]:
        """Trace un graphique dans le temporaire. Aucune fenetre.

        Le module ne calcule rien : il place des nombres qu'on lui donne sur des
        axes qu'il decrit honnetement. Les nombres entrent par un fichier designe
        ou declares saisis, et par aucun autre chemin.
        """
        self._require_enabled()
        require_chart_deps()
        self._check_alt(texte_de_remplacement)
        theme = theme or self.config.theme
        run = run_id.strip() or self.scratch.new_run()
        reglages = charts.check_axes(axes)
        chargees = data.check_series(
            series,
            lire_table=self._lire_table,
            max_series=self.config.max_series,
            max_points=self.config.max_points_par_serie,
        )

        lignee = Lineage()
        for serie in chargees:
            if serie.origine == "fichier":
                lignee.add_source(SOURCE_FICHIER, serie.reference, detail=f"serie {serie.nom}")
            else:
                lignee.add_source(SOURCE_LITTERALE, serie.reference, detail=f"serie {serie.nom}")
                lignee.add_literal(
                    f"serie '{serie.nom}'", serie.etiquettes, origine="utilisateur"
                )
        lignee.add_step(
            "figure_chart",
            parametres={"type": type_de_graphique, "series": len(chargees), "theme": theme},
        )

        palette, _ = resolve_theme(theme)
        figure, rapport, avertissements = charts.build(
            kind=type_de_graphique,
            titre=titre,
            sous_titre=sous_titre,
            series=chargees,
            axes=reglages,
            palette=palette,
            sources=sources_block(lignee),
        )
        rapport["equivalent_ooxml"] = charts.catalogue_note(rapport["type"])
        if rapport["equivalent_ooxml"]:
            avertissements.append(
                f"Ce type existe en graphique NATIF cote Office ({rapport['equivalent_ooxml']}). "
                "Dans un document Word ou une presentation, word_add_chart et "
                "pptx_figure_op (ajouter_graphique) "
                "sont meilleurs : les donnees partent avec le graphique et il reste "
                "modifiable. Cette image est le bon choix pour le HTML, pas pour un .docx."
            )

        meta = self._write(
            run,
            figure_id,
            famille="graphique",
            titre=titre,
            sous_titre=sous_titre,
            texte_de_remplacement=texte_de_remplacement,
            svg=None,
            figure_json=charts.to_json(figure),
            corps_html=charts.to_html_fragment(figure, plotly_js=self.config.plotly_js),
            lignee=lignee,
            rapport=rapport,
            warnings=avertissements,
            theme=theme,
        )
        payload = {
            "step": "chart",
            "run_id": run,
            **store.summary(meta),
            "rapport": rapport,
            "literals": literal_summary(lignee),
            "next_actions": [
                f"figure_render(run_id='{run}', figure_id='{meta['figure_id']}') pour "
                "l'image, seule porte vers Word et PowerPoint.",
                f"figure_export(run_id='{run}', outputs=[...]) pour la deposer chez "
                "l'utilisateur.",
            ],
        }
        return bound_result(payload, self.config.max_result_chars)

    # ------------------------------------------------------------- logigrammes

    def build_flow(
        self,
        *,
        run_id: str,
        figure_id: str,
        titre: str,
        texte_de_remplacement: str,
        noeuds: Any,
        aretes: Any,
        sens: str = "haut_bas",
        sous_titre: str = "",
        theme: str = "",
    ) -> dict[str, Any]:
        """Dessine un logigramme dans le temporaire. Aucune fenetre.

        Le contenu est **redige par l'agent** -- c'est la nature de l'objet -- et
        la lignee le dit. Ce qui ne vient pas de lui, c'est la disposition :
        rangs, ordre et routage sont calcules, et aucun parametre de coordonnee
        n'existe.
        """
        self._require_enabled()
        theme = theme or self.config.theme
        run = run_id.strip() or self.scratch.new_run()
        self._check_alt(texte_de_remplacement)

        toile, rapport, avertissements = flow.build(
            titre=titre,
            noeuds_bruts=noeuds,
            aretes_brutes=aretes,
            sens=sens,
            max_noeuds=self.config.max_noeuds,
            max_aretes=self.config.max_aretes,
        )
        lignee = Lineage()
        # La reference ne repete pas le libelle de la nature : `sources_block`
        # prefixe deja « Contenu redige par l'agent », et le bloc grave dans la
        # figure se lit mieux sans le begaiement.
        lignee.add_source(
            SOURCE_REDACTION,
            "logigramme",
            detail=f"{rapport['noeuds']} etapes, {rapport['aretes']} liaisons",
        )
        lignee.add_step(
            "figure_flow",
            parametres={"sens": rapport["sens"], "noeuds": rapport["noeuds"], "theme": theme},
            rapport=rapport,
        )
        return self._ecrire_dessin(
            run,
            figure_id,
            famille="logigramme",
            titre=titre,
            sous_titre=sous_titre,
            texte_de_remplacement=texte_de_remplacement,
            toile=toile,
            lignee=lignee,
            rapport=rapport,
            avertissements=avertissements,
            theme=theme,
            description={
                "famille": "logigramme",
                "noeuds": noeuds,
                "aretes": aretes,
                "sens": rapport["sens"],
            },
        )

    # ------------------------------------------------------------------- frises

    def build_timeline(
        self,
        *,
        run_id: str,
        figure_id: str,
        titre: str,
        texte_de_remplacement: str,
        evenements: Any,
        echelle: str = "reguliere",
        sous_titre: str = "",
        theme: str = "",
    ) -> dict[str, Any]:
        """Dessine une frise chronologique dans le temporaire. Aucune fenetre.

        Les dates sont des faits : celles qui portent une `source` sont comptees
        separement de celles qui n'en ont pas, et le rapport le dit. Ce n'est pas
        un refus -- une chronologie de projet interne n'a pas de bibliographie --
        mais une frise sans sources ne se presente pas comme sourcee.
        """
        self._require_enabled()
        theme = theme or self.config.theme
        run = run_id.strip() or self.scratch.new_run()
        self._check_alt(texte_de_remplacement)

        toile, rapport, avertissements = timeline.build(
            titre=titre,
            evenements_bruts=evenements,
            echelle=echelle,
            max_evenements=self.config.max_evenements,
        )
        lignee = Lineage()
        lignee.add_source(
            SOURCE_REDACTION,
            "frise chronologique",
            detail=(
                f"{rapport['evenements']} evenements, dont {rapport['sans_source']} sans source"
            ),
        )
        for evenement in evenements:
            if isinstance(evenement, dict) and evenement.get("source"):
                lignee.add_source(
                    SOURCE_FICHIER,
                    str(evenement["source"]),
                    detail=f"evenement « {evenement.get('titre', '')} »",
                )
        lignee.add_step(
            "figure_timeline",
            parametres={"echelle": rapport["echelle"], "evenements": rapport["evenements"]},
            rapport=rapport,
        )
        return self._ecrire_dessin(
            run,
            figure_id,
            famille="frise",
            titre=titre,
            sous_titre=sous_titre,
            texte_de_remplacement=texte_de_remplacement,
            toile=toile,
            lignee=lignee,
            rapport=rapport,
            avertissements=avertissements,
            theme=theme,
            description={
                "famille": "frise",
                "evenements": evenements,
                "echelle": rapport["echelle"],
            },
        )

    # ------------------------------------------------------- fabriques communes

    def _check_alt(self, texte: str) -> None:
        if not str(texte or "").strip():
            raise FigureError(
                "`texte_de_remplacement` est obligatoire : sans lui la figure est muette "
                "pour un lecteur d'ecran et pour l'export PDF accessible. Decris ce que "
                "la figure montre, pas ce qu'elle est."
            )

    def _ecrire_dessin(
        self,
        run: str,
        figure_id: str,
        *,
        famille: str,
        titre: str,
        sous_titre: str,
        texte_de_remplacement: str,
        toile: Any,
        lignee: Lineage,
        rapport: dict[str, Any],
        avertissements: list[str],
        theme: str,
        description: dict[str, Any],
    ) -> dict[str, Any]:
        """Assemble le SVG d'une figure dessinee, puis l'ecrit.

        Chemin commun aux logigrammes et aux frises : c'est ici que le bloc
        sources entre dans le dessin, donc ici qu'il ne peut pas etre oublie par
        l'une des deux fabriques.
        """
        palette, suit = resolve_theme(theme)
        dessin = svg_tools.document(
            toile,
            titre=titre,
            texte_de_remplacement=texte_de_remplacement,
            palette=palette,
            suit_le_lecteur=suit,
            sources=sources_block(lignee),
        )
        meta = self._write(
            run,
            figure_id,
            famille=famille,
            titre=titre,
            sous_titre=sous_titre,
            texte_de_remplacement=texte_de_remplacement,
            svg=dessin,
            figure_json=description,
            corps_html=dessin,
            lignee=lignee,
            rapport=rapport,
            warnings=avertissements,
            theme=theme,
        )
        payload = {
            "step": famille,
            "run_id": run,
            **store.summary(meta),
            "rapport": rapport,
            "next_actions": [
                f"figure_render(run_id='{run}', figure_id='{meta['figure_id']}') pour "
                "le PNG, seule porte vers Word et PowerPoint.",
                f"figure_export(run_id='{run}', outputs=[...]) pour le deposer chez "
                "l'utilisateur. Le .svg convient au web, pas a un document Office.",
            ],
        }
        return bound_result(payload, self.config.max_result_chars)

    # --------------------------------------------------------------- rendu image

    async def render_figure(
        self,
        run_id: str,
        figure_id: str,
        *,
        largeur_px: int = 0,
        hauteur_px: int = 0,
        echelle: int = 0,
    ) -> dict[str, Any]:
        """Rend une figure en PNG dans le temporaire. **Aucune fenetre.**

        Rien de ce que produit le rendu n'appartient a l'utilisateur : l'image
        vit dans le temporaire, comme la figure. C'est `figure_export` qui la
        depose chez lui, et lui seul.

        Le rendu fait deux choses, et la seconde est aussi importante que la
        premiere : il produit l'image, et il **mesure reellement** les textes. La
        disposition n'a pu qu'estimer leurs largeurs ; ici il y a un moteur, donc
        des chiffres. Le rapport de la figure passe du regime `estime` au regime
        `mesure`, et il le dit.
        """
        self._require_enabled()
        largeur = int(largeur_px or self.config.largeur_px)
        hauteur = int(hauteur_px or self.config.hauteur_px)
        facteur = int(echelle or self.config.echelle)
        if facteur < 1:
            raise RenderError("L'echelle doit valoir au moins 1.")
        raster.check_pixels(largeur, hauteur, facteur, self.config.max_pixels)

        chemins = self._paths(run_id, figure_id)
        meta = store.read_meta(chemins.meta)
        html = chemins.html.read_text(encoding="utf-8")

        image, rapport = await raster.render(
            html,
            largeur=largeur,
            hauteur=hauteur,
            echelle=facteur,
            timeout_seconds=self.config.render_timeout_seconds,
        )
        chemins.png.write_bytes(image)

        # Le rapport de la figure est mis a jour, pas remplace : ce que la
        # disposition avait estime reste lisible a cote de ce qui vient d'etre
        # mesure, et l'ecart entre les deux est un renseignement.
        ancien = dict(meta.get("rapport") or {})
        ancien["debordements_estimes"] = ancien.get("debordements", [])
        ancien["debordements"] = rapport["debordements"]
        ancien["regime_de_mesure"] = "mesure"
        meta["rapport"] = ancien
        meta["rendu"] = rapport
        meta["warnings"] = list(meta.get("warnings") or []) + raster.warnings_for(rapport)
        store.write_meta(chemins.meta, meta)

        payload = {
            "step": "render",
            "run_id": run_id.strip(),
            "figure_id": meta.get("figure_id"),
            "png": self.scratch.guard.display(chemins.png),
            "rendu": rapport,
            "warnings": raster.warnings_for(rapport),
            "next_actions": [
                "Le chemin rendu est **hors du dossier autorise** : donne-le, "
                "l'utilisateur ouvre s'il veut.",
                f"figure_export(run_id='{run_id.strip()}', outputs=[{{'figure_id': "
                f"'{meta.get('figure_id')}', 'path': '....png'}}]) pour le deposer chez lui.",
                "Pour Word ou PowerPoint, regle largeur_pouces avec "
                f"dimensions_pouces = {rapport['dimensions_pouces']} plutot que de deviner.",
            ],
        }
        return bound_result(payload, self.config.max_result_chars)

    # -------------------------------------------------------- export (valide)

    def preview_export(self, run_id: str, outputs: Any) -> Preview:
        """Apercu du seul geste du module qui ecrive chez l'utilisateur.

        **Une seule fenetre pour toutes les sorties.** Quatre fichiers, une
        fenetre : c'est l'exigence de groupement, et c'est aussi ce qui rend la
        lecture possible -- quatre fenetres successives se valident sans etre
        lues.

        Trois verrous sont poses ici, avant que quoi que ce soit ne soit ecrit :
        la lignee de chaque figure doit exister, le format demande doit etre
        productible par cette figure-la (un `.png` sans rendu prealable est
        refuse ici plutot qu'apres validation), et chaque reserve de format est
        affichee.
        """
        self._require_enabled()
        demandes = self._check_outputs(outputs)

        prepares: list[dict[str, Any]] = []
        details: list[tuple[str, str]] = [
            ("Execution", run_id.strip()),
            ("Fichiers", str(len(demandes))),
        ]
        avertissements: list[str] = []
        lignees: dict[str, Lineage] = {}

        for index, demande in enumerate(demandes, start=1):
            prepare = self._prepare_output(run_id, demande)
            prepares.append(prepare)
            # `prepare` voyage jusqu'a `apply_export` a travers le payload de
            # l'apercu, qui doit rester serialisable : la lignee y est un `dict`.
            # Elle est rehydratee ici, pour l'affichage seulement.
            lignees[prepare["figure_id"]] = Lineage.from_dict(prepare["lineage"])
            avertissements += prepare["warnings"]
            details.append((f"Fichier {index}", prepare["ligne"]))
            for reserve in prepare["caveats"]:
                details.append((f"  {prepare['suffixe']}", reserve))
            if prepare["existe"]:
                details.append(
                    ("  Attention", "le fichier existe et sera remplace (sauvegarde prealable)")
                )

        litteraux = [
            entree
            for lignee in lignees.values()
            for entree in literal_summary(lignee)["entries"]
        ]
        details.append(("Valeurs ecrites par l'agent", str(len(litteraux))))
        for entree in litteraux:
            details.append(("  Litteral", entree))

        for figure_id, lignee in lignees.items():
            for source in lignee.sources:
                details.append(
                    (
                        f"  Source ({figure_id})",
                        f"{source.get('reference', '?')} ({source.get('kind', '?')})",
                    )
                )

        details.append(
            (
                "Manifeste",
                f"{len(prepares) * 2} fichiers de lignee ecrits a cote "
                "(<nom>.sources.md et <nom>.sources.json) -- non desactivable",
            )
        )
        details.append(
            (
                "Temporaire",
                "conserve : un jeu de figures se produit en serie, l'export n'en purge "
                "aucune. figure_scratch_purge reprend la place quand tu as fini.",
            )
        )

        return Preview(
            action=f"Ecrire {len(prepares)} figure(s) dans le dossier autorise",
            details=details,
            body="\n".join(prepare["ligne"] for prepare in prepares),
            digest=None,
            payload={"run_id": run_id.strip(), "outputs": prepares},
        )

    def apply_export(self, preview: Preview) -> dict[str, Any]:
        """Ecrit les fichiers et leurs manifestes. **Ne purge pas l'execution.**

        La divergence avec la cartographie est ici, et elle est assumee : une
        carte est le bout d'une chaine, un jeu de figures se produit en serie
        pour un meme document. Emporter les onze autres figures parce que la
        douzieme vient d'etre deposee serait une perte silencieuse.
        """
        ecrits: list[dict[str, Any]] = []
        for prepare in preview.payload["outputs"]:
            cible = Path(prepare["cible"])
            source = Path(prepare["source"])
            if file_digest(cible) != prepare["digest"]:
                raise FigureError(
                    f"Le fichier {self.guard.display(cible)} a change depuis l'apercu "
                    "valide par l'utilisateur. L'ecriture est annulee : refais un apercu."
                )
            sauvegarde = self._backup(cible)
            self.guard.ensure_parent(cible)
            shutil.copyfile(source, cible)

            lignee = Lineage.from_dict(prepare["lineage"])
            meta = prepare["meta"]
            manifestes = export_tools.sidecars(cible)
            affichage = self.guard.display(cible)
            manifestes[".sources.md"].write_text(
                export_tools.manifest_markdown(meta, lignee, affichage),
                encoding="utf-8",
                newline="\n",
            )
            manifestes[".sources.json"].write_text(
                export_tools.manifest_json(meta, lignee, affichage),
                encoding="utf-8",
                newline="\n",
            )
            ecrits.append(
                {
                    "figure_id": prepare["figure_id"],
                    "path": affichage,
                    "bytes": cible.stat().st_size,
                    "backup": sauvegarde,
                    "manifeste": [
                        self.guard.display(chemin) for chemin in manifestes.values()
                    ],
                }
            )

        return {
            "step": "export",
            "run_id": preview.payload["run_id"],
            "files": ecrits,
            "scratch": {
                "purge": False,
                "raison": (
                    "un jeu de figures se produit en serie pour un meme document : "
                    "l'export ne purge rien. figure_scratch_purge reprend la place."
                ),
            },
            "warnings": [],
            "next_actions": [
                "Pour un document Office, insere le .png avec word_add_image ou "
                "plan (ajouter_image), en reprenant texte_de_remplacement.",
            ],
        }

    def _check_outputs(self, outputs: Any) -> list[dict[str, Any]]:
        if not isinstance(outputs, list) or not outputs:
            raise FigureError(
                "`outputs` doit etre une liste d'au moins une sortie. Groupe-les : "
                "plusieurs fichiers dans un meme appel n'ouvrent qu'une fenetre."
            )
        return [export_tools.check_output(sortie, index) for index, sortie in enumerate(outputs, 1)]

    def _prepare_output(self, run_id: str, demande: dict[str, Any]) -> dict[str, Any]:
        """Resout une sortie et refuse tout ce qui echouerait apres validation."""
        chemins = self._paths(run_id, demande["figure_id"])
        meta = store.read_meta(chemins.meta)
        lignee = Lineage.from_dict(meta.get("lineage"))
        check_exportable(lignee, demande["figure_id"])
        export_tools.check_suffix_available(demande["suffixe"], meta)

        source = export_tools.source_for(demande["suffixe"], chemins)
        if not source.exists():
            raise FigureError(
                f"L'artefact {demande['suffixe']} de la figure "
                f"'{demande['figure_id']}' n'existe pas dans le temporaire. "
                "Refais la figure, ou choisis un format qu'elle produit."
            )
        cible = self.guard.resolve(demande["path"], allowed_suffixes=(demande["suffixe"],))
        return {
            "figure_id": demande["figure_id"],
            "suffixe": demande["suffixe"],
            "source": str(source),
            "cible": str(cible),
            "digest": file_digest(cible),
            "existe": cible.exists(),
            "lineage": lignee.to_dict(),
            "meta": meta,
            "caveats": export_tools.caveats(demande["suffixe"]),
            "warnings": list(meta.get("warnings") or []),
            "ligne": (
                f"{self.guard.display(cible)} — {meta.get('titre') or demande['figure_id']} "
                f"({source.stat().st_size // 1024} Ko)"
            ),
        }

    def _backup(self, cible: Path) -> str | None:
        """Sauvegarde prealable, quand la configuration la demande."""
        if not (self.config.backup_before_write and cible.exists()):
            return None
        horodatage = datetime.now().strftime("%Y%m%d-%H%M%S")
        copie = (
            self.guard.internal_dir(BACKUP_DIRNAME)
            / f"{cible.stem}-{horodatage}{cible.suffix}"
        )
        shutil.copy2(cible, copie)
        return self.guard.display(copie)

    # ----------------------------------------------------------------- temporaire

    def list_scratch(self, run_id: str = "") -> dict[str, Any]:
        """Executions du temporaire, ou fichiers de l'une d'elles."""
        self._require_enabled()
        if not run_id.strip():
            payload: dict[str, Any] = {
                "step": "scratch_list",
                "scratch_root": str(self.scratch.guard.root),
                "runs": [info.to_dict() for info in self.scratch.list_runs()],
                "warnings": [],
                "next_actions": [
                    "Rappelle figure_scratch_list avec un run_id pour voir ses fichiers."
                ],
            }
            return bound_result(payload, self.config.max_result_chars)

        fichiers = self.scratch.list_files(run_id)
        payload = {
            "step": "scratch_list",
            "run_id": run_id.strip(),
            "scratch_root": str(self.scratch.guard.root),
            "files": fichiers,
            "file_count": len(fichiers),
            "warnings": [],
            "next_actions": [
                "Les fichiers du temporaire ne sont pas dans le dossier autorise : "
                "l'utilisateur les ouvre lui-meme s'il le souhaite."
            ],
        }
        return bound_result(payload, self.config.max_result_chars)

    def purge_scratch(self, run_id: str) -> dict[str, Any]:
        """Supprime une execution du temporaire.

        Sans validation : rien de ce qui vit la n'appartient a l'utilisateur.
        C'est le seul moyen de reprendre la place avant la retention, puisque
        l'export ne purge pas.
        """
        self._require_enabled()
        resultat = self.scratch.purge_run(run_id)
        return {
            "step": "scratch_purge",
            **resultat,
            "warnings": [],
            "next_actions": ["figure_status pour la liste des executions restantes."],
        }

    # --------------------------------------------------------------------- interne

    def _require_enabled(self) -> None:
        if not self.config.enabled:
            raise FeatureDisabled(
                "Le module de figures est desactive dans la configuration.",
                hint=(
                    "Passe graphics.enabled a true dans ~/.aiw/config.json puis relance "
                    "le serveur MCP. figure_status repond meme desactive."
                ),
            )


__all__ = ["AVAILABLE_FAMILIES", "AVAILABLE_TOOLS", "GraphicsController"]
