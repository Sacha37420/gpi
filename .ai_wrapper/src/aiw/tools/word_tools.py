"""Outils Word.

Meme regle que pour Excel : lectures libres, ecritures validees. L'apercu
presente a l'utilisateur est un **diff unifie** du texte du document, calcule en
appliquant reellement la modification a une copie en memoire.

Les outils se rangent en quatre familles, et l'ordre d'emploi compte :

1. **situer** -- `word_describe`, `word_outline`, `word_styles`, `word_sections`,
   `word_figures`. Sur un document long, c'est par la qu'on commence : le plan et
   le catalogue de styles tiennent en quelques dizaines de lignes la ou le texte
   en fait des milliers.
2. **lire** -- `word_read_body` (ordre reel du corps), `word_read_table` (un
   tableau, avec son propre defilement), `word_read` (les deux listes plates,
   conservee pour les documents courts).
3. **ecrire le contenu** -- paragraphes, tableaux, cellules, images, graphiques,
   figures reprises d'un autre document.
4. **ecrire la mise en forme** -- styles, mise en page, en-tetes et pieds,
   modeles. C'est la couche qui se maintient : une regle posee la vaut pour tout
   le document, y compris ce qui sera ecrit ensuite.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from pydantic import Field

from ..approval.types import KIND_WORD
from ..runtime import Runtime
from ._common import approve_preview, document_session_key, guarded, with_decision

_NO_APPROVAL = {"approved": True, "scope": "not_required", "backend": "policy"}


def register(mcp: Any, runtime: Runtime) -> None:
    async def approve(preview: Any) -> dict[str, Any]:
        if not runtime.config.word.require_approval_for_writes:
            return dict(_NO_APPROVAL)
        return await approve_preview(
            runtime, KIND_WORD, preview, session_key=document_session_key(preview)
        )

    async def edit(path: str, operation: str, params: dict[str, Any]) -> dict[str, Any]:
        controller = runtime.word()
        preview = await asyncio.to_thread(controller.preview_edit, path, operation, params)
        decision = await approve(preview)
        return with_decision(await asyncio.to_thread(controller.apply_edit, preview), decision)

    async def package_edit(
        path: str, operation: str, params: dict[str, Any]
    ) -> dict[str, Any]:
        """Operations qui touchent aux parties OOXML : styles, graphiques, modeles."""
        controller = runtime.word()
        preview = await asyncio.to_thread(
            controller.preview_package_edit, path, operation, params
        )
        decision = await approve(preview)
        return with_decision(
            await asyncio.to_thread(controller.apply_package_edit, preview), decision
        )

    # ---------------------------------------------------------------------- lectures

    @mcp.tool()
    @guarded(runtime, "word_describe")
    async def word_describe(
        path: Annotated[str, Field(description="Chemin .docx relatif au dossier autorise.")],
    ) -> dict[str, Any]:
        """Structure d'un document : nombre de paragraphes, tableaux, styles utilises."""
        return await asyncio.to_thread(runtime.word().describe, path)

    @mcp.tool()
    @guarded(runtime, "word_read")
    async def word_read(
        path: Annotated[str, Field(description="Chemin .docx relatif au dossier autorise.")],
        start: Annotated[int, Field(description="Index du premier paragraphe renvoye.", ge=0)] = 0,
        limit: Annotated[int, Field(description="Nombre de paragraphes renvoyes.", ge=1, le=1000)] = 200,
        table_start: Annotated[
            int,
            Field(
                description=(
                    "Index de la premiere ligne de tableau renvoyee. Pour la suite,"
                    " reprends la valeur de `next_row_offset`."
                ),
                ge=0,
            ),
        ] = 0,
        table_limit: Annotated[
            int, Field(description="Nombre de lignes de tableau renvoyees.", ge=1, le=500)
        ] = 50,
    ) -> dict[str, Any]:
        """Lit les paragraphes numerotes et les lignes des tableaux. Lecture seule.

        Les index renvoyes sont ceux qu'attendent word_insert_paragraph,
        word_replace_paragraph et word_delete_paragraph. Ils changent apres
        chaque insertion ou suppression : relis avant d'enchainer.

        **Les tableaux se lisent en plusieurs appels.** Quand `next_row_offset`
        n'est pas `null`, il reste des lignes : rappelle l'outil avec cette
        valeur en `table_start`. `rows` donne le total des le premier appel.
        Un document dont tout le contenu tient dans un tableau -- un CV, une
        fiche -- se lit ainsi entierement.
        """
        return await asyncio.to_thread(
            runtime.word().read, path, start, limit, table_start, table_limit
        )

    @mcp.tool()
    @guarded(runtime, "word_outline")
    async def word_outline(
        path: Annotated[str, Field(description="Chemin .docx relatif au dossier autorise.")],
    ) -> dict[str, Any]:
        """Plan du document : ses titres, leur niveau, leur position. Lecture seule.

        **A appeler en premier sur un document long.** Le plan situe le contenu
        sans le lire : quelques dizaines de lignes pour un rapport qui en compte
        des milliers. Il rend aussi les comptes (mots, paragraphes, tableaux,
        sauts de page) qui disent par quel bout prendre la suite.

        Deux numerotations, et elles ne servent pas a la meme chose : `bloc`
        situe dans le corps **tableaux compris**, `index_paragraphe` est celui
        qu'attendent word_insert_paragraph et word_replace_paragraph. Les deux
        changent apres toute insertion.

        Un plan vide n'est pas une panne : c'est un document sans structure de
        titres, et le dire est un resultat.
        """
        return await asyncio.to_thread(runtime.word().outline, path)

    @mcp.tool()
    @guarded(runtime, "word_read_body")
    async def word_read_body(
        path: Annotated[str, Field(description="Chemin .docx relatif au dossier autorise.")],
        start: Annotated[int, Field(description="Index du premier bloc renvoye.", ge=0)] = 0,
        limit: Annotated[int, Field(description="Nombre de blocs renvoyes.", ge=1, le=500)] = 100,
        table_rows: Annotated[
            int,
            Field(
                description=(
                    "Lignes d'apercu par tableau rencontre. 0 pour n'en montrer"
                    " aucune."
                ),
                ge=0,
                le=50,
            ),
        ] = 5,
    ) -> dict[str, Any]:
        """Corps du document **dans son ordre reel**, par tranches. Lecture seule.

        C'est ce que `word_read` ne dit pas : ou les tableaux s'intercalent entre
        les paragraphes. Un rapport dont un tableau separe deux sections se lit
        juste ici et faux ailleurs.

        Chaque tableau n'est montre que sur `table_rows` lignes : quarante
        tableaux entiers dans une seule reponse n'apprendraient rien. Pour en
        parcourir un, `word_read_table` a son propre defilement.

        Quand `bloc_suivant` n'est pas `null`, il reste du corps : rappelle
        l'outil avec cette valeur en `start`.
        """
        return await asyncio.to_thread(
            runtime.word().read_body, path, start, limit, table_rows
        )

    @mcp.tool()
    @guarded(runtime, "word_read_table")
    async def word_read_table(
        path: Annotated[str, Field(description="Chemin .docx relatif au dossier autorise.")],
        table: Annotated[
            int, Field(description="Index du tableau, donne par word_outline.", ge=0)
        ],
        start: Annotated[int, Field(description="Index de la premiere ligne lue.", ge=0)] = 0,
        limit: Annotated[int, Field(description="Nombre de lignes renvoyees.", ge=1, le=500)] = 50,
    ) -> dict[str, Any]:
        """Un tableau, une fenetre de lignes. Lecture seule.

        Le seul moyen de lire entierement un long tableau : contrairement a
        `word_read`, le defilement porte sur **ce** tableau et pas sur tous a la
        fois.

        Les cellules fusionnees repondent au meme emplacement et apparaissent
        donc repetees ; leur nombre est rendu dans `warnings` plutot que masque.
        Quand `ligne_suivante` n'est pas `null`, il reste des lignes.
        """
        return await asyncio.to_thread(runtime.word().read_table, path, table, start, limit)

    @mcp.tool()
    @guarded(runtime, "word_styles")
    async def word_styles(
        path: Annotated[str, Field(description="Chemin .docx relatif au dossier autorise.")],
        filtre: Annotated[
            str,
            Field(
                description=(
                    "'utiles' (defaut) : styles employes, styles de la galerie Word et"
                    " styles propres a ce document. 'tous' : les 160 declarations, dont"
                    " la plupart n'apparaissent nulle part dans Word."
                )
            ),
        ] = "utiles",
        nom: Annotated[
            str,
            Field(description="Nom ou identifiant d'un style precis. Vide = le catalogue."),
        ] = "",
    ) -> dict[str, Any]:
        """Catalogue des styles, theme et numerotations du document. Lecture seule.

        **A lire avant toute mise en forme.** Les trois viennent ensemble parce
        qu'ils ne se lisent pas separement : un style qui declare une police du
        theme n'a pas de police propre, et un style de liste n'a de puce que par
        la numerotation qu'il designe.

        Pour chaque style, deux vues cote a cote :

        - `defini` -- ce que ce style declare lui-meme ;
        - `effectif` -- ce qui s'applique reellement, apres remontee de
          `base_sur` jusqu'aux valeurs par defaut du document.

        Citer `effectif` seul ferait croire qu'un style porte des valeurs qu'il
        herite ; citer `defini` seul ferait croire qu'il n'en porte aucune.

        Le filtre par defaut n'est pas une troncature : un document Word declare
        ~160 styles dont la plupart n'apparaissent meme pas dans son interface.
        Le compte total et le nombre de styles ecartes sont toujours rendus.
        """
        return await asyncio.to_thread(runtime.word().styles, path, filtre, nom)

    @mcp.tool()
    @guarded(runtime, "word_sections")
    async def word_sections(
        path: Annotated[str, Field(description="Chemin .docx relatif au dossier autorise.")],
    ) -> dict[str, Any]:
        """Mise en page, en-tetes et pieds de chaque section. Lecture seule.

        Rend pour chaque section son format, son orientation, ses marges, ses
        colonnes, et le contenu de ses **six** emplacements d'en-tete et de pied
        -- courant, premiere page, pages paires -- avec les champs qu'ils portent.

        `herite_de_la_section_precedente` est le renseignement a lire : tant
        qu'il est vrai, ecrire dans cette section modifierait aussi la
        precedente.
        """
        return await asyncio.to_thread(runtime.word().sections, path)

    @mcp.tool()
    @guarded(runtime, "word_figures")
    async def word_figures(
        path: Annotated[str, Field(description="Chemin .docx relatif au dossier autorise.")],
    ) -> dict[str, Any]:
        """Inventaire de tout ce que le document affiche et qui n'est pas du texte.

        Lecture seule. Images, graphiques, SmartArt, modeles 3D, objets
        embarques, videos -- y compris ceux des en-tetes, des pieds et des notes,
        ou vit d'ordinaire le logo d'une charte.

        L'inventaire part des **relations** du document, pas de son XML : il est
        donc exhaustif, meme pour une figure que la passerelle ne sait pas
        interpreter. Une figure marquee `localisee: false` reste extractible
        sans etre copiable.

        `index` est la reference a donner a word_figure_extract et
        word_figure_copy ; il change des qu'une figure est ajoutee ou retiree.
        """
        return await asyncio.to_thread(runtime.word().figures, path)

    @mcp.tool()
    @guarded(runtime, "word_templates")
    async def word_templates() -> dict[str, Any]:
        """Modeles de mise en forme disponibles dans le dossier autorise. Lecture seule.

        Un modele porte la **couche de style** d'un document source -- styles,
        theme, numerotations, mise en page, en-tetes et pieds -- et jamais son
        texte. Il se capture avec `word_template_capture` depuis un document que
        l'utilisateur designe.
        """
        return await asyncio.to_thread(runtime.word().list_templates)

    # --------------------------------------------------------------------- ecritures

    @mcp.tool()
    @guarded(runtime, "word_create")
    async def word_create(
        path: Annotated[str, Field(description="Chemin .docx a creer, relatif au dossier autorise.")],
        title: Annotated[str, Field(description="Titre principal ajoute en tete. Vide = document nu.")] = "",
    ) -> dict[str, Any]:
        """Cree un document vide. **Demande une validation.** Ecrase le fichier existant.

        Le document produit est nu : styles par defaut, aucune image, aucune
        trame. Quand il s'agit de reprendre la presentation d'un document
        existant, c'est `word_copy` qu'il faut, pas cet outil.
        """
        controller = runtime.word()
        preview = await asyncio.to_thread(controller.preview_create, path, title)
        decision = await approve(preview)
        return with_decision(await asyncio.to_thread(controller.apply_create, preview), decision)

    @mcp.tool()
    @guarded(runtime, "word_copy")
    async def word_copy(
        source: Annotated[str, Field(description="Chemin .docx du modele a dupliquer.")],
        target: Annotated[str, Field(description="Chemin .docx a creer, relatif au dossier autorise.")],
    ) -> dict[str, Any]:
        """Duplique un document pour s'en servir de modele. **Demande une validation.**

        Tout est repris a l'identique : styles, images, trames de fond, bordures,
        largeurs de colonnes, en-tetes et pieds de page. Reecris ensuite le texte
        avec `word_set_cell` (cellules de tableau) ou `word_replace_paragraph`.

        C'est la seule facon d'obtenir une mise en forme identique a un original :
        `word_create` suivi de `word_add_table` ne produit qu'un tableau nu.
        Ecrase la destination si elle existe, apres sauvegarde.
        """
        controller = runtime.word()
        preview = await asyncio.to_thread(controller.preview_copy, source, target)
        decision = await approve(preview)
        return with_decision(await asyncio.to_thread(controller.apply_copy, preview), decision)

    @mcp.tool()
    @guarded(runtime, "word_append_paragraph")
    async def word_append_paragraph(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        text: Annotated[str, Field(description="Texte du paragraphe.")],
        style: Annotated[str, Field(description="Style Word, ex. 'Normal'. Vide = style par defaut.")] = "",
    ) -> dict[str, Any]:
        """Ajoute un paragraphe a la fin du document. **Demande une validation.**"""
        return await edit(path, "append_paragraph", {"text": text, "style": style or None})

    @mcp.tool()
    @guarded(runtime, "word_insert_paragraph")
    async def word_insert_paragraph(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        index: Annotated[int, Field(description="Le nouveau paragraphe prend cette position.", ge=0)],
        text: Annotated[str, Field(description="Texte du paragraphe.")],
        style: Annotated[str, Field(description="Style Word. Vide = style par defaut.")] = "",
    ) -> dict[str, Any]:
        """Insere un paragraphe a une position donnee. **Demande une validation.**"""
        return await edit(
            path, "insert_paragraph", {"index": index, "text": text, "style": style or None}
        )

    @mcp.tool()
    @guarded(runtime, "word_replace_paragraph")
    async def word_replace_paragraph(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        index: Annotated[int, Field(description="Index du paragraphe a remplacer (cf. word_read).", ge=0)],
        text: Annotated[str, Field(description="Nouveau texte.")],
    ) -> dict[str, Any]:
        """Remplace le texte d'un paragraphe. **Demande une validation.**

        La mise en forme du premier `run` est conservee ; les mises en forme
        partielles a l'interieur du paragraphe sont perdues.
        """
        return await edit(path, "replace_paragraph", {"index": index, "text": text})

    @mcp.tool()
    @guarded(runtime, "word_delete_paragraph")
    async def word_delete_paragraph(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        index: Annotated[int, Field(description="Index du paragraphe a supprimer.", ge=0)],
    ) -> dict[str, Any]:
        """Supprime un paragraphe. **Demande une validation**, qui affiche le texte supprime."""
        return await edit(path, "delete_paragraph", {"index": index})

    @mcp.tool()
    @guarded(runtime, "word_add_heading")
    async def word_add_heading(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        text: Annotated[str, Field(description="Texte du titre.")],
        level: Annotated[int, Field(description="0 = titre du document, 1 a 9 = niveaux.", ge=0, le=9)] = 1,
    ) -> dict[str, Any]:
        """Ajoute un titre a la fin du document. **Demande une validation.**"""
        return await edit(path, "add_heading", {"text": text, "level": level})

    @mcp.tool()
    @guarded(runtime, "word_add_table")
    async def word_add_table(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        rows: Annotated[
            list[list[str]],
            Field(description="Tableau 2D de textes ; la premiere ligne sert souvent d'en-tete."),
        ],
        style: Annotated[str, Field(description="Style de tableau Word. Vide = 'Table Grid'.")] = "",
    ) -> dict[str, Any]:
        """Ajoute un tableau a la fin du document. **Demande une validation.**

        Le tableau cree est nu (style 'Table Grid'). Pour obtenir la mise en
        forme d'un document existant -- trames, bordures, polices, largeurs --
        pars de `word_copy` puis reecris les cellules avec `word_set_cell`.
        """
        return await edit(path, "add_table", {"rows": rows, "style": style or None})

    @mcp.tool()
    @guarded(runtime, "word_set_cell")
    async def word_set_cell(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        table: Annotated[int, Field(description="Index du tableau, donne par word_read.", ge=0)],
        row: Annotated[int, Field(description="Index de la ligne, donne par word_read.", ge=0)],
        column: Annotated[int, Field(description="Index de la colonne, donne par word_read.", ge=0)],
        lines: Annotated[
            list[str],
            Field(
                description=(
                    "Contenu de la cellule, **un element par paragraphe**. Une chaine"
                    " vide produit un paragraphe vide."
                ),
                min_length=1,
            ),
        ],
    ) -> dict[str, Any]:
        """Remplace le contenu d'une cellule **en conservant sa mise en forme**. Validation requise.

        C'est l'outil a employer pour remplir un modele. La ligne `i` reprend la
        mise en forme du paragraphe `i` deja present dans la cellule ; au-dela,
        celle du dernier paragraphe non vide. Fournis donc les lignes dans le
        meme ordre que le modele : un intitule en gras suivi de puces reste un
        intitule en gras suivi de puces.

        La mise en forme de la cellule elle-meme -- trame de fond, bordures,
        marges, fusion -- n'est jamais touchee.

        Les cellules fusionnees repondent au meme emplacement : ecrire en
        colonne 0 suffit, inutile de repeter en colonne 1.
        """
        return await edit(
            path, "set_cell", {"table": table, "row": row, "column": column, "lines": lines}
        )

    @mcp.tool()
    @guarded(runtime, "word_copy_table_row")
    async def word_copy_table_row(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        table: Annotated[int, Field(description="Index du tableau, donne par word_read.", ge=0)],
        row: Annotated[int, Field(description="Index de la ligne a dupliquer.", ge=0)],
        position: Annotated[
            int,
            Field(
                description=(
                    "Position d'insertion. -1 (defaut) insere en fin de tableau."
                ),
                ge=-1,
            ),
        ] = -1,
    ) -> dict[str, Any]:
        """Insere une copie conforme d'une ligne de tableau. **Demande une validation.**

        La ligne inseree reprend la mise en forme de la ligne source -- trames,
        bordures, hauteur, polices -- puis se remplit avec `word_set_cell`.
        C'est la facon d'ajouter une rubrique a un modele sans le denaturer ;
        `word_add_table` ne saurait produire qu'une ligne nue.

        Les index de ligne changent apres l'insertion : relis avec word_read.
        """
        return await edit(
            path,
            "copy_table_row",
            {"table": table, "row": row, "position": None if position < 0 else position},
        )

    @mcp.tool()
    @guarded(runtime, "word_add_image")
    async def word_add_image(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        image_path: Annotated[
            str,
            Field(
                description=(
                    "Chemin de l'image dans le dossier autorise. Formats acceptes :"
                    " .png, .jpg, .jpeg, .gif, .bmp, .tif, .tiff, .emf, .wmf."
                )
            ),
        ],
        width_inches: Annotated[
            float,
            Field(description="Largeur en pouces. Hauteur mise a l'echelle automatiquement.", gt=0),
        ] = 6.0,
        height_inches: Annotated[
            float | None,
            Field(
                description=(
                    "Hauteur imposee, en pouces. Omise, elle suit la largeur."
                    " **Obligatoire pour un .emf ou un .wmf.**"
                ),
                gt=0,
            ),
        ] = None,
        index: Annotated[
            int | None,
            Field(
                description=(
                    "Index de bloc (cf. word_outline) avant lequel inserer l'image."
                    " Omis, l'image va en fin de document."
                ),
                ge=0,
            ),
        ] = None,
        alignement: Annotated[
            str,
            Field(description="gauche, centre, droite ou justifie. Vide = alignement herite."),
        ] = "",
        texte_de_remplacement: Annotated[
            str,
            Field(
                description=(
                    "Description de l'image pour les lecteurs d'ecran et l'export PDF"
                    " accessible. Fortement recommande."
                )
            ),
        ] = "",
    ) -> dict[str, Any]:
        """Insere une image dans son propre paragraphe. **Demande une validation.**

        Deux chemins d'insertion, et le resultat dit lequel a servi. Les formats
        dont la bibliotheque sait lire l'entete passent par elle et gardent leurs
        proportions natives. Les metafichiers `.emf` et `.wmf` passent par une
        injection OOXML directe -- Word les affiche parfaitement, mais leurs
        dimensions ne sont pas lisibles ici : il faut donc donner **largeur et
        hauteur**, plutot que de les inventer.

        Un `.svg`, un `.webp` ou un `.heic` est refuse a l'insertion : le type de
        contenu qu'Office attend pour eux n'a pas ete verifie, et un type faux
        produit un document ou l'image disparait a l'ouverture, sans message.
        Convertis-les en PNG. `office_capabilities` donne la liste complete de ce
        qui est possible et de ce qui ne l'est pas.
        """
        params: dict[str, Any] = {
            "image_path": image_path,
            "width_inches": width_inches,
            "alignement": alignement or None,
            "texte_de_remplacement": texte_de_remplacement,
        }
        if height_inches is not None:
            params["height_inches"] = height_inches
        if index is not None:
            params["index"] = index
        return await edit(path, "add_image", params)

    @mcp.tool()
    @guarded(runtime, "word_replace_text")
    async def word_replace_text(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        search: Annotated[str, Field(description="Texte cherche.")],
        replace: Annotated[str, Field(description="Texte de remplacement (peut etre vide).")],
        match_case: Annotated[bool, Field(description="Respecter la casse.")] = True,
    ) -> dict[str, Any]:
        """Remplace un texte partout dans le document, tableaux compris. **Demande une validation.**

        Le dialogue indique le nombre d'occurrences et, le cas echeant, les
        paragraphes dont la mise en forme interne sera aplatie.
        """
        return await edit(
            path,
            "replace_text",
            {"search": search, "replace": replace, "match_case": match_case},
        )

    # ------------------------------------------------------------------ mise en forme

    @mcp.tool()
    @guarded(runtime, "word_style_define")
    async def word_style_define(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        nom: Annotated[str, Field(description="Nom du style tel qu'il apparaitra dans Word.")],
        type: Annotated[  # noqa: A002 - le nom du parametre est celui du domaine
            str,
            Field(description="paragraphe, caractere, tableau ou numerotation."),
        ] = "paragraphe",
        base_sur: Annotated[
            str,
            Field(
                description=(
                    "Identifiant du style dont celui-ci herite, ex. 'Normal'."
                    " Vide = aucun heritage."
                )
            ),
        ] = "",
        style_suivant: Annotated[
            str,
            Field(description="Style applique au paragraphe suivant. Vide = le meme."),
        ] = "",
        police: Annotated[
            dict[str, Any] | None,
            Field(
                description=(
                    "Cles admises : nom, taille_pt, gras, italique, souligne,"
                    " couleur (hexadecimal, ex. '1F4E79'), majuscules."
                )
            ),
        ] = None,
        paragraphe: Annotated[
            dict[str, Any] | None,
            Field(
                description=(
                    "Cles admises : alignement (gauche/centre/droite/justifie),"
                    " retrait_gauche_cm, retrait_droite_cm, retrait_premiere_ligne_cm,"
                    " espace_avant_pt, espace_apres_pt, interligne (en lignes),"
                    " solidaire_du_suivant, saut_de_page_avant, niveau_plan, trame."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Cree ou modifie un style nomme du document. **Demande une validation.**

        **C'est l'outil de mise en forme a privilegier.** Un style se maintient :
        le modifier change tout ce qui le porte, y compris ce qui sera ecrit
        ensuite, et un changement de charte se fait alors en un geste. La mise en
        forme directe (`word_format`) fait l'inverse -- elle fige, et un document
        dont chaque paragraphe porte sa taille en dur ne se remet plus a la
        charte.

        Si le nom existe deja, le style est **modifie** : le dialogue le signale,
        parce que tout le texte qui le porte change alors d'apparence. Un style
        verrouille par le document est refuse plutot que force ; derive-le avec
        `base_sur`.

        `niveau_plan` (0 a 8) est ce qui fait apparaitre un style dans
        `word_outline` : un style nomme « Chapitre » sans niveau de plan reste
        invisible au plan.
        """
        return await package_edit(
            path,
            "style_define",
            {
                "nom": nom,
                "type": type,
                "base_sur": base_sur or None,
                "style_suivant": style_suivant or None,
                "police": dict(police or {}),
                "paragraphe": dict(paragraphe or {}),
            },
        )

    @mcp.tool()
    @guarded(runtime, "word_format")
    async def word_format(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        index: Annotated[
            int, Field(description="Index du paragraphe (cf. word_read ou word_outline).", ge=0)
        ],
        style: Annotated[
            str, Field(description="Style a appliquer. Vide = ne pas changer le style.")
        ] = "",
        police: Annotated[
            dict[str, Any] | None,
            Field(
                description=(
                    "Cles admises : nom, taille_pt, gras, italique, souligne, barre,"
                    " couleur, majuscules, petites_majuscules, surlignage."
                )
            ),
        ] = None,
        paragraphe: Annotated[
            dict[str, Any] | None,
            Field(
                description=(
                    "Cles admises : alignement, retrait_gauche_cm, retrait_droite_cm,"
                    " retrait_premiere_ligne_cm, espace_avant_pt, espace_apres_pt,"
                    " interligne, saut_de_page_avant, solidaire_du_suivant,"
                    " lignes_solidaires."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Met en forme **un** paragraphe et ses `run`. **Demande une validation.**

        A reserver aux exceptions. La mise en forme directe l'emporte sur le
        style et survit a un changement de charte : c'est utile pour un mot mis
        en evidence, nuisible pour une regle qui devrait valoir partout. Pour une
        regle, `word_style_define`.

        Appliquer un `style` seul est en revanche sans reserve : c'est le geste
        propre pour ranger un paragraphe sous la charte du document.
        """
        return await edit(
            path,
            "format_paragraph",
            {
                "index": index,
                "style": style or None,
                "police": dict(police or {}),
                "paragraphe": dict(paragraphe or {}),
            },
        )

    @mcp.tool()
    @guarded(runtime, "word_page_setup")
    async def word_page_setup(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        section: Annotated[int, Field(description="Index de la section (cf. word_sections).", ge=0)] = 0,
        format: Annotated[  # noqa: A002 - le nom du parametre est celui du domaine
            str, Field(description="A5, A4, A3, Letter, Legal ou Tabloid. Vide = inchange.")
        ] = "",
        orientation: Annotated[
            str, Field(description="portrait ou paysage. Vide = inchangee.")
        ] = "",
        largeur_cm: Annotated[
            float | None, Field(description="Largeur hors format normalise.", gt=0)
        ] = None,
        hauteur_cm: Annotated[
            float | None, Field(description="Hauteur hors format normalise.", gt=0)
        ] = None,
        marge_haut_cm: Annotated[float | None, Field(description="Marge haute.", ge=0)] = None,
        marge_bas_cm: Annotated[float | None, Field(description="Marge basse.", ge=0)] = None,
        marge_gauche_cm: Annotated[float | None, Field(description="Marge gauche.", ge=0)] = None,
        marge_droite_cm: Annotated[float | None, Field(description="Marge droite.", ge=0)] = None,
        colonnes: Annotated[
            int | None, Field(description="Nombre de colonnes de texte, 1 a 12.", ge=1, le=12)
        ] = None,
        premiere_page_differente: Annotated[
            bool | None,
            Field(
                description=(
                    "Active un en-tete et un pied propres a la premiere page."
                    " Necessaire avant d'y ecrire."
                )
            ),
        ] = None,
    ) -> dict[str, Any]:
        """Regle la mise en page d'une section. **Demande une validation.**

        `format` et `orientation` se combinent dans cet ordre : Word ne stocke
        pas une orientation mais une largeur et une hauteur, et poser un A4 apres
        etre passe en paysage remettrait le portrait.

        Un document a plusieurs sections ne se regle pas d'un coup : chaque
        section a sa propre mise en page, et c'est ce qui permet une annexe en
        paysage au milieu d'un rapport en portrait.
        """
        params: dict[str, Any] = {"section": section}
        for key, value in (
            ("format", format or None),
            ("orientation", orientation or None),
            ("largeur_cm", largeur_cm),
            ("hauteur_cm", hauteur_cm),
            ("marge_haut_cm", marge_haut_cm),
            ("marge_bas_cm", marge_bas_cm),
            ("marge_gauche_cm", marge_gauche_cm),
            ("marge_droite_cm", marge_droite_cm),
            ("colonnes", colonnes),
            ("premiere_page_differente", premiere_page_differente),
        ):
            if value is not None:
                params[key] = value
        return await edit(path, "section_setup", params)

    @mcp.tool()
    @guarded(runtime, "word_header_footer")
    async def word_header_footer(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        emplacement: Annotated[
            str,
            Field(
                description=(
                    "en_tete, en_tete_premiere_page, en_tete_pages_paires, pied,"
                    " pied_premiere_page ou pied_pages_paires."
                )
            ),
        ] = "pied",
        section: Annotated[int, Field(description="Index de la section.", ge=0)] = 0,
        gauche: Annotated[str, Field(description="Texte de la zone gauche.")] = "",
        centre: Annotated[str, Field(description="Texte de la zone centrale.")] = "",
        droite: Annotated[str, Field(description="Texte de la zone droite.")] = "",
        style: Annotated[
            str, Field(description="Style de paragraphe. Vide = celui deja en place.")
        ] = "",
    ) -> dict[str, Any]:
        """Ecrit un en-tete ou un pied en trois zones. **Demande une validation.**

        **Les jetons produisent de vrais champs Word**, que Word met a jour
        lui-meme : `{PAGE}` le numero de page, `{PAGES}` le nombre total,
        `{DATE}` la date, `{FICHIER}` le nom du fichier, `{TITRE}` le titre du
        document. Ecrire « 1 » a la place de `{PAGE}` donnerait « 1 » sur les
        deux cents pages.

        Les trois zones sont posees sur des taquets calcules depuis les marges
        reelles de la section : elles suivent un passage en paysage, ce que des
        espaces ne feraient pas.

        L'ecriture **rompt le lien** avec la section precedente, et le dialogue
        le dit : sans cela, ecrire dans la section 2 modifierait aussi la 1.
        Ecrire dans un emplacement de premiere page exige d'avoir active
        `premiere_page_differente` avec `word_page_setup`.
        """
        return await edit(
            path,
            "header_footer",
            {
                "section": section,
                "emplacement": emplacement,
                "gauche": gauche,
                "centre": centre,
                "droite": droite,
                "style": style or None,
            },
        )

    # ----------------------------------------------------------------------- figures

    @mcp.tool()
    @guarded(runtime, "word_add_chart")
    async def word_add_chart(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        categories: Annotated[
            list[Any],
            Field(description="Abscisses. Nombres pour un nuage, textes sinon.", min_length=1),
        ],
        series: Annotated[
            list[dict[str, Any]],
            Field(
                description=(
                    "Series, chacune `{\"nom\": ..., \"valeurs\": [...]}`. Toutes"
                    " doivent avoir autant de valeurs que de categories."
                ),
                min_length=1,
            ),
        ],
        type: Annotated[  # noqa: A002 - le nom du parametre est celui du domaine
            str,
            Field(
                description=(
                    "histogramme, histogramme_empile, barres, barres_empilees, lignes,"
                    " lignes_marqueurs, aires, aires_empilees, secteurs, anneau, radar,"
                    " radar_marqueurs, nuage, nuage_lignes."
                )
            ),
        ] = "histogramme",
        titre: Annotated[str, Field(description="Titre du graphique. Vide = aucun.")] = "",
        legende: Annotated[
            str, Field(description="bas, haut, gauche, droite. Vide = pas de legende.")
        ] = "bas",
        width_inches: Annotated[float, Field(description="Largeur en pouces.", gt=0)] = 6.0,
        height_inches: Annotated[float, Field(description="Hauteur en pouces.", gt=0)] = 3.5,
        index: Annotated[
            int | None,
            Field(description="Bloc avant lequel inserer. Omis = fin du document.", ge=0),
        ] = None,
    ) -> dict[str, Any]:
        """Insere un **vrai graphique**, pas une image. **Demande une validation.**

        Les donnees partent avec la figure, dans un petit classeur embarque :
        l'utilisateur peut rouvrir le graphique dans Word, corriger un chiffre et
        le voir se redessiner. Une capture d'ecran aurait la meme allure et ne
        serait plus modifiable -- la difference ne se voit qu'au moment ou
        quelqu'un essaie.

        Une serie plus courte que les categories est **refusee** : Office
        completerait par du vide, et la courbe s'arreterait au milieu sans que
        rien ne le dise. Un graphique en secteurs n'affiche qu'une serie, et le
        dialogue le signale plutot que de laisser les autres disparaitre.
        """
        return await package_edit(
            path,
            "add_chart",
            {
                "type": type,
                "categories": list(categories),
                "series": [dict(s) for s in series],
                "titre": titre,
                "legende": legende or None,
                "width_inches": width_inches,
                "height_inches": height_inches,
                "index": index,
            },
        )

    @mcp.tool()
    @guarded(runtime, "word_figure_copy")
    async def word_figure_copy(
        path: Annotated[str, Field(description="Document de destination (.docx).")],
        source: Annotated[
            str, Field(description="Document d'origine de la figure (.docx ou .pptx).")
        ],
        figure: Annotated[
            int,
            Field(
                description="Index de la figure dans l'inventaire du document source.",
                ge=0,
            ),
        ],
        width_inches: Annotated[
            float | None,
            Field(description="Largeur imposee. Omise = taille d'origine.", gt=0),
        ] = None,
        index: Annotated[
            int | None,
            Field(description="Bloc avant lequel inserer. Omis = fin du document.", ge=0),
        ] = None,
        texte_de_remplacement: Annotated[
            str, Field(description="Description accessible. Vide = celle de la figure source.")
        ] = "",
    ) -> dict[str, Any]:
        """Reprend une figure d'un autre document, **a l'identique**. Validation requise.

        C'est le seul chemin pour un graphique, un SmartArt, un modele 3D ou un
        SVG : la passerelle sait les **deplacer**, pas les fabriquer. Une figure
        moderne tient dans plusieurs parties liees par des identifiants propres a
        la version d'Office qui l'a ecrite ; les reconstituer produirait un
        document que Word ouvre en supprimant la figure, sans message. La copie,
        elle, reprend le sous-graphe reel -- la figure, ses donnees, ses styles --
        et n'invente rien.

        La source peut etre un `.pptx` : un graphique de presentation entre tel
        quel dans un document Word. Repere l'index avec l'inventaire du document
        source (`word_figures` ou `pptx_inspect (niveau figures)`).
        """
        params: dict[str, Any] = {
            "source": source,
            "figure": figure,
            "texte_de_remplacement": texte_de_remplacement,
        }
        if width_inches is not None:
            params["width_inches"] = width_inches
        if index is not None:
            params["index"] = index
        return await package_edit(path, "figure_copy", params)

    @mcp.tool()
    @guarded(runtime, "word_figure_extract")
    async def word_figure_extract(
        path: Annotated[str, Field(description="Chemin du document existant.")],
        figures: Annotated[
            list[int],
            Field(description="Index des figures a extraire (cf. word_figures).", min_length=1),
        ],
        dossier: Annotated[
            str, Field(description="Dossier de destination, relatif au dossier autorise.")
        ] = ".",
    ) -> dict[str, Any]:
        """Extrait des figures vers des fichiers. **Demande une validation.**

        Plusieurs figures en un seul appel : c'est **une** fenetre au lieu de
        huit. Le dialogue montre, pour chacune, son type, sa taille et le fichier
        qui sera ecrit.

        L'extraction fonctionne sur tout ce que l'inventaire trouve, y compris ce
        que la passerelle ne sait pas reinserer -- un SVG, un modele 3D. C'est le
        moyen de recuperer un logo de charte pour le confier a un autre outil.
        """
        controller = runtime.word()
        preview = await asyncio.to_thread(
            controller.preview_figure_extract, path, list(figures), dossier
        )
        decision = await approve(preview)
        return with_decision(
            await asyncio.to_thread(controller.apply_figure_extract, preview), decision
        )

    # ----------------------------------------------------------------------- modeles

    @mcp.tool()
    @guarded(runtime, "word_template_capture")
    async def word_template_capture(
        source: Annotated[
            str, Field(description="Document .docx dont on reprend la mise en forme.")
        ],
        nom: Annotated[str, Field(description="Nom donne au modele.")],
    ) -> dict[str, Any]:
        """Capture la couche de style d'un document existant. **Demande une validation.**

        Une charte graphique ne se redecrit pas : elle existe deja dans les
        documents de la maison. Ce que le modele reprend -- styles, theme,
        numerotations, mise en page, en-tetes et pieds, logos compris -- vient
        donc d'un document reel que l'utilisateur designe, jamais d'une
        description.

        Le texte du document source n'est **pas** repris : le modele est vide.
        Le dialogue montre ce qui sera conserve, theme et styles de galerie en
        tete.
        """
        controller = runtime.word()
        preview = await asyncio.to_thread(controller.preview_template_capture, source, nom)
        decision = await approve(preview)
        return with_decision(
            await asyncio.to_thread(controller.apply_template_capture, preview), decision
        )

    @mcp.tool()
    @guarded(runtime, "word_create_from_template")
    async def word_create_from_template(
        path: Annotated[str, Field(description="Chemin .docx a creer.")],
        modele: Annotated[str, Field(description="Nom du modele (cf. word_templates).")],
        titre: Annotated[str, Field(description="Titre ajoute en tete. Vide = document nu.")] = "",
    ) -> dict[str, Any]:
        """Cree un document deja a la charte. **Demande une validation.**

        A preferer a `word_create` des qu'un modele existe : le document produit
        porte les styles, le theme et les en-tetes du modele, et il ne reste qu'a
        ecrire le texte avec les styles nommes.
        """
        controller = runtime.word()
        preview = await asyncio.to_thread(
            controller.preview_create_from_template, path, modele, titre
        )
        decision = await approve(preview)
        return with_decision(
            await asyncio.to_thread(controller.apply_create_from_template, preview), decision
        )

    @mcp.tool()
    @guarded(runtime, "word_template_apply")
    async def word_template_apply(
        path: Annotated[str, Field(description="Document existant a remettre a la charte.")],
        modele: Annotated[str, Field(description="Nom du modele (cf. word_templates).")],
    ) -> dict[str, Any]:
        """Repose la couche de style d'un modele sur un document **qui a deja son texte**.

        **Demande une validation, et c'est la plus importante de la famille.**
        Un paragraphe qui porte un style present dans le modele prend son
        apparence ; un paragraphe dont le style est **absent du modele retombe
        silencieusement sur Normal**. Un document ressort donc aplati sans
        qu'aucune erreur n'ait ete levee.

        C'est pourquoi le dialogue affiche le **taux de recouvrement** -- combien
        des styles employes par le document existent dans le modele -- et nomme
        ceux qui manquent. Cite ce taux a l'utilisateur avant de proposer
        l'operation : c'est le seul chiffre qui dise si elle va reussir.
        """
        return await package_edit(path, "template_apply", {"modele": modele})
