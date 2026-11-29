"""Le catalogue des noms réservés : source unique de la transversalité.

Module **pur** : ni Django, ni base, ni réglage. Il n'importe que `simplify`
(lui-même sans dépendance) et `agregation`.

Quatre consommateurs, et **aucun** ne redéfinit un nom de son côté :

- le refus à l'import d'une méthode de calcul (`est_reserve`) ;
- la projection, qui lit `source`, `echelle`, `regle` et `composantes` ;
- l'aide affichée dans le formulaire de saisie (`Entree.aide`), seule
  documentation que lit l'agent de collecte devant un champ grisé ;
- la documentation et le panneau « Noms réservés » de la page d'import, qui
  passent par un endpoint de lecture, jamais par une liste recopiée en
  TypeScript.

**Conventions de nommage, et pourquoi elles sont contraintes.** Le nom d'un
input devient un nom de colonne par `simplify` (`Utils/Text.py`), qui ne garde
que les lettres a–z en minuscules, **supprime les accents** (ils ne sont
transcrits ni remplacés : ils disparaissent), remplace chaque chiffre par son
nom français (`2` → `deux`) et **tronque à 50 caractères**. D'où :

- préfixe `BT ` ou `PR `, court pour laisser de la place sous les 50 ;
- ce qui distingue deux noms est placé **tôt** : deux noms qui ne diffèrent
  qu'après le 50ᵉ caractère simplifié deviennent la **même colonne**, sans un
  mot. `test_transversalite` vérifie l'injectivité ;
- accents conservés dans le nom affiché (décision du 2026-10-24), au prix d'une
  colonne défigurée (« btdprditionhivernale… ») : le nom lu par l'utilisateur
  passe avant le nom lu en base.

**L'échelle est une propriété de la colonne, pas de la ligne.** Une ligne de
`{groupe}inputs` est toujours une section ; `echelle` dit si la colonne porte la
valeur du bâtiment de cette section ou celle de son site. Les colonnes de site
sont **dérivées** (`entrees_site`) des entrées de bâtiment qui portent
`site=True` : décision du 2026-10-24, « sommes et extrema seulement », les
grandeurs surfaciques en étant exclues parce qu'un kWh/m² de site se recalcule
depuis les deux sommes et que l'exposer invite à le confondre avec celui du
bâtiment. Exception assumée : les trois DH de performance réelle, dont la
moyenne est explicitement demandée à l'échelle du site.
"""

import difflib
from dataclasses import dataclass, replace

from ..Utils.Text import simplify
from . import agregation as ag

# ── Vocabulaire ───────────────────────────────────────────────────────────────

SOURCE_BT = 'bilan_thermique'
SOURCE_PR = 'performance_reelle'

LIBELLE_SOURCE = {
    SOURCE_BT: 'Bilan thermique',
    SOURCE_PR: 'Performances réelles',
}

ECHELLE_BATIMENT = 'batiment'
ECHELLE_SITE = 'site'

LIBELLE_ECHELLE = {
    ECHELLE_BATIMENT: 'du bâtiment',
    ECHELLE_SITE: 'du site (tous ses bâtiments)',
}

#: Types déclarés dans la table `inputs` → type SQL de la colonne du parc.
#: Doit rester d'accord avec `calculations/calculation_add._convert_excel_type_to_sql`,
#: qui est le code qui crée réellement la colonne à l'import d'une méthode.
TYPE_SQL = {
    'float': 'DOUBLE PRECISION',
    'int': 'BIGINT',
    'str': 'TEXT',
    'Oui/Non': 'TEXT',
}

#: Seuils des degrés-heures intérieurs du bilan thermique. **Miroir** de
#: `thermal_balance.simulation.THRESHOLDS_C`, qui n'est pas importable ici (ce
#: module est pur, `simulation` tire numpy, trimesh et le solveur). Un test
#: compare les deux dès que l'environnement complet est disponible : si la
#: constante bouge sans que ce catalogue suive, les noms réservés deviennent
#: faux en silence.
SEUILS_DH_C = (26.0, 28.0)

#: Familles de triangles de l'enveloppe, et le bout de nom qui les désigne.
#: Les clés sont celles de `thermal_balance.building_config.family_of`, sauf
#: `autres` : cette fonction rend `None` pour les groupes `porte_*`, qui sont
#: bien des parois en contact avec l'air. Sans ce sixième bac, les portes
#: disparaîtraient de la répartition sans que la somme le dise.
FAMILLES_FLUX = (
    ('mur', 'des murs'),
    ('vitrage', 'des vitrages'),
    ('toiture', 'de la toiture'),
    ('sol', 'du plancher bas'),
    ('autres', 'des autres parois'),
)


# ── Une entrée ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Entree:
    """Un nom réservé, et tout ce qu'on doit en savoir pour l'exploiter.

    `cle` : identifiant interne stable, sur lequel l'extraction se branche. Le
    nom affiché, lui, peut être retouché sans toucher au code qui le produit —
    au prix d'une migration de colonne, ce qui est précisément la raison d'être
    de cette indirection.

    `regle` : règle d'agrégation **entre bâtiments d'un même site**
    (`agregation`), ou `None` pour une colonne que la projection **pose** à
    partir de la structure du parc (nombre de sections, ligne porteuse) et qui
    ne s'agrège donc pas.

    `composantes` : pour un `ratio_de_sommes`, les clés du numérateur et du
    dénominateur — déclarées ici pour que l'agrégation n'ait jamais à les
    deviner, et qu'un ratio ne puisse pas être moyenné par inadvertance.

    `couverture` : clé de la colonne à tester dans une formule avant d'utiliser
    cette valeur. Reportée dans l'aide de chaque entrée, parce que **vide vaut
    zéro** côté compilateur SQL.

    `site` : une colonne « … du site » est dérivée de cette entrée.
    """

    cle: str
    nom: str
    unite: str
    type_input: str
    source: str
    echelle: str
    regle: str | None
    precision: str
    composantes: tuple = ()
    couverture: str | None = None
    site: bool = False
    #: Un agrégat de site ne retient, par défaut, que les bâtiments dont le
    #: résultat est à jour (décision du 2026-10-24 : la couverture exclut les
    #: périmés, et une somme ne peut pas inclure ce que la couverture écarte).
    #: Les colonnes de DIAGNOSTIC font exception : « Résultat périmé » ne dirait
    #: jamais « Oui » si les périmés étaient écartés de son propre agrégat, et
    #: « Bâtiments attendus » doit compter les bâtiments sans aucun résultat.
    sur_tout_le_perimetre: bool = False
    #: Clés dont la somme doit égaler cette entrée (répartition par famille).
    #: Contrôle de bouclage : une famille oubliée se voit au lieu de disparaître.
    bouclage: tuple = ()

    @property
    def colonne(self) -> str:
        """Nom de la colonne du parc : `simplify(nom)`."""
        return simplify(self.nom)

    @property
    def type_sql(self) -> str:
        return TYPE_SQL[self.type_input]

    @property
    def aide(self) -> str:
        """L'aide HTML posée sur l'input à l'import, en remplacement de celle du
        classeur.

        Bâtie par gabarit et non rédigée une fois par entrée : c'est la seule
        façon de garantir que l'avertissement « vide ne veut pas dire zéro »
        figure sur **chacune** des entrées, y compris celles ajoutées plus tard.
        """
        morceaux = [
            f"<p>Valeur produite par le module <strong>{LIBELLE_SOURCE[self.source]}</strong>, "
            f"à l'échelle <strong>{LIBELLE_ECHELLE[self.echelle]}</strong>"
            + (f", en {self.unite}" if self.unite else "")
            + f". {self.precision}</p>"
        ]
        morceaux.append(
            "<p><strong>Ce champ ne se saisit pas</strong> : il est rempli automatiquement, "
            "et toute saisie y est refusée.</p>"
        )
        # Décision du 2026-10-24 : une ligne potentielle reprend les valeurs du
        # bâtiment réel. C'est utile pour chiffrer un gain, mais le chiffre
        # décrit l'état AVANT le scénario, et rien dans la ligne ne le dit —
        # d'où cette phrase, sur chaque colonne, qui est le seul endroit où
        # l'auteur d'une méthode peut l'apprendre.
        morceaux.append(
            "<p>Sur une ligne <strong>potentielle</strong> (identifiants en « _POT »), cette "
            "valeur est celle du bâtiment réel correspondant : elle décrit l'état "
            "<strong>avant</strong> le scénario, jamais après.</p>"
        )
        if self.couverture is not None:
            morceaux.append(
                "<div class='encadre'><strong>Vide ne veut pas dire zéro.</strong> "
                "Un périmètre sans calcul laisse ce champ vide, et une somme Excel lit un "
                f"champ vide comme 0. Testez « {par_cle()[self.couverture].nom} » avant "
                "d'utiliser cette valeur dans une formule.</div>"
            )
        return "".join(morceaux)


def nom_de_site(nom: str) -> str:
    """« BT Besoin de chauffage (kWh) » → « BT Besoin de chauffage du site (kWh) ».

    L'unité reste en fin de nom, là où l'utilisateur la cherche ; « du site »
    s'insère avant elle. Un nom sans unité reçoit simplement le suffixe.
    """
    if nom.endswith(')') and '(' in nom:
        tete, _, queue = nom.rpartition('(')
        return f"{tete.rstrip()} du site ({queue}"
    return f"{nom} du site"


# ── Bilan thermique — résultats globaux ───────────────────────────────────────

def _entrees_bt_globaux():
    out = [
        Entree('heating_kwh', 'BT Besoin de chauffage (kWh)', 'kWh', 'float',
               SOURCE_BT, ECHELLE_BATIMENT, ag.SOMME, site=True,
               couverture='batiments_calcules',
               precision="Besoin annuel de chauffage calculé par la passe A du solveur, "
                         "consignes comprises."),
        Entree('cooling_kwh', 'BT Besoin de refroidissement (kWh)', 'kWh', 'float',
               SOURCE_BT, ECHELLE_BATIMENT, ag.SOMME, site=True,
               couverture='batiments_calcules',
               precision="Besoin annuel de refroidissement calculé par la passe A."),
        Entree('heating_kwh_b', 'BT Besoin de chauffage sans froid (kWh)', 'kWh', 'float',
               SOURCE_BT, ECHELLE_BATIMENT, ag.SOMME, site=True,
               couverture='batiments_calcules',
               precision="Passe B : chauffage calculé sans aucun refroidissement. Égal au "
                         "besoin de chauffage tant que le froid ne se déclenche jamais."),
        Entree('reference_area_m2', 'BT Surface de référence (m²)', 'm²', 'float',
               SOURCE_BT, ECHELLE_BATIMENT, ag.SOMME, site=True,
               couverture='batiments_calcules',
               precision="Surface qui rapporte les besoins au m². Peut avoir été estimée : "
                         "voir « BT Surface de référence estimée »."),
        Entree('reference_area_estimated', 'BT Surface de référence estimée (oui/non)', '',
               'Oui/Non', SOURCE_BT, ECHELLE_BATIMENT, ag.PIRE_CAS_TEXTUEL, site=True,
               couverture='batiments_calcules',
               precision="« Oui » si la surface de référence n'a pas été saisie mais déduite "
                         "de la géométrie : les deux valeurs surfaciques en héritent. À "
                         "l'échelle du site, « Oui » dès qu'un bâtiment est concerné."),
        Entree('heating_kwh_m2', 'BT Besoin de chauffage surfacique (kWh/m²)', 'kWh/m²', 'float',
               SOURCE_BT, ECHELLE_BATIMENT, ag.RATIO_DE_SOMMES,
               composantes=('heating_kwh', 'reference_area_m2'),
               couverture='batiments_calcules',
               precision="Besoin de chauffage rapporté à la surface de référence. Pas de "
                         "colonne de site : à l'échelle du site, divisez la somme des besoins "
                         "par la somme des surfaces — la moyenne des ratios serait fausse."),
        Entree('cooling_kwh_m2', 'BT Besoin de refroidissement surfacique (kWh/m²)', 'kWh/m²',
               'float', SOURCE_BT, ECHELLE_BATIMENT, ag.RATIO_DE_SOMMES,
               composantes=('cooling_kwh', 'reference_area_m2'),
               couverture='batiments_calcules',
               precision="Besoin de refroidissement rapporté à la surface de référence. "
                         "Même remarque que pour le chauffage surfacique."),
        Entree('t_air_max_a_c', 'BT Température intérieure maximale (°C)', '°C', 'float',
               SOURCE_BT, ECHELLE_BATIMENT, ag.MAXIMUM, site=True,
               couverture='batiments_calcules',
               precision="Température d'air la plus haute atteinte sur l'année, passe A "
                         "(refroidissement actif). À l'échelle du site : le maximum des "
                         "maximums, soit le bâtiment le plus chaud."),
        Entree('t_air_max_b_c', 'BT Température intérieure maximale sans froid (°C)', '°C',
               'float', SOURCE_BT, ECHELLE_BATIMENT, ag.MAXIMUM, site=True,
               couverture='batiments_calcules',
               precision="Même grandeur, passe B : ce que devient le bâtiment sans "
                         "refroidissement. C'est la lecture de l'inconfort d'été."),
    ]
    for seuil in SEUILS_DH_C:
        etiquette = f"{seuil:g}"
        out.append(Entree(
            f'dh_{etiquette}', f'BT Degrés-heures au-dessus de {etiquette} °C (°C·h)', '°C·h',
            'float', SOURCE_BT, ECHELLE_BATIMENT, ag.MAXIMUM, site=True,
            couverture='batiments_calcules',
            precision=f"Intégrale de l'écart de la température d'air au-dessus de {etiquette} °C, "
                      "passe B, sur l'année. Même grandeur que les degrés-heures mesurés des "
                      "Performances réelles, calculée par trapèzes. À l'échelle du site : le "
                      "maximum — additionner des degrés-heures ne décrirait rien.",
        ))
    return out


# ── Bilan thermique — flux par triangle et par saison ─────────────────────────

def _entrees_bt_flux():
    exclusion = ("Les triangles mitoyens (adiabatiques) et les appendices sont exclus, "
                 "comme ils le sont de la légende de la carte : leur flux est nul par "
                 "construction et les compter comme nuls tirerait la moyenne vers le bas.")
    out = [
        Entree('surface_active_m2', "BT Surface d'enveloppe active (m²)", 'm²', 'float',
               SOURCE_BT, ECHELLE_BATIMENT, ag.SOMME, site=True,
               couverture='batiments_calcules',
               precision="Aire des triangles d'enveloppe réellement en contact avec l'air. "
                         + exclusion),
        Entree('perte_hiver_kwh', 'BT Déperdition hivernale (kWh)', 'kWh', 'float',
               SOURCE_BT, ECHELLE_BATIMENT, ag.SOMME, site=True,
               couverture='batiments_calcules',
               bouclage=tuple(f'perte_hiver_{cle}_kwh' for cle, _ in FAMILLES_FLUX),
               precision="Somme, sur les triangles d'enveloppe, du flux sortant de la saison "
                         "hivernale (1ᵉʳ octobre – 30 avril). " + exclusion),
        Entree('apport_ete_kwh', 'BT Apport estival (kWh)', 'kWh', 'float',
               SOURCE_BT, ECHELLE_BATIMENT, ag.SOMME, site=True,
               couverture='batiments_calcules',
               bouclage=tuple(f'apport_ete_{cle}_kwh' for cle, _ in FAMILLES_FLUX),
               precision="Somme, sur les triangles d'enveloppe, du flux entrant de la saison "
                         "estivale (1ᵉʳ juin – 30 septembre). " + exclusion),
        Entree('perte_hiver_kwh_m2_moy', 'BT Déperdition hivernale surfacique moyenne (kWh/m²)',
               'kWh/m²', 'float', SOURCE_BT, ECHELLE_BATIMENT, ag.RATIO_DE_SOMMES,
               composantes=('perte_hiver_kwh', 'surface_active_m2'),
               couverture='batiments_calcules',
               precision="Déperdition hivernale par m² d'enveloppe active, pondérée par l'aire "
                         "— une moyenne simple serait tirée par les triangles minuscules "
                         "qu'insère le découpage des baies."),
        Entree('apport_ete_kwh_m2_moy', 'BT Apport estival surfacique moyen (kWh/m²)',
               'kWh/m²', 'float', SOURCE_BT, ECHELLE_BATIMENT, ag.RATIO_DE_SOMMES,
               composantes=('apport_ete_kwh', 'surface_active_m2'),
               couverture='batiments_calcules',
               precision="Apport estival par m² d'enveloppe active, pondéré par l'aire."),
        Entree('perte_hiver_kwh_m2_max', 'BT Déperdition hivernale surfacique maximale (kWh/m²)',
               'kWh/m²', 'float', SOURCE_BT, ECHELLE_BATIMENT, ag.MAXIMUM, site=True,
               couverture='batiments_calcules',
               precision="Flux du triangle le plus déperditif, en kWh/m². C'est le point "
                         "faible de l'enveloppe, pas sa moyenne."),
        Entree('apport_ete_kwh_m2_max', 'BT Apport estival surfacique maximal (kWh/m²)',
               'kWh/m²', 'float', SOURCE_BT, ECHELLE_BATIMENT, ag.MAXIMUM, site=True,
               couverture='batiments_calcules',
               precision="Flux du triangle le plus exposé en été, en kWh/m²."),
        Entree('heures_hiver', 'BT Heures de la saison hivernale', 'h', 'int',
               SOURCE_BT, ECHELLE_BATIMENT, ag.MAXIMUM, site=True,
               couverture='batiments_calcules',
               precision="Nombre d'heures simulées rangées dans la saison hivernale. Sert à "
                         "lire les flux : une série trouée en donne moins que l'attendu."),
        Entree('heures_ete', 'BT Heures de la saison estivale', 'h', 'int',
               SOURCE_BT, ECHELLE_BATIMENT, ag.MAXIMUM, site=True,
               couverture='batiments_calcules',
               precision="Nombre d'heures simulées rangées dans la saison estivale."),
    ]
    for cle, designation in FAMILLES_FLUX:
        out.append(Entree(
            f'perte_hiver_{cle}_kwh', f'BT Déperdition hivernale {designation} (kWh)', 'kWh',
            'float', SOURCE_BT, ECHELLE_BATIMENT, ag.SOMME, site=True,
            couverture='batiments_calcules',
            precision="Part de la déperdition hivernale portée par cette famille de parois. "
                      "La somme des cinq familles égale « BT Déperdition hivernale ».",
        ))
    for cle, designation in FAMILLES_FLUX:
        out.append(Entree(
            f'apport_ete_{cle}_kwh', f'BT Apport estival {designation} (kWh)', 'kWh',
            'float', SOURCE_BT, ECHELLE_BATIMENT, ag.SOMME, site=True,
            couverture='batiments_calcules',
            precision="Part de l'apport estival portée par cette famille de parois. "
                      "La somme des cinq familles égale « BT Apport estival ».",
        ))
    return out


# ── Bilan thermique — postes du bilan (décision du 2026-10-24) ────────────────

#: Les six postes de `thermal_balance.calculation.BALANCE_ROWS`, et le nom
#: réservé qui les porte. Signés : positif = gain pour l'air intérieur.
POSTES_BILAN = (
    ('envelope_kwh', 'bilan_parois', 'BT Bilan des parois (kWh)',
     "Échange des surfaces intérieures des parois avec l'air."),
    ('solar_transmitted_kwh', 'bilan_solaire', 'BT Bilan du solaire transmis (kWh)',
     "Rayonnement solaire transmis par les vitrages."),
    ('frames_kwh', 'bilan_cadres', 'BT Bilan des cadres de fenêtre (kWh)',
     "Échange par les cadres des menuiseries."),
    ('ventilation_kwh', 'bilan_ventilation', 'BT Bilan de la ventilation (kWh)',
     "Renouvellement d'air, récupération comprise."),
    ('internal_gains_kwh', 'bilan_apports_internes', 'BT Bilan des apports internes (kWh)',
     "Occupants, éclairage et équipements."),
    ('hvac_kwh', 'bilan_hvac', 'BT Bilan du chauffage et du refroidissement (kWh)',
     "Besoins fournis par les systèmes : chauffage moins refroidissement."),
)


def _entrees_bt_postes():
    out = [
        Entree(cle, nom, 'kWh', 'float', SOURCE_BT, ECHELLE_BATIMENT, ag.SOMME, site=True,
               couverture='batiments_calcules',
               precision=f"{detail} Poste du bilan de la passe A, <strong>signé</strong> : positif = gain "
                         "pour l'air intérieur, négatif = perte. La somme des six postes, "
                         "stockage compris, doit boucler à zéro.")
        for _source_cle, cle, nom, detail in POSTES_BILAN
    ]
    out.append(Entree(
        'bilan_boucle', 'BT Bilan bouclé (oui/non)', '', 'Oui/Non',
        SOURCE_BT, ECHELLE_BATIMENT, ag.PIRE_CAS_TEXTUEL, site=True,
        couverture='batiments_calcules',
        precision="« Non » si l'erreur de bouclage du bilan dépasse la tolérance : les six "
                  "postes ne s'annulent pas, ce qui signale un défaut du CALCUL et non du "
                  "bâtiment. À l'échelle du site, « Non » dès qu'un bâtiment est concerné.",
    ))
    return out


# ── Bilan thermique — colonnes de service ─────────────────────────────────────

def _entrees_bt_service():
    return [
        Entree('batiments_calcules', 'BT Bâtiments calculés', '', 'int',
               SOURCE_BT, ECHELLE_BATIMENT, ag.SOMME, site=True,
               precision="1 si ce bâtiment a un résultat de calcul, 0 sinon. À l'échelle du "
                         "site, le nombre de bâtiments calculés. <strong>C'est la colonne à "
                         "tester avant toute formule</strong> : une valeur vide est lue 0 par "
                         "Excel."),
        Entree('batiments_attendus', 'BT Bâtiments attendus', '', 'int',
               SOURCE_BT, ECHELLE_BATIMENT, ag.SOMME, site=True,
               sur_tout_le_perimetre=True,
               precision="1 à l'échelle du bâtiment ; à l'échelle du site, le nombre total de "
                         "bâtiments, <strong>y compris ceux qui n'ont aucun résultat</strong>. "
                         "L'écart avec « BT Bâtiments calculés » dit si une somme de site est "
                         "partielle."),
        Entree('bt_date_calcul', 'BT Date du calcul', '', 'str',
               SOURCE_BT, ECHELLE_BATIMENT, ag.MIN_TEXTE, site=True,
               sur_tout_le_perimetre=True,
               precision="Date du dernier calcul, au format ISO. À l'échelle du site, la plus "
                         "ancienne du périmètre, résultats périmés compris : c'est elle qui "
                         "date l'agrégat."),
        Entree('resultat_perime', 'BT Résultat périmé (oui/non)', '', 'Oui/Non',
               SOURCE_BT, ECHELLE_BATIMENT, ag.PIRE_CAS_TEXTUEL, site=True,
               sur_tout_le_perimetre=True,
               precision="« Oui » si une entrée du calcul a changé depuis : les chiffres "
                         "restent lisibles mais ne décrivent plus le bâtiment tel qu'il est, "
                         "et « BT Bâtiments calculés » ne les compte pas. À l'échelle du "
                         "site, « Oui » dès qu'un bâtiment est périmé."),
        Entree('sections_batiment', 'BT Sections du bâtiment', '', 'int',
               SOURCE_BT, ECHELLE_BATIMENT, None,
               precision="Nombre de lignes du parc qui composent ce bâtiment. La valeur du "
                         "bâtiment est reprise à l'identique sur chacune : une somme faite sur "
                         "les lignes la compte donc autant de fois. Sert à diviser sciemment, "
                         "si vous voulez une part par section — la projection, elle, ne "
                         "répartit jamais."),
        Entree('ligne_porteuse_batiment', 'BT Ligne porteuse du bâtiment (oui/non)', '',
               'Oui/Non', SOURCE_BT, ECHELLE_BATIMENT, None,
               precision="« Oui » sur une seule ligne par bâtiment. Filtrez une somme sur "
                         "cette colonne pour compter chaque bâtiment une fois et une seule."),
        Entree('ligne_porteuse_site', 'BT Ligne porteuse du site (oui/non)', '',
               'Oui/Non', SOURCE_BT, ECHELLE_SITE, None,
               precision="« Oui » sur une seule ligne par site. Même usage, à l'échelle du "
                         "site."),
    ]


# ── Performance réelle — degrés-heures ────────────────────────────────────────

MODES_DH = (
    ('chauffage', 'heating', 'de chauffage',
     ("Intégrale de l'écart sous la température de référence, sur les sondes de température "
      "intérieures du périmètre.")),
    ('refroidissement', 'cooling', 'de refroidissement',
     ("Intégrale de l'écart au-dessus de la température de référence, sur les sondes de "
      "température intérieures du périmètre.")),
)

#: Les trois statistiques demandées, et leur règle. `min` et `max` se
#: transportent d'un périmètre à l'autre ; la moyenne, non — elle se recalcule
#: depuis les sondes, et c'est pour cela qu'elle porte `ag.MOYENNE` et non une
#: moyenne d'agrégats.
STATS_DH = (
    ('min', 'minimal', ag.MINIMUM, "la sonde la moins sollicitée"),
    ('moy', 'moyen', ag.MOYENNE, "la moyenne des sondes, recalculée sonde par sonde"),
    ('max', 'maximal', ag.MAXIMUM, "la sonde la plus sollicitée"),
)


def _entrees_pr_dh():
    out = []
    for mode_cle, _mode_api, designation, detail in MODES_DH:
        for stat_cle, qualificatif, regle, lecture in STATS_DH:
            out.append(Entree(
                f'dh_{mode_cle}_{stat_cle}',
                f'PR Degrés-heures {designation} {qualificatif} (°C·h)', '°C·h', 'float',
                SOURCE_PR, ECHELLE_BATIMENT, regle, site=True,
                couverture=f'sondes_retenues_{mode_cle}',
                precision=f"{detail} Cette colonne donne {lecture}. Les sondes extérieures et "
                          "celles écartées par le contrôle qualité n'entrent pas dans le "
                          "calcul. Paramètres de la projection : voir « PR Température de "
                          f"référence {mode_cle} » et la période.",
            ))
    # Un compte PAR MODE : le contrôle qualité écarte une sonde pour un mode et
    # pas pour l'autre (`rp_degree_hours._QUALITY_CHECKS`), et chaque mode a son
    # propre dernier calcul. Un compte commun dirait « 3 sondes » au-dessus de
    # DH de refroidissement qui n'en ont retenu aucune.
    for mode_cle, _mode_api, designation, _detail in MODES_DH:
        out += [
            Entree(f'sondes_retenues_{mode_cle}', f'PR Sondes de température retenues {mode_cle}',
                   '', 'int', SOURCE_PR, ECHELLE_BATIMENT, ag.SOMME, site=True,
                   precision=f"Nombre de sondes intérieures ayant servi aux degrés-heures "
                             f"{designation}. <strong>C'est la colonne à tester</strong> avant "
                             "d'utiliser un de ces DH : à zéro, les trois statistiques sont "
                             "vides, donc lues 0 par Excel."),
            Entree(f'sondes_ecartees_{mode_cle}', f'PR Sondes de température écartées {mode_cle}',
                   '', 'int', SOURCE_PR, ECHELLE_BATIMENT, ag.SOMME, site=True,
                   precision=f"Nombre de sondes exclues des degrés-heures {designation} : "
                             "sondes extérieures, et sondes recalées par le contrôle qualité "
                             "(durée de données insuffisante, trou trop long). Un minimum "
                             "calculé sur deux sondes dont l'une est trouée n'est pas un "
                             "minimum."),
        ]
    out += [
        Entree('sondes_hors_batiment', 'PR Sondes hors du bâtiment (oui/non)', '', 'Oui/Non',
               SOURCE_PR, ECHELLE_SITE, ag.PIRE_CAS_TEXTUEL,
               precision="« Oui » si l'agrégat de site mêle une sonde posée au niveau du site "
                         "à des sondes de bâtiment. Le niveau d'une sonde est porté par le "
                         "compteur, jamais par les identifiants de sa ligne."),
    ]
    for mode_cle, _mode_api, _designation, _detail in MODES_DH:
        out.append(Entree(
            f't_ref_{mode_cle}', f'PR Température de référence {mode_cle} (°C)', '°C',
            'float', SOURCE_PR, ECHELLE_BATIMENT, ag.IDENTIQUE, site=True,
            precision="Température de référence des degrés-heures projetés, celle du dernier "
                      "calcul de chaque sonde. Vide si les sondes du périmètre en mêlent "
                      "plusieurs : les DH ne seraient pas comparables, et en élire une serait "
                      "plus faux que de ne rien dire.",
        ))
    # Une période PAR MODE, comme la température de référence : chaque mode a
    # son propre dernier calcul (décision D6), et la période doit décrire
    # exactement les mois que la somme de CE mode additionne.
    for mode_cle, _mode_api, designation, _detail in MODES_DH:
        out += [
            Entree(f'periode_debut_{mode_cle}', f'PR Début de période {mode_cle}', '', 'str',
                   SOURCE_PR, ECHELLE_BATIMENT, ag.IDENTIQUE, site=True,
                   precision=f"Premier mois des degrés-heures {designation} projetés, au "
                             "format ISO (AAAA-MM). Vide si les sondes du périmètre n'ont pas "
                             "la même période."),
            Entree(f'periode_fin_{mode_cle}', f'PR Fin de période {mode_cle}', '', 'str',
                   SOURCE_PR, ECHELLE_BATIMENT, ag.IDENTIQUE, site=True,
                   precision=f"Dernier mois des degrés-heures {designation} projetés, au "
                             "format ISO (AAAA-MM). Vide si les sondes du périmètre n'ont pas "
                             "la même période."),
        ]
    out += [
        Entree('pr_date_calcul', 'PR Date du calcul', '', 'str',
               SOURCE_PR, ECHELLE_BATIMENT, ag.MIN_TEXTE, site=True,
               precision="Date du plus ancien des derniers calculs retenus pour les sondes du "
                         "périmètre (chaque sonde garde son dernier calcul) : tous ses "
                         "degrés-heures sont au moins aussi récents."),
    ]
    return out


# ── Performance réelle — consommations et gains ───────────────────────────────

def _entrees_pr_consommations():
    tous_fluides = ("Tous fluides confondus : le détail par fluide n'est pas projeté "
                    "(décision du 2026-10-24, pour ne pas ouvrir une trentaine de colonnes "
                    "dont la plupart resteraient vides).")
    return [
        Entree('conso_mesuree_kwh', 'PR Consommation mesurée (kWh)', 'kWh', 'float',
               SOURCE_PR, ECHELLE_BATIMENT, ag.SOMME, site=True,
               couverture='compteurs_retenus',
               precision="Consommation relevée sur l'année de travail, une fois par mois et par "
                         "compteur. " + tous_fluides + " Le bâtiment additionne ses compteurs "
                         "de bâtiment et de section ; le site, ses compteurs de site s'il en a, "
                         "sinon ceux de ses bâtiments — jamais les deux."),
        Entree('conso_theorique_kwh', 'PR Consommation théorique (kWh)', 'kWh', 'float',
               SOURCE_PR, ECHELLE_BATIMENT, ag.SOMME, site=True,
               couverture='compteurs_retenus',
               precision="Consommation qu'aurait donnée le modèle, pour le climat de l'année de "
                         "travail. Pour chaque compteur, le modèle appliqué en dernier fait foi. "
                         + tous_fluides),
        Entree('gain_kwh', 'PR Gain (kWh)', 'kWh', 'float',
               SOURCE_PR, ECHELLE_BATIMENT, ag.SOMME, site=True,
               couverture='compteurs_retenus',
               precision="Théorique moins mesurée : positif quand le bâtiment consomme moins "
                         "que son modèle. " + tous_fluides),
        Entree('compteurs_retenus', "PR Compteurs d'énergie retenus", '', 'int',
               SOURCE_PR, ECHELLE_BATIMENT, ag.SOMME, site=True,
               precision="Nombre de compteurs d'énergie ayant un modèle et des relevés sur "
                         "l'année. <strong>À tester</strong> avant d'utiliser une "
                         "consommation."),
        Entree('annee_travail', 'PR Année de travail', '', 'int',
               SOURCE_PR, ECHELLE_BATIMENT, ag.MAXIMUM, site=True,
               precision="Année des consommations projetées : la plus récente des compteurs du "
                         "périmètre — celle du bâtiment pour les colonnes de bâtiment, celle du "
                         "site pour les colonnes de site."),
    ]


# ── Assemblage ────────────────────────────────────────────────────────────────

def _entrees_batiment():
    """Les entrées déclarées à la main, dans l'ordre d'affichage."""
    return tuple(
        _entrees_bt_globaux()
        + _entrees_bt_flux()
        + _entrees_bt_postes()
        + _entrees_bt_service()
        + _entrees_pr_dh()
        + _entrees_pr_consommations()
    )


ENTREES_DECLAREES = _entrees_batiment()


def entrees_site(declarees=ENTREES_DECLAREES):
    """Les colonnes « … du site », **dérivées** des entrées qui portent `site`.

    Dérivées et non recopiées : retirer les colonnes de site, ou n'en garder
    qu'une partie, est alors un changement de prédicat et non une relecture de
    cent lignes. La clé est préfixée `site__`, le nom reçoit « du site », et la
    couverture bascule vers la colonne de site correspondante quand elle
    existe.
    """
    cles_site = {e.cle for e in declarees if e.site}
    out = []
    for entree in declarees:
        if not entree.site:
            continue
        couverture = entree.couverture
        if couverture is not None and couverture in cles_site:
            couverture = f'site__{couverture}'
        out.append(replace(
            entree,
            cle=f'site__{entree.cle}',
            nom=nom_de_site(entree.nom),
            echelle=ECHELLE_SITE,
            site=False,
            couverture=couverture,
            composantes=tuple(f'site__{c}' for c in entree.composantes),
            bouclage=tuple(f'site__{c}' for c in entree.bouclage),
        ))
    return tuple(out)


CATALOGUE = ENTREES_DECLAREES + entrees_site()


def par_cle(catalogue=None):
    """`{cle: Entree}`."""
    return {e.cle: e for e in (catalogue if catalogue is not None else CATALOGUE)}


def par_colonne(catalogue=None):
    """`{colonne: Entree}` — la vue qu'utilisent le refus à l'import et la porte
    d'écriture."""
    return {e.colonne: e for e in (catalogue if catalogue is not None else CATALOGUE)}


def colonnes(catalogue=None):
    """L'ensemble des noms de colonnes réservés."""
    return frozenset(par_colonne(catalogue))


def est_reserve(nom, catalogue=None):
    """Ce nom désignerait-il une colonne réservée ?

    Comparaison sur la forme **simplifiée**, parce que c'est la colonne qui
    collisionne : « BT  besoin de chauffage (kwh) », écrit avec deux espaces et
    sans majuscules, désigne la même colonne que le nom officiel et doit être
    refusé comme lui.
    """
    return simplify(nom or '') in colonnes(catalogue)


def entree_de(nom, catalogue=None):
    """L'entrée que ce nom désignerait, ou `None`."""
    return par_colonne(catalogue).get(simplify(nom or ''))


#: Code d'erreur des portes d'écriture qui refusent une colonne réservée.
CODE_REFUS_ECRITURE = 'COLONNE_RESERVEE'


def refus_d_ecriture(nom, catalogue=None):
    """Pourquoi ce champ ne s'écrit pas, ou `None` s'il s'écrit.

    Le même message pour toutes les portes — saisie, saisie par clé, import de
    parc, remappage — parce qu'il doit dire la même chose partout : qui produit
    la valeur, et qu'elle se remplit seule. `nom` : nom affiché ou colonne,
    comparé sous sa forme simplifiée.
    """
    entree = entree_de(nom, catalogue)
    if entree is None:
        return None
    return (f"« {entree.nom} » est produit par le module {LIBELLE_SOURCE[entree.source]} et "
            "rempli automatiquement : il ne se saisit pas, et une valeur écrite ici serait "
            "remplacée au prochain calcul.")


def reservees_parmi(noms, catalogue=None):
    """`{nom: message}` pour les noms qui désignent une colonne réservée.

    Pour les portes qui reçoivent une liste de colonnes d'un coup (import de
    parc, remappage) : elles **ignorent** ces colonnes et le **disent**, au lieu
    de refuser tout le lot pour une colonne qu'on ne leur demandait pas de
    remplir.
    """
    refus = {}
    for nom in noms:
        message = refus_d_ecriture(nom, catalogue)
        if message:
            refus[nom] = message
    return refus


# ── Préfixes réservés ─────────────────────────────────────────────────────────
#
# L'unité fait partie de l'identité d'une colonne : « BT Besoin de chauffage »
# et « BT Besoin de chauffage (kWh) » ne se simplifient pas pareil. Sans la
# règle ci-dessous, un classeur écrivant le nom sans son unité ne serait pas
# refusé — il déclarerait un input NOUVEAU, à qui la projection n'écrirait
# jamais rien, et l'utilisateur chercherait longtemps pourquoi sa colonne
# reste vide. Les deux préfixes sont donc réservés **en entier** : sous `BT ` ou
# `PR `, ou le nom est au catalogue, ou c'est une faute de frappe.

PREFIXES_RESERVES = ('BT', 'PR')

#: Verdicts rendus par `verdict`.
LIBRE = 'libre'
RESERVE = 'reserve'
PREFIXE_INCONNU = 'prefixe_inconnu'


def porte_un_prefixe_reserve(nom):
    """Ce nom commence-t-il par un préfixe réservé ?

    Le test porte sur le nom **brut**, jamais sur sa forme simplifiée : `simplify`
    supprime les accents, et « Bâtiment … » donnerait « btiment… », qui commence
    par « bt ». Un input légitime nommé « Bâtiment … » ne doit pas être pris
    pour un nom réservé.
    """
    tete = (nom or '').strip().upper()
    return any(tete.startswith(f'{prefixe} ') for prefixe in PREFIXES_RESERVES)


def suggestions(nom, catalogue=None, limite=3):
    """Les noms réservés les plus proches, pour un message de refus utile."""
    entrees = catalogue if catalogue is not None else CATALOGUE
    par_simplifie = {e.colonne: e.nom for e in entrees}
    proches = difflib.get_close_matches(
        simplify(nom or ''), list(par_simplifie), n=limite, cutoff=0.6)
    return tuple(par_simplifie[colonne] for colonne in proches)


def verdict(nom, catalogue=None):
    """Statut d'un nom lu dans un classeur. Rend `(statut, entree, suggestions)`.

    - `RESERVE` : le nom désigne exactement une entrée du catalogue. Interdit en
      sortie (indicateur ou valeur par défaut), autorisé en entrée, où son type
      et son aide sont imposés par le catalogue.
    - `PREFIXE_INCONNU` : le nom porte `BT ` ou `PR ` sans correspondre à une
      entrée. Refusé des deux côtés, avec les noms les plus proches — c'est une
      faute de frappe ou une unité oubliée, pas un champ nouveau.
    - `LIBRE` : rien à signaler.
    """
    entree = entree_de(nom, catalogue)
    if entree is not None:
        return RESERVE, entree, ()
    if porte_un_prefixe_reserve(nom):
        return PREFIXE_INCONNU, None, suggestions(nom, catalogue)
    return LIBRE, None, ()


def par_source(source, catalogue=None):
    """Les entrées d'un module, dans l'ordre du catalogue — pour la
    documentation et le panneau de la page d'import."""
    return tuple(e for e in (catalogue if catalogue is not None else CATALOGUE)
                 if e.source == source)
