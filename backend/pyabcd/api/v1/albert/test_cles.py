"""
Tests de la clé Albert personnelle — sans base, sans réseau.

La clé vit dans le navigateur et n'arrive qu'avec la requête. Le transport est
remplacé par la fausse `requests.Session` de `test_albert`. Ce qui se paie cher en
production, et qu'on vérifie donc ici :

1. sans clé, c'est celle de l'application ; avec une clé, chaque appel part avec
   elle, et un refus ne bascule jamais sur celle de l'application ;
2. la clé quitte la requête dès l'entrée, ne lui survit pas, et suit une tâche de
   fond sans être écrite nulle part ;
3. une clé refusée se distingue d'une panne d'Albert ;
4. le catalogue des modèles d'une clé ne sert pas à une autre ;
5. la clé en clair ne paraît ni dans un journal, ni dans une exception, ni dans
   une réponse.
"""

import importlib
import json
from types import SimpleNamespace
from unittest import mock

import requests
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, override_settings
from rest_framework.test import APIRequestFactory, force_authenticate

from ....cle_albert import (
    ENTETE_CLE,
    LONGUEUR_MAX,
    CleAlbertMiddleware,
    cle_de_la_requete,
    cle_pour_la_requete,
)
from . import catalog, cles
from . import client as module_client
from .client import AlbertClient, portee_de_cle
from .errors import (
    AlbertAuthError,
    AlbertBusy,
    AlbertDisabled,
    AlbertError,
    AlbertNetworkError,
    AlbertNotConfigured,
    AlbertRateLimited,
    AlbertRequestError,
    AlbertTimeout,
)
from .test_albert import FakeResponse, FakeSession

ACTIVE = dict(
    ALBERT_ENABLED=True,
    ALBERT_API_KEY="cle-du-serveur",
    ALBERT_ALLOW_USER_KEY=True,
    ALBERT_MAX_RETRIES=0,
)

CLE = "cle-personnelle-0123456789-fin7"
AUTRE_CLE = "autre-cle-personnelle-9876-zzzz"
EMAIL = "Agent.Public@Exemple.GOUV.fr"

ENTETE_PERSONNEL = f"Bearer {CLE}"
ENTETE_SERVEUR = "Bearer cle-du-serveur"

MAL_FORMEES = ("trop courte", "avec des espaces dedans 123", "accentué-" * 3,
               "x" * (LONGUEUR_MAX + 1))


def _catalogue(*ids):
    return FakeResponse(200, {"data": [{"id": i, "type": "text-generation"} for i in ids]})


def _entete(session, rang=0):
    return session.calls[rang]["headers"]["Authorization"]


def _module_ou_saut(test, nom):
    """`run_pure_tests.py` n'installe pas toutes les dépendances des endpoints."""
    try:
        return importlib.import_module(nom)
    except ImportError as exc:
        test.skipTest(f"{nom} non importable ici : {exc}")


# ----------------------------------------------------------------------
# 1. client_pour
# ----------------------------------------------------------------------

@override_settings(**ACTIVE)
class ClientPourTests(SimpleTestCase):
    def _appel(self, cle=None, email=EMAIL, **kwargs):
        session = FakeSession([FakeResponse(200, {})])
        with cle_pour_la_requete(cle):
            client = cles.client_pour(email, session=session, **kwargs)
        client.whoami()
        return client, session

    def test_cle_de_la_requete_employee(self):
        client, session = self._appel(CLE)
        self.assertEqual(_entete(session), ENTETE_PERSONNEL)
        self.assertTrue(client.cle_personnelle)
        self.assertEqual(client.user_email, EMAIL)

    def test_sans_cle_repli_sur_celle_du_serveur(self):
        client, session = self._appel()
        self.assertEqual(_entete(session), ENTETE_SERVEUR)
        self.assertFalse(client.cle_personnelle)
        self.assertEqual(client.user_email, EMAIL)

    @override_settings(ALBERT_API_KEY="")
    def test_la_cle_personnelle_suffit_sans_cle_du_serveur(self):
        _, session = self._appel(CLE)
        self.assertEqual(_entete(session), ENTETE_PERSONNEL)

    @override_settings(ALBERT_API_KEY="")
    def test_ni_cle_personnelle_ni_cle_du_serveur(self):
        with self.assertRaises(AlbertNotConfigured):
            self._appel()

    @override_settings(ALBERT_ALLOW_USER_KEY=False)
    def test_reglage_a_faux_ignore_la_cle_de_la_requete(self):
        client, session = self._appel(CLE)
        self.assertEqual(_entete(session), ENTETE_SERVEUR)
        self.assertFalse(client.cle_personnelle)

    @override_settings(ALBERT_ENABLED=False)
    def test_albert_coupe(self):
        with self.assertRaises(AlbertDisabled):
            self._appel(CLE)

    def test_cle_explicite_prioritaire(self):
        _, session = self._appel(CLE, api_key=AUTRE_CLE)
        self.assertEqual(_entete(session), f"Bearer {AUTRE_CLE}")

    def test_cle_refusee_ne_bascule_pas_sur_celle_du_serveur(self):
        session = FakeSession([FakeResponse(401, {"detail": "Invalid API key."})])
        with cle_pour_la_requete(CLE):
            client = cles.client_pour(EMAIL, session=session)
        with self.assertRaises(AlbertAuthError) as ctx:
            client.whoami()
        self.assertEqual(len(session.calls), 1)
        self.assertEqual(_entete(session), ENTETE_PERSONNEL)
        self.assertEqual(ctx.exception.http_status, 400)
        charge = ctx.exception.as_payload()
        self.assertEqual(charge["error"], "ALBERT_INVALID_KEY")
        self.assertIn("Mes paramètres", charge["message"])
        self.assertIn("personnelle", charge["detail"])

    def test_jumeau_garde_la_cle_hors_de_la_requete(self):
        """Il sert aux fils de l'extraction, où la clé de la requête n'est pas lisible."""
        with cle_pour_la_requete(CLE):
            client = cles.client_pour(EMAIL)
        jumeau = client.jumeau()
        self.assertIsNot(jumeau._session, client._session)
        self.assertEqual(jumeau._headers(), client._headers())
        self.assertEqual(jumeau.user_email, EMAIL)
        self.assertEqual(jumeau.portee_cache, client.portee_cache)
        self.assertTrue(jumeau.cle_personnelle)

    def test_jumeau_de_la_cle_du_serveur_reste_sur_le_serveur(self):
        jumeau = cles.client_pour(EMAIL).jumeau()
        self.assertFalse(jumeau.cle_personnelle)
        self.assertEqual(jumeau.portee_cache, "")


# ----------------------------------------------------------------------
# 2. La clé entre par le middleware, et n'y reste pas
# ----------------------------------------------------------------------

@override_settings(**ACTIVE)
class MiddlewareTests(SimpleTestCase):
    def _traverser(self, valeur=CLE, effet=None):
        vu = {}

        def vue(requete):
            vu["cle"] = cle_de_la_requete()
            vu["meta"] = dict(requete.META)
            vu["entetes_en_cache"] = "headers" in requete.__dict__
            if effet:
                raise effet
            return "reponse"

        meta = {"HTTP_AUTHORIZATION": "Bearer jeton"}
        if valeur is not None:
            meta["HTTP_X_ALBERT_KEY"] = valeur
        requete = SimpleNamespace(META=meta, headers={ENTETE_CLE: valeur})
        return CleAlbertMiddleware(vue)(requete), vu, requete

    def test_la_cle_quitte_la_requete_et_reste_lisible_par_la_vue(self):
        reponse, vu, requete = self._traverser()
        self.assertEqual(reponse, "reponse")
        self.assertEqual(vu["cle"], CLE)
        self.assertNotIn(CLE, repr(vu["meta"]))
        self.assertFalse(vu["entetes_en_cache"])
        self.assertEqual(requete.META, {"HTTP_AUTHORIZATION": "Bearer jeton"})

    def test_espaces_autour_de_la_cle_retires(self):
        _, vu, _ = self._traverser(f"  {CLE} ")
        self.assertEqual(vu["cle"], CLE)

    def test_oubliee_apres_la_requete(self):
        self._traverser()
        self.assertIsNone(cle_de_la_requete())

    def test_oubliee_apres_une_erreur(self):
        with self.assertRaises(ValueError):
            self._traverser(effet=ValueError("panne"))
        self.assertIsNone(cle_de_la_requete())

    def test_sans_en_tete(self):
        for valeur in (None, "", "   "):
            with self.subTest(valeur=valeur):
                _, vu, _ = self._traverser(valeur)
                self.assertIsNone(vu["cle"])

    def test_cle_mal_formee_refusee_sans_appeler_la_vue_ni_la_recopier(self):
        for valeur in MAL_FORMEES:
            with self.subTest(valeur=valeur[:20]):
                reponse, vu, _ = self._traverser(valeur)
                self.assertEqual(vu, {})
                self.assertEqual(reponse.status_code, 400)
                corps = reponse.content.decode("utf-8")
                self.assertEqual(json.loads(corps)["error"], "ALBERT_INVALID_KEY")
                self.assertNotIn(valeur, corps)

    @override_settings(ALBERT_ALLOW_USER_KEY=False)
    def test_reglage_a_faux_la_cle_est_retiree_et_ignoree(self):
        for valeur in (CLE, "mal formée"):
            with self.subTest(valeur=valeur):
                reponse, vu, requete = self._traverser(valeur)
                self.assertEqual(reponse, "reponse")
                self.assertIsNone(vu["cle"])
                self.assertNotIn("HTTP_X_ALBERT_KEY", requete.META)


# ----------------------------------------------------------------------
# 3. Vérification
# ----------------------------------------------------------------------

@override_settings(**ACTIVE)
class VerificationTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def _verifier(self, *reponses):
        session = FakeSession(reponses)
        return session, lambda: cles.verifier_cle(CLE, email=EMAIL, session=session)

    def test_cle_acceptee(self):
        session, verifier = self._verifier(_catalogue("modele"))
        verifier()
        self.assertEqual(len(session.calls), 1)
        self.assertTrue(session.calls[0]["url"].endswith("/v1/models"))
        self.assertEqual(_entete(session), ENTETE_PERSONNEL)

    def test_cle_acceptee_repart_d_un_catalogue_neuf(self):
        nom = catalog._cle_de_cache(portee_de_cle(CLE))
        cache.set(nom, [{"id": "ancien"}])
        _, verifier = self._verifier(_catalogue("modele"))
        verifier()
        self.assertIsNone(cache.get(nom))

    def test_refus_d_albert(self):
        for reponse, motif in (
            (FakeResponse(401, {"detail": "Invalid API key."}), "ALBERT_INVALID_KEY"),
            (FakeResponse(403, {"detail": "Account expired."}), "ALBERT_ACCOUNT_EXPIRED"),
            (FakeResponse(200, {"data": []}), "AUCUN_MODELE"),
        ):
            with self.subTest(motif=motif):
                _, verifier = self._verifier(reponse)
                with self.assertRaises(cles.CleRefusee) as ctx:
                    verifier()
                self.assertEqual(ctx.exception.motif, motif)

    def test_une_panne_n_est_pas_un_refus(self):
        for reponse, attendue in (
            (requests.ConnectionError("réseau coupé"), AlbertNetworkError),
            (requests.Timeout("trop long"), AlbertTimeout),
            (FakeResponse(503, {"detail": "Model is too busy."}), AlbertBusy),
            (FakeResponse(429, {"detail": "Rate limit."}), AlbertRateLimited),
        ):
            with self.subTest(attendue=attendue.__name__):
                session, verifier = self._verifier(reponse)
                with self.assertRaises(attendue):
                    verifier()
                self.assertEqual(len(session.calls), 1, "l'utilisateur attend : pas de reprise")

    def test_forme_invalide_n_interroge_pas_albert(self):
        session = FakeSession([])
        for valeur in (*MAL_FORMEES, "", "   ", None, 1234567890123456):
            with self.subTest(valeur=str(valeur)[:20]):
                with self.assertRaises(cles.CleMalFormee) as ctx:
                    cles.verifier_cle(valeur, session=session)
                if isinstance(valeur, str) and valeur.strip():
                    self.assertNotIn(valeur, str(ctx.exception))
        self.assertEqual(session.calls, [])


# ----------------------------------------------------------------------
# 4. Catalogue par clé
# ----------------------------------------------------------------------

@override_settings(**ACTIVE)
class CatalogueParCleTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    @staticmethod
    def _ids(client):
        return [m["id"] for m in catalog.list_models(client)]

    def test_chaque_cle_a_son_catalogue(self):
        session_a = FakeSession([_catalogue("modele-a")])
        session_b = FakeSession([_catalogue("modele-b")])
        session_serveur = FakeSession([_catalogue("modele-serveur")])
        client_a = AlbertClient(CLE, session=session_a)
        client_b = AlbertClient(AUTRE_CLE, session=session_b)
        client_serveur = AlbertClient(session=session_serveur)

        for _ in range(2):  # le second tour doit tout trouver en cache
            self.assertEqual(self._ids(client_a), ["modele-a"])
            self.assertEqual(self._ids(client_b), ["modele-b"])
            self.assertEqual(self._ids(client_serveur), ["modele-serveur"])

        self.assertEqual(len(session_a.calls), 1)
        self.assertEqual(len(session_b.calls), 1)
        self.assertEqual(len(session_serveur.calls), 1)

    def test_la_cle_du_serveur_garde_son_nom_de_cache(self):
        client = AlbertClient(session=FakeSession([_catalogue("modele-serveur")]))
        self.assertEqual(client.portee_cache, "")
        catalog.list_models(client)
        self.assertIsNotNone(cache.get(catalog.CACHE_KEY))

    def test_la_cle_ne_figure_pas_dans_le_nom_de_cache(self):
        client = AlbertClient(CLE, session=FakeSession([_catalogue("modele")]))
        catalog.list_models(client)
        nom = catalog._cle_de_cache(client.portee_cache)
        self.assertIsNotNone(cache.get(nom))
        self.assertNotEqual(nom, catalog.CACHE_KEY)
        self.assertNotIn(CLE, nom)
        self.assertIsNone(cache.get(catalog.CACHE_KEY))

    def test_invalidate_ne_vise_que_sa_portee(self):
        client_a = AlbertClient(CLE, session=FakeSession([_catalogue("a")]))
        client_serveur = AlbertClient(session=FakeSession([_catalogue("s")]))
        catalog.list_models(client_a)
        catalog.list_models(client_serveur)

        catalog.invalidate(client_a.portee_cache)
        self.assertIsNone(cache.get(catalog._cle_de_cache(client_a.portee_cache)))
        self.assertIsNotNone(cache.get(catalog.CACHE_KEY))

        catalog.list_models(AlbertClient(CLE, session=FakeSession([_catalogue("a")])))
        catalog.invalidate()
        self.assertIsNone(cache.get(catalog.CACHE_KEY))
        self.assertIsNotNone(cache.get(catalog._cle_de_cache(client_a.portee_cache)))


# ----------------------------------------------------------------------
# 5. La clé ne sort pas
# ----------------------------------------------------------------------

@override_settings(**ACTIVE)
class AbsenceDeLaCleTests(SimpleTestCase):
    def test_refus_qui_recopie_la_cle(self):
        session = FakeSession([FakeResponse(401, {"detail": f"Clé inconnue : {CLE}"})])
        client = AlbertClient(CLE, session=session)
        with self.assertLogs("pyabcd.albert", "WARNING") as journal:
            with self.assertRaises(AlbertAuthError) as ctx:
                client.whoami()
        self.assertNotIn(CLE, "\n".join(journal.output))
        self.assertNotIn(CLE, str(ctx.exception))
        self.assertNotIn(CLE, ctx.exception.detail)
        self.assertNotIn(CLE, json.dumps(ctx.exception.as_payload(), ensure_ascii=False))

    def test_refus_sur_autre_code_qui_recopie_la_cle(self):
        session = FakeSession([FakeResponse(500, text=f"proxy : Bearer {CLE}")])
        with self.assertRaises(AlbertError) as ctx:
            AlbertClient(CLE, session=session).whoami()
        self.assertNotIn(CLE, ctx.exception.detail)

    def test_erreur_reseau_qui_recopie_la_cle(self):
        session = FakeSession([requests.ConnectionError(f"échec avec {CLE}")])
        with self.assertRaises(AlbertNetworkError) as ctx:
            AlbertClient(CLE, session=session).whoami()
        self.assertNotIn(CLE, ctx.exception.detail)

    def test_cle_retiree_avant_la_troncature(self):
        """Tronquée d'abord, sa moitié resterait lisible."""
        texte = "x" * (module_client.DETAIL_MAX_CHARS - 8) + CLE
        session = FakeSession([FakeResponse(400, {"detail": texte})])
        with self.assertRaises(AlbertRequestError) as ctx:
            AlbertClient(CLE, session=session).whoami()
        self.assertNotIn(CLE[:8], ctx.exception.detail)

    def test_cle_mal_formee_refusee_avant_tout_appel_et_sans_recopie(self):
        session = FakeSession([])
        for valeur in ("cle avec espace", "cle\nsur-deux-lignes", "clé-accentuée"):
            with self.subTest(valeur=valeur):
                with self.assertRaises(AlbertRequestError) as ctx:
                    AlbertClient(valeur, session=session)
                self.assertNotIn(valeur, str(ctx.exception))
        self.assertEqual(session.calls, [])


# ----------------------------------------------------------------------
# 6. Endpoints
# ----------------------------------------------------------------------

@override_settings(**ACTIVE)
class EndpointTestCase(SimpleTestCase):
    module_endpoint = None

    def setUp(self):
        super().setUp()
        cache.clear()
        self.addCleanup(cache.clear)
        self.module = _module_ou_saut(self, self.module_endpoint)

    @staticmethod
    def http(*reponses):
        session = FakeSession(reponses)
        return session, mock.patch.object(module_client.requests, "Session", return_value=session)

    @staticmethod
    def authentifier(requete, email=EMAIL):
        force_authenticate(requete, user=SimpleNamespace(is_authenticated=True, email=email))
        return requete


class AlbertUserKeyTests(EndpointTestCase):
    module_endpoint = "pyabcd.api.v1.endpoints.albert.albert_user_key"

    def _get(self, email=EMAIL):
        requete = self.authentifier(APIRequestFactory().get("/v1/albertuserkey"), email)
        return self.module.albert_user_key(requete)

    def _post(self, cle=CLE):
        requete = self.authentifier(APIRequestFactory().post("/v1/albertuserkey"))
        with cle_pour_la_requete(cle):
            return self.module.albert_user_key(requete)

    def _sans_la_cle(self, reponse):
        self.assertNotIn(CLE, reponse.content.decode("utf-8"))
        return json.loads(reponse.content)

    def test_get_dit_si_les_cles_sont_permises(self):
        self.assertEqual(json.loads(self._get().content), {"autorisee": True})
        with override_settings(ALBERT_ALLOW_USER_KEY=False):
            self.assertEqual(json.loads(self._get().content), {"autorisee": False})

    def test_sans_utilisateur(self):
        self.assertEqual(self._get(email=None).status_code, 401)

    def test_post_fait_verifier_la_cle_de_la_requete(self):
        session, reseau = self.http(_catalogue("modele"))
        with reseau:
            reponse = self._post()
        self.assertEqual(reponse.status_code, 200)
        self.assertEqual(self._sans_la_cle(reponse), {"autorisee": True})
        self.assertEqual(_entete(session), ENTETE_PERSONNEL)

    def test_post_cle_refusee(self):
        _, reseau = self.http(FakeResponse(401, {"detail": f"Clé inconnue : {CLE}"}))
        with reseau:
            reponse = self._post()
        self.assertEqual(reponse.status_code, 400)
        corps = self._sans_la_cle(reponse)
        self.assertEqual(corps["error"], "CLE_REFUSEE")
        self.assertEqual(corps["motif"], "ALBERT_INVALID_KEY")

    def test_post_albert_injoignable_se_distingue_d_un_refus(self):
        _, reseau = self.http(requests.ConnectionError(f"échec avec {CLE}"))
        with reseau:
            reponse = self._post()
        self.assertEqual(reponse.status_code, 502)
        corps = self._sans_la_cle(reponse)
        self.assertEqual(corps["error"], "ALBERT_INJOIGNABLE")
        self.assertEqual(corps["cause"], "ALBERT_NETWORK_ERROR")

    def test_post_sans_cle_sans_appel(self):
        session, reseau = self.http()
        with reseau:
            reponse = self._post(cle=None)
        self.assertEqual(reponse.status_code, 400)
        self.assertEqual(json.loads(reponse.content)["error"], "CLE_INVALIDE")
        self.assertEqual(session.calls, [])

    @override_settings(ALBERT_ALLOW_USER_KEY=False)
    def test_post_refuse_si_la_fonction_est_coupee(self):
        session, reseau = self.http()
        with reseau:
            reponse = self._post()
        self.assertEqual(reponse.status_code, 403)
        self.assertEqual(session.calls, [])

    @override_settings(ALBERT_ENABLED=False)
    def test_post_albert_coupe(self):
        reponse = self._post()
        self.assertEqual(reponse.status_code, 503)
        self.assertEqual(json.loads(reponse.content)["error"], "ALBERT_DISABLED")

    def test_erreur_imprevue_sans_fuite(self):
        panne = RuntimeError(f"échec sur {CLE}")
        with mock.patch.object(cles, "verifier_cle", side_effect=panne), \
                self.assertLogs("pyabcd.albert", "ERROR") as journal:
            reponse = self._post()
        self.assertEqual(reponse.status_code, 500)
        self._sans_la_cle(reponse)
        self.assertNotIn(CLE, "\n".join(journal.output))


class AlbertStatusTests(EndpointTestCase):
    module_endpoint = "pyabcd.api.v1.endpoints.albert.albert_status"

    def _etat(self, *reponses, cle=None):
        utilisateur = SimpleNamespace(email=EMAIL, connected=lambda: True, admin=lambda: False)
        requete = self.authentifier(APIRequestFactory().get("/v1/albertstatus"))
        session, reseau = self.http(*reponses)
        with reseau, cle_pour_la_requete(cle), \
                mock.patch.object(self.module, "autorization", return_value=utilisateur):
            reponse = self.module.albert_status(requete)
        self.assertEqual(reponse.status_code, 200)
        return session, json.loads(reponse.content)

    @override_settings(ALBERT_API_KEY="")
    def test_cle_personnelle_suffit_a_configurer(self):
        session, corps = self._etat(FakeResponse(200, {}), _catalogue("modele"), cle=CLE)
        self.assertEqual(corps["cle"], "personnelle")
        self.assertTrue(corps["configured"])
        self.assertEqual(_entete(session, 1), ENTETE_PERSONNEL)

    def test_cle_de_l_application(self):
        _, corps = self._etat(FakeResponse(200, {}), _catalogue("modele"))
        self.assertEqual(corps["cle"], "application")
        self.assertTrue(corps["configured"])

    @override_settings(ALBERT_API_KEY="")
    def test_aucune_cle(self):
        _, corps = self._etat()
        self.assertIsNone(corps["cle"])
        self.assertFalse(corps["configured"])
        self.assertEqual(corps["error"], "ALBERT_NOT_CONFIGURED")


# ----------------------------------------------------------------------
# 7. Tâches de fond : la clé suit en mémoire, et n'est écrite nulle part
# ----------------------------------------------------------------------

@override_settings(DISPATCH_ENABLED=True, **ACTIVE)
class DispatchTests(EndpointTestCase):
    module_endpoint = "pyabcd.api.v1.endpoints.async_dispatch.dispatch_view"

    CORPS = {"method": "POST", "path": "/api/v1/agentmessage", "body": {"agent": "carte"}}

    def _post(self, corps=None, cle=CLE):
        requete = self.authentifier(APIRequestFactory().post(
            "/v1/async/dispatch", self.CORPS if corps is None else corps, format="json"))
        with cle_pour_la_requete(cle), \
                mock.patch.object(self.module, "trigger") as lancer, \
                mock.patch.object(self.module, "record_task") as noter, \
                mock.patch.object(self.module, "Groups") as groupes:
            groupes.return_value.autorize.return_value = True
            reponse = self.module.async_dispatch(requete)
        return reponse, lancer, noter

    def test_la_cle_suit_la_tache_sans_etre_notee(self):
        reponse, lancer, noter = self._post()
        self.assertEqual(reponse.status_code, 202)
        self.assertEqual(lancer.call_args.kwargs["cle_albert"], CLE)
        self.assertNotIn(CLE, repr(lancer.call_args.args))
        self.assertNotIn(CLE, repr(noter.call_args))

    def test_lot_la_cle_suit_aussi(self):
        corps = {**self.CORPS, "do_to_all_ids": True, "group_id": 1, "id_placeholder_key": "id"}
        reponse, lancer, noter = self._post(corps)
        self.assertEqual(reponse.status_code, 202)
        self.assertEqual(lancer.call_args.kwargs["cle_albert"], CLE)
        self.assertNotIn(CLE, repr(noter.call_args))

    def test_sans_cle(self):
        _, lancer, _ = self._post(cle=None)
        self.assertIsNone(lancer.call_args.kwargs["cle_albert"])

    def test_un_chemin_sans_barre_ne_quitte_pas_le_serveur_local(self):
        """Collé à l'adresse locale, « @hote/ » désignerait un autre serveur."""
        for chemin in ("@exemple.org/vol", "exemple.org/vol", 12):
            with self.subTest(chemin=chemin):
                reponse, lancer, noter = self._post({**self.CORPS, "path": chemin})
                self.assertEqual(reponse.status_code, 400)
                self.assertEqual(reponse.data["error"], "INVALID_PATH")
                lancer.assert_not_called()
                noter.assert_not_called()


@override_settings(DISPATCH_ENABLED=True, **ACTIVE)
class DispatchFichierTests(EndpointTestCase):
    module_endpoint = "pyabcd.api.v1.endpoints.async_dispatch.dispatch_file_view"

    def _post(self, chemin):
        corps = {"file": SimpleUploadedFile("doc.pdf", b"contenu"), "path": chemin}
        requete = self.authentifier(APIRequestFactory().post(
            "/v1/async/dispatch_file", corps, format="multipart"))
        with cle_pour_la_requete(CLE), \
                mock.patch.object(self.module, "trigger") as lancer, \
                mock.patch.object(self.module, "record_task") as noter, \
                mock.patch.object(self.module.temp_file_store, "save", return_value="f1") as stocker:
            reponse = self.module.async_dispatch_file(requete)
        return reponse, lancer, noter, stocker

    def test_la_cle_suit_la_tache_sans_etre_ecrite(self):
        reponse, lancer, noter, stocker = self._post("/api/v1/albertdocumentprocess")
        self.assertEqual(reponse.status_code, 202)
        self.assertEqual(lancer.call_args.kwargs["cle_albert"], CLE)
        self.assertNotIn(CLE, repr(lancer.call_args.args))
        self.assertNotIn(CLE, repr(noter.call_args))
        self.assertNotIn(CLE, repr(stocker.call_args))

    def test_un_chemin_sans_barre_est_refuse(self):
        reponse, lancer, _, stocker = self._post("@exemple.org/vol")
        self.assertEqual(reponse.status_code, 400)
        lancer.assert_not_called()
        stocker.assert_not_called()


class RelaisTests(SimpleTestCase):
    """L'appel en boucle locale porte la clé, s'il y en a une."""

    CHEMIN = "/api/v1/agentmessage"

    def _entetes(self, nom, lancer):
        tache = _module_ou_saut(self, f"pyabcd.api.v1.tasks.{nom}")
        with mock.patch.object(tache.http_requests, "request",
                               return_value=FakeResponse(200, {})) as appel:
            lancer(tache)
        return appel.call_args.kwargs["headers"]

    def _simple(self, **options):
        return self._entetes("async_request_task", lambda tache: tache.execute_async_request(
            "POST", self.CHEMIN, {}, {"a": 1}, "jeton", **options))

    def test_requete_simple(self):
        entetes = self._simple(cle_albert=CLE)
        self.assertEqual(entetes[ENTETE_CLE], CLE)
        self.assertEqual(entetes["Authorization"], "Bearer jeton")

    def test_requete_simple_sans_cle(self):
        self.assertNotIn(ENTETE_CLE, self._simple())

    def test_requete_avec_fichier(self):
        def lancer(tache):
            contenu = {"filename": "d.pdf", "content": b"x", "content_type": "application/pdf"}
            with mock.patch.object(tache.temp_file_store, "read", return_value=contenu), \
                    mock.patch.object(tache.temp_file_store, "delete"):
                tache.execute_async_file_request(
                    "POST", self.CHEMIN, {}, "f1", "d.pdf", "file", {}, "jeton", cle_albert=CLE)

        self.assertEqual(self._entetes("async_file_request_task", lancer)[ENTETE_CLE], CLE)

    def test_lot(self):
        def lancer(tache):
            groupe = mock.Mock()
            groupe.get_bats_id.return_value = [1]
            with mock.patch.object(tache, "Groups", return_value=groupe), \
                    mock.patch.object(tache, "update_task_status"):
                tache.execute_async_batch_request(
                    "t1", "POST", self.CHEMIN, {}, {}, "jeton", 1, [], [], False, False,
                    "id", "params", "single", cle_albert=CLE)

        self.assertEqual(self._entetes("async_batch_request_task", lancer)[ENTETE_CLE], CLE)
