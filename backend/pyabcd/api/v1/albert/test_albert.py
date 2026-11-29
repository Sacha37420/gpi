"""
Tests de la couche Albert — sans base, sans réseau, lancés par `manage.py test`.

Le transport est remplacé par une fausse `requests.Session` : tout ce qui est
vérifié ici est la **conduite** de la couche, pas celle d'Albert. Quatre
familles, dans l'ordre où elles se paient en production :

1. `json_guard` — ce qu'un schéma refuse réellement. C'est le filet qui tient
   quand le moteur d'inférence n'honore pas `strict`, donc celui qu'il faut
   tester en premier.
2. `grounding` — les valeurs inventées qu'on écarte, et surtout les valeurs
   justes qu'on ne doit pas écarter : « 1 234,5 Mo » contre « 1234.5 ».
3. `client` — la traduction de chaque refus d'Albert, et la règle « on ne
   retente que 429 et 503 ».
4. `completions`, `catalog`, `rag` — troncature, reprise, choix de modèle,
   seuil de score interdit sur `hybrid`.
"""

import json
from unittest import mock

from django.test import SimpleTestCase, override_settings

from . import catalog, grounding, rag
from .client import AlbertClient, AlbertUsage
from .completions import chat_json, chat_text
from .errors import (
    AlbertAuthError,
    AlbertBudgetExceeded,
    AlbertBusy,
    AlbertDisabled,
    AlbertModelNotFound,
    AlbertNotConfigured,
    AlbertRateLimited,
    AlbertRequestError,
    AlbertSchemaViolation,
    AlbertTruncated,
    AlbertUnprocessable,
)
from .json_guard import validate

ACTIVE = dict(ALBERT_ENABLED=True, ALBERT_API_KEY="cle-de-test", ALBERT_MAX_RETRIES=1)


# ----------------------------------------------------------------------
# Doublures
# ----------------------------------------------------------------------

class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=None, headers=None):
        self.status_code = status_code
        self._payload = payload
        self.text = text if text is not None else json.dumps(payload or {})
        self.headers = headers or {}
        self.content = self.text.encode("utf-8")

    def json(self):
        if self._payload is None:
            raise ValueError("pas du JSON")
        return self._payload


class FakeSession:
    """Rend les réponses d'une file, et retient les corps envoyés."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        if not self.responses:
            raise AssertionError(f"appel inattendu : {method} {url}")
        suivante = self.responses.pop(0)
        if isinstance(suivante, Exception):
            raise suivante
        return suivante

    def close(self):
        pass


def _client(responses, **kwargs):
    session = FakeSession(responses)
    return AlbertClient(session=session, **kwargs), session


def _completion(content, *, finish_reason="stop", usage=None):
    return FakeResponse(
        200,
        {
            "id": "cmpl-1",
            "model": "modele-test",
            "choices": [{"index": 0, "finish_reason": finish_reason, "message": {"role": "assistant", "content": content}}],
            "usage": usage or {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15, "cost": 0.0001, "impacts": {"kWh": 0.002, "kgCO2eq": 0.0001}},
        },
    )


CATALOGUE = FakeResponse(
    200,
    {
        "object": "list",
        "data": [
            {"id": "petit", "type": "text-generation", "aliases": ["rapide"], "max_context_length": 8000, "costs": {"prompt_tokens": 0.1, "completion_tokens": 0.2}},
            {"id": "grand", "type": "text-generation", "aliases": [], "max_context_length": 128000, "costs": {"prompt_tokens": 1.0, "completion_tokens": 2.0}},
            {"id": "vecteurs", "type": "text-embeddings-inference", "aliases": [], "max_context_length": 512},
            {"id": "classeur", "type": "text-classification", "aliases": [], "max_context_length": 512},
            {"id": "lecteur", "type": "image-to-text", "aliases": [], "max_context_length": None},
        ],
    },
)


# ----------------------------------------------------------------------
# 1. json_guard
# ----------------------------------------------------------------------

class JsonGuardTests(SimpleTestCase):
    SCHEMA = {
        "type": "object",
        "additionalProperties": False,
        "required": ["triplets", "valeurs"],
        "properties": {
            "triplets": {
                "type": "array",
                "items": {
                    "type": "object",
                    "required": ["id_site"],
                    "properties": {
                        "id_site": {"type": "string"},
                        "id_batiment": {"type": "string"},
                    },
                },
            },
            "valeurs": {"type": "object"},
            "annee": {"type": "integer", "minimum": 1800, "maximum": 2100},
            "etat": {"type": "string", "enum": ["Oui", "Non", "Partiel"]},
        },
    }

    def test_conforme(self):
        self.assertEqual(validate({"triplets": [], "valeurs": {}}, self.SCHEMA), [])

    def test_propriete_requise_absente(self):
        violations = validate({"triplets": []}, self.SCHEMA)
        self.assertEqual(len(violations), 1)
        self.assertIn("valeurs", violations[0])

    def test_propriete_hors_schema(self):
        violations = validate({"triplets": [], "valeurs": {}, "bonus": 1}, self.SCHEMA)
        self.assertTrue(any("bonus" in v for v in violations))

    def test_enum_refuse_la_valeur_hors_liste(self):
        violations = validate({"triplets": [], "valeurs": {}, "etat": "Peut-être"}, self.SCHEMA)
        self.assertTrue(any("liste fermée" in v for v in violations))

    def test_bornes_numeriques(self):
        violations = validate({"triplets": [], "valeurs": {}, "annee": 1500}, self.SCHEMA)
        self.assertTrue(any("minimum" in v for v in violations))

    def test_booleen_nest_pas_un_entier(self):
        """En Python `True == 1` : sans ce test, True entrerait comme année 1."""
        violations = validate({"triplets": [], "valeurs": {}, "annee": True}, self.SCHEMA)
        self.assertTrue(any("type attendu integer" in v for v in violations))

    def test_le_chemin_du_fautif_est_nomme(self):
        violations = validate(
            {"triplets": [{"id_site": "A"}, {"id_batiment": "B"}], "valeurs": {}},
            self.SCHEMA,
        )
        self.assertTrue(any("$.triplets[1]" in v for v in violations), violations)

    def test_anyof_accepte_une_branche(self):
        schema = {"anyOf": [{"type": "string"}, {"type": "null"}]}
        self.assertEqual(validate(None, schema), [])
        self.assertEqual(validate("x", schema), [])
        self.assertTrue(validate(3, schema))


# ----------------------------------------------------------------------
# 2. grounding
# ----------------------------------------------------------------------

class GroundingTests(SimpleTestCase):
    SOURCE = (
        "FICHE BATIMENT\n"
        "Nom : GROUPE SCOLAIRE JEAN MOULIN\n"
        "Adresse : 12 BOULEVARD SAINT-GERMAIN\n"
        "Commune : PARIS\n"
        "Surface utile : 1 234,5 m2\n"
        "Annee de construction : 1972\n"
    )

    def test_verbatim_insensible_casse_et_accents(self):
        ok, motif = grounding.is_grounded("Boulevard Saint-Germain", self.SOURCE)
        self.assertTrue(ok, motif)

    def test_verbatim_refuse_ce_qui_nest_pas_ecrit(self):
        ok, motif = grounding.is_grounded("Lyon", self.SOURCE)
        self.assertFalse(ok)
        self.assertIn("ne figure pas", motif)

    def test_nombre_avec_separateurs_francais(self):
        """« 1 234,5 » dans l'OCR vaut 1234.5 : l'exiger à la chaîne rejetterait le juste."""
        for valeur in ("1234.5", "1234,5", 1234.5, "1 234,5"):
            ok, motif = grounding.is_grounded(valeur, self.SOURCE, policy=grounding.NUMERIC)
            self.assertTrue(ok, f"{valeur!r} : {motif}")

    def test_nombre_tronque_est_refuse(self):
        ok, _ = grounding.is_grounded("197", self.SOURCE, policy=grounding.NUMERIC)
        self.assertFalse(ok, "« 197 » ne doit pas passer pour « 1972 »")

    def test_nombre_absent_est_refuse(self):
        ok, motif = grounding.is_grounded(2015, self.SOURCE, policy=grounding.NUMERIC)
        self.assertFalse(ok)
        self.assertIn("ne figure pas", motif)

    def test_liste_fermee(self):
        options = ["Oui", "Non", "Partiel"]
        self.assertTrue(grounding.is_grounded("Oui", self.SOURCE, policy=grounding.CLOSED_LIST, options=options)[0])
        self.assertTrue(grounding.is_grounded("oui", self.SOURCE, policy=grounding.CLOSED_LIST, options=options)[0])
        self.assertFalse(grounding.is_grounded("Peut-être", self.SOURCE, policy=grounding.CLOSED_LIST, options=options)[0])

    def test_policy_from_type(self):
        self.assertEqual(grounding.policy_from_type("float"), grounding.NUMERIC)
        self.assertEqual(grounding.policy_from_type("str"), grounding.VERBATIM)
        self.assertEqual(grounding.policy_from_type("Oui\\Non"), grounding.CLOSED_LIST)
        self.assertEqual(grounding.policy_from_type("Oui/Non"), grounding.CLOSED_LIST)
        self.assertEqual(grounding.options_from_type("Oui\\Non\\Partiel"), ["Oui", "Non", "Partiel"])

    def test_filter_values_separe_et_motive(self):
        valeurs = {
            "Commune": "PARIS",
            "Surface utile": "1234.5",
            "Nom établissement": "Collège Victor Hugo",
            "Toiture": "Terrasse",
        }
        retenues, ecartees = grounding.filter_values(
            valeurs,
            self.SOURCE,
            policies={
                "Commune": grounding.VERBATIM,
                "Surface utile": grounding.NUMERIC,
                "Nom établissement": grounding.VERBATIM,
                "Toiture": grounding.CLOSED_LIST,
            },
            options={"Toiture": ["Terrasse", "Pente"]},
        )
        self.assertEqual(set(retenues), {"Commune", "Surface utile", "Toiture"})
        self.assertEqual([e["name"] for e in ecartees], ["Nom établissement"])
        self.assertIn("ne figure pas", ecartees[0]["reason"])

    def test_champ_sans_politique_est_traite_au_plus_strict(self):
        retenues, ecartees = grounding.filter_values({"Inconnu": "Lyon"}, self.SOURCE)
        self.assertEqual(retenues, {})
        self.assertEqual(len(ecartees), 1)

    def test_restrict_to_allowed(self):
        retenues, rejetes = grounding.restrict_to_allowed(
            {"commune": "Paris", "Champ Inventé": "x"},
            ["Commune", "Adresse"],
        )
        self.assertEqual(retenues, {"Commune": "Paris"})
        self.assertEqual(rejetes, ["Champ Inventé"])


# ----------------------------------------------------------------------
# 3. client
# ----------------------------------------------------------------------

class ClientGardesTests(SimpleTestCase):
    @override_settings(ALBERT_ENABLED=False)
    def test_desactive_refuse_avant_tout_appel(self):
        with self.assertRaises(AlbertDisabled):
            AlbertClient()

    @override_settings(ALBERT_ENABLED=True, ALBERT_API_KEY="")
    def test_sans_cle_refuse_avant_tout_appel(self):
        with self.assertRaises(AlbertNotConfigured):
            AlbertClient()

    @override_settings(ALBERT_ENABLED=True, ALBERT_API_KEY="", ALBERT_ALLOW_USER_KEY=False)
    def test_cle_dappel_interdite_par_reglage(self):
        with self.assertRaises(AlbertRequestError):
            AlbertClient(api_key="cle-utilisateur")


@override_settings(**ACTIVE)
class ClientErreursTests(SimpleTestCase):
    def test_401_avec_cle_serveur_repond_502(self):
        """Relayer un 401 en 401 déconnecterait l'utilisateur pour une erreur de serveur."""
        client, _ = _client([FakeResponse(401, {"detail": "Invalid API key."})])
        with self.assertRaises(AlbertAuthError) as ctx:
            client.whoami()
        self.assertEqual(ctx.exception.http_status, 502)
        self.assertFalse(ctx.exception.user_key)

    def test_401_avec_cle_dappel_repond_400(self):
        """En 401, le front croirait la session expirée et rejouerait la requête."""
        client, _ = _client([FakeResponse(401, {"detail": "Invalid API key."})], api_key="cle-utilisateur")
        with self.assertRaises(AlbertAuthError) as ctx:
            client.whoami()
        self.assertEqual(ctx.exception.http_status, 400)
        self.assertTrue(ctx.exception.user_key)

    def test_400_budget_se_distingue_du_400_generique(self):
        client, _ = _client([FakeResponse(400, {"detail": "Insufficient budget."})])
        with self.assertRaises(AlbertBudgetExceeded):
            client.post_json("/v1/chat/completions", {"model": "m"})

        client, _ = _client([FakeResponse(400, {"detail": "champ manquant"})])
        with self.assertRaises(AlbertRequestError):
            client.post_json("/v1/chat/completions", {"model": "m"})

    def test_422_et_404_sont_definitifs(self):
        client, session = _client([FakeResponse(422, {"detail": "wrong model type"})])
        with self.assertRaises(AlbertUnprocessable):
            client.post_json("/v1/embeddings", {"model": "m"})
        self.assertEqual(len(session.calls), 1, "un 422 ne se retente pas")

        client, session = _client([FakeResponse(404, {"detail": "Model x not found."})])
        with self.assertRaises(AlbertModelNotFound):
            client.post_json("/v1/chat/completions", {"model": "x"})
        self.assertEqual(len(session.calls), 1)

    @mock.patch("pyabcd.api.v1.albert.client.time.sleep")
    def test_503_est_retente_une_fois_puis_abandonne(self, dormir):
        client, session = _client([FakeResponse(503, {"detail": "busy"}), FakeResponse(503, {"detail": "busy"})])
        with self.assertRaises(AlbertBusy):
            client.post_json("/v1/chat/completions", {"model": "m"})
        self.assertEqual(len(session.calls), 2, "ALBERT_MAX_RETRIES=1 => deux tentatives au total")
        dormir.assert_called_once()

    @mock.patch("pyabcd.api.v1.albert.client.time.sleep")
    def test_503_puis_succes(self, dormir):
        client, session = _client([FakeResponse(503, {"detail": "busy"}), _completion('{"ok": true}')])
        reponse = client.post_json("/v1/chat/completions", {"model": "m"})
        self.assertEqual(len(session.calls), 2)
        self.assertIn("choices", reponse)

    @mock.patch("pyabcd.api.v1.albert.client.time.sleep")
    def test_429_respecte_retry_after_borne(self, dormir):
        client, _ = _client(
            [
                FakeResponse(429, {"detail": "limit"}, headers={"Retry-After": "600"}),
                FakeResponse(429, {"detail": "limit"}, headers={"Retry-After": "600"}),
            ]
        )
        with self.assertRaises(AlbertRateLimited) as ctx:
            client.post_json("/v1/chat/completions", {"model": "m"})
        self.assertEqual(ctx.exception.retry_after, 600)
        self.assertEqual(ctx.exception.http_status, 429)
        dormir.assert_called_once_with(15)  # MAX_RETRY_AFTER, pas 600

    def test_la_cle_voyage_en_bearer_et_jamais_ailleurs(self):
        client, session = _client([FakeResponse(200, {"status": "ok"})])
        client.ping()
        entetes = session.calls[0]["headers"]
        self.assertEqual(entetes["Authorization"], "Bearer cle-de-test")
        self.assertNotIn("cle-de-test", session.calls[0]["url"])

    def test_204_sans_corps(self):
        client, _ = _client([FakeResponse(204, None, text="")])
        self.assertEqual(client.delete("/v1/collections/1"), {})


@override_settings(**ACTIVE)
class UsageTests(SimpleTestCase):
    def test_lecture_du_cout_et_des_impacts(self):
        usage = AlbertUsage.from_response(
            {"usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120, "cost": 0.0042, "impacts": {"kWh": 0.01, "kgCO2eq": 0.0005}}}
        )
        self.assertEqual(usage.total_tokens, 120)
        self.assertAlmostEqual(usage.cost, 0.0042)
        self.assertAlmostEqual(usage.kgco2eq, 0.0005)

    def test_usage_absent_ne_casse_rien(self):
        usage = AlbertUsage.from_response({})
        self.assertEqual(usage.total_tokens, 0)
        self.assertEqual(usage.kwh, 0.0)

    def test_le_client_cumule_les_appels(self):
        client, _ = _client([_completion('{"a": 1}'), _completion('{"a": 2}')])
        client.post_json("/v1/chat/completions", {"model": "m"})
        client.post_json("/v1/chat/completions", {"model": "m"})
        self.assertEqual(client.usage.total_tokens, 30)


# ----------------------------------------------------------------------
# 4. catalog
# ----------------------------------------------------------------------

@override_settings(**ACTIVE)
class CatalogTests(SimpleTestCase):
    def setUp(self):
        catalog.invalidate()

    def tearDown(self):
        catalog.invalidate()

    def test_choix_automatique_prend_la_plus_grande_fenetre(self):
        client, _ = _client([CATALOGUE])
        self.assertEqual(catalog.resolve_model(client, "text"), "grand")

    @override_settings(**{**ACTIVE, "ALBERT_MODEL_TEXT": "petit"})
    def test_modele_epingle_est_respecte(self):
        client, _ = _client([CATALOGUE])
        self.assertEqual(catalog.resolve_model(client, "text"), "petit")

    @override_settings(**{**ACTIVE, "ALBERT_MODEL_TEXT": "rapide"})
    def test_alias_est_resolu_vers_son_id(self):
        client, _ = _client([CATALOGUE])
        self.assertEqual(catalog.resolve_model(client, "text"), "petit")

    @override_settings(**{**ACTIVE, "ALBERT_MODEL_TEXT": "disparu"})
    def test_modele_epingle_absent_dit_ce_qui_existe(self):
        client, _ = _client([CATALOGUE])
        with self.assertRaises(AlbertModelNotFound) as ctx:
            catalog.resolve_model(client, "text")
        self.assertIn("grand", str(ctx.exception))

    def test_modele_du_mauvais_type_est_refuse(self):
        client, _ = _client([CATALOGUE])
        with self.assertRaises(AlbertModelNotFound):
            catalog.resolve_model(client, "embeddings", name="grand")

    def test_catalogue_memorise_un_seul_appel(self):
        client, session = _client([CATALOGUE])
        catalog.resolve_model(client, "text")
        catalog.resolve_model(client, "embeddings")
        self.assertEqual(len(session.calls), 1)

    def test_context_budget(self):
        client, _ = _client([CATALOGUE])
        budget = catalog.context_budget(client, "grand")
        self.assertEqual(budget, int(128000 * 0.75 * 3.0))
        self.assertIsNone(catalog.context_budget(client, "lecteur"))


# ----------------------------------------------------------------------
# 5. completions
# ----------------------------------------------------------------------

SCHEMA_SIMPLE = {
    "type": "object",
    "additionalProperties": False,
    "required": ["valeurs"],
    "properties": {"valeurs": {"type": "object"}},
}


@override_settings(**{**ACTIVE, "ALBERT_MODEL_TEXT": "grand"})
class CompletionsTests(SimpleTestCase):
    def setUp(self):
        catalog.invalidate()

    def tearDown(self):
        catalog.invalidate()

    def test_chat_json_chemin_normal(self):
        client, session = _client([CATALOGUE, _completion('{"valeurs": {"Commune": "Paris"}}')])
        donnees, usage, meta = chat_json(
            [{"role": "user", "content": "..."}],
            schema=SCHEMA_SIMPLE,
            schema_name="extraction",
            client=client,
        )
        self.assertEqual(donnees["valeurs"]["Commune"], "Paris")
        self.assertEqual(usage.total_tokens, 15)
        self.assertEqual(meta["finish_reason"], "stop")

        envoye = session.calls[1]["json"]
        self.assertEqual(envoye["response_format"]["type"], "json_schema")
        self.assertTrue(envoye["response_format"]["json_schema"]["strict"])
        self.assertEqual(envoye["temperature"], 0.0)
        self.assertEqual(envoye["model"], "grand")

    def test_troncature_est_une_erreur_pas_un_resultat(self):
        client, _ = _client([CATALOGUE, _completion('{"valeurs": {"Commune": "Par', finish_reason="length")])
        with self.assertRaises(AlbertTruncated):
            chat_json([{"role": "user", "content": "x"}], schema=SCHEMA_SIMPLE, schema_name="e", client=client)

    def test_cloture_en_bloc_de_code_est_tolere(self):
        client, _ = _client([CATALOGUE, _completion('```json\n{"valeurs": {}}\n```')])
        donnees, _, _ = chat_json(
            [{"role": "user", "content": "x"}], schema=SCHEMA_SIMPLE, schema_name="e", client=client
        )
        self.assertEqual(donnees, {"valeurs": {}})

    def test_reprise_apres_violation_de_schema(self):
        client, session = _client(
            [CATALOGUE, _completion('{"autre": 1}'), _completion('{"valeurs": {"Commune": "Paris"}}')]
        )
        donnees, usage, _ = chat_json(
            [{"role": "user", "content": "x"}], schema=SCHEMA_SIMPLE, schema_name="e", client=client
        )
        self.assertEqual(donnees["valeurs"]["Commune"], "Paris")
        self.assertEqual(usage.total_tokens, 30, "le coût de la reprise est compté")
        reprise = session.calls[2]["json"]["messages"]
        self.assertEqual(reprise[-1]["role"], "user")
        self.assertIn("n'en invente aucune", reprise[-1]["content"])

    def test_reprise_epuisee_echoue_en_nommant_les_ecarts(self):
        client, _ = _client([CATALOGUE, _completion('{"autre": 1}'), _completion('{"encore_autre": 2}')])
        with self.assertRaises(AlbertSchemaViolation) as ctx:
            chat_json([{"role": "user", "content": "x"}], schema=SCHEMA_SIMPLE, schema_name="e", client=client)
        self.assertTrue(ctx.exception.violations)
        self.assertIn("valeurs", " ".join(ctx.exception.violations))

    def test_reprise_desactivable(self):
        client, session = _client([CATALOGUE, _completion('{"autre": 1}')])
        with self.assertRaises(AlbertSchemaViolation):
            chat_json(
                [{"role": "user", "content": "x"}],
                schema=SCHEMA_SIMPLE,
                schema_name="e",
                client=client,
                repair_attempts=0,
            )
        self.assertEqual(len(session.calls), 2, "catalogue + un seul appel de complétion")

    def test_chat_text(self):
        client, _ = _client([CATALOGUE, _completion("Bonjour.")])
        texte, usage, _ = chat_text([{"role": "user", "content": "x"}], client=client)
        self.assertEqual(texte, "Bonjour.")


# ----------------------------------------------------------------------
# 6. rag
# ----------------------------------------------------------------------

@override_settings(**ACTIVE)
class RagTests(SimpleTestCase):
    def setUp(self):
        catalog.invalidate()

    def tearDown(self):
        catalog.invalidate()

    def test_seuil_de_score_refuse_sur_hybrid(self):
        """Un score RRF n'est pas une similarité : le seuil n'y veut rien dire."""
        client, session = _client([])
        with self.assertRaises(AlbertRequestError) as ctx:
            rag.search(client, "q", method=rag.HYBRID, score_threshold=0.6)
        self.assertIn("semantic", str(ctx.exception))
        self.assertEqual(session.calls, [], "refusé avant tout appel réseau")

    def test_seuil_de_score_admis_sur_semantic(self):
        client, session = _client([FakeResponse(200, {"data": []})])
        rag.search(client, "q", method=rag.SEMANTIC, score_threshold=0.6)
        self.assertEqual(session.calls[0]["json"]["score_threshold"], 0.6)

    def test_metadonnees_trop_riches_refusees_avant_le_422(self):
        with self.assertRaises(AlbertRequestError):
            rag.check_metadata({f"c{i}": "v" for i in range(11)})
        with self.assertRaises(AlbertRequestError):
            rag.check_metadata({"c": ["liste"]})
        with self.assertRaises(AlbertRequestError):
            rag.check_metadata({"c": "x" * 256})
        self.assertEqual(rag.check_metadata({"kind": "canicule", "page": 3}), {"kind": "canicule", "page": 3})

    def test_fragments_envoyes_par_lots_de_64(self):
        fragments = [{"content": f"f{i}"} for i in range(150)]
        client, session = _client([FakeResponse(201, {})] * 3)
        envoyes = rag.add_chunks(client, 7, fragments)
        self.assertEqual(envoyes, 150)
        self.assertEqual([len(c["json"]["chunks"]) for c in session.calls], [64, 64, 22])

    def test_ensure_collection_ne_recree_pas(self):
        client, session = _client([FakeResponse(200, {"data": [{"id": 4, "name": "doc"}]})])
        self.assertEqual(rag.ensure_collection(client, "doc"), 4)
        self.assertEqual(len(session.calls), 1, "aucune création quand elle existe")

    def test_ensure_collection_retient_la_plus_ancienne_en_cas_de_doublon(self):
        client, _ = _client([FakeResponse(200, {"data": [{"id": 9, "name": "doc"}, {"id": 4, "name": "doc"}]})])
        self.assertEqual(rag.ensure_collection(client, "doc"), 4)

    def test_rerank_trie_par_pertinence(self):
        client, _ = _client(
            [
                CATALOGUE,
                FakeResponse(200, {"id": "r", "model": "classeur", "results": [{"index": 0, "relevance_score": 0.2}, {"index": 1, "relevance_score": 0.9}]}),
            ]
        )
        resultats = rag.rerank(client, "q", ["a", "b"])
        self.assertEqual([r["index"] for r in resultats], [1, 0])

    def test_search_and_rerank_coupe_sous_le_seuil(self):
        trouves = {
            "data": [
                {"method": "hybrid", "score": 0.5, "chunk": {"content": "pertinent", "document_id": 1}},
                {"method": "hybrid", "score": 0.4, "chunk": {"content": "hors sujet", "document_id": 2}},
            ]
        }
        classement = {
            "id": "r",
            "model": "classeur",
            "results": [{"index": 0, "relevance_score": 0.8}, {"index": 1, "relevance_score": 0.05}],
        }
        client, _ = _client([FakeResponse(200, trouves), CATALOGUE, FakeResponse(200, classement)])
        retenus = rag.search_and_rerank(client, "q", collection_ids=[1], min_relevance=0.3)
        self.assertEqual(len(retenus), 1)
        self.assertEqual(retenus[0]["chunk"]["content"], "pertinent")
        self.assertAlmostEqual(retenus[0]["relevance_score"], 0.8)

    def test_search_and_rerank_rend_une_liste_vide_plutot_que_du_hors_sujet(self):
        """Aucun fragment pertinent est un résultat : c'est ce qui permet de dire
        « la documentation ne répond pas » au lieu de laisser le modèle combler."""
        client, _ = _client([FakeResponse(200, {"data": []})])
        self.assertEqual(rag.search_and_rerank(client, "q", collection_ids=[1]), [])

    def test_embed_reordonne_sur_index(self):
        client, _ = _client(
            [
                CATALOGUE,
                FakeResponse(200, {"model": "vecteurs", "data": [{"index": 1, "embedding": [0.2]}, {"index": 0, "embedding": [0.1]}]}),
            ]
        )
        self.assertEqual(rag.embed(client, ["a", "b"]), [[0.1], [0.2]])
