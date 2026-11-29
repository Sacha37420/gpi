"""
Tests du gardien des templates d'affichage, et du masquage par origine.

**Le test qui compte le plus** est `TemplatesParDefautTest` : les deux
templates livrés avec l'application doivent passer **sans erreur et sans
avertissement**. Un gardien qui refuserait le template par défaut serait faux
par construction, et un gardien qui l'avertirait apprendrait à ignorer ses
propres avertissements. `MasquageGardienTest` applique la même exigence au
réglage de masquage par défaut.

Les deux fixtures sont la transcription de
`frontend/src/app/shared/identity-card/default-template.const.ts` et
`frontend/src/app/shared/dashboard/default-dashboard-template.const.ts`. Elles
doivent le rester : si un de ces fichiers change, ces tests sont l'endroit où
l'écart se verra.
"""

import json

from django.test import SimpleTestCase, override_settings

from ..albert import catalog
from ..albert.client import AlbertClient
from ..albert.errors import AlbertSchemaViolation
from ..enrichment import provenance as prov
from . import agent, donnees_batiments, masquage, operations_carto, regles_carto
from .guard import (
    MAX_OCTETS,
    SERVICE_LCZ_TUILES,
    verifier_carte,
    verifier_page_carte,
    verifier_tableau,
)
from .html_safe import verifier_html
from .schemas import (
    CODES_LCZ,
    PAGE_CARTE_SCHEMA,
    _CALCUL_LCZ,
    _LCZ_CEREMA,
    champs_autorises_carte,
    champs_autorises_page_carte,
    fermer_les_champs,
    schema_generation_carte,
    schema_generation_page_carte,
    schema_generation_tableau,
)

# ── Fixtures : les deux templates par défaut ─────────────────────────────────

ZONES_FOND = [
    {"rMin": 3.5, "rMax": 4, "color": "rgba(231, 76, 60, 0.50)"},
    {"rMin": 2.5, "rMax": 3.5, "color": "rgba(243, 156, 18, 0.50)"},
    {"rMin": 1.5, "rMax": 2.5, "color": "rgba(241, 196, 15, 0.50)"},
    {"rMin": 1, "rMax": 1.5, "color": "rgba(46, 204, 113, 0.50)"},
]

REPLI = '<em style="color:#999">Non renseigné</em>'

CARTE_PAR_DEFAUT = {
    "version": "1.0",
    "card": {
        "max_width_px": 1200,
        "grid_cols": 12,
        "gap_px": 20,
        "background_color": "#ffffff",
        "border_radius_px": 12,
        "padding_px": 20,
    },
    "elements": [
        {
            "id": "header",
            "type": "html",
            "position": {"col": 1, "col_span": 12, "order": 1},
            "content": (
                '<h3 style="margin:0 0 20px 0;color:#2c3e50;">'
                "🏢 {{id_site}} - {{id_batiment}}{{section_suffix}}</h3>"
            ),
            "fields": [
                {"placeholder": "{{id_site}}", "field": "$id_site"},
                {"placeholder": "{{id_batiment}}", "field": "$id_batiment"},
                {
                    "placeholder": "{{section_suffix}}",
                    "field": "$id_section",
                    "fallback": "",
                },
            ],
        },
        {
            "id": "photo",
            "type": "image",
            "position": {"col": 1, "col_span": 3, "order": 2},
            "field": "admin.photo",
            "alt": "Photo du bâtiment",
            "height_px": 200,
            "object_fit": "cover",
        },
        {
            "id": "admin_info",
            "type": "html",
            "position": {"col": 4, "col_span": 9, "order": 2},
            "content": (
                '<div style="display:grid;gap:12px;">'
                "<div>{{nom_etablissement}}</div><div>{{usage}}</div>"
                "<div>{{adresse}}</div><div>{{commune}}</div>"
                "<div>{{gestionnaire}}</div><div>{{annee_construction}}</div>"
                "<div>{{nombre_occupants}}</div><div>{{surface}}</div>"
                "</div>"
            ),
            "fields": [
                {
                    "placeholder": "{{nom_etablissement}}",
                    "field": "admin.nomEtablissement",
                    "fallback": REPLI,
                },
                {"placeholder": "{{usage}}", "field": "admin.usage", "fallback": REPLI},
                {
                    "placeholder": "{{adresse}}",
                    "field": "admin.adresse",
                    "fallback": REPLI,
                },
                {
                    "placeholder": "{{commune}}",
                    "field": "admin.commune",
                    "fallback": REPLI,
                },
                {
                    "placeholder": "{{gestionnaire}}",
                    "field": "admin.gestionnaire",
                    "fallback": REPLI,
                },
                {
                    "placeholder": "{{annee_construction}}",
                    "field": "admin.anneeConstruction",
                    "fallback": REPLI,
                },
                {
                    "placeholder": "{{nombre_occupants}}",
                    "field": "admin.nombreOccupants",
                    "fallback": REPLI,
                },
                {
                    "placeholder": "{{surface}}",
                    "field": "admin.surface",
                    "fallback": REPLI,
                },
            ],
        },
        {
            "id": "alerts",
            "type": "alert",
            "position": {"col": 1, "col_span": 12, "order": 3},
            "parameters": "auto",
            "auto_pattern": "^alerte",
            "title": "⚠️ Alertes détectées",
        },
        {
            "id": "radar",
            "type": "plotly_radar",
            "position": {"col": 1, "col_span": 12, "order": 4},
            "height_px": 450,
            "config": {
                "radial_range": [1, 4],
                "background_zones": ZONES_FOND,
                "traces": [
                    {
                        "label": "Valeurs réelles",
                        "value_type": "actual",
                        "color": "#3498db",
                        "fill_color": "rgba(52, 152, 219, 0.2)",
                    },
                    {
                        "label": "Valeurs potentielles",
                        "value_type": "potential",
                        "color": "#27ae60",
                        "fill_color": "rgba(39, 174, 96, 0.2)",
                    },
                ],
                "axes": "auto",
                "auto_pattern": "^(NOTE|Note|note|COTATION|Cotation|cotation)",
            },
        },
        {
            "id": "advices",
            "type": "advice",
            "position": {"col": 1, "col_span": 12, "order": 5},
            "parameters": "auto",
            "auto_pattern": "^conseil",
            "title": "💡 Conseils d'amélioration",
        },
    ],
}

COULEURS_CAMEMBERT = {
    "Incomplets": "#95a5a6",
    "Très bons": "#2ecc71",
    "Bons": "#f1c40f",
    "Mauvais": "#f39c12",
    "Très mauvais": "#e74c3c",
}

TABLEAU_PAR_DEFAUT = {
    "version": "1.0",
    "dashboard": {
        "max_width_px": 1400,
        "grid_cols": 12,
        "gap_px": 20,
        "background_color": "#f5f7fa",
        "padding_px": 0,
    },
    "elements": [
        {
            "id": "radar_global",
            "type": "radar_global",
            "position": {"col": 1, "col_span": 12, "order": 1},
            "title": "📊 Vue d'ensemble",
            "parameters": "auto",
            "auto_pattern": ".*",
            "height_px": 600,
            "radial_range": [1, 4],
            "background_zones": ZONES_FOND,
            "datasets": {
                "no_filter": {
                    "show": True,
                    "label": "Parc entier",
                    "color": "#3498db",
                    "fill_color": "rgba(52,152,219,0.2)",
                },
                "principal_filter": {
                    "show": True,
                    "label": "Sélection mots-clés",
                    "color": "#27ae60",
                    "fill_color": "rgba(39,174,96,0.2)",
                },
                "secondary_filter": {
                    "show": True,
                    "label": "Sélection indicateurs",
                    "color": "#e74c3c",
                    "fill_color": "rgba(231,76,60,0.2)",
                },
            },
        },
        {
            "id": "stat_summary",
            "type": "stat_summary",
            "position": {"col": 1, "col_span": 12, "order": 2},
            "parameters": "auto",
            "auto_pattern": ".*",
            "show_fields": [
                "valid_count",
                "null_count",
                "mean",
                "median",
                "q1",
                "q3",
                "min",
                "max",
                "categories",
            ],
            "datasets": {
                "no_filter": True,
                "principal_filter": True,
                "secondary_filter": True,
            },
        },
        {
            "id": "box_charts",
            "type": "box_chart",
            "position": {"col": 1, "col_span": 12, "order": 3},
            "parameters": "auto",
            "auto_pattern": ".*",
            "height_px": 500,
            "datasets": {
                "no_filter": {
                    "show": True,
                    "color": "rgba(52,152,219,0.7)",
                    "fill_color": "rgba(52,152,219,0.2)",
                },
                "principal_filter": {
                    "show": True,
                    "color": "rgba(46,204,113,0.7)",
                    "fill_color": "rgba(46,204,113,0.2)",
                },
                "secondary_filter": {
                    "show": True,
                    "color": "rgba(231,76,60,0.7)",
                    "fill_color": "rgba(231,76,60,0.2)",
                },
            },
        },
        {
            "id": "pie_charts",
            "type": "pie_chart",
            "position": {"col": 1, "col_span": 12, "order": 4},
            "parameters": "auto",
            "auto_pattern": ".*",
            "height_px": 480,
            "category_colors": COULEURS_CAMEMBERT,
            "datasets": {
                "no_filter": True,
                "principal_filter": True,
                "secondary_filter": True,
            },
        },
    ],
}


#: Transcription de
#: `frontend/src/app/shared/map-page/default-map-page-template.const.ts`.
#: `bulle_clic` reproduit la bulle écrite en dur dans `createBuildingMarker`.
PAGE_CARTE_PAR_DEFAUT = {
    "version": "1.0",
    "categories": [],
    "sans_categorie": {"libelle": "Toutes les cartes"},
    "bulle_clic": {
        "content": (
            "<b>Usage :</b> {{usage}}<br>"
            "<b>Nom établissement :</b> {{nom}}<br>"
            "<b>Adresse :</b> {{adresse}}<br>"
            "<b>Commune :</b> {{commune}}<br>"
            "<b>Identifiant :</b> {{identifiant}}<br>"
            "<b>{{parametre}} :</b> {{valeur}}"
        ),
        "fields": [
            {"placeholder": "{{usage}}", "field": "Usage", "fallback": "N/A"},
            {"placeholder": "{{nom}}", "field": "Nom établissement", "fallback": "N/A"},
            {"placeholder": "{{adresse}}", "field": "adresse", "fallback": "N/A"},
            {"placeholder": "{{commune}}", "field": "Commune", "fallback": "N/A"},
            {"placeholder": "{{identifiant}}", "field": "Identifiant Complet",
             "fallback": "N/A"},
            {"placeholder": "{{parametre}}", "field": "$parametre", "fallback": ""},
            {"placeholder": "{{valeur}}", "field": "$valeur", "fallback": "N/A"},
        ],
    },
    "bulle_survol": {
        "content": "<b>{{nom}}</b><br>{{parametre}} : {{valeur}}",
        "fields": [
            {"placeholder": "{{nom}}", "field": "Nom établissement",
             "fallback": "Sans nom"},
            {"placeholder": "{{parametre}}", "field": "$parametre", "fallback": ""},
            {"placeholder": "{{valeur}}", "field": "$valeur", "fallback": "N/A"},
        ],
    },
    "deplacement": {"actif": False, "confirmer": True},
}

#: Les colonnes que le template par défaut nomme. Sert à exercer le gardien
#: avec une liste renseignée, ce que l'endpoint d'écriture fait désormais.
COLONNES_CONNUES = {
    "Usage", "Nom établissement", "adresse", "Commune", "Identifiant Complet",
}


def page_carte(**remplacements):
    """Copie du template de page carte par défaut, pour n'en abîmer qu'un morceau."""
    import copy

    modele = copy.deepcopy(PAGE_CARTE_PAR_DEFAUT)
    modele.update(remplacements)
    return modele


def carte(**remplacements):
    """Copie du template par défaut, pour n'en abîmer qu'un morceau."""
    import copy

    modele = copy.deepcopy(CARTE_PAR_DEFAUT)
    modele.update(remplacements)
    return modele


def element_carte(index):
    """Copie profonde du n-ième élément du template de carte par défaut."""
    import copy

    return copy.deepcopy(CARTE_PAR_DEFAUT["elements"][index])


def carte_avec(element):
    """Un template de carte minimal portant le seul élément fourni."""
    return {
        "version": "1.0",
        "card": {"max_width_px": 1200, "grid_cols": 12, "gap_px": 20},
        "elements": [element],
    }


# ── Les templates par défaut ─────────────────────────────────────────────────


class TemplatesParDefautTest(SimpleTestCase):
    def test_carte_par_defaut_sans_erreur_ni_avertissement(self):
        erreurs, avertissements = verifier_carte(CARTE_PAR_DEFAUT)
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_tableau_par_defaut_sans_erreur_ni_avertissement(self):
        erreurs, avertissements = verifier_tableau(TABLEAU_PAR_DEFAUT)
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_page_carte_par_defaut_sans_erreur_ni_avertissement(self):
        erreurs, avertissements = verifier_page_carte(PAGE_CARTE_PAR_DEFAUT)
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_page_carte_par_defaut_avec_colonnes_et_cartes_connues(self):
        """Avec les deux listes renseignées — ce que fait l'endpoint
        d'écriture —, le défaut ne doit toujours rien déclencher."""
        erreurs, avertissements = verifier_page_carte(
            PAGE_CARTE_PAR_DEFAUT,
            colonnes=COLONNES_CONNUES,
            cartes={"Zones inondables", "PLU"},
        )
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_fallback_html_du_defaut_accepte(self):
        """`<em style=...>Non renseigné</em>` est un repli légitime."""
        self.assertEqual(verifier_html(REPLI, "$.x"), [])


# ── Ce qui fait planter le rendu ─────────────────────────────────────────────


class CrashDuRenduTest(SimpleTestCase):
    def test_template_qui_n_est_pas_un_objet(self):
        """`json.loads("42")` réussit ; ce n'est pas un template pour autant."""
        for valeur in (42, "texte", [1, 2], None, True):
            erreurs, _ = verifier_carte(valeur)
            self.assertTrue(erreurs, f"{valeur!r} aurait dû être refusé")
            self.assertIn("objet JSON", erreurs[0])

    def test_card_absent_refuse(self):
        modele = carte()
        del modele["card"]
        erreurs, _ = verifier_carte(modele)
        self.assertTrue(any("card" in e for e in erreurs))

    def test_grid_cols_absent_refuse(self):
        modele = carte()
        del modele["card"]["grid_cols"]
        erreurs, _ = verifier_carte(modele)
        self.assertTrue(any("grid_cols" in e for e in erreurs))

    def test_position_absente_refuse(self):
        element = element_carte(0)
        del element["position"]
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("position" in e for e in erreurs))

    def test_position_incomplete_refuse(self):
        element = element_carte(0)
        del element["position"]["order"]
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("order" in e for e in erreurs))

    def test_type_inconnu_refuse(self):
        element = element_carte(0)
        element["type"] = "carrousel"
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("carrousel" in e for e in erreurs))

    def test_motif_incompilable_refuse(self):
        element = element_carte(3)  # l'élément `alert`
        element["auto_pattern"] = "^(alerte"
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("incompilable" in e for e in erreurs))

    def test_identifiants_dupliques_refuses(self):
        premier = element_carte(0)
        second = element_carte(0)
        second["position"] = {"col": 1, "col_span": 12, "order": 2}
        modele = carte_avec(premier)
        modele["elements"].append(second)
        erreurs, _ = verifier_carte(modele)
        self.assertTrue(any("déjà porté" in e for e in erreurs))

    def test_parameters_absent_refuse_cote_tableau(self):
        """`resolveParams` rend `undefined`, puis `params.length` plante."""
        import copy

        modele = copy.deepcopy(TABLEAU_PAR_DEFAUT)
        del modele["elements"][0]["parameters"]
        erreurs, _ = verifier_tableau(modele)
        self.assertTrue(any("parameters" in e for e in erreurs))

    def test_dataset_incomplet_refuse(self):
        """`el.datasets[key].show` sur les trois clés, sans garde."""
        import copy

        modele = copy.deepcopy(TABLEAU_PAR_DEFAUT)
        del modele["elements"][2]["datasets"]["secondary_filter"]
        erreurs, _ = verifier_tableau(modele)
        self.assertTrue(any("secondary_filter" in e for e in erreurs))

    def test_category_colors_absent_refuse(self):
        """`colorMap[l]` sur un `category_colors` absent plante le camembert."""
        import copy

        modele = copy.deepcopy(TABLEAU_PAR_DEFAUT)
        del modele["elements"][3]["category_colors"]
        erreurs, _ = verifier_tableau(modele)
        self.assertTrue(any("category_colors" in e for e in erreurs))

    def test_show_absent_dans_un_dataset_refuse(self):
        import copy

        modele = copy.deepcopy(TABLEAU_PAR_DEFAUT)
        del modele["elements"][2]["datasets"]["no_filter"]["show"]
        erreurs, _ = verifier_tableau(modele)
        self.assertTrue(any("show" in e for e in erreurs))


# ── Fautes certaines, même sans crash ────────────────────────────────────────


class FautesCertainesTest(SimpleTestCase):
    def test_champ_admin_inconnu_refuse(self):
        element = element_carte(1)  # l'image
        element["field"] = "admin.photos"
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("admin.photos" in e for e in erreurs))

    def test_identifiant_du_triplet_mal_orthographie_refuse(self):
        element = element_carte(0)
        element["fields"][0]["field"] = "$id_sites"
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("$id_sites" in e for e in erreurs))

    def test_placeholder_non_declare_refuse(self):
        element = element_carte(0)
        element["content"] += " {{oublie}}"
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("{{oublie}}" in e for e in erreurs))

    def test_placeholder_sans_accolades_refuse(self):
        element = element_carte(0)
        element["fields"][0]["placeholder"] = "id_site"
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("littérale" in e for e in erreurs))

    def test_cle_non_prevue_refusee(self):
        """Une clé optionnelle mal orthographiée est autrement invisible."""
        element = element_carte(3)
        element["auto_patern"] = "^alerte"
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("auto_patern" in e for e in erreurs))

    def test_intervalle_radial_degenere_refuse(self):
        element = element_carte(4)
        element["config"]["radial_range"] = [4, 4]
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("radial_range" in e for e in erreurs))

    def test_value_type_hors_liste_refuse(self):
        element = element_carte(4)
        element["config"]["traces"][0]["value_type"] = "reel"
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("reel" in e for e in erreurs))

    def test_booleen_refuse_la_ou_un_nombre_est_attendu(self):
        element = element_carte(1)
        element["height_px"] = True
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("height_px" in e for e in erreurs))

    def test_template_trop_gros_refuse(self):
        element = element_carte(0)
        modele = carte_avec(element)
        modele["version"] = "1.0" + "x" * (MAX_OCTETS + 1)
        erreurs, _ = verifier_carte(modele)
        self.assertTrue(any("kio" in e for e in erreurs))


# ── Ce qui passe mais mérite d'être dit ──────────────────────────────────────


class AvertissementsTest(SimpleTestCase):
    def test_debordement_de_grille(self):
        element = element_carte(0)
        element["position"] = {"col": 10, "col_span": 6, "order": 1}
        erreurs, avertissements = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("au-delà des 12" in a for a in avertissements))

    def test_colonne_inconnue_seulement_avertie(self):
        """Un groupe mêle plusieurs kinds : refuser casserait un cas légitime."""
        element = element_carte(4)
        element["config"]["axes"] = [{"label": "Note", "field": "NOTE Inconnue"}]
        del element["config"]["auto_pattern"]
        erreurs, avertissements = verifier_carte(
            carte_avec(element), colonnes=["NOTE Toiture"]
        )
        self.assertEqual(erreurs, [])
        self.assertTrue(any("NOTE Inconnue" in a for a in avertissements))

    def test_colonne_inconnue_silencieuse_sans_liste(self):
        element = element_carte(4)
        element["config"]["axes"] = [{"label": "Note", "field": "NOTE Inconnue"}]
        del element["config"]["auto_pattern"]
        erreurs, avertissements = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_placeholder_declare_mais_absent_du_contenu(self):
        element = element_carte(0)
        element["fields"].append(
            {"placeholder": "{{inutile}}", "field": "$id_site"}
        )
        erreurs, avertissements = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("ne sert à rien" in a for a in avertissements))

    def test_zone_de_fond_hors_echelle(self):
        element = element_carte(4)
        element["config"]["background_zones"].append(
            {"rMin": 8, "rMax": 9, "color": "#000"}
        )
        erreurs, avertissements = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("hors de" in a for a in avertissements))

    def test_zone_de_fond_inversee(self):
        element = element_carte(4)
        element["config"]["background_zones"][0] = {
            "rMin": 4,
            "rMax": 3.5,
            "color": "#000",
        }
        _, avertissements = verifier_carte(carte_avec(element))
        self.assertTrue(any("ne se dessinera pas" in a for a in avertissements))

    def test_aucune_trace_reelle(self):
        element = element_carte(4)
        element["config"]["traces"] = [element["config"]["traces"][1]]
        erreurs, avertissements = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("actual" in a for a in avertissements))

    def test_motif_valide_ici_mais_pas_dans_le_navigateur(self):
        """`(?P<x>)` compile en Python et lève dans `new RegExp`."""
        element = element_carte(3)
        element["auto_pattern"] = "(?P<nom>^alerte)"
        erreurs, avertissements = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("JavaScript" in a for a in avertissements))

    def test_aucun_element(self):
        modele = carte_avec(element_carte(0))
        modele["elements"] = []
        erreurs, avertissements = verifier_carte(modele)
        self.assertEqual(erreurs, [])
        self.assertTrue(any("vide" in a for a in avertissements))

    def test_identifiant_exotique_averti_mais_accepte(self):
        element = element_carte(0)
        element["id"] = "en tête"
        erreurs, avertissements = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("en tête" in a for a in avertissements))

    def test_categorie_de_couleur_orpheline(self):
        import copy

        modele = copy.deepcopy(TABLEAU_PAR_DEFAUT)
        modele["elements"][3]["category_colors"]["Moyens"] = "#abc"
        erreurs, avertissements = verifier_tableau(modele)
        self.assertEqual(erreurs, [])
        self.assertTrue(any("Moyens" in a for a in avertissements))

    def test_categorie_sans_couleur(self):
        import copy

        modele = copy.deepcopy(TABLEAU_PAR_DEFAUT)
        del modele["elements"][3]["category_colors"]["Bons"]
        _, avertissements = verifier_tableau(modele)
        self.assertTrue(any("Bons" in a for a in avertissements))

    def test_aucune_population_affichee(self):
        import copy

        modele = copy.deepcopy(TABLEAU_PAR_DEFAUT)
        for clef in modele["elements"][2]["datasets"]:
            modele["elements"][2]["datasets"][clef]["show"] = False
        erreurs, avertissements = verifier_tableau(modele)
        self.assertEqual(erreurs, [])
        self.assertTrue(any("aucune population" in a for a in avertissements))

    def test_kind_parameters_mal_indexe(self):
        import copy

        modele = copy.deepcopy(TABLEAU_PAR_DEFAUT)
        modele["kind_parameters"] = {"tertiaire": ["NOTE Toiture"]}
        erreurs, avertissements = verifier_tableau(modele)
        self.assertEqual(erreurs, [])
        self.assertTrue(any("tertiaire" in a for a in avertissements))


# ── HTML ─────────────────────────────────────────────────────────────────────


class HtmlTest(SimpleTestCase):
    def test_gestionnaire_d_evenement_refuse(self):
        """Le vrai vecteur : un `<script>` posé par innerHTML ne s'exécute pas."""
        problemes = verifier_html('<img src="x" onerror="alert(1)">', "$.c")
        self.assertTrue(any("onerror" in p for p in problemes))

    def test_script_refuse(self):
        problemes = verifier_html("<script>alert(1)</script>", "$.c")
        self.assertTrue(any("script" in p for p in problemes))

    def test_iframe_refuse(self):
        problemes = verifier_html('<iframe src="https://x"></iframe>', "$.c")
        self.assertTrue(any("iframe" in p for p in problemes))

    def test_svg_refuse(self):
        problemes = verifier_html("<svg><use href='#x'/></svg>", "$.c")
        self.assertTrue(any("svg" in p for p in problemes))

    def test_style_balise_refusee(self):
        problemes = verifier_html("<style>@import url(https://x)</style>", "$.c")
        self.assertTrue(any("style" in p for p in problemes))

    def test_href_javascript_refuse(self):
        problemes = verifier_html('<a href="javascript:alert(1)">x</a>', "$.c")
        self.assertTrue(any("javascript:" in p for p in problemes))

    def test_href_javascript_entites_refuse(self):
        """Le parseur déséchappe les valeurs d'attribut avant qu'on les lise."""
        problemes = verifier_html('<a href="&#106;avascript:alert(1)">x</a>', "$.c")
        self.assertTrue(any("javascript:" in p for p in problemes))

    def test_href_javascript_avec_tabulation_refuse(self):
        """Les navigateurs retirent les blancs avant d'analyser le schéma."""
        problemes = verifier_html('<a href="java\tscript:alert(1)">x</a>', "$.c")
        self.assertTrue(any("javascript:" in p for p in problemes))

    def test_data_uri_refuse(self):
        problemes = verifier_html('<img src="data:image/svg+xml;base64,AAA">', "$.c")
        self.assertTrue(any("data:" in p for p in problemes))

    def test_mise_en_forme_courante_acceptee(self):
        contenu = (
            '<div style="display:grid"><h3 class="t">Titre</h3>'
            "<table><tr><td colspan='2'>a</td></tr></table>"
            '<a href="https://example.org" target="_blank">lien</a>'
            "<ul><li><strong>gras</strong> et <em>italique</em></li></ul>"
            '<img src="/media/photo.png" alt="photo" width="100">'
            "<details><summary>plus</summary>texte</details></div>"
        )
        self.assertEqual(verifier_html(contenu, "$.c"), [])

    def test_attributs_data_et_aria_acceptes(self):
        contenu = '<div data-kind="3" aria-label="bloc">x</div>'
        self.assertEqual(verifier_html(contenu, "$.c"), [])

    def test_html_dans_un_element_refuse_le_template(self):
        element = element_carte(0)
        element["content"] = '<div onclick="x()">{{id_site}}</div>'
        element["fields"] = [{"placeholder": "{{id_site}}", "field": "$id_site"}]
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("onclick" in e for e in erreurs))

    def test_html_dans_un_fallback_refuse_le_template(self):
        element = element_carte(0)
        element["fields"][0]["fallback"] = '<img src=x onerror="alert(1)">'
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("onerror" in e for e in erreurs))

    def test_html_du_tableau_de_bord_controle_aussi(self):
        import copy

        modele = copy.deepcopy(TABLEAU_PAR_DEFAUT)
        modele["elements"].append(
            {
                "id": "libre",
                "type": "html",
                "position": {"col": 1, "col_span": 12, "order": 5},
                "content": '<img src=x onerror="alert(1)">',
            }
        )
        erreurs, _ = verifier_tableau(modele)
        self.assertTrue(any("onerror" in e for e in erreurs))


# ── Schémas de génération ────────────────────────────────────────────────────


class SchemasDeGenerationTest(SimpleTestCase):
    def test_le_schema_de_generation_accepte_le_defaut(self):
        """Ce qui contraint la génération doit accepter ce qui existe déjà."""
        from ..albert.json_guard import validate

        self.assertEqual(validate(CARTE_PAR_DEFAUT, schema_generation_carte()), [])
        self.assertEqual(
            validate(TABLEAU_PAR_DEFAUT, schema_generation_tableau()), []
        )

    def test_le_schema_de_generation_refuse_un_element_inconnu(self):
        from ..albert.json_guard import validate

        modele = carte_avec({"id": "x", "type": "carrousel", "position": {}})
        self.assertTrue(validate(modele, schema_generation_carte()))

    def test_le_schema_de_generation_ne_sert_pas_a_valider(self):
        """Son échec ne nomme pas le fautif — d'où la répartition par `type`."""
        from ..albert.json_guard import validate

        element = element_carte(4)
        del element["config"]["traces"][0]["color"]
        modele = carte_avec(element)

        par_anyof = validate(modele, schema_generation_carte())
        par_gardien, _ = verifier_carte(modele)

        self.assertTrue(par_anyof)
        self.assertFalse(any("color" in v for v in par_anyof))
        self.assertTrue(any("color" in e for e in par_gardien))

    def test_le_schema_de_generation_de_page_carte_accepte_le_defaut(self):
        from ..albert.json_guard import validate

        self.assertEqual(
            validate(PAGE_CARTE_PAR_DEFAUT, schema_generation_page_carte()), []
        )


# ── Page carte : ce qui casse, ce qui avertit ────────────────────────────────


class PageCarteTest(SimpleTestCase):
    def test_bulle_clic_obligatoire(self):
        """Une page carte sans bulle au clic perd toute l'information qu'un
        point portait."""
        modele = page_carte()
        del modele["bulle_clic"]
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("bulle_clic" in e for e in erreurs))

    def test_champ_admin_refuse(self):
        """La page carte ne charge pas les données administratives : un
        `admin.commune` n'y afficherait jamais rien."""
        modele = page_carte(bulle_clic={
            "content": "{{x}}",
            "fields": [{"placeholder": "{{x}}", "field": "admin.commune"}],
        })
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("admin.commune" in e for e in erreurs))
        self.assertTrue(any("colonne du parc" in e for e in erreurs))

    def test_champ_special_inconnu_refuse(self):
        modele = page_carte(bulle_clic={
            "content": "{{x}}",
            "fields": [{"placeholder": "{{x}}", "field": "$parametre_affiche"}],
        })
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("$parametre_affiche" in e for e in erreurs))

    def test_champs_speciaux_acceptes(self):
        modele = page_carte(bulle_clic={
            "content": "{{p}} {{v}} {{s}}",
            "fields": [
                {"placeholder": "{{p}}", "field": "$parametre"},
                {"placeholder": "{{v}}", "field": "$valeur"},
                {"placeholder": "{{s}}", "field": "$id_site"},
            ],
        })
        erreurs, _ = verifier_page_carte(modele)
        self.assertEqual(erreurs, [])

    def test_html_executable_refuse_dans_une_bulle(self):
        """Le contenu part dans la même porte que celui d'une carte
        d'identité : la barrière est la même."""
        modele = page_carte(bulle_clic={
            "content": '<img src=x onerror="alert(1)">',
            "fields": [],
        })
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("onerror" in e for e in erreurs))

    def test_placeholder_sans_entree_refuse(self):
        modele = page_carte(bulle_clic={"content": "{{inconnu}}", "fields": []})
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("{{inconnu}}" in e for e in erreurs))

    def test_deux_categories_de_meme_nom_refusees(self):
        """La liste afficherait deux groupes homonymes."""
        modele = page_carte(categories=[
            {"nom": "Risques", "cartes": ["Inondations"]},
            {"nom": "Risques", "cartes": ["Retrait-gonflement"]},
        ])
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("déjà porté" in e for e in erreurs))

    def test_plusieurs_fonds_dans_une_meme_categorie(self):
        """Le cas normal d'un sommaire : une catégorie range plusieurs fonds.
        Ni erreur ni avertissement, même avec le catalogue renseigné."""
        modele = page_carte(categories=[
            {"nom": "Risques", "ordre": 1,
             "cartes": ["Inondations", "Retrait-gonflement", "Canicule"]},
            {"nom": "Urbanisme", "ordre": 2, "cartes": ["PLU", "Cadastre"]},
        ])
        erreurs, avertissements = verifier_page_carte(
            modele,
            colonnes=COLONNES_CONNUES,
            cartes={"Inondations", "Retrait-gonflement", "Canicule", "PLU", "Cadastre"},
        )
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_carte_dans_deux_categories_refusee(self):
        modele = page_carte(categories=[
            {"nom": "Risques", "cartes": ["Inondations"]},
            {"nom": "Urbanisme", "cartes": ["Inondations"]},
        ])
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("apparaîtrait deux fois" in e for e in erreurs))

    def test_fond_inconnu_seulement_averti(self):
        """Un fond peut avoir été supprimé après l'écriture du sommaire :
        refuser rendrait le template inenregistrable."""
        modele = page_carte(categories=[{"nom": "Risques", "cartes": ["Disparue"]}])
        erreurs, avertissements = verifier_page_carte(modele, cartes={"PLU"})
        self.assertEqual(erreurs, [])
        self.assertTrue(any("Disparue" in a for a in avertissements))

    def test_fond_hors_categorie_reste_atteignable(self):
        """Le repli n'est pas optionnel : on le dit, on ne le masque pas."""
        modele = page_carte(categories=[{"nom": "Risques", "cartes": ["PLU"]}])
        _, avertissements = verifier_page_carte(modele, cartes={"PLU", "Orpheline"})
        self.assertTrue(any("Orpheline" in a and "Toutes les cartes" in a
                            for a in avertissements))

    def test_categorie_vide_avertie(self):
        modele = page_carte(categories=[{"nom": "Risques", "cartes": []}])
        _, avertissements = verifier_page_carte(modele)
        self.assertTrue(any("catégorie vide" in a for a in avertissements))

    def test_meme_ordre_averti(self):
        modele = page_carte(categories=[
            {"nom": "A", "ordre": 1, "cartes": ["x"]},
            {"nom": "B", "ordre": 1, "cartes": ["y"]},
        ])
        _, avertissements = verifier_page_carte(modele)
        self.assertTrue(any("même ordre" in a for a in avertissements))

    def test_survol_trop_long_averti(self):
        """Clic et survol ne portent pas le même contenu : une infobulle qui
        masque la carte ne sert plus à rien."""
        modele = page_carte(bulle_survol={
            "content": "<b>x</b>" + "a" * 500,
            "fields": [],
        })
        _, avertissements = verifier_page_carte(modele)
        self.assertTrue(any("infobulle" in a for a in avertissements))

    def test_survol_absent_nest_pas_une_faute(self):
        """C'est l'état actuel de la page : seul le clic ouvre quelque chose."""
        modele = page_carte()
        del modele["bulle_survol"]
        erreurs, avertissements = verifier_page_carte(modele)
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_cle_non_prevue_refusee(self):
        modele = page_carte(deplacment={"actif": True})
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("deplacment" in e for e in erreurs))

    def test_colonne_inconnue_seulement_avertie(self):
        modele = page_carte(bulle_clic={
            "content": "{{x}}",
            "fields": [{"placeholder": "{{x}}", "field": "Surface utile"}],
        })
        erreurs, avertissements = verifier_page_carte(modele, colonnes=COLONNES_CONNUES)
        self.assertEqual(erreurs, [])
        self.assertTrue(any("Surface utile" in a for a in avertissements))


# ── Page carte : les LCZ du Cerema ───────────────────────────────────────────


def lcz(**remplacements):
    """Un bloc LCZ activé et pourvu d'une adresse de service de tuiles, à
    abîmer morceau par morceau."""
    bloc = {
        "actif": True,
        "libelle": "LCZ Cerema",
        "url": "https://exemple.invalid/server/rest/services/X/MapServer",
    }
    bloc.update(remplacements)
    return bloc


def calcul_lcz(**remplacements):
    """Un calcul complet : une colonne, un rayon, deux coefficients utiles."""
    bloc = {
        "colonne": "Usage",
        "rayon_m": 200,
        "unite": "pourcent",
        "constante": 1.0,
        "coefficients": [
            {"lcz": "2", "coefficient": 0.03},
            {"lcz": "A", "coefficient": -0.02},
        ],
    }
    bloc.update(remplacements)
    return bloc


#: Transcription de `calculLczParDefaut`
#: (frontend/src/app/shared/map-page/lcz-cerema.ts) : le calcul livré avec
#: l'application, soit le niveau d'îlot de chaleur urbain du Cerema. Ce sont des
#: coefficients de régression sur des **m²** dans un rayon de 600 m, d'où leur
#: très petite magnitude. Comme les deux autres transcriptions de ce fichier,
#: celle-ci doit rester fidèle : c'est ici que l'écart se verra.
CALCUL_LCZ_PAR_DEFAUT = {
    "colonne": "niveau_icu_cerema",
    "rayon_m": 600,
    "unite": "m2",
    "constante": 0.368086767329784,
    "couverture_min_pct": 80,
    "coefficients": [
        {"lcz": "1", "coefficient": 0.000015150153018758},
        {"lcz": "2", "coefficient": 2.89004506056206e-6},
        {"lcz": "3", "coefficient": 2.33506906717685e-6},
        {"lcz": "4", "coefficient": 6.85540586313303e-6},
        {"lcz": "5", "coefficient": 2.46873648390513e-6},
        {"lcz": "6", "coefficient": 1.51364561862684e-6},
        {"lcz": "7", "coefficient": 0},
        {"lcz": "8", "coefficient": 9.4982031774702e-7},
        {"lcz": "9", "coefficient": 7.20658274705543e-7},
        # Absente du jeu fourni : écrite à zéro, et non omise.
        {"lcz": "10", "coefficient": 0},
        {"lcz": "A", "coefficient": -2.10123264864545e-8},
        {"lcz": "B", "coefficient": -8.58435939671231e-8},
        {"lcz": "C", "coefficient": -9.13103251685051e-8},
        {"lcz": "D", "coefficient": -4.16387262422858e-8},
        {"lcz": "E", "coefficient": 3.82213011762729e-7},
        {"lcz": "F", "coefficient": 6.8468737694371e-9},
        {"lcz": "G", "coefficient": 1.82063749302328e-7},
    ],
}


class PageCarteLczTest(SimpleTestCase):
    def test_absence_du_bloc_nest_pas_une_faute(self):
        """Le défaut livré ne porte pas de LCZ : la page carte est celle d'avant."""
        erreurs, avertissements = verifier_page_carte(page_carte())
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_bloc_complet_sans_erreur_ni_avertissement(self):
        modele = page_carte(lcz_cerema=lcz(calcul=calcul_lcz()))
        erreurs, avertissements = verifier_page_carte(
            modele, colonnes=COLONNES_CONNUES, cartes={"PLU"}
        )
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_cle_non_prevue_refusee(self):
        modele = page_carte(lcz_cerema=lcz(adresse="https://exemple.invalid"))
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("adresse" in e for e in erreurs))

    def test_libelle_qui_reprend_un_fond_existant_refuse(self):
        """Les deux occuperaient la même ligne de la liste, et c'est le fond
        importé qui deviendrait injoignable — sans que rien ne le dise."""
        modele = page_carte(lcz_cerema=lcz(libelle="PLU"))
        erreurs, _ = verifier_page_carte(modele, cartes={"PLU"})
        self.assertTrue(any("injoignable" in e for e in erreurs))

    def test_libelle_homonyme_dun_fond_absent_du_catalogue_passe(self):
        modele = page_carte(lcz_cerema=lcz(libelle="PLU"))
        erreurs, _ = verifier_page_carte(modele, cartes={"Cadastre"})
        self.assertEqual(erreurs, [])

    def test_lcz_rangeable_dans_une_categorie(self):
        """L'entrée LCZ n'est pas un fond du catalogue, mais elle occupe une
        ligne de la même liste : la ranger ne doit pas faire avertir."""
        modele = page_carte(
            lcz_cerema=lcz(),
            categories=[{"nom": "Climat", "cartes": ["LCZ Cerema"]}],
        )
        erreurs, avertissements = verifier_page_carte(modele, cartes=set())
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_lcz_inactive_nest_pas_un_fond_rangeable(self):
        """Désactivée, l'entrée n'apparaît pas : la citer est un oubli, et il
        est dit — comme pour un fond supprimé."""
        modele = page_carte(
            lcz_cerema=lcz(actif=False),
            categories=[{"nom": "Climat", "cartes": ["LCZ Cerema"]}],
        )
        erreurs, avertissements = verifier_page_carte(modele, cartes=set())
        self.assertEqual(erreurs, [])
        self.assertTrue(any("LCZ Cerema" in a for a in avertissements))

    def test_activee_sans_adresse_seulement_avertie(self):
        """Le frontend pré-remplit l'adresse du service national, mais
        l'administrateur reste libre de l'effacer — pour en coller une autre, ou
        parce qu'il en est au milieu de son formulaire. Cela doit s'enregistrer."""
        modele = page_carte(lcz_cerema=lcz(url=""))
        erreurs, avertissements = verifier_page_carte(modele)
        self.assertEqual(erreurs, [])
        self.assertTrue(any("url" in a and "n'apparaîtra pas" in a for a in avertissements))

    def test_adresse_de_requete_au_lieu_du_service_avertie(self):
        """La faute la plus facile en recopiant une adresse : garder le
        `/query` et ses paramètres au lieu de s'arrêter au service."""
        modele = page_carte(lcz_cerema=lcz(
            url="https://exemple.invalid/server/rest/services/X/MapServer/0/query?f=geojson"
        ))
        erreurs, avertissements = verifier_page_carte(modele)
        self.assertEqual(erreurs, [])
        self.assertTrue(any("/MapServer" in a for a in avertissements))

    def test_adresse_de_couche_au_lieu_du_service_avertie(self):
        """Un numéro de couche recopié d'une adresse vectorielle : les tuiles
        se demandent au SERVICE, pas à une de ses couches."""
        modele = page_carte(lcz_cerema=lcz(
            url="https://exemple.invalid/server/rest/services/X/MapServer/0"
        ))
        _, avertissements = verifier_page_carte(modele)
        self.assertTrue(any("service de tuiles" in a for a in avertissements))

    def test_gabarit_de_tuile_deja_ecrit_averti(self):
        """Collé depuis une autre carte : le frontend complète lui-même, et
        l'adresse doublée ne rendrait aucune image."""
        modele = page_carte(lcz_cerema=lcz(
            url="https://exemple.invalid/server/rest/services/X/MapServer/tile/{z}/{y}/{x}"
        ))
        _, avertissements = verifier_page_carte(modele)
        self.assertTrue(any("service de tuiles" in a for a in avertissements))

    def test_adresse_de_service_de_tuiles_ne_fait_pas_avertir(self):
        modele = page_carte(lcz_cerema=lcz(
            url="https://exemple.invalid/server/rest/services/X/MapServer"
        ))
        erreurs, avertissements = verifier_page_carte(modele)
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_couche_dynamique_du_cerema_avertie_nommement(self):
        """**Le piège de cet écran.** Le Cerema publie deux services pour la
        même donnée : la couche dynamique `…_mil`, sans cache de tuiles, et la
        Tile Layer `…_tl` qui en a un. La première a la bonne forme d'adresse,
        passe donc l'avertissement générique, et laisse une carte entièrement
        vide — chaque tuile répondant 404. Elle se nomme.
        """
        modele = page_carte(lcz_cerema=lcz(
            url="https://cartagene.cerema.fr/server/rest/services/"
                "l_lcz_spot_000_2022_mil/MapServer"
        ))
        erreurs, avertissements = verifier_page_carte(modele)
        self.assertEqual(erreurs, [])
        self.assertTrue(any("Map Image Layer" in a for a in avertissements))
        # L'avertissement ne sert à rien s'il ne donne pas l'adresse de rechange.
        self.assertTrue(any(SERVICE_LCZ_TUILES in a for a in avertissements))

    def test_tile_layer_du_cerema_ne_fait_pas_avertir(self):
        """L'adresse livrée par le frontend : celle-ci doit passer, sans quoi
        l'avertissement crierait sur le réglage par défaut."""
        modele = page_carte(lcz_cerema=lcz(
            url=f"https://cartagene.cerema.fr/server/rest/services/{SERVICE_LCZ_TUILES}"
        ))
        erreurs, avertissements = verifier_page_carte(modele)
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_cle_protocole_desormais_refusee(self):
        """Une seule façon de lire : la clé n'existe plus au schéma."""
        modele = page_carte(lcz_cerema=lcz(protocole="wfs"))
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("protocole" in e for e in erreurs))

    def test_cle_propriete_desormais_refusee(self):
        """Les surfaces se comptent sur des pixels : il n'y a plus de propriété
        d'entité qui porterait le code LCZ."""
        modele = page_carte(lcz_cerema=lcz(propriete="lcz"))
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("propriete" in e for e in erreurs))

    def test_les_cles_du_bloc_lcz_sont_figees(self):
        """**Le test qui a manqué, et ce qu'il a coûté.**

        Le schéma est une liste fermée. Quand `protocole` puis `propriete` en
        ont été retirées, les templates déjà enregistrés qui les portaient sont
        devenus inenregistrables : l'éditeur les relisait, les renvoyait, et le
        serveur refusait le template **entier** — plus aucun réglage de la page
        carte ne pouvait être sauvé, pas même celui qui aurait réparé le bloc.

        Retirer une clé d'ici est donc une migration, pas une simplification :
        il faut l'écarter au chargement côté éditeur (`ecarterLesClesInconnues`,
        frontend/src/app/pages/admin/map-page-settings/map-page-settings.component.ts).
        Ce test fige les deux listes pour qu'on ne puisse plus l'oublier.
        """
        self.assertEqual(
            set(_LCZ_CEREMA["properties"]),
            {"actif", "libelle", "url", "calcul"},
        )
        self.assertEqual(
            set(_CALCUL_LCZ["properties"]),
            {"colonne", "rayon_m", "unite", "coefficients", "constante",
             "couverture_min_pct"},
        )

    def test_deux_coefficients_pour_la_meme_classe_refuses(self):
        """Ils s'ajouteraient : le terme compte double, et la formule affichée
        a l'air juste."""
        modele = page_carte(lcz_cerema=lcz(calcul=calcul_lcz(coefficients=[
            {"lcz": "2", "coefficient": 0.03},
            {"lcz": "2", "coefficient": 0.01},
        ])))
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("s'ajouteraient" in e for e in erreurs))

    def test_code_hors_nomenclature_refuse(self):
        """Un coefficient porté par un code inexistant ne s'appliquerait à
        aucune maille : c'est un réglage qu'on croit avoir posé."""
        modele = page_carte(lcz_cerema=lcz(calcul=calcul_lcz(coefficients=[
            {"lcz": "11", "coefficient": 1},
        ])))
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("coefficients" in e for e in erreurs))

    def test_unite_inconnue_refusee(self):
        modele = page_carte(lcz_cerema=lcz(calcul=calcul_lcz(unite="hectare")))
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("unite" in e for e in erreurs))

    def test_rayon_hors_borne_refuse(self):
        modele = page_carte(lcz_cerema=lcz(calcul=calcul_lcz(rayon_m=50000)))
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("rayon_m" in e for e in erreurs))

    def test_rayon_nul_seulement_averti(self):
        modele = page_carte(lcz_cerema=lcz(calcul=calcul_lcz(rayon_m=0)))
        erreurs, avertissements = verifier_page_carte(modele)
        self.assertEqual(erreurs, [])
        self.assertTrue(any("rayon nul" in a for a in avertissements))

    def test_colonne_absente_seulement_avertie(self):
        modele = page_carte(lcz_cerema=lcz(calcul=calcul_lcz(colonne="")))
        erreurs, avertissements = verifier_page_carte(modele)
        self.assertEqual(erreurs, [])
        self.assertTrue(any("aucune colonne nommée" in a for a in avertissements))

    def test_colonne_inconnue_seulement_avertie(self):
        modele = page_carte(lcz_cerema=lcz(calcul=calcul_lcz(colonne="Surface utile")))
        erreurs, avertissements = verifier_page_carte(modele, colonnes=COLONNES_CONNUES)
        self.assertEqual(erreurs, [])
        self.assertTrue(any("Surface utile" in a for a in avertissements))

    def test_calcul_entierement_nul_averti(self):
        """Appliqué, il écrirait 0 sur chaque bâtiment du parc."""
        modele = page_carte(lcz_cerema=lcz(calcul=calcul_lcz(
            constante=0,
            coefficients=[{"lcz": c, "coefficient": 0} for c in ("1", "2", "A")],
        )))
        _, avertissements = verifier_page_carte(modele)
        self.assertTrue(any("écrirait 0" in a for a in avertissements))

    def test_calcul_sans_lcz_activee_averti(self):
        modele = page_carte(lcz_cerema=lcz(actif=False, calcul=calcul_lcz()))
        erreurs, avertissements = verifier_page_carte(modele)
        self.assertEqual(erreurs, [])
        self.assertTrue(any("ne sont pas activées" in a for a in avertissements))

    def test_seuil_de_couverture_hors_borne_refuse(self):
        modele = page_carte(lcz_cerema=lcz(
            calcul=calcul_lcz(couverture_min_pct=150)))
        erreurs, _ = verifier_page_carte(modele)
        self.assertTrue(any("couverture_min_pct" in e for e in erreurs))

    def test_seuil_de_couverture_nul_averti(self):
        """Un seuil à zéro écrit la constante sur un bâtiment dont le tampon ne
        porte aucune LCZ : c'est légal, et ce n'est probablement pas voulu."""
        modele = page_carte(lcz_cerema=lcz(calcul=calcul_lcz(couverture_min_pct=0)))
        erreurs, avertissements = verifier_page_carte(modele)
        self.assertEqual(erreurs, [])
        self.assertTrue(any("seuil nul" in a for a in avertissements))

    def test_seuil_de_couverture_total_averti(self):
        modele = page_carte(lcz_cerema=lcz(calcul=calcul_lcz(couverture_min_pct=100)))
        _, avertissements = verifier_page_carte(modele)
        self.assertTrue(any("entièrement cartographié" in a for a in avertissements))

    def test_le_calcul_livre_par_defaut_passe_sans_erreur_ni_avertissement(self):
        """Ce que l'administrateur obtient en cochant « Définir le calcul ».

        Un gardien qui refuserait le calcul livré serait faux par construction,
        et un gardien qui l'avertirait apprendrait à ignorer ses propres
        avertissements. Mêmes exigences que pour les templates par défaut.
        """
        modele = page_carte(lcz_cerema=lcz(calcul=CALCUL_LCZ_PAR_DEFAUT))
        erreurs, avertissements = verifier_page_carte(
            modele,
            colonnes={"niveau_icu_cerema"} | COLONNES_CONNUES,
            cartes=set(),
        )
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_les_dix_sept_classes_sont_couvertes_par_le_calcul_livre(self):
        """Dix-sept lignes, une par classe, dans l'ordre de la nomenclature :
        un zéro délibéré ne doit pas se confondre avec un oubli."""
        codes = [c["lcz"] for c in CALCUL_LCZ_PAR_DEFAUT["coefficients"]]
        self.assertEqual(codes, list(CODES_LCZ))

    def test_le_schema_de_generation_accepte_un_bloc_lcz(self):
        """L'assistant peut proposer ce bloc comme les autres."""
        from ..albert.json_guard import validate

        modele = page_carte(lcz_cerema=lcz(calcul=calcul_lcz()))
        self.assertEqual(validate(modele, schema_generation_page_carte()), [])


# ── Fermeture des énumérations de champs ─────────────────────────────────────


class FermetureDesChampsTest(SimpleTestCase):
    def test_le_champ_devient_une_enumeration(self):
        """C'est ce qui rend l'invention d'une colonne impossible, et non
        seulement déconseillée."""
        ferme = fermer_les_champs(schema_generation_carte(), ["$id_site", "Commune"])
        reference = ferme["properties"]["elements"]["items"]["anyOf"][0]
        champ = reference["properties"]["fields"]["items"]["properties"]["field"]
        self.assertEqual(champ["enum"], ["$id_site", "Commune"])

    def test_les_parametres_aussi(self):
        ferme = fermer_les_champs(schema_generation_tableau(), ["Note globale"])
        premier = ferme["properties"]["elements"]["items"]["anyOf"][0]
        parametres = premier["properties"]["parameters"]
        self.assertEqual(parametres["anyOf"][1]["items"]["enum"], ["Note globale"])
        self.assertEqual(parametres["anyOf"][0]["const"], "auto")

    def test_sans_liste_le_schema_est_inchange(self):
        """Une énumération vide refuserait tout : un parc dont on ne connaît
        pas les colonnes ne doit pas devenir inéditable."""
        schema = schema_generation_carte()
        self.assertEqual(fermer_les_champs(schema, None), schema)
        self.assertEqual(fermer_les_champs(schema, []), schema)

    def test_le_defaut_passe_le_schema_ferme(self):
        """La fermeture ne doit pas refuser ce qui existe déjà."""
        from ..albert.json_guard import validate

        champs = champs_autorises_carte(
            {f["field"] for e in CARTE_PAR_DEFAUT["elements"]
             for f in e.get("fields", [])}
            | {"Note globale"}
        )
        ferme = fermer_les_champs(schema_generation_carte(), champs)
        self.assertEqual(validate(CARTE_PAR_DEFAUT, ferme), [])

    def test_le_vocabulaire_de_la_page_carte_na_pas_de_admin(self):
        carte_identite = champs_autorises_carte(["Commune"])
        page = champs_autorises_page_carte(["Commune"])
        self.assertIn("admin.commune", carte_identite)
        self.assertFalse(any(c.startswith("admin.") for c in page))
        self.assertIn("$parametre", page)
        self.assertNotIn("$parametre", carte_identite)


# ── L'agent qui propose un template ──────────────────────────────────────────

ACTIVE = dict(ALBERT_ENABLED=True, ALBERT_API_KEY="cle-de-test", ALBERT_MAX_RETRIES=0,
              ALBERT_MODEL_TEXT="grand")


class FakeResponse:
    def __init__(self, status_code=200, payload=None):
        self.status_code = status_code
        self._payload = payload
        self.text = json.dumps(payload or {})
        self.headers = {}
        self.content = self.text.encode("utf-8")

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        if not self.responses:
            raise AssertionError(f"appel inattendu : {method} {url}")
        return self.responses.pop(0)

    def close(self):
        pass


CATALOGUE = FakeResponse(200, {"object": "list", "data": [
    {"id": "grand", "type": "text-generation", "aliases": [], "max_context_length": 128000},
]})


def _completion(contenu):
    return FakeResponse(200, {
        "id": "c1", "model": "grand",
        "choices": [{"index": 0, "finish_reason": "stop",
                     "message": {"role": "assistant", "content": contenu}}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7, "cost": 0.0},
    })


def _client(responses):
    session = FakeSession(responses)
    return AlbertClient(session=session), session


class DiffTest(SimpleTestCase):
    def test_element_retire_est_vu(self):
        """C'est la façon la plus discrète dont une proposition peut faire
        perdre quelque chose."""
        apres = carte()
        apres["elements"] = apres["elements"][:-1]
        retire = CARTE_PAR_DEFAUT["elements"][-1]["id"]
        resultat = agent.diff(CARTE_PAR_DEFAUT, apres, agent.CARTE)
        self.assertEqual(resultat["retires"], [retire])
        self.assertEqual(resultat["ajoutes"], [])

    def test_element_modifie_et_grille_modifiee(self):
        apres = carte()
        apres["card"] = dict(apres["card"], grid_cols=6)
        apres["elements"][0] = dict(apres["elements"][0], content="<h3>autre</h3>")
        resultat = agent.diff(CARTE_PAR_DEFAUT, apres, agent.CARTE)
        self.assertEqual(resultat["modifies"], [CARTE_PAR_DEFAUT["elements"][0]["id"]])
        self.assertTrue(resultat["grille_modifiee"])

    def test_page_carte_diff_par_blocs(self):
        apres = page_carte(deplacement={"actif": True})
        del apres["bulle_survol"]
        resultat = agent.diff(PAGE_CARTE_PAR_DEFAUT, apres, agent.PAGE_CARTE)
        self.assertEqual(resultat["retires"], ["bulle_survol"])
        self.assertEqual(resultat["modifies"], ["deplacement"])


@override_settings(**ACTIVE)
class AgentTest(SimpleTestCase):
    def setUp(self):
        catalog.invalidate()

    def tearDown(self):
        catalog.invalidate()

    def _reponse(self, template, commentaire="fait"):
        return _completion(json.dumps(
            {"template": template, "commentaire": commentaire}, ensure_ascii=False
        ))

    def test_demande_vide_aucun_appel(self):
        client, session = _client([])
        rapport, usage = agent.proposer(
            client, type_template=agent.PAGE_CARTE, demande="   "
        )
        self.assertFalse(rapport["appel_effectue"])
        self.assertIsNone(usage)
        self.assertEqual(session.calls, [])

    def test_type_inconnu_leve(self):
        client, _ = _client([])
        with self.assertRaises(ValueError):
            agent.proposer(client, type_template="affiche", demande="x")

    def test_proposition_acceptee_rend_le_template_entier_et_son_diff(self):
        voulu = page_carte(deplacement={"actif": True})
        client, _ = _client([CATALOGUE, self._reponse(voulu)])
        rapport, _ = agent.proposer(
            client,
            type_template=agent.PAGE_CARTE,
            demande="autorise le déplacement des points",
            template_courant=PAGE_CARTE_PAR_DEFAUT,
            colonnes=COLONNES_CONNUES,
        )
        self.assertEqual(rapport["propose"]["deplacement"], {"actif": True})
        self.assertEqual(rapport["diff"]["modifies"], ["deplacement"])
        self.assertEqual(rapport["erreurs"], [])
        self.assertEqual(rapport["tentatives"], 1)

    def test_proposition_refusee_est_reparee_avec_les_messages_du_gardien(self):
        """Les messages du gardien nomment le chemin du fautif : c'est
        exactement ce qu'il faut pour corriger sans tout reprendre."""
        fautif = page_carte(bulle_clic={"content": "{{inconnu}}", "fields": []})
        client, session = _client([
            CATALOGUE, self._reponse(fautif), self._reponse(page_carte()),
        ])
        rapport, _ = agent.proposer(
            client,
            type_template=agent.PAGE_CARTE,
            demande="mets le nom en gras",
            template_courant=PAGE_CARTE_PAR_DEFAUT,
        )
        self.assertEqual(rapport["erreurs"], [])
        self.assertEqual(rapport["tentatives"], 2)
        # La consigne de reprise porte bien le message du gardien.
        reprise = json.dumps(session.calls[-1]["json"], ensure_ascii=False)
        self.assertIn("{{inconnu}}", reprise)

    def test_proposition_refusee_deux_fois_nest_pas_livree(self):
        """Elle est rendue sous `refuse`, avec ses erreurs : la cacher
        priverait l'utilisateur de quoi reformuler."""
        fautif = page_carte(bulle_clic={
            "content": '<img src=x onerror="alert(1)">', "fields": [],
        })
        client, _ = _client([CATALOGUE, self._reponse(fautif), self._reponse(fautif)])
        rapport, _ = agent.proposer(
            client, type_template=agent.PAGE_CARTE, demande="ajoute une image",
            template_courant=PAGE_CARTE_PAR_DEFAUT,
        )
        self.assertIsNone(rapport["propose"])
        self.assertIsNotNone(rapport["refuse"])
        self.assertTrue(any("onerror" in e for e in rapport["erreurs"]))
        self.assertIsNone(rapport["diff"])

    def test_les_champs_autorises_sont_dans_le_message(self):
        client, session = _client([CATALOGUE, self._reponse(page_carte())])
        agent.proposer(
            client, type_template=agent.PAGE_CARTE, demande="x",
            template_courant=PAGE_CARTE_PAR_DEFAUT, colonnes=COLONNES_CONNUES,
            cartes={"PLU"},
        )
        envoye = json.dumps(session.calls[-1]["json"], ensure_ascii=False)
        self.assertIn("Commune", envoye)
        self.assertIn("PLU", envoye)
        self.assertIn("$parametre", envoye)

    def test_lagent_ne_peut_pas_inventer_une_colonne(self):
        """L'énumération fermée agit AVANT le gardien : une colonne inventée
        fait échouer l'appel, elle ne ressort pas en avertissement. C'est
        l'invariant le plus fort de ce chantier, et il se paie d'un appel
        perdu plutôt que d'un template faux."""
        propose = page_carte(bulle_clic={
            "content": "{{x}}",
            "fields": [{"placeholder": "{{x}}", "field": "Colonne inventée"}],
        })
        client, _ = _client([CATALOGUE, self._reponse(propose), self._reponse(propose)])
        with self.assertRaises(AlbertSchemaViolation) as leve:
            agent.proposer(
                client, type_template=agent.PAGE_CARTE, demande="x",
                colonnes=COLONNES_CONNUES,
            )
        self.assertTrue(any("Colonne inventée" in v for v in leve.exception.violations))

    def test_sans_colonnes_connues_rien_nest_ferme(self):
        """Fermer sur le seul triplet refuserait toute colonne du parc, donc
        tout template utile — et le refus viendrait du schéma, sans dire que
        le vrai problème était une liste de colonnes introuvable."""
        client, session = _client([CATALOGUE, self._reponse(page_carte())])
        rapport, _ = agent.proposer(
            client, type_template=agent.PAGE_CARTE, demande="x",
            template_courant=PAGE_CARTE_PAR_DEFAUT, colonnes=None,
        )
        self.assertIsNotNone(rapport["propose"])
        envoye = json.dumps(session.calls[-1]["json"], ensure_ascii=False)
        self.assertIn("n'a pas pu être établie", envoye)

    def test_avertissements_ne_bloquent_pas_une_proposition(self):
        """Un gardien qui refuserait sur avertissement rendrait l'agent
        inutilisable : une catégorie vide est une maladresse, pas une faute."""
        propose = page_carte(categories=[{"nom": "Risques", "cartes": []}])
        client, _ = _client([CATALOGUE, self._reponse(propose)])
        rapport, _ = agent.proposer(
            client, type_template=agent.PAGE_CARTE, demande="x",
            colonnes=COLONNES_CONNUES,
        )
        self.assertIsNotNone(rapport["propose"])
        self.assertTrue(any("catégorie vide" in a for a in rapport["avertissements"]))


# ── Règles cartographiques ($.regles) ────────────────────────────────────────


#: Une donnée d'entrée de type liste, telle que `inputs.type` l'écrit.
TYPE_ALEA = "faible\\moyen\\fort"

COLONNES_REGLES = COLONNES_CONNUES | {"Aléa inondation", "Hauteur d'eau"}
CARTES_REGLES = {"Inondation"}


def regle(**remplacements):
    """Une règle complète et juste : une classe 1/2/3 vers une donnée liste."""
    base = {
        "id": "r1",
        "source": "Inondation",
        "attribut": "classe",
        "cible": "Aléa inondation",
        "type_cible": TYPE_ALEA,
        "correspondances": [
            {"lue": "1", "ecrite": "faible"},
            {"lue": "2", "ecrite": "moyen"},
            {"lue": "3", "ecrite": "fort"},
            {"lue": "0", "ecrite": None},
        ],
        "representation": {"mode": "liste", "ordre": ["faible", "moyen", "fort"], "hors_echelle": []},
    }
    base.update(remplacements)
    return base


def regle_numerique(**remplacements):
    base = regle(
        id="r2", attribut="hauteur", cible="Hauteur d'eau", type_cible="float",
        correspondances=[{"lue": "-999", "ecrite": None}],
        representation={"mode": "numerique", "min": 0, "max": 2.5, "inverse": False},
    )
    base.update(remplacements)
    return base


def verifier_regles_seules(*regles):
    return verifier_page_carte(
        page_carte(regles=list(regles)), colonnes=COLONNES_REGLES, sources=CARTES_REGLES,
    )


class ReglesCartoTest(SimpleTestCase):
    def test_regles_justes_sans_erreur_ni_avertissement(self):
        erreurs, avertissements = verifier_regles_seules(regle(), regle_numerique())
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_regle_incomplete_enregistrable_mais_avertie(self):
        """C'est l'état d'une règle qu'on vient d'ajouter : la refuser
        empêcherait d'enregistrer le reste du paramétrage."""
        erreurs, avertissements = verifier_regles_seules(regle(attribut=""))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("règle incomplète (attribut)" in a for a in avertissements))

    def test_une_regle_sans_donnee_ecrite_ne_fait_qu_afficher(self):
        """La donnée écrite est facultative : la carte se colore, « Appliquer »
        n'écrit rien. Ce n'est pas un manque."""
        erreurs, avertissements = verifier_regles_seules(regle(cible="", type_cible="", nom="Inondations"))
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_deux_regles_du_meme_nom_refusees(self):
        """Le nom est celui de la carte dans la liste : on choisit une carte par lui."""
        erreurs, _ = verifier_regles_seules(regle(nom="Aléa"), regle_numerique(nom="Aléa"))
        self.assertTrue(any("$.regles[1].nom" in e and "même nom" in e for e in erreurs))

    def test_deux_regles_d_affichage_du_meme_fond_se_distinguent_par_leur_nom(self):
        sans_donnee = dict(cible="", type_cible="")
        erreurs, _ = verifier_regles_seules(regle(id="a", **sans_donnee), regle(id="b", **sans_donnee))
        self.assertTrue(any("nommez différemment" in e for e in erreurs))
        erreurs, _ = verifier_regles_seules(regle(id="a", nom="Classes", **sans_donnee),
                                            regle(id="b", nom="Classes 2", **sans_donnee))
        self.assertEqual(erreurs, [])

    def test_noms_de_la_liste_provisoires_puis_uniques(self):
        """Sans nom : celui du fond, suivi de la donnée quand le fond a plusieurs
        règles — c'est ce qui garde valides les sommaires d'avant les noms."""
        seule = page_carte(regles=[regle()])
        self.assertEqual(regles_carto.noms_des_cartes(seule, []), ["Inondation"])
        deux = page_carte(regles=[regle(), regle_numerique()])
        self.assertEqual(regles_carto.noms_des_cartes(deux, []),
                         ["Inondation › Aléa inondation", "Inondation › Hauteur d'eau"])
        # Une règle par défaut homonyme d'une carte du groupe est suffixée.
        homonyme = regle_numerique(nom="Risque", source="Argiles", cible="Retrait")
        avec_defaut = page_carte(regles=[regle(nom="Risque")])
        self.assertEqual(regles_carto.noms_des_cartes(avec_defaut, [homonyme]),
                         ["Risque", "Risque (par défaut)"])

    def test_cle_d_une_regle_et_de_son_retrait(self):
        self.assertEqual(regles_carto.cle_de_regle(regle()), ("Inondation", "Aléa inondation"))
        affichage = regle(cible="", type_cible="", nom="Classes")
        self.assertEqual(regles_carto.cle_de_regle(affichage), ("Inondation", "@Classes"))
        retrait = regles_carto.retrait_de(affichage)
        self.assertEqual(retrait, {"source": "Inondation", "cible": "", "nom": "Classes"})
        self.assertEqual(regles_carto.cle_de_regle(retrait), ("Inondation", "@Classes"))
        # Le retrait écarte bien la règle par défaut de la liste du groupe.
        groupe = page_carte(regles_defaut_retirees=[retrait])
        self.assertEqual(regles_carto.noms_des_cartes(groupe, [affichage]), [])

    def test_fond_et_donnee_inconnus_seulement_avertis(self):
        erreurs, avertissements = verifier_regles_seules(regle(source="Autre", cible="Absente"))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("$.regles[0].source" in a for a in avertissements))
        self.assertTrue(any("$.regles[0].cible" in a for a in avertissements))

    def test_deux_regles_pour_le_meme_couple_refusees(self):
        """C'est la clé qui fait qu'une règle de groupe remplace une règle par
        défaut : deux règles pour le même couple, et on ne saurait laquelle."""
        erreurs, _ = verifier_regles_seules(regle(), regle(id="r9", attribut="autre"))
        self.assertTrue(any("une seule règle par couple" in e for e in erreurs))

    def test_identifiants_dupliques_refuses(self):
        erreurs, _ = verifier_regles_seules(regle(), regle_numerique(id="r1"))
        self.assertTrue(any("$.regles[1].id" in e for e in erreurs))

    def test_meme_donnee_ecrite_par_deux_fonds_avertie(self):
        _, avertissements = verifier_regles_seules(regle(), regle(id="r3", source="Inondation 2"))
        self.assertTrue(any("écrite par 2 fonds" in a for a in avertissements))

    def test_correspondance_hors_possibilites_refusee(self):
        """Elle écrirait dans une donnée liste une valeur qui n'en est pas une."""
        erreurs, _ = verifier_regles_seules(regle(correspondances=[{"lue": "1", "ecrite": "très fort"}]))
        self.assertTrue(any("n'est pas une possibilité" in e for e in erreurs))

    def test_correspondance_non_numerique_refusee_pour_un_nombre(self):
        erreurs, _ = verifier_regles_seules(regle_numerique(correspondances=[{"lue": "x", "ecrite": "beaucoup"}]))
        self.assertTrue(any("n'est pas un nombre" in e for e in erreurs))

    def test_correspondance_virgule_decimale_acceptee(self):
        erreurs, _ = verifier_regles_seules(regle_numerique(correspondances=[{"lue": "x", "ecrite": "0,5"}]))
        self.assertEqual(erreurs, [])

    def test_correspondance_non_entiere_refusee_pour_un_entier(self):
        erreurs, _ = verifier_regles_seules(regle_numerique(
            type_cible="int", correspondances=[{"lue": "x", "ecrite": "1.5"}]))
        self.assertTrue(any("n'est pas entier" in e for e in erreurs))

    def test_valeur_lue_traduite_deux_fois_refusee(self):
        erreurs, _ = verifier_regles_seules(regle(correspondances=[
            {"lue": "1", "ecrite": "faible"}, {"lue": "1", "ecrite": "fort"},
        ]))
        self.assertTrue(any("déjà traduite" in e for e in erreurs))

    def test_representation_incompatible_avec_le_type_refusee(self):
        erreurs, _ = verifier_regles_seules(regle(
            representation={"mode": "numerique", "min": 0, "max": 1, "inverse": False}))
        self.assertTrue(any("$.regles[0].representation.mode" in e for e in erreurs))

    def test_representation_incomplete_nomme_la_propriete(self):
        """Le mode choisit la forme : l'erreur nomme `hors_echelle`, et non un
        « aucune branche anyOf » qui ne dirait pas quoi corriger."""
        erreurs, _ = verifier_regles_seules(regle(representation={"mode": "liste", "ordre": []}))
        self.assertTrue(any("hors_echelle" in e for e in erreurs))

    def test_valeur_sur_et_hors_echelle_refusee(self):
        erreurs, _ = verifier_regles_seules(regle(representation={
            "mode": "liste", "ordre": ["faible", "fort"], "hors_echelle": ["fort"]}))
        self.assertTrue(any("à la fois sur l'échelle et hors échelle" in e for e in erreurs))

    def test_valeur_deux_fois_sur_l_echelle_refusee(self):
        erreurs, _ = verifier_regles_seules(regle(representation={
            "mode": "liste", "ordre": ["faible", "faible"], "hors_echelle": []}))
        self.assertTrue(any("deux fois" in e for e in erreurs))

    def test_possibilite_oubliee_avertie(self):
        erreurs, avertissements = verifier_regles_seules(regle(representation={
            "mode": "liste", "ordre": ["faible", "fort"], "hors_echelle": []}))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("moyen" in a and "grises" in a for a in avertissements))

    def test_hors_echelle_explicite_n_est_pas_un_oubli(self):
        erreurs, avertissements = verifier_regles_seules(regle(representation={
            "mode": "liste", "ordre": ["faible", "fort"], "hors_echelle": ["moyen"]}))
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_bornes_inversees_refusees_et_egales_averties(self):
        erreurs, _ = verifier_regles_seules(regle_numerique(
            representation={"mode": "numerique", "min": 3, "max": 1, "inverse": False}))
        self.assertTrue(any("supérieur à max" in e for e in erreurs))
        erreurs, avertissements = verifier_regles_seules(regle_numerique(
            representation={"mode": "numerique", "min": 1, "max": 1, "inverse": True}))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("même couleur" in a for a in avertissements))

    def test_cle_non_prevue_refusee(self):
        erreurs, _ = verifier_regles_seules(regle(couleur="rouge"))
        self.assertTrue(any("« couleur » non prévue" in e for e in erreurs))

    def test_le_schema_de_generation_ne_connait_pas_les_regles(self):
        """L'assistant ne peut pas produire de règle : rien n'y fermerait les
        noms de données ni les valeurs."""
        self.assertIn("regles", PAGE_CARTE_SCHEMA["properties"])
        self.assertNotIn("regles", schema_generation_page_carte()["properties"])

    def test_retraits_de_regles_par_defaut_acceptes(self):
        erreurs, _ = verifier_page_carte(
            page_carte(regles_defaut_retirees=[{"source": "Inondation", "cible": "Aléa inondation"}]))
        self.assertEqual(erreurs, [])
        erreurs, _ = verifier_page_carte(
            page_carte(regles_defaut_retirees=[{"source": "Inondation", "cible": "x", "id": "r1"}]))
        self.assertTrue(any("« id » non prévue" in e for e in erreurs))

    def test_le_schema_de_generation_ne_connait_pas_les_retraits(self):
        self.assertNotIn("regles_defaut_retirees", schema_generation_page_carte()["properties"])

    def test_regle_par_defaut_complete_acceptee(self):
        erreurs, avertissements = regles_carto.verifier_regle_defaut(regle(), cartes=CARTES_REGLES)
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_regle_par_defaut_incomplete_refusee(self):
        """Un groupe garde une règle à moitié faite le temps de la finir ; une
        règle par défaut s'impose à tous, incomplète elle n'y ferait rien."""
        erreurs, avertissements = regles_carto.verifier_regle_defaut(regle(attribut=""))
        self.assertTrue(any("doit être complète (manque attribut)" in e for e in erreurs))
        self.assertFalse(any("règle incomplète" in a for a in avertissements))
        # Qui écrit doit dire dans quel type.
        erreurs, _ = regles_carto.verifier_regle_defaut(regle(type_cible=""))
        self.assertTrue(any("manque type_cible" in e for e in erreurs))

    def test_regle_par_defaut_qui_n_ecrit_rien_acceptee(self):
        erreurs, _ = regles_carto.verifier_regle_defaut(regle(cible="", type_cible="", nom="Inondations"))
        self.assertEqual(erreurs, [])

    def test_regles_par_defaut_d_affichage_rangees_par_nom(self):
        """Deux règles d'un même fond qui n'écrivent rien ne se remplacent pas :
        leur clé est leur nom."""
        une = regle(cible="", type_cible="", nom="Classes")
        autre = regle(cible="", type_cible="", nom="Classes brutes")
        regles, _ = regles_carto.ranger_regle_defaut([], une)
        regles, remplacee = regles_carto.ranger_regle_defaut(regles, autre)
        self.assertFalse(remplacee)
        self.assertEqual(len(regles), 2)
        restantes, retiree = regles_carto.retirer_regle_defaut(regles, "", "Classes")
        self.assertTrue(retiree)
        self.assertEqual([r["nom"] for r in restantes], ["Classes brutes"])

    def test_regle_par_defaut_fautive_nommee_sous_regle(self):
        erreurs, _ = regles_carto.verifier_regle_defaut(
            regle(correspondances=[{"lue": "1", "ecrite": "très fort"}]))
        self.assertTrue(any(e.startswith("$.regle.correspondances[0]") for e in erreurs))

    def test_ranger_une_regle_par_defaut_remplace_la_meme_donnee(self):
        premiere, remplacee = regles_carto.ranger_regle_defaut([], regle())
        self.assertFalse(remplacee)
        self.assertEqual(premiere[0]["id"], regles_carto.identifiant_regle_defaut("Inondation", "Aléa inondation"))
        seconde, remplacee = regles_carto.ranger_regle_defaut(premiere, regle(attribut="classe_2"))
        self.assertTrue(remplacee)
        self.assertEqual([r["attribut"] for r in seconde], ["classe_2"])
        toutes, _ = regles_carto.ranger_regle_defaut(seconde, regle_numerique())
        self.assertEqual([r["cible"] for r in toutes], ["Aléa inondation", "Hauteur d'eau"])

    def test_retirer_une_regle_par_defaut(self):
        regles, _ = regles_carto.ranger_regle_defaut([], regle())
        restantes, retiree = regles_carto.retirer_regle_defaut(regles, "Aléa inondation")
        self.assertTrue(retiree)
        self.assertEqual(restantes, [])
        _, retiree = regles_carto.retirer_regle_defaut(regles, "Inconnue")
        self.assertFalse(retiree)

    def test_identifiant_de_regle_par_defaut(self):
        """Stable, propre au couple, et sous la borne du schéma (64)."""
        a = regles_carto.identifiant_regle_defaut("Inondation", "Aléa")
        self.assertEqual(a, regles_carto.identifiant_regle_defaut("Inondation", "Aléa"))
        self.assertNotEqual(a, regles_carto.identifiant_regle_defaut("Inondation", "Aléa 2"))
        self.assertNotEqual(a, regles_carto.identifiant_regle_defaut("InondationA", "léa"))
        self.assertLessEqual(len(a), 64)
        self.assertFalse(a.startswith("regle-"))

    def test_la_lecture_des_nombres_est_celle_de_l_import(self):
        """`regles_carto.nombre_de` est une copie de `map_lots.nombre_de` (ce
        paquet-ci est pur, `endpoints` ne l'est pas) : les deux doivent lire
        les mêmes nombres, sans quoi une correspondance validée ici serait
        lue autrement au profil."""
        import importlib.util
        import os

        chemin = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "endpoints", "maps", "map_lots.py")
        spec = importlib.util.spec_from_file_location("map_lots_compare", chemin)
        map_lots = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(map_lots)
        for valeur in (3, 2.5, True, None, "12,5", " 1.5e3 ", "-2", "fort", "", "1 234", "nan", "inf"):
            self.assertEqual(regles_carto.nombre_de(valeur), map_lots.nombre_de(valeur), repr(valeur))


@override_settings(**ACTIVE)
class AgentEtReglesTest(SimpleTestCase):
    """L'assistant de templates ne voit pas les règles, et ne les perd pas."""

    def setUp(self):
        catalog.invalidate()

    def tearDown(self):
        catalog.invalidate()

    def test_les_regles_sont_reposees_sur_la_proposition(self):
        # Une valeur témoin, qu'on ne trouve nulle part ailleurs dans le message
        # (le nom de la donnée, lui, figure dans la liste des champs autorisés).
        temoin = regle(correspondances=[{"lue": "témoin-7f3a", "ecrite": "faible"}])
        courant = page_carte(regles=[temoin])
        # L'assistant rend le template sans règles : il ne peut pas en produire.
        voulu = page_carte(deplacement={"actif": True})
        client, session = _client([CATALOGUE, _completion(json.dumps(
            {"template": voulu, "commentaire": "fait"}, ensure_ascii=False))])
        rapport, _ = agent.proposer(
            client, type_template=agent.PAGE_CARTE, demande="autorise le déplacement",
            template_courant=courant, colonnes=COLONNES_REGLES, cartes=CARTES_REGLES,
        )
        self.assertEqual(rapport["erreurs"], [])
        self.assertEqual(rapport["propose"]["regles"], [temoin])
        self.assertEqual(rapport["diff"]["modifies"], ["deplacement"])
        self.assertEqual(rapport["diff"]["retires"], [])
        # Et le template envoyé au modèle ne les montrait pas.
        envoye = json.dumps(session.calls[-1]["json"], ensure_ascii=False)
        self.assertNotIn("témoin-7f3a", envoye)

    def test_les_donnees_affichees_sont_reposees_sur_la_proposition(self):
        bloc = {"donnees": [donnee_affichee(libelle="témoin-91c2")]}
        courant = page_carte(donnees_batiments=bloc)
        voulu = page_carte(deplacement={"actif": True})
        client, session = _client([CATALOGUE, _completion(json.dumps(
            {"template": voulu, "commentaire": "fait"}, ensure_ascii=False))])
        rapport, _ = agent.proposer(
            client, type_template=agent.PAGE_CARTE, demande="autorise le déplacement",
            template_courant=courant, colonnes=COLONNES_REGLES, cartes=CARTES_REGLES,
        )
        self.assertEqual(rapport["erreurs"], [])
        self.assertEqual(rapport["propose"]["donnees_batiments"], bloc)
        self.assertEqual(rapport["diff"]["modifies"], ["deplacement"])
        envoye = json.dumps(session.calls[-1]["json"], ensure_ascii=False)
        self.assertNotIn("témoin-91c2", envoye)

    def test_une_regle_fautive_en_place_n_empeche_pas_la_proposition(self):
        """Une règle à moitié réglée dans l'éditeur (bornes inversées) n'est pas
        l'affaire de la génération : elle ne doit ni faire refuser sa proposition,
        ni lui être donnée à corriger — elle ne la voit pas."""
        fautive = regle_numerique(representation={"mode": "numerique", "min": 3, "max": 1, "inverse": False})
        courant = page_carte(regles=[fautive])
        voulu = page_carte(deplacement={"actif": True})
        client, session = _client([CATALOGUE, _completion(json.dumps(
            {"template": voulu, "commentaire": "fait"}, ensure_ascii=False))])
        rapport, _ = agent.proposer(
            client, type_template=agent.PAGE_CARTE, demande="autorise le déplacement",
            template_courant=courant, colonnes=COLONNES_REGLES, cartes=CARTES_REGLES,
        )
        self.assertEqual(rapport["erreurs"], [])
        self.assertEqual(rapport["tentatives"], 1)
        self.assertEqual(rapport["propose"]["regles"], [fautive])

    def test_les_lcz_sont_rangeables_pour_la_generation(self):
        """Le gardien accepte de ranger l'entrée LCZ dans une catégorie : la
        génération doit la recevoir parmi les fonds rangeables."""
        url = f"https://example.org/arcgis/rest/services/{SERVICE_LCZ_TUILES}"
        courant = page_carte(lcz_cerema={"actif": True, "libelle": "Climat local", "url": url})
        reponse = _completion(json.dumps({"template": courant, "commentaire": "rien"}, ensure_ascii=False))
        # Deux réponses : la seconde ne sert que si le gardien demandait une reprise.
        client, session = _client([CATALOGUE, reponse, reponse])
        agent.proposer(client, type_template=agent.PAGE_CARTE, demande="range les fonds",
                       template_courant=courant, colonnes=COLONNES_REGLES, cartes=CARTES_REGLES)
        envoye = json.dumps(session.calls[-1]["json"], ensure_ascii=False)
        self.assertIn("Climat local", envoye.split("seuls noms rangeables")[-1])


# ── Données affichées sur les bâtiments ──────────────────────────────────────

TYPE_ZONE = "Hors du zonage/Risque Faible/Risque Moyen/Risque Fort"


def donnee_affichee(**champs):
    base = {"nom": "Cotation Risque RGA actuel", "nature": "indicateur", "type": "float",
            "categorie": "RGA"}
    base.update(champs)
    return base


def donnee_liste(**champs):
    base = {"nom": "Zone de risque RGA", "nature": "entree", "type": TYPE_ZONE, "categorie": "RGA",
            "representation": {"mode": "liste", "ordre": TYPE_ZONE.split("/"), "hors_echelle": []}}
    base.update(champs)
    return base


def verifier_donnees_seules(*donnees, colonnes=None, **bloc):
    return donnees_batiments.verifier_donnees(
        {"donnees_batiments": dict(bloc, donnees=list(donnees))}, colonnes=colonnes)


class DonneesBatimentsTest(SimpleTestCase):
    """`$.donnees_batiments` : ce que la page carte propose d'afficher."""

    def test_un_indicateur_sans_representation_suit_sa_methode(self):
        erreurs, avertissements = verifier_donnees_seules(donnee_affichee())
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_le_bloc_passe_le_gardien_de_la_page(self):
        erreurs, avertissements = verifier_page_carte(page_carte(donnees_batiments={
            "categories": [{"nom": "RGA"}],
            "donnees": [donnee_affichee(), donnee_liste()],
            "defaut_retirees": ["Cotation Exposition RGA actuelle"],
        }))
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_seuils_surcharges(self):
        erreurs, _ = verifier_donnees_seules(donnee_affichee(
            representation={"mode": "seuils", "seuils": [1.5, 2.5, 3.5], "sens": "indirect"}))
        self.assertEqual(erreurs, [])
        erreurs, _ = verifier_donnees_seules(donnee_affichee(
            representation={"mode": "seuils", "seuils": [3, 2, 1], "sens": "direct"}))
        self.assertTrue(any("pas croissants" in e for e in erreurs))
        erreurs, _ = verifier_donnees_seules(donnee_affichee(
            representation={"mode": "seuils", "seuils": [1, 2], "sens": "direct"}))
        self.assertTrue(erreurs)

    def test_un_texte_ne_se_colore_pas(self):
        erreurs, _ = verifier_donnees_seules(donnee_affichee(
            nom="Conseil RGA", type="str"))
        self.assertTrue(any("un texte reste lisible dans les bulles" in e for e in erreurs))

    def test_le_mode_suit_le_type(self):
        erreurs, _ = verifier_donnees_seules(donnee_liste(
            representation={"mode": "numerique", "min": 0, "max": 4, "inverse": False}))
        self.assertTrue(any("se représente en « liste »" in e for e in erreurs))
        erreurs, _ = verifier_donnees_seules(donnee_affichee(
            representation={"mode": "liste", "ordre": ["1"], "hors_echelle": []}))
        self.assertTrue(any("« seuils » ou « numerique »" in e for e in erreurs))

    def test_une_liste_ne_range_que_ses_possibilites(self):
        erreurs, _ = verifier_donnees_seules(donnee_liste(
            representation={"mode": "liste", "ordre": ["Risque Fort", "Très fort"], "hors_echelle": []}))
        self.assertTrue(any("Très fort" in e and "pas des possibilités" in e for e in erreurs))

    def test_une_possibilite_oubliee_est_grise(self):
        erreurs, avertissements = verifier_donnees_seules(donnee_liste(
            representation={"mode": "liste", "ordre": ["Risque Faible", "Risque Fort"],
                            "hors_echelle": ["Hors du zonage"]}))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("Risque Moyen" in a and "gris" in a for a in avertissements))

    def test_doublons_refuses(self):
        erreurs, _ = verifier_donnees_seules(donnee_affichee(), donnee_affichee(categorie="Autre"))
        self.assertTrue(any("déjà affichée" in e for e in erreurs))
        erreurs, _ = verifier_donnees_seules(categories=[{"nom": "RGA"}, {"nom": "RGA"}])
        self.assertTrue(any("déjà déclarée" in e for e in erreurs))

    def test_donnee_inconnue_avertie_seulement(self):
        erreurs, avertissements = verifier_donnees_seules(
            donnee_affichee(), colonnes={"Zone de risque RGA"})
        self.assertEqual(erreurs, [])
        self.assertTrue(any("ne la proposera pas" in a for a in avertissements))

    def test_categories_non_declarees_ou_vides_acceptees_sans_mot(self):
        """Une donnée par défaut porte la catégorie de son auteur : la nommer
        sans la déclarer n'est pas une faute. Et une catégorie déclarée sans
        donnée du groupe ordonne souvent des données par défaut."""
        erreurs, avertissements = verifier_donnees_seules(
            donnee_affichee(categorie="Ailleurs"), categories=[{"nom": "Vide"}])
        self.assertEqual((erreurs, avertissements), ([], []))

    def test_retrait_d_une_donnee_que_le_groupe_affiche_averti(self):
        _, avertissements = verifier_donnees_seules(
            donnee_affichee(), defaut_retirees=["Cotation Risque RGA actuel"])
        self.assertTrue(any("le retrait est sans objet" in a for a in avertissements))

    def test_cle_non_prevue_refusee(self):
        erreurs, _ = verifier_donnees_seules(donnee_affichee(couleur="rouge"))
        self.assertTrue(any("« couleur » non prévue" in e for e in erreurs))

    def test_le_schema_de_generation_ne_connait_pas_les_donnees(self):
        self.assertIn("donnees_batiments", PAGE_CARTE_SCHEMA["properties"])
        self.assertNotIn("donnees_batiments", schema_generation_page_carte()["properties"])

    def test_donnee_par_defaut(self):
        erreurs, avertissements = donnees_batiments.verifier_donnee_defaut(donnee_liste())
        self.assertEqual((erreurs, avertissements), ([], []))
        erreurs, _ = donnees_batiments.verifier_donnee_defaut(donnee_affichee(type="str"))
        self.assertTrue(any(e.startswith("$.donnee.type") for e in erreurs))
        erreurs, _ = donnees_batiments.verifier_donnee_defaut("x")
        self.assertTrue(erreurs)

    def test_ranger_et_retirer_une_donnee_par_defaut(self):
        a, b = donnee_affichee(), donnee_liste()
        donnees, remplacee = donnees_batiments.ranger_donnee_defaut([], a)
        self.assertFalse(remplacee)
        donnees, _ = donnees_batiments.ranger_donnee_defaut(donnees, b)
        # Remplacée à sa place : l'ordre des ajouts ordonne les catégories.
        donnees, remplacee = donnees_batiments.ranger_donnee_defaut(donnees, dict(a, libelle="Risque"))
        self.assertTrue(remplacee)
        self.assertEqual([d["nom"] for d in donnees], [a["nom"], b["nom"]])
        self.assertEqual(donnees[0]["libelle"], "Risque")
        restantes, retiree = donnees_batiments.retirer_donnee_defaut(donnees, b["nom"])
        self.assertTrue(retiree)
        self.assertEqual([d["nom"] for d in restantes], [a["nom"]])
        _, retiree = donnees_batiments.retirer_donnee_defaut(restantes, "Inconnue")
        self.assertFalse(retiree)


class IndicateurFinalTest(SimpleTestCase):
    """Une seule définition de l'indicateur final, pour `/v1/valuedatas` et la page carte."""

    @staticmethod
    def _module():
        import importlib.util
        import os

        chemin = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "endpoints", "values", "indicateur_final.py")
        spec = importlib.util.spec_from_file_location("indicateur_final_test", chemin)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_le_dernier_par_adresse_de_cellule(self):
        module = self._module()
        indicateurs = [
            {"name": "Risque", "excel_simple_name": "sheet_local_visible!L2"},
            {"name": "Végétation", "excel_simple_name": "sheet_local_visible!A2"},
            {"name": "Exposition", "excel_simple_name": "sheet_local_visible!F2"},
        ]
        self.assertEqual(module.indicateur_final(indicateurs)["name"], "Risque")
        self.assertIsNone(module.indicateur_final([]))
        self.assertIsNone(module.indicateur_final(None))

    def test_une_adresse_absente_ne_fait_pas_tomber_le_tri(self):
        module = self._module()
        indicateurs = [{"name": "Sans adresse"}, {"name": "A", "excel_simple_name": "s!A2"}]
        self.assertEqual(module.indicateur_final(indicateurs)["name"], "A")


# ── Gestes de l'assistant sur les règles et les données affichées ────────────


def catalogue_carto():
    """Ce qui existe pour un groupe : deux fonds, trois entrées, une méthode, des défauts."""
    return operations_carto.Catalogue(
        fonds={
            "Inondation": {"type": "geojson", "attributs": {
                "classe": {"presents": 18, "absents": 0, "min": 0, "max": 3, "distinctes_completes": True,
                           "distinctes": [["0", 1], ["1", 10], ["2", 5], ["3", 2]]},
                "hauteur": {"presents": 8, "absents": 0, "numeriques": 8, "min": -999, "max": 2,
                            "distinctes_completes": True,
                            "distinctes": [["-999", 1], ["0,5", 3], ["2", 4]]},
            }},
            "Ancien": {"type": "geojson", "attributs": None},
        },
        entrees={"Aléa inondation": TYPE_ALEA, "Hauteur d'eau": "float", "Commentaire": "str"},
        regles_defaut=[regle(id="defaut-1")],
        methodes=[{
            "id": 7, "nom": "RGA",
            "entrees": [{"name": "Zone de risque RGA", "type": TYPE_ZONE},
                        {"name": "Commentaire", "type": "str"}],
            "indicateurs": [
                {"name": "Cotation Risque RGA actuel", "type": "float", "seuils": [1, 2, 3],
                 "sens": "direct", "titres": ["RGA"], "final": False},
                {"name": "Cotation Risque RGA futur", "type": "float", "seuils": [1, 2, 3],
                 "sens": "indirect", "titres": ["Retrait-gonflement"], "final": True},
            ],
        }],
        donnees_defaut=[donnee_affichee(nom="Cotation Risque RGA actuel")],
    )


def gestes_regles(template, *gestes, catalogue=None):
    return operations_carto.appliquer_gestes_regles(template, list(gestes), catalogue or catalogue_carto())


def gestes_donnees(template, *gestes, catalogue=None):
    return operations_carto.appliquer_gestes_donnees(template, list(gestes), catalogue or catalogue_carto())


class GestesReglesTest(SimpleTestCase):
    """`modifier_regles` : ce que l'assistant peut faire des règles des fonds."""

    def test_regle_neuve_proposee_comme_dans_l_editeur(self):
        bilan = gestes_regles(page_carte(), {"geste": "poser", "source": "Inondation",
                                             "cible": "Hauteur d'eau", "attribut": "hauteur"})
        self.assertEqual(bilan.refus, [])
        [posee] = bilan.template["regles"]
        self.assertEqual(posee["id"], "regle-1")
        # Le type vient du groupe, jamais du geste.
        self.assertEqual(posee["type_cible"], "float")
        # Tout est un nombre : rien à ignorer, et l'échelle couvre toute la carte.
        self.assertEqual(posee["correspondances"], [])
        self.assertEqual(posee["representation"], {"mode": "numerique", "min": -999, "max": 2, "inverse": False})
        self.assertIn("Règle ajoutée", bilan.changements[0])

    def test_une_valeur_ignoree_n_ecrase_pas_l_echelle(self):
        bilan = gestes_regles(page_carte(), {
            "geste": "poser", "source": "Inondation", "cible": "Hauteur d'eau", "attribut": "hauteur",
            "correspondances": [{"lue": "-999", "ecrite": None}],
        })
        self.assertEqual(bilan.template["regles"][0]["representation"]["min"], 0.5)

    def test_l_entree_n_est_pas_modifiee(self):
        avant = page_carte(regles=[regle_numerique()])
        copie = json.loads(json.dumps(avant))
        gestes_regles(avant, {"geste": "retirer", "source": "Inondation", "cible": "Hauteur d'eau"})
        self.assertEqual(avant, copie)

    def test_fond_inconnu_refuse_avec_les_noms_approchants(self):
        bilan = gestes_regles(page_carte(), {"geste": "poser", "source": "Inondations",
                                             "cible": "Hauteur d'eau", "attribut": "hauteur"})
        self.assertEqual(bilan.changements, [])
        self.assertIn("« Inondation »", bilan.refus[0]["motif"])
        self.assertNotIn("regles", bilan.template)

    def test_un_indicateur_n_est_pas_une_cible(self):
        bilan = gestes_regles(page_carte(), {"geste": "poser", "source": "Inondation",
                                             "cible": "Cotation Risque RGA actuel", "attribut": "classe"})
        self.assertIn("jamais un indicateur", bilan.refus[0]["motif"])

    def test_attribut_inconnu_refuse_avec_la_liste(self):
        bilan = gestes_regles(page_carte(), {"geste": "poser", "source": "Inondation",
                                             "cible": "Hauteur d'eau", "attribut": "profondeur"})
        self.assertIn("« hauteur »", bilan.refus[0]["motif"])

    def test_fond_sans_profil_accepte_et_dit(self):
        bilan = gestes_regles(page_carte(), {"geste": "poser", "source": "Ancien",
                                             "cible": "Commentaire", "attribut": "value"})
        self.assertEqual(bilan.refus, [])
        self.assertTrue(any("pas de profil" in a for a in bilan.avertissements))

    def test_poser_sur_un_defaut_en_fait_une_copie_du_groupe(self):
        catalogue = catalogue_carto()
        defauts = json.loads(json.dumps(catalogue.regles_defaut))
        avant = page_carte(regles_defaut_retirees=[{"source": "Inondation", "cible": "Aléa inondation"}])
        bilan = gestes_regles(avant, {"geste": "poser", "source": "Inondation", "cible": "Aléa inondation",
                                      "representation": {"ordre": ["fort", "moyen", "faible"]}},
                              catalogue=catalogue)
        [copie] = bilan.template["regles"]
        # L'attribut et les correspondances viennent de la règle par défaut…
        self.assertEqual(copie["attribut"], "classe")
        self.assertEqual(copie["correspondances"], regle()["correspondances"])
        self.assertEqual(copie["representation"]["ordre"], ["fort", "moyen", "faible"])
        # … le retrait du couple n'a plus d'objet…
        self.assertEqual(bilan.template["regles_defaut_retirees"], [])
        self.assertIn("personnalisée", bilan.changements[0])
        # … et la règle par défaut elle-même n'a pas bougé.
        self.assertEqual(catalogue.regles_defaut, defauts)

    def test_retirer_puis_retablir_un_defaut_pour_ce_groupe(self):
        couple = {"source": "Inondation", "cible": "Aléa inondation"}
        retiree = gestes_regles(page_carte(), {"geste": "retirer_defaut", **couple})
        self.assertEqual(retiree.template["regles_defaut_retirees"], [couple])
        self.assertIn("toujours pour les autres groupes", retiree.changements[0])
        retablie = gestes_regles(retiree.template, {"geste": "retablir_defaut", **couple})
        self.assertEqual(retablie.template["regles_defaut_retirees"], [])

    def test_un_defaut_remplace_par_le_groupe_ne_se_retire_pas(self):
        bilan = gestes_regles(page_carte(regles=[regle()]),
                              {"geste": "retirer_defaut", "source": "Inondation", "cible": "Aléa inondation"})
        self.assertIn("sa propre règle", bilan.refus[0]["motif"])

    def test_retirer_la_regle_qui_remplacait_un_defaut_le_dit(self):
        bilan = gestes_regles(page_carte(regles=[regle()]),
                              {"geste": "retirer", "source": "Inondation", "cible": "Aléa inondation"})
        self.assertEqual(bilan.template["regles"], [])
        self.assertTrue(any("s'appliquera de nouveau" in a for a in bilan.avertissements))

    def test_retirer_un_defaut_comme_une_regle_du_groupe_est_refuse(self):
        bilan = gestes_regles(page_carte(), {"geste": "retirer", "source": "Inondation", "cible": "Aléa inondation"})
        self.assertIn("retirer_defaut", bilan.refus[0]["motif"])

    def test_correspondance_hors_possibilites_refusee(self):
        bilan = gestes_regles(page_carte(), {
            "geste": "poser", "source": "Inondation", "cible": "Aléa inondation", "attribut": "classe",
            "correspondances": [{"lue": "1", "ecrite": "très fort"}],
        })
        self.assertIn("n'est pas une possibilité", bilan.refus[0]["motif"])

    def test_le_type_impose_le_mode_de_representation(self):
        bilan = gestes_regles(page_carte(), {
            "geste": "poser", "source": "Inondation", "cible": "Aléa inondation", "attribut": "classe",
            "representation": {"mode": "numerique", "min": 0, "max": 3},
        })
        self.assertIn("se représente en « liste »", bilan.refus[0]["motif"])

    def test_une_representation_partielle_complete_la_precedente(self):
        bilan = gestes_regles(page_carte(regles=[regle_numerique()]), {
            "geste": "poser", "source": "Inondation", "cible": "Hauteur d'eau", "representation": {"inverse": True},
        })
        self.assertEqual(bilan.template["regles"][0]["representation"],
                         {"mode": "numerique", "min": 0, "max": 2.5, "inverse": True})
        self.assertIn("Règle modifiée", bilan.changements[0])

    def test_une_carte_qui_n_ecrit_rien(self):
        """Sans « cible », la règle affiche et colore seulement ; l'échelle suit
        l'attribut — ici numérique, donc graduée sur toute la carte."""
        bilan = gestes_regles(page_carte(), {"geste": "poser", "source": "Inondation",
                                             "attribut": "hauteur", "nom": "Hauteurs d'eau"})
        self.assertEqual(bilan.refus, [])
        [posee] = bilan.template["regles"]
        self.assertEqual((posee["nom"], posee["cible"], posee["type_cible"]), ("Hauteurs d'eau", "", ""))
        self.assertEqual(posee["representation"]["mode"], "numerique")
        self.assertIn("affichage seul", bilan.changements[0])
        # Elle se désigne ensuite par son nom, se renomme, se retire.
        renommee = gestes_regles(bilan.template, {"geste": "poser", "source": "Inondation",
                                                  "nom": "Hauteurs d'eau", "nouveau_nom": "Hauteurs"})
        self.assertEqual([r["nom"] for r in renommee.template["regles"]], ["Hauteurs"])
        retiree = gestes_regles(renommee.template, {"geste": "retirer", "source": "Inondation", "nom": "Hauteurs"})
        self.assertEqual(retiree.template["regles"], [])

    def test_un_nom_deja_pris_refuse(self):
        bilan = gestes_regles(page_carte(regles=[regle(nom="Aléa")]), {
            "geste": "poser", "source": "Inondation", "cible": "Hauteur d'eau", "attribut": "hauteur", "nom": "Aléa",
        })
        self.assertIn("déjà le nom", bilan.refus[0]["motif"])

    def test_un_geste_refuse_n_empeche_pas_les_autres(self):
        bilan = gestes_regles(
            page_carte(),
            {"geste": "poser", "source": "Nulle part", "cible": "Hauteur d'eau", "attribut": "hauteur"},
            {"geste": "retirer_defaut", "source": "Inondation", "cible": "Aléa inondation"},
        )
        self.assertEqual(len(bilan.changements), 1)
        self.assertEqual(bilan.refus[0]["geste"], 0)

    def test_valeurs_rapprochees_comme_a_l_import(self):
        possibilites = ["faible", "moyen", "fort"]
        self.assertEqual(operations_carto.meilleure_possibilite("Moyen ", possibilites), "moyen")
        self.assertEqual(operations_carto.meilleure_possibilite("Risque fort", possibilites), "fort")
        self.assertEqual(operations_carto.meilleure_possibilite("zzz", possibilites), "")
        # Les symboles distinguent : « < 12cm » et « > 12cm » ne se confondent pas.
        self.assertEqual(operations_carto.correspondance_exacte("> 12cm", ["< 12cm", ">12cm"]), ">12cm")

    def test_analyse_d_un_attribut_vers_une_liste(self):
        analyse = operations_carto.analyse_attribut(
            catalogue_carto().fonds["Inondation"]["attributs"]["classe"], TYPE_ALEA, regle())
        par_valeur = {v["lue"]: v for v in analyse["valeurs"]}
        self.assertEqual(par_valeur["2"]["ecrite"], "moyen")
        self.assertIn("ignorée", par_valeur["0"]["ignoree"])
        self.assertEqual(analyse["possibilites"], ["faible", "moyen", "fort"])

    def test_vue_des_regles_avec_l_etat_des_defauts(self):
        vue = operations_carto.vue_regles(
            page_carte(regles=[regle(type_cible="float")]), catalogue_carto())
        self.assertEqual(vue["regles_par_defaut"][0]["etat"], "remplacee")
        self.assertTrue(any("type" in m for m in vue["regles_du_groupe"][0]["manques"]))


class GestesDonneesTest(SimpleTestCase):
    """`modifier_donnees_affichees` : ce que l'assistant peut faire de la liste affichée."""

    def test_un_indicateur_affiche_suit_sa_methode(self):
        bilan = gestes_donnees(page_carte(), {"geste": "afficher", "nom": "Cotation Risque RGA futur"})
        [donnee] = bilan.template["donnees_batiments"]["donnees"]
        self.assertEqual(donnee, {"nom": "Cotation Risque RGA futur", "nature": "indicateur",
                                  "type": "float", "categorie": "Retrait-gonflement"})

    def test_une_entree_affichee_porte_sa_representation(self):
        bilan = gestes_donnees(page_carte(), {"geste": "afficher", "nom": "Zone de risque RGA"})
        donnee = bilan.template["donnees_batiments"]["donnees"][0]
        self.assertEqual(donnee["representation"]["ordre"], TYPE_ZONE.split("/"))
        self.assertEqual(donnee["categorie"], "RGA")

    def test_un_texte_ne_se_colore_pas(self):
        bilan = gestes_donnees(page_carte(), {"geste": "afficher", "nom": "Commentaire"})
        self.assertIn("un texte", bilan.refus[0]["motif"])

    def test_nom_inconnu_refuse(self):
        bilan = gestes_donnees(page_carte(), {"geste": "afficher", "nom": "Cotation Risque RGA passé"})
        self.assertIn("aucune méthode", bilan.refus[0]["motif"])

    def test_des_seuils_partent_de_ceux_de_la_methode(self):
        bilan = gestes_donnees(page_carte(), {"geste": "afficher", "nom": "Cotation Risque RGA futur",
                                              "representation": {"sens": "direct"}})
        representation = bilan.template["donnees_batiments"]["donnees"][0]["representation"]
        self.assertEqual(representation, {"mode": "seuils", "seuils": [1.0, 2.0, 3.0], "sens": "direct"})

    def test_revenir_aux_seuils_de_la_methode(self):
        surchargee = donnee_affichee(nom="Cotation Risque RGA futur",
                                     representation={"mode": "seuils", "seuils": [0, 1, 2], "sens": "direct"})
        bilan = gestes_donnees(page_carte(donnees_batiments={"donnees": [surchargee]}),
                               {"geste": "afficher", "nom": "Cotation Risque RGA futur",
                                "representation": {"mode": "methode"}})
        self.assertNotIn("representation", bilan.template["donnees_batiments"]["donnees"][0])

    def test_une_entree_n_a_pas_de_seuils_de_methode(self):
        bilan = gestes_donnees(page_carte(), {"geste": "afficher", "nom": "Zone de risque RGA",
                                              "representation": {"mode": "methode"}})
        self.assertIn("pas de seuils de méthode", bilan.refus[0]["motif"])

    def test_seuils_decroissants_refuses(self):
        bilan = gestes_donnees(page_carte(), {"geste": "afficher", "nom": "Cotation Risque RGA futur",
                                              "representation": {"seuils": [3, 2, 1]}})
        self.assertIn("pas croissants", bilan.refus[0]["motif"])

    def test_personnaliser_un_defaut_sans_le_toucher(self):
        catalogue = catalogue_carto()
        defauts = json.loads(json.dumps(catalogue.donnees_defaut))
        avant = page_carte(donnees_batiments={"defaut_retirees": ["Cotation Risque RGA actuel"]})
        bilan = gestes_donnees(avant, {"geste": "afficher", "nom": "Cotation Risque RGA actuel",
                                       "libelle": "RGA aujourd'hui"}, catalogue=catalogue)
        bloc = bilan.template["donnees_batiments"]
        self.assertEqual(bloc["donnees"][0]["libelle"], "RGA aujourd'hui")
        self.assertEqual(bloc["defaut_retirees"], [])
        self.assertIn("personnalisée", bilan.changements[0])
        self.assertEqual(catalogue.donnees_defaut, defauts)

    def test_retirer_puis_retablir_un_defaut(self):
        retiree = gestes_donnees(page_carte(), {"geste": "retirer_defaut", "nom": "Cotation Risque RGA actuel"})
        self.assertEqual(retiree.template["donnees_batiments"]["defaut_retirees"], ["Cotation Risque RGA actuel"])
        retablie = gestes_donnees(retiree.template, {"geste": "retablir_defaut", "nom": "Cotation Risque RGA actuel"})
        self.assertEqual(retablie.template["donnees_batiments"]["defaut_retirees"], [])

    def test_ordonner_garde_les_places(self):
        bloc = {"donnees": [donnee_affichee(nom=n) for n in ("A", "B", "C")]}
        bilan = gestes_donnees(page_carte(donnees_batiments=bloc), {"geste": "ordonner", "noms": ["C", "A"]})
        self.assertEqual([d["nom"] for d in bilan.template["donnees_batiments"]["donnees"]], ["C", "B", "A"])

    def test_renommer_et_supprimer_une_categorie(self):
        bloc = {"categories": [{"nom": "RGA"}], "donnees": [donnee_affichee(nom="A", categorie="RGA")]}
        renommee = gestes_donnees(page_carte(donnees_batiments=bloc),
                                  {"geste": "renommer_categorie", "ancien": "RGA", "nouveau": "Argiles"})
        nouveau_bloc = renommee.template["donnees_batiments"]
        self.assertEqual(nouveau_bloc["categories"], [{"nom": "Argiles"}])
        self.assertEqual(nouveau_bloc["donnees"][0]["categorie"], "Argiles")
        supprimee = gestes_donnees(renommee.template, {"geste": "supprimer_categorie", "nom": "Argiles"})
        self.assertNotIn("categorie", supprimee.template["donnees_batiments"]["donnees"][0])
        self.assertEqual(supprimee.template["donnees_batiments"]["categories"], [])

    def test_vue_des_donnees_avec_les_defauts(self):
        vue = operations_carto.vue_donnees(page_carte(), catalogue_carto())
        [categorie] = vue["par_categorie"]
        self.assertEqual(categorie["donnees"][0]["origine"], "defaut")
        self.assertEqual(vue["valeurs_par_defaut"][0]["etat"], "appliquee")
        # En vue toutes méthodes, seul l'indicateur final est proposé : « actuel » ne l'est pas.
        self.assertEqual(vue["proposees_par_methode"]["toutes méthodes"], 0)
        self.assertEqual(vue["proposees_par_methode"]["RGA"], 1)


# ── Masquage des champs par origine ──────────────────────────────────────────


class MasquageDecisionTest(SimpleTestCase):
    """Ce que le formulaire fait d'un champ, selon l'origine de sa valeur.

    La décision croise trois choses — la valeur, sa provenance, le réglage du
    groupe — et c'est `value_getrow` qui la rend au formulaire. Elle est
    testée ici parce qu'elle est pure ; l'endpoint, lui, lit la base.
    """

    CACHE_LES_DOCUMENTS = {"origines": {prov.ORIGINE_DOCUMENT: masquage.CACHE}}

    def test_un_champ_vide_est_toujours_visible(self):
        """La règle qui ne se règle pas : c'est le champ qu'un agent doit
        remplir. Le masquer viderait le formulaire de sa raison d'être."""
        for valeur in (None, "", "   "):
            with self.subTest(valeur=valeur):
                etat = masquage.etat(
                    self.CACHE_LES_DOCUMENTS, valeur,
                    {"origine": prov.ORIGINE_DOCUMENT})
                self.assertEqual(etat, masquage.VISIBLE)

    def test_un_champ_occupe_suit_le_reglage_de_son_origine(self):
        etat = masquage.etat(self.CACHE_LES_DOCUMENTS, "1240",
                             {"origine": prov.ORIGINE_DOCUMENT})
        self.assertEqual(etat, masquage.CACHE)

    def test_une_origine_non_reglee_reste_visible(self):
        """Un réglage ne nomme que ce qu'il veut masquer : tout le reste garde
        la conduite d'avant."""
        etat = masquage.etat(self.CACHE_LES_DOCUMENTS, "Ivry",
                             {"origine": prov.ORIGINE_MANUELLE})
        self.assertEqual(etat, masquage.VISIBLE)

    def test_une_valeur_sans_provenance_suit_lentree_inconnue(self):
        """Elles sont légion sur un parc ancien, et elles ont leur propre
        réglage — les confondre avec une saisie humaine ferait disparaître
        l'essentiel d'un parc, ou le laisserait tout entier visible."""
        reglage = {"origines": {masquage.ORIGINE_INCONNUE: masquage.LECTURE_SEULE}}
        self.assertEqual(masquage.etat(reglage, "1240", None),
                         masquage.LECTURE_SEULE)
        self.assertEqual(masquage.etat(reglage, "1240", {"origine": None}),
                         masquage.LECTURE_SEULE)

    def test_une_origine_inconnue_du_reglage_reste_visible(self):
        """Une origine écrite par une version plus récente du serveur : on ne
        la cache pas faute de savoir quoi en penser."""
        etat = masquage.etat(masquage.defaut(), "x", {"origine": "teleportation"})
        self.assertEqual(etat, masquage.VISIBLE)

    def test_sans_reglage_tout_est_visible_et_modifiable(self):
        """Un groupe qui n'a rien réglé ne doit rien voir changer."""
        for brut in (None, "", "pas du json", "42", {}, {"origines": "oui"}):
            with self.subTest(reglage=brut):
                self.assertEqual(
                    masquage.etat(brut, "1240", {"origine": prov.ORIGINE_DOCUMENT}),
                    masquage.VISIBLE)

    def test_un_reglage_stringifie_se_relit(self):
        """C'est la forme stockée en base, comme pour les trois templates."""
        etat = masquage.etat(
            json.dumps(self.CACHE_LES_DOCUMENTS), "1240",
            {"origine": prov.ORIGINE_DOCUMENT})
        self.assertEqual(etat, masquage.CACHE)


class MasquageGardienTest(SimpleTestCase):
    def test_le_defaut_passe_sans_erreur_ni_avertissement(self):
        """Même exigence que pour les templates livrés : un gardien qui
        avertirait sur son propre défaut apprendrait à être ignoré."""
        erreurs, avertissements = masquage.verifier(masquage.defaut())
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_un_etat_inexistant_est_une_erreur(self):
        erreurs, _ = masquage.verifier(
            {"origines": {prov.ORIGINE_DOCUMENT: "grisé"}})
        self.assertTrue(any("n'est pas un état" in e for e in erreurs))

    def test_une_origine_inventee_est_une_erreur(self):
        """Sinon un réglage sur « documnet » s'enregistre et ne fait rien, sans
        que personne ne sache pourquoi."""
        erreurs, _ = masquage.verifier({"origines": {"documnet": masquage.CACHE}})
        self.assertTrue(any("origine inconnue" in e for e in erreurs))

    def test_cacher_la_saisie_humaine_est_un_avertissement_pas_une_erreur(self):
        """C'est une intention douteuse, pas une forme invalide : un agent ne
        pourrait plus corriger sa propre saisie. À dire, sans interdire."""
        erreurs, avertissements = masquage.verifier(
            {"origines": {prov.ORIGINE_MANUELLE: masquage.CACHE}})
        self.assertEqual(erreurs, [])
        self.assertTrue(any("saisi lui-même" in a for a in avertissements))

    def test_cacher_les_origines_inconnues_est_signale(self):
        erreurs, avertissements = masquage.verifier(
            {"origines": {masquage.ORIGINE_INCONNUE: masquage.CACHE}})
        self.assertEqual(erreurs, [])
        self.assertTrue(any("parc ancien" in a for a in avertissements))

    def test_tout_cacher_est_signale(self):
        erreurs, avertissements = masquage.verifier(
            {"origines": {origine: masquage.CACHE for origine in masquage.ORIGINES}})
        self.assertEqual(erreurs, [])
        self.assertTrue(any("que les champs vides" in a for a in avertissements))

    def test_null_reinitialise_sans_rien_dire(self):
        self.assertEqual(masquage.verifier(None), ([], []))

    def test_un_reglage_qui_nest_pas_un_objet_est_refuse(self):
        erreurs, _ = masquage.verifier("visible")
        self.assertTrue(erreurs)


# ── Éléments de module : le template comme autorisation ──────────────────────
#
# Ces éléments n'affichent pas des colonnes du parc mais les résultats des deux
# modules métier. Le Bilan thermique étant réservé à l'ADMIN en lecture, c'est
# la DÉCLARATION dans le template qui ouvre l'accès (voir `capacites.py`). Les
# tests de cette section portent donc autant sur l'autorisation que sur la
# forme : un bloc qui s'ouvrirait sans être déclaré serait une fuite, pas un
# défaut d'affichage.


def element_module(type_element, **options):
    """Un élément de module minimal, avec ses seuls réglages obligatoires."""
    requis = {
        "pr_releves": {"agregation": "mensuel"},
        "pr_qualite": {},
        "pr_gains": {"affichage": "tableau"},
        "pr_degres_heures": {"mode": "chauffage"},
        "bt_besoins": {"indicateurs": "auto"},
        "bt_flux": {"saison": "hiver"},
        "bt_meteo": {"affichage": "tuiles"},
        "bt_enveloppe": {"vue": "enveloppe"},
        "bt_sol": {},
        "pr_dqc_recap": {"population": "filtre_final"},
        "pr_gains_dist": {"population": "filtre_final", "grandeurs": ["gain_kwh"],
                          "affichage": "tableau"},
        "pr_dh_dist": {"population": "filtre_final", "mode": "chauffage",
                       "statistiques": ["moy"], "affichage": "tableau"},
        "bt_meteo_dist": {"population": "parc", "grandeurs": ["t_mean_c"],
                          "affichage": "tableau"},
    }[type_element]
    element = {
        "id": type_element.replace("_", "-"),
        "type": type_element,
        "position": {"col": 1, "col_span": 6, "order": 1},
        **requis,
    }
    element.update(options)
    return element


def tableau_avec(element):
    """Un template de tableau de bord minimal portant le seul élément fourni."""
    return {
        "version": "1.0",
        "dashboard": {"max_width_px": 1200, "grid_cols": 12, "gap_px": 20},
        "elements": [element],
    }


class CapacitesTest(SimpleTestCase):
    def test_les_deux_fichiers_sont_d_accord(self):
        """**Le test qui compte le plus de cette section.**

        Un type déclaré dans `capacites` sans exister dans `schemas` — ou
        l'inverse — produirait un élément que le gardien accepte et que
        l'autorisation ignore : il s'afficherait vide, pour toujours, sans
        qu'aucun message ne dise pourquoi.
        """
        from . import capacites

        self.assertEqual(capacites.coherence(), [])

    def test_chaque_element_de_module_a_son_bloc(self):
        """L'inverse du précédent, pris depuis les schémas : un type `pr_` ou
        `bt_` ajouté sans bloc n'ouvrirait aucune lecture."""
        from . import capacites
        from .schemas import ELEMENTS_CARTE, ELEMENTS_TABLEAU

        for nom in ELEMENTS_CARTE:
            if nom.startswith(("pr_", "bt_")):
                self.assertIn(nom, capacites.BLOCS_CARTE, nom)
        for nom in ELEMENTS_TABLEAU:
            if nom.startswith(("pr_", "bt_")):
                self.assertIn(nom, capacites.BLOCS_TABLEAU, nom)

    def test_un_template_sans_element_de_module_nouvre_rien(self):
        """Le défaut livré ne doit ouvrir aucun résultat de module : sans cela,
        tout parc existant verrait son bilan thermique s'ouvrir à la mise à
        jour, sans que personne l'ait demandé."""
        from . import capacites

        self.assertEqual(capacites.capacites_de_la_carte(CARTE_PAR_DEFAUT), {})
        self.assertEqual(capacites.capacites_du_tableau(TABLEAU_PAR_DEFAUT), {})

    def test_poser_un_element_ouvre_son_bloc_et_lui_seul(self):
        from . import capacites

        ouvertes = capacites.capacites_de_la_carte(
            carte_avec(element_module("bt_flux"))
        )
        self.assertEqual(set(ouvertes), {capacites.BLOC_BT_FLUX})

    def test_le_volume_des_releves_est_fusionne_au_plus_large(self):
        """Deux éléments, un seul en brut : le brut part pour les deux. C'est
        la propriété que le gardien avertit, et elle doit être vraie."""
        from . import capacites

        modele = carte_avec(element_module("pr_releves"))
        modele["elements"].append(
            element_module("pr_releves", agregation="brut", max_lignes=500)
        )
        modele["elements"][1]["id"] = "releves-bruts"
        ouvertes = capacites.capacites_de_la_carte(modele)
        self.assertTrue(ouvertes[capacites.BLOC_PR_RELEVES]["brut"])

    def test_la_scene_denvironnement_est_une_capacite_pas_une_presentation(self):
        """`vue` change la QUANTITÉ de données qui sort, pas le dessin : la
        scène porte végétation, terrain et voisins. Elle rejoint donc `brut`
        dans les capacités — sinon le client choisirait son volume."""
        from . import capacites

        enveloppe = capacites.BLOC_BT_ENVELOPPE
        for vue, attendu in (("enveloppe", False), ("environnement", True),
                             ("les_deux", True)):
            modele = carte_avec(element_module("bt_enveloppe", vue=vue))
            options = capacites.capacites_de_la_carte(modele)[enveloppe]
            self.assertIs(options["environnement"], attendu, vue)

    def test_la_scene_est_fusionnee_au_plus_large(self):
        """Deux éléments, un seul demandant l'environnement : la scène part.
        Fusionner au plus strict laisserait un élément sans ses données."""
        from . import capacites

        modele = carte_avec(element_module("bt_enveloppe", vue="enveloppe"))
        second = element_module("bt_enveloppe", vue="environnement")
        second["id"] = "bt-enveloppe-2"
        modele["elements"].append(second)
        options = capacites.capacites_de_la_carte(modele)[capacites.BLOC_BT_ENVELOPPE]
        self.assertTrue(options["environnement"])

    def test_le_mensuel_seul_ne_demande_pas_le_brut(self):
        from . import capacites

        ouvertes = capacites.capacites_de_la_carte(
            carte_avec(element_module("pr_releves"))
        )
        self.assertFalse(ouvertes[capacites.BLOC_PR_RELEVES]["brut"])

    def test_un_template_illisible_nouvre_rien(self):
        """Ce module restreint un accès : un template cassé doit faire PERDRE
        des blocs, jamais en ouvrir. D'où l'absence d'exception, et ce test."""
        from . import capacites

        for valeur in (None, 42, "texte", [], {}, {"elements": "pr_flux"},
                       {"elements": [None, 7, "pr_flux"]}):
            self.assertEqual(capacites.capacites_de_la_carte(valeur), {}, repr(valeur))

    def test_le_refus_nomme_le_module_et_le_geste_qui_ouvrirait(self):
        """Son lecteur ne manque pas d'un droit : il regarde un affichage que
        personne n'a demandé. Le message doit le dire."""
        from . import capacites

        message = capacites.refus(capacites.BLOC_BT_FLUX)
        self.assertIn("bilan_thermique", message)
        self.assertIn("administrateur", message)


class ElementsDeModuleCarteTest(SimpleTestCase):
    def test_les_neuf_types_sont_acceptes(self):
        from . import capacites

        for nom in sorted(capacites.BLOCS_CARTE):
            erreurs, _ = verifier_carte(carte_avec(element_module(nom)))
            self.assertEqual(erreurs, [], f"{nom} : {erreurs}")

    def test_un_reglage_complet_ne_fait_pas_avertir(self):
        """Un gardien qui avertit sur une configuration saine apprend à être
        ignoré — même exigence que pour les templates livrés."""
        sains = [
            element_module("pr_releves", agregation="brut", max_lignes=500,
                           meter_types=["electricite", "gaz"], mois=24),
            element_module("pr_qualite", annees=3, montrer_messages=True),
            element_module("pr_gains", affichage="les_deux", par_compteur=True,
                           montrer_climat=True, montrer_qualite_modele=True),
            element_module("pr_degres_heures", mode="les_deux", affichage="tuiles",
                           montrer_sondes_ecartees=True),
            element_module("bt_besoins", indicateurs=["heating_kwh", "heating_kwh_m2"],
                           affichage="tuiles", montrer_bilan=True,
                           montrer_peremption=True),
            element_module("bt_flux", saison="bascule", montrer_legende=True),
            element_module("bt_meteo", affichage="les_deux", courbes=["t_min", "t_max"]),
            element_module("bt_enveloppe", vue="les_deux", colorer_parois=True),
            element_module("bt_sol", montrer_convergence=True),
        ]
        for element in sains:
            erreurs, avertissements = verifier_carte(carte_avec(element))
            self.assertEqual(erreurs, [], f"{element['type']} : {erreurs}")
            self.assertEqual(
                avertissements, [], f"{element['type']} : {avertissements}"
            )

    def test_cle_non_prevue_refusee(self):
        """Une clé mal orthographiée serait invisible : le renderer appliquerait
        son défaut en silence."""
        element = element_module("bt_flux", saion="hiver")
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("saion" in e for e in erreurs))

    def test_grandeur_inventee_refusee(self):
        """Les énumérations des éléments de module sont fermées dans le schéma,
        et non seulement conseillées : un indicateur inventé ne lirait rien."""
        element = element_module("bt_besoins", indicateurs=["chauffage_kwh"])
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(erreurs)

    def test_liste_de_grandeurs_vide_refusee(self):
        """Une liste vide ne veut pas dire « toutes » : elle produirait un
        élément vide, et c'est la faute qu'on veut voir refusée."""
        element = element_module("bt_besoins", indicateurs=[])
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(erreurs)

    def test_type_de_compteur_mal_forme_refuse(self):
        """Il ne correspondrait à aucun compteur, et l'élément resterait vide —
        ce qui se lit comme « ce bâtiment n'a pas de compteur »."""
        element = element_module("pr_releves", meter_types=["Électricité"])
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertTrue(any("type de compteur" in e for e in erreurs))

    def test_type_de_compteur_personnalise_accepte(self):
        """L'import accepte les types personnalisés : le template aussi."""
        element = element_module("pr_releves", meter_types=["bois_dechiquete"])
        erreurs, _ = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])

    def test_liste_de_compteurs_vide_avertie(self):
        element = element_module("pr_releves", meter_types=[])
        erreurs, avertissements = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("retirez la clé" in a for a in avertissements))

    def test_brut_sans_plafond_averti(self):
        element = element_module("pr_releves", agregation="brut")
        erreurs, avertissements = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("max_lignes" in a for a in avertissements))

    def test_deux_elements_de_releves_dont_un_brut_averti(self):
        """L'avertissement qui ne se voit qu'en regardant tout le template :
        celui qui a réglé « mensuel » croit avoir borné le volume."""
        modele = carte_avec(element_module("pr_releves"))
        modele["elements"].append(
            element_module("pr_releves", agregation="brut", max_lignes=500)
        )
        modele["elements"][1]["id"] = "releves-bruts"
        erreurs, avertissements = verifier_carte(modele)
        self.assertEqual(erreurs, [])
        self.assertTrue(any("plus large" in a for a in avertissements))

    def test_deux_elements_de_meme_agregation_ne_font_pas_avertir(self):
        modele = carte_avec(element_module("pr_releves"))
        modele["elements"].append(element_module("pr_releves", mois=6))
        modele["elements"][1]["id"] = "releves-court"
        erreurs, avertissements = verifier_carte(modele)
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_qualite_du_modele_sans_detail_par_compteur_avertie(self):
        """Les indicateurs IPMVP décrivent le modèle d'UN compteur : une somme
        de compteurs n'en a pas, et le renderer n'aurait que le choix de les
        taire ou d'en inventer une moyenne."""
        element = element_module("pr_gains", affichage="tableau",
                                 montrer_qualite_modele=True)
        erreurs, avertissements = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("IPMVP" in a for a in avertissements))

    def test_peremption_desactivee_avertie(self):
        element = element_module("bt_besoins", indicateurs="auto",
                                 montrer_peremption=False)
        erreurs, avertissements = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("périmé" in a for a in avertissements))

    def test_indicateurs_tous_surfaciques_avertis(self):
        """Ils valent « non calculé » sans surface de référence : l'élément
        serait alors entièrement vide."""
        element = element_module("bt_besoins",
                                 indicateurs=["heating_kwh_m2", "cooling_kwh_m2"])
        erreurs, avertissements = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("surfaciques" in a for a in avertissements))

    def test_courbes_sur_affichage_en_tuiles_averti(self):
        element = element_module("bt_meteo", affichage="tuiles",
                                 courbes=["t_mean"])
        erreurs, avertissements = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("courbes" in a for a in avertissements))

    def test_colorer_parois_sur_la_vue_environnement_averti(self):
        element = element_module("bt_enveloppe", vue="environnement",
                                 colorer_parois=True)
        erreurs, avertissements = verifier_carte(carte_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("colorer_parois" in a for a in avertissements))

    def test_un_element_de_module_na_ni_field_ni_parameters(self):
        """**Le piège à ne pas réintroduire.** `fermer_les_champs` réécrit toute
        propriété nommée `field` ou `parameters` en énumération de colonnes du
        parc. Un réglage de module qui porterait l'un de ces deux noms
        deviendrait inconstructible par l'assistant à la première génération.
        """
        from .schemas import ELEMENTS_CARTE, ELEMENTS_TABLEAU

        for elements in (ELEMENTS_CARTE, ELEMENTS_TABLEAU):
            for nom, schema in elements.items():
                if not nom.startswith(("pr_", "bt_")):
                    continue
                self.assertNotIn("field", schema["properties"], nom)
                self.assertNotIn("parameters", schema["properties"], nom)


class ElementsDeModuleTableauTest(SimpleTestCase):
    def test_les_quatre_types_sont_acceptes(self):
        from . import capacites

        for nom in sorted(capacites.BLOCS_TABLEAU):
            erreurs, _ = verifier_tableau(tableau_avec(element_module(nom)))
            self.assertEqual(erreurs, [], f"{nom} : {erreurs}")

    def test_un_reglage_complet_ne_fait_pas_avertir(self):
        sains = [
            element_module("pr_dqc_recap", montrer_fiabilite=True,
                           montrer_par_type=True),
            element_module("pr_gains_dist", exclure_dqc_invalide=True,
                           grandeurs=["gain_kwh", "gain_pct"], affichage="boites"),
            element_module("pr_dh_dist", exclure_dqc_invalide=True,
                           mode="les_deux", statistiques=["min", "moy", "max"],
                           affichage="histogramme", bins=12),
            element_module("bt_meteo_dist", population="filtre_final",
                           grandeurs=["t_mean_c", "ghi_kwh_m2"],
                           affichage="histogramme", bins=10),
        ]
        for element in sains:
            erreurs, avertissements = verifier_tableau(tableau_avec(element))
            self.assertEqual(erreurs, [], f"{element['type']} : {erreurs}")
            self.assertEqual(
                avertissements, [], f"{element['type']} : {avertissements}"
            )

    def test_population_hors_filtre_final_refusee_en_performance_reelle(self):
        """Un parc porte des relevés sur une poignée de bâtiments : une
        distribution « sur le parc » décrirait surtout ceux qui n'ont pas de
        compteur, et sa moyenne serait un artefact du filtre."""
        for nom in ("pr_dqc_recap", "pr_gains_dist", "pr_dh_dist"):
            element = element_module(nom, population="parc")
            erreurs, _ = verifier_tableau(tableau_avec(element))
            self.assertTrue(erreurs, nom)

    def test_la_meteo_accepte_les_trois_populations(self):
        """La météo existe pour tout bâtiment étudié : une distribution de parc
        y a du sens, contrairement aux relevés de capteurs."""
        for population in ("parc", "filtre_principal", "filtre_final"):
            element = element_module("bt_meteo_dist", population=population)
            erreurs, _ = verifier_tableau(tableau_avec(element))
            self.assertEqual(erreurs, [], population)

    def test_recoupement_par_le_controle_qualite_non_demande_averti(self):
        """Sans lui, la distribution mêle des gains calculés sur des relevés
        que le contrôle qualité a jugés inexploitables."""
        for nom in ("pr_gains_dist", "pr_dh_dist"):
            erreurs, avertissements = verifier_tableau(
                tableau_avec(element_module(nom))
            )
            self.assertEqual(erreurs, [], nom)
            self.assertTrue(
                any("exclure_dqc_invalide" in a for a in avertissements), nom
            )

    def test_fiabilite_non_demandee_avertie(self):
        erreurs, avertissements = verifier_tableau(
            tableau_avec(element_module("pr_dqc_recap"))
        )
        self.assertEqual(erreurs, [])
        self.assertTrue(any("exploitable" in a for a in avertissements))

    def test_bins_sans_histogramme_averti(self):
        element = element_module("pr_gains_dist", exclure_dqc_invalide=True,
                                 affichage="tableau", bins=10)
        erreurs, avertissements = verifier_tableau(tableau_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("bins" in a for a in avertissements))


class CategoriesSurGrandeurPhysiqueTest(SimpleTestCase):
    """Les cinq catégories reposent sur les seuils 1,5 / 2,5 / 3,5, écrits en
    dur dans le SQL des statistiques : elles ne décrivent qu'une note de 1 à 4.
    Depuis que les colonnes réservées du parc sont ouvertes au tableau de bord,
    les poser sur des kWh est la faute la plus facile — et la plus silencieuse,
    puisqu'elle range tout le parc dans une seule catégorie.
    """

    def _colonne_reservee(self, cle):
        from ..transversalite import catalogue as cat

        return cat.par_cle()[cle].colonne

    def _stat_summary(self, parametres, show_fields):
        return {
            "id": "recap",
            "type": "stat_summary",
            "position": {"col": 1, "col_span": 6, "order": 1},
            "parameters": parametres,
            "show_fields": show_fields,
            "datasets": {"no_filter": True, "principal_filter": False,
                         "secondary_filter": True},
        }

    def test_categories_sur_une_colonne_en_kwh_averties(self):
        colonne = self._colonne_reservee("heating_kwh")
        element = self._stat_summary([colonne], ["mean", "categories"])
        erreurs, avertissements = verifier_tableau(tableau_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("1,5" in a and colonne in a for a in avertissements))

    def test_sans_categories_aucun_avertissement(self):
        colonne = self._colonne_reservee("heating_kwh")
        element = self._stat_summary(
            [colonne], ["min", "q1", "median", "q3", "max", "valid_count"]
        )
        erreurs, avertissements = verifier_tableau(tableau_avec(element))
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_categories_sur_une_note_ne_font_pas_avertir(self):
        """Une note de 1 à 4 est précisément ce que ces seuils décrivent."""
        element = self._stat_summary(["Note globale"], ["mean", "categories"])
        erreurs, avertissements = verifier_tableau(tableau_avec(element))
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_camembert_sur_une_grandeur_physique_averti(self):
        """Le cas le plus franc des trois : un camembert ne sait dessiner QUE
        les cinq catégories, il n'y a donc aucun réglage à lire. Sur des kWh,
        il rendra une part unique à 100 %."""
        from .schemas import CATEGORIES_STATISTIQUES

        colonne = self._colonne_reservee("cooling_kwh")
        element = {
            "id": "camembert",
            "type": "pie_chart",
            "position": {"col": 1, "col_span": 6, "order": 1},
            "parameters": [colonne],
            "category_colors": {c: "#ccc" for c in CATEGORIES_STATISTIQUES},
            "datasets": {"no_filter": True, "principal_filter": False,
                         "secondary_filter": False},
        }
        erreurs, avertissements = verifier_tableau(tableau_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("1,5" in a and colonne in a for a in avertissements))

    def test_couleurs_de_categorie_sur_une_distribution_physique_averties(self):
        from .schemas import CATEGORIES_STATISTIQUES

        colonne = self._colonne_reservee("dh_26")
        element = {
            "id": "dist",
            "type": "dist_chart",
            "position": {"col": 1, "col_span": 6, "order": 1},
            "parameters": [colonne],
            "use_category_colors": True,
            "category_colors": {c: "#ccc" for c in CATEGORIES_STATISTIQUES},
        }
        erreurs, avertissements = verifier_tableau(tableau_avec(element))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("1,5" in a for a in avertissements))


class SchemaDeGenerationDesModulesTest(SimpleTestCase):
    """L'assistant doit pouvoir proposer ces éléments comme les autres."""

    def test_le_schema_de_generation_accepte_chaque_element_de_carte(self):
        from ..albert.json_guard import validate
        from . import capacites

        for nom in sorted(capacites.BLOCS_CARTE):
            modele = carte_avec(element_module(nom))
            self.assertEqual(validate(modele, schema_generation_carte()), [], nom)

    def test_le_schema_de_generation_accepte_chaque_element_de_tableau(self):
        from ..albert.json_guard import validate
        from . import capacites

        for nom in sorted(capacites.BLOCS_TABLEAU):
            modele = tableau_avec(element_module(nom))
            self.assertEqual(validate(modele, schema_generation_tableau()), [], nom)

    def test_la_fermeture_des_champs_ne_touche_pas_un_element_de_module(self):
        """Elle ne reconnaît que `field` et `parameters` ; aucun élément de
        module n'en porte, donc un élément valide le reste après fermeture."""
        from ..albert.json_guard import validate
        from . import capacites

        ferme = fermer_les_champs(schema_generation_carte(), ["$id_site", "Commune"])
        for nom in sorted(capacites.BLOCS_CARTE):
            modele = carte_avec(element_module(nom))
            self.assertEqual(validate(modele, ferme), [], nom)

    def test_l_agent_decrit_les_elements_de_module(self):
        """Sans cela, le modèle ne sait pas qu'ils existent : il répondrait que
        le flux par paroi ne peut pas s'afficher sur une fiche."""
        self.assertIn("pr_gains", agent._DESCRIPTIONS[agent.CARTE])
        self.assertIn("bt_flux", agent._DESCRIPTIONS[agent.CARTE])
        self.assertIn("pr_dqc_recap", agent._DESCRIPTIONS[agent.TABLEAU])
        self.assertIn("bt_meteo_dist", agent._DESCRIPTIONS[agent.TABLEAU])

    def test_la_consigne_de_l_agent_dit_que_poser_un_element_ouvre_un_acces(self):
        """C'est la seule règle du dispositif qu'un modèle ne peut pas deviner,
        et la seule dont l'oubli a une conséquence sur les données."""
        self.assertIn("ouvre un accès en lecture", agent.AGENT_SYSTEM)


# ── Le contenu des blocs : contrôle qualité, -1, distributions ───────────────


def _ligne_qualite(meter_id, year, check_name, is_valid):
    return {"meter_id": meter_id, "year": year, "check_name": check_name,
            "is_valid": is_valid, "value": 0, "message": ""}


class ControleQualiteLuTest(SimpleTestCase):
    """Trois états et non deux : passe, échoue, jamais testé.

    C'est la distinction qui décide si un bâtiment entre dans « ce qu'il reste
    de fiable ». La confondre avec « passe » gonflerait le fiable d'exactement
    les bâtiments dont on ne sait rien.
    """

    def setUp(self):
        from . import lecture_modules

        self.lm = lecture_modules
        self.verifications = lecture_modules.CHECKS_PAR_USAGE[lecture_modules.USAGE_GAINS]

    def test_tout_reglage_legal_trouve_des_donnees(self):
        """Un schéma peut proposer un réglage que personne ne sert, et rien ne
        s'en plaint : l'élément affiche un graphique vide, sans erreur.

        C'est arrivé — `pr_gains_dist` proposait quatre grandeurs et l'endpoint
        n'en calculait qu'une, `pr_dh_dist` trois statistiques pour un seul
        maximum. Ce test est le verrou qui empêche l'écart de revenir.
        """
        self.assertEqual(self.lm.coherence_avec_le_schema(), [])

    def test_une_statistique_inconnue_leve_plutot_que_de_rendre_zero(self):
        """Rendre 0 ferait entrer un bâtiment dans la distribution avec une
        valeur inventée ; lever nomme la faute de programmation."""
        with self.assertRaises(ValueError):
            self.lm.statistique_dh("mediane", [1.0, 2.0])

    def test_les_trois_statistiques_portent_sur_les_sondes_et_non_leur_somme(self):
        self.assertEqual(self.lm.statistique_dh("min", [10.0, 30.0, 50.0]), 10.0)
        self.assertEqual(self.lm.statistique_dh("max", [10.0, 30.0, 50.0]), 50.0)
        self.assertEqual(self.lm.statistique_dh("moy", [10.0, 30.0, 50.0]), 30.0)
        self.assertIsNone(self.lm.statistique_dh("max", []))

    def test_les_deux_fichiers_saccordent_sur_les_verifications_des_dh(self):
        """`CHECKS_PAR_USAGE` est le miroir de `rp_degree_hours._QUALITY_CHECKS`.

        Sans ce contrôle, un ajout de vérification d'un côté laisserait le
        récapitulatif du tableau de bord décrire un contrôle qui n'est plus
        celui qui s'applique aux degrés-heures.
        """
        try:
            from ..endpoints.real_performances.rp_degree_hours import _QUALITY_CHECKS  # noqa: F401
        except Exception as erreur:
            self.skipTest(f"module des degrés-heures non importable ici : {erreur}")
        self.assertEqual(self.lm.coherence_des_checks(), [])

    def test_un_compteur_sans_echec_connu_mais_teste_passe(self):
        lignes = [_ligne_qualite(7, 2023, "monthly_nonneg", True)]
        echecs = self.lm.echecs_par_compteur(lignes)
        testes = self.lm.compteurs_testes(lignes)
        self.assertIs(self.lm.passe_le_controle(7, {2023}, echecs, testes), True)

    def test_un_compteur_jamais_teste_sur_ces_annees_ne_passe_ni_nechoue(self):
        lignes = [_ligne_qualite(7, 2019, "monthly_nonneg", True)]
        echecs = self.lm.echecs_par_compteur(lignes)
        testes = self.lm.compteurs_testes(lignes)
        self.assertIsNone(self.lm.passe_le_controle(7, {2023}, echecs, testes))

    def test_un_seul_echec_sur_une_seule_annee_suffit(self):
        """Un modèle ajusté sur 2021 et appliqué à 2023 est faux si l'un des
        deux est mauvais — même règle que `_filter_by_quality`."""
        lignes = [_ligne_qualite(7, 2021, "monthly_nonneg", True),
                  _ligne_qualite(7, 2023, "monthly_nonneg", False)]
        echecs = self.lm.echecs_par_compteur(lignes)
        testes = self.lm.compteurs_testes(lignes)
        self.assertIs(self.lm.passe_le_controle(7, {2021, 2023}, echecs, testes), False)
        self.assertIs(self.lm.passe_le_controle(7, {2021}, echecs, testes), True)

    def test_une_verification_hors_usage_est_ignoree(self):
        """Un trou dans la période chaude ne dit rien d'un gain de chauffage."""
        lignes = [_ligne_qualite(7, 2023, "max_gap_hours_hot", False),
                  _ligne_qualite(7, 2023, "monthly_nonneg", True)]
        echecs = self.lm.echecs_par_compteur(lignes, self.verifications)
        testes = self.lm.compteurs_testes(lignes, self.verifications)
        self.assertIs(self.lm.passe_le_controle(7, {2023}, echecs, testes), True)

    def test_une_ligne_sans_compteur_ni_annee_est_ignoree_sans_lever(self):
        lignes = [{"check_name": "monthly_nonneg", "is_valid": False}, None, 42]
        self.assertEqual(self.lm.echecs_par_compteur(lignes), {})
        self.assertEqual(self.lm.compteurs_testes(lignes), {})


class ColonnesDeModuleOffertesALAssistantTest(SimpleTestCase):
    """L'assistant doit voir les colonnes que le schéma lui autorise.

    Ce test vit ici, et non avec les endpoints de groupe, parce que ce qu'il
    protège est une propriété d'**affichage** : `fermer_les_champs` ferme les
    énumérations du schéma de génération sur `noms_de_colonnes`, et
    `lister_champs` montre `champs_affichables`. Si les deux divergent,
    l'assistant répond que la donnée n'existe pas tout en ayant le droit de
    l'écrire — ou propose un nom que le schéma refuse.

    Le défaut qu'il ferme : les déclarations d'inputs viennent des classeurs de
    méthode, mais la projection transversale crée la colonne dès qu'une valeur
    existe, sans déclaration. Un groupe dont un bâtiment a un bilan thermique
    calculé porte « BT Besoin de chauffage (kWh) », remplie, sans que ce nom
    soit déclaré nulle part.
    """

    def _avec_colonnes(self, colonnes):
        """Patche `database` de `group_catalogue` pour un parc aux colonnes données."""
        from unittest.mock import MagicMock, patch

        table = MagicMock()
        table.check.return_value.exist.return_value = True
        table.get_columns.return_value = list(colonnes)
        return patch("pyabcd.api.v1.endpoints.groups.group_catalogue.database",
                     return_value=table)

    def _module(self):
        from ..endpoints.groups import group_catalogue

        return group_catalogue

    def test_une_colonne_reservee_presente_est_offerte_sous_son_nom_daffichage(self):
        """La comparaison porte sur la colonne, le résultat sur le NOM : c'est
        le nom qu'un template écrit, et que le renderer cherche."""
        from ..transversalite import catalogue as cat

        entree = cat.par_cle()["heating_kwh"]
        with self._avec_colonnes([entree.colonne, "commune"]):
            offertes = self._module().colonnes_reservees_du_parc({"tablename": "g1_"})
        self.assertIn(entree.nom, offertes)

    def test_une_colonne_reservee_absente_nest_pas_offerte(self):
        """Offrir une grandeur qu'aucun calcul n'a produite ferait poser des
        graphiques vides pour toujours."""
        from ..transversalite import catalogue as cat

        entree = cat.par_cle()["cooling_kwh"]
        with self._avec_colonnes(["commune", "surface"]):
            offertes = self._module().colonnes_reservees_du_parc({"tablename": "g1_"})
        self.assertNotIn(entree.nom, offertes)

    def test_un_groupe_sans_prefixe_ne_leve_pas(self):
        self.assertEqual(self._module().colonnes_reservees_du_parc({}), set())
        self.assertEqual(self._module().colonnes_reservees_du_parc(None), set())

    def test_une_table_absente_ne_leve_pas(self):
        from unittest.mock import MagicMock, patch

        table = MagicMock()
        table.check.return_value.exist.return_value = False
        with patch("pyabcd.api.v1.endpoints.groups.group_catalogue.database",
                   return_value=table):
            self.assertEqual(
                self._module().colonnes_reservees_du_parc({"tablename": "g1_"}), set())


class SondesEcarteesTest(SimpleTestCase):
    """Les sondes qu'un calcul de degrés-heures écarte, et pourquoi.

    Un total de degrés-heures sans ce compte se lit comme s'il portait sur
    toutes les sondes du bâtiment : c'est pourquoi le serveur l'envoie
    toujours, sans réglage de template.
    """

    def setUp(self):
        from . import lecture_modules

        self.lm = lecture_modules

    def test_une_sonde_exterieure_est_ecartee_des_deux_modes(self):
        """Les degrés-heures réglementaires décrivent le confort INTÉRIEUR."""
        compteurs = [{"id": 7, "is_exterior": True}]
        ecartees = self.lm.sondes_ecartees(compteurs, [])
        for mode in ("heating", "cooling"):
            self.assertEqual(len(ecartees[mode]), 1, mode)
            self.assertIn("extérieure", ecartees[mode][0]["motifs"][0])

    def test_un_echec_de_periode_chaude_necarte_que_le_refroidissement(self):
        """Un trou dans la période chaude ne dit rien du chauffage : écarter la
        sonde des deux perdrait un calcul valable."""
        compteurs = [{"id": 7, "is_exterior": False}]
        lignes = [_ligne_qualite(7, 2023, "max_gap_hours_hot", False)]
        ecartees = self.lm.sondes_ecartees(compteurs, lignes)
        self.assertEqual(ecartees["heating"], [])
        self.assertEqual(len(ecartees["cooling"]), 1)
        self.assertIn("2023", ecartees["cooling"][0]["motifs"][0])

    def test_une_sonde_saine_nest_pas_ecartee(self):
        compteurs = [{"id": 7, "is_exterior": False}]
        lignes = [_ligne_qualite(7, 2023, "max_gap_hours_hot", True)]
        ecartees = self.lm.sondes_ecartees(compteurs, lignes)
        self.assertEqual(ecartees["heating"], [])
        self.assertEqual(ecartees["cooling"], [])

    def test_les_deux_motifs_se_cumulent_sur_la_meme_sonde(self):
        """Une sonde peut être à la fois extérieure et invalide : les deux
        raisons sont rendues, parce que corriger l'une ne la réintègre pas."""
        compteurs = [{"id": 7, "is_exterior": True}]
        lignes = [_ligne_qualite(7, 2023, "max_gap_hours_cold", False)]
        motifs = self.lm.sondes_ecartees(compteurs, lignes)["heating"][0]["motifs"]
        self.assertEqual(len(motifs), 2)

    def test_le_motif_dexteriorite_sentend_avec_celui_du_module(self):
        """Abrégé pour une fiche, mais le même fond que
        `rp_degree_hours._MOTIF_EXTERIEURE` : deux explications différentes pour
        une même exclusion feraient douter de laquelle s'applique."""
        try:
            from ..endpoints.real_performances.rp_degree_hours import _MOTIF_EXTERIEURE
        except Exception as erreur:
            self.skipTest(f"module des degrés-heures non importable ici : {erreur}")
        # Comparaison sur les RADICAUX, en minuscules : le module écrit
        # « INTÉRIEUR » en capitales pour l'insister, la fiche « intérieure »
        # dans sa phrase. Exiger la même casse ferait échouer ce test sur une
        # différence de typographie, pas de sens.
        du_module = _MOTIF_EXTERIEURE.lower()
        de_la_fiche = self.lm.MOTIF_SONDE_EXTERIEURE.lower()
        for radical in ("extérieure", "intérieur",
                        "accumule plusieurs fois plus", "écraserait toute lecture"):
            self.assertIn(radical, du_module, radical)
            self.assertIn(radical, de_la_fiche, radical)


class RecapDqcTest(SimpleTestCase):
    """Le récapitulatif demandé : combien d'échecs à chaque étape, et ce qu'il
    reste de fiable."""

    def setUp(self):
        from . import lecture_modules

        self.lm = lecture_modules

    def test_chaque_verification_a_son_etape(self):
        recap = self.lm.recap_dqc([], {}, [])
        attendues = [v for liste in self.lm.CHECKS_PAR_USAGE.values() for v in liste]
        self.assertEqual([e["verification"] for e in recap["etapes"]], attendues)

    def test_un_compteur_hors_population_nest_pas_compte(self):
        """La population est celle du filtre final, et le récapitulatif ne
        décrit qu'elle : un compteur d'un bâtiment écarté ne doit pas entrer
        dans le compte des échecs."""
        lignes = [_ligne_qualite(7, 2023, "monthly_nonneg", False)]
        recap = self.lm.recap_dqc(lignes, {7: 99}, [1, 2])
        self.assertEqual(recap["population"]["compteurs"], 0)
        for etape in recap["etapes"]:
            self.assertEqual(etape["compteurs_en_echec"], 0)

    def test_compteurs_et_batiments_en_echec_ne_se_comptent_pas_pareil(self):
        """Un bâtiment à trois compteurs dont un échoue compte une fois en
        bâtiments et une fois sur trois en compteurs. Ne donner que le taux de
        compteurs laisserait croire qu'un parc est sain."""
        lignes = [_ligne_qualite(1, 2023, "monthly_nonneg", False),
                  _ligne_qualite(2, 2023, "monthly_nonneg", True),
                  _ligne_qualite(3, 2023, "monthly_nonneg", True)]
        recap = self.lm.recap_dqc(lignes, {1: 50, 2: 50, 3: 50}, [50])
        etape = next(e for e in recap["etapes"] if e["verification"] == "monthly_nonneg")
        self.assertEqual(etape["compteurs_testes"], 3)
        self.assertEqual(etape["compteurs_en_echec"], 1)
        self.assertEqual(etape["batiments_en_echec"], 1)

    def test_un_batiment_reste_fiable_si_un_seul_compteur_passe(self):
        """Un bâtiment porte souvent un compteur de gaz impeccable et un
        sous-compteur douteux ; le second n'interdit pas de lire le premier."""
        lignes = []
        for check in self.lm.CHECKS_PAR_USAGE[self.lm.USAGE_GAINS]:
            lignes.append(_ligne_qualite(1, 2023, check, False))
            lignes.append(_ligne_qualite(2, 2023, check, True))
        recap = self.lm.recap_dqc(lignes, {1: 50, 2: 50}, [50])
        fiable = recap["fiable"][self.lm.USAGE_GAINS]
        self.assertEqual(fiable["batiments_fiables"], 1)
        self.assertEqual(fiable["batiments_en_echec"], 0)

    def test_un_batiment_non_teste_nest_pas_compte_fiable(self):
        recap = self.lm.recap_dqc([], {1: 50}, [50])
        fiable = recap["fiable"][self.lm.USAGE_GAINS]
        self.assertEqual(fiable["batiments_fiables"], 0)
        self.assertEqual(fiable["batiments_non_testes"], 1)

    def test_la_population_distingue_les_batiments_sans_compteur(self):
        """Trois bâtiments dans le filtre, un seul instrumenté : le dire est la
        seule façon d'empêcher de lire « le parc » dans un chiffre qui décrit
        un bâtiment."""
        recap = self.lm.recap_dqc([], {1: 50}, [50, 51, 52])
        self.assertEqual(recap["population"]["batiments"], 3)
        self.assertEqual(recap["population"]["batiments_avec_compteur"], 1)


class MoinsUnDuControleQualiteTest(SimpleTestCase):
    """Le cœur de la question posée : un bâtiment qui échoue au contrôle
    qualité **sur les périodes de sa propre analyse** vaut -1, pas zéro."""

    def setUp(self):
        from . import lecture_modules

        self.lm = lecture_modules
        self.verifications = lecture_modules.CHECKS_PAR_USAGE[lecture_modules.USAGE_GAINS]

    def _contexte(self, lignes):
        return (self.lm.echecs_par_compteur(lignes, self.verifications),
                self.lm.compteurs_testes(lignes, self.verifications))

    def test_un_batiment_qui_passe_garde_sa_valeur(self):
        lignes = [_ligne_qualite(7, 2023, c, True) for c in self.verifications]
        echecs, testes = self._contexte(lignes)
        sortie = self.lm.valeurs_par_batiment({50: 1234.5}, {50: {(7, 2023)}}, echecs, testes)
        self.assertEqual(sortie, {50: 1234.5})

    def test_un_batiment_en_echec_vaut_moins_un_et_non_zero(self):
        """Zéro le ferait entrer dans la moyenne du parc et la tirerait vers le
        bas ; -1 est compté à part."""
        lignes = [_ligne_qualite(7, 2023, "monthly_nonneg", False)]
        echecs, testes = self._contexte(lignes)
        sortie = self.lm.valeurs_par_batiment({50: 1234.5}, {50: {(7, 2023)}}, echecs, testes)
        self.assertEqual(sortie, {50: self.lm.INCOMPLET})
        self.assertEqual(self.lm.INCOMPLET, -1)

    def test_lechec_est_evalue_sur_les_annees_de_cette_analyse(self):
        """Un échec en 2019 n'invalide pas une analyse de 2023 : c'est
        exactement ce que « sur les périodes de leur analyse » veut dire."""
        lignes = [_ligne_qualite(7, 2019, "monthly_nonneg", False),
                  _ligne_qualite(7, 2023, "monthly_nonneg", True)]
        echecs, testes = self._contexte(lignes)
        self.assertEqual(
            self.lm.valeurs_par_batiment({50: 10.0}, {50: {(7, 2023)}}, echecs, testes),
            {50: 10.0})
        self.assertEqual(
            self.lm.valeurs_par_batiment({50: 10.0}, {50: {(7, 2019)}}, echecs, testes),
            {50: self.lm.INCOMPLET})

    def test_un_batiment_sans_periode_connue_vaut_moins_un(self):
        """Sans couple compteur/année, on ne peut rien affirmer : affirmer
        fiable ce qu'on n'a pas regardé est la seule réponse interdite."""
        echecs, testes = self._contexte([])
        sortie = self.lm.valeurs_par_batiment({50: 10.0}, {}, echecs, testes)
        self.assertEqual(sortie, {50: self.lm.INCOMPLET})

    def test_un_seul_compteur_en_echec_rend_la_somme_illisible(self):
        """La valeur du bâtiment est la somme de ses compteurs, et une somme
        dont un terme est faux est fausse."""
        lignes = [_ligne_qualite(7, 2023, c, True) for c in self.verifications]
        lignes.append(_ligne_qualite(8, 2023, "monthly_nonneg", False))
        echecs, testes = self._contexte(lignes)
        sortie = self.lm.valeurs_par_batiment(
            {50: 10.0}, {50: {(7, 2023), (8, 2023)}}, echecs, testes)
        self.assertEqual(sortie, {50: self.lm.INCOMPLET})

    def test_sans_recoupement_les_valeurs_sortent_telles_quelles(self):
        lignes = [_ligne_qualite(7, 2023, "monthly_nonneg", False)]
        echecs, testes = self._contexte(lignes)
        sortie = self.lm.valeurs_par_batiment({50: 10.0}, {50: {(7, 2023)}}, echecs, testes,
                                              exclure_dqc_invalide=False)
        self.assertEqual(sortie, {50: 10.0})


class DistributionTest(SimpleTestCase):
    """Les -1 sont comptés à part et n'entrent ni dans les classes ni dans les
    quartiles : c'est la règle de `stats_get_data`, reprise pour que les deux
    chemins ne décrivent pas deux parcs différents."""

    def setUp(self):
        from . import lecture_modules

        self.lm = lecture_modules

    def test_les_incomplets_sont_comptes_a_part(self):
        dist = self.lm.distribution([10.0, 20.0, -1, -1, 30.0], bins=4)
        self.assertEqual(dist["count"], 5)
        self.assertEqual(dist["valid_count"], 3)
        self.assertEqual(dist["incomplets"], 2)
        self.assertEqual(sum(b["count"] for b in dist["bins"]), 3)
        self.assertEqual(dist["range"], {"min": 10.0, "max": 30.0})

    def test_la_valeur_maximale_tombe_dans_la_derniere_classe(self):
        """Sans cette précaution, le maximum sort de la dernière classe et
        disparaît du graphique sans message."""
        dist = self.lm.distribution([0.0, 50.0, 100.0], bins=10)
        self.assertEqual(sum(b["count"] for b in dist["bins"]), 3)
        self.assertEqual(dist["bins"][-1]["count"], 1)

    def test_une_population_vide_ne_leve_pas(self):
        dist = self.lm.distribution([])
        self.assertEqual(dist["bins"], [])
        self.assertIsNone(dist["median"])
        self.assertEqual(dist["valid_count"], 0)

    def test_une_population_dun_seul_batiment_reste_lisible(self):
        dist = self.lm.distribution([42.0], bins=5)
        self.assertEqual(dist["valid_count"], 1)
        self.assertEqual(sum(b["count"] for b in dist["bins"]), 1)
        self.assertEqual(dist["median"], 42.0)

    def test_les_quartiles_suivent_la_convention_de_postgresql(self):
        """`PERCENTILE_CONT` interpole ; deux définitions de quartile
        donneraient deux boîtes différentes sur les mêmes bâtiments, affichées
        côte à côte."""
        dist = self.lm.distribution([1.0, 2.0, 3.0, 4.0])
        self.assertEqual(dist["q1"], 1.75)
        self.assertEqual(dist["median"], 2.5)
        self.assertEqual(dist["q3"], 3.25)

    def test_les_valeurs_non_numeriques_sont_ignorees(self):
        dist = self.lm.distribution([1.0, None, "x", 3.0])
        self.assertEqual(dist["valid_count"], 2)


class BlocsBilanThermiqueTest(SimpleTestCase):
    """Ce qui sort d'un résultat de bilan thermique, et surtout ce qui n'en sort
    pas."""

    def setUp(self):
        from . import lecture_modules

        self.lm = lecture_modules
        self.payload = {
            "computed_at": "2026-11-01T10:00:00",
            "stale": True,
            "stale_reasons": ["L'enveloppe a changé depuis le calcul."],
            "warnings": [],
            "params": {"ground": {"t_mean_c": 12.4, "converged": True},
                       "n_triangles": 8421, "interior": {"t_min": 19}},
            "indicators": {
                "heating_kwh": 120000.0, "cooling_kwh": 4000.0,
                "heating_kwh_m2": 80.0, "cooling_kwh_m2": 2.7,
                "heating_kwh_b": 121000.0, "reference_area_m2": 1500.0,
                "reference_area_estimated": False,
                "t_air_max_a_c": 26.4, "t_air_max_b_c": 31.2,
                "degree_hours": {"26": {"total_ch": 410.5}, "28": {"total_ch": 88.0}},
                "balance_a": {"murs": -1.0},
                "solar_transmitted_by_facade_kwh": {"mur_sud": 900.0},
            },
            "balance": [{"poste": "murs"}],
            "flux": {"unit": "kWh/m²", "winter": {"values": [1.0]},
                     "summer": {"values": [2.0]}, "mesh": {"triangles": []},
                     "area_m2": [1.0], "adiabatic": [], "appendage": []},
        }

    def test_les_degres_heures_sont_aplatis_sous_les_noms_du_catalogue(self):
        """Stockés `degree_hours['26']['total_ch']`, nommés `dh_26` partout
        ailleurs : l'aplatissement a lieu une fois, ici."""
        bloc = self.lm.besoins(self.payload)
        self.assertEqual(bloc["indicateurs"]["dh_26"], 410.5)
        self.assertEqual(bloc["indicateurs"]["dh_28"], 88.0)
        self.assertNotIn("degree_hours", bloc["indicateurs"])

    def test_les_noms_aplatis_sont_ceux_que_le_schema_propose(self):
        """Si les deux divergeaient, un template pourrait demander un
        indicateur que l'endpoint ne rend jamais : la tuile resterait vide
        sans message."""
        from .schemas import INDICATEURS_BT

        bloc = self.lm.besoins(self.payload)
        for cle in INDICATEURS_BT:
            self.assertIn(cle, bloc["indicateurs"], cle)

    def test_le_reglage_du_solveur_ne_sort_pas(self):
        """Le bloc ouvre une grandeur, pas le dossier de calcul : ni maillage,
        ni consignes intérieures, ni nombre de nœuds."""
        bloc = self.lm.besoins(self.payload)
        self.assertNotIn("params", bloc)
        self.assertNotIn("n_triangles", json.dumps(bloc))

    def test_la_peremption_est_toujours_dite(self):
        """Un besoin périmé ne décrit plus le bâtiment ; le taire serait pire
        que de ne rien afficher."""
        bloc = self.lm.besoins(self.payload)
        self.assertTrue(bloc["perime"])
        self.assertEqual(len(bloc["motifs_peremption"]), 1)

    def test_le_flux_rend_les_deux_saisons_et_un_seul_maillage(self):
        bloc = self.lm.flux(self.payload)
        self.assertIsNotNone(bloc["winter"])
        self.assertIsNotNone(bloc["summer"])
        self.assertIsNotNone(bloc["mesh"])

    def test_le_flux_ne_rend_pas_le_reglage_du_solveur(self):
        bloc = self.lm.flux(self.payload)
        self.assertNotIn("params", bloc)

    def test_le_sol_est_la_seule_cle_de_params_qui_sorte(self):
        """Et elle sort parce que c'est LE résultat de la température du sol :
        il n'existe nulle part ailleurs."""
        bloc = self.lm.sol(self.payload)
        self.assertEqual(bloc["ground"]["t_mean_c"], 12.4)
        self.assertNotIn("n_triangles", json.dumps(bloc))

    def test_un_batiment_sans_resultat_ne_leve_pas(self):
        """Cas courant et non erreur : un parc a toujours des bâtiments sans
        étude. Le bloc vaut `None`, et le renderer affiche « pas de calcul »
        plutôt qu'un zéro qui se lirait comme un besoin nul."""
        for fonction in (self.lm.besoins, self.lm.flux, self.lm.sol):
            self.assertIsNone(fonction(None), fonction.__name__)

    def test_un_resultat_sans_flux_ni_sol_rend_un_bloc_vide_et_non_une_erreur(self):
        """Un résultat ancien peut n'avoir ni flux par triangle ni colonne de
        sol : les deux ont été ajoutés après coup."""
        self.assertIsNone(self.lm.flux({"indicators": {}}))
        self.assertIsNone(self.lm.sol({"indicators": {}}))


class MeteoDuBlocTest(SimpleTestCase):
    def setUp(self):
        from . import lecture_modules

        self.lm = lecture_modules
        self.info = {
            "source": "archive", "source_label": "Archive",
            "summary": {"t_mean_c": 12.1, "t_min_c": -4.0, "t_max_c": 36.2,
                        "ghi_kwh_m2": 1320.0, "days": 365},
            "daily": {"dates": ["2023-01-01"], "t_min": [-1.0], "t_mean": [2.0],
                      "t_max": [5.0]},
            "fetched_at": "2026-01-01T00:00:00", "warnings": [],
        }

    def test_la_serie_horaire_ne_sort_jamais(self):
        """8 760 points par bâtiment pour en tirer cinq nombres."""
        bloc = self.lm.meteo(dict(self.info, series=[{"t_ext": 1.0}] * 8760))
        self.assertNotIn("series", bloc)
        self.assertEqual(set(bloc["daily"]), {"dates", "t_min", "t_mean", "t_max"})

    def test_les_grandeurs_du_resume_sont_celles_du_schema(self):
        from .schemas import GRANDEURS_METEO_BT

        bloc = self.lm.meteo(self.info)
        for cle in GRANDEURS_METEO_BT:
            self.assertIn(cle, bloc["summary"], cle)

    def test_la_distribution_du_parc_dit_combien_de_batiments_ont_une_serie(self):
        """Sans ce compte, une distribution tirée de trois bâtiments sur six
        cents se lit comme une description du parc."""
        resumes = [{"bat_id": 1, "summary": self.info["summary"]},
                   {"bat_id": 2, "summary": None},
                   {"bat_id": 3, "summary": None}]
        bloc = self.lm.meteo_du_parc(resumes, bins=4)
        self.assertEqual(bloc["population"], {"batiments": 3, "batiments_avec_serie": 1})
        self.assertEqual(bloc["distributions"]["t_mean_c"]["valid_count"], 1)


class RelevesMensuelsTest(SimpleTestCase):
    def setUp(self):
        from . import lecture_modules

        self.lm = lecture_modules

    def test_les_relevés_sont_sommes_par_mois_et_par_compteur(self):
        lignes = [{"meter_id": 1, "dt": "2023-01-05 00:00:00", "value": 10.0},
                  {"meter_id": 1, "dt": "2023-01-20 00:00:00", "value": 5.0},
                  {"meter_id": 2, "dt": "2023-01-05 00:00:00", "value": 1.0}]
        self.assertEqual(self.lm.totaux_mensuels(lignes), [
            {"meter_id": 1, "year": 2023, "month": 1, "value": 15.0},
            {"meter_id": 2, "year": 2023, "month": 1, "value": 1.0},
        ])

    def test_un_horodatage_illisible_est_ignore_sans_lever(self):
        lignes = [{"meter_id": 1, "dt": "", "value": 10.0},
                  {"meter_id": 1, "dt": None, "value": 10.0},
                  {"meter_id": 1, "dt": "pas une date", "value": 10.0}]
        self.assertEqual(self.lm.totaux_mensuels(lignes), [])

    def test_la_borne_garde_les_derniers_mois_de_chaque_compteur(self):
        """Borner la queue de la liste entière donnerait les mois du dernier
        compteur et rien pour les autres, sans qu'un message le dise."""
        totaux = []
        for meter_id in (1, 2):
            for mois in range(1, 13):
                totaux.append({"meter_id": meter_id, "year": 2023, "month": mois,
                               "value": float(mois)})
        gardes = self.lm.derniers_mois(totaux, 3)
        self.assertEqual(len(gardes), 6)
        for meter_id in (1, 2):
            mois = [l["month"] for l in gardes if l["meter_id"] == meter_id]
            self.assertEqual(mois, [10, 11, 12])


class RepartitionDesColonnesDeStatistiquesTest(SimpleTestCase):
    """L'ouverture des statistiques aux colonnes réservées du parc — c'est elle
    qui livre « distribution des Besoins + DH + T max », sans élément dédié."""

    def setUp(self):
        try:
            from ..endpoints.statistics._colonnes import repartir
        except Exception as erreur:
            self.skipTest(f"module de répartition non importable ici : {erreur}")
        self.repartir = repartir

    def _colonne_bt(self):
        from ..transversalite import catalogue

        return catalogue.par_cle()["heating_kwh"].colonne

    def test_indicators_est_servi_dabord(self):
        """Un nom présent dans les deux tables est lu sur `indicators`, son
        emplacement historique : c'est le sens de marche qui ne change aucun
        tableau de bord existant."""
        ind, inp, ignores = self.repartir(["note"], {"note"}, {"note"})
        self.assertEqual((ind, inp, ignores), (["note"], [], []))

    def test_une_colonne_reservee_dinputs_est_acceptee(self):
        colonne = self._colonne_bt()
        ind, inp, ignores = self.repartir([colonne], set(), {colonne})
        self.assertEqual((ind, inp, ignores), ([], [colonne], []))

    def test_une_colonne_libre_dinputs_est_refusee(self):
        """`inputs` porte aussi des adresses et des commentaires : seule la
        liste close du catalogue s'ouvre."""
        ind, inp, ignores = self.repartir(["Commentaire du gestionnaire"], set(),
                                          {"Commentaire du gestionnaire"})
        self.assertEqual((ind, inp), ([], []))
        self.assertEqual(ignores, ["Commentaire du gestionnaire"])

    def test_un_guillemet_double_est_refuse_meme_sur_une_colonne_connue(self):
        """La colonne est interpolée dans le SQL : le garde-fou passe avant
        l'appartenance au catalogue."""
        ind, inp, ignores = self.repartir(['a"b'], {'a"b'}, {'a"b'})
        self.assertEqual((ind, inp), ([], []))
        self.assertEqual(ignores, ['a"b'])

    def test_un_nom_qui_nest_pas_une_chaine_est_refuse(self):
        ind, inp, ignores = self.repartir([None, 42], {"note"}, set())
        self.assertEqual((ind, inp), ([], []))
        self.assertEqual(len(ignores), 2)
