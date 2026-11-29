"""Outils d'analyse de donnees.

Deux regimes, et ils ne se melangent pas :

* **explorer** -- `analysis_prepare` depose un jeu normalise dans un
  temporaire qui appartient au module (hors du dossier autorise), et
  `analysis_describe` en rend le schema, les correlations et les colonnes
  problematiques. Rien n'y est ecrit chez l'utilisateur, aucune fenetre ne
  s'ouvre. C'est la que l'agent apprend ce que le jeu contient avant de
  decider quoi calculer ;
* **produire** -- tout calcul (regression, transformees, fonction de
  transfert, partition, automate, comparaison) et tout rapport passent par
  le **plan d'analyse** : `analysis_plan_construire` execute le plan entier
  en memoire, `analysis_plan_executer` ecrit le rapport sous une seule
  validation.

Les sept outils de calcul et de rapport par `run_id` qui precedaient le plan
ont ete retires (to_do_analysis_refonte.md, fin de lot) : une chaine d'appels
conduite a la main prenait des decisions que personne ne verifiait, et le
rapport ne pouvait sortir que de la comparaison. `analysis_status` annonce
les outils qui existent reellement, pour que l'agent n'en invente pas.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from pydantic import Field

from ..recettes import service as recettes
from ..recettes.format import FAMILLE_ANALYSE
from ..runtime import Runtime
from ._common import guarded


def register(mcp: Any, runtime: Runtime) -> None:
    @mcp.tool()
    @guarded(runtime, "analysis_status")
    async def analysis_status() -> dict[str, Any]:
        """Etat du module d'analyse : dependances, limites, temporaire, executions.

        A APPELER AVANT tout travail d'analyse. Les bibliotheques scientifiques
        (numpy, pandas, scipy, scikit-learn, plotly) sont un extra optionnel :
        la passerelle demarre sans elles, et c'est cet outil -- le seul qui
        reponde meme quand rien n'est installe -- qui donne la commande
        d'installation exacte.

        Renvoie aussi la racine du dossier temporaire, les executions vivantes
        avec leur age et leur taille, les plafonds en vigueur, la graine
        aleatoire, et la liste des outils d'analyse reellement disponibles.
        """
        return await asyncio.to_thread(runtime.analysis().status)

    @mcp.tool()
    @guarded(runtime, "analysis_prepare")
    async def analysis_prepare(
        source: Annotated[
            str,
            Field(
                description=(
                    "Fichier source (.csv, .tsv, .txt, .xlsx, .xlsm, .gpkg, .geojson), "
                    "chemin relatif au dossier autorise. Il est lu, jamais modifie."
                )
            ),
        ],
        spec: Annotated[
            dict[str, Any] | None,
            Field(
                description=(
                    "Specification de lecture, tous champs facultatifs : sheet, "
                    "header_row, skip_rows, range, delimiter, encoding, decimal, "
                    "thousands, na_values, columns, keep_unlisted_columns, filters, "
                    "derive (LISTE ordonnee de {name, expr, role?}), dropna, sort_by, "
                    "dedupe_on, sample. Sans spec, tout est detecte et ce qui a ete "
                    "devine remonte dans `warnings`. La meme grammaire sert aux sources "
                    "d'un plan."
                )
            ),
        ] = None,
        dataset: Annotated[
            str,
            Field(
                description=(
                    "Nom du jeu dans l'execution. Garde 'principal' sauf pour decrire "
                    "deux fichiers dans la meme execution."
                )
            ),
        ] = "principal",
        run_id: Annotated[
            str,
            Field(
                description=(
                    "Vide : ouvre une nouvelle execution. Renseigne : ajoute ce jeu a "
                    "une execution existante."
                )
            ),
        ] = "",
    ) -> dict[str, Any]:
        """Lit un CSV ou un classeur et en depose un jeu normalise, POUR L'EXPLORER.

        Sert a une chose : savoir ce que le fichier contient avant d'ecrire un
        plan -- quelles colonnes, de quel type, ce qui a ete devine, ce qui a
        ete perdu. Le `run_id` rendu ne sert qu'a `analysis_describe` : aucun
        calcul ni aucun rapport ne part de lui. Pour calculer, ecris un plan
        (`analysis_plan_construire`) avec la meme `spec` sur la meme source.

        **Lis les `warnings`** : sans `spec`, l'encodage, le separateur, la
        decimale et le type de chaque colonne sont devines, et tout ce qui a ete
        devine y figure. Une conversion qui echoue ne fait pas echouer l'appel :
        la valeur devient manquante et le journal en garde des exemples.

        Les expressions de `derive` suivent une grammaire fermee (colonnes,
        nombres, `+ - * / ** %`, comparaisons, et une liste fixe de fonctions
        mathematiques). Tout le reste -- appels, attributs, indices -- est refuse
        avant la moindre evaluation.

        `filters` s'applique **avant** `derive` et ne voit donc que la donnee
        d'origine : un filtre ecarte une mesure douteuse, il ne trie pas d'apres
        un resultat calcule. Pour conditionner un calcul, porte la condition
        dans l'expression avec `where(...)`.
        """
        return await asyncio.to_thread(
            runtime.analysis().prepare, source, spec, dataset, run_id
        )

    @mcp.tool()
    @guarded(runtime, "analysis_describe")
    async def analysis_describe(
        run_id: Annotated[str, Field(description="Execution renvoyee par analysis_prepare.")],
        dataset: Annotated[str, Field(description="Nom du jeu dans l'execution.")] = "principal",
        top_pairs: Annotated[
            int,
            Field(description="Nombre de paires de correlation renvoyees.", ge=1, le=200),
        ] = 30,
    ) -> dict[str, Any]:
        """Schema, correlations et colonnes problematiques d'un jeu prepare. Lecture seule.

        Les correlations sont rendues en **liste des paires les plus fortes**,
        Pearson et Spearman, et non en matrice : une matrice 200x200 dans une
        reponse d'outil n'est lisible par personne. Une correlation decrit un
        lien, elle n'en explique aucun : pour expliquer une colonne, c'est une
        etape `comparaison/comparer` d'un plan.

        Signale aussi ce qui ne sert a rien dans une regression : colonnes
        constantes, quasi-constantes, a plus de 30 % de manquants, et couples de
        colonnes redondants (|r| > 0,98).
        """
        return await asyncio.to_thread(
            runtime.analysis().describe, run_id, dataset, top_pairs
        )

    # ------------------------------------------------------------ plan d'analyse

    @mcp.tool()
    @guarded(runtime, "analysis_plan_construire")
    async def analysis_plan_construire(
        sources: Annotated[
            list[dict[str, Any]],
            Field(
                description=(
                    "Une source par entree : {'nom': ..., 'chemin': ..., 'display_path': ..., "
                    "'spec': {...}}. 'nom' en minuscules (a-z, 0-9, '_', '-'). 'chemin' est "
                    "relatif au dossier autorise (.csv, .tsv, .txt, .xlsx, .xlsm, .gpkg, "
                    ".geojson) ; 'spec' suit la grammaire d'analysis_prepare : columns "
                    "(roles), filters, derive (LISTE de {name, expr, role?}), dropna, "
                    "sort_by, sample..."
                )
            ),
        ],
        etapes: Annotated[
            list[dict[str, Any]],
            Field(
                description=(
                    "Etapes ordonnees, chacune {'nom_sortie': ..., 'domaine': ..., "
                    "'operation': ..., 'entrees': [noms de SOURCES], 'params': {...}}. "
                    "Catalogue ferme : regression/regress, transformee/fourier|laplace|"
                    "abel (1 source), transformee/transfer (2 sources DISTINCTES), "
                    "clustering/cluster, automate/automaton, comparaison/comparer. Une "
                    "etape ne prend jamais en entree la sortie d'une autre etape."
                )
            ),
        ],
        sortie: Annotated[
            dict[str, Any],
            Field(
                description=(
                    "{'rapport': {'chemin': '....html', 'display_path': ...}, "
                    "'resultats_rendus_a_l_agent': [{'etape': ..., 'champs': [cles du "
                    "resume de cette etape]}]}. Les champs sont des cles de PREMIER NIVEAU "
                    "du resume, jamais un chemin compose."
                )
            ),
        ],
    ) -> dict[str, Any]:
        """Declare un plan d'analyse complet et l'EXECUTE REELLEMENT, en memoire.

        **Seule voie de calcul du module.** Pour « qu'est-ce qui explique cette
        colonne ? », l'etape par defaut est `comparaison/comparer` : elle essaie
        toutes les branches sur les memes decoupes et departage sur une regle
        ecrite. Les etapes `regress`, `cluster`, `automaton` servent a une
        question deja tranchee ou a creuser ce que la comparaison a rendu.

        Rien n'est ecrit chez l'utilisateur : aucune fenetre ne s'ouvre ici.
        Chaque source est lue (jamais modifiee), chaque etape tourne pour de
        vrai avec ses reserves reelles, et le rapport est assemble -- avant que
        quoi que ce soit ne soit montre. Une erreur a n'importe quelle etape
        fait echouer le plan entier, sans rien enregistrer.

        Rend `texte` (ce que la fenetre de validation montrera), `resultats`
        (les cles demandees dans `resultats_rendus_a_l_agent`, deja calculees),
        et `plan_id` + `empreinte`, a recopier TELS QUELS dans
        **analysis_plan_executer**, seul geste qui ecrive le rapport. Une cle
        demandee qui n'existe pas est refusee en listant les cles disponibles.

        Ajuster un parametre, c'est rappeler cet outil avec le plan revise en
        entier : il n'existe pas d'ajout incremental. Chaque appel recalcule
        tout -- sur une recherche exhaustive, cela peut prendre du temps.

        Lis les `warnings` de chaque source et de chaque etape dans `texte` :
        rien n'est devine en silence, et une colonne qui perd 30 % de ses
        valeurs ne se voit que la.
        """
        construction = await asyncio.to_thread(
            recettes.construire,
            runtime,
            FAMILLE_ANALYSE,
            {"sources": sources, "etapes": etapes, "sortie": sortie},
        )
        return construction.reponse

    @mcp.tool()
    @guarded(runtime, "analysis_plan_executer")
    async def analysis_plan_executer(
        plan_id: Annotated[
            str, Field(description="Identifiant rendu par analysis_plan_construire.")
        ],
        empreinte: Annotated[
            str,
            Field(
                description=(
                    "Empreinte rendue par analysis_plan_construire, recopiee telle quelle : "
                    "elle est reverifiee avant la fenetre et avant l'ecriture."
                )
            ),
        ],
    ) -> dict[str, Any]:
        """Ecrit le rapport du plan chez l'utilisateur. **Demande une validation.**

        SEUL geste du module qui touche au dossier autorise : ouvre EXACTEMENT
        une fenetre, qui montre le meme texte que analysis_plan_construire. Tout
        le calcul a deja eu lieu : il n'y a plus rien a rejouer, seulement un
        fichier a ecrire. Un fichier existant est sauvegarde avant d'etre
        remplace.

        Annonce l'appel avant de le faire. Une empreinte perimee, ou un
        `plan_id` inconnu (deja execute, jamais construit, serveur redemarre),
        est refuse en le disant : reconstruis le plan.

        **Un refus de l'utilisateur retire le plan du registre** : il a vu ce
        que le plan ecrirait et l'a ecarte, le garder ne servirait qu'a le
        rejouer contre son avis. Une fenetre **expiree** (`approval_expired`)
        ou **qui n'a pas pu s'afficher** (`approval_unavailable`) le laisse en
        place : personne n'a rien decide, et il pourra etre soumis de nouveau
        avec le meme `plan_id`. Une ecriture reussie le retire aussi -- il ne
        se rejoue pas deux fois sous ce `plan_id`. Rend aussi `resultats`,
        puisque le plan n'est plus relisible ensuite.

        **La declaration est enregistree en recette** dans le meme geste (la
        fenetre le dit) : `recette.chemin` dans la reponse. L'utilisateur la
        rejoue sans agent par `aiw recette rejouer`, et toi par
        `recette_rejouer`. Un echec d'enregistrement de la recette ne defait
        pas le rapport : `recette.enregistree` vaut alors `false`, avec
        l'erreur.
        """
        return await recettes.executer(
            runtime,
            FAMILLE_ANALYSE,
            plan_id,
            empreinte,
            origine="analysis_plan_executer",
        )

    # ------------------------------------------------------------ temporaire

    @mcp.tool()
    @guarded(runtime, "analysis_scratch_list")
    async def analysis_scratch_list(
        run_id: Annotated[
            str,
            Field(
                description=(
                    "Execution a detailler. Vide = liste toutes les executions "
                    "vivantes avec leur age et leur taille."
                )
            ),
        ] = "",
    ) -> dict[str, Any]:
        """Contenu du dossier temporaire d'une execution d'exploration : chemins et tailles.

        Les chemins renvoyes sont **hors du dossier autorise** : ils ne se lisent
        ni avec `workspace_read_text`, ni avec les outils Excel ou Word.
        """
        return await asyncio.to_thread(runtime.analysis().list_scratch, run_id)

    @mcp.tool()
    @guarded(runtime, "analysis_scratch_purge")
    async def analysis_scratch_purge(
        run_id: Annotated[
            str, Field(description="Execution a supprimer, telle que donnee par analysis_status.")
        ],
    ) -> dict[str, Any]:
        """Supprime une execution d'exploration du temporaire. Aucune validation demandee.

        Rien de ce qui vit dans le temporaire n'appartient a l'utilisateur : sa
        suppression n'a donc pas a lui etre soumise. La suppression est confinee
        a la racine du temporaire et ne peut jamais l'emporter elle-meme.

        Les executions sont de toute facon purgees toutes seules apres
        `scratch_retention_minutes` ; cet outil sert a liberer la place plus tot.
        """
        return await asyncio.to_thread(runtime.analysis().purge_scratch, run_id)
