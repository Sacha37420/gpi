"""Outils de fabrication de figures.

Cette famille se comporte comme celles de l'analyse et de la cartographie : elle
calcule et ecrit beaucoup, mais **dans un dossier temporaire qui lui
appartient**, hors du dossier autorise. Aucun de ces gestes n'ouvre de fenetre,
parce qu'aucun ne touche a quoi que ce soit de l'utilisateur. Un seul en ouvre
une : `figure_export`, qui depose les fichiers chez lui.

La regle qui prime sur toutes les autres, et que chaque outil de cette famille
rappelle : **une figure n'est pas un resultat, et elle dit toujours d'ou
viennent ses nombres.** Le module ne calcule rien -- ni tendance, ni lissage, ni
moyenne mobile, ni R2 : une courbe d'ajustement vient du module d'analyse et
entre comme une serie de plus, designee comme les autres.

Une divergence a connaitre avec la cartographie : ce temporaire **n'est pas
purge apres l'export**. Une carte est le bout d'une chaine ; un jeu de figures
se produit en serie pour un meme document, et exporter la troisieme figure sur
douze ne doit pas emporter les neuf autres.

A ce stade, la chaine va du socle a la sortie : l'etat, le catalogue ferme,
l'inventaire d'une execution, et l'export valide avec son manifeste de lignee.
Les trois fabriques -- `figure_chart`, `figure_flow`, `figure_timeline` --
arrivent aux lots suivants, et `figure_status` dit qu'elles n'existent pas
encore plutot que de laisser inventer un appel.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from pydantic import Field

from ..approval.types import KIND_GRAPHICS
from ..runtime import Runtime
from ._common import approve_preview, guarded, with_decision


def register(mcp: Any, runtime: Runtime) -> None:
    @mcp.tool()
    @guarded(runtime, "figure_status")
    async def figure_status() -> dict[str, Any]:
        """Etat du module de figures : familles disponibles, temporaire, limites.

        A APPELER AVANT toute fabrication de figure. **Les trois familles ne
        dependent pas des memes choses**, et c'est le renseignement principal de
        cet outil :

        * les **logigrammes** et les **frises** n'exigent rien : ils sont dessines
          par la passerelle elle-meme ;
        * les **graphiques de donnees** exigent `plotly`, un extra optionnel ;
        * le **rendu PNG** exige le navigateur chromium de Playwright, qui ne
          s'installe pas par `pip` et n'est pas garanti present.

        C'est le seul outil qui reponde meme quand rien n'est installe, et il
        donne les commandes exactes. Il annonce aussi les **outils reellement
        disponibles** : n'en invente pas, et ne propose pas une famille qui n'y
        figure pas.

        Rappel qu'il porte a chaque appel : ce module ne calcule rien, et dans un
        document Office un graphique natif (`word_add_chart`, `pptx_figure_op (ajouter_graphique)`)
        vaut mieux qu'une image -- ses donnees partent avec lui et il reste
        modifiable.
        """
        return await asyncio.to_thread(runtime.graphics().status)

    @mcp.tool()
    @guarded(runtime, "figure_catalog")
    async def figure_catalog() -> dict[str, Any]:
        """Le catalogue ferme : types, formes, echelles, formats, et leurs reserves.

        **Ce qui n'y figure pas n'existe pas.** Un besoin non couvert se signale a
        l'utilisateur plutot que de se contourner par un enchainement astucieux :
        c'est la meme discipline que le catalogue d'operations cartographiques.

        Deux renseignements a lire plutot qu'a supposer :

        * `equivalent_ooxml` dit si le type demande existe en **graphique natif**
          cote Office. Quand il est renseigne, prefere `word_add_chart` ou
          `pptx_figure_op (ajouter_graphique)` dans un document : le graphique y reste modifiable et
          ses donnees voyagent avec lui. Une image n'est justifiee que pour un
          logigramme, une frise, ou un type absent d'OOXML ;
        * `reserve`, pour chaque format de sortie, dit **ce qu'il coute** -- le
          poids d'une page autonome, le texte fige d'un PNG, le SVG que Word
          refuse. Reprends ces reserves plutot que de les paraphraser.
        """
        return await asyncio.to_thread(runtime.graphics().catalog)

    # -------------------------------------------------- graphiques de donnees

    @mcp.tool()
    @guarded(runtime, "figure_data_describe")
    async def figure_data_describe(
        chemin: Annotated[
            str, Field(description="CSV ou classeur du dossier autorise. Jamais modifie.")
        ],
        feuille: Annotated[
            str, Field(description="Feuille du classeur. Vide = la premiere.")
        ] = "",
    ) -> dict[str, Any]:
        """Colonnes reelles d'un fichier de donnees, **sans ses valeurs**.

        **A appeler avant `figure_chart`.** Sans ce passage tu demanderas
        `temperature` la ou le fichier porte `T_ext_degC`, et l'erreur ne se
        verra qu'au trace -- quand la serie sera vide, ou pire, a moitie
        remplie.

        **Les valeurs ne sont pas rendues, et c'est le point.** Un outil qui les
        recracherait en clair t'inviterait a les recopier en litteraux plutot
        qu'a designer la colonne. Tu obtiens le nom, le nombre de lignes, les
        valeurs manquantes et la nature de chaque colonne -- de quoi choisir,
        pas de quoi recopier.

        Lis `lecture` et `warnings` : l'encodage et le separateur ont ete
        devines, et c'est la premiere chose a verifier quand une serie parait
        fausse.
        """
        return await asyncio.to_thread(
            runtime.graphics().describe_data, chemin, feuille
        )

    @mcp.tool()
    @guarded(runtime, "figure_chart")
    async def figure_chart(
        figure_id: Annotated[
            str, Field(description="Nom court de la figure. Rappeler le meme la remplace.")
        ],
        type_de_graphique: Annotated[
            str, Field(description="Un type du catalogue ferme (figure_catalog).")
        ],
        titre: Annotated[str, Field(description="Titre affiche sur la figure.")],
        texte_de_remplacement: Annotated[
            str,
            Field(
                description=(
                    "OBLIGATOIRE. Ce que la figure montre, pour un lecteur d'ecran et "
                    "pour l'export PDF accessible. Decris le contenu, pas l'objet."
                )
            ),
        ],
        series: Annotated[
            list[dict[str, Any]],
            Field(
                description=(
                    "Les series. Chacune designe un fichier -- {'nom': ..., 'role': "
                    "'valeur'|'abscisse', 'du_fichier': {'chemin': ..., 'colonne': ..., "
                    "'feuille': ...}} -- ou declare ses valeurs : {'nom': ..., "
                    "'litteral': [...], 'origine': 'utilisateur'}. Une seule serie peut "
                    "porter le role 'abscisse'."
                )
            ),
        ],
        run_id: Annotated[
            str, Field(description="Execution existante. Vide = en ouvrir une.")
        ] = "",
        sous_titre: Annotated[str, Field(description="Ligne sous le titre.")] = "",
        axes: Annotated[
            dict[str, Any] | None,
            Field(
                description=(
                    "{'x': {...}, 'y': {...}} avec titre, unite, log, base_non_nulle. "
                    "Une base non nulle sur des barres est refusee sans ce drapeau."
                )
            ),
        ] = None,
        theme: Annotated[
            str, Field(description="auto, clair ou sombre. Vide = reglage par defaut.")
        ] = "",
    ) -> dict[str, Any]:
        """Trace un graphique dans le temporaire. Aucune fenetre.

        **Ce module ne calcule rien.** Ni tendance, ni lissage, ni moyenne
        mobile, ni R2 : il place des nombres qu'on lui donne sur des axes qu'il
        decrit honnetement. Une courbe d'ajustement vient d'une etape
        `regression/regress` d'un plan d'analyse, avec ses reserves, et entre ici
        comme une serie de plus.

        **Les nombres entrent par deux formes, et deux seulement.** Un fichier
        designe -- appelle `figure_data_describe` d'abord, les noms de colonnes ne
        se devinent pas -- ou des valeurs declarees avec
        `'origine': 'utilisateur'`. Un litteral sans cette declaration est
        refuse : elles seront comptees, affichees dans la fenetre d'export et
        **inscrites sur la figure**.

        Trois refus a connaitre plutot qu'a decouvrir :

        * une **base d'axe non nulle** sur des barres ou des aires demande
          `axes={'y': {'base_non_nulle': true}}`, et la mention s'inscrit alors
          sur la figure. C'est le mensonge graphique le plus courant ;
        * une **echelle logarithmique** sur des valeurs nulles ou negatives est
          refusee en nommant les series, plutot que de les ecreter en silence ;
        * au-dela du plafond de points, c'est un **refus avec le compte reel** :
          le module n'echantillonne pas.

        Une valeur manquante reste un trou : la courbe s'interrompt, elle ne
        passe ni par zero ni par une interpolation.

        **Dans un document Office, prefere `word_add_chart` ou `pptx_figure_op (ajouter_graphique)`**
        quand le type existe en natif : les donnees partent avec le graphique et
        il reste modifiable. `figure_catalog` dit lesquels.
        """
        return await asyncio.to_thread(
            lambda: runtime.graphics().build_chart(
                run_id=run_id,
                figure_id=figure_id,
                type_de_graphique=type_de_graphique,
                titre=titre,
                texte_de_remplacement=texte_de_remplacement,
                series=series,
                axes=axes,
                sous_titre=sous_titre,
                theme=theme,
            )
        )

    # --------------------------------------------------------------- logigrammes

    @mcp.tool()
    @guarded(runtime, "figure_flow")
    async def figure_flow(
        figure_id: Annotated[
            str, Field(description="Nom court de la figure. Rappeler le meme la remplace.")
        ],
        titre: Annotated[str, Field(description="Titre affiche sur le schema.")],
        texte_de_remplacement: Annotated[
            str,
            Field(
                description=(
                    "OBLIGATOIRE. Ce que le schema montre, pour un lecteur d'ecran. "
                    "Decris le processus, pas l'image."
                )
            ),
        ],
        noeuds: Annotated[
            list[dict[str, Any]],
            Field(
                description=(
                    "Les etapes : [{'id': 'e1', 'type': 'action', 'libelle': '...', "
                    "'couloir': '...'}]. Les types viennent du catalogue ferme "
                    "(figure_catalog). `couloir` est facultatif, mais si un noeud en "
                    "porte un, tous doivent en porter un."
                )
            ),
        ],
        aretes: Annotated[
            list[dict[str, Any]],
            Field(
                description=(
                    "Les liaisons : [{'de': 'e1', 'vers': 'e2', 'libelle': 'oui', "
                    "'retour': false}]. Une arete qui revient en arriere DOIT porter "
                    "'retour': true."
                )
            ),
        ],
        run_id: Annotated[
            str, Field(description="Execution existante. Vide = en ouvrir une.")
        ] = "",
        sens: Annotated[
            str, Field(description="haut_bas (defaut) ou gauche_droite.")
        ] = "haut_bas",
        sous_titre: Annotated[str, Field(description="Ligne sous le titre.")] = "",
        theme: Annotated[str, Field(description="auto, clair ou sombre.")] = "",
    ) -> dict[str, Any]:
        """Dessine un logigramme dans le temporaire. Aucune fenetre.

        **La disposition est calculee, jamais fournie.** Il n'existe aucun
        parametre de coordonnee : rangs, ordre et routage se deduisent du graphe.
        Placer les boites a la main produirait des chevauchements que rien ne
        signale -- et un schema illisible ressemble a un schema lisible tant
        qu'on ne l'ouvre pas.

        Trois refus a connaitre plutot qu'a decouvrir :

        * une arete qui **remonte sans porter `'retour': true`** : le cycle est
          nomme. Un logigramme qui boucle est normal ; un logigramme qui boucle
          sans le dire n'a pas d'ordre a suivre ;
        * une **branche de decision sans `libelle`** : deviner laquelle est
          « oui » n'est pas le role de ce module ;
        * un **identifiant inconnu** dans une arete : les identifiants reels sont
          listes. Jamais de rapprochement au plus proche.

        Le reste est rapporte sans bloquer, et **se lit** : decision a une seule
        issue, noeud inatteignable, noeud sans sortie. Cite aussi `croisements` --
        le barycentre reduit, il ne supprime pas.

        Le contenu du schema est **redige par toi**, et la lignee le dit noir sur
        blanc. C'est honnete pour un logigramme ; ce ne le serait pas pour des
        nombres, et c'est pourquoi `figure_chart` a d'autres regles.
        """
        return await asyncio.to_thread(
            lambda: runtime.graphics().build_flow(
                run_id=run_id,
                figure_id=figure_id,
                titre=titre,
                texte_de_remplacement=texte_de_remplacement,
                noeuds=noeuds,
                aretes=aretes,
                sens=sens,
                sous_titre=sous_titre,
                theme=theme,
            )
        )

    # --------------------------------------------------------------------- frises

    @mcp.tool()
    @guarded(runtime, "figure_timeline")
    async def figure_timeline(
        figure_id: Annotated[
            str, Field(description="Nom court de la figure. Rappeler le meme la remplace.")
        ],
        titre: Annotated[str, Field(description="Titre affiche sur la frise.")],
        texte_de_remplacement: Annotated[
            str,
            Field(
                description=(
                    "OBLIGATOIRE. Ce que la frise montre, pour un lecteur d'ecran. "
                    "Decris la chronologie, pas l'image."
                )
            ),
        ],
        evenements: Annotated[
            list[dict[str, Any]],
            Field(
                description=(
                    "[{'date': '2026-03-14', 'titre': '...', 'description': '...', "
                    "'fin': '2026-06', 'categorie': '...', 'source': '...'}]. Les dates "
                    "sont en ISO 8601 : AAAA, AAAA-MM ou AAAA-MM-JJ. `fin` fait une "
                    "periode, `source` est facultative mais comptee."
                )
            ),
        ],
        run_id: Annotated[
            str, Field(description="Execution existante. Vide = en ouvrir une.")
        ] = "",
        echelle: Annotated[
            str,
            Field(
                description=(
                    "reguliere (defaut, axe proportionnel a la duree) ou par_evenement "
                    "(espacement regulier -- ce n'est plus un axe du temps)."
                )
            ),
        ] = "reguliere",
        sous_titre: Annotated[str, Field(description="Ligne sous le titre.")] = "",
        theme: Annotated[str, Field(description="auto, clair ou sombre.")] = "",
    ) -> dict[str, Any]:
        """Dessine une frise chronologique dans le temporaire. Aucune fenetre.

        **Les dates sont en ISO 8601, et rien d'autre.** `1943` reste `1943` : il
        ne devient pas un 1er janvier, et la frise l'affiche tel quel. Une date en
        clair est refusee en listant les formes acceptees -- `03/04` est le 3
        avril ici et le 4 mars ailleurs, et une frise dont les mois sont permutes
        reste parfaitement credible.

        **L'axe est proportionnel a la duree, ou il n'est plus un axe du temps.**
        Quand les evenements se pressent, l'outil le dit plutot que de comprimer.
        `echelle='par_evenement'` reste possible : elle les espace regulierement,
        et la figure porte alors la mention en clair. Cite-la aussi a
        l'utilisateur -- c'est le meme mensonge qu'un axe tronque.

        `sans_source` compte les evenements sans provenance. Ce n'est pas un
        refus -- une chronologie de projet interne n'a pas de bibliographie --
        mais **une frise dont ce compte n'est pas nul ne se presente pas comme
        sourcee**.
        """
        return await asyncio.to_thread(
            lambda: runtime.graphics().build_timeline(
                run_id=run_id,
                figure_id=figure_id,
                titre=titre,
                texte_de_remplacement=texte_de_remplacement,
                evenements=evenements,
                echelle=echelle,
                sous_titre=sous_titre,
                theme=theme,
            )
        )

    # -------------------------------------------------------------------- figures

    @mcp.tool()
    @guarded(runtime, "figure_list")
    async def figure_list(
        run_id: Annotated[str, Field(description="Execution dont on liste les figures.")],
    ) -> dict[str, Any]:
        """Figures d'une execution : famille, titre, theme, rendu, avertissements.

        `rendue` dit si l'image existe. Elle conditionne l'export en `.png` :
        sans rendu prealable, `figure_export` refuse ce format plutot que
        d'ecrire un fichier vide -- et il le refuse **avant** la fenetre de
        validation, pas apres.

        Lis les `warnings` de chaque figure plutot que son seul titre : c'est la
        que vivent les debordements de texte, les compressions d'axe et tout ce
        qui rend une figure lisible ou trompeuse.
        """
        return await asyncio.to_thread(runtime.graphics().list_figures, run_id)

    @mcp.tool()
    @guarded(runtime, "figure_describe")
    async def figure_describe(
        run_id: Annotated[str, Field(description="Execution de la figure.")],
        figure_id: Annotated[str, Field(description="Identifiant rendu a la fabrication.")],
    ) -> dict[str, Any]:
        """Ce qu'une figure porte : lignee, valeurs saisies, rapport, artefacts.

        A lire **avant** de proposer un export. `literals` compte ce que tu as
        ecrit de ta main : c'est ce que l'utilisateur verra dans la fenetre, et
        c'est ce que le bloc sources grave dans la figure. Si le compte te
        surprend, c'est la figure qu'il faut refaire, pas la fenetre qu'il faut
        franchir.

        `rapport` porte les comptes qui rendent la figure verifiable -- points
        traces, valeurs manquantes, bornes calculees, debordements de texte. Cite
        ces nombres a l'utilisateur plutot que le nom de la methode.
        """
        return await asyncio.to_thread(
            runtime.graphics().describe_figure, run_id, figure_id
        )

    @mcp.tool()
    @guarded(runtime, "figure_render")
    async def figure_render(
        run_id: Annotated[str, Field(description="Execution de la figure.")],
        figure_id: Annotated[str, Field(description="Figure a rendre en image.")],
        largeur_px: Annotated[
            int, Field(description="Largeur de la fenetre de rendu. 0 = valeur par defaut.")
        ] = 0,
        hauteur_px: Annotated[
            int, Field(description="Hauteur de la fenetre de rendu. 0 = valeur par defaut.")
        ] = 0,
        echelle: Annotated[
            int,
            Field(
                description=(
                    "Facteur de resolution, 1 a 4. 2 convient a une diapositive. "
                    "0 = valeur par defaut."
                )
            ),
        ] = 0,
    ) -> dict[str, Any]:
        """Rend une figure en PNG dans le temporaire. **Aucune fenetre.**

        Rien de ce que produit le rendu n'appartient a l'utilisateur : l'image
        reste dans le temporaire, et c'est `figure_export` qui la depose chez
        lui. Le PNG est la **seule porte vers Word et PowerPoint** : le SVG y est
        refuse a l'insertion.

        Le navigateur employe est **dedie** : sans profil, sans cookie, sans
        etat de session, il ne navigue vers aucune URL et toutes ses routes
        reseau sont interceptees. Si `requetes_bloquees` n'est pas vide, la
        figure a tente de joindre quelque chose : dis-le, elle est peut-etre
        incomplete.

        Deux renseignements a reprendre plutot qu'a deviner :

        * `dimensions_pouces` regle `word_add_image(largeur_pouces=...)` et
          `plan (ajouter_image)` sans tatonner. Une figure calibree pour du 16/9 posee
          sur du 4/3 deborde ;
        * `debordements` passe ici du regime **estime** au regime **mesure** :
          c'est le seul moment ou un moteur de rendu existe. Un texte qui y
          figure deborde vraiment.

        Le PNG n'est **pas reproductible a l'octet** d'une machine a l'autre --
        les polices disponibles changent. La reference d'une figure reste son SVG
        ou son JSON.
        """
        return await runtime.graphics().render_figure(
            run_id,
            figure_id,
            largeur_px=largeur_px,
            hauteur_px=hauteur_px,
            echelle=echelle,
        )

    @mcp.tool()
    @guarded(runtime, "figure_export")
    async def figure_export(
        run_id: Annotated[str, Field(description="Execution dont on exporte des figures.")],
        outputs: Annotated[
            list[dict[str, str]],
            Field(
                description=(
                    "Les sorties, groupees : [{'figure_id': '...', 'path': "
                    "'dossier/nom.png'}]. Le format vient de l'extension. Plusieurs "
                    "fichiers dans un meme appel n'ouvrent QU'UNE fenetre."
                )
            ),
        ],
    ) -> dict[str, Any]:
        """Ecrit des figures dans le dossier autorise. **Validee, groupee.**

        Seul geste du module qui sorte du temporaire. **Groupe tes sorties** :
        quatre fenetres successives se valident sans etre lues, ce qui est pire
        que de ne pas demander.

        **Chaque format coute quelque chose**, et la fenetre l'affiche :
        `.html` pese ~3,5 Mo avec plotly.js integre mais s'ouvre sans reseau ;
        `.png` fige le texte et n'est pas reproductible a l'octet d'une machine a
        l'autre ; `.svg` est refuse a l'insertion par Word et PowerPoint ;
        `.json` n'est pas une image. Reprends ces reserves plutot que de les
        paraphraser.

        Chaque fichier part avec son **manifeste de lignee** (`<nom>.sources.md`
        et `<nom>.sources.json`), qui n'est pas desactivable. Le bloc sources
        grave dans la figure ne fait pas doublon : un PNG pose dans un diaporama
        perd son manifeste, et c'est alors la seule provenance qui lui reste.

        **L'execution n'est pas purgee** : un jeu de figures se produit en serie
        pour un meme document. Annonce-le, et appelle `figure_scratch_purge`
        quand le document est fini.
        """
        controleur = runtime.graphics()
        preview = await asyncio.to_thread(controleur.preview_export, run_id, outputs)
        decision = await approve_preview(runtime, KIND_GRAPHICS, preview)
        resultat = await asyncio.to_thread(controleur.apply_export, preview)
        return with_decision(resultat, decision)

    # ----------------------------------------------------------------- temporaire

    @mcp.tool()
    @guarded(runtime, "figure_scratch_list")
    async def figure_scratch_list(
        run_id: Annotated[
            str,
            Field(
                description=(
                    "Execution a detailler. Vide : la liste des executions vivantes."
                )
            ),
        ] = "",
    ) -> dict[str, Any]:
        """Contenu du temporaire des figures : executions, ou fichiers de l'une d'elles.

        Ces chemins sont **hors du dossier autorise** : ils ne se lisent ni avec
        `workspace_read_text`, ni avec les outils Office. Donne le chemin,
        l'utilisateur ouvre s'il veut.

        Contrairement a la cartographie, l'export ne purge pas l'execution : un
        jeu de figures se produit en serie pour un meme document. C'est donc ici
        qu'on voit ce qui reste, et `figure_scratch_purge` qui reprend la place
        avant la retention.
        """
        return await asyncio.to_thread(runtime.graphics().list_scratch, run_id)

    @mcp.tool()
    @guarded(runtime, "figure_scratch_purge")
    async def figure_scratch_purge(
        run_id: Annotated[str, Field(description="Execution a supprimer.")],
    ) -> dict[str, Any]:
        """Supprime une execution du temporaire. Aucune fenetre.

        Rien de ce qui vit la n'appartient a l'utilisateur : il n'y a donc rien a
        valider. Ne purge pas pour faire de la place sans qu'il l'ait demande --
        la retention s'en charge seule, et une figure deja exportee n'a plus
        besoin de son execution, mais les onze autres du meme document, si.
        """
        return await asyncio.to_thread(runtime.graphics().purge_scratch, run_id)


__all__ = ["register"]
