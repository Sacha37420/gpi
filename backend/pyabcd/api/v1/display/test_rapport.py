"""
Tests du gardien des plans de rapport de parc, et de l'agent qui en propose —
sans base, sans réseau.

Enregistrés dans `backend/run_pure_tests.py`. Exécution depuis `backend/` :

    python run_pure_tests.py pyabcd.api.v1.display.test_rapport

**Le test qui compte le plus** est `PlanParDefautTest` : le plan livré avec
l'application doit passer **sans erreur et sans avertissement**. Même exigence
que pour les deux templates d'affichage, et pour la même raison — un gardien qui
avertirait sur le plan livré apprendrait à l'utilisateur à ignorer ses propres
avertissements.

La fixture est la transcription de
`frontend/src/app/shared/rapport/default-rapport-template.const.ts`. Elle doit
le rester : si ce fichier change, ce test est l'endroit où l'écart se verra.

**Ce que ces tests protègent vraiment**, au-delà de la couverture : les deux
fautes qui rendraient un rapport faux sans qu'on le voie.

1. **Un placeholder hors vocabulaire** ne se résoudrait sur rien et laisserait
   un trou dans un document qui a l'air vérifié. C'est une erreur.
2. **Un chiffre écrit à la main** dans un texte ne serait jamais recalculé. Un
   refus serait trop raide — une date est légitime —, donc un avertissement,
   mais jamais le silence : c'est le seul garde-fou contre un agent qui
   calculerait au lieu de citer.

Les trois dernières classes couvrent `agent_rapport` : la **fermeture** des deux
énumérations d'un plan (ce qu'un agent ne peut pas écrire, et non ce qu'on
espère), la boucle de reprise, et le diff — dont `ordre_modifie`, explicite
parce que réorganiser est précisément ce qu'on demande à cet agent.
"""

import re
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase

from .guard import verifier_rapport
from .schemas import (
    CHAMPS_CLASSE,
    CHAMPS_INDICATEUR,
    FICHES_MAX,
    PARTIES_SYNTHESE,
    PLACEHOLDERS_RAPPORT,
    RAPPORT_SCHEMA,
    SECTIONS_RAPPORT,
)

#: Les éléments du tableau de bord par défaut, tels que
#: `default-dashboard-template.const.ts` les déclare : quatre identifiants,
#: tous en `parameters: 'auto'`, ce qui leur permet de suivre chaque méthode.
ELEMENTS_DEFAUT = {
    "radar_global": {"id": "radar_global", "type": "radar_global", "parameters": "auto"},
    "stat_summary": {"id": "stat_summary", "type": "stat_summary", "parameters": "auto"},
    "box_charts": {"id": "box_charts", "type": "box_chart", "parameters": "auto"},
    "pie_charts": {"id": "pie_charts", "type": "pie_chart", "parameters": "auto"},
}

KINDS_DU_GROUPE = [3, 7, 11]

COLONNES_DU_GROUPE = {"NOTE globale Enveloppe", "NOTE Systèmes", "Usage"}

#: Transcription de `DEFAULT_RAPPORT_TEMPLATE`.
PLAN_PAR_DEFAUT = {
    "version": "1.0",
    "couverture": {
        "titre": "Rapport d'analyse du parc",
        "sous_titre": "{{parc.filtre_principal}} — instantané du {{parc.date}}",
    },
    "sommaire": True,
    "pied": "Parc de {{parc.effectif}} bâtiments — instantané du {{parc.date}}",
    "croisement": {
        "kind_id": -1,
        "methode": "auto",
        "classes": None,
        "completude_min": 0.6,
        "pires": 8,
    },
    "fiches": {"nombre": 8, "gabarit": "groupe"},
    "sections": [
        {
            "id": "introduction",
            "type": "texte",
            "titre": "Ce que décrit ce rapport",
            "contenu": (
                "<p>Ce rapport décrit un parc de {{parc.effectif}} bâtiments, tel "
                "qu'il était le {{parc.date}}. Tous ses chiffres viennent du même "
                "instantané : deux figures côte à côte décrivent donc le même parc "
                "au même moment.</p>"
                "<p>Sélection : {{parc.filtre_principal}}. Chaque indicateur est "
                "catégorisé avec les seuils et le sens déclarés par sa propre "
                "méthode de calcul ; un bâtiment dont le calcul n'a pas conclu est "
                "compté comme incomplet, jamais comme bon.</p>"
            ),
        },
        {
            "id": "synthese",
            "type": "synthese",
            "titre": "Synthèse : familles de profils et bâtiments les plus critiques",
            "montrer": ["classes", "classement", "non_analysables"],
        },
        {
            "id": "methode-du-croisement",
            "type": "texte",
            "titre": "Comment les familles et le classement ont été obtenus",
            "contenu": (
                "<p>Le classement répond à « lesquels » ; les familles répondent à "
                "« pourquoi pas les mêmes raisons ».</p>"
                "<p>Regroupement obtenu par {{croisement.methode}}, en "
                "{{croisement.classes}} familles sur {{croisement.effectif}} "
                "bâtiments ; {{croisement.ecartes}} ont été écartés faute d'être "
                "assez renseignés.</p>"
            ),
        },
        {
            "id": "vue-ensemble",
            "type": "chapitre",
            "titre": "Vue d'ensemble — l'indicateur final de chaque méthode",
            "kind_id": -1,
            "elements": ["radar_global", "stat_summary", "box_charts", "pie_charts"],
        },
        {
            "id": "par-methode",
            "type": "chapitre",
            "titre": "{{methode.nom}}",
            "kind_id": "chaque",
            "elements": ["radar_global", "stat_summary", "box_charts", "pie_charts"],
        },
        {
            "id": "fiches-critiques",
            "type": "fiches",
            "titre": "Cartes d'identité des bâtiments les plus critiques",
            "source": "pires",
        },
    ],
}


def verifier(plan, **surcharges):
    """Le gardien avec les trois listes d'un groupe ordinaire."""
    arguments = {
        "elements_tableau": ELEMENTS_DEFAUT,
        "kinds": KINDS_DU_GROUPE,
        "colonnes": COLONNES_DU_GROUPE,
    }
    arguments.update(surcharges)
    return verifier_rapport(plan, **arguments)


def plan(*sections, **enveloppe):
    """Un plan minimal portant les sections données."""
    base = {"version": "1.0", "sections": list(sections)}
    base.update(enveloppe)
    return base


def texte(contenu, identifiant="t1", **reste):
    section = {"id": identifiant, "type": "texte", "contenu": contenu}
    section.update(reste)
    return section


class PlanParDefautTest(SimpleTestCase):

    def test_sans_erreur_ni_avertissement(self):
        erreurs, avertissements = verifier(PLAN_PAR_DEFAUT)
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_sans_liste_connue_non_plus(self):
        """Un groupe sans tableau de bord enregistré affiche celui par défaut,
        dont le serveur ne connaît pas les identifiants : il se tait alors, au
        lieu de refuser un plan juste."""
        erreurs, avertissements = verifier_rapport(PLAN_PAR_DEFAUT)
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])


class FormeDuPlanTest(SimpleTestCase):

    def test_objet_exige(self):
        for recu in ([], "plan", None, 3):
            erreurs, _ = verifier(recu)
            self.assertTrue(erreurs, recu)
            self.assertIn("objet JSON", erreurs[0])

    def test_version_et_sections_requises(self):
        erreurs, _ = verifier({"sections": []})
        self.assertTrue(any("version" in e for e in erreurs))

    def test_cle_non_prevue_refusee(self):
        """`additionalProperties: false` partout : une clé mal orthographiée
        serait autrement invisible."""
        erreurs, _ = verifier(plan(**{"somaire": True}))
        self.assertTrue(any("somaire" in e for e in erreurs))

    def test_type_de_section_inconnu(self):
        erreurs, _ = verifier(plan({"id": "s1", "type": "diagramme"}))
        self.assertTrue(any("diagramme" in e for e in erreurs))

    def test_aucune_section_avertie(self):
        _erreurs, avertissements = verifier(plan())
        self.assertTrue(any("aucune section" in a for a in avertissements))

    def test_chemin_json_du_fautif(self):
        """Chaque message nomme le chemin du fautif : ce sont ces messages que
        la reprise de l'agent réinjectera telles quelles."""
        erreurs, _ = verifier(plan(
            {"id": "s1", "type": "chapitre", "kind_id": 3, "elements": ["inconnu"]},
        ))
        self.assertTrue(any(e.startswith("$.sections[0].elements[0]") for e in erreurs))


class IdentifiantDeSectionTest(SimpleTestCase):

    def test_duplicat_refuse(self):
        erreurs, _ = verifier(plan(texte("un", "pareil"), texte("deux", "pareil")))
        self.assertTrue(any("déjà l'identifiant" in e for e in erreurs))

    def test_ancre_invalide_refusee(self):
        """Erreur et non avertissement : l'export cherche la section par
        `querySelector('#…')`, qui lève sur un sélecteur invalide."""
        for mauvais in ("deux mots", "accentué", "point.virgule", "crochet]"):
            erreurs, _ = verifier(plan(texte("x", mauvais)))
            self.assertTrue(any("ancre valide" in e for e in erreurs), mauvais)

    def test_ancre_valide_acceptee(self):
        for bon in ("intro", "ch-3", "par_methode", "S1"):
            erreurs, _ = verifier(plan(texte("x", bon)))
            self.assertEqual(erreurs, [], bon)


class ElementsCitesTest(SimpleTestCase):

    def test_element_absent_du_tableau_refuse(self):
        erreurs, _ = verifier(plan(
            {"id": "ch", "type": "chapitre", "kind_id": 3, "elements": ["radar_absent"]},
        ))
        self.assertTrue(any("radar_absent" in e for e in erreurs))
        self.assertTrue(any("ne serait jamais dessiné" in e for e in erreurs))

    def test_liste_inconnue_fait_taire(self):
        erreurs, _ = verifier(
            plan({"id": "ch", "type": "chapitre", "kind_id": 3, "elements": ["quoi"]}),
            elements_tableau=None,
        )
        self.assertEqual(erreurs, [])

    def test_liste_simple_d_identifiants_acceptee(self):
        """Le gardien accepte aussi une simple liste : le dictionnaire n'est
        nécessaire qu'à l'avertissement sur les paramètres explicites."""
        erreurs, _ = verifier(
            plan({"id": "ch", "type": "chapitre", "kind_id": 3, "elements": ["radar_global"]}),
            elements_tableau=["radar_global", "stat_summary"],
        )
        self.assertEqual(erreurs, [])

    def test_chapitre_sans_element_averti(self):
        _erreurs, avertissements = verifier(plan(
            {"id": "ch", "type": "chapitre", "kind_id": 3, "elements": []},
        ))
        self.assertTrue(any("aucune entrée" in a for a in avertissements))

    def test_meme_element_dans_deux_chapitres_accepte(self):
        """C'est le principe même du rapport : une forme de graphique est
        définie une fois et reproduite sous chaque méthode."""
        erreurs, avertissements = verifier(plan(
            {"id": "a", "type": "chapitre", "kind_id": 3, "elements": ["radar_global"]},
            {"id": "b", "type": "chapitre", "kind_id": 7, "elements": ["radar_global"]},
        ))
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])


class ParametresExplicitesTest(SimpleTestCase):

    ELEMENTS = {
        "auto": {"id": "auto", "type": "box_chart", "parameters": "auto"},
        "fige": {"id": "fige", "type": "box_chart", "parameters": ["NOTE globale Enveloppe"]},
    }

    def test_liste_explicite_repetee_par_methode_avertie(self):
        _erreurs, avertissements = verifier(
            plan({"id": "ch", "type": "chapitre", "kind_id": "chaque", "elements": ["fige"]}),
            elements_tableau=self.ELEMENTS,
        )
        self.assertTrue(any("liste explicite" in a for a in avertissements))
        self.assertTrue(any("Aucun indicateur retenu" in a for a in avertissements))

    def test_liste_explicite_sur_une_methode_fixe_ne_l_est_pas(self):
        """Sur un chapitre fixé, la liste est celle de la bonne méthode : il n'y
        a rien à signaler."""
        _erreurs, avertissements = verifier(
            plan({"id": "ch", "type": "chapitre", "kind_id": 3, "elements": ["fige"]}),
            elements_tableau=self.ELEMENTS,
        )
        self.assertEqual(avertissements, [])

    def test_auto_repete_ne_l_est_pas(self):
        _erreurs, avertissements = verifier(
            plan({"id": "ch", "type": "chapitre", "kind_id": "chaque", "elements": ["auto"]}),
            elements_tableau=self.ELEMENTS,
        )
        self.assertEqual(avertissements, [])


class MethodesTest(SimpleTestCase):

    def test_kind_hors_du_groupe_refuse(self):
        erreurs, _ = verifier(plan(
            {"id": "ch", "type": "chapitre", "kind_id": 99, "elements": ["radar_global"]},
        ))
        self.assertTrue(any("la méthode 99 n'est pas" in e for e in erreurs))

    def test_moins_un_toujours_admis(self):
        """`-1` est la vue « toutes les méthodes » : elle n'est le kind d'aucune
        méthode, et elle est pourtant le défaut du croisement."""
        erreurs, _ = verifier(plan(
            {"id": "ch", "type": "chapitre", "kind_id": -1, "elements": ["radar_global"]},
        ))
        self.assertEqual(erreurs, [])

    def test_kinds_inconnus_font_taire(self):
        erreurs, _ = verifier(
            plan({"id": "ch", "type": "chapitre", "kind_id": 99, "elements": ["radar_global"]}),
            kinds=None,
        )
        self.assertEqual(erreurs, [])

    def test_chapitres_par_methode_verifies(self):
        erreurs, _ = verifier(plan(texte("x"), chapitres_par_methode=[3, 42]))
        self.assertTrue(any("$.chapitres_par_methode[1]" in e for e in erreurs))


class PlaceholdersTest(SimpleTestCase):

    def test_vocabulaire_ferme(self):
        for nom in PLACEHOLDERS_RAPPORT:
            if nom == "methode.nom":
                continue  # vérifié à part : il exige un chapitre
            erreurs, _ = verifier(plan(texte(f"valeur : {{{{{nom}}}}}")))
            self.assertEqual(erreurs, [], nom)

    def test_placeholder_inconnu_refuse(self):
        erreurs, _ = verifier(plan(texte("total : {{parc.total}}")))
        self.assertTrue(any("n'est pas un placeholder" in e for e in erreurs))
        self.assertTrue(any("ne se résoudrait sur rien" in e for e in erreurs))

    def test_methode_nom_hors_chapitre_refuse(self):
        erreurs, _ = verifier(plan(texte("méthode : {{methode.nom}}")))
        self.assertTrue(any("methode.nom" in e for e in erreurs))

    def test_methode_nom_dans_un_chapitre_repete(self):
        erreurs, _ = verifier(plan(
            {"id": "ch", "type": "chapitre", "titre": "{{methode.nom}}",
             "kind_id": "chaque", "elements": ["radar_global"]},
        ))
        self.assertEqual(erreurs, [])

    def test_methode_nom_dans_un_chapitre_fixe(self):
        erreurs, _ = verifier(plan(
            {"id": "ch", "type": "chapitre", "titre": "{{methode.nom}}",
             "kind_id": 3, "elements": ["radar_global"]},
        ))
        self.assertEqual(erreurs, [])

    def test_methode_nom_sous_toutes_methodes_refuse(self):
        """Sous `kind_id: -1`, aucune méthode n'est en cours."""
        erreurs, _ = verifier(plan(
            {"id": "ch", "type": "chapitre", "titre": "{{methode.nom}}",
             "kind_id": -1, "elements": ["radar_global"]},
        ))
        self.assertTrue(any("methode.nom" in e for e in erreurs))

    def test_classe_bien_formee(self):
        erreurs, _ = verifier(plan(texte("{{classe:3.distinctifs}}")))
        self.assertEqual(erreurs, [])

    def test_classe_mal_formee(self):
        for mauvais in ("{{classe:3}}", "{{classe:trois.effectif}}", "{{classe:0.effectif}}"):
            erreurs, _ = verifier(plan(texte(mauvais)))
            self.assertTrue(erreurs, mauvais)

    def test_champ_de_classe_inconnu(self):
        erreurs, _ = verifier(plan(texte("{{classe:2.couleur}}")))
        self.assertTrue(any("champ de classe" in e for e in erreurs))

    def test_indicateur_bien_forme(self):
        erreurs, avertissements = verifier(
            plan(texte("{{indicateur:NOTE globale Enveloppe.moyenne}}")))
        self.assertEqual(erreurs, [])
        self.assertEqual(avertissements, [])

    def test_indicateur_au_nom_pointe(self):
        """Le champ est lu après le DERNIER point : un indicateur peut porter un
        point dans son nom (« COTATION Risque canicule +2.7 »)."""
        erreurs, _ = verifier(
            plan(texte("{{indicateur:COTATION Risque canicule +2.7.moyenne}}")),
            colonnes=None,
        )
        self.assertEqual(erreurs, [])

    def test_champ_d_indicateur_inconnu(self):
        erreurs, _ = verifier(plan(texte("{{indicateur:NOTE Systèmes.ecart}}")))
        self.assertTrue(any("champ d'indicateur" in e for e in erreurs))

    def test_indicateur_inconnu_seulement_averti(self):
        """Avertissement et non erreur, pour la même raison que partout : un
        indicateur existe pour une méthode et pas pour une autre."""
        erreurs, avertissements = verifier(
            plan(texte("{{indicateur:NOTE Inventée.moyenne}}")))
        self.assertEqual(erreurs, [])
        self.assertTrue(any("NOTE Inventée" in a for a in avertissements))

    def test_placeholders_du_pied_et_de_la_couverture(self):
        erreurs, _ = verifier(plan(
            texte("x"),
            pied="{{parc.inconnu}}",
            couverture={"titre": "{{parc.aussi_inconnu}}"},
        ))
        self.assertTrue(any(e.startswith("$.pied") for e in erreurs))
        self.assertTrue(any(e.startswith("$.couverture.titre") for e in erreurs))


class HtmlExecutableTest(SimpleTestCase):
    """Les textes du plan finissent dans `bypassSecurityTrustHtml`.

    Ce n'est pas une précaution contre l'administrateur : c'est la condition
    pour qu'un agent puisse proposer du texte au lot 6.
    """

    def test_gestionnaire_d_evenement_refuse(self):
        erreurs, _ = verifier(plan(texte('<img src=x onerror="alert(1)">')))
        self.assertTrue(any("onerror" in e for e in erreurs))

    def test_script_refuse(self):
        erreurs, _ = verifier(plan(texte("<script>fetch('/v1/groupremove')</script>")))
        self.assertTrue(erreurs)

    def test_pied_et_couverture_aussi(self):
        erreurs, _ = verifier(plan(
            texte("x"),
            pied='<b onclick="x()">parc</b>',
        ))
        self.assertTrue(any(e.startswith("$.pied") for e in erreurs))

    def test_mise_en_forme_ordinaire_acceptee(self):
        erreurs, _ = verifier(plan(texte(
            "<p>Un parc de <strong>{{parc.effectif}}</strong> bâtiments. "
            "<em>Instantané du {{parc.date}}.</em></p>"
        )))
        self.assertEqual(erreurs, [])


class ChiffreEcritTest(SimpleTestCase):

    def test_chiffre_hors_placeholder_averti(self):
        _erreurs, avertissements = verifier(plan(texte("Le parc compte 612 bâtiments.")))
        self.assertTrue(any("hors placeholder" in a for a in avertissements))
        self.assertTrue(any("612" in a for a in avertissements))

    def test_un_seul_avertissement_par_texte(self):
        """Vingt reproches sur un paragraphe ne seraient pas lus."""
        _erreurs, avertissements = verifier(plan(texte("1 puis 2 puis 3 puis 4.")))
        self.assertEqual(len(avertissements), 1)

    def test_le_chiffre_d_un_placeholder_ne_compte_pas(self):
        _erreurs, avertissements = verifier(plan(texte("{{classe:3.effectif}} bâtiments")))
        self.assertEqual(avertissements, [])

    def test_decimale_reconnue(self):
        _erreurs, avertissements = verifier(plan(texte("sévérité moyenne de 3,42")))
        self.assertTrue(any("3,42" in a for a in avertissements))

    def test_jamais_un_refus(self):
        """Une date est légitime : le gardien avertit, il ne refuse pas."""
        erreurs, avertissements = verifier(plan(texte("Rédigé en 2026.")))
        self.assertEqual(erreurs, [])
        self.assertTrue(avertissements)


class FichesTest(SimpleTestCase):

    def test_plafond_refuse(self):
        erreurs, _ = verifier(plan(texte("x"), fiches={"nombre": FICHES_MAX + 1}))
        self.assertTrue(any("$.fiches.nombre" in e for e in erreurs))

    def test_plafond_atteint_accepte(self):
        erreurs, _ = verifier(plan(texte("x"), fiches={"nombre": FICHES_MAX}))
        self.assertEqual(erreurs, [])

    def test_source_liste_sans_batiment_avertie(self):
        _erreurs, avertissements = verifier(plan(
            {"id": "f", "type": "fiches", "source": "liste"},
            croisement={"kind_id": -1},
        ))
        self.assertTrue(any("sans aucun bâtiment" in a for a in avertissements))

    def test_source_pires_sans_croisement_avertie(self):
        _erreurs, avertissements = verifier(plan(
            {"id": "f", "type": "fiches", "source": "pires"},
        ))
        self.assertTrue(any("aucun croisement" in a for a in avertissements))

    def test_nombre_nul_averti(self):
        _erreurs, avertissements = verifier(plan(
            {"id": "f", "type": "fiches", "source": "pires"},
            croisement={"kind_id": -1},
            fiches={"nombre": 0},
        ))
        self.assertTrue(any("aucune fiche ne sera produite" in a for a in avertissements))


class SyntheseTest(SimpleTestCase):

    def test_sans_croisement_avertie(self):
        _erreurs, avertissements = verifier(plan(
            {"id": "s", "type": "synthese", "montrer": ["classes"]},
        ))
        self.assertTrue(any("aucun croisement" in a for a in avertissements))

    def test_partie_inconnue_refusee(self):
        erreurs, _ = verifier(plan(
            {"id": "s", "type": "synthese", "montrer": ["tout"]},
            croisement={"kind_id": -1},
        ))
        self.assertTrue(erreurs)

    def test_montrer_vide_averti(self):
        _erreurs, avertissements = verifier(plan(
            {"id": "s", "type": "synthese", "montrer": []},
            croisement={"kind_id": -1},
        ))
        self.assertTrue(any("aucune entrée" in a for a in avertissements))


class CroisementTest(SimpleTestCase):

    def test_methode_inconnue_refusee(self):
        erreurs, _ = verifier(plan(texte("x"), croisement={"methode": "kmeans"}))
        self.assertTrue(erreurs)

    def test_les_trois_methodes_admises(self):
        for methode in ("auto", "ward", "kmeans2"):
            erreurs, _ = verifier(plan(texte("x"), croisement={"methode": methode}))
            self.assertEqual(erreurs, [], methode)

    def test_classes_bornees(self):
        for classes in (1, 9):
            erreurs, _ = verifier(plan(texte("x"), croisement={"classes": classes}))
            self.assertTrue(erreurs, classes)
        for classes in (None, 2, 8):
            erreurs, _ = verifier(plan(texte("x"), croisement={"classes": classes}))
            self.assertEqual(erreurs, [], classes)

    def test_completude_bornee(self):
        erreurs, _ = verifier(plan(texte("x"), croisement={"completude_min": 1.5}))
        self.assertTrue(erreurs)


class MiroirTypeScriptTest(SimpleTestCase):
    """Le vocabulaire des placeholders existe **deux fois**, et doit s'accorder.

    Le gardien le ferme côté serveur ; le rendu les résout côté navigateur, à
    partir de l'instantané qu'il a déjà en main — un endpoint de rendu de texte
    serait un aller-retour de plus pour des valeurs déjà reçues. Les deux listes
    doivent donc rester d'accord, et un placeholder ajouté d'un seul côté serait
    soit refusé à l'enregistrement, soit affiché sans valeur.

    Ce test est le seul endroit où cet écart se verrait : il n'y a pas de banc
    de test TypeScript dans ce dépôt.
    """

    MODELE = (
        Path(__file__).resolve().parents[5]
        / "frontend/src/app/shared/rapport/rapport-template.model.ts"
    )

    def liste_typescript(self, nom):
        if not self.MODELE.exists():
            self.skipTest(f"{self.MODELE} absent (déploiement sans frontend)")
        source = self.MODELE.read_text(encoding="utf-8")
        # Sans le point-virgule : une liste peut être suivie d'une clause
        # `satisfies` (c'est le cas de `TYPES_SECTION`), et l'exiger ici ferait
        # échouer la lecture au lieu de la comparaison.
        trouve = re.search(
            rf"export const {nom} = \[(.*?)\] as const", source, re.DOTALL
        )
        self.assertIsNotNone(trouve, f"{nom} introuvable dans le modèle TypeScript")
        return tuple(re.findall(r"'([^']+)'", trouve.group(1)))

    def test_placeholders_accordes(self):
        self.assertEqual(self.liste_typescript("PLACEHOLDERS_RAPPORT"), PLACEHOLDERS_RAPPORT)

    def test_champs_de_classe_accordes(self):
        self.assertEqual(self.liste_typescript("CHAMPS_CLASSE"), CHAMPS_CLASSE)

    def test_champs_d_indicateur_accordes(self):
        self.assertEqual(self.liste_typescript("CHAMPS_INDICATEUR"), CHAMPS_INDICATEUR)

    def test_parties_de_synthese_accordees(self):
        """Ce qu'une synthèse peut montrer : trois cases à cocher dans l'éditeur
        du bloc « Rapport », une énumération fermée dans le schéma. Une partie
        ajoutée d'un seul côté serait soit cochable et refusée, soit calculée et
        jamais proposée."""
        self.assertEqual(self.liste_typescript("PARTIES_SYNTHESE"), PARTIES_SYNTHESE)

    def test_types_de_section_accordes(self):
        """`TYPES_SECTION` remplit la liste « ajouter une section » : un type
        qui y manquerait resterait inaccessible à l'administrateur, et un type
        de trop lui ferait écrire une section que le gardien refuse."""
        self.assertEqual(
            set(self.liste_typescript("TYPES_SECTION")), set(SECTIONS_RAPPORT)
        )

    def test_methodes_de_croisement_accordees(self):
        self.assertEqual(
            self.liste_typescript("METHODES_CROISEMENT"),
            tuple(RAPPORT_SCHEMA["properties"]["croisement"]["properties"]["methode"]["enum"]),
        )

    def test_bornes_du_croisement_accordees(self):
        """Les bornes que l'éditeur applique à la saisie sont celles que le
        gardien applique à l'enregistrement. Un écart ferait refuser une valeur
        que le formulaire a laissé poser — ou l'inverse, pire : une valeur
        bornée plus large que le schéma, refusée sans que le formulaire n'ait
        rien signalé."""
        croisement = RAPPORT_SCHEMA["properties"]["croisement"]["properties"]
        self.assertEqual(self.nombre_typescript("CLASSES_MIN"),
                         croisement["classes"]["minimum"])
        self.assertEqual(self.nombre_typescript("CLASSES_MAX"),
                         croisement["classes"]["maximum"])
        self.assertEqual(self.nombre_typescript("PIRES_MAX"),
                         croisement["pires"]["maximum"])

    def nombre_typescript(self, nom):
        if not self.MODELE.exists():
            self.skipTest(f"{self.MODELE} absent (déploiement sans frontend)")
        source = self.MODELE.read_text(encoding="utf-8")
        trouve = re.search(rf"export const {nom} = (\d+);", source)
        self.assertIsNotNone(trouve, f"{nom} introuvable dans le modèle TypeScript")
        return int(trouve.group(1))

    def test_plafond_des_fiches_accorde(self):
        self.assertEqual(self.nombre_typescript("FICHES_MAX"), FICHES_MAX)


class SchemaDeGenerationTest(SimpleTestCase):

    def test_les_cinq_types_sont_decrits(self):
        """Le schéma d'enveloppe et les formes détaillées doivent nommer les
        mêmes types, sinon un type passerait l'enveloppe sans être inspecté."""
        self.assertEqual(
            set(RAPPORT_SCHEMA["properties"]["sections"]["items"]["properties"]["type"]["enum"]),
            set(SECTIONS_RAPPORT),
        )

    def test_plan_par_defaut_accepte_par_la_forme_de_generation(self):
        from ..albert.json_guard import validate
        from .schemas import schema_generation_rapport

        self.assertEqual(validate(PLAN_PAR_DEFAUT, schema_generation_rapport()), [])


# ── La fermeture des énumérations d'un plan (lot 6) ──────────────────────────


class FermetureDuPlanTest(SimpleTestCase):
    """`fermer_le_plan` : ce qu'un agent ne peut pas écrire, et non ce qu'on espère."""

    def schema(self, **fermetures):
        from .schemas import fermer_le_plan, schema_generation_rapport

        return fermer_le_plan(schema_generation_rapport(), **fermetures)

    def formes(self, schema):
        return {
            forme["properties"]["type"]["const"]: forme
            for forme in schema["properties"]["sections"]["items"]["anyOf"]
        }

    def valider(self, plan, schema):
        from ..albert.json_guard import validate

        return validate(plan, schema)

    def test_element_hors_liste_refuse_au_decodage(self):
        """Le cas qui compte : un identifiant inventé n'est pas improbable, il
        est impossible. Le gardien le refuserait aussi, mais trop tard."""
        schema = self.schema(elements=["radar_global"])
        chapitre = {"id": "c", "type": "chapitre", "kind_id": -1,
                    "elements": ["radar_global"]}
        self.assertEqual(self.valider(plan(chapitre), schema), [])

        invente = dict(chapitre, elements=["radar_invente"])
        self.assertTrue(self.valider(plan(invente), schema))

    def test_modules_ferme_aussi(self):
        schema = self.schema(elements=["pr_dqc_recap"])
        bon = {"id": "m", "type": "modules", "elements": ["pr_dqc_recap"]}
        mauvais = {"id": "m", "type": "modules", "elements": ["bt_inconnu"]}
        self.assertEqual(self.valider(plan(bon), schema), [])
        self.assertTrue(self.valider(plan(mauvais), schema))

    def test_les_exclusions_de_fiches_ne_sont_pas_fermees(self):
        """`fiches.elements_exclus` nomme des éléments de CARTE D'IDENTITÉ.

        Les fermer sur la liste du tableau de bord rendrait toute exclusion de
        fiche impossible — c'est la faute qu'un parcours récursif sur la clé
        « elements » commettrait sans qu'on la voie.
        """
        schema = self.schema(elements=["radar_global"])
        avec_exclusion = plan(
            texte("<p>x</p>"),
            fiches={"nombre": 2, "elements_exclus": ["bt_flux", "radar"]},
        )
        self.assertEqual(self.valider(avec_exclusion, schema), [])

    def test_methodes_fermees_et_moins_un_toujours_admis(self):
        schema = self.schema(kinds=[3, 7])
        self.assertEqual(
            self.valider(plan(texte("<p>x</p>"), chapitres_par_methode=[3, -1]), schema),
            [],
        )
        self.assertTrue(
            self.valider(plan(texte("<p>x</p>"), chapitres_par_methode=[99]), schema))

    def test_sans_liste_rien_n_est_ferme(self):
        """Un groupe dont le tableau de bord n'a pas pu être lu ne doit pas
        hériter d'une énumération vide, qui refuserait tout chapitre."""
        ouvert = self.schema()
        chapitre = {"id": "c", "type": "chapitre", "kind_id": -1, "elements": ["n_importe"]}
        self.assertEqual(self.valider(plan(chapitre), ouvert), [])

    def test_le_schema_d_origine_n_est_pas_modifie(self):
        from .schemas import schema_generation_rapport

        origine = schema_generation_rapport()
        self.schema(elements=["radar_global"], kinds=[3])
        self.assertNotIn(
            "enum",
            self.formes(origine)["chapitre"]["properties"]["elements"]["items"],
        )


# ── L'agent qui propose un plan (lot 6) ─────────────────────────────────────


class FauxModele:
    """Remplace `chat_json` : rend les réponses prévues et garde ce qu'il a reçu."""

    def __init__(self, reponses):
        self.reponses = list(reponses)
        self.appels = []

    def __call__(self, messages, **options):
        self.appels.append({"messages": [dict(m) for m in messages], **options})
        return self.reponses.pop(0), None, {}

    def dernier_message(self, indice=-1):
        return self.appels[indice]["messages"][-1]["content"]


def plan_propose(*sections, **enveloppe):
    return {"plan": plan(*sections, **enveloppe), "commentaire": "Fait"}


class AgentDuRapportTest(SimpleTestCase):

    def proposer(self, reponses, **surcharges):
        from . import agent_rapport

        faux = FauxModele(reponses)
        arguments = {
            "demande": "Mets la synthèse en premier",
            "plan_courant": PLAN_PAR_DEFAUT,
            "elements": ELEMENTS_DEFAUT,
            "kinds": KINDS_DU_GROUPE,
            "colonnes": COLONNES_DU_GROUPE,
            "methodes": [{"kind_id": 3, "nom": "Enveloppe"}],
        }
        arguments.update(surcharges)
        with patch.object(agent_rapport, "chat_json", faux):
            rapport, _usage = agent_rapport.proposer(None, **arguments)
        return rapport, faux

    def test_plan_accepte_rendu_avec_son_diff(self):
        rapport, faux = self.proposer([plan_propose(texte("<p>Rien.</p>", "introduction"))])
        self.assertTrue(rapport["appel_effectue"])
        self.assertEqual(rapport["erreurs"], [])
        self.assertEqual(len(faux.appels), 1)
        # Le diff compte depuis le plan courant : cinq sections perdues.
        self.assertIn("synthese", rapport["diff"]["retires"])
        self.assertEqual(rapport["diff"]["modifies"], ["introduction"])

    def test_aucune_demande_n_appelle_pas_le_modele(self):
        rapport, faux = self.proposer([], demande="   ")
        self.assertFalse(rapport["appel_effectue"])
        self.assertEqual(faux.appels, [])

    def test_une_reprise_avec_les_messages_du_gardien(self):
        """Le gardien nomme le chemin du fautif : c'est la consigne de reprise."""
        doublon = plan_propose(
            texte("<p>a</p>", "meme"), texte("<p>b</p>", "meme"))
        rapport, faux = self.proposer([doublon, plan_propose(texte("<p>a</p>", "un"))])
        self.assertEqual(len(faux.appels), 2)
        self.assertIn("$.sections[1].id", faux.dernier_message())
        self.assertEqual(rapport["erreurs"], [])
        self.assertEqual(rapport["tentatives"], 2)

    def test_deux_refus_rendent_le_plan_sous_refuse(self):
        doublon = plan_propose(texte("<p>a</p>", "meme"), texte("<p>b</p>", "meme"))
        rapport, _ = self.proposer([doublon, doublon])
        self.assertIsNone(rapport["propose"])
        self.assertIsNotNone(rapport["refuse"])
        self.assertTrue(rapport["erreurs"])
        self.assertIsNone(rapport["diff"])

    def test_avertissements_du_gardien_rendus_avec_le_plan(self):
        """Un chiffre écrit à la main passe, mais il est dit : c'est le seul
        garde-fou contre un agent qui calculerait."""
        rapport, _ = self.proposer(
            [plan_propose(texte("<p>Le parc compte 412 bâtiments.</p>"))])
        self.assertEqual(rapport["erreurs"], [])
        self.assertTrue(any("412" in a for a in rapport["avertissements"]))

    def test_les_elements_citables_sont_enumeres_au_modele(self):
        _, faux = self.proposer([plan_propose(texte("<p>x</p>"))])
        premier = faux.appels[0]["messages"][-1]["content"]
        self.assertIn("radar_global (radar_global)", premier)
        self.assertIn("3 = Enveloppe", premier)

    def test_sans_elements_le_modele_est_averti(self):
        _, faux = self.proposer([plan_propose(texte("<p>x</p>"))], elements=None)
        self.assertIn("n'a pas pu être établie", faux.appels[0]["messages"][-1]["content"])

    def test_le_vocabulaire_du_prompt_est_celui_du_gardien(self):
        """Un vocabulaire recopié dans un prompt finit par ne plus être celui
        qui est vérifié, et l'écart ne se verrait qu'en production."""
        from .agent_rapport import AGENT_SYSTEM

        for nom in PLACEHOLDERS_RAPPORT:
            self.assertIn("{{" + nom + "}}", AGENT_SYSTEM)
        for champ in CHAMPS_CLASSE:
            self.assertIn(champ, AGENT_SYSTEM)
        for champ in CHAMPS_INDICATEUR:
            self.assertIn(champ, AGENT_SYSTEM)


class DiffDuPlanTest(SimpleTestCase):

    def diff(self, avant, apres):
        from .agent_rapport import diff

        return diff(avant, apres)

    def test_ordre_modifie_est_explicite(self):
        a, b = texte("<p>a</p>", "a"), texte("<p>b</p>", "b")
        inverse = self.diff(plan(a, b), plan(b, a))
        self.assertTrue(inverse["ordre_modifie"])
        self.assertEqual(inverse["modifies"], [])

    def test_un_ajout_en_tete_ne_compte_pas_pour_un_reordonnancement(self):
        """Sinon le drapeau serait vrai à chaque ajout, et ne dirait plus rien."""
        a, b = texte("<p>a</p>", "a"), texte("<p>b</p>", "b")
        ajout = self.diff(plan(a, b), plan(texte("<p>n</p>", "neuf"), a, b))
        self.assertFalse(ajout["ordre_modifie"])
        self.assertEqual(ajout["ajoutes"], ["neuf"])

    def test_l_enveloppe_nomme_ce_qui_change_hors_des_sections(self):
        """Un plan dont le seul changement serait `fiches.nombre` rendrait
        sinon un diff vide."""
        a = texte("<p>a</p>", "a")
        change = self.diff(plan(a, fiches={"nombre": 8}), plan(a, fiches={"nombre": 2}))
        self.assertEqual(change["enveloppe"], ["fiches"])
        self.assertEqual(change["modifies"], [])

    def test_un_plan_qui_n_est_pas_un_objet_n_a_pas_de_diff(self):
        self.assertIsNone(self.diff(PLAN_PAR_DEFAUT, None))
