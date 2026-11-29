"""
Recherche documentaire Albert — collections, documents, `search`, `rerank`.

Albert n'est pas qu'un routeur de modèles : il héberge un index. On y dépose
des documents, il les découpe et les vectorise, puis `/v1/search` rend les
fragments pertinents pour une question. C'est la brique qui permet de
répondre *en citant* la documentation de pyabcd plutôt qu'en s'en souvenant.

**Deux pièges, et ils se paient en silence.**

1. *Le seuil de score ne vaut que pour la recherche sémantique.* Le schéma
   d'Albert le dit : « only available for semantic search method ». La méthode
   `hybrid` fusionne deux classements par RRF, et un score RRF n'est pas une
   similarité cosinus — il dépend du **rang**, pas de la proximité. Un
   `score_threshold=0.6` posé sur `hybrid` ne filtre donc pas ce qu'on croit :
   soit il ne filtre rien, soit il coupe arbitrairement. `search()` refuse
   cette combinaison plutôt que de la laisser passer.

2. *Mieux rappeler n'est pas mieux répondre.* `hybrid` remonte plus de
   fragments justes que `semantic`, mais dans un ordre moins sûr, et un
   fragment hors sujet placé en tête d'un prompt pèse plus qu'un fragment
   juste placé en dixième. D'où `search_and_rerank()` : rappel large par
   `hybrid`, puis remise en ordre par un modèle de reclassement, puis coupe
   sur un score de pertinence qui, lui, est comparable.

**Ce que ce module ne décide pas** : ce qu'on met dans l'index. Déposer des
données de parc (adresses, valeurs de bâtiments) dans une collection
d'Albert, c'est les sortir de la base pyabcd pour les confier à un service
tiers — souverain, mais tiers. Les collections visées ici portent de la
**documentation** : méthodes de calcul, aide des champs, guides par profil.
Voir `visibility` : une collection `public` est visible de tous les
utilisateurs de la plateforme Albert, `private` de la seule clé qui l'a créée.
"""

import json
import logging

from .catalog import resolve_model
from .errors import AlbertRequestError

logger = logging.getLogger("pyabcd.albert")

#: Albert accepte au plus 64 fragments par appel sur
#: `/v1/documents/{id}/chunks` (`CreateChunks.maxItems`).
CHUNKS_PAR_APPEL = 64

#: Plafonds de `/v1/search` (`CreateSearch`) : 100 résultats, 100 collections.
SEARCH_LIMIT_MAX = 100

#: Contraintes des métadonnées de fragment (`Chunk.metadata`) : 10 propriétés
#: au plus, valeurs scalaires, chaînes de 255 caractères maximum.
METADATA_MAX_PROPS = 10
METADATA_MAX_STRLEN = 255

SEMANTIC = "semantic"
HYBRID = "hybrid"
LEXICAL = "lexical"


# ----------------------------------------------------------------------
# Collections
# ----------------------------------------------------------------------

def list_collections(client, *, name=None, visibility=None, limit=100):
    params = {"limit": min(limit, 100)}
    if name:
        params["name"] = name
    if visibility:
        params["visibility"] = visibility
    payload = client.get("/v1/collections", params=params, label="collections")
    return (payload or {}).get("data") or []


def create_collection(client, name, *, description=None, visibility="private"):
    corps = {"name": name, "visibility": visibility}
    if description:
        corps["description"] = description
    return client.post_json("/v1/collections", corps, label="collection_create")


def delete_collection(client, collection_id):
    return client.delete(f"/v1/collections/{collection_id}", label="collection_delete")


def ensure_collection(client, name, *, description=None, visibility="private"):
    """Identifiant de la collection portant ce nom, créée si elle manque.

    Idempotent, donc rejouable : c'est ce qui permet à une commande
    d'indexation de tourner à chaque déploiement sans dupliquer l'index.
    Albert n'imposant pas l'unicité des noms, on retient la plus ancienne
    (plus petit `id`) quand plusieurs répondent — pour qu'un doublon
    accidentel ne fasse pas changer de cible d'un appel à l'autre.
    """
    existantes = [c for c in list_collections(client, name=name) if c.get("name") == name]
    if existantes:
        if len(existantes) > 1:
            logger.warning(
                "albert collection name=%s doublons=%s — la plus ancienne est retenue",
                name,
                [c.get("id") for c in existantes],
            )
        return sorted(existantes, key=lambda c: c.get("id") or 0)[0]["id"]

    create_collection(client, name, description=description, visibility=visibility)
    apres = [c for c in list_collections(client, name=name) if c.get("name") == name]
    if not apres:
        raise AlbertRequestError(
            f"La collection « {name} » a été créée mais reste introuvable à la relecture."
        )
    return sorted(apres, key=lambda c: c.get("id") or 0)[0]["id"]


# ----------------------------------------------------------------------
# Documents
# ----------------------------------------------------------------------

def check_metadata(metadata):
    """Valide les métadonnées avant l'envoi, pour échanger un 422 contre un message.

    Albert refuse en 422 une métadonnée trop riche, sans dire laquelle. Le
    dire ici coûte dix lignes et fait gagner une enquête.
    """
    if not metadata:
        return {}
    if len(metadata) > METADATA_MAX_PROPS:
        raise AlbertRequestError(
            f"{len(metadata)} métadonnées pour un fragment, Albert en accepte "
            f"{METADATA_MAX_PROPS} au plus : {sorted(metadata)}"
        )
    for cle, valeur in metadata.items():
        if not isinstance(valeur, (str, int, float, bool)):
            raise AlbertRequestError(
                f"Métadonnée « {cle} » de type {type(valeur).__name__} : "
                "Albert n'accepte que chaîne, entier, décimal ou booléen."
            )
        if isinstance(valeur, str) and len(valeur) > METADATA_MAX_STRLEN:
            raise AlbertRequestError(
                f"Métadonnée « {cle} » : {len(valeur)} caractères, "
                f"{METADATA_MAX_STRLEN} au plus."
            )
    return metadata


def upload_document(
    client,
    collection_id,
    *,
    filename,
    content,
    content_type="text/markdown",
    metadata=None,
    chunk_size=2048,
    chunk_overlap=200,
    preset_separators="markdown",
):
    """Dépose un fichier dans une collection : Albert le découpe et le vectorise.

    `chunk_overlap` vaut 0 par défaut chez Albert. On le porte à 200
    caractères : sans recouvrement, une phrase coupée en deux fragments n'est
    retrouvée par aucun des deux, et c'est exactement ce qui arrive aux
    définitions — « On entend par *exposition* … » tient rarement dans la
    borne d'un fragment.

    Rend l'identifiant du document créé.
    """
    check_metadata(metadata)
    donnees = {
        "collection_id": str(collection_id),
        "chunk_size": str(chunk_size),
        "chunk_overlap": str(chunk_overlap),
        "preset_separators": preset_separators,
    }
    if metadata:
        # Albert attend un JSON **sérialisé** dans ce champ de formulaire.
        donnees["metadata"] = json.dumps(metadata, ensure_ascii=False)

    payload = client.post_multipart(
        "/v1/documents",
        files={"file": (filename, content, content_type)},
        data=donnees,
        label="document_create",
    )
    return (payload or {}).get("id")


def list_documents(client, *, collection_id=None, name=None, limit=100):
    params = {"limit": min(limit, 100)}
    if collection_id:
        params["collection_id"] = collection_id
    if name:
        params["name"] = name
    return client.get("/v1/documents", params=params, label="documents")


def delete_document(client, document_id):
    return client.delete(f"/v1/documents/{document_id}", label="document_delete")


def add_chunks(client, document_id, chunks):
    """Ajoute des fragments déjà découpés, par paquets de 64.

    Utile quand le découpage doit suivre la structure métier plutôt que la
    longueur : un fragment par champ d'`inputs`, par exemple, chacun portant
    son `kind` en métadonnée pour que la recherche puisse s'y restreindre.
    """
    envoyes = 0
    for debut in range(0, len(chunks), CHUNKS_PAR_APPEL):
        lot = chunks[debut : debut + CHUNKS_PAR_APPEL]
        for fragment in lot:
            check_metadata(fragment.get("metadata"))
        client.post_json(
            f"/v1/documents/{document_id}/chunks",
            {"chunks": lot},
            label="chunks_create",
        )
        envoyes += len(lot)
    return envoyes


# ----------------------------------------------------------------------
# Recherche
# ----------------------------------------------------------------------

def search(
    client,
    query,
    *,
    collection_ids=None,
    document_ids=None,
    limit=10,
    offset=0,
    method=SEMANTIC,
    score_threshold=None,
    rff_k=60,
    metadata_filters=None,
):
    """Fragments pertinents pour une question. Rend la liste des résultats.

    Chaque résultat porte `method`, `score` et `chunk` (avec `content`,
    `document_id`, `collection_id` et les métadonnées). Ce sont ces trois
    informations qui permettent de **citer** la source dans la réponse rendue
    à l'utilisateur, ce qui est la condition pour qu'il puisse vérifier.
    """
    if score_threshold is not None and method != SEMANTIC:
        raise AlbertRequestError(
            f"score_threshold n'a de sens qu'avec la méthode « {SEMANTIC} » : "
            f"avec « {method} », le score est un rang fusionné (RRF), pas une "
            "similarité. Filtrer par pertinence après un reclassement "
            "(search_and_rerank) ou passer en semantic."
        )

    corps = {
        "query": query,
        "limit": min(limit, SEARCH_LIMIT_MAX),
        "offset": offset,
        "method": method,
    }
    if collection_ids:
        corps["collection_ids"] = list(collection_ids)
    if document_ids:
        corps["document_ids"] = list(document_ids)
    if score_threshold is not None:
        corps["score_threshold"] = score_threshold
    if method == HYBRID:
        corps["rff_k"] = rff_k
    if metadata_filters:
        corps["metadata_filters"] = metadata_filters

    payload = client.post_json("/v1/search", corps, label="search")
    return (payload or {}).get("data") or []


def rerank(client, query, documents, *, model=None, top_n=None):
    """Reclasse des textes par pertinence à une question.

    Rend une liste de `{"index", "relevance_score"}` **triée par pertinence
    décroissante** : Albert ne garantit pas l'ordre de sortie, on le pose ici
    pour que l'appelant n'ait pas à y penser.
    """
    if not documents:
        return []
    corps = {
        "query": query,
        "documents": list(documents),
        "model": resolve_model(client, "rerank", name=model),
    }
    if top_n:
        corps["top_n"] = top_n
    payload = client.post_json("/v1/rerank", corps, label="rerank")
    resultats = (payload or {}).get("results") or []
    return sorted(resultats, key=lambda r: r.get("relevance_score") or 0.0, reverse=True)


def search_and_rerank(
    client,
    query,
    *,
    collection_ids=None,
    recall=30,
    keep=5,
    min_relevance=0.3,
    rerank_model=None,
    metadata_filters=None,
):
    """Rappel large puis reclassement — l'enchaînement recommandé.

    `recall` fragments ramenés en `hybrid` (rappel), reclassés, puis au plus
    `keep` retenus au-dessus de `min_relevance`. Rend la liste des résultats
    de recherche conservés, chacun enrichi de `relevance_score`.

    **Le seuil est le garde-fou qui compte.** Une liste vide est un résultat
    légitime : elle veut dire « la documentation indexée ne répond pas à cette
    question ». C'est précisément le cas où il faut le dire à l'utilisateur
    plutôt que de laisser un modèle combler le vide.
    """
    trouves = search(
        client,
        query,
        collection_ids=collection_ids,
        limit=recall,
        method=HYBRID,
        metadata_filters=metadata_filters,
    )
    if not trouves:
        return []

    textes = [(r.get("chunk") or {}).get("content") or "" for r in trouves]
    classement = rerank(client, query, textes, model=rerank_model, top_n=min(keep * 3, len(textes)))

    retenus = []
    for ligne in classement:
        score = ligne.get("relevance_score") or 0.0
        if score < min_relevance:
            continue
        index = ligne.get("index")
        if index is None or index >= len(trouves):
            continue
        resultat = dict(trouves[index])
        resultat["relevance_score"] = score
        retenus.append(resultat)
        if len(retenus) >= keep:
            break
    return retenus


# ----------------------------------------------------------------------
# Vecteurs
# ----------------------------------------------------------------------

def embed(client, inputs, *, model=None, dimensions=None):
    """Vecteurs d'un texte ou d'une liste de textes.

    Rend la liste des vecteurs dans l'ordre des entrées — `data` d'Albert
    porte un `index`, on s'en sert pour réordonner plutôt que de faire
    confiance à l'ordre de la réponse.
    """
    corps = {
        "model": resolve_model(client, "embeddings", name=model),
        "input": inputs,
    }
    if dimensions:
        corps["dimensions"] = dimensions
    payload = client.post_json("/v1/embeddings", corps, label="embeddings")
    lignes = sorted((payload or {}).get("data") or [], key=lambda d: d.get("index") or 0)
    return [ligne.get("embedding") for ligne in lignes]
