"""Tests de `manage.py purge_temporaires` — sans base ni réseau.

Trois parties :

- les règles de sélection (`purge_temporaires_regles`) : seuils, dates écrites
  en texte, motifs des tables, sélection par catégorie ;
- l'inventaire et la suppression sur disque, sur un répertoire temporaire ;
- la commande elle-même, avec une doublure de `Depot` et des racines disque
  temporaires, comme `thermal_balance/test_purge_command.py` : la simulation
  n'écrit rien, `--appliquer` appelle les suppressions, l'échec d'une
  catégorie n'arrête pas les autres.

Plus un test de cohérence : les noms recopiés dans les règles sont relus dans
les modules qui les produisent (par `ast` et par le texte, sans les importer —
la plupart chargeraient toute l'application).

Depuis `backend/` :

    python run_pure_tests.py pyabcd.management.test_purge_temporaires
    python manage.py test --settings=pyabcd.settings_test pyabcd.management.test_purge_temporaires
"""
import ast
import os
import tempfile
import time
from datetime import date, datetime, timedelta, timezone
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase

from pyabcd.management import purge_temporaires_regles as regles
from pyabcd.management.commands import purge_temporaires

MODULE = 'pyabcd.management.commands.purge_temporaires'
RACINE_PYABCD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

MAINTENANT = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)

UUID_A = '0f8e2c1a-1b2c-4d5e-8f90-123456789abc'
UUID_B = '1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d'
UUID_C = '9f8e7d6c-5b4a-4321-8fed-cba987654321'


def il_y_a(reference=MAINTENANT, **delta):
    return reference - timedelta(**delta)


def table_bat(uuid):
    return regles.PREFIXE_BAT + uuid.replace('-', '_')


def table_rp(uuid):
    return regles.PREFIXE_RP + uuid.replace('-', '_')


# ══ Règles pures ═══════════════════════════════════════════════════════════════

class LireDateTests(SimpleTestCase):
    def test_isoformat_python_avec_fuseau(self):
        # task_store : datetime.now(timezone.utc).isoformat()
        self.assertEqual(
            regles.lire_date('2026-11-26T10:00:00.123456+00:00'),
            datetime(2026, 11, 26, 10, 0, 0, 123456, tzinfo=timezone.utc),
        )

    def test_naif_lu_comme_utc(self):
        # bat_prepare_import / rp_import_session_store : isoformat(timespec='seconds'), naïf
        self.assertEqual(regles.lire_date('2026-11-26T10:00:00'), datetime(2026, 11, 26, 10, tzinfo=timezone.utc))

    def test_separateur_espace_de_postgresql(self):
        # temp_files.created_at TIMESTAMP relu en ::text
        self.assertEqual(
            regles.lire_date('2026-11-26 10:00:00.5'),
            datetime(2026, 11, 26, 10, 0, 0, 500000, tzinfo=timezone.utc),
        )

    def test_suffixe_z(self):
        self.assertEqual(regles.lire_date('2026-11-26T10:00:00Z'), datetime(2026, 11, 26, 10, tzinfo=timezone.utc))

    def test_decalage_court_de_postgresql(self):
        self.assertEqual(regles.lire_date('2026-11-26 10:00:00+00'), datetime(2026, 11, 26, 10, tzinfo=timezone.utc))
        self.assertEqual(regles.lire_date('2026-11-26 11:00:00+01'), datetime(2026, 11, 26, 10, tzinfo=timezone.utc))

    def test_date_seule_non_prise_pour_un_decalage(self):
        # « -26 » final n'est pas un fuseau.
        self.assertEqual(regles.lire_date('2026-11-26'), datetime(2026, 11, 26, tzinfo=timezone.utc))

    def test_objets_datetime_et_date(self):
        self.assertEqual(regles.lire_date(datetime(2026, 1, 1, 8)), datetime(2026, 1, 1, 8, tzinfo=timezone.utc))
        paris = timezone(timedelta(hours=1))
        self.assertEqual(regles.lire_date(datetime(2026, 1, 1, 9, tzinfo=paris)),
                         datetime(2026, 1, 1, 8, tzinfo=timezone.utc))
        self.assertEqual(regles.lire_date(date(2026, 1, 1)), datetime(2026, 1, 1, tzinfo=timezone.utc))

    def test_illisible_rend_none(self):
        for valeur in (None, '', '   ', 'n/a', '26/11/2026', 'infinity', True, 12, 3.5,
                       '0001-01-01T00:00:00+01:00'):
            with self.subTest(valeur=valeur):
                self.assertIsNone(regles.lire_date(valeur))

    def test_derniere_activite(self):
        self.assertEqual(
            regles.derniere_activite('2026-01-01T00:00:00', 'illisible', '2026-03-01T00:00:00', None),
            datetime(2026, 3, 1, tzinfo=timezone.utc),
        )
        self.assertIsNone(regles.derniere_activite(None, ''))


class OutilsTests(SimpleTestCase):
    def test_motif_like_echappe_les_jokers(self):
        self.assertEqual(regles.motif_like('temp_bat_import_'), 'temp\\_bat\\_import\\_%')
        self.assertEqual(regles.motif_like('a%b\\'), 'a\\%b\\\\%')

    def test_par_lots(self):
        self.assertEqual([len(l) for l in regles.par_lots(range(2500))], [1000, 1000, 500])
        self.assertEqual(list(regles.par_lots([])), [])

    def test_echantillon(self):
        self.assertEqual(regles.echantillon(['a', 'b']), 'a, b')
        self.assertEqual(regles.echantillon([str(i) for i in range(7)]), '0, 1, 2, 3, 4, …')

    def test_lister_ne_garde_que_de_quoi_afficher(self):
        selection = regles.Selection()
        for i in range(1000):
            selection.lister('sans_date', str(i))
        self.assertEqual(len(selection.listes['sans_date']), regles.TAILLE_ECHANTILLON + 1)


class DescriptionBaseTests(SimpleTestCase):
    REGLAGES = {
        'ENGINE': 'django.db.backends.postgresql',
        'NAME': 'pyabcd_recette', 'USER': 'lecteur', 'PASSWORD': 'motdepasse-secret',
        'HOST': 'db.recette', 'PORT': '5432',
        'OPTIONS': {'options': '-c search_path=projet_x,public', 'sslpassword': 'autre-secret'},
    }

    def test_liste_blanche_sans_mot_de_passe(self):
        texte = ' · '.join(regles.description_base(self.REGLAGES))
        for attendu in ('hôte db.recette', 'port 5432', 'base pyabcd_recette', 'utilisateur lecteur',
                        'search_path projet_x,public', 'schéma des tables temporaires pyabcd'):
            self.assertIn(attendu, texte)
        self.assertNotIn('motdepasse-secret', texte)
        self.assertNotIn('autre-secret', texte)

    def test_valeurs_absentes(self):
        texte = ' · '.join(regles.description_base({'NAME': 'pyabcd'}))
        self.assertIn('hôte (non renseigné)', texte)
        self.assertIn('search_path non posé', texte)
        self.assertEqual(len(regles.description_base(None)), 6)


class TachesTests(SimpleTestCase):
    def _ligne(self, ident, statut, jours=None, created=None):
        return {
            'id': ident, 'task_id': f't{ident}', 'status': statut,
            'updated_at': il_y_a(days=jours).isoformat() if jours is not None else None,
            'created_at': created,
        }

    def test_selection(self):
        lignes = [
            self._ligne(1, 'SUCCESS', 31),     # terminée, ancienne
            self._ligne(2, 'FAILURE', 29),     # terminée, récente
            self._ligne(3, 'PENDING', 3),      # active, morte
            self._ligne(4, 'STARTED', 1),      # active, vivante
            self._ligne(5, 'PROGRESS', 2.5),   # active, morte
            self._ligne(6, 'success', 40),     # casse normalisée
            self._ligne(7, 'SUCCESS'),         # sans date
            self._ligne(8, 'BIZARRE', 400),    # statut inconnu
        ]
        selection = regles.selectionner_taches(lignes, MAINTENANT, 30)
        self.assertEqual(selection.ids, [1, 3, 5, 6])
        self.assertEqual(selection.comptes, {
            'terminees': 2, 'conservees': 2, 'actives_mortes': 2, 'sans_date': 1, 'statut_inconnu': 1,
        })
        self.assertEqual(selection.libelles[0], 't1')

    def test_updated_at_recent_prime_sur_created_at_ancien(self):
        ligne = {'id': 1, 'status': 'SUCCESS', 'created_at': il_y_a(days=90).isoformat(),
                 'updated_at': il_y_a(days=1).isoformat()}
        self.assertEqual(regles.selectionner_taches([ligne], MAINTENANT, 30).ids, [])

    def test_created_at_seul_suffit(self):
        ligne = {'id': 1, 'status': 'FAILURE', 'created_at': il_y_a(days=90).isoformat(), 'updated_at': ''}
        self.assertEqual(regles.selectionner_taches([ligne], MAINTENANT, 30).ids, [1])


class FichiersTemporairesTests(SimpleTestCase):
    def test_selection(self):
        lignes = [
            {'id': 'a', 'filename': 'x.pdf', 'created_at': il_y_a(hours=25).strftime('%Y-%m-%d %H:%M:%S'),
             'taille': 2048},
            {'id': 'b', 'filename': 'y.pdf', 'created_at': il_y_a(hours=23).strftime('%Y-%m-%d %H:%M:%S'),
             'taille': 10},
            {'id': 'c', 'filename': None, 'created_at': None, 'taille': None},
        ]
        selection = regles.selectionner_fichiers_temporaires(lignes, MAINTENANT, 24)
        self.assertEqual(selection.ids, ['a'])
        self.assertEqual(selection.libelles, ['a (x.pdf)'])
        self.assertEqual(selection.comptes, {'octets': 2048, 'recents': 1, 'sans_date': 1})


class MotifsTablesTests(SimpleTestCase):
    def test_noms_produits_par_le_code(self):
        self.assertTrue(regles.MOTIF_TABLE_BAT.fullmatch(table_bat(UUID_A)))
        self.assertTrue(regles.MOTIF_TABLE_RP.fullmatch(table_rp(UUID_A)))

    def test_noms_refuses(self):
        refuses = [
            table_bat(UUID_A).upper(),
            table_bat(UUID_A) + 'x',
            table_bat(UUID_A) + '_inputs',
            'temp_bat_import_' + UUID_A,                    # tirets non remplacés
            'temp_bat_import_' + UUID_A.replace('-', ''),   # forme hex compacte
            'xtemp_bat_import_' + UUID_A.replace('-', '_'),
            table_rp(UUID_A),                               # autre famille
            'temp_bat_import_0f8e2c1a_1b2c_4d5e_8f90_123456789abc; DROP TABLE usergroup',
            'batgennevilliers1inputs',
            '',
        ]
        for nom in refuses:
            with self.subTest(nom=nom):
                self.assertIsNone(regles.MOTIF_TABLE_BAT.fullmatch(nom))

    def test_nom_table_rp(self):
        self.assertEqual(regles.nom_table_rp(UUID_A, table_rp(UUID_A)), table_rp(UUID_A))
        self.assertEqual(regles.nom_table_rp(UUID_A, None), table_rp(UUID_A))
        self.assertEqual(regles.nom_table_rp(None, table_rp(UUID_A)), table_rp(UUID_A))
        # Deux noms qui se contredisent : on ne touche à rien.
        self.assertIsNone(regles.nom_table_rp(UUID_A, table_rp(UUID_B)))
        self.assertIsNone(regles.nom_table_rp('pas-un-uuid', 'usergroup'))


class BrouillonsTests(SimpleTestCase):
    def _ligne(self, ident, table, jours=None, type_=regles.TYPE_IMPORT_BAT):
        return {
            'id': ident, 'table': table, 'type': type_,
            'created_at': il_y_a(days=jours).replace(tzinfo=None).isoformat(timespec='seconds')
            if jours is not None else None,
        }

    def _selection(self, registre, tables):
        return regles.selectionner_brouillons(
            registre, tables, MAINTENANT, 14, regles.MOTIF_TABLE_BAT, type_attendu=regles.TYPE_IMPORT_BAT,
        )

    def test_ancien_supprime_recent_garde(self):
        selection = self._selection(
            [self._ligne(10, table_bat(UUID_A), 15), self._ligne(11, table_bat(UUID_B), 13)],
            [table_bat(UUID_A), table_bat(UUID_B)],
        )
        self.assertEqual(selection.ids, [regles.Brouillon(table_bat(UUID_A), (10,), True)])
        self.assertEqual(selection.comptes, {'recents': 1})

    def test_table_deja_absente_registre_nettoye(self):
        selection = self._selection([self._ligne(10, table_bat(UUID_A), 30)], [])
        self.assertEqual(selection.ids, [regles.Brouillon(table_bat(UUID_A), (10,), False)])
        self.assertIn('déjà absente', selection.libelles[0])

    def test_une_ligne_sans_date_protege_le_brouillon(self):
        selection = self._selection(
            [self._ligne(10, table_bat(UUID_A), 30), self._ligne(12, table_bat(UUID_A))],
            [table_bat(UUID_A)],
        )
        self.assertEqual(selection.ids, [])
        self.assertEqual(selection.comptes, {'sans_date': 1})

    def test_table_orpheline_listee_jamais_supprimee(self):
        selection = self._selection([], [table_bat(UUID_C), 'temp_bat_import_autre'])
        self.assertEqual(selection.ids, [])
        self.assertEqual(selection.comptes, {'orphelines': 1})
        self.assertEqual(selection.listes['orphelines'], [table_bat(UUID_C)])

    def test_nom_inattendu_et_autre_type(self):
        selection = self._selection(
            [
                self._ligne(10, 'usergroup', 30),
                self._ligne(11, table_bat(UUID_A), 30, type_='autre_import'),
                self._ligne(12, table_bat(UUID_A), 30),
            ],
            [table_bat(UUID_A)],
        )
        self.assertEqual(selection.ids, [])
        self.assertEqual(selection.comptes, {'nom_inattendu': 1, 'autre_type': 1, 'proteges': 1})

    def test_sans_colonne_type(self):
        ligne = self._ligne(10, table_bat(UUID_A), 30, type_=None)
        self.assertEqual(len(self._selection([ligne], [table_bat(UUID_A)]).ids), 1)


class HistoriqueTests(SimpleTestCase):
    def _job(self, ident, etude, genre, statut, jours):
        moment = il_y_a(days=jours)
        return {'id': ident, 'study_id': etude, 'kind': genre, 'status': statut,
                'created_at': moment, 'updated_at': moment}

    def _selection(self, lignes):
        return regles.selectionner_historique(
            lignes, MAINTENANT, 180, cle=lambda l: (l['study_id'], l['kind']), libelle=lambda l: str(l['id']),
        )

    def test_le_plus_recent_de_chaque_serie_est_garde(self):
        selection = self._selection([
            self._job(100, 1, 'environment', 'DONE', 300),
            self._job(101, 1, 'environment', 'ERROR', 200),   # plus récent du genre : gardé
            self._job(102, 1, 'run', 'DONE', 400),            # seul de son genre : gardé
            self._job(103, 2, 'run', 'DONE', 10),
        ])
        self.assertEqual(selection.ids, [100])
        self.assertEqual(selection.comptes, {'plus_recent_garde': 3})

    def test_actifs_jamais_supprimes(self):
        selection = self._selection([
            self._job(1, 1, 'run', 'RUNNING', 400),
            self._job(2, 1, 'run', 'PENDING', 390),
            self._job(3, 1, 'run', 'DONE', 1),
        ])
        self.assertEqual(selection.ids, [])
        self.assertEqual(selection.comptes, {'actifs': 2, 'plus_recent_garde': 1})

    def test_termine_recent_garde(self):
        selection = self._selection([self._job(1, 1, 'run', 'DONE', 100), self._job(2, 1, 'run', 'DONE', 1)])
        self.assertEqual(selection.comptes, {'recents': 1, 'plus_recent_garde': 1})


class AccusesTests(SimpleTestCase):
    ACCUSES = [
        {'id': 1, 'import_id': 'imp-disparu', 'table_name': 'map_disparue'},
        {'id': 2, 'import_id': 'imp-encours', 'table_name': 'map_existante'},
        {'id': 3, 'import_id': 'imp-orph', 'table_name': 'map_hors_registre'},
        {'id': 4, 'import_id': 'imp-vide', 'table_name': None},
    ]

    def test_seuls_les_accuses_d_une_carte_disparue(self):
        selection = regles.selectionner_accuses(
            self.ACCUSES, True, 3, {'map_existante'}, {'map_existante', 'map_hors_registre'},
        )
        self.assertEqual(selection.ids, [1])
        self.assertEqual(selection.comptes, {'carte_existante': 1, 'table_sans_registre': 1, 'nom_inattendu': 1})

    def test_registre_absent_ou_vide_rien_supprime(self):
        for present, lignes in ((False, 0), (True, 0)):
            with self.subTest(present=present):
                selection = regles.selectionner_accuses(self.ACCUSES, present, lignes, set(), set())
                self.assertEqual(selection.ids, [])
                self.assertEqual(selection.comptes, {'non_controles': 4})


# ══ Disque ═════════════════════════════════════════════════════════════════════

ORTHO_ANCIEN = 'a' * 40 + '.jpg'
ORTHO_RECENT = 'b' * 40 + '.jpg'
ORTHO_TMP = 'c' * 40 + '.jpg.4242.tmp'
FRAGMENT = '0' * 32 + '_3.part'
SESSION = '0' * 32 + '.session.json'
SESSION_TMP = '0' * 32 + '.session.json.' + 'f' * 32 + '.tmp'
DOSSIER_RAPPORT = 'd' * 32
FICHIER_RAPPORT = 'e' * 32 + '.json'


class _Disque(SimpleTestCase):
    def setUp(self):
        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        self.base = dossier.name
        self.racine = os.path.join(self.base, 'racine')
        os.mkdir(self.racine)
        self.maintenant = time.time()
        self.limite = regles.limite_epoch(self.maintenant, 7)

    def vieillir(self, chemin, jours):
        moment = self.maintenant - jours * 86400
        os.utime(chemin, (moment, moment))

    def fichier(self, nom, jours, dossier=None):
        chemin = os.path.join(dossier or self.racine, nom)
        with open(chemin, 'wb') as flux:
            flux.write(b'x' * 10)
        self.vieillir(chemin, jours)
        return chemin

    def lien(self, cible, nom, dossier=None):
        chemin = os.path.join(dossier or self.racine, nom)
        try:
            os.symlink(cible, chemin)
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("liens symboliques indisponibles sur ce système")
        return chemin


class FichiersPlatsTests(_Disque):
    def test_inventaire(self):
        self.fichier(ORTHO_ANCIEN, 10)
        self.fichier(ORTHO_RECENT, 1)
        self.fichier(ORTHO_TMP, 8)
        self.fichier('notes.txt', 30)
        os.mkdir(os.path.join(self.racine, 'sous-dossier'))
        selection = regles.inventorier_fichiers(self.racine, regles.MOTIFS_ORTHO, self.limite)
        self.assertEqual(sorted(selection.ids), sorted([ORTHO_ANCIEN, ORTHO_TMP]))
        self.assertEqual(selection.comptes['recents'], 1)
        self.assertEqual(selection.comptes['inconnus'], 1)
        self.assertEqual(selection.comptes['autres'], 1)
        self.assertEqual(selection.comptes['octets'], 20)

    def test_motifs_des_fragments(self):
        for nom in (FRAGMENT, SESSION, SESSION_TMP):
            self.fichier(nom, 10)
        self.fichier('0' * 31 + '_3.part', 10)
        selection = regles.inventorier_fichiers(self.racine, regles.MOTIFS_FRAGMENTS, self.limite)
        self.assertEqual(sorted(selection.ids), sorted([FRAGMENT, SESSION, SESSION_TMP]))
        self.assertEqual(selection.comptes['inconnus'], 1)

    def test_suppression_reverifie_chaque_fichier(self):
        ancien = self.fichier(ORTHO_ANCIEN, 10)
        rajeuni = self.fichier(ORTHO_TMP, 10)
        selection = regles.inventorier_fichiers(self.racine, regles.MOTIFS_ORTHO, self.limite)
        self.vieillir(rajeuni, 0)   # réécrit entre l'inventaire et la suppression
        resultat = regles.supprimer_fichiers(
            self.racine, selection.ids + ['../' + ORTHO_ANCIEN, 'notes.txt'], regles.MOTIFS_ORTHO, self.limite,
        )
        self.assertFalse(os.path.exists(ancien))
        self.assertTrue(os.path.exists(rajeuni))
        self.assertEqual(resultat.supprimes, 1)
        self.assertEqual(resultat.rajeunis, [ORTHO_TMP])
        self.assertEqual([nom for nom, _ in resultat.echecs], ['../' + ORTHO_ANCIEN, 'notes.txt'])

    def test_lien_jamais_suivi(self):
        dehors = os.path.join(self.base, 'precieux')
        os.mkdir(dehors)
        cible = self.fichier(ORTHO_ANCIEN, 30, dossier=dehors)
        self.lien(cible, ORTHO_RECENT)
        selection = regles.inventorier_fichiers(self.racine, regles.MOTIFS_ORTHO, self.limite)
        self.assertEqual(selection.ids, [])
        self.assertEqual(selection.comptes, {'liens': 1})
        # Même désigné à la main, le lien n'est pas un fichier ordinaire : rien ne part.
        resultat = regles.supprimer_fichiers(self.racine, [ORTHO_RECENT], regles.MOTIFS_ORTHO, self.limite + 10 ** 9)
        self.assertEqual(resultat.supprimes, 0)
        self.assertTrue(os.path.exists(cible))

    def test_racine_lien_refusee(self):
        lien = self.lien(self.racine, 'raccourci', dossier=self.base)
        with self.assertRaises(regles.RacineRefusee):
            regles.inventorier_fichiers(lien, regles.MOTIFS_ORTHO, self.limite)

    def test_racine_relative_refusee(self):
        with self.assertRaises(regles.RacineRefusee):
            regles.inventorier_fichiers('tmp/ortho', regles.MOTIFS_ORTHO, self.limite)

    def test_racine_absente(self):
        absente = os.path.join(self.base, 'jamais-cree')
        selection = regles.inventorier_fichiers(absente, regles.MOTIFS_ORTHO, self.limite)
        self.assertEqual(selection.ids, [])
        self.assertEqual(len(selection.remarques), 1)
        self.assertEqual(regles.supprimer_fichiers(absente, [ORTHO_ANCIEN], regles.MOTIFS_ORTHO, self.limite).supprimes, 0)


class RapportsTests(_Disque):
    def dossier(self, nom, jours_fichiers, jours_dossier=None):
        chemin = os.path.join(self.racine, nom)
        os.mkdir(chemin)
        for rang, jours in enumerate(jours_fichiers):
            self.fichier(str(rang) * 32 + '.json', jours, dossier=chemin)
        self.vieillir(chemin, jours_dossier if jours_dossier is not None else max(jours_fichiers, default=0))
        return chemin

    def test_inventaire_et_suppression(self):
        ancien = self.dossier(DOSSIER_RAPPORT, [10, 9])
        recent = self.dossier('1' * 32, [10, 1])
        atypique = self.dossier('2' * 32, [10])
        os.mkdir(os.path.join(atypique, 'sous'))
        self.vieillir(atypique, 10)
        self.dossier('pas-un-import', [10])
        self.fichier(FICHIER_RAPPORT, 10)   # fichier à la racine : inattendu
        selection = regles.inventorier_rapports(self.racine, self.limite)
        self.assertEqual(selection.ids, [DOSSIER_RAPPORT])
        self.assertEqual(selection.comptes, {'recents': 1, 'dossiers_atypiques': 1, 'inconnus': 2})

        resultat = regles.supprimer_rapports(self.racine, selection.ids, self.limite)
        self.assertEqual(resultat.supprimes, 1)
        self.assertFalse(os.path.exists(ancien))
        self.assertTrue(os.path.exists(recent))
        self.assertTrue(os.path.exists(atypique))

    def test_dossier_rajeuni_laisse(self):
        chemin = self.dossier(DOSSIER_RAPPORT, [10])
        selection = regles.inventorier_rapports(self.racine, self.limite)
        self.fichier('9' * 32 + '.json', 0, dossier=chemin)   # nouveau résumé entre-temps
        resultat = regles.supprimer_rapports(self.racine, selection.ids, self.limite)
        self.assertEqual(resultat.supprimes, 0)
        self.assertEqual(resultat.rajeunis, [DOSSIER_RAPPORT])
        self.assertTrue(os.path.exists(chemin))

    def test_lien_vers_un_dossier_jamais_suivi(self):
        dehors = os.path.join(self.base, 'precieux')
        os.mkdir(dehors)
        cible = self.fichier(FICHIER_RAPPORT, 30, dossier=dehors)
        self.lien(dehors, DOSSIER_RAPPORT)
        selection = regles.inventorier_rapports(self.racine, self.limite)
        self.assertEqual(selection.ids, [])
        self.assertEqual(selection.comptes, {'liens': 1})
        resultat = regles.supprimer_rapports(self.racine, [DOSSIER_RAPPORT], self.limite + 10 ** 9)
        self.assertEqual(resultat.supprimes, 0)
        self.assertTrue(os.path.exists(cible))


# ══ Commande ═══════════════════════════════════════════════════════════════════

REGLAGES = {
    'NAME': 'pyabcd_test', 'USER': 'operateur', 'PASSWORD': 'motdepasse-secret',
    'HOST': 'db-test', 'PORT': '5432', 'OPTIONS': {'options': '-c search_path=schema_x,public'},
}


class DepotFactice:
    """Base en mémoire. Chaque écriture est consignée dans `ecritures` ;
    une table ou un genre de `en_echec` lève à la lecture (ou au DROP)."""

    def __init__(self, tables=None, schema=(), historique=None, en_echec=()):
        self.tables = tables or {}          # nom -> {'colonnes': set, 'lignes': [dict]}
        self.schema = list(schema)          # noms visibles dans pg_tables
        self.historique = historique or {}  # genre -> lignes
        self.en_echec = set(en_echec)
        self.ecritures = []

    def _panne(self, nom):
        if nom in self.en_echec:
            raise RuntimeError(f"panne simulée sur {nom}")

    def limiter_attente_verrous(self):
        pass

    def colonnes(self, table):
        self._panne(table)
        return set(self.tables.get(table, {}).get('colonnes', ()))

    def tables_prefixees(self, prefixe):
        return [t for t in self.schema if t.startswith(prefixe)]

    def lire(self, table, voulues, presentes, textes=()):
        return [{c: (l.get(c) if c in presentes else None) for c in voulues} for l in self.tables[table]['lignes']]

    def lire_fichiers_temporaires(self, presentes):
        return [dict(l) for l in self.tables[regles.TABLE_FICHIERS]['lignes']]

    def valeurs_distinctes(self, table, colonne):
        return {l[colonne] for l in self.tables[table]['lignes'] if l.get(colonne) is not None}

    def compter_lignes(self, table):
        return len(self.tables[table]['lignes'])

    def supprimer_ids(self, table, ids):
        self.ecritures.append(('delete', table, tuple(ids)))
        return len(ids)

    def supprimer_table_brouillon(self, table, motif):
        self._panne(table)
        self.ecritures.append(('drop', table))

    def historique_present(self, genre):
        self._panne(genre)
        return genre in self.historique

    def lire_historique(self, genre):
        return list(self.historique[genre])

    def supprimer_historique(self, genre, ids):
        self.ecritures.append(('historique', genre, tuple(ids)))
        return len(ids)


def jeu_complet(en_echec=()):
    """Une base où chaque catégorie a exactement un élément à supprimer
    (deux pour les tâches), et de quoi vérifier ce qui doit rester."""
    maintenant = datetime.now(timezone.utc)

    def jours(n):
        return (maintenant - timedelta(days=n)).isoformat()

    def naif(n):
        return (maintenant - timedelta(days=n)).replace(tzinfo=None).isoformat(timespec='seconds')

    tables = {
        regles.TABLE_TACHES: {
            'colonnes': {'id', 'task_id', 'status', 'created_at', 'updated_at', 'result'},
            'lignes': [
                {'id': 1, 'task_id': 't1', 'status': 'SUCCESS', 'created_at': jours(40), 'updated_at': jours(40)},
                {'id': 2, 'task_id': 't2', 'status': 'SUCCESS', 'created_at': jours(1), 'updated_at': jours(1)},
                {'id': 3, 'task_id': 't3', 'status': 'PENDING', 'created_at': jours(3), 'updated_at': jours(3)},
                {'id': 4, 'task_id': 't4', 'status': 'SUCCESS', 'created_at': None, 'updated_at': ''},
            ],
        },
        regles.TABLE_FICHIERS: {
            'colonnes': {'id', 'filename', 'content', 'content_type', 'created_at'},
            'lignes': [
                {'id': 'f-ancien', 'filename': 'a.pdf', 'created_at': naif(2), 'taille': 100},
                {'id': 'f-recent', 'filename': 'b.pdf',
                 'created_at': (maintenant - timedelta(hours=1)).replace(tzinfo=None).isoformat(), 'taille': 5},
            ],
        },
        regles.TABLE_REGISTRE_BAT: {
            'colonnes': {'id', 'basename', 'owner_email', 'type', 'created_at'},
            'lignes': [
                {'id': 10, 'basename': table_bat(UUID_A), 'type': 'bat_import', 'created_at': naif(20)},
                {'id': 11, 'basename': table_bat(UUID_B), 'type': 'bat_import', 'created_at': naif(2)},
            ],
        },
        regles.TABLE_REGISTRE_RP: {
            'colonnes': {'id', 'session_id', 'temp_table', 'created_at', 'user_email'},
            'lignes': [
                {'id': 20, 'session_id': UUID_C, 'temp_table': table_rp(UUID_C), 'created_at': naif(30)},
            ],
        },
        regles.TABLE_ACCUSES: {
            'colonnes': {'id', 'import_id', 'table_name', 'paquet'},
            'lignes': [
                {'id': 30, 'import_id': 'imp-1', 'table_name': 'map_disparue'},
                {'id': 31, 'import_id': 'imp-2', 'table_name': 'map_existante'},
            ],
        },
        regles.TABLE_REGISTRE_CARTES: {
            'colonnes': {'id', 'name', 'name_table'},
            'lignes': [{'id': 1, 'name': 'Existante', 'name_table': 'map_existante'}],
        },
    }
    schema = [table_bat(UUID_A), table_bat(UUID_B), table_bat(UUID_C), table_rp(UUID_C), 'map_existante']

    def moment(n):
        return maintenant - timedelta(days=n)

    historique = {
        'jobs': [
            {'id': 100, 'study_id': 1, 'kind': 'environment', 'status': 'DONE',
             'created_at': moment(200), 'updated_at': moment(200)},
            {'id': 101, 'study_id': 1, 'kind': 'environment', 'status': 'DONE',
             'created_at': moment(190), 'updated_at': moment(190)},
            {'id': 102, 'study_id': 1, 'kind': 'run', 'status': 'DONE',
             'created_at': moment(200), 'updated_at': moment(200)},
        ],
        'parc': [
            {'id': 200, 'group_id': 5, 'status': 'ERROR', 'created_at': moment(400), 'updated_at': moment(400)},
            {'id': 201, 'group_id': 5, 'status': 'DONE', 'created_at': moment(1), 'updated_at': moment(1)},
        ],
    }
    return DepotFactice(tables, schema, historique, en_echec)


class CommandeTests(SimpleTestCase):
    def setUp(self):
        # Les échecs provoqués exprès sont journalisés avec leur trace : silence.
        journal = mock.patch(f'{MODULE}.logger')
        journal.start()
        self.addCleanup(journal.stop)

        dossier = tempfile.TemporaryDirectory()
        self.addCleanup(dossier.cleanup)
        maintenant = time.time()

        def vieux(chemin, jours=10):
            os.utime(chemin, (maintenant - jours * 86400,) * 2)

        def ecrire(chemin, jours):
            with open(chemin, 'wb') as flux:
                flux.write(b'x')
            vieux(chemin, jours)
            return chemin

        self.racines = {cle: os.path.join(dossier.name, cle) for cle in ('ortho', 'fragments', 'rapports')}
        for chemin in self.racines.values():
            os.mkdir(chemin)
        self.ortho_ancien = ecrire(os.path.join(self.racines['ortho'], ORTHO_ANCIEN), 10)
        self.ortho_recent = ecrire(os.path.join(self.racines['ortho'], ORTHO_RECENT), 1)
        self.fragment = ecrire(os.path.join(self.racines['fragments'], FRAGMENT), 10)
        self.rapport = os.path.join(self.racines['rapports'], DOSSIER_RAPPORT)
        os.mkdir(self.rapport)
        ecrire(os.path.join(self.rapport, FICHIER_RAPPORT), 10)
        vieux(self.rapport)

    def lancer(self, *args, depot, racines=None, **kwargs):
        racines = racines or self.racines
        sortie, erreurs = StringIO(), StringIO()
        with mock.patch(f'{MODULE}.Depot', return_value=depot), \
                mock.patch(f'{MODULE}.transaction') as transaction, \
                mock.patch(f'{MODULE}._reglages_base', return_value=dict(REGLAGES)), \
                mock.patch(f'{MODULE}.racine_ortho', side_effect=lambda: racines['ortho']), \
                mock.patch(f'{MODULE}.racine_fragments', side_effect=lambda: racines['fragments']), \
                mock.patch(f'{MODULE}.racine_rapports', side_effect=lambda: racines['rapports']):
            # Un MagicMock rend un __exit__ « vrai », qui avalerait l'exception.
            transaction.atomic.return_value.__exit__.return_value = False
            try:
                call_command(purge_temporaires.Command(), *args, stdout=sortie, stderr=erreurs, **kwargs)
                echec = None
            except CommandError as exc:
                echec = exc
        return sortie.getvalue(), erreurs.getvalue(), echec

    def test_simulation_n_ecrit_rien(self):
        depot = jeu_complet()
        sortie, erreurs, echec = self.lancer(depot=depot)
        self.assertIsNone(echec, erreurs)
        self.assertEqual(depot.ecritures, [])
        for chemin in (self.ortho_ancien, self.ortho_recent, self.fragment, self.rapport):
            self.assertTrue(os.path.exists(chemin))
        self.assertIn("SIMULATION — rien ne sera écrit", sortie.splitlines()[0])
        self.assertIn("Simulation : 11 élément(s) à supprimer", sortie)
        self.assertIn("Tâches asynchrones (async_user_tasks) : 2 à supprimer", sortie)
        self.assertIn(table_bat(UUID_C), sortie)   # orpheline listée

    def test_en_tete_base_et_repertoires_sans_mot_de_passe(self):
        sortie, _erreurs, _echec = self.lancer(depot=jeu_complet())
        lignes = sortie.splitlines()
        self.assertTrue(lignes[1].startswith("Base visée : "))
        for attendu in ('hôte db-test', 'port 5432', 'base pyabcd_test', 'utilisateur operateur',
                        'search_path schema_x,public'):
            self.assertIn(attendu, lignes[1])
        self.assertNotIn('motdepasse-secret', sortie)
        for chemin in self.racines.values():
            self.assertIn(chemin, sortie)

    def test_appliquer_supprime(self):
        depot = jeu_complet()
        sortie, erreurs, echec = self.lancer('--appliquer', depot=depot)
        self.assertIsNone(echec, erreurs)
        self.assertIn("APPLICATION", sortie.splitlines()[0])
        self.assertEqual(depot.ecritures, [
            ('delete', regles.TABLE_TACHES, (1, 3)),
            ('delete', regles.TABLE_FICHIERS, ('f-ancien',)),
            ('drop', table_bat(UUID_A)),
            ('delete', regles.TABLE_REGISTRE_BAT, (10,)),
            ('drop', table_rp(UUID_C)),
            ('delete', regles.TABLE_REGISTRE_RP, (20,)),
            ('historique', 'jobs', (100,)),
            ('historique', 'parc', (200,)),
            ('delete', regles.TABLE_ACCUSES, (30,)),
        ])
        self.assertNotIn(('drop', table_bat(UUID_C)), depot.ecritures)   # orpheline : jamais
        self.assertFalse(os.path.exists(self.ortho_ancien))
        self.assertFalse(os.path.exists(self.fragment))
        self.assertFalse(os.path.exists(self.rapport))
        self.assertTrue(os.path.exists(self.ortho_recent))
        self.assertIn("Bilan : 11 élément(s) supprimé(s) sur 11", sortie)

    def test_echec_d_une_categorie_n_arrete_pas_les_autres(self):
        depot = jeu_complet(en_echec={regles.TABLE_TACHES})
        sortie, erreurs, echec = self.lancer('--appliquer', depot=depot)
        self.assertIsNotNone(echec)
        self.assertIn("ÉCHEC", erreurs)
        self.assertNotIn(('delete', regles.TABLE_TACHES, (1, 3)), depot.ecritures)
        self.assertIn(('delete', regles.TABLE_FICHIERS, ('f-ancien',)), depot.ecritures)
        self.assertIn(('historique', 'parc', (200,)), depot.ecritures)
        self.assertFalse(os.path.exists(self.ortho_ancien))
        self.assertIn("catégories en échec : taches", sortie)

    def test_echec_d_un_brouillon_garde_son_registre(self):
        depot = jeu_complet(en_echec={table_bat(UUID_A)})
        _sortie, erreurs, echec = self.lancer('--appliquer', depot=depot)
        self.assertIsNotNone(echec)
        self.assertIn(table_bat(UUID_A), erreurs)
        self.assertNotIn(('delete', regles.TABLE_REGISTRE_BAT, (10,)), depot.ecritures)
        self.assertIn(('drop', table_rp(UUID_C)), depot.ecritures)

    def test_racine_introuvable_n_arrete_que_sa_categorie(self):
        depot = jeu_complet()
        sortie, erreurs, echec = self.lancer('--appliquer', depot=depot, racines=dict(self.racines, ortho=None))
        # racine None : refusée (non absolue), sa catégorie échoue, les autres passent.
        self.assertIsNotNone(echec)
        self.assertIn("Cache des orthophotos (disque) : ÉCHEC", erreurs)
        self.assertFalse(os.path.exists(self.fragment))
        self.assertTrue(os.path.exists(self.ortho_ancien))
        self.assertIn("catégories en échec : cache_ortho", sortie)

    def test_import_de_racine_en_echec(self):
        depot = jeu_complet()
        sortie = StringIO()
        with mock.patch(f'{MODULE}.Depot', return_value=depot), \
                mock.patch(f'{MODULE}.transaction') as transaction, \
                mock.patch(f'{MODULE}._reglages_base', return_value={}), \
                mock.patch(f'{MODULE}.racine_ortho', side_effect=ImportError("trimesh")), \
                mock.patch(f'{MODULE}.racine_fragments', return_value=self.racines['fragments']), \
                mock.patch(f'{MODULE}.racine_rapports', return_value=self.racines['rapports']):
            transaction.atomic.return_value.__exit__.return_value = False
            with self.assertRaises(CommandError):
                call_command(purge_temporaires.Command(), stdout=sortie, stderr=StringIO())
        self.assertIn("orthophotos : introuvable (ImportError : trimesh)", sortie.getvalue())

    def test_base_neuve(self):
        absentes = {cle: os.path.join(chemin, 'absent') for cle, chemin in self.racines.items()}
        sortie, erreurs, echec = self.lancer('--appliquer', depot=DepotFactice(), racines=absentes)
        self.assertIsNone(echec, erreurs)
        self.assertIn("table async_user_tasks absente", sortie)
        self.assertIn("table tb_job absente", sortie)
        self.assertIn("Bilan : 0 élément(s) supprimé(s) sur 0", sortie)

    def test_seuils_invalides(self):
        # Refusés avant toute lecture : par argparse en ligne de commande, par
        # `handle` quand `call_command` reçoit le seuil en argument nommé.
        for args, kwargs in ((('--fichiers-heures', '0'), {}), (('--cache-jours', 'sept'), {}),
                             ((), {'taches_jours': 0}), ((), {'historique_jours': -3})):
            with self.subTest(args=args, kwargs=kwargs):
                sortie = StringIO()
                with mock.patch(f'{MODULE}.Depot') as depot:
                    with self.assertRaises(CommandError):
                        call_command(purge_temporaires.Command(), *args, stdout=sortie, stderr=StringIO(), **kwargs)
                depot.assert_not_called()
                self.assertEqual(sortie.getvalue(), '')


# ══ Cohérence avec les modules producteurs ═════════════════════════════════════

def _source(chemin_relatif):
    with open(os.path.join(RACINE_PYABCD, *chemin_relatif.split('/')), encoding='utf-8') as flux:
        return flux.read()


def _constante(chemin_relatif, nom, classe=None):
    """Valeur littérale de `nom`, au niveau du module ou de la classe `classe`."""
    arbre = ast.parse(_source(chemin_relatif))
    corps = arbre.body
    if classe is not None:
        corps = next(n for n in arbre.body if isinstance(n, ast.ClassDef) and n.name == classe).body
    for noeud in corps:
        if isinstance(noeud, ast.Assign):
            for cible in noeud.targets:
                if isinstance(cible, ast.Name) and cible.id == nom:
                    return ast.literal_eval(noeud.value)
    raise AssertionError(f"{nom} introuvable dans {chemin_relatif}")


class CoherenceTests(SimpleTestCase):
    """Échoue si un module producteur change de convention : mettre alors à
    jour `purge_temporaires_regles.py`, jamais ce test seul."""

    def test_tables(self):
        attendus = (
            ('api/v1/Database/BDD.py', 'mainscheme', regles.SCHEMA),
            ('api/v1/Utils/temp_file_store.py', 'SCHEME', regles.SCHEMA),
            ('api/v1/Utils/temp_file_store.py', 'TABLE', regles.TABLE_FICHIERS),
            ('api/v1/endpoints/async_dispatch/task_store.py', '_TABLE', regles.TABLE_TACHES),
            ('api/v1/Utils/identifiants.py', 'user_import_base_name', regles.TABLE_REGISTRE_BAT),
            ('api/v1/endpoints/real_performances/rp_import_session_store.py', 'SESSION_TABLE',
             regles.TABLE_REGISTRE_RP),
            ('api/v1/endpoints/maps/map_registre.py', 'TABLE_RECUS', regles.TABLE_ACCUSES),
        )
        for chemin, nom, valeur in attendus:
            with self.subTest(chemin=chemin, nom=nom):
                self.assertEqual(_constante(chemin, nom), valeur)

    def test_statuts_de_l_historique(self):
        for classe in ('ThermalJob', 'ThermalParcRun'):
            with self.subTest(classe=classe):
                terminaux = {_constante('models/__init__.py', s, classe) for s in ('DONE', 'ERROR')}
                actifs = {_constante('models/__init__.py', s, classe) for s in ('PENDING', 'RUNNING')}
                self.assertEqual(terminaux, set(regles.STATUTS_HISTORIQUE_TERMINAUX))
                self.assertFalse(actifs & regles.STATUTS_HISTORIQUE_TERMINAUX)

    def test_statuts_des_taches(self):
        source = _source('api/v1/endpoints/async_dispatch/task_store.py')
        for statut in ('PENDING', 'STARTED', 'SUCCESS', 'FAILURE'):
            self.assertIn(f"'{statut}'", source)
        self.assertIn("'PROGRESS'", _source('api/v1/tasks/async_batch_request_task.py'))
        self.assertEqual(
            {'PENDING', 'STARTED', 'PROGRESS', 'SUCCESS', 'FAILURE'},
            regles.STATUTS_TACHE_ACTIFS | regles.STATUTS_TACHE_TERMINAUX,
        )

    def test_noms_des_tables_de_brouillon(self):
        for chemin, prefixe in (('api/v1/endpoints/buildings/bat_prepare_import.py', 'temp_bat_import_'),
                                ('api/v1/endpoints/real_performances/rp_import_prepare.py', 'temp_rp_import_')):
            with self.subTest(chemin=chemin):
                source = _source(chemin)
                self.assertIn("session_id = str(uuid.uuid4())", source)
                self.assertIn(f"f\"{prefixe}{{session_id.replace('-', '_')}}\"", source)

    def test_noms_des_fichiers(self):
        services = _source('thermal_balance/services.py')
        self.assertIn("hashlib.sha1(", services)
        self.assertIn("f'{key}.jpg'", services)
        self.assertIn("f'{path}.{os.getpid()}.tmp'", services)

        fragments = _source('api/v1/documents/chunked_upload.py')
        for motif in ('f"{session_id}.session.json"', 'f"{session_id}_{chunk_index}.part"',
                      'f"{chemin}.{uuid.uuid4().hex}.tmp"', 'session_id = uuid.uuid4().hex'):
            self.assertIn(motif, fragments)

        rapports = _source('api/v1/documents/rapport_import.py')
        for motif in ('f"{uuid.uuid4().hex}.json"', 'provisoire = f"{chemin}.tmp"',
                      '_IMPORT_ID = re.compile(r"[0-9a-f]{32}")'):
            self.assertIn(motif, rapports)
