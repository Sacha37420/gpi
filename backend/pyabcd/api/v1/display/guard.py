"""
Le gardien des templates d'affichage : la seule porte avant l'enregistrement.

**Où passe la frontière entre erreur et avertissement.** Elle n'est pas une
affaire de goût. Elle est tirée de ce que les deux renderers font réellement
d'une valeur absente ou fausse, constaté dans leur code :

*Erreur* — le rendu casse, ou la faute est certaine :

| Ce qui manque ou cloche | Ce que fait le frontend |
| --- | --- |
| `card` / `dashboard` absent | `getGridStyle()` lit `.grid_cols` sur `undefined` : la page plante |
| `position` absent ou incomplet | `sortElements()` lit `a.position.order` : la page plante |
| `parameters` absent (tableau de bord) | `resolveParams` rend `undefined`, puis `params.length` plante |
| `datasets` incomplet (radar, boîtes) | `el.datasets[key].show` plante |
| `category_colors` absent (camembert) | `colorMap[l]` plante |
| `auto_pattern` incompilable | `new RegExp(pattern)` lève |
| `type` inconnu | l'élément rend un bloc vide qui occupe quand même sa place |
| `admin.xxx` hors des neuf clés | affiche « Non renseigné » sans rien signaler |
| `{{truc}}` sans entrée dans `fields` | s'affiche littéralement à l'écran |
| identifiants dupliqués | deux graphiques visent la même `id` DOM, le second se perd |
| HTML exécutable | part dans `bypassSecurityTrustHtml` |

*Avertissement* — le rendu tient, mais le résultat n'est probablement pas
celui voulu : débordement de grille, zone de fond hors de l'échelle, colonne
inconnue, placeholder déclaré mais inemployé, couleur de catégorie orpheline.

**Pourquoi une colonne inconnue n'est qu'un avertissement.** Un template
appartient à un groupe, et les bâtiments d'un groupe relèvent de plusieurs
*kinds*. Une colonne existant pour le kind 3 est absente du kind 7 : refuser
un champ inconnu casserait tout template multi-kind légitime. Le renderer, lui,
affiche « Non renseigné » — ce qui est le comportement correct.

**Principe général.** Le gardien ne refuse que ce sur quoi le renderer casse
réellement, ou ce qui est une faute sans lecture possible. Il ne refuse jamais
ce que le frontend sait absorber : un gardien plus sévère que son renderer
empêche d'enregistrer des templates qui fonctionnent.

**Le troisième template, la page carte** (`verifier_page_carte`), suit la même
règle appliquée à un autre renderer. Y sont des *erreurs* : un `admin.` dans
une bulle — la page carte ne charge pas les données administratives, donc ce
champ n'afficherait jamais rien —, un `$` qui n'est ni un identifiant du
triplet ni l'un des deux champs spéciaux (`$parametre`, `$valeur`), deux
catégories de même nom, et une carte rangée dans deux catégories, qui
apparaîtrait deux fois dans la liste. Y sont des *avertissements* : un fond
inconnu (il a pu être supprimé depuis), une catégorie vide, deux catégories de
même ordre, et une infobulle de survol trop longue pour rester lisible.

**Le bloc `lcz_cerema`** suit la même règle, et elle y tranche deux cas qui
seraient autrement silencieux. Sont des *erreurs* : un libellé qui reprend le
nom d'un fond enregistré — les deux occuperaient la même ligne de la liste, et
c'est le fond importé qui deviendrait injoignable —, et deux coefficients pour
la même classe de LCZ, qui s'ajouteraient au lieu de se remplacer. Sont des
*avertissements* tous les manques d'un calcul en cours d'écriture (pas de
colonne, rayon nul, coefficients tous nuls, adresse absente) : la page carte
refuse d'appliquer un calcul incomplet, de sorte que rien ne casse, et un
formulaire à moitié rempli doit pouvoir s'enregistrer.

**Les éléments de module** (préfixes `pr_` et `bt_`) suivent la même règle,
appliquée à des données qui ne viennent pas du parc. Leurs énumérations étant
fermées par le schéma, il ne reste ici que ce qu'un schéma ne sait pas dire, et
cela se répartit en deux familles :

*Erreur* — un type de compteur qui n'a pas la forme d'un type de compteur
(minuscules, chiffres, soulignés) : il ne peut correspondre à aucun compteur
enregistré, et l'élément resterait vide pour toujours, ce qui se lit comme
« ce bâtiment n'a pas de compteur ».

*Avertissement* — les **incohérences entre deux réglages chacun légal**, qui
sont la faute propre à ces éléments : des indicateurs IPMVP demandés sans
détail par compteur (une somme de compteurs n'a pas de R²), des courbes
choisies sur un affichage en tuiles, une coloration de parois sur la vue de
l'environnement, un recoupement par le contrôle qualité non demandé sur une
distribution de gains, des catégories de note (seuils 1,5 / 2,5 / 3,5)
appliquées à des kWh. Ce dernier cas est le plus dangereux depuis que les
colonnes réservées sont ouvertes au tableau de bord : il range tout le parc
dans une seule catégorie et le tableau a l'air juste.

Un avertissement **de template entier** s'y ajoute, parce qu'il ne se voit pas
élément par élément : deux éléments de relevés dont un seul demande le brut
font partir le brut pour les deux, le volume étant fusionné au plus large par
`capacites`.

**Un défaut du renderer que ce gardien ne peut pas corriger.** Dans
`resolveHtml` (identity-card.component.ts), la valeur d'un champ n'est échappée
que si le `fallback` de ce champ ne contient pas de `<` :

    const isHtmlFallback = fieldRef.fallback?.includes('<');
    value = isHtmlFallback ? value : escapeHtml(value);

Or le template par défaut emploie `<em>Non renseigné</em>` comme fallback des
huit données administratives : leurs valeurs sont donc injectées **sans
échappement**, et ces valeurs-là viennent d'un import ou d'un formulaire, pas
d'un administrateur. Le gardien n'avertit pas sur ce cas — le template est
correct, c'est le renderer qui l'est moins, et avertir ici reviendrait à
signaler huit fausses fautes sur le template par défaut. La correction tient en
deux lignes au bon endroit : échapper toujours la valeur, et traiter le
fallback comme du HTML séparément.
"""

import json
import re

from ..albert.json_guard import validate
from .capacites import BLOCS_CARTE, BLOCS_TABLEAU
from .html_safe import verifier_html
from .donnees_batiments import verifier_donnees
from .regles_carto import verifier_regles
from .schemas import (
    CARTE_SCHEMA,
    CATEGORIES_STATISTIQUES,
    CHAMPS_ADMIN,
    CHAMPS_CARTE_SPECIAUX,
    CHAMPS_CLASSE,
    CHAMPS_INDICATEUR,
    CHAMPS_TRIPLET,
    ELEMENTS_CARTE,
    ELEMENTS_TABLEAU,
    MAX_SURVOL,
    PAGE_CARTE_SCHEMA,
    PLACEHOLDERS_PAR_METHODE,
    PLACEHOLDERS_RAPPORT,
    RAPPORT_SCHEMA,
    SECTIONS_RAPPORT,
    TABLEAU_SCHEMA,
)

#: Taille maximale du template sérialisé. Généreuse : il s'agit d'arrêter
#: l'accident — un document collé dans le champ JSON brut de l'éditeur — pas de
#: brider la mise en forme. La colonne est un TEXT sans borne, et ce template
#: est transmis à chaque ouverture de fiche.
MAX_OCTETS = 512 * 1024

#: Un placeholder tel que `resolveHtml` le remplace : la substitution est un
#: `split().join()` littéral, donc la forme doit être exactement celle-ci.
_PLACEHOLDER = re.compile(r"\{\{[^{}]{0,120}\}\}")

#: Constructions acceptées par le module `re` de Python et refusées par
#: `new RegExp` en JavaScript. Le motif est compilé ici mais exécuté là-bas :
#: un motif qui ne compile qu'ici passerait le gardien et planterait la page.
_CONSTRUCTIONS_PYTHON_SEULES = (
    ("(?P<", "groupe nommé à la façon de Python ; JavaScript écrit « (?<nom> »"),
    ("(?P=", "renvoi à un groupe nommé, inconnu de JavaScript"),
    ("(?#", "commentaire dans un motif, inconnu de JavaScript"),
    (r"\A", "ancre \\A ; JavaScript écrit « ^ »"),
    (r"\Z", "ancre \\Z ; JavaScript écrit « $ »"),
    (r"(?i)", "drapeau en ligne ; le frontend impose déjà l'insensibilité à la casse"),
)

#: Identifiant conseillé. Hors de cette forme, l'identifiant reste employable —
#: `getElementById` accepte n'importe quelle chaîne — mais il finit dans une
#: `id` du DOM, où les espaces et la ponctuation gênent toute inspection.
_ID_CONSEILLE = re.compile(r"^[A-Za-z0-9_-]+$")

#: Forme d'un type de compteur. **Miroir** de `_METER_TYPE_RE`
#: (`endpoints/real_performances/rp_import_prepare.py`), qui est le code qui
#: décide réellement ce qu'un import accepte. Hors de cette forme, le type ne
#: peut correspondre à aucun compteur enregistré : l'élément resterait vide
#: pour toujours, ce qui se lit comme « ce bâtiment n'a pas de compteur ».
#: `json_guard` ignorant `pattern`, le contrôle est ici.
_TYPE_COMPTEUR = re.compile(r"^[a-z0-9_]{1,50}$")


# ── Portes publiques ─────────────────────────────────────────────────────────


def verifier_carte(template, *, colonnes=None):
    """Vérifie un template de carte d'identité.

    `colonnes` : noms de colonnes connus du groupe, si on les a. Sert
    uniquement à signaler un champ qui n'y figure pas, **en avertissement**.

    Renvoie `(erreurs, avertissements)`, deux listes de chaînes préfixées du
    chemin JSON du fautif. `erreurs` vide = enregistrable.
    """
    erreurs, avertissements = _verifier(
        template,
        schema=CARTE_SCHEMA,
        elements_par_type=ELEMENTS_CARTE,
        cle_grille="card",
        verif_element=_verifier_element_carte,
        colonnes=colonnes,
    )
    return erreurs, avertissements + _verifier_volume_des_releves(template)


def verifier_page_carte(template, *, colonnes=None, cartes=None, sources=None):
    """Vérifie un template de page carte géographique.

    `colonnes` : noms de colonnes connus du groupe, pour n'avertir que sur un
    champ vraiment introuvable. `cartes` : noms des **cartes de la liste** —
    une par règle, sous son nom (`regles_carto.noms_des_cartes`) —, que le
    sommaire range ; même régime : une carte inconnue est un **avertissement**,
    parce qu'une règle peut être ajoutée ou retirée après l'écriture du
    sommaire, et qu'un sommaire qui refuse de s'enregistrer pour autant serait
    intenable. `sources` : noms des fonds enregistrés (`/v1/maplist`), que les
    règles lisent.

    Mêmes conventions que `verifier_carte` : `(erreurs, avertissements)`,
    `erreurs` vide = enregistrable.
    """
    if not isinstance(template, dict):
        recu = type(template).__name__
        return [f"$ : un template doit être un objet JSON, reçu {recu}"], []

    trop_gros = _verifier_taille(template)
    if trop_gros:
        return trop_gros, []

    erreurs = validate(template, PAGE_CARTE_SCHEMA)
    avertissements = []

    for clef, obligatoire in (("bulle_clic", True), ("bulle_survol", False)):
        bulle = template.get(clef)
        if bulle is None:
            if not obligatoire:
                # Pas de bulle de survol : c'est l'état actuel de la page, où
                # seul le clic ouvre quelque chose. Rien à signaler.
                continue
            # L'absence est déjà dite par le schéma (`required`).
            continue
        if not isinstance(bulle, dict):
            continue
        e, a = _verifier_contenu_html(
            bulle.get("content"), bulle.get("fields"), f"$.{clef}",
            colonnes, _verifier_champ_carte,
        )
        erreurs += e
        avertissements += a
        avertissements += _verifier_bulle(bulle, clef)

    erreurs_lcz, avert_lcz = _verifier_lcz(template, colonnes, cartes)
    erreurs += erreurs_lcz
    avertissements += avert_lcz

    erreurs_regles, avert_regles = verifier_regles(template, colonnes=colonnes, cartes=sources)
    erreurs += erreurs_regles
    avertissements += avert_regles

    erreurs_donnees, avert_donnees = verifier_donnees(template, colonnes=colonnes)
    erreurs += erreurs_donnees
    avertissements += avert_donnees

    # Les LCZ occupent une ligne de la même liste déroulante : une catégorie
    # peut les ranger, et il ne faut donc pas avertir que ce « fond » est
    # inconnu du catalogue — il l'est par construction.
    erreurs_cat, avert_cat = _verifier_categories(
        template, fonds_connus(template, cartes)
    )
    return erreurs + erreurs_cat, avertissements + avert_cat


def verifier_tableau(template, *, colonnes=None):
    """Vérifie un template de tableau de bord statistique.

    Mêmes conventions que `verifier_carte`.
    """
    erreurs, avertissements = _verifier(
        template,
        schema=TABLEAU_SCHEMA,
        elements_par_type=ELEMENTS_TABLEAU,
        cle_grille="dashboard",
        verif_element=_verifier_element_tableau,
        colonnes=colonnes,
    )

    if isinstance(template, dict):
        avertissements += _verifier_kind_parameters(template.get("kind_parameters"))

    return erreurs, avertissements


def verifier_rapport(plan, *, elements_tableau=None, kinds=None, colonnes=None):
    """Vérifie un plan de rapport de parc.

    `elements_tableau` : les éléments du `globaltemplate` du groupe, soit en
    dictionnaire `{identifiant: élément}`, soit en simple liste
    d'identifiants. **Le dictionnaire en dit plus** : il permet d'avertir qu'un
    élément à liste explicite de paramètres est reproduit par méthode. `None`
    vaut « liste inconnue » et fait taire ce contrôle, comme pour `colonnes` —
    un groupe qui n'a pas encore de tableau de bord doit pouvoir enregistrer un
    plan.

    `kinds` : les kind_ids des méthodes du groupe. `-1` reste **toujours**
    admis : c'est la vue « toutes les méthodes », celle des indicateurs finaux,
    et elle n'est le kind d'aucune méthode.

    `colonnes` : noms d'affichage connus du groupe, pour n'avertir que sur un
    indicateur vraiment introuvable dans un placeholder.

    Mêmes conventions que `verifier_carte` : `(erreurs, avertissements)`,
    `erreurs` vide = enregistrable.

    **Où passe ici la frontière entre erreur et avertissement.** Même règle que
    pour les trois autres templates — ce sur quoi le rendu casse, ou ce qui est
    une faute sans lecture possible :

    | Ce qui cloche | Ce qu'il advient au rendu |
    | --- | --- |
    | identifiant de section dupliqué | le sommaire et l'export visent la section par son identifiant : la seconde est injoignable |
    | identifiant hors `[A-Za-z0-9_-]` | l'export fait `querySelector('#…')`, qui **lève** sur un sélecteur invalide |
    | élément cité absent du tableau de bord | il ne serait jamais dessiné, et un plan ne définit aucun élément |
    | `kind_id` hors du groupe | le chapitre resterait vide pour toujours |
    | placeholder hors vocabulaire | il ne se résoudrait sur rien : un trou dans un document qui a l'air vérifié |
    | `fiches.nombre` au-delà du plafond | l'export mettrait des minutes sans le dire (dit par le schéma) |

    Avertissements : une section sans entrée, une source de fiches qui ne
    désigne rien, un élément à liste explicite reproduit par méthode, et un
    texte portant un **nombre hors placeholder**. Ce dernier mérite son régime :
    un refus serait trop raide — une date, « trois priorités » sont légitimes —
    mais le silence laisserait entrer un chiffre inventé dans un document qui a
    l'air vérifié. C'est le seul garde-fou contre un agent qui calculerait.
    """
    if not isinstance(plan, dict):
        recu = type(plan).__name__
        return [f"$ : un plan de rapport doit être un objet JSON, reçu {recu}"], []

    trop_gros = _verifier_taille(plan)
    if trop_gros:
        return trop_gros, []

    erreurs = validate(plan, RAPPORT_SCHEMA)
    avertissements = []

    identifiants = _identifiants_d_elements(elements_tableau)
    kinds_connus = None
    if kinds is not None:
        kinds_connus = {k for k in kinds if isinstance(k, int) and not isinstance(k, bool)}

    declarees = plan.get("chapitres_par_methode")
    if isinstance(declarees, list):
        for rang, kind_id in enumerate(declarees):
            if isinstance(kind_id, int) and not _kind_admis(kind_id, kinds_connus):
                erreurs.append(
                    f"$.chapitres_par_methode[{rang}] : la méthode {kind_id} n'est pas "
                    "une méthode de ce groupe ; son chapitre resterait vide"
                )

    for chemin, texte in _textes_de_l_enveloppe(plan):
        e, a = _verifier_texte_de_rapport(texte, chemin, methode=False, colonnes=colonnes)
        erreurs += e
        avertissements += a

    sections = plan.get("sections")
    if not isinstance(sections, list):
        # L'absence de `sections` est déjà dite par le schéma.
        return erreurs, avertissements
    if not sections:
        avertissements.append("$.sections : aucune section, le rapport serait vide")

    vus = {}
    for index, section in enumerate(sections):
        chemin = f"$.sections[{index}]"

        if not isinstance(section, dict):
            erreurs.append(f"{chemin} : une section doit être un objet JSON")
            continue

        type_section = section.get("type")
        forme = SECTIONS_RAPPORT.get(type_section)
        if forme is None:
            # Le type inconnu est déjà dit par l'énumération de l'enveloppe ;
            # inspecter une section dont on ignore la forme n'ajouterait que du
            # bruit.
            continue
        erreurs += validate(section, forme, path=chemin)

        erreurs += _verifier_identifiant_de_section(section, chemin, vus, index)

        # `{{methode.nom}}` n'est résoluble que là où UNE méthode est en cours :
        # un chapitre répété, ou un chapitre fixé sur une méthode précise. Pas
        # sous `kind_id: -1`, qui est la vue toutes méthodes.
        kind_id = section.get("kind_id")
        methode = type_section == "chapitre" and (
            kind_id == "chaque" or (isinstance(kind_id, int) and kind_id >= 0)
        )

        e, a = _verifier_texte_de_rapport(
            section.get("titre"), f"{chemin}.titre", methode=methode, colonnes=colonnes
        )
        erreurs += e
        avertissements += a

        if type_section == "texte":
            e, a = _verifier_texte_de_rapport(
                section.get("contenu"), f"{chemin}.contenu",
                methode=False, colonnes=colonnes,
            )
            erreurs += e
            avertissements += a

        elif type_section in ("chapitre", "modules"):
            erreurs += _verifier_elements_cites(section, chemin, identifiants)
            avertissements += _avertir_liste_vide(section, chemin, "elements")
            if kind_id == "chaque":
                avertissements += _avertir_parametres_explicites(
                    section, chemin, elements_tableau
                )
            if type_section == "chapitre" and isinstance(kind_id, int):
                if not _kind_admis(kind_id, kinds_connus):
                    erreurs.append(
                        f"{chemin}.kind_id : la méthode {kind_id} n'est pas une méthode "
                        "de ce groupe ; ce chapitre resterait vide"
                    )

        elif type_section == "synthese":
            avertissements += _avertir_liste_vide(section, chemin, "montrer")
            if not isinstance(plan.get("croisement"), dict):
                avertissements.append(
                    f"{chemin} : une synthèse alors que le plan ne demande aucun "
                    "croisement — il n'y aura ni classes ni classement à montrer"
                )

        elif type_section == "fiches":
            avertissements += _avertir_fiches(section, chemin, plan)

    return erreurs, avertissements


# ── Charpente commune ────────────────────────────────────────────────────────


def _verifier(template, *, schema, elements_par_type, cle_grille, verif_element, colonnes):
    erreurs = []
    avertissements = []

    if not isinstance(template, dict):
        recu = type(template).__name__
        return (
            [f"$ : un template doit être un objet JSON, reçu {recu}"],
            [],
        )

    trop_gros = _verifier_taille(template)
    if trop_gros:
        return trop_gros, []

    # Passe structurelle. Elle couvre les propriétés requises, les types, les
    # listes fermées et les clés non prévues.
    erreurs += validate(template, schema)

    elements = template.get("elements")
    if not isinstance(elements, list):
        # L'absence d'`elements` est déjà signalée par le schéma ; inutile
        # d'essayer d'inspecter ce qui n'est pas une liste.
        return erreurs, avertissements

    if not elements:
        avertissements.append("$.elements : aucun élément, la page s'affichera vide")

    grille = template.get(cle_grille)
    colonnes_grille = grille.get("grid_cols") if isinstance(grille, dict) else None

    vus = {}
    for index, element in enumerate(elements):
        chemin = f"$.elements[{index}]"

        if not isinstance(element, dict):
            erreurs.append(f"{chemin} : un élément doit être un objet JSON")
            continue

        # Répartition par `type` plutôt qu'un grand `anyOf` : c'est ce qui
        # permet de nommer la propriété fautive au lieu de dire seulement que
        # l'élément ne correspond à aucune forme connue.
        type_element = element.get("type")
        schema_element = elements_par_type.get(type_element)
        if schema_element is None:
            erreurs.append(
                f"{chemin}.type : « {type_element} » inconnu ; "
                f"attendu l'un de {', '.join(sorted(elements_par_type))}"
            )
            continue

        erreurs += validate(element, schema_element, chemin)

        identifiant = element.get("id")
        if isinstance(identifiant, str):
            if identifiant in vus:
                erreurs.append(
                    f"{chemin}.id : « {identifiant} » déjà porté par "
                    f"$.elements[{vus[identifiant]}] ; les identifiants servent "
                    "à nommer les conteneurs de graphiques dans le DOM"
                )
            else:
                vus[identifiant] = index
            if not _ID_CONSEILLE.match(identifiant):
                avertissements.append(
                    f"{chemin}.id : « {identifiant} » contient autre chose que "
                    "lettres, chiffres, tiret et souligné"
                )

        avertissements += _verifier_debordement(element, chemin, colonnes_grille)

        sous_erreurs, sous_avertissements = verif_element(element, chemin, colonnes)
        erreurs += sous_erreurs
        avertissements += sous_avertissements

    return erreurs, avertissements


def _verifier_taille(template):
    try:
        octets = len(json.dumps(template, ensure_ascii=False).encode("utf-8"))
    except (TypeError, ValueError) as erreur:
        return [f"$ : template non sérialisable en JSON ({erreur})"]
    if octets > MAX_OCTETS:
        return [
            f"$ : template de {octets // 1024} kio, au-delà des "
            f"{MAX_OCTETS // 1024} kio admis"
        ]
    return []


def _verifier_debordement(element, chemin, colonnes_grille):
    position = element.get("position")
    if not isinstance(position, dict) or not isinstance(colonnes_grille, int):
        return []

    col = position.get("col")
    span = position.get("col_span")
    if not isinstance(col, int) or not isinstance(span, int):
        return []
    if isinstance(col, bool) or isinstance(span, bool):
        return []

    fin = col + span - 1
    if fin > colonnes_grille:
        return [
            f"{chemin}.position : occupe les colonnes {col} à {fin}, "
            f"au-delà des {colonnes_grille} de la grille ; "
            "la grille s'élargira en silence"
        ]
    return []


def _verifier_motif(motif, chemin):
    """Erreurs et avertissements d'une expression régulière de template."""
    if not isinstance(motif, str):
        return [], []

    erreurs = []
    avertissements = []

    try:
        re.compile(motif)
    except re.error as erreur:
        erreurs.append(f"{chemin} : expression régulière incompilable ({erreur})")
        return erreurs, avertissements

    for fragment, explication in _CONSTRUCTIONS_PYTHON_SEULES:
        if fragment in motif:
            avertissements.append(
                f"{chemin} : contient « {fragment} » — {explication}. "
                "Le motif est compilé par le navigateur, pas ici."
            )

    return erreurs, avertissements


def _verifier_champ(champ, chemin, colonnes):
    """Un `field` de template : triplet, donnée administrative, ou colonne."""
    if not isinstance(champ, str) or not champ:
        return [], []

    if champ.startswith("$"):
        if champ not in CHAMPS_TRIPLET:
            return (
                [
                    f"{chemin} : « {champ} » n'est pas un identifiant du triplet ; "
                    f"attendu l'un de {', '.join(CHAMPS_TRIPLET)}"
                ],
                [],
            )
        return [], []

    if champ.startswith("admin."):
        clef = champ[len("admin."):]
        if clef not in CHAMPS_ADMIN:
            return (
                [
                    f"{chemin} : « {champ} » n'existe pas dans les données "
                    f"administratives ; attendu l'un de "
                    f"{', '.join('admin.' + c for c in CHAMPS_ADMIN)}"
                ],
                [],
            )
        return [], []

    # Nom de colonne du parc. Avertissement seulement : un groupe mêle
    # plusieurs kinds et une colonne du kind 3 est absente du kind 7.
    if colonnes is not None and champ not in colonnes:
        return (
            [],
            [
                f"{chemin} : « {champ} » ne figure pas parmi les colonnes "
                "connues du groupe ; la fiche affichera « Non renseigné » "
                "pour les bâtiments qui n'en disposent pas"
            ],
        )
    return [], []


# ── Carte d'identité ─────────────────────────────────────────────────────────


def _verifier_element_carte(element, chemin, colonnes):
    erreurs = []
    avertissements = []
    type_element = element.get("type")

    if type_element == "html":
        e, a = _verifier_html_element(element, chemin, colonnes)
        erreurs += e
        avertissements += a

    elif type_element == "image":
        e, a = _verifier_champ(element.get("field"), f"{chemin}.field", colonnes)
        erreurs += e
        avertissements += a

    elif type_element == "plotly_radar":
        e, a = _verifier_radar(element.get("config"), f"{chemin}.config", colonnes)
        erreurs += e
        avertissements += a

    elif type_element in ("advice", "alert"):
        if element.get("parameters") == "auto":
            e, a = _verifier_motif(element.get("auto_pattern"), f"{chemin}.auto_pattern")
            erreurs += e
            avertissements += a

    elif type_element in BLOCS_CARTE:
        e, a = _verifier_module_carte(element, chemin)
        erreurs += e
        avertissements += a

    return erreurs, avertissements


def _verifier_html_element(element, chemin, colonnes):
    return _verifier_contenu_html(
        element.get("content"), element.get("fields"), chemin, colonnes, _verifier_champ
    )


def _verifier_contenu_html(contenu, champs, chemin, colonnes, verif_champ):
    """HTML, placeholders et champs d'un couple « contenu + table de champs ».

    Employé par l'élément `html` d'une carte d'identité **et** par les deux
    bulles d'une page carte : c'est le même mécanisme de template, il n'y a
    aucune raison de le vérifier deux fois autrement. Seule la lecture d'un
    `field` diffère d'un usage à l'autre, d'où `verif_champ` en paramètre.
    """
    erreurs = verifier_html(contenu, f"{chemin}.content")
    avertissements = []

    if not isinstance(contenu, str) or not isinstance(champs, list):
        return erreurs, avertissements

    declares = []
    for rang, reference in enumerate(champs):
        if not isinstance(reference, dict):
            continue
        chemin_ref = f"{chemin}.fields[{rang}]"

        e, a = verif_champ(reference.get("field"), f"{chemin_ref}.field", colonnes)
        erreurs += e
        avertissements += a

        # Le `fallback` remplace le placeholder dans le contenu quand la valeur
        # est nulle : il finit donc dans le même `bypassSecurityTrustHtml` et
        # doit passer la même barrière. Le template par défaut s'en sert pour
        # un `<em>Non renseigné</em>`, usage parfaitement légitime.
        erreurs += verifier_html(reference.get("fallback"), f"{chemin_ref}.fallback")

        placeholder = reference.get("placeholder")
        if not isinstance(placeholder, str):
            continue

        # La substitution est un remplacement littéral de sous-chaîne. Un
        # placeholder sans accolades remplacerait donc n'importe quelle
        # occurrence de son texte dans le contenu, titres compris.
        if not _PLACEHOLDER.fullmatch(placeholder):
            erreurs.append(
                f"{chemin_ref}.placeholder : « {placeholder} » n'a pas la forme "
                "{{nom}} ; la substitution étant littérale, il remplacerait "
                "toute occurrence de ce texte dans le contenu"
            )
            continue

        if placeholder in declares:
            avertissements.append(
                f"{chemin_ref}.placeholder : « {placeholder} » déjà déclaré ; "
                "la première entrée aura consommé toutes les occurrences"
            )
        declares.append(placeholder)

        if placeholder not in contenu:
            avertissements.append(
                f"{chemin_ref}.placeholder : « {placeholder} » est absent du "
                "contenu, cette entrée ne sert à rien"
            )

    for trouve in sorted(set(_PLACEHOLDER.findall(contenu))):
        if trouve not in declares:
            erreurs.append(
                f"{chemin}.content : « {trouve} » n'a pas d'entrée dans "
                "`fields` et s'affichera tel quel à l'écran"
            )

    return erreurs, avertissements


def _verifier_radar(config, chemin, colonnes):
    if not isinstance(config, dict):
        return [], []

    erreurs = []
    avertissements = []

    intervalle = config.get("radial_range")
    if isinstance(intervalle, list) and len(intervalle) == 2:
        bas, haut = intervalle
        if isinstance(bas, (int, float)) and isinstance(haut, (int, float)):
            if bas >= haut:
                erreurs.append(
                    f"{chemin}.radial_range : {bas} n'est pas inférieur à {haut}, "
                    "l'axe radial serait vide"
                )
            avertissements += _verifier_zones(
                config.get("background_zones"), f"{chemin}.background_zones", bas, haut
            )

    axes = config.get("axes")
    if axes == "auto":
        e, a = _verifier_motif(config.get("auto_pattern"), f"{chemin}.auto_pattern")
        erreurs += e
        avertissements += a
    elif isinstance(axes, list):
        if not axes:
            avertissements.append(
                f"{chemin}.axes : liste vide, le graphique affichera un message "
                "à la place"
            )
        for rang, axe in enumerate(axes):
            if isinstance(axe, dict):
                e, a = _verifier_champ(
                    axe.get("field"), f"{chemin}.axes[{rang}].field", colonnes
                )
                erreurs += e
                avertissements += a

    avertissements += _verifier_traces(config.get("traces"), f"{chemin}.traces")

    return erreurs, avertissements


def _verifier_zones(zones, chemin, bas, haut):
    if not isinstance(zones, list):
        return []

    avertissements = []
    for rang, zone in enumerate(zones):
        if not isinstance(zone, dict):
            continue
        r_min = zone.get("rMin")
        r_max = zone.get("rMax")
        if not isinstance(r_min, (int, float)) or not isinstance(r_max, (int, float)):
            continue
        if r_min > r_max:
            avertissements.append(
                f"{chemin}[{rang}] : rMin {r_min} au-dessus de rMax {r_max}, "
                "la zone ne se dessinera pas"
            )
        elif r_max < bas or r_min > haut:
            avertissements.append(
                f"{chemin}[{rang}] : zone {r_min}–{r_max} entièrement hors de "
                f"l'échelle {bas}–{haut}, elle ne se verra pas"
            )
    return avertissements


def _verifier_traces(traces, chemin):
    if not isinstance(traces, list) or not traces:
        return []

    types = [t.get("value_type") for t in traces if isinstance(t, dict)]
    avertissements = []

    if "actual" not in types:
        avertissements.append(
            f"{chemin} : aucune trace « actual » ; le graphique serait vide pour "
            "tout bâtiment dépourvu de potentiel"
        )
    for valeur in ("actual", "potential"):
        if types.count(valeur) > 1:
            avertissements.append(
                f"{chemin} : {types.count(valeur)} traces « {valeur} » se "
                "superposeraient sur les mêmes valeurs"
            )
    return avertissements


# ── Page carte géographique ──────────────────────────────────────────────────


def _verifier_champ_carte(champ, chemin, colonnes):
    """Un `field` de bulle : triplet, paramètre affiché, ou colonne du parc.

    **`admin.` y est une faute certaine**, à la différence de la carte
    d'identité : la page carte ne charge pas les données administratives — elle
    lit des valeurs de colonnes par `getBatValues`. Un `admin.commune` n'y
    afficherait jamais rien, et le repli silencieux est exactement ce qu'un
    gardien doit nommer. Le message dit quoi écrire à la place.
    """
    if not isinstance(champ, str) or not champ:
        return [], []

    if champ.startswith("admin."):
        return (
            [
                f"{chemin} : « {champ} » ne veut rien dire sur la page carte, qui "
                "ne charge pas les données administratives ; employer le nom de la "
                "colonne du parc (« Commune », « Nom établissement »…)"
            ],
            [],
        )

    if champ.startswith("$"):
        attendus = CHAMPS_TRIPLET + CHAMPS_CARTE_SPECIAUX
        if champ not in attendus:
            return (
                [
                    f"{chemin} : « {champ} » n'est pas un champ spécial de la page "
                    f"carte ; attendu l'un de {', '.join(attendus)}"
                ],
                [],
            )
        return [], []

    if colonnes is not None and champ not in colonnes:
        return (
            [],
            [
                f"{chemin} : « {champ} » ne figure pas parmi les colonnes connues "
                "du groupe ; la bulle affichera le repli pour les bâtiments qui "
                "n'en disposent pas"
            ],
        )
    return [], []


def _verifier_bulle(bulle, clef):
    """Avertissements de lisibilité propres à une bulle."""
    avertissements = []
    contenu = bulle.get("content")
    if isinstance(contenu, str):
        if not contenu.strip():
            avertissements.append(
                f"$.{clef}.content : contenu vide, la bulle s'ouvrira sur du blanc"
            )
        elif clef == "bulle_survol" and len(contenu) > MAX_SURVOL:
            avertissements.append(
                f"$.{clef}.content : {len(contenu)} caractères pour une infobulle "
                f"qui suit la souris (au-delà de {MAX_SURVOL}, elle masque la "
                "carte) ; le survol attend un résumé, le clic la fiche complète"
            )
    return avertissements


def _verifier_categories(template, cartes):
    """Le sommaire de la liste déroulante des fonds.

    Deux fautes certaines : deux catégories de même nom — le navigateur
    afficherait deux groupes homonymes dans la liste —, et une carte citée par
    deux catégories, qui apparaîtrait deux fois. Le reste est avertissement :
    une carte inconnue (le fond a pu être supprimé depuis), une catégorie vide,
    deux catégories de même `ordre`.
    """
    categories = template.get("categories")
    if not isinstance(categories, list):
        return [], []

    erreurs = []
    avertissements = []
    noms_vus = {}
    cartes_vues = {}
    ordres = {}

    for rang, categorie in enumerate(categories):
        chemin = f"$.categories[{rang}]"
        if not isinstance(categorie, dict):
            continue

        nom = categorie.get("nom")
        if isinstance(nom, str):
            if nom in noms_vus:
                erreurs.append(
                    f"{chemin}.nom : « {nom} » déjà porté par "
                    f"$.categories[{noms_vus[nom]}] ; la liste afficherait deux "
                    "groupes du même nom"
                )
            else:
                noms_vus[nom] = rang

        ordre = categorie.get("ordre")
        if isinstance(ordre, (int, float)) and not isinstance(ordre, bool):
            ordres.setdefault(ordre, []).append(nom)

        liste = categorie.get("cartes")
        if isinstance(liste, list):
            if not liste:
                avertissements.append(
                    f"{chemin}.cartes : catégorie vide, elle n'apparaîtra pas dans "
                    "la liste"
                )
            for position, carte in enumerate(liste):
                if not isinstance(carte, str):
                    continue
                if carte in cartes_vues:
                    erreurs.append(
                        f"{chemin}.cartes[{position}] : « {carte} » est déjà dans "
                        f"la catégorie « {cartes_vues[carte]} » ; elle "
                        "apparaîtrait deux fois dans la liste"
                    )
                else:
                    cartes_vues[carte] = nom
                    if cartes is not None and carte not in cartes:
                        avertissements.append(
                            f"{chemin}.cartes[{position}] : « {carte} » ne figure "
                            "pas parmi les cartes de la liste ; l'entrée sera ignorée "
                            "tant qu'aucune règle ne porte ce nom"
                        )

    for ordre, noms in ordres.items():
        if len(noms) > 1:
            avertissements.append(
                f"$.categories : {len(noms)} catégories au même ordre {ordre} "
                f"({', '.join(str(n) for n in noms)}) ; leur ordre d'affichage "
                "dépendra de celui du tableau"
            )

    # Les cartes qu'aucune catégorie ne cite ne sont pas perdues : elles vont
    # dans le groupe de repli. On le dit, parce qu'un sommaire incomplet est
    # plus souvent un oubli qu'une intention.
    if cartes is not None and categories:
        orphelines = [c for c in cartes if c not in cartes_vues]
        if orphelines:
            libelle = (template.get("sans_categorie") or {}).get("libelle") or "Autres"
            avertissements.append(
                f"$.categories : {len(orphelines)} carte(s) hors catégorie "
                f"({', '.join(orphelines[:5])}{'…' if len(orphelines) > 5 else ''}) ; "
                f"ils resteront accessibles sous « {libelle} »"
            )

    return erreurs, avertissements


#: Libellé de l'entrée LCZ quand le template n'en fixe pas. Doit rester
#: identique à `libelleDuFondLcz` (frontend) : c'est le même nom qui range
#: l'entrée dans une catégorie d'un côté et la sélectionne de l'autre.
LIBELLE_LCZ_PAR_DEFAUT = "LCZ Cerema"

#: Les deux services que le Cerema publie pour la MÊME donnée LCZ. Un seul a un
#: cache de tuiles, et c'est l'autre qu'on trouve en premier — d'où
#: l'avertissement. Doivent rester identiques à `URL_LCZ_SANS_TUILES` et
#: `URL_TUILES_LCZ_PAR_DEFAUT` (frontend/src/app/shared/map-page/lcz-cerema.ts).
SERVICE_LCZ_SANS_TUILES = "l_lcz_spot_000_2022_mil"
SERVICE_LCZ_TUILES = "Hosted/l_lcz_spot_000_2022_tl/MapServer"


def _config_lcz(template):
    """Le bloc LCZ, s'il est un objet. `None` sinon — le schéma l'a déjà dit."""
    config = template.get("lcz_cerema")
    return config if isinstance(config, dict) else None


def _texte(valeur):
    """Une chaîne rognée, ou vide si ce n'en est pas une.

    Le schéma dit déjà qu'un `url` numérique est fautif, mais il n'arrête pas
    l'examen : les deux listes sont rendues ensemble. Sans ce passage, un
    `url: 5` ferait lever un `AttributeError` ici, et l'administrateur
    recevrait un 500 au lieu de la ligne qui nomme sa faute.
    """
    return valeur.strip() if isinstance(valeur, str) else ""


def _libelle_lcz(config):
    libelle = _texte(config.get("libelle")) if isinstance(config, dict) else ""
    return libelle or LIBELLE_LCZ_PAR_DEFAUT


def _lcz_affichable(config):
    """Activée ET pourvue d'une adresse : sans quoi l'entrée n'apparaît pas."""
    return bool(config) and bool(config.get("actif")) and bool(_texte(config.get("url")))


def fonds_connus(template, cartes):
    """Les fonds du catalogue, plus l'entrée LCZ quand elle est affichable.

    C'est aussi la liste que l'assistant de templates reçoit comme fonds
    rangeables en catégories : il doit pouvoir ranger ce que le gardien accepte.
    """
    if cartes is None:
        return None
    config = _config_lcz(template)
    if not _lcz_affichable(config):
        return cartes
    return set(cartes) | {_libelle_lcz(config)}


def _verifier_lcz(template, colonnes, cartes):
    """Les LCZ du Cerema : l'entrée dans la liste, et le calcul qu'elle commande.

    **Deux fautes sont certaines ici, et toutes deux silencieuses.** Un libellé
    qui reprend le nom d'un fond enregistré : les deux occuperaient la même
    ligne de la liste déroulante, et c'est alors le fond importé qui devient
    injoignable — le clic part vers le service des LCZ, et rien à l'écran ne le
    dirait. Et deux coefficients pour la même classe : ils s'ajouteraient, ce
    qui double un terme de la formule sans que la somme ait l'air fausse.

    Le reste est avertissement, et suit la règle du fichier : un calcul
    incomplet ne casse rien, parce que la page carte refuse de l'appliquer
    plutôt que d'écrire des zéros sur un parc. Un formulaire à moitié rempli
    doit pouvoir s'enregistrer.
    """
    config = _config_lcz(template)
    if config is None:
        return [], []

    erreurs = []
    avertissements = []
    libelle = _libelle_lcz(config)
    actif = bool(config.get("actif"))
    url = _texte(config.get("url"))

    if actif and cartes is not None and libelle in set(cartes):
        erreurs.append(
            f"$.lcz_cerema.libelle : « {libelle} » est déjà le nom d'une carte de "
            "la liste ; les deux occuperaient la même ligne et c'est l'autre "
            "carte qui deviendrait injoignable"
        )

    if actif and not url:
        avertissements.append(
            "$.lcz_cerema.url : les LCZ sont activées sans adresse ; l'entrée "
            "n'apparaîtra pas dans la liste des fonds tant qu'elle est vide"
        )

    # L'adresse doit désigner le SERVICE de tuiles, pas une de ses couches ni
    # une tuile précise : le frontend complète en `…/tile/{niveau}/{ligne}/{colonne}`.
    # Les fautes faciles sont toutes au même endroit — un numéro de couche
    # recopié d'une adresse vectorielle, un `/tile` déjà écrit, un gabarit
    # `{z}/{y}/{x}` collé depuis une autre carte.
    if actif and url and not re.search(r"/(Map|Image)Server$", url):
        avertissements.append(
            "$.lcz_cerema.url : l'adresse devrait désigner un service de tuiles "
            "et finir par « /MapServer » — sans numéro de couche, sans « /tile », "
            "sans « {z}/{y}/{x} » ni paramètre"
        )

    # **Le piège du Cerema, nommé.** Il publie deux services pour la même
    # donnée LCZ : une « Map Image Layer » dynamique (`…_mil`), sans cache de
    # tuiles, et une « Tile Layer » (`…_tl`) qui en a un. La première est celle
    # qu'on trouve en premier ; réglée ici, elle répond 404 sur chaque tuile et
    # la carte reste vide. Ce n'est qu'un avertissement, parce que rien
    # n'interdit qu'un autre service porte ce nom.
    if actif and SERVICE_LCZ_SANS_TUILES in url:
        avertissements.append(
            f"$.lcz_cerema.url : « {SERVICE_LCZ_SANS_TUILES} » est la couche "
            "DYNAMIQUE du Cerema (Map Image Layer) : elle n'a pas de cache de "
            "tuiles et la carte restera vide. Le service de tuiles de la même "
            f"donnée est « {SERVICE_LCZ_TUILES} »"
        )

    e, a = _verifier_calcul_lcz(config.get("calcul"), colonnes, actif)
    return erreurs + e, avertissements + a


def _verifier_calcul_lcz(calcul, colonnes, lcz_active):
    if calcul is None:
        return [], []
    if not isinstance(calcul, dict):
        return [], []

    erreurs = []
    avertissements = []
    chemin = "$.lcz_cerema.calcul"

    if not lcz_active:
        avertissements.append(
            f"{chemin} : un calcul est défini mais les LCZ ne sont pas activées ; "
            "il ne s'appliquera pas"
        )

    colonne = _texte(calcul.get("colonne"))
    if not colonne:
        avertissements.append(
            f"{chemin}.colonne : aucune colonne nommée ; « Appliquer » refusera "
            "le calcul au lieu d'écrire quelque part"
        )
    elif colonnes is not None and colonne not in colonnes:
        avertissements.append(
            f"{chemin}.colonne : « {colonne} » ne figure pas parmi les colonnes "
            "connues du groupe ; « Appliquer » refusera le calcul pour les parcs "
            "qui n'en disposent pas"
        )

    rayon = calcul.get("rayon_m")
    if isinstance(rayon, (int, float)) and not isinstance(rayon, bool) and rayon <= 0:
        avertissements.append(
            f"{chemin}.rayon_m : rayon nul ; le tampon ne contiendrait aucune LCZ"
        )

    # Les deux bornes du seuil de couverture sont légales et toutes deux
    # vident le réglage de son sens, chacune à sa façon.
    seuil = calcul.get("couverture_min_pct")
    if isinstance(seuil, (int, float)) and not isinstance(seuil, bool):
        if seuil <= 0:
            avertissements.append(
                f"{chemin}.couverture_min_pct : seuil nul ; un bâtiment dont le "
                "tampon ne porte aucune LCZ recevra quand même la constante"
            )
        elif seuil >= 100:
            avertissements.append(
                f"{chemin}.couverture_min_pct : seuil de 100 % ; seuls les "
                "bâtiments dont le tampon est entièrement cartographié seront "
                "écrits, ce qui en écartera presque tous"
            )

    # Deux coefficients pour la même classe s'AJOUTENT à l'application : le
    # terme compte double, et la formule affichée a l'air juste.
    vus = {}
    coefficients = calcul.get("coefficients")
    if isinstance(coefficients, list):
        for rang, entree in enumerate(coefficients):
            if not isinstance(entree, dict):
                continue
            code = entree.get("lcz")
            if not isinstance(code, str):
                continue
            if code in vus:
                erreurs.append(
                    f"{chemin}.coefficients[{rang}] : « {code} » a déjà un "
                    f"coefficient en position {vus[code]} ; les deux s'ajouteraient"
                )
            else:
                vus[code] = rang

        utiles = [
            e for e in coefficients
            if isinstance(e, dict)
            and isinstance(e.get("coefficient"), (int, float))
            and not isinstance(e.get("coefficient"), bool)
            and e.get("coefficient") != 0
        ]
        constante = calcul.get("constante")
        constante_utile = (
            isinstance(constante, (int, float))
            and not isinstance(constante, bool)
            and constante != 0
        )
        if not utiles and not constante_utile:
            avertissements.append(
                f"{chemin} : tous les coefficients et la constante sont nuls ; le "
                "calcul écrirait 0 sur chaque bâtiment"
            )

    return erreurs, avertissements


# ── Tableau de bord ──────────────────────────────────────────────────────────


def _verifier_element_tableau(element, chemin, colonnes):
    erreurs = []
    avertissements = []
    type_element = element.get("type")

    if type_element == "html":
        return verifier_html(element.get("content"), f"{chemin}.content"), []

    if type_element in BLOCS_TABLEAU:
        # Un élément de module ne porte pas de `parameters` : ses grandeurs
        # sont fermées par le schéma, et il n'y a donc aucune colonne de parc
        # à confronter au vocabulaire du groupe. Retour immédiat, pour que la
        # suite n'ait pas à se demander ce que signifie un `parameters` absent.
        return _verifier_module_tableau(element, chemin)

    parametres = element.get("parameters")
    if parametres == "auto":
        e, a = _verifier_motif(element.get("auto_pattern"), f"{chemin}.auto_pattern")
        erreurs += e
        avertissements += a
    elif isinstance(parametres, list):
        for rang, nom in enumerate(parametres):
            e, a = _verifier_champ(nom, f"{chemin}.parameters[{rang}]", colonnes)
            erreurs += e
            avertissements += a

    if type_element == "radar_global":
        intervalle = element.get("radial_range")
        if isinstance(intervalle, list) and len(intervalle) == 2:
            bas, haut = intervalle
            if isinstance(bas, (int, float)) and isinstance(haut, (int, float)):
                if bas >= haut:
                    erreurs.append(
                        f"{chemin}.radial_range : {bas} n'est pas inférieur à "
                        f"{haut}, l'axe radial serait vide"
                    )
                avertissements += _verifier_zones(
                    element.get("background_zones"),
                    f"{chemin}.background_zones",
                    bas,
                    haut,
                )
        avertissements += _verifier_datasets_visibles(
            element.get("datasets"), f"{chemin}.datasets", attribut="show"
        )

    elif type_element == "box_chart":
        avertissements += _verifier_datasets_visibles(
            element.get("datasets"), f"{chemin}.datasets", attribut="show"
        )

    elif type_element == "pie_chart":
        avertissements += _verifier_couleurs_categories(
            element.get("category_colors"), f"{chemin}.category_colors"
        )
        avertissements += _verifier_datasets_visibles(
            element.get("datasets"), f"{chemin}.datasets", attribut=None
        )
        avertissements += _verifier_categories_sur_grandeur(element, chemin)

    elif type_element == "stat_summary":
        avertissements += _verifier_datasets_visibles(
            element.get("datasets"), f"{chemin}.datasets", attribut=None
        )
        avertissements += _verifier_categories_sur_grandeur(element, chemin)

    elif type_element == "dist_chart":
        if element.get("use_category_colors") and not element.get("category_colors"):
            avertissements.append(
                f"{chemin} : `use_category_colors` sans `category_colors`, "
                "les barres prendront la couleur de repli"
            )
        elif element.get("category_colors"):
            avertissements += _verifier_couleurs_categories(
                element.get("category_colors"), f"{chemin}.category_colors"
            )
        if element.get("use_category_colors"):
            avertissements += _verifier_categories_sur_grandeur(element, chemin)

    return erreurs, avertissements


# ── Grandeurs physiques contre catégories de note ────────────────────────────


def _colonnes_reservees():
    """Les colonnes réservées du parc, et l'unité de chacune.

    Import **différé** : `transversalite.catalogue` est pur, mais le gardien
    n'a aucune raison de le charger quand il vérifie un template qui ne
    nomme aucune colonne réservée. Rend `{}` si le catalogue est
    introuvable — un avertissement de confort ne doit jamais faire échouer
    une vérification.
    """
    try:
        from ..transversalite import catalogue as cat
    except Exception:  # pragma: no cover - dépend de l'arborescence déployée
        return {}
    return {entree.colonne: entree for entree in cat.CATALOGUE}


#: Les deux réglages du tableau de bord qui appliquent l'échelle de note : les
#: cinq catégories reposent sur les seuils 1,5 / 2,5 / 3,5, écrits en dur dans
#: le SQL des statistiques (`stats_get_data._query_param_stats`).
_CATEGORIES_DE_NOTE = "categories"


def _verifier_categories_sur_grandeur(element, chemin):
    """Signale les catégories de note demandées sur une grandeur physique.

    **Pourquoi c'est un piège et non un détail.** Les cinq catégories
    (« Très bons » à « Très mauvais ») sont découpées aux seuils 1,5 / 2,5 /
    3,5, en dur dans le SQL : elles ne décrivent qu'une note de 1 à 4. Posées
    sur une colonne en kWh, elles rangent tout le parc dans « Très mauvais »,
    et le tableau a exactement l'air d'un tableau juste. Depuis que les
    colonnes réservées du Bilan thermique et des Performances réelles sont
    ouvertes à ces éléments, c'est la faute la plus facile à commettre.

    Avertissement et non erreur : le rendu tient, et un parc dont une méthode
    de calcul aurait ramené ces valeurs sur 1–4 serait légitime.
    """
    parametres = element.get("parameters")
    if not isinstance(parametres, list) or not parametres:
        return []

    demande_categories = (
        # Un camembert ne sait dessiner QUE les cinq catégories : `renderPieCharts`
        # les construit depuis `StatisticalData.categories`. Il n'y a donc pas de
        # réglage à lire — le type suffit, et c'est le cas le plus franc des trois.
        element.get("type") == "pie_chart"
        or element.get("use_category_colors") is True
        or (
            isinstance(element.get("show_fields"), list)
            and _CATEGORIES_DE_NOTE in element.get("show_fields")
        )
    )
    if not demande_categories:
        return []

    reservees = _colonnes_reservees()
    if not reservees:
        return []

    physiques = []
    for nom in parametres:
        entree = reservees.get(nom) if isinstance(nom, str) else None
        if entree is not None and entree.unite:
            physiques.append(f"{nom} ({entree.unite})")

    if not physiques:
        return []
    return [
        f"{chemin} : les catégories de note (seuils 1,5 / 2,5 / 3,5) sont "
        f"demandées sur {len(physiques)} grandeur(s) physique(s) — "
        f"{', '.join(physiques[:4])}{'…' if len(physiques) > 4 else ''}. "
        "Ces seuils ne décrivent qu'une note de 1 à 4 : sur des kWh ou des "
        "degrés-heures, tout le parc tombera dans la même catégorie. Employez "
        "min/médiane/quartiles/max, ou une note produite par une méthode de calcul."
    ]


# ── Éléments de module : carte d'identité ────────────────────────────────────


def _verifier_module_carte(element, chemin):
    """Les neuf éléments de module d'une carte d'identité.

    Aucun ne nomme de colonne du parc : leurs énumérations sont fermées par le
    schéma, et il ne reste à vérifier ici que ce qu'un schéma ne sait pas
    dire — la forme d'un type de compteur, et les **incohérences entre deux
    réglages** qui, prises séparément, sont chacune légale.
    """
    type_element = element.get("type")
    verificateur = {
        "pr_releves": _verifier_pr_releves,
        "pr_gains": _verifier_pr_gains,
        "bt_besoins": _verifier_bt_besoins,
        "bt_meteo": _verifier_bt_meteo,
        "bt_enveloppe": _verifier_bt_enveloppe,
    }.get(type_element)
    if verificateur is None:
        # `pr_qualite`, `pr_degres_heures`, `bt_flux`, `bt_sol` : le schéma dit
        # tout ce qu'il y a à dire de leur forme.
        return [], []
    return verificateur(element, chemin)


def _verifier_pr_releves(element, chemin):
    erreurs = []
    avertissements = []

    types = element.get("meter_types")
    if isinstance(types, list):
        if not types:
            avertissements.append(
                f"{chemin}.meter_types : liste vide, aucun compteur ne sera "
                "montré ; retirez la clé pour les montrer tous"
            )
        for rang, nom in enumerate(types):
            if not isinstance(nom, str):
                continue
            if not _TYPE_COMPTEUR.match(nom):
                erreurs.append(
                    f"{chemin}.meter_types[{rang}] : « {nom} » n'a pas la forme "
                    "d'un type de compteur (minuscules, chiffres et soulignés, "
                    "50 caractères au plus) ; il ne correspondra à aucun compteur"
                )

    if element.get("agregation") == "brut" and element.get("max_lignes") is None:
        avertissements.append(
            f"{chemin} : relevés bruts sans `max_lignes` ; un compteur au pas de "
            "dix minutes porte des dizaines de milliers de points par an, et la "
            "fiche les affichera tous. Les totaux mensuels (`agregation: "
            '"mensuel"`) suffisent à presque toute lecture'
        )

    return erreurs, avertissements


def _verifier_pr_gains(element, chemin):
    avertissements = []

    # Les trois indicateurs IPMVP (R², CV(RMSE), NMBE) décrivent LE MODÈLE d'un
    # compteur. Sans détail par compteur, la fiche agrège plusieurs modèles en
    # une ligne : il n'existe alors aucune valeur à afficher, et le renderer
    # n'aurait que le choix de taire la qualité ou d'en inventer une moyenne.
    if element.get("montrer_qualite_modele") and element.get("par_compteur") is not True:
        avertissements.append(
            f"{chemin} : `montrer_qualite_modele` sans `par_compteur` ; les "
            "indicateurs IPMVP sont ceux du modèle d'un compteur, et une somme "
            "de compteurs n'en a pas. Ils ne s'afficheront pas"
        )

    if element.get("affichage") == "graphique" and element.get("montrer_climat"):
        avertissements.append(
            f"{chemin} : `montrer_climat` n'a d'effet que sur le tableau, où les "
            "DJU et DJF forment deux lignes ; l'affichage choisi est le graphique seul"
        )

    return [], avertissements


def _verifier_bt_besoins(element, chemin):
    avertissements = []

    if element.get("montrer_peremption") is False:
        avertissements.append(
            f"{chemin} : `montrer_peremption` à faux ; la fiche affichera des "
            "besoins sans dire qu'une entrée du calcul a changé depuis. Un "
            "résultat périmé reste lisible mais ne décrit plus le bâtiment"
        )

    indicateurs = element.get("indicateurs")
    if isinstance(indicateurs, list):
        surfaciques = [i for i in indicateurs if isinstance(i, str) and i.endswith("_m2")]
        if surfaciques and len(surfaciques) == len(indicateurs):
            avertissements.append(
                f"{chemin}.indicateurs : seules des grandeurs surfaciques sont "
                "demandées ; elles valent « non calculé » pour tout bâtiment sans "
                "surface de référence, et l'élément sera alors entièrement vide. "
                "Ajoutez la grandeur absolue correspondante"
            )

    return [], avertissements


def _verifier_bt_meteo(element, chemin):
    avertissements = []
    if element.get("affichage") == "tuiles" and element.get("courbes") is not None:
        avertissements.append(
            f"{chemin}.courbes : des courbes sont choisies alors que l'affichage "
            "est « tuiles » ; elles ne seront pas tracées"
        )
    return [], avertissements


def _verifier_bt_enveloppe(element, chemin):
    avertissements = []
    if element.get("vue") == "environnement" and element.get("colorer_parois"):
        avertissements.append(
            f"{chemin} : `colorer_parois` colore les parois de l'enveloppe du "
            "bâtiment, et la vue choisie est l'environnement seul (obstacles "
            "alentour) ; le réglage restera sans effet"
        )
    return [], avertissements


# ── Éléments de module : tableau de bord ─────────────────────────────────────


def _verifier_module_tableau(element, chemin):
    """Les quatre éléments de module d'un tableau de bord.

    Leur population est fermée par le schéma. Ce qui reste est le réglage que
    l'utilisateur a demandé et dont l'absence est silencieuse : le recoupement
    des distributions par le contrôle qualité.
    """
    avertissements = []
    type_element = element.get("type")

    if type_element in ("pr_gains_dist", "pr_dh_dist"):
        if element.get("exclure_dqc_invalide") is not True:
            avertissements.append(
                f"{chemin} : `exclure_dqc_invalide` n'est pas demandé ; la "
                "distribution mêlera les bâtiments dont un compteur échoue au "
                "contrôle qualité sur une année de son modèle ou sur son année "
                "de travail. Leur gain est calculé sur des relevés que le "
                "contrôle a jugés inexploitables"
            )
        if element.get("affichage") != "histogramme" and element.get("bins") is not None:
            avertissements.append(
                f"{chemin}.bins : le nombre de classes ne sert qu'à "
                "l'histogramme ; l'affichage choisi ne l'emploiera pas"
            )

    if type_element == "pr_dqc_recap" and element.get("montrer_fiabilite") is not True:
        avertissements.append(
            f"{chemin} : `montrer_fiabilite` n'est pas demandé ; le tableau "
            "comptera les échecs sans dire ce qu'il reste d'exploitable, qui est "
            "la lecture utile d'un récapitulatif de contrôle qualité"
        )

    return [], avertissements


def _verifier_volume_des_releves(template):
    """L'avertissement qui ne se voit qu'en regardant TOUT le template.

    Un seul cas, et il compte parce qu'il élargit un volume sans que l'élément
    fautif le dise : deux éléments de relevés dont un seul demande le brut. La
    capacité est fusionnée au plus large
    (`capacites.capacites_de_la_carte`), donc les relevés point par point
    partent pour les deux — et pour toute fiche du groupe. Celui qui a réglé
    « mensuel » sur son élément croit avoir borné ce que la page télécharge.
    """
    if not isinstance(template, dict):
        return []
    elements = template.get("elements")
    if not isinstance(elements, list):
        return []

    releves = [e for e in elements if isinstance(e, dict) and e.get("type") == "pr_releves"]
    if len(releves) < 2:
        return []

    bruts = [e for e in releves if e.get("agregation") == "brut"]
    if not bruts or len(bruts) == len(releves):
        return []
    return [
        f"$.elements : {len(releves)} éléments de relevés, dont {len(bruts)} en "
        f"« brut » et {len(releves) - len(bruts)} en « mensuel » ; le volume "
        "transmis est celui du plus large, donc les relevés point par point "
        "partiront pour tous"
    ]


def _verifier_datasets_visibles(datasets, chemin, attribut):
    """Signale un élément dont aucune population n'est affichée."""
    if not isinstance(datasets, dict):
        return []

    def visible(valeur):
        if attribut is None:
            return bool(valeur)
        return isinstance(valeur, dict) and bool(valeur.get(attribut))

    if not any(visible(datasets.get(clef)) for clef in datasets):
        return [f"{chemin} : aucune population affichée, l'élément restera vide"]
    return []


def _verifier_couleurs_categories(couleurs, chemin):
    if not isinstance(couleurs, dict):
        return []

    avertissements = []
    manquantes = [c for c in CATEGORIES_STATISTIQUES if c not in couleurs]
    if manquantes:
        avertissements.append(
            f"{chemin} : sans couleur pour {', '.join(manquantes)} ; "
            "ces parts prendront le gris de repli"
        )
    orphelines = [c for c in couleurs if c not in CATEGORIES_STATISTIQUES]
    if orphelines:
        avertissements.append(
            f"{chemin} : {', '.join(orphelines)} ne correspond à aucune "
            f"catégorie ; les cinq noms attendus sont "
            f"{', '.join(CATEGORIES_STATISTIQUES)}"
        )
    return avertissements


def _verifier_kind_parameters(kind_parameters):
    """`kind_parameters` est indexé par `kind_id` **en chaîne**."""
    if not isinstance(kind_parameters, dict):
        return []

    avertissements = []
    for clef, valeur in kind_parameters.items():
        chemin = f"$.kind_parameters.{clef}"
        # `-1` est une clé **légitime** : c'est la vue « toutes les méthodes »,
        # celle des indicateurs finaux, et `activeParameters` la consulte comme
        # les autres (`kind_parameters[String(kind_id)]`). Avertir dessus était
        # faux, et c'est précisément la liste blanche dont le croisement du
        # rapport de parc se sert.
        if not str(clef).lstrip("-").isdigit() or str(clef).count("-") > 1:
            avertissements.append(
                f"{chemin} : la clé doit être un kind_id ; « {clef} » ne sera "
                "jamais consulté"
            )
        if not isinstance(valeur, list):
            avertissements.append(f"{chemin} : attendu une liste de noms de colonnes")
        elif not valeur:
            avertissements.append(
                f"{chemin} : liste vide — tous les paramètres numériques seront "
                "employés, ce qui est aussi l'effet d'une clé absente"
            )
    return avertissements


# ── Plan de rapport de parc ──────────────────────────────────────────────────


#: Un chiffre écrit à la main dans un texte de rapport. Cherché **après** avoir
#: retiré les placeholders : ce qui reste est ce que le rendu ne saura pas
#: recalculer.
_CHIFFRE_ECRIT = re.compile(r"\d+(?:[.,]\d+)?")

#: Longueur de l'extrait montré autour d'un chiffre écrit à la main. Assez pour
#: retrouver la phrase, pas assez pour recopier le document dans un message.
_EXTRAIT = 60


def _identifiants_d_elements(elements_tableau):
    """Les identifiants d'éléments connus, ou `None` si la liste est inconnue."""
    if elements_tableau is None:
        return None
    if isinstance(elements_tableau, dict):
        return set(elements_tableau)
    if isinstance(elements_tableau, (list, tuple, set, frozenset)):
        return {e for e in elements_tableau if isinstance(e, str)}
    return None


def _kind_admis(kind_id, kinds_connus):
    """`-1` toujours, les méthodes du groupe ensuite, tout si la liste est inconnue."""
    if kinds_connus is None or kind_id == -1:
        return True
    return kind_id in kinds_connus


def _textes_de_l_enveloppe(plan):
    """Les textes du plan hors sections : pied de page et couverture."""
    textes = [("$.pied", plan.get("pied"))]
    couverture = plan.get("couverture")
    if isinstance(couverture, dict):
        textes.append(("$.couverture.titre", couverture.get("titre")))
        textes.append(("$.couverture.sous_titre", couverture.get("sous_titre")))
    return textes


def _verifier_identifiant_de_section(section, chemin, vus, index):
    """Unicité et forme de l'identifiant d'une section.

    Les deux sont des **erreurs**, là où un identifiant d'élément de tableau de
    bord n'est qu'un avertissement, et la différence tient au rendu : une
    section est visée par son identifiant pour l'ancre du sommaire **et** pour
    la rastérisation par section de l'export, qui fait `querySelector('#…')`.
    Ce dernier **lève** sur un sélecteur invalide : le rendu casse réellement.
    """
    erreurs = []
    identifiant = section.get("id")
    if not isinstance(identifiant, str) or not identifiant:
        # L'absence est déjà dite par le schéma.
        return erreurs

    if identifiant in vus:
        erreurs.append(
            f"{chemin}.id : « {identifiant} » est déjà l'identifiant de la section "
            f"{vus[identifiant]} ; le sommaire et l'export visent une section par "
            "cet identifiant, et la seconde serait injoignable"
        )
    else:
        vus[identifiant] = index

    if not _ID_CONSEILLE.match(identifiant):
        erreurs.append(
            f"{chemin}.id : « {identifiant} » n'est pas une ancre valide. L'export "
            "rastérise section par section en la cherchant par `querySelector('#…')`, "
            "qui lève sur un sélecteur invalide : lettres, chiffres, tiret et "
            "souligné seulement"
        )
    return erreurs


def _verifier_elements_cites(section, chemin, identifiants):
    """Les éléments cités existent-ils dans le tableau de bord du groupe ?"""
    if identifiants is None:
        return []
    erreurs = []
    for rang, identifiant in enumerate(section.get("elements") or []):
        if isinstance(identifiant, str) and identifiant not in identifiants:
            erreurs.append(
                f"{chemin}.elements[{rang}] : « {identifiant} » n'est pas un élément du "
                "tableau de bord de ce groupe. Un plan **cite** les éléments du "
                "`globaltemplate` par identifiant, il n'en définit aucun : celui-ci ne "
                "serait jamais dessiné"
            )
    return erreurs


def _avertir_liste_vide(section, chemin, clef):
    valeur = section.get(clef)
    if isinstance(valeur, list) and not valeur:
        return [f"{chemin}.{clef} : aucune entrée, cette section n'affichera rien"]
    return []


def _avertir_parametres_explicites(section, chemin, elements_tableau):
    """Un élément à liste explicite de paramètres, reproduit par méthode.

    C'est la faute que la règle du § 7 du document 11 rattrape au rendu, et elle
    mérite d'être dite à l'enregistrement : la liste d'un élément est
    **intersectée** avec la liste blanche de la méthode du chapitre, et sous une
    autre méthode cette intersection peut être vide. Le rapport écrit alors une
    ligne à la place du graphique — mieux qu'un blanc, qui se lit comme une
    panne, mais ce n'est probablement pas ce qui était voulu.
    """
    if not isinstance(elements_tableau, dict):
        return []
    avertissements = []
    for rang, identifiant in enumerate(section.get("elements") or []):
        element = elements_tableau.get(identifiant)
        if not isinstance(element, dict):
            continue
        if isinstance(element.get("parameters"), list):
            avertissements.append(
                f"{chemin}.elements[{rang}] : « {identifiant} » nomme ses paramètres en "
                "liste explicite, et ce chapitre est répété par méthode. Sous une autre "
                "méthode, l'intersection avec sa liste blanche peut être vide : le "
                "rapport écrira « Aucun indicateur retenu pour cette méthode » à la "
                "place du graphique. Un `parameters: \"auto\"` suivrait chaque méthode"
            )
    return avertissements


def _avertir_fiches(section, chemin, plan):
    """Une section de fiches qui ne désignerait aucun bâtiment."""
    avertissements = []
    source = section.get("source")

    if source == "liste" and not (section.get("batiments") or []):
        avertissements.append(
            f"{chemin}.batiments : source « liste » sans aucun bâtiment ; la section "
            "restera vide"
        )
    if source == "pires" and not isinstance(plan.get("croisement"), dict):
        avertissements.append(
            f"{chemin} : source « pires » alors que le plan ne demande aucun "
            "croisement ; il n'y aura pas de classement d'où les tirer"
        )

    fiches = plan.get("fiches")
    if isinstance(fiches, dict) and fiches.get("nombre") == 0:
        avertissements.append(
            f"{chemin} : `$.fiches.nombre` vaut 0 ; aucune fiche ne sera produite"
        )
    return avertissements


def _verifier_texte_de_rapport(texte, chemin, *, methode, colonnes):
    """`(erreurs, avertissements)` d'un texte de plan : titre, contenu, pied.

    `methode` : une méthode de calcul est-elle en cours à cet endroit ? Seul un
    chapitre répété, ou fixé sur une méthode précise, peut employer
    `{{methode.nom}}`.

    **Le contenu passe la barrière HTML**, comme celui d'un élément `html` de
    carte d'identité et comme une bulle de page carte : le rendu l'injecte par
    `bypassSecurityTrustHtml`, donc un gestionnaire d'événement y
    s'exécuterait. Et c'est **un modèle** qui écrira ces textes au lot 6 : la
    barrière n'est pas une précaution contre l'administrateur, elle est la
    condition pour laisser un agent proposer du texte.
    """
    erreurs, avertissements = [], []
    if not isinstance(texte, str) or not texte:
        return erreurs, avertissements

    erreurs += verifier_html(texte, chemin)

    for brut in _PLACEHOLDER.findall(texte):
        nom = brut[2:-2].strip()

        if nom in PLACEHOLDERS_RAPPORT:
            if nom in PLACEHOLDERS_PAR_METHODE and not methode:
                erreurs.append(
                    f"{chemin} : « {brut} » n'a de sens que dans un chapitre portant "
                    "sur une méthode — `kind_id` entier positif, ou « chaque ». "
                    "Ailleurs, aucune méthode n'est en cours : il laisserait un trou"
                )
            continue

        if nom.startswith("classe:"):
            erreurs += _verifier_placeholder_classe(nom, brut, chemin)
            continue

        if nom.startswith("indicateur:"):
            e, a = _verifier_placeholder_indicateur(nom, brut, chemin, colonnes)
            erreurs += e
            avertissements += a
            continue

        erreurs.append(
            f"{chemin} : « {brut} » n'est pas un placeholder du rapport et ne se "
            "résoudrait sur rien. Vocabulaire admis : "
            f"{', '.join('{{' + p + '}}' for p in PLACEHOLDERS_RAPPORT)}, "
            "« {{classe:<n>.<champ>}} », « {{indicateur:<nom>.<champ>}} »"
        )

    avertissements += _avertir_chiffre_ecrit(texte, chemin)
    return erreurs, avertissements


def _verifier_placeholder_classe(nom, brut, chemin):
    numero, _, champ = nom[len("classe:"):].rpartition(".")
    if not numero or not champ:
        return [f"{chemin} : « {brut} » doit s'écrire « {{{{classe:<n>.<champ>}}}} »"]
    if not numero.isdigit() or int(numero) < 1:
        return [
            f"{chemin} : « {brut} » : « {numero} » n'est pas un numéro de classe. "
            "Les classes sont numérotées de 1 à 8, par sévérité croissante"
        ]
    if champ not in CHAMPS_CLASSE:
        return [
            f"{chemin} : « {brut} » : « {champ} » n'est pas un champ de classe. "
            f"Admis : {', '.join(CHAMPS_CLASSE)}"
        ]
    return []


def _verifier_placeholder_indicateur(nom, brut, chemin, colonnes):
    indicateur, _, champ = nom[len("indicateur:"):].rpartition(".")
    if not indicateur or not champ:
        return [
            f"{chemin} : « {brut} » doit s'écrire « {{{{indicateur:<nom>.<champ>}}}} », "
            "le nom étant celui qu'affiche le tableau de bord"
        ], []
    if champ not in CHAMPS_INDICATEUR:
        return [
            f"{chemin} : « {brut} » : « {champ} » n'est pas un champ d'indicateur. "
            f"Admis : {', '.join(CHAMPS_INDICATEUR)}"
        ], []
    # Colonne inconnue : **avertissement**, pour la même raison que partout
    # ailleurs dans ce gardien — un indicateur existe pour une méthode et pas
    # pour une autre, et un plan appartient à un groupe qui en mêle plusieurs.
    if colonnes is not None and indicateur not in colonnes:
        return [], [
            f"{chemin} : « {brut} » nomme « {indicateur} », qu'aucune méthode de ce "
            "groupe ne déclare ; le rapport n'aurait rien à y mettre"
        ]
    return [], []


def _avertir_chiffre_ecrit(texte, chemin):
    """Un chiffre écrit à la main, hors placeholder.

    Avertissement et non refus : une date, un « 3 priorités », un « § 4 » sont
    légitimes. Mais le silence laisserait entrer un chiffre **inventé** dans un
    document qui a l'air vérifié — et c'est un modèle qui écrit ces textes. Un
    seul avertissement par texte, avec l'extrait : vingt lignes de reproches sur
    un paragraphe ne seraient pas lues.
    """
    trouve = _CHIFFRE_ECRIT.search(_PLACEHOLDER.sub(" ", texte))
    if not trouve:
        return []
    debut = max(0, trouve.start() - _EXTRAIT // 2)
    extrait = _PLACEHOLDER.sub(" ", texte)[debut:debut + _EXTRAIT].strip()
    return [
        f"{chemin} : « …{extrait}… » porte le chiffre « {trouve.group()} » hors "
        "placeholder. Le rapport ne saura pas le recalculer : s'il décrit le parc, "
        "écrivez-le en placeholder ; sinon, c'est volontaire et cet avertissement "
        "n'attend rien"
    ]
