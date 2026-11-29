"""
Tests de l'assistant « Rapport de parc » — sans base, sans réseau.

Enregistrés dans `backend/run_pure_tests.py`. Exécution depuis `backend/` :

    python run_pure_tests.py pyabcd.api.v1.agents.test_rapport

**Pourquoi aucune base n'est nécessaire**, alors que l'agent décrit un parc : il
ne lit pas le parc, il lit l'**instantané que la page affiche**, transmis dans le
`contexte` de la requête. C'est le choix du § 9 du document 11, et ces tests en
sont la démonstration : un instantané écrit à la main suffit à exercer cinq des
sept outils.

Les trois lectures qui, elles, toucheraient la base — les colonnes du groupe,
ses éléments de tableau de bord, ses méthodes — sont **mémorisées par tour**
(`tour.memoire`). Les tests les y posent d'avance, ce qui exerce aussi le
mécanisme qui évite une relecture par appel d'outil.

**Ce que ces tests protègent vraiment** : qu'aucun chiffre écrit par le modèle
n'entre dans un rapport sans être signalé, et que `lire_batiment` reste borné au
classement.
"""

from unittest.mock import patch

from django.test import SimpleTestCase

from ..albert.errors import AlbertError
from . import rapport
from .outils import Tour

# ── Un instantané de parc, écrit à la main ───────────────────────────────────

ENTETE = {
    "date": "2026-11-27T10:00:00+00:00",
    "group_id": 1,
    "populations": {"parc": 412, "filtre_principal": 120, "filtre_secondaire": None},
    "filtres_lisibles": {"principal": "Usage = Bureaux", "secondaire": None},
}

INDICATEURS = {
    "note_globale_enveloppe": {
        "nom": "NOTE globale Enveloppe", "kind": "Enveloppe", "kind_id": 3,
        "finale": True, "reservee": False, "unite": None,
        "seuils": [1.5, 2.5, 3.5], "sens": "direct", "texte": False,
        "renseignes": 400, "incomplets": 12, "absents": 0, "completude": 0.97,
        "categories": "seuils de la méthode",
    },
    "bt_besoin_de_chauffage_kwh": {
        "nom": "BT Besoin de chauffage (kWh)", "kind": "Bilan thermique", "kind_id": None,
        "finale": False, "reservee": True, "unite": "kWh",
        "seuils": None, "sens": "direct", "texte": False,
        "renseignes": 80, "incomplets": 0, "absents": 332, "completude": 0.19,
        "categories": None,
        "categories_raison": "aucune catégorie : cette colonne est une grandeur physique",
    },
}

STATS_ENVELOPPE = {
    "min": 1.0, "max": 4.0, "mean": 2.4, "median": 2.3, "q1": 1.8, "q3": 3.1,
    "count": 412, "valid_count": 400, "null_count": 12,
    "categories": {"incomplets": 12, "tres_bons": 80, "bons": 150,
                   "mauvais": 120, "tres_mauvais": 50},
}

STATS_BESOIN = {
    "min": 10.0, "max": 900.0, "mean": 220.0, "median": 180.0, "q1": 90.0, "q3": 310.0,
    "count": 80, "valid_count": 80, "null_count": 0,
    "categories": None,
}

SECTIONS = [
    {
        "kind_id": -1,
        "parameters": ["note_globale_enveloppe"],
        "bins": 20,
        "ignores": ["colonne_absente"],
        "textes": ["conseil_enveloppe"],
        "statistiques": {
            "note_globale_enveloppe": {
                "no_filter": STATS_ENVELOPPE,
                "principal_filter": dict(STATS_ENVELOPPE, mean=9.9),
                "secondary_filter": None,
            },
        },
        "distributions": {},
    },
    {
        "kind_id": 3,
        "parameters": ["bt_besoin_de_chauffage_kwh"],
        "bins": 20,
        "ignores": [],
        "textes": [],
        "statistiques": {
            "bt_besoin_de_chauffage_kwh": {
                "no_filter": STATS_BESOIN, "principal_filter": None,
                "secondary_filter": None,
            },
        },
        "distributions": {},
    },
]

CRITIQUE = {
    "id": 51,
    "identifiants": {"id_site": "S1", "id_batiment": "B3", "id_section": ""},
    "classe": 3, "severite": 3.6, "completude": 1.0,
    "contributions": [
        {"indicateur": "note_globale_enveloppe", "nom": "NOTE globale Enveloppe",
         "classe": 4, "valeur": 3.9, "ecart_au_parc": 1.2},
    ],
    "substitues": [], "manquants": [],
}

CROISEMENT = {
    "indicateurs": ["note_globale_enveloppe"],
    "noms": {"note_globale_enveloppe": "NOTE globale Enveloppe"},
    "indicateurs_disperses": ["note_globale_enveloppe"],
    "indicateurs_ecartes": [],
    "effectif_parc": 120, "effectif_analyse": 100,
    "ecartes": {"completude": 15, "aucune_valeur": 5, "seuil": 0.6},
    "methode": "ward", "methode_raison": "effectif sous le seuil de bascule",
    "seuil_bascule": 2000, "graine": None, "classes": 3,
    "silhouettes": {}, "silhouette_sur": 0,
    "profils": [
        {
            "classe": 1, "effectif": 60, "severite_moyenne": 1.4,
            "completude_moyenne": 0.92,
            "moyennes": {"note_globale_enveloppe": 1.5},
            # Le second écart est du bruit : il ne doit pas être nommé.
            "ecarts_au_parc": {"note_globale_enveloppe": -0.8, "autre_note": 0.05},
            "distinctifs": ["note_globale_enveloppe"],
        },
    ],
    "batiments": [CRITIQUE, dict(CRITIQUE, id=52, severite=3.2)],
    "classement_tronque": False,
    "pires": [51],
    "non_analysables": [
        {"id": 77, "identifiants": {}, "completude": 0.2, "renseignes": 1},
    ],
    "kind_id": -1, "population": "filtre_principal",
    "methode_demandee": "auto", "ignores": [],
}

INSTANTANE = {
    "instantane": ENTETE,
    "indicateurs": INDICATEURS,
    "sections": SECTIONS,
    "croisement": CROISEMENT,
}

# ── Un plan de rapport, écrit à la main ──────────────────────────────────────

PLAN = {
    "version": "1.0",
    "sommaire": True,
    "fiches": {"nombre": 8, "gabarit": "groupe"},
    "croisement": {"kind_id": -1, "methode": "auto", "classes": None,
                   "completude_min": 0.6, "pires": 8},
    "sections": [
        {"id": "introduction", "type": "texte", "titre": "Introduction",
         "contenu": "<p>À écrire.</p>"},
        {"id": "synthese", "type": "synthese", "titre": "Synthèse",
         "montrer": ["classes", "classement"]},
        {"id": "vue-ensemble", "type": "chapitre", "titre": "Vue d'ensemble",
         "kind_id": -1, "elements": ["radar_global"]},
    ],
}

ELEMENTS = {
    "radar_global": {"id": "radar_global", "type": "radar_global", "parameters": "auto"},
    "stat_summary": {"id": "stat_summary", "type": "stat_summary", "parameters": "auto"},
}

METHODES = [{"kind_id": 3, "nom": "Enveloppe"}, {"kind_id": 7, "nom": "Systèmes"}]

COLONNES = {"NOTE globale Enveloppe", "BT Besoin de chauffage (kWh)"}


def tour(contexte=None, **memoire):
    """Un tour dont les trois lectures de base sont déjà mémorisées.

    Les poser ici n'est pas une facilité de test : c'est ce que fait le premier
    outil appelé dans un vrai tour, et c'est pourquoi aucun des sept n'ouvre une
    seconde fois la base.
    """
    base = {"elements": ELEMENTS, "methodes": METHODES, "colonnes": COLONNES}
    base.update(memoire)
    return Tour(
        client=None, modele="m", email="a@b.fr", group_id=1,
        group_row={"id": 1, "name": "Parc d'essai", "tablename": "g1_"},
        contexte=contexte if contexte is not None else {"plan": PLAN, "instantane": INSTANTANE},
        memoire=base,
    )


def outil(nom):
    return next(o for o in rapport.DEFINITION.outils(None) if o.nom == nom)


def executer(nom, arguments=None, t=None):
    t = t if t is not None else tour()
    return outil(nom).executer(arguments or {}, t), t


# ── lire_plan ────────────────────────────────────────────────────────────────


class LirePlanTest(SimpleTestCase):

    def test_le_plan_de_la_page_prime_sur_la_base(self):
        t = tour(contexte={"plan": PLAN})
        t.group_row["rapporttemplate"] = '{"version": "9", "sections": []}'
        resultat = outil("lire_plan").executer({}, t)
        self.assertEqual(resultat.donnees["version"], "1.0")

    def test_lecture_de_la_base_a_defaut(self):
        t = tour(contexte={})
        t.group_row["rapporttemplate"] = '{"version": "9", "sections": []}'
        self.assertEqual(outil("lire_plan").executer({}, t).donnees["version"], "9")

    def test_le_sommaire_rend_l_ordre_du_document(self):
        resultat, _ = executer("lire_plan")
        self.assertEqual(
            [s["id"] for s in resultat.donnees["sections"]],
            ["introduction", "synthese", "vue-ensemble"],
        )
        self.assertEqual([s["rang"] for s in resultat.donnees["sections"]], [0, 1, 2])

    def test_section_inconnue_signalee_avec_la_liste(self):
        resultat, _ = executer("lire_plan", {"section": "absente"})
        self.assertFalse(resultat.ok)
        self.assertIn("sections", resultat.donnees["plan"])

    def test_detail_d_une_section(self):
        resultat, _ = executer("lire_plan", {"section": "synthese"})
        self.assertIn("montrer", resultat.donnees)

    def test_sans_plan_une_note_et_non_un_objet_vide(self):
        resultat, _ = executer("lire_plan", t=tour(contexte={}))
        self.assertTrue(resultat.donnees["vide"])
        self.assertIn("note", resultat.donnees)


# ── lire_parc ────────────────────────────────────────────────────────────────


class LireParcTest(SimpleTestCase):

    def test_populations_filtres_et_methodes(self):
        resultat, _ = executer("lire_parc")
        self.assertEqual(resultat.donnees["populations"]["parc"], 412)
        self.assertEqual(resultat.donnees["filtres_lisibles"]["principal"], "Usage = Bureaux")
        self.assertEqual(resultat.donnees["methodes"], METHODES)
        self.assertTrue(resultat.donnees["croisement_demande"])

    def test_la_raison_d_une_absence_de_categories_est_rendue(self):
        """Une grandeur physique sans seuils n'a pas de catégories, et c'est la
        raison qui empêche d'en inventer."""
        resultat, _ = executer("lire_parc")
        besoin = next(i for i in resultat.donnees["indicateurs"]
                      if i["colonne"] == "bt_besoin_de_chauffage_kwh")
        self.assertIsNone(besoin["categories"])
        self.assertIn("grandeur physique", besoin["categories_raison"])

    def test_la_completude_est_rendue_par_indicateur(self):
        resultat, _ = executer("lire_parc")
        par_colonne = {i["colonne"]: i for i in resultat.donnees["indicateurs"]}
        self.assertEqual(par_colonne["note_globale_enveloppe"]["incomplets"], 12)
        self.assertEqual(par_colonne["bt_besoin_de_chauffage_kwh"]["absents"], 332)

    def test_les_elements_citables_sont_nommes_avec_leur_type(self):
        resultat, _ = executer("lire_parc")
        self.assertIn("radar_global (radar_global)", resultat.donnees["elements_du_tableau"])

    def test_sans_instantane_un_echec_qui_dit_quoi_faire(self):
        """Un outil en échec n'est pas « la donnée n'existe pas » : ici, le
        rapport n'a simplement pas été produit."""
        resultat, _ = executer("lire_parc", t=tour(contexte={"plan": PLAN}))
        self.assertFalse(resultat.ok)
        self.assertIn("produire le rapport", resultat.donnees["note"])


# ── lire_statistiques ────────────────────────────────────────────────────────


class LireStatistiquesTest(SimpleTestCase):

    def chapitres(self, arguments=None, **kwargs):
        resultat, _ = executer("lire_statistiques", arguments, **kwargs)
        return resultat, resultat.donnees.get("chapitres") or []

    def test_les_champs_portent_les_noms_des_placeholders(self):
        """Le modèle doit pouvoir passer d'un chiffre lu au placeholder qui le
        rendra : les deux portent donc le même nom de champ."""
        _, chapitres = self.chapitres()
        enveloppe = chapitres[0]["indicateurs"][0]
        self.assertEqual(enveloppe["nom"], "NOTE globale Enveloppe")
        self.assertEqual(enveloppe["moyenne"], 2.4)
        self.assertEqual(enveloppe["mediane"], 2.3)
        self.assertEqual((enveloppe["q1"], enveloppe["q3"]), (1.8, 3.1))
        self.assertEqual(enveloppe["incomplets"], 12)

    def test_le_parc_entier_et_non_la_selection(self):
        """Les placeholders d'indicateur résolvent sur la population SANS
        filtre : en rendre une autre ferait écrire une phrase que le document
        contredirait."""
        _, chapitres = self.chapitres()
        self.assertEqual(chapitres[0]["indicateurs"][0]["moyenne"], 2.4)

    def test_restriction_par_methode(self):
        _, chapitres = self.chapitres({"kind_id": 3})
        self.assertEqual([c["kind_id"] for c in chapitres], [3])
        self.assertEqual(chapitres[0]["methode"], "Enveloppe")

    def test_restriction_par_nom_d_affichage(self):
        _, chapitres = self.chapitres({"indicateurs": ["NOTE globale Enveloppe"]})
        retenus = [i["colonne"] for c in chapitres for i in c["indicateurs"]]
        self.assertEqual(retenus, ["note_globale_enveloppe"])

    def test_colonnes_sans_valeur_et_de_texte_nommees(self):
        _, chapitres = self.chapitres()
        self.assertEqual(chapitres[0]["sans_valeur"], ["colonne_absente"])
        self.assertEqual(chapitres[0]["colonnes_de_texte"], ["conseil_enveloppe"])

    def test_la_methode_toutes_est_nommee_en_francais(self):
        _, chapitres = self.chapitres({"kind_id": -1})
        self.assertEqual(chapitres[0]["methode"], "toutes les méthodes")

    def test_sans_instantane_un_echec(self):
        resultat, _ = self.chapitres(t=tour(contexte={}))
        self.assertFalse(resultat.ok)


# ── lire_croisement ──────────────────────────────────────────────────────────


class LireCroisementTest(SimpleTestCase):

    def test_sans_croisement_un_echec_qui_explique(self):
        sans = dict(INSTANTANE, croisement=None)
        resultat, _ = executer(
            "lire_croisement", t=tour(contexte={"plan": PLAN, "instantane": sans}))
        self.assertFalse(resultat.ok)
        self.assertIn("synthese", resultat.donnees["note"])

    def test_les_distinctifs_sont_des_noms_d_affichage(self):
        """C'est ce qu'un texte écrit, et ce que {{classe:n.distinctifs}} rendra."""
        resultat, _ = executer("lire_croisement")
        profil = resultat.donnees["profils"][0]
        self.assertEqual(profil["distinctifs"], ["NOTE globale Enveloppe"])

    def test_un_ecart_de_bruit_n_est_pas_nomme(self):
        resultat, _ = executer("lire_croisement")
        marquants = resultat.donnees["profils"][0]["ecarts_marquants"]
        self.assertEqual(list(marquants), ["NOTE globale Enveloppe"])

    def test_la_population_du_croisement_est_dite(self):
        """Elle n'est pas celle des statistiques, et c'est la confusion la plus
        facile à écrire dans un texte."""
        resultat, _ = executer("lire_croisement")
        self.assertEqual(resultat.donnees["population"], "la sélection du filtre principal")

    def test_le_classement_est_plafonne_et_ce_qui_est_lu_est_dit(self):
        resultat, _ = executer("lire_croisement", {"pires": 1})
        self.assertEqual(len(resultat.donnees["classement"]), 1)
        self.assertEqual(resultat.donnees["classement_lu"], 2)
        # Le total des bâtiments classés, lui, ne vient pas de la liste reçue.
        self.assertEqual(resultat.donnees["effectif_analyse"], 100)

    def test_les_batiments_sont_nommes_et_non_numerotes(self):
        resultat, _ = executer("lire_croisement")
        self.assertEqual(resultat.donnees["pires"], ["S1 / B3"])
        self.assertEqual(resultat.donnees["classement"][0]["etiquette"], "S1 / B3")

    def test_le_compte_des_ecartes_ne_vient_pas_de_la_liste_recue(self):
        """La liste que la page transmet est plafonnée ; les écarts, non. Un
        compte tiré de la liste mentirait sur un parc à moitié renseigné — ici
        vingt écartés pour un seul nommé."""
        resultat, _ = executer("lire_croisement")
        self.assertEqual(resultat.donnees["non_analysables"]["nombre"], 20)
        self.assertEqual(resultat.donnees["non_analysables"]["exemples"], ["#77"])

    def test_le_plafond_borne_une_demande_excessive(self):
        resultat, _ = executer("lire_croisement", {"pires": 10_000})
        self.assertLessEqual(len(resultat.donnees["classement"]), rapport.PIRES_MAX)


# ── lire_batiment ────────────────────────────────────────────────────────────


class LireBatimentTest(SimpleTestCase):

    def lire(self, bat_id, conseils=None, alertes=None, t=None):
        with patch.object(rapport, "_colonnes_de_texte",
                          return_value=({"conseil_enveloppe": "Conseil Enveloppe"},
                                        {"alerte_amiante": "Alerte amiante"})), \
                patch.object(rapport, "_valeurs_de_texte",
                             side_effect=lambda _g, suffixe, _c, _b: (
                                 conseils if suffixe == "indicators" else alertes) or {}):
            return executer("lire_batiment", {"id": bat_id}, t=t)

    def test_un_batiment_hors_du_classement_est_refuse(self):
        """La borne n'est pas une frontière de droits — un membre lit déjà son
        parc — mais une frontière de surface : un chemin de lecture de moins."""
        resultat, _ = self.lire(9999)
        self.assertFalse(resultat.ok)
        self.assertEqual(resultat.donnees["erreur"], "bâtiment hors du classement")

    def test_un_batiment_du_classement_rend_ce_qui_l_a_classe(self):
        resultat, _ = self.lire(51)
        self.assertTrue(resultat.ok)
        self.assertEqual(resultat.donnees["etiquette"], "S1 / B3")
        contribution = resultat.donnees["classement"]["contributions"][0]
        self.assertEqual(contribution["nom"], "NOTE globale Enveloppe")
        self.assertEqual(contribution["ecart_au_parc"], 1.2)

    def test_conseils_et_alertes_sont_lus_dans_le_parc(self):
        resultat, _ = self.lire(
            51,
            conseils={"Conseil Enveloppe": "Isoler les combles."},
            alertes={"Alerte amiante": "Oui"},
        )
        self.assertEqual(resultat.donnees["conseils"], {"Conseil Enveloppe": "Isoler les combles."})
        self.assertEqual(resultat.donnees["alertes"], {"Alerte amiante": "Oui"})

    def test_un_non_analysable_est_lisible_et_le_dit(self):
        resultat, _ = self.lire(77)
        self.assertTrue(resultat.ok)
        self.assertIsNone(resultat.donnees["classement"])
        self.assertIn("écarté du croisement", resultat.donnees["note_classement"])

    def test_sans_classement_aucun_batiment_n_est_lisible(self):
        sans = dict(INSTANTANE, croisement=None)
        resultat, _ = self.lire(51, t=tour(contexte={"plan": PLAN, "instantane": sans}))
        self.assertFalse(resultat.ok)
        self.assertIn("borné", resultat.donnees["note"])


class ColonnesDeTexteTest(SimpleTestCase):
    """Les deux motifs, et les deux tables : un conseil est calculé, une alerte
    est une entrée. Les confondre ferait lire la valeur dans la mauvaise table."""

    class FausseTable:
        def __init__(self, lignes):
            self.lignes = lignes

        def get_rows_from_attr(self, _attribut, _valeur):
            return self.lignes

    def test_les_motifs_separent_conseils_et_alertes(self):
        tables = {
            "indicators": self.FausseTable([
                {"name": "Conseil Enveloppe"},
                {"name": "NOTE globale Enveloppe"},
                {"name": "conseil systèmes"},
            ]),
            "inputs": self.FausseTable([
                {"name": "Alerte amiante"},
                {"name": "Usage"},
            ]),
        }
        with patch.object(rapport, "database", side_effect=lambda nom: tables[nom]), \
                patch.object(rapport, "kind_ids_du_groupe", return_value=[3]):
            conseils, alertes = rapport._colonnes_de_texte({"id": 1, "tablename": "g1_"})
        self.assertEqual(set(conseils.values()), {"Conseil Enveloppe", "conseil systèmes"})
        self.assertEqual(set(alertes.values()), {"Alerte amiante"})

    def test_ni_le_vide_ni_le_non_conclu_ne_se_commentent(self):
        """`''` n'est pas une valeur, et `-1` veut dire « le calcul n'a pas
        conclu » : les rendre ferait écrire « conseil : — » dans un rapport."""
        class Table:
            table_name = "g1_indicators"

            def check(self):
                return self

            def exist(self):
                return True

            def get_columns(self):
                return ["id", "conseil_a", "conseil_b", "conseil_c", "conseil_d"]

            def get_rows_from_attr(self, _attribut, _valeur):
                return [{"conseil_a": "Isoler.", "conseil_b": "  ",
                         "conseil_c": -1, "conseil_d": None}]

        colonnes = {f"conseil_{lettre}": f"Conseil {lettre.upper()}"
                    for lettre in "abcd"}
        with patch.object(rapport, "database", return_value=Table()):
            lues = rapport._valeurs_de_texte(
                {"tablename": "g1_"}, "indicators", colonnes, 51)
        self.assertEqual(lues, {"Conseil A": "Isoler."})

    def test_sans_prefixe_de_table_rien_n_est_lu(self):
        self.assertEqual(
            rapport._valeurs_de_texte({}, "indicators", {"conseil_a": "A"}, 51), {})


# ── proposer_plan ────────────────────────────────────────────────────────────


PLAN_PROPOSE = {
    "version": "1.0",
    "sections": [
        {"id": "synthese", "type": "synthese", "titre": "Synthèse", "montrer": ["classes"]},
        {"id": "introduction", "type": "texte", "titre": "Introduction",
         "contenu": "<p>À écrire.</p>"},
    ],
}


def compte_rendu(propose=PLAN_PROPOSE, refuse=None, erreurs=(), avertissements=()):
    return {
        "appel_effectue": True, "propose": propose, "refuse": refuse,
        "commentaire": "Fait", "erreurs": list(erreurs),
        "avertissements": list(avertissements), "diff": None, "tentatives": 1,
    }


class ProposerPlanTest(SimpleTestCase):

    def proposer(self, valeur=None, effet=None, t=None):
        t = t if t is not None else tour()
        with patch.object(rapport.agent_rapport, "proposer",
                          return_value=(valeur or compte_rendu(), None),
                          side_effect=effet) as proposer:
            resultat = outil("proposer_plan").executer({"consigne": "Inverse"}, t)
        return resultat, proposer, t

    def test_le_plan_part_au_panneau_et_le_diff_au_modele(self):
        resultat, proposer, _ = self.proposer()
        self.assertEqual(resultat.propositions[0]["plan"], PLAN_PROPOSE)
        self.assertEqual(resultat.propositions[0]["type"], "rapport")
        # Le plan est long : il ne repart pas au modèle.
        self.assertNotIn("plan", resultat.donnees)
        self.assertEqual(proposer.call_args.kwargs["plan_courant"], PLAN)
        self.assertEqual(proposer.call_args.kwargs["elements"], ELEMENTS)

    def test_le_reordonnancement_se_lit_d_un_coup_d_oeil(self):
        resultat, _, _ = self.proposer()
        diff = resultat.propositions[0]["diff"]
        self.assertTrue(diff["ordre_modifie"])
        self.assertEqual(diff["retires"], ["vue-ensemble"])

    def test_deux_consignes_s_enchainent_au_lieu_de_s_ecraser(self):
        _, _, t = self.proposer()
        _, proposer, _ = self.proposer(t=t)
        self.assertEqual(proposer.call_args.kwargs["plan_courant"], PLAN_PROPOSE)

    def test_le_diff_compte_toujours_depuis_le_plan_affiche(self):
        """La page remplace le plan entier : l'utilisateur doit lire ce qui
        change par rapport à ce qu'il a sous les yeux, pas depuis la
        proposition précédente du même tour."""
        _, _, t = self.proposer()
        autre = dict(PLAN_PROPOSE, sections=PLAN_PROPOSE["sections"][:1])
        resultat, _, _ = self.proposer(compte_rendu(propose=autre), t=t)
        self.assertEqual(
            sorted(resultat.propositions[0]["diff"]["retires"]),
            ["introduction", "vue-ensemble"],
        )

    def test_un_plan_refuse_est_montre_et_non_applicable(self):
        resultat, _, t = self.proposer(
            compte_rendu(propose=None, refuse=PLAN_PROPOSE, erreurs=["$.sections[0].id"]))
        self.assertFalse(resultat.ok)
        self.assertIsNone(resultat.propositions[0]["plan"])
        self.assertEqual(resultat.propositions[0]["refuse"], PLAN_PROPOSE)
        self.assertNotIn("plan", t.memoire)

    def test_panne_du_sous_appel_rendue_comme_echec_d_outil(self):
        resultat, _, _ = self.proposer(effet=AlbertError("coupure"))
        self.assertFalse(resultat.ok)
        self.assertEqual(resultat.donnees, {"erreur": "ALBERT_ERROR"})

    def test_appel_non_effectue_rendu_sans_proposition(self):
        resultat, _, _ = self.proposer({"appel_effectue": False, "erreur": "rien à proposer"})
        self.assertFalse(resultat.ok)
        self.assertEqual(resultat.propositions, [])


# ── rediger ──────────────────────────────────────────────────────────────────


class RedigerTest(SimpleTestCase):

    def rediger(self, textes, t=None):
        return executer("rediger", {"textes": textes}, t=t)

    def test_une_section_de_texte_est_remplie(self):
        resultat, t = self.rediger([
            {"id": "introduction", "contenu": "<p>Parc de {{parc.effectif}} bâtiments.</p>"},
        ])
        self.assertTrue(resultat.ok)
        sections = resultat.propositions[0]["plan"]["sections"]
        self.assertIn("{{parc.effectif}}", sections[0]["contenu"])
        self.assertEqual(resultat.donnees["redigees"], ["introduction"])
        self.assertEqual(t.memoire["plan"]["sections"][0]["contenu"], sections[0]["contenu"])

    def test_le_plan_affiche_n_est_pas_modifie_en_place(self):
        """Le plan du contexte est la référence des diffs : le muter ferait
        disparaître le changement du diff suivant."""
        self.rediger([{"id": "introduction", "contenu": "<p>Neuf.</p>"}])
        self.assertEqual(PLAN["sections"][0]["contenu"], "<p>À écrire.</p>")

    def test_un_chiffre_ecrit_a_la_main_est_signale_a_cote_de_la_proposition(self):
        """Le garde-fou du lot 6 : la proposition passe, mais elle le dit."""
        resultat, _ = self.rediger([
            {"id": "introduction", "contenu": "<p>Le parc compte 412 bâtiments.</p>"},
        ])
        self.assertTrue(resultat.ok)
        self.assertTrue(any("412" in a for a in resultat.propositions[0]["avertissements"]))

    def test_un_placeholder_hors_vocabulaire_fait_refuser(self):
        resultat, t = self.rediger([
            {"id": "introduction", "contenu": "<p>{{parc.inconnu}}</p>"},
        ])
        self.assertFalse(resultat.ok)
        self.assertIsNone(resultat.propositions[0]["plan"])
        self.assertIsNotNone(resultat.propositions[0]["refuse"])
        self.assertNotIn("plan", t.memoire)

    def test_une_section_qui_n_est_pas_un_texte_est_ecartee_nommement(self):
        resultat, _ = self.rediger([
            {"id": "synthese", "contenu": "<p>x</p>"},
            {"id": "introduction", "contenu": "<p>y</p>"},
        ])
        self.assertTrue(resultat.ok)
        self.assertEqual(resultat.donnees["redigees"], ["introduction"])
        self.assertTrue(any("synthese" in r for r in resultat.donnees["refus"]))

    def test_une_section_inconnue_est_ecartee_nommement(self):
        resultat, _ = self.rediger([
            {"id": "absente", "contenu": "<p>x</p>"},
            {"id": "introduction", "contenu": "<p>y</p>"},
        ])
        self.assertTrue(any("absente" in r for r in resultat.donnees["refus"]))

    def test_aucune_section_rediger_est_un_echec(self):
        resultat, _ = self.rediger([{"id": "synthese", "contenu": "<p>x</p>"}])
        self.assertFalse(resultat.ok)
        self.assertEqual(resultat.propositions, [])

    def test_un_titre_peut_accompagner_le_contenu(self):
        resultat, _ = self.rediger([
            {"id": "introduction", "titre": "Ce que décrit ce rapport",
             "contenu": "<p>x</p>"},
        ])
        self.assertEqual(
            resultat.propositions[0]["plan"]["sections"][0]["titre"],
            "Ce que décrit ce rapport",
        )

    def test_du_html_executable_fait_refuser(self):
        resultat, _ = self.rediger([
            {"id": "introduction", "contenu": '<p onclick="alert(1)">x</p>'},
        ])
        self.assertFalse(resultat.ok)
        self.assertTrue(resultat.propositions[0]["erreurs"])

    def test_sans_plan_rien_a_rediger(self):
        resultat, _ = self.rediger(
            [{"id": "introduction", "contenu": "<p>x</p>"}], t=tour(contexte={}))
        self.assertFalse(resultat.ok)


# ── La définition, et ce qu'elle promet ──────────────────────────────────────


class DefinitionTest(SimpleTestCase):

    def test_sept_outils_et_aucune_ecriture(self):
        noms = [o.nom for o in rapport.DEFINITION.outils(None)]
        self.assertEqual(noms, [
            "lire_plan", "lire_parc", "lire_statistiques", "lire_croisement",
            "lire_batiment", "proposer_plan", "rediger",
        ])

    def test_la_page_est_l_analyse(self):
        from . import registre

        self.assertEqual(rapport.DEFINITION.page, "analyse")
        self.assertIn("analyse", registre.PAGES)
        self.assertIs(registre.DEFINITIONS["rapport_parc"], rapport.DEFINITION)

    def test_l_appartenance_au_groupe_suffit(self):
        """Lire l'instantané ne demande que ce que demande le tableau de bord.
        Enregistrer le plan reste ADMIN, et par un autre chemin."""
        class Autorisation:
            def __init__(self, membre):
                self.membre = membre

            def admin(self):
                return False

            def group(self, _group_id):
                return self.membre

        self.assertTrue(rapport.DEFINITION.autorise(Autorisation(True), 1))
        self.assertFalse(rapport.DEFINITION.autorise(Autorisation(False), 1))

    def test_la_consigne_interdit_les_chiffres_en_toutes_lettres(self):
        self.assertIn("{{parc.effectif}}", rapport.CONSIGNE)
        self.assertIn("AUCUN CHIFFRE", rapport.CONSIGNE)

    def test_le_contexte_dit_ce_que_la_page_affiche(self):
        message = rapport.DEFINITION.message_contexte(tour())
        self.assertIn("412", message)
        self.assertIn("3 section(s)", message)

    def test_le_contexte_dit_aussi_l_absence_de_rapport(self):
        message = rapport.DEFINITION.message_contexte(tour(contexte={}))
        self.assertIn("Aucun rapport n'est produit", message)
        self.assertIn("Aucun plan", message)


class EtiquetteTest(SimpleTestCase):
    """Miroir de `rapport-rendu.etiquetteBatiment` : les deux doivent nommer un
    bâtiment pareil, sans quoi l'agent le nommerait autrement que le document."""

    def test_les_trois_identifiants_joints(self):
        self.assertEqual(
            rapport.etiquette({"id": 1, "identifiants": {
                "id_site": "S1", "id_batiment": "B3", "id_section": "SEC"}}),
            "S1 / B3 / SEC",
        )

    def test_les_vides_sont_sautes(self):
        self.assertEqual(
            rapport.etiquette({"id": 1, "identifiants": {
                "id_site": "S1", "id_batiment": "", "id_section": None}}),
            "S1",
        )

    def test_repli_sur_l_identifiant_interne(self):
        self.assertEqual(rapport.etiquette({"id": 42, "identifiants": {}}), "#42")
