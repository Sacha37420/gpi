"""
Forme attendue des deux templates d'affichage, en JSON Schema.

**Source.** Ces schémas sont la transcription des modèles TypeScript, qui sont
la seule description existante de ces objets :

* `frontend/src/app/shared/identity-card/identity-card-template.model.ts`
* `frontend/src/app/shared/dashboard/dashboard-template.model.ts`

Ils sont tenus de rester d'accord avec eux. Les deux jeux de constantes par
défaut (`default-template.const.ts`, `default-dashboard-template.const.ts`)
sont la référence vivante : les tests les rejouent, et un schéma qui refuserait
le template par défaut serait faux par construction.

**Deux formes pour les mêmes règles.** `*_SCHEMA` décrit l'enveloppe et laisse
les éléments en objets génériques : le gardien les répartit lui-même par leur
`type` vers `ELEMENTS_*`, ce qui donne des messages qui nomment le fautif
(`$.elements[3].config.traces[0] : propriété requise « color » absente`).
`schema_generation_*()` reconstruit la même chose avec un `anyOf` complet,
forme nécessaire pour contraindre une génération, mais dont l'échec ne dit que
« ne correspond à aucune branche ». Même règle, deux usages.

**Pourquoi `additionalProperties: false` partout.** Une clé optionnelle mal
orthographiée est invisible : `auto_patern` au lieu de `auto_pattern` ne
provoque aucune erreur, le renderer applique silencieusement le motif par
défaut et le graphique affiche les mauvais axes. C'est exactement la faute
qu'un modèle commet, et la seule façon de la voir est de refuser toute clé non
prévue.

**Ce que ces schémas ne peuvent pas dire.** Le validateur employé
(`albert.json_guard`) ignore `pattern`, `patternProperties` et
`propertyNames` ; les contrôles qui en auraient besoin — format d'un
identifiant, compilation d'une expression régulière, cohérence entre un
contenu HTML et ses placeholders, forme d'un type de compteur — sont en Python
dans [guard.py](guard.py). Un schéma ne doit jamais être plus subtil que son
validateur.

**Deux familles d'éléments, deux régimes.** Les éléments d'affichage
historiques (`html`, `image`, `plotly_radar`, `advice`, `alert`, et les cinq
du tableau de bord) nomment des **colonnes du parc** : leur vocabulaire est
celui du groupe, fermé à l'appel par `fermer_les_champs`, et leurs valeurs
passent par les endpoints de valeurs et par le masquage. Les éléments de
module (préfixes `pr_` et `bt_`, ajoutés le 2026-11-24) nomment des
**grandeurs des deux modules métier** : leur vocabulaire est fermé ici, en
dur, et leurs données passent par un endpoint de lecture dont l'autorisation
est le template lui-même — voir [capacites.py](capacites.py), qui est la
charnière de ce dispositif et explique pourquoi il ouvre le bilan thermique
aux membres d'un groupe sans ouvrir son module.
"""

# ── Briques communes ─────────────────────────────────────────────────────────

#: `order` est un numéro de ligne visuelle, pas un index : deux éléments de même
#: `order` partagent une ligne. Un flottant est accepté — c'est la façon la plus
#: simple d'insérer un élément entre deux autres sans renuméroter.
_POSITION = {
    "type": "object",
    "required": ["col", "col_span", "order"],
    "additionalProperties": False,
    "properties": {
        "col": {"type": "integer", "minimum": 1},
        "col_span": {"type": "integer", "minimum": 1},
        "order": {"type": "number"},
    },
}

_LEGENDE = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "show": {"type": "boolean"},
        "position": {"type": "string", "enum": ["bottom", "right", "top"]},
    },
}

_GRILLE_AXE = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"show": {"type": "boolean"}, "color": {"type": "string"}},
}

_GRILLE_RADAR = {
    "type": "object",
    "additionalProperties": False,
    "properties": {"angular": _GRILLE_AXE, "radial": _GRILLE_AXE},
}

_ZONE_FOND = {
    "type": "object",
    "required": ["rMin", "rMax", "color"],
    "additionalProperties": False,
    "properties": {
        "rMin": {"type": "number"},
        "rMax": {"type": "number"},
        "color": {"type": "string", "minLength": 1},
    },
}

#: `[min, max]` : un couple, pas une liste de longueur libre.
_INTERVALLE_RADIAL = {
    "type": "array",
    "minItems": 2,
    "maxItems": 2,
    "items": {"type": "number"},
}

#: Transformations de libellé d'axe. La forme exacte vit dans
#: `shared/utils/label-transforms.ts` ; on ne vérifie ici que la structure
#: minimale, le détail restant au frontend qui l'applique.
_TRANSFORMATIONS_LIBELLE = {
    "type": "array",
    "items": {"type": "object"},
}

#: `'auto' | string[]` — les deux seules formes que `resolveParams` sait lire.
#: Toute autre valeur rend `params` indéfini et fait planter l'élément.
_SELECTEUR_PARAMETRES = {
    "anyOf": [
        {"type": "string", "const": "auto"},
        {"type": "array", "items": {"type": "string", "minLength": 1}},
    ]
}

#: Longueur maximale d'un contenu HTML d'élément. Volontairement large : il
#: s'agit d'arrêter l'accident (un document collé par erreur), pas de brider la
#: mise en forme. Le template entier est borné séparément par le gardien.
CONTENU_MAX = 20_000


# ── Éléments de module : le vocabulaire fermé ────────────────────────────────
#
# Les éléments de module (préfixes `pr_` et `bt_`) ne nomment **aucune colonne
# du parc** : ils lisent les résultats des deux modules métier, par les blocs
# que `capacites.py` autorise. D'où deux propriétés qui comptent :
#
# 1. `fermer_les_champs` ne les touche pas. Il ne reconnaît que `field` et
#    `parameters` ; aucun élément de module ne porte l'un de ces deux noms, et
#    ce n'est pas un hasard — un réglage de module qui s'appellerait
#    `parameters` se ferait réécrire en énumération de colonnes à la première
#    génération, et l'élément deviendrait inconstructible par l'assistant.
# 2. Leurs énumérations sont fermées **ici**, en dur, parce qu'elles décrivent
#    des grandeurs physiques et non des données de parc. Un modèle ne peut donc
#    pas inventer un indicateur : il n'a que cette liste, à l'écriture comme à
#    la génération.

#: Les dix vérifications du contrôle qualité des Performances réelles.
#: **Miroir** des noms que `rp_quality_check._upsert_result` écrit dans
#: `{groupe}quality_results`, et de `CHECK_LABELS` côté frontend. Un nom hors
#: de cette liste ne désignerait aucune ligne : la colonne resterait vide, ce
#: qui ressemble à « tout va bien ».
CHECKS_QUALITE = (
    "electricity_monthly_coverage",
    "heating_or_dju_check",
    "consumption_per_m2",
    "monthly_nonneg",
    "data_duration_days",
    "max_gap_hours",
    "data_duration_days_cold",
    "max_gap_hours_cold",
    "data_duration_days_hot",
    "max_gap_hours_hot",
)

#: Les indicateurs d'un résultat de bilan thermique qu'une fiche peut montrer.
#:
#: **Miroir des clés du CATALOGUE** (`transversalite.catalogue._entrees_bt_globaux`
#: et `SEUILS_DH_C`), et non des clés brutes de `ThermalResult.indicators`. La
#: nuance a une conséquence concrète : les degrés-heures sont stockés imbriqués
#: (`indicators['degree_hours']['26']['total_ch']`), là où le catalogue — donc
#: les colonnes du parc, donc ce que l'utilisateur voit partout ailleurs — les
#: nomme `dh_26` et `dh_28`. C'est l'endpoint de lecture qui aplatit, dans
#: `lecture_modules.besoins()` ; le template, lui, nomme la grandeur comme le
#: reste de la plateforme la nomme. Choisir ici les clés brutes du solveur
#: aurait obligé l'administrateur à connaître deux vocabulaires pour la même
#: grandeur.
#:
#: Les deux ratios surfaciques valent `None` quand le bâtiment n'a pas de
#: surface de référence : c'est le renderer qui le dit, pas le schéma.
INDICATEURS_BT = (
    "heating_kwh",
    "cooling_kwh",
    "heating_kwh_m2",
    "cooling_kwh_m2",
    "heating_kwh_b",
    "reference_area_m2",
    "t_air_max_a_c",
    "t_air_max_b_c",
    "dh_26",
    "dh_28",
)

#: Les indicateurs de la série météo d'une étude, lus sur
#: `ThermalWeather.fetch_info['summary']`.
GRANDEURS_METEO_BT = (
    "t_mean_c",
    "t_min_c",
    "t_max_c",
    "ghi_kwh_m2",
    "days",
)

#: Les grandeurs d'un résultat d'analyse de performance. `gain_pct` n'est pas
#: stocké : il est calculé au rendu comme (théorique − réel) / théorique, et
#: vaut `None` quand le théorique est nul — cas réel d'un poste hors saison de
#: chauffe, où le gain en pourcent n'a pas de valeur plutôt que d'en avoir une
#: infinie.
GRANDEURS_GAINS_PR = (
    "gain_kwh",
    "gain_pct",
    "conso_mesuree_kwh",
    "conso_theorique_kwh",
)

#: Les trois statistiques de degrés-heures mesurés projetées par la
#: transversalité. Miroir de `transversalite.catalogue.STATS_DH`.
STATS_DH_PR = ("min", "moy", "max")

#: Les trois courbes journalières de la série météo
#: (`ThermalWeather.fetch_info['daily']`).
COURBES_METEO_BT = ("t_min", "t_mean", "t_max")

#: Population d'un élément de module du tableau de bord.
#:
#: **Pourquoi `filtre_final` est la seule valeur des éléments de performance
#: réelle.** Un parc porte des relevés de capteurs sur une poignée de
#: bâtiments, parfois trois sur six cents. Une distribution de gains calculée
#: « sur le parc » décrirait donc surtout des bâtiments sans compteur, et sa
#: moyenne serait un artefact du filtre, pas une lecture. La décision prise est
#: de n'autoriser que la population des **deux** filtres : celle que
#: l'utilisateur a réduite à ce qu'il veut comparer. Le gardien refuse toute
#: autre valeur, et le schéma n'en propose aucune.
POPULATION_FILTRE_FINAL = "filtre_final"
POPULATIONS_PARC = (POPULATION_FILTRE_FINAL, "filtre_principal", "parc")

#: Un type de compteur. L'énumération est **ouverte** : `rp_import_prepare`
#: accepte des types personnalisés (`^[a-z0-9_]{1,50}$`) en plus des seize
#: types connus. Le schéma ne peut donc que borner la longueur ; c'est le
#: gardien qui vérifie la forme, parce que `json_guard` ignore `pattern`.
LONGUEUR_TYPE_COMPTEUR = 50

#: Bornes d'affichage d'un élément de module. Ce ne sont pas des plafonds de
#: lecture — le volume transmis est décidé par `capacites.py`, jamais par ces
#: valeurs — mais des garde-fous de lisibilité : un tableau de 400 mois sur une
#: fiche n'est pas une fiche.
MAX_MOIS_RELEVES = 120
MAX_ANNEES_QUALITE = 20
MAX_LIGNES_TABLEAU = 2000

_HAUTEUR = {"type": "number", "minimum": 1}

#: Socle commun aux éléments de module : identité, position, titre, hauteur et
#: bouton d'export. `parameters` en est **volontairement absent** (voir en tête
#: de section).
_BASE_MODULE = {
    "id": {"type": "string", "minLength": 1, "maxLength": 64},
    "position": _POSITION,
    "title": {"type": "string"},
    "height_px": _HAUTEUR,
    "show_export": {"type": "boolean"},
}


def _enum(valeurs):
    return {"type": "string", "enum": list(valeurs)}


def _liste_enum(valeurs, minimum=1):
    """Une liste non vide de valeurs d'une énumération fermée.

    `minItems` à 1 par défaut : une liste vide ne veut pas dire « toutes » —
    elle produirait un élément vide, et c'est la faute qu'on veut voir refusée
    plutôt que rendue. L'absence de la clé, elle, peut signifier « toutes »,
    et chaque élément dit laquelle des deux lectures il applique.
    """
    return {
        "type": "array",
        "minItems": minimum,
        "maxItems": len(valeurs),
        "items": _enum(valeurs),
    }


#: Les trois façons de montrer une distribution de parc. « tableau » est le
#: récapitulatif demandé (min, quartiles, médiane, moyenne, max, comptes) ;
#: « boites » et « histogramme » réemploient les tracés Plotly du tableau de
#: bord. Aucune n'applique les catégories de note (seuils 1,5 / 2,5 / 3,5) :
#: ces éléments portent des unités physiques, décision du 2026-11-24.
_AFFICHAGE_DIST = _enum(["tableau", "boites", "histogramme"])


# ── Carte d'identité : un schéma par type d'élément ──────────────────────────

_BASE_ELEMENT_CARTE = {
    "id": {"type": "string", "minLength": 1, "maxLength": 64},
    "position": _POSITION,
}

#: Les neuf clés de `BuildingAdminData`. Liste **fermée** : `resolveField` fait
#: `adminData[field.substring(6)]`, donc un `admin.` suivi d'autre chose rend
#: toujours `null` et affiche « Non renseigné » sans rien signaler.
CHAMPS_ADMIN = (
    "nomEtablissement",
    "usage",
    "adresse",
    "commune",
    "gestionnaire",
    "anneeConstruction",
    "nombreOccupants",
    "surface",
    "photo",
)

#: Les trois identifiants du triplet, reconnus par `resolveField` avant tout
#: le reste.
CHAMPS_TRIPLET = ("$id_site", "$id_batiment", "$id_section")

_REFERENCE_CHAMP = {
    "type": "object",
    "required": ["placeholder", "field"],
    "additionalProperties": False,
    "properties": {
        "placeholder": {"type": "string", "minLength": 1},
        "field": {"type": "string", "minLength": 1},
        "fallback": {"type": "string"},
    },
}

_TRACE_RADAR = {
    "type": "object",
    "required": ["label", "value_type", "color", "fill_color"],
    "additionalProperties": False,
    "properties": {
        "label": {"type": "string", "minLength": 1},
        "value_type": {"type": "string", "enum": ["actual", "potential"]},
        "color": {"type": "string", "minLength": 1},
        "fill_color": {"type": "string", "minLength": 1},
        "line_width": {"type": "number", "minimum": 0},
    },
}

_AXE_RADAR = {
    "type": "object",
    "required": ["label", "field"],
    "additionalProperties": False,
    "properties": {
        "label": {"type": "string"},
        "field": {"type": "string", "minLength": 1},
    },
}

_CONFIG_RADAR_CARTE = {
    "type": "object",
    "required": ["radial_range", "traces", "axes"],
    "additionalProperties": False,
    "properties": {
        "radial_range": _INTERVALLE_RADIAL,
        "background_zones": {"type": "array", "items": _ZONE_FOND},
        "traces": {"type": "array", "minItems": 1, "items": _TRACE_RADAR},
        "axes": {
            "anyOf": [
                {"type": "string", "const": "auto"},
                {"type": "array", "items": _AXE_RADAR},
            ]
        },
        "auto_pattern": {"type": "string"},
        "auto_label_transforms": _TRANSFORMATIONS_LIBELLE,
        "title": {"type": "string"},
        "label_max_length": {"type": "integer", "minimum": 0},
        "radial_decimals": {"type": "integer", "minimum": 0},
        "axis_font_size": {"type": "number", "minimum": 1},
        "legend": _LEGENDE,
        "grid": _GRILLE_RADAR,
        "show_export": {"type": "boolean"},
    },
}

#: `object-fit` est recopié tel quel dans le style CSS. Une valeur hors de ces
#: cinq mots-clés est ignorée par le navigateur, qui retombe sur `fill` : le
#: cadrage voulu est perdu sans que rien ne le dise.
_OBJECT_FIT = ["fill", "contain", "cover", "none", "scale-down"]

ELEMENTS_CARTE = {
    "html": {
        "type": "object",
        "required": ["id", "type", "position", "content", "fields"],
        "additionalProperties": False,
        "properties": {
            **_BASE_ELEMENT_CARTE,
            "type": {"type": "string", "const": "html"},
            "content": {"type": "string", "maxLength": CONTENU_MAX},
            "fields": {"type": "array", "items": _REFERENCE_CHAMP},
        },
    },
    "image": {
        "type": "object",
        "required": ["id", "type", "position", "field"],
        "additionalProperties": False,
        "properties": {
            **_BASE_ELEMENT_CARTE,
            "type": {"type": "string", "const": "image"},
            "field": {"type": "string", "minLength": 1},
            "alt": {"type": "string"},
            "height_px": {"type": "number", "minimum": 1},
            "object_fit": {"type": "string", "enum": _OBJECT_FIT},
        },
    },
    "plotly_radar": {
        "type": "object",
        "required": ["id", "type", "position", "config"],
        "additionalProperties": False,
        "properties": {
            **_BASE_ELEMENT_CARTE,
            "type": {"type": "string", "const": "plotly_radar"},
            "height_px": {"type": "number", "minimum": 1},
            "config": _CONFIG_RADAR_CARTE,
        },
    },
    "advice": {
        "type": "object",
        "required": ["id", "type", "position", "parameters"],
        "additionalProperties": False,
        "properties": {
            **_BASE_ELEMENT_CARTE,
            "type": {"type": "string", "const": "advice"},
            "parameters": _SELECTEUR_PARAMETRES,
            "auto_pattern": {"type": "string"},
            "kind_id": {
                "anyOf": [
                    {"type": "integer"},
                    {"type": "string", "const": "current"},
                ]
            },
            "title": {"type": "string"},
        },
    },
    "alert": {
        "type": "object",
        "required": ["id", "type", "position", "parameters"],
        "additionalProperties": False,
        "properties": {
            **_BASE_ELEMENT_CARTE,
            "type": {"type": "string", "const": "alert"},
            "parameters": _SELECTEUR_PARAMETRES,
            "auto_pattern": {"type": "string"},
            "title": {"type": "string"},
        },
    },
    # ── Performances réelles ─────────────────────────────────────────────────
    #
    # Ces quatre éléments lisent les résultats du module, par le bloc que
    # `capacites.BLOCS_CARTE` leur associe. Les poser dans le template d'un
    # groupe ouvre la lecture de ce bloc à **tous ses membres**, sur **tous ses
    # bâtiments** : c'est le modèle d'autorisation, et l'éditeur le dit.
    "pr_releves": {
        "type": "object",
        "required": ["id", "type", "position", "agregation"],
        "additionalProperties": False,
        "properties": {
            **_BASE_MODULE,
            "type": {"type": "string", "const": "pr_releves"},
            # Le seul réglage de template qui change le VOLUME transmis :
            # `brut` fait envoyer les relevés point par point, `mensuel` leurs
            # totaux. Un pas de dix minutes sur dix ans fait des mégaoctets
            # par fiche ; le mensuel tient en quelques kilo-octets.
            # `capacites.capacites_de_la_carte` est le seul endroit qui le lit.
            "agregation": _enum(["mensuel", "brut"]),
            # Types de compteurs montrés. Absent : tous. Énumération OUVERTE
            # (types personnalisés à l'import), d'où la seule borne de
            # longueur ici et la vérification de forme dans le gardien.
            "meter_types": {
                "type": "array",
                "items": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": LONGUEUR_TYPE_COMPTEUR,
                },
            },
            "mois": {"type": "integer", "minimum": 1, "maximum": MAX_MOIS_RELEVES},
            "max_lignes": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_LIGNES_TABLEAU,
            },
        },
    },
    "pr_qualite": {
        "type": "object",
        "required": ["id", "type", "position"],
        "additionalProperties": False,
        "properties": {
            **_BASE_MODULE,
            "type": {"type": "string", "const": "pr_qualite"},
            "annees": {
                "type": "integer",
                "minimum": 1,
                "maximum": MAX_ANNEES_QUALITE,
            },
            # Absent : les vérifications pertinentes pour le type de chaque
            # compteur, comme le fait la page du module. Une liste explicite
            # montre ces colonnes et elles seules — y compris vides, ce qui
            # est parfois l'information cherchée.
            "verifications": _liste_enum(CHECKS_QUALITE),
            "montrer_messages": {"type": "boolean"},
        },
    },
    "pr_gains": {
        "type": "object",
        "required": ["id", "type", "position", "affichage"],
        "additionalProperties": False,
        "properties": {
            **_BASE_MODULE,
            "type": {"type": "string", "const": "pr_gains"},
            "affichage": _enum(["tableau", "graphique", "les_deux"]),
            # Année de travail montrée. « derniere » suit le parc sans
            # retoucher le template chaque année — c'est le défaut attendu.
            "annee": {
                "anyOf": [
                    {"type": "integer", "minimum": 1900, "maximum": 2200},
                    {"type": "string", "const": "derniere"},
                ]
            },
            "par_compteur": {"type": "boolean"},
            "montrer_climat": {"type": "boolean"},
            # Les trois indicateurs IPMVP du modèle, avec leur critère. Sans
            # eux, un gain s'affiche sans qu'on sache si son modèle tient.
            "montrer_qualite_modele": {"type": "boolean"},
        },
    },
    "pr_degres_heures": {
        "type": "object",
        "required": ["id", "type", "position", "mode"],
        "additionalProperties": False,
        "properties": {
            **_BASE_MODULE,
            "type": {"type": "string", "const": "pr_degres_heures"},
            "mode": _enum(["chauffage", "refroidissement", "les_deux"]),
            "affichage": _enum(["tuiles", "tableau", "graphique"]),
            # Les sondes que le contrôle qualité a écartées, et pourquoi. Un
            # total de degrés-heures sans ce compte se lit comme s'il portait
            # sur toutes les sondes du bâtiment.
            "montrer_sondes_ecartees": {"type": "boolean"},
        },
    },
    # ── Bilan thermique ─────────────────────────────────────────────────────
    "bt_besoins": {
        "type": "object",
        "required": ["id", "type", "position", "indicateurs"],
        "additionalProperties": False,
        "properties": {
            **_BASE_MODULE,
            "type": {"type": "string", "const": "bt_besoins"},
            "indicateurs": {
                "anyOf": [
                    {"type": "string", "const": "auto"},
                    _liste_enum(INDICATEURS_BT),
                ]
            },
            "affichage": _enum(["tuiles", "tableau"]),
            # Le bilan de l'air par poste, et son erreur de bouclage. Le
            # bouclage est un indicateur de qualité du CALCUL, pas du
            # bâtiment : le renderer le dit, comme la page du module.
            "montrer_bilan": {"type": "boolean"},
            # La bannière « résultat périmé » et son motif. Désactivable, mais
            # le gardien avertit : un besoin périmé ne décrit plus le bâtiment.
            "montrer_peremption": {"type": "boolean"},
        },
    },
    "bt_flux": {
        "type": "object",
        "required": ["id", "type", "position", "saison"],
        "additionalProperties": False,
        "properties": {
            **_BASE_MODULE,
            "type": {"type": "string", "const": "bt_flux"},
            # « bascule » rend le contrôle segmenté hiver/été de la page du
            # module ; les deux autres figent une saison, ce qu'attend une
            # fiche imprimée.
            "saison": _enum(["hiver", "ete", "bascule"]),
            "montrer_legende": {"type": "boolean"},
            # Pas de réglage « interactif » : `mesh-viewer` est toujours
            # manipulable, et déclarer un booléen qui ne décrit que le
            # comportement par défaut donne un contrôle mort — l'assistant le
            # produirait, l'administrateur le décocherait, et rien ne
            # changerait. Un mode statique serait un travail sur le composant,
            # pas une option de template.
        },
    },
    "bt_meteo": {
        "type": "object",
        "required": ["id", "type", "position", "affichage"],
        "additionalProperties": False,
        "properties": {
            **_BASE_MODULE,
            "type": {"type": "string", "const": "bt_meteo"},
            "affichage": _enum(["tuiles", "graphique", "les_deux"]),
            "courbes": _liste_enum(COURBES_METEO_BT),
        },
    },
    "bt_enveloppe": {
        "type": "object",
        "required": ["id", "type", "position", "vue"],
        "additionalProperties": False,
        "properties": {
            **_BASE_MODULE,
            "type": {"type": "string", "const": "bt_enveloppe"},
            # Ce réglage change le VOLUME transmis, pas seulement le dessin :
            # la scène porte végétation, terrain et bâtiments voisins. Il est
            # donc remonté par `capacites.capacites_de_la_carte`, au même titre
            # que `brut` sur les relevés.
            "vue": _enum(["enveloppe", "environnement", "les_deux"]),
            "colorer_parois": {"type": "boolean"},
            # Pas de « interactif » ici non plus : même raison que sur le flux.
        },
    },
    "bt_sol": {
        "type": "object",
        "required": ["id", "type", "position"],
        "additionalProperties": False,
        "properties": {
            **_BASE_MODULE,
            "type": {"type": "string", "const": "bt_sol"},
            # La colonne de sol n'a pas toujours atteint le régime périodique.
            # Le signaler est le défaut, parce qu'une courbe non convergée
            # n'est pas une courbe fausse : c'est une courbe incertaine.
            "montrer_convergence": {"type": "boolean"},
        },
    },
}

#: Enveloppe. `elements` reste une liste d'objets génériques : le gardien
#: répartit chaque élément vers `ELEMENTS_CARTE[type]`. `card` est requis parce
#: que `getGridStyle()` lit `this.template.card.grid_cols` sans garde.
CARTE_SCHEMA = {
    "type": "object",
    "required": ["version", "card", "elements"],
    "additionalProperties": False,
    "properties": {
        "version": {"type": "string", "minLength": 1},
        "card": {
            "type": "object",
            "required": ["max_width_px", "grid_cols", "gap_px"],
            "additionalProperties": False,
            "properties": {
                "max_width_px": {"type": "number", "minimum": 1},
                "grid_cols": {"type": "integer", "minimum": 1, "maximum": 48},
                "gap_px": {"type": "number", "minimum": 0},
                "background_color": {"type": "string"},
                "border_radius_px": {"type": "number", "minimum": 0},
                "padding_px": {"type": "number", "minimum": 0},
            },
        },
        "elements": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "type", "position"],
                "properties": {"type": {"type": "string", "enum": list(ELEMENTS_CARTE)}},
            },
        },
    },
}


# ── Tableau de bord : un schéma par type d'élément ───────────────────────────

_CONFIG_DATASET = {
    "type": "object",
    "required": ["show"],
    "additionalProperties": False,
    "properties": {
        "show": {"type": "boolean"},
        "label": {"type": "string"},
        "color": {"type": "string"},
        "fill_color": {"type": "string"},
    },
}

#: `isBoxParamEmpty` fait `el.datasets[key].show` sur les trois clés sans
#: garde : il en manque une et l'élément plante. Les trois sont donc requises.
_TROIS_DATASETS = {
    "type": "object",
    "required": ["no_filter", "principal_filter", "secondary_filter"],
    "additionalProperties": False,
    "properties": {
        "no_filter": _CONFIG_DATASET,
        "principal_filter": _CONFIG_DATASET,
        "secondary_filter": _CONFIG_DATASET,
    },
}

#: Camemberts et tableau de statistiques n'ont pas besoin de couleur de trace :
#: leurs datasets sont de simples booléens.
_TROIS_DATASETS_BOOLEENS = {
    "type": "object",
    "required": ["no_filter", "principal_filter", "secondary_filter"],
    "additionalProperties": False,
    "properties": {
        "no_filter": {"type": "boolean"},
        "principal_filter": {"type": "boolean"},
        "secondary_filter": {"type": "boolean"},
    },
}

_LIBELLES_DATASETS = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "no_filter": {"type": "string"},
        "principal_filter": {"type": "string"},
        "secondary_filter": {"type": "string"},
    },
}

#: Les cinq catégories que `renderPieCharts` construit, en dur, à partir de
#: `StatisticalData.categories`. Une couleur déclarée sous un autre nom ne sera
#: jamais lue ; une catégorie sans couleur tombe sur `#ccc`.
CATEGORIES_STATISTIQUES = (
    "Incomplets",
    "Très bons",
    "Bons",
    "Mauvais",
    "Très mauvais",
)

#: Les neuf colonnes possibles du tableau de statistiques (`StatField`).
CHAMPS_STATISTIQUES = (
    "mean",
    "median",
    "q1",
    "q3",
    "min",
    "max",
    "valid_count",
    "null_count",
    "categories",
)

_BASE_ELEMENT_TABLEAU = {
    "id": {"type": "string", "minLength": 1, "maxLength": 64},
    "position": _POSITION,
    "title": {"type": "string"},
}

#: Tout élément non-`html` passe par `resolveParams`, qui lit `el.parameters`
#: puis `params.length` : `parameters` absent fait planter l'élément.
_BASE_PARAMETREE = {
    **_BASE_ELEMENT_TABLEAU,
    "parameters": _SELECTEUR_PARAMETRES,
    "auto_pattern": {"type": "string"},
    "height_px": {"type": "number", "minimum": 1},
    "legend": _LEGENDE,
    "show_export": {"type": "boolean"},
}

ELEMENTS_TABLEAU = {
    "radar_global": {
        "type": "object",
        "required": ["id", "type", "position", "parameters", "radial_range", "datasets"],
        "additionalProperties": False,
        "properties": {
            **_BASE_PARAMETREE,
            "type": {"type": "string", "const": "radar_global"},
            "radial_range": _INTERVALLE_RADIAL,
            "background_zones": {"type": "array", "items": _ZONE_FOND},
            "datasets": _TROIS_DATASETS,
            "grid": _GRILLE_RADAR,
            "radial_decimals": {"type": "integer", "minimum": 0},
            "axis_font_size": {"type": "number", "minimum": 1},
            "axis_sort": {
                "type": "string",
                "enum": ["none", "alpha", "mean_asc", "mean_desc"],
            },
            "label_max_length": {"type": "integer", "minimum": 0},
            "auto_label_transforms": _TRANSFORMATIONS_LIBELLE,
        },
    },
    "box_chart": {
        "type": "object",
        "required": ["id", "type", "position", "parameters", "datasets"],
        "additionalProperties": False,
        "properties": {
            **_BASE_PARAMETREE,
            "type": {"type": "string", "const": "box_chart"},
            "datasets": _TROIS_DATASETS,
            "boxmean": {"type": "boolean"},
            "orientation": {"type": "string", "enum": ["v", "h"]},
            "dataset_labels": _LIBELLES_DATASETS,
        },
    },
    "pie_chart": {
        "type": "object",
        "required": ["id", "type", "position", "parameters", "category_colors", "datasets"],
        "additionalProperties": False,
        "properties": {
            **_BASE_PARAMETREE,
            "type": {"type": "string", "const": "pie_chart"},
            "category_colors": {"type": "object"},
            "textinfo": {"type": "string"},
            "hole": {"type": "number", "minimum": 0, "maximum": 0.95},
            "datasets": _TROIS_DATASETS_BOOLEENS,
        },
    },
    "stat_summary": {
        "type": "object",
        "required": ["id", "type", "position", "parameters", "show_fields", "datasets"],
        "additionalProperties": False,
        "properties": {
            **_BASE_ELEMENT_TABLEAU,
            "type": {"type": "string", "const": "stat_summary"},
            "parameters": _SELECTEUR_PARAMETRES,
            "auto_pattern": {"type": "string"},
            "show_fields": {
                "type": "array",
                "minItems": 1,
                "items": {"type": "string", "enum": list(CHAMPS_STATISTIQUES)},
            },
            "datasets": _TROIS_DATASETS_BOOLEENS,
        },
    },
    "dist_chart": {
        "type": "object",
        "required": ["id", "type", "position", "parameters"],
        "additionalProperties": False,
        "properties": {
            **_BASE_PARAMETREE,
            "type": {"type": "string", "const": "dist_chart"},
            "bins": {"type": "integer", "minimum": 1},
            "x_label": {"type": "string"},
            "y_label": {"type": "string"},
            "dataset_labels": _LIBELLES_DATASETS,
            "colors": {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "no_filter": {"type": "string"},
                    "principal_filter": {"type": "string"},
                    "secondary_filter": {"type": "string"},
                },
            },
            "show_excluded": {"type": "boolean"},
            "use_category_colors": {"type": "boolean"},
            "category_thresholds": {
                "type": "object",
                "required": ["tres_bons", "bons", "mauvais"],
                "additionalProperties": False,
                "properties": {
                    "tres_bons": {"type": "number"},
                    "bons": {"type": "number"},
                    "mauvais": {"type": "number"},
                },
            },
            "category_colors": {"type": "object"},
        },
    },
    "html": {
        "type": "object",
        "required": ["id", "type", "position", "content"],
        "additionalProperties": False,
        "properties": {
            **_BASE_ELEMENT_TABLEAU,
            "type": {"type": "string", "const": "html"},
            "content": {"type": "string", "maxLength": CONTENU_MAX},
        },
    },
    # ── Éléments de module (échelle du parc) ────────────────────────────────
    #
    # Quatre éléments, et quatre seulement, parce que ce sont les quatre dont
    # les données **ne sont pas dans le parc** :
    #
    # - le récapitulatif du contrôle qualité se lit sur
    #   `{groupe}quality_results`, que la transversalité ne projette pas ;
    # - les deux distributions de performance réelle doivent recouper le
    #   contrôle qualité sur les années du modèle de chaque compteur, jointure
    #   qu'aucune statistique sur colonne ne sait faire ;
    # - les indicateurs météo vivent dans `ThermalWeather.fetch_info`, jamais
    #   projetés non plus.
    #
    # **Ce qui n'est PAS ici, et pourquoi.** Les besoins, degrés-heures et
    # températures maximales du bilan thermique SONT des colonnes réservées du
    # parc (`transversalite.catalogue`). Ils n'ont donc pas d'élément propre :
    # ils se donnent en `parameters` d'un `stat_summary`, d'un `box_chart` ou
    # d'un `dist_chart`, désormais ouverts aux colonnes réservées. Un élément
    # de plus aurait dupliqué une machinerie qui existe, avec deux chemins à
    # garder d'accord — pour le même dessin.
    "pr_dqc_recap": {
        "type": "object",
        "required": ["id", "type", "position", "population"],
        "additionalProperties": False,
        "properties": {
            **_BASE_MODULE,
            "type": {"type": "string", "const": "pr_dqc_recap"},
            # Une seule valeur légale : voir POPULATION_FILTRE_FINAL. Requise
            # malgré cela, pour que le JSON du template dise lui-même sur
            # quelle population il porte — un lecteur ne devrait pas avoir à
            # connaître cette règle pour lire le template.
            "population": {"type": "string", "const": POPULATION_FILTRE_FINAL},
            "verifications": _liste_enum(CHECKS_QUALITE),
            # « Ce qu'il reste de fiable » : le compte de compteurs dont
            # aucune vérification pertinente n'échoue sur les années de leur
            # analyse. C'est la ligne qui donne son sens au tableau.
            "montrer_fiabilite": {"type": "boolean"},
            "montrer_par_type": {"type": "boolean"},
        },
    },
    "pr_gains_dist": {
        "type": "object",
        "required": ["id", "type", "position", "population", "grandeurs", "affichage"],
        "additionalProperties": False,
        "properties": {
            **_BASE_MODULE,
            "type": {"type": "string", "const": "pr_gains_dist"},
            "population": {"type": "string", "const": POPULATION_FILTRE_FINAL},
            "grandeurs": _liste_enum(GRANDEURS_GAINS_PR),
            "affichage": _AFFICHAGE_DIST,
            # Le recoupement demandé : un bâtiment dont un compteur échoue au
            # contrôle qualité sur une année de son modèle, ou sur son année de
            # travail, sort de la distribution et se compte à part. Le `-1`
            # n'existe que dans la réponse de l'endpoint — rien ne l'écrit
            # dans le parc, où il serait sommé comme −1 kWh par une formule.
            "exclure_dqc_invalide": {"type": "boolean"},
            "bins": {"type": "integer", "minimum": 1},
            "legend": _LEGENDE,
        },
    },
    "pr_dh_dist": {
        "type": "object",
        "required": [
            "id", "type", "position", "population", "mode", "statistiques", "affichage",
        ],
        "additionalProperties": False,
        "properties": {
            **_BASE_MODULE,
            "type": {"type": "string", "const": "pr_dh_dist"},
            "population": {"type": "string", "const": POPULATION_FILTRE_FINAL},
            "mode": _enum(["chauffage", "refroidissement", "les_deux"]),
            "statistiques": _liste_enum(STATS_DH_PR),
            "affichage": _AFFICHAGE_DIST,
            "exclure_dqc_invalide": {"type": "boolean"},
            "bins": {"type": "integer", "minimum": 1},
            "legend": _LEGENDE,
        },
    },
    "bt_meteo_dist": {
        "type": "object",
        "required": ["id", "type", "position", "population", "grandeurs", "affichage"],
        "additionalProperties": False,
        "properties": {
            **_BASE_MODULE,
            "type": {"type": "string", "const": "bt_meteo_dist"},
            # Les trois populations sont ouvertes ici : la météo existe pour
            # tout bâtiment étudié, et une distribution de parc y a du sens —
            # ce qui n'est pas le cas des relevés de capteurs.
            "population": _enum(POPULATIONS_PARC),
            "grandeurs": _liste_enum(GRANDEURS_METEO_BT),
            "affichage": _AFFICHAGE_DIST,
            "bins": {"type": "integer", "minimum": 1},
            "legend": _LEGENDE,
        },
    },
}

TABLEAU_SCHEMA = {
    "type": "object",
    "required": ["version", "dashboard", "elements"],
    "additionalProperties": False,
    "properties": {
        "version": {"type": "string", "minLength": 1},
        "dashboard": {
            "type": "object",
            "required": ["max_width_px", "grid_cols", "gap_px"],
            "additionalProperties": False,
            "properties": {
                "max_width_px": {"type": "number", "minimum": 1},
                "grid_cols": {"type": "integer", "minimum": 1, "maximum": 48},
                "gap_px": {"type": "number", "minimum": 0},
                "background_color": {"type": "string"},
                "padding_px": {"type": "number", "minimum": 0},
            },
        },
        "elements": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "type", "position"],
                "properties": {
                    "type": {"type": "string", "enum": list(ELEMENTS_TABLEAU)}
                },
            },
        },
        "kind_parameters": {"type": "object"},
    },
}


# ── Plan de rapport de parc ──────────────────────────────────────────────────
#
# **Un plan de rapport ne décrit aucun graphique.** Il cite les éléments du
# tableau de bord par leur identifiant, et il ordonne. C'est la seule raison
# pour laquelle « reproduire les graphiques sous les formes choisies dans
# l'analyse de parc » ne demande aucun code de dessin nouveau : il n'y a qu'une
# définition de chaque graphique, celle du `globaltemplate`, et le rapport n'en
# est qu'un ordre de passage.
#
# **Et il ne porte aucun chiffre.** Les valeurs arrivent par des placeholders
# d'un vocabulaire fermé, résolus au rendu depuis l'instantané — le même
# mécanisme que les `{{champ}}` de la carte d'identité. Un texte libre portant
# ses propres chiffres serait invérifiable, et c'est l'agent du lot 6 qui
# écrira ces textes : la fermeture du vocabulaire est ce qui l'empêche
# d'inventer une moyenne.

#: Plafond des fiches reproduites dans un rapport, et valeur par défaut. Chaque
#: fiche coûte quatre lectures et un appariement de jumeau (`buildCardData`), et
#: un document de cinquante fiches n'est plus un rapport. Au-delà du plafond,
#: c'est une **erreur** du gardien : l'export mettrait des minutes sans le dire.
FICHES_MAX = 20
FICHES_DEFAUT = 8

#: Longueur maximale d'un pied de page. Il tient sur une ou deux lignes au bas
#: de chaque page : au-delà, il mange le document.
PIED_MAX = 500

#: Les placeholders à nom fixe. Chacun se résout sur **un** champ de la réponse
#: de `/v1/parcinstantane`, et c'est ce qui rend cette liste close : un
#: placeholder de plus demande un champ de plus dans l'instantané.
PLACEHOLDERS_RAPPORT = (
    "parc.effectif",            # instantane.populations.parc
    "parc.filtre_principal",    # instantane.filtres_lisibles.principal
    "parc.filtre_secondaire",   # instantane.filtres_lisibles.secondaire
    "parc.date",                # instantane.date
    "croisement.classes",       # croisement.classes
    "croisement.methode",       # croisement.methode
    "croisement.effectif",      # croisement.effectif_analyse
    "croisement.ecartes",       # croisement.ecartes, les deux comptes additionnés
    "pires.nombre",             # longueur de croisement.pires
    "pires.liste",              # les identifiants lisibles des pires
    "methode.nom",              # le nom de la méthode du chapitre répété
)

#: `{{methode.nom}}` n'a de sens que dans un chapitre répété par méthode : nulle
#: part ailleurs il n'y a de méthode courante. Hors de là, il ne se résoudrait
#: sur rien et laisserait un trou dans le document — donc une erreur, pas un
#: avertissement.
PLACEHOLDERS_PAR_METHODE = ("methode.nom",)

#: Les champs d'une classe du croisement : `{{classe:3.distinctifs}}`. C'est ce
#: qui permet de **nommer** une famille de profils sans l'inventer.
CHAMPS_CLASSE = ("effectif", "severite", "distinctifs", "completude")

#: Les champs d'un indicateur : `{{indicateur:NOTE globale Enveloppe.moyenne}}`.
#: Le nom est un nom **d'affichage**, celui qu'un administrateur lit dans son
#: template ; le rendu le résout par `indicateurs[colonne].nom`.
CHAMPS_INDICATEUR = ("moyenne", "mediane", "q1", "q3", "incomplets", "renseignes")

#: Ce qu'une section de synthèse peut montrer du croisement.
PARTIES_SYNTHESE = ("classes", "classement", "non_analysables")

_IDENTIFIANTS_ELEMENTS = {"type": "array", "items": {"type": "string", "minLength": 1}}

#: Les cinq types de section. Même parti que `ELEMENTS_TABLEAU` : l'enveloppe
#: laisse les sections génériques, le gardien les répartit par leur `type`, et
#: les messages nomment le fautif (`$.sections[2].elements[0]`).
SECTIONS_RAPPORT = {
    "texte": {
        "type": "object",
        "required": ["id", "type", "contenu"],
        "additionalProperties": False,
        "properties": {
            "id": {"type": "string", "minLength": 1},
            "type": {"const": "texte"},
            "titre": {"type": "string"},
            "contenu": {"type": "string", "maxLength": CONTENU_MAX},
        },
    },
    "synthese": {
        "type": "object",
        "required": ["id", "type", "montrer"],
        "additionalProperties": False,
        "properties": {
            "id": {"type": "string", "minLength": 1},
            "type": {"const": "synthese"},
            "titre": {"type": "string"},
            # Pas de `minItems` : une liste vide est un **avertissement** du
            # gardien, pas un refus — on enregistre une section qu'on est en
            # train d'écrire.
            "montrer": {"type": "array", "items": _enum(PARTIES_SYNTHESE)},
        },
    },
    "chapitre": {
        "type": "object",
        "required": ["id", "type", "kind_id", "elements"],
        "additionalProperties": False,
        "properties": {
            "id": {"type": "string", "minLength": 1},
            "type": {"const": "chapitre"},
            "titre": {"type": "string"},
            # `'chaque'` répète la section pour chaque méthode de
            # `chapitres_par_methode` : c'est ce qui produit « par kind » sans
            # écrire treize chapitres à la main. `-1` est la vue « toutes
            # méthodes », celle des indicateurs finaux.
            "kind_id": {"anyOf": [{"type": "integer"}, {"const": "chaque"}]},
            "elements": _IDENTIFIANTS_ELEMENTS,
        },
    },
    "modules": {
        "type": "object",
        "required": ["id", "type", "elements"],
        "additionalProperties": False,
        "properties": {
            "id": {"type": "string", "minLength": 1},
            "type": {"const": "modules"},
            "titre": {"type": "string"},
            "elements": _IDENTIFIANTS_ELEMENTS,
        },
    },
    "fiches": {
        "type": "object",
        "required": ["id", "type", "source"],
        "additionalProperties": False,
        "properties": {
            "id": {"type": "string", "minLength": 1},
            "type": {"const": "fiches"},
            "titre": {"type": "string"},
            "source": _enum(("pires", "liste")),
            "batiments": {"type": "array", "items": {"type": "integer"}},
        },
    },
}

RAPPORT_SCHEMA = {
    "type": "object",
    "required": ["version", "sections"],
    "additionalProperties": False,
    "properties": {
        "version": {"type": "string", "minLength": 1},
        "couverture": {
            "type": "object",
            "required": ["titre"],
            "additionalProperties": False,
            "properties": {
                "titre": {"type": "string", "minLength": 1},
                "sous_titre": {"type": "string"},
                "image": {"type": "string"},
            },
        },
        "sommaire": {"type": "boolean"},
        "pied": {"type": "string", "maxLength": PIED_MAX},
        "sections": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "type"],
                "properties": {
                    "type": {"type": "string", "enum": list(SECTIONS_RAPPORT)}
                },
            },
        },
        "croisement": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "kind_id": {"type": "integer"},
                # `kmeans2` et non `kmeans` : c'est le nom que
                # `statistiques.croisement` rend dans `methode`, et deux
                # orthographes pour la même méthode finiraient par diverger.
                "methode": _enum(("auto", "ward", "kmeans2")),
                "classes": {"type": ["integer", "null"], "minimum": 2, "maximum": 8},
                "completude_min": {"type": "number", "minimum": 0, "maximum": 1},
                "pires": {"type": "integer", "minimum": 0, "maximum": 50},
            },
        },
        "fiches": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "nombre": {"type": "integer", "minimum": 0, "maximum": FICHES_MAX},
                "gabarit": _enum(("groupe", "defaut")),
                "elements_exclus": _IDENTIFIANTS_ELEMENTS,
            },
        },
        "chapitres_par_methode": {"type": "array", "items": {"type": "integer"}},
    },
}


# ── Page carte géographique ──────────────────────────────────────────────────

#: Les deux champs propres à la page carte. Le paramètre affiché change avec la
#: liste déroulante : un template ne peut pas le nommer en dur, mais il doit
#: pouvoir l'afficher — c'est ce que fait la bulle écrite en dur aujourd'hui
#: (`<b>${info.selectedParam} :</b> ${value}`).
CHAMPS_CARTE_SPECIAUX = ("$parametre", "$valeur")

#: Un contenu de bulle : même mécanisme que `HtmlCardElement` — HTML, table
#: `fields`, placeholders `{{…}}`. Volontairement le même : il y a déjà un
#: langage de template dans ce dépôt, documenté, typé et gardé côté serveur.
#: En inventer un second pour les bulles doublerait la surface à garder.
_CONTENU_BULLE = {
    "type": "object",
    "required": ["content", "fields"],
    "additionalProperties": False,
    "properties": {
        "content": {"type": "string", "maxLength": CONTENU_MAX},
        "fields": {"type": "array", "items": _REFERENCE_CHAMP},
    },
}

#: Une catégorie de la liste déroulante des cartes. `cartes` porte les **noms**
#: des cartes de la liste — celui de chaque règle (`regles_carto.noms_des_cartes`),
#: et le libellé des LCZ : c'est par son nom qu'on choisit une carte, et un
#: identifiant numérique changerait au réimport.
_CATEGORIE_CARTES = {
    "type": "object",
    "required": ["nom", "cartes"],
    "additionalProperties": False,
    "properties": {
        "nom": {"type": "string", "minLength": 1, "maxLength": 80},
        "ordre": {"type": "number"},
        "cartes": {"type": "array", "items": {"type": "string", "minLength": 1}},
    },
}

#: Les dix-sept classes de la nomenclature des zones climatiques locales
#: (Stewart & Oke) : dix types de bâti, sept couvertures du sol. L'énumération
#: est **fermée** : un coefficient porté par un code hors nomenclature ne
#: s'appliquerait à aucune maille, et serait donc un coefficient qui ne fait
#: rien — exactement le genre de réglage qu'on croit avoir posé.
CODES_LCZ = tuple(str(n) for n in range(1, 11)) + tuple("ABCDEFG")

#: Rayon maximal du tampon, en mètres. Généreux : les travaux sur l'îlot de
#: chaleur emploient 100 à 500 m. La borne n'est pas une opinion de méthode,
#: c'est un garde-fou — au-delà, le navigateur demanderait des dizaines de
#: tuiles au service exposant les LCZ pour chaque bâtiment du parc.
MAX_RAYON_LCZ = 2000

#: Le coefficient d'UN type de LCZ.
_COEFFICIENT_LCZ = {
    "type": "object",
    "required": ["lcz", "coefficient"],
    "additionalProperties": False,
    "properties": {
        "lcz": {"type": "string", "enum": list(CODES_LCZ)},
        "coefficient": {"type": "number"},
    },
}

#: Ce que « Appliquer » fait quand les LCZ sont affichées : la surface de
#: chaque type dans un tampon, puis `Σ coefficient × quantité + constante`
#: écrit dans `colonne`.
#:
#: `rayon_m` accepte 0 et `colonne` la chaîne vide : un formulaire à moitié
#: rempli doit pouvoir s'enregistrer. Ce sont des avertissements du gardien,
#: pas des refus — et la page carte, elle, refuse d'appliquer un calcul
#: incomplet plutôt que d'écrire des zéros sur un parc.
_CALCUL_LCZ = {
    "type": "object",
    "required": ["colonne", "rayon_m", "unite", "coefficients", "constante"],
    "additionalProperties": False,
    "properties": {
        "colonne": {"type": "string", "maxLength": 200},
        "rayon_m": {"type": "number", "minimum": 0, "maximum": MAX_RAYON_LCZ},
        "unite": {"type": "string", "enum": ["m2", "pourcent"]},
        "coefficients": {
            "type": "array",
            "items": _COEFFICIENT_LCZ,
            "maxItems": len(CODES_LCZ),
        },
        "constante": {"type": "number"},
        # Part minimale du tampon couverte par des LCZ pour qu'un bâtiment soit
        # écrit. Absente : 80. Un voisinage à moitié cartographié donne une
        # somme de surfaces mécaniquement plus faible, que plus rien ensuite ne
        # distinguerait d'une mesure sur voisinage complet.
        "couverture_min_pct": {"type": "number", "minimum": 0, "maximum": 100},
    },
}

#: Les LCZ du Cerema dans la liste des fonds. **Ce n'est pas un fond
#: enregistré** : il n'y a pas de table, pas d'import, et le serveur ne voit
#: jamais ces mailles — c'est le navigateur qui demande les **tuiles** du
#: service à `url`, les dépouille pixel par pixel et compte les surfaces.
#:
#: Les tuiles et non les polygones, parce que la couche vectorielle du Cerema
#: refuse de rendre ses géométries : elle déclare un `sourceSpatialReference`
#: et aucun `spatialReference`, si bien que toute requête avec géométrie répond
#: « Failed to execute query ». Son service de tuiles, lui, fonctionne — c'est
#: ce qu'affiche le tableau de bord du Cerema.
#:
#: Aucune adresse n'est écrite ici en dur : c'est le frontend qui porte le
#: défaut livré, parce que c'est lui qui l'appelle. Le schéma n'a pas à savoir
#: quel service le Cerema publie.
_LCZ_CEREMA = {
    "type": "object",
    "required": ["actif"],
    "additionalProperties": False,
    "properties": {
        "actif": {"type": "boolean"},
        "libelle": {"type": "string", "maxLength": 80},
        "url": {"type": "string", "maxLength": 2000},
        "calcul": _CALCUL_LCZ,
    },
}

from .regles_carto import REGLES_CARTE as _REGLES_CARTE  # noqa: E402
from .regles_carto import REGLES_DEFAUT_RETIREES as _REGLES_DEFAUT_RETIREES  # noqa: E402
from .donnees_batiments import DONNEES_BATIMENTS as _DONNEES_BATIMENTS  # noqa: E402

#: Enveloppe du template de page carte. **Un objet à part de `CardTemplate`**,
#: et non une clé de plus dedans : ce sont deux choses différentes — une fiche
#: en grille d'un côté, une liste de fonds et deux bulles de l'autre — et les
#: mêler rendrait les deux plus fragiles.
#:
#: `sans_categorie` ne porte qu'un libellé, **pas de drapeau d'affichage** :
#: une carte qu'aucune catégorie ne cite doit rester atteignable. Offrir
#: l'option de la masquer serait offrir l'option de la perdre.
PAGE_CARTE_SCHEMA = {
    "type": "object",
    "required": ["version", "bulle_clic"],
    "additionalProperties": False,
    "properties": {
        "version": {"type": "string", "minLength": 1},
        "categories": {"type": "array", "items": _CATEGORIE_CARTES},
        "sans_categorie": {
            "type": "object",
            "required": ["libelle"],
            "additionalProperties": False,
            "properties": {"libelle": {"type": "string", "minLength": 1, "maxLength": 80}},
        },
        "bulle_clic": _CONTENU_BULLE,
        "bulle_survol": _CONTENU_BULLE,
        "deplacement": {
            "type": "object",
            "required": ["actif"],
            "additionalProperties": False,
            "properties": {
                "actif": {"type": "boolean"},
                # Le glissement écrit une coordonnée saisie par un humain. Le
                # demander à confirmer est un réglage de groupe : deux parcs
                # n'ont pas la même maturité de donnée.
                "confirmer": {"type": "boolean"},
            },
        },
        "lcz_cerema": _LCZ_CEREMA,
        # Ce que chaque fond écrit dans quelle donnée d'entrée, et comment il
        # se colore. Forme et vérification : `regles_carto.py`.
        "regles": _REGLES_CARTE,
        # Les règles par défaut que ce groupe a retirées pour lui seul.
        "regles_defaut_retirees": _REGLES_DEFAUT_RETIREES,
        # Ce que la liste « paramètre affiché » propose sur les points des
        # bâtiments. Forme et vérification : `donnees_batiments.py`.
        "donnees_batiments": _DONNEES_BATIMENTS,
    },
}

#: Blocs du template de page carte que la GÉNÉRATION de template ne voit ni ne
#: produit. Les règles nomment des données d'entrée et des valeurs que rien
#: ne fermerait dans le schéma de génération (`fermer_les_champs` ne connaît
#: que `field` et `parameters`) : le modèle pourrait les inventer. Elles lui
#: sont donc retirées à l'aller et reposées telles quelles au retour
#: (cf. `agent.proposer`). Les données affichées sur les bâtiments aussi, pour
#: la même raison : elles nomment des entrées et des indicateurs.
#:
#: L'assistant conversationnel les règle quand même, mais autrement : par des
#: gestes nommés, vérifiés un à un contre les fonds, les attributs et les
#: méthodes du groupe (`operations_carto`, outils de `agents/carto.py`).
BLOCS_PAGE_CARTE_HORS_AGENT = ("regles", "regles_defaut_retirees", "donnees_batiments")

#: Au-delà, une infobulle de survol cesse d'être lisible : elle suit la souris
#: et masque la carte. Avertissement, jamais refus — c'est un jugement de
#: lisibilité, et le rendu tient.
MAX_SURVOL = 400


# ── Formes de génération ─────────────────────────────────────────────────────


def _avec_elements(enveloppe, elements):
    """Remplace les éléments génériques par l'`anyOf` de leurs vraies formes."""
    schema = dict(enveloppe)
    schema["properties"] = dict(enveloppe["properties"])
    schema["properties"]["elements"] = {
        "type": "array",
        "minItems": 1,
        "items": {"anyOf": list(elements.values())},
    }
    return schema


def schema_generation_carte():
    """Schéma complet de carte d'identité, à passer à `chat_json`.

    À n'employer que pour **contraindre une génération**. Pour valider, passer
    par le gardien : un échec d'`anyOf` ne dit pas laquelle des cinq formes
    l'élément visait, là où la répartition par `type` nomme la propriété
    fautive.
    """
    return _avec_elements(CARTE_SCHEMA, ELEMENTS_CARTE)


def schema_generation_rapport():
    """Schéma complet de plan de rapport, à passer à `chat_json`.

    Même usage et même réserve que les trois autres : il contraint ce que
    l'agent du lot 6 peut rendre, il ne remplace pas `verifier_rapport`. Ce
    qu'un schéma ne sait pas dire et que le gardien vérifie seul : le
    vocabulaire des placeholders, l'existence des éléments cités dans le
    tableau de bord du groupe, et la forme d'un identifiant de section.
    """
    schema = dict(RAPPORT_SCHEMA)
    schema["properties"] = dict(RAPPORT_SCHEMA["properties"])
    schema["properties"]["sections"] = {
        "type": "array",
        "minItems": 1,
        "items": {"anyOf": list(SECTIONS_RAPPORT.values())},
    }
    return schema


def fermer_le_plan(schema, *, elements=None, kinds=None):
    """Ferme les deux énumérations d'un schéma de plan : éléments cités, méthodes.

    Même rôle que `fermer_les_champs` pour les trois autres templates, et même
    raison : ce que le schéma ferme n'est pas improbable, c'est **impossible**.
    Les deux fautes visées sont exactement celles que le gardien refuse ensuite
    comme erreurs — citer un élément que le tableau de bord ne définit pas, et
    nommer une méthode qui n'est pas du groupe. Les refuser au décodage les
    évite le plus souvent dès la génération.

    **Le parcours est ciblé, et il doit l'être.** Un `elements` se trouve dans
    trois endroits du schéma de plan, et ils ne nomment pas la même chose :
    `chapitre.elements` et `modules.elements` citent le `globaltemplate`, mais
    `fiches.elements_exclus` nomme des éléments de **carte d'identité**. Un
    parcours récursif sur la clé fermerait le troisième sur la liste du tableau
    de bord, et aucune exclusion de fiche ne passerait plus.

    Une liste vide ou `None` laisse l'énumération ouverte : un groupe dont le
    tableau de bord n'a pas pu être lu ne doit pas se retrouver avec une
    énumération vide, qui refuserait tout chapitre.
    """
    ferme = dict(schema)
    ferme["properties"] = dict(schema.get("properties") or {})

    if elements:
        admis = list(elements)
        sections = dict(ferme["properties"].get("sections") or {})
        formes = (sections.get("items") or {}).get("anyOf")
        if isinstance(formes, list):
            sections["items"] = {
                "anyOf": [_fermer_elements_de_section(forme, admis) for forme in formes]
            }
            ferme["properties"]["sections"] = sections

    if kinds:
        numeros = [k for k in kinds if isinstance(k, int) and not isinstance(k, bool)]
        if numeros:
            # `-1` toujours admis : c'est la vue « toutes les méthodes », celle
            # des indicateurs finaux, et elle n'est le kind d'aucune méthode.
            admis_kinds = sorted({*numeros, -1})
            ferme["properties"]["chapitres_par_methode"] = {
                "type": "array",
                "items": {"type": "integer", "enum": admis_kinds},
            }
    return ferme


def _fermer_elements_de_section(forme, admis):
    """Ferme `elements` d'une forme de section, et seulement pour les deux
    types qui citent le tableau de bord."""
    if not isinstance(forme, dict):
        return forme
    proprietes = forme.get("properties")
    if not isinstance(proprietes, dict):
        return forme
    if (proprietes.get("type") or {}).get("const") not in ("chapitre", "modules"):
        return forme
    fermee = dict(forme)
    fermee["properties"] = dict(proprietes)
    fermee["properties"]["elements"] = {
        "type": "array",
        "items": {"type": "string", "enum": list(admis)},
    }
    return fermee


def schema_generation_tableau():
    """Schéma complet de tableau de bord, à passer à `chat_json`."""
    return _avec_elements(TABLEAU_SCHEMA, ELEMENTS_TABLEAU)


def champs_autorises_carte(colonnes=None):
    """Vocabulaire complet des `field` d'une carte d'identité.

    Triplet, données administratives, puis les colonnes du groupe. Sert à
    **fermer l'énumération** quand un agent propose un template : la liste des
    champs disponibles n'est pas qu'une indication du prompt, elle devient une
    contrainte de décodage.
    """
    return list(CHAMPS_TRIPLET) + [f"admin.{c}" for c in CHAMPS_ADMIN] + sorted(colonnes or [])


def champs_autorises_page_carte(colonnes=None):
    """Vocabulaire complet des `field` d'une bulle de page carte.

    Pas de `admin.` : la page carte ne charge pas les données administratives,
    et un `admin.commune` n'y afficherait jamais rien (cf.
    `guard._verifier_champ_carte`).
    """
    return list(CHAMPS_TRIPLET) + list(CHAMPS_CARTE_SPECIAUX) + sorted(colonnes or [])


def fermer_les_champs(schema, valeurs):
    """Remplace tout `field` et toute liste de `parameters` par une énumération.

    C'est le garde-fou qui rend l'invention d'un nom de colonne
    structurellement impossible dans une génération : `json_guard` refusera
    une valeur hors liste, et il n'y a donc pas à espérer que le modèle ait
    lu la consigne. Sans `valeurs`, le schéma est rendu inchangé — un parc
    dont on ne connaît pas les colonnes ne doit pas se retrouver avec une
    énumération vide, qui refuserait tout.

    Le parcours est récursif et ne reconnaît que deux noms de propriété,
    `field` et `parameters` : ce sont les seuls endroits où un template nomme
    une colonne.
    """
    if not valeurs:
        return schema
    return _fermer(schema, list(valeurs))


def _fermer(noeud, valeurs):
    if isinstance(noeud, dict):
        ferme = {}
        for cle, valeur in noeud.items():
            if cle == "field" and isinstance(valeur, dict) and valeur.get("type") == "string":
                ferme[cle] = {"type": "string", "enum": valeurs}
            elif cle == "parameters" and isinstance(valeur, dict):
                ferme[cle] = {
                    "anyOf": [
                        {"type": "string", "const": "auto"},
                        {"type": "array", "items": {"type": "string", "enum": valeurs}},
                    ]
                }
            else:
                ferme[cle] = _fermer(valeur, valeurs)
        return ferme
    if isinstance(noeud, list):
        return [_fermer(element, valeurs) for element in noeud]
    return noeud


def schema_generation_page_carte():
    """Schéma complet de page carte, à passer à `chat_json`.

    Identique à `PAGE_CARTE_SCHEMA`, et c'est normal : il n'y a ici aucun
    élément polymorphe à déplier en `anyOf`, donc rien ne sépare la forme qui
    valide de celle qui contraint. La fonction existe pour que les trois
    templates s'emploient de la même façon depuis l'agent, et pour que
    l'ajout d'un type d'élément un jour ne change que ce fichier.

    **Sans les blocs hors agent** (`BLOCS_PAGE_CARTE_HORS_AGENT`) : une
    génération ne peut pas produire de règles cartographiques.
    """
    schema = dict(PAGE_CARTE_SCHEMA)
    schema["properties"] = {
        cle: valeur for cle, valeur in PAGE_CARTE_SCHEMA["properties"].items()
        if cle not in BLOCS_PAGE_CARTE_HORS_AGENT
    }
    return schema
