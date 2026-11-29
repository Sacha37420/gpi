"""
Catalogue des modèles Albert — découvert, jamais écrit en dur.

`/v1/models` rend, pour chaque modèle servi : son `id`, son `type`, ses
`aliases`, sa `max_context_length` et ses `costs` (par million de jetons).
Cette liste est **propre à la clé** et change sans préavis : Albert est un
routeur devant des moteurs d'inférence qui vont et viennent.

D'où la règle de ce module : **aucun identifiant de modèle n'est inscrit dans
le code**. Un nom épinglé dans la configuration (`ALBERT_MODEL_TEXT`, etc.)
est vérifié contre le catalogue avant usage, pour qu'un retrait côté Albert
produise un message explicite au démarrage d'un appel plutôt qu'un 404
inexpliqué au milieu d'un traitement. Sans nom épinglé, le choix est fait
ici, de façon déterministe, et **journalisé** : une sélection automatique qui
change en silence d'un déploiement à l'autre rendrait les résultats
incomparables.

`max_context_length` n'est pas un détail : c'est elle qui dit combien de
texte OCRisé on peut soumettre. `mistral_pdf_process.py` tronque à 60 000
caractères en dur ; `context_budget()` permet de calculer cette borne à
partir du modèle réellement servi.

**Un cache par clé.** Deux utilisateurs aux clés différentes ne voient pas les
mêmes modèles : leur montrer le catalogue de l'autre ferait choisir un modèle
que leur clé ne peut pas appeler. La clé personnelle n'entre dans le nom du
cache que par son empreinte, et le cache de la clé du serveur garde son nom.
"""

import logging

from django.conf import settings
from django.core.cache import cache

from .errors import AlbertModelNotFound

logger = logging.getLogger("pyabcd.albert")

CACHE_KEY = "albert:models:v1"

#: Rôles fonctionnels de pyabcd -> `type` de modèle attendu par Albert
#: (énumération `RouterType` de son schéma OpenAPI).
ROLES = {
    "text": "text-generation",
    "vision": "image-text-to-text",
    "ocr": "image-to-text",
    "embeddings": "text-embeddings-inference",
    "rerank": "text-classification",
    "audio": "automatic-speech-recognition",
}

#: Réglage portant le nom épinglé pour chaque rôle.
PINNED_SETTING = {
    "text": "ALBERT_MODEL_TEXT",
    "vision": "ALBERT_MODEL_VISION",
    "ocr": "ALBERT_MODEL_OCR",
    "embeddings": "ALBERT_MODEL_EMBEDDINGS",
    "rerank": "ALBERT_MODEL_RERANK",
    "audio": "ALBERT_MODEL_AUDIO",
}

#: Marge sous `max_context_length` : le gabarit de prompt, les instructions et
#: la réponse attendue partagent la même fenêtre que la source. Trois quarts
#: pour l'entrée laissent de quoi répondre sans toucher `finish_reason=length`.
CONTEXT_INPUT_SHARE = 0.75

#: Caractères par jeton, approximation prudente pour du français. Sert à
#: borner une source *avant* l'appel ; Albert ne propose pas de comptage de
#: jetons, et surestimer la densité ferait tronquer la réponse.
CHARS_PER_TOKEN = 3.0


def _cle_de_cache(portee=""):
    """Nom du cache d'une portée. Sans portée : celui de la clé du serveur."""
    return f"{CACHE_KEY}:{portee}" if portee else CACHE_KEY


def list_models(client, *, force=False):
    """Catalogue complet de la clé du client, mémorisé `ALBERT_CATALOG_TTL` secondes.

    Le cache est partagé par tous les clients du processus qui emploient la même
    clé : le catalogue ne dépend que d'elle, et le recharger à chaque appel
    ajouterait un aller-retour à chaque extraction de PDF.
    """
    ttl = getattr(settings, "ALBERT_CATALOG_TTL", 600)
    # Une doublure de client réduite à `get` compte comme la clé du serveur.
    cle_cache = _cle_de_cache(getattr(client, "portee_cache", ""))
    if not force:
        en_cache = cache.get(cle_cache)
        if en_cache is not None:
            return en_cache

    payload = client.get("/v1/models", label="models")
    modeles = [m for m in (payload or {}).get("data") or [] if m.get("id")]
    cache.set(cle_cache, modeles, ttl)
    return modeles


def models_for_role(client, role, *, force=False):
    """Modèles servant un rôle fonctionnel donné."""
    attendu = ROLES.get(role)
    if attendu is None:
        raise ValueError(f"Rôle de modèle inconnu : {role!r} (connus : {sorted(ROLES)})")
    return [m for m in list_models(client, force=force) if m.get("type") == attendu]


def find_model(client, name, *, force=False):
    """Modèle portant ce nom, par `id` ou par alias. `None` s'il n'existe pas."""
    if not name:
        return None
    for modele in list_models(client, force=force):
        if modele.get("id") == name or name in (modele.get("aliases") or []):
            return modele
    return None


def resolve_model(client, role, *, name=None):
    """Nom de modèle à employer pour ce rôle. Lève plutôt que de deviner.

    Trois sources, dans cet ordre : le `name` passé par l'appelant, le réglage
    épinglé du rôle, puis le choix automatique. Les deux premières sont
    vérifiées contre le catalogue — un nom absent donne un message qui liste
    ce qui est réellement disponible, au lieu du 404 laconique d'Albert.
    """
    demande = name or (getattr(settings, PINNED_SETTING[role], "") or "").strip()
    candidats = models_for_role(client, role)

    if demande:
        trouve = find_model(client, demande)
        if trouve is None:
            raise AlbertModelNotFound(
                f"Le modèle « {demande} » (rôle {role}) est absent du catalogue Albert "
                f"de cette clé. Modèles de ce rôle actuellement servis : "
                f"{', '.join(m['id'] for m in candidats) or 'aucun'}.",
                model=demande,
            )
        attendu = ROLES[role]
        if trouve.get("type") and trouve["type"] != attendu:
            raise AlbertModelNotFound(
                f"Le modèle « {demande} » est de type {trouve['type']}, "
                f"or le rôle {role} exige {attendu}.",
                model=demande,
            )
        return trouve["id"]

    if not candidats:
        raise AlbertModelNotFound(
            f"Aucun modèle de type {ROLES[role]} n'est servi pour cette clé Albert "
            f"(rôle {role}). Vérifier les droits de la clé avec /v1/me."
        )

    choisi = _auto_select(candidats)
    logger.info(
        "albert catalogue role=%s choix_automatique=%s candidats=%s "
        "(épingler %s pour figer ce choix)",
        role,
        choisi["id"],
        ",".join(m["id"] for m in candidats),
        PINNED_SETTING[role],
    )
    return choisi["id"]


def ordonner(candidats):
    """Modèles triés : plus grande fenêtre, puis moins cher, puis ordre alphabétique.

    L'ordre des critères n'est pas neutre. La fenêtre vient d'abord parce que
    le besoin dominant de pyabcd est de soumettre de longs documents OCRisés :
    un modèle moins coûteux mais trop étroit ferait tronquer la source, et une
    source tronquée produit des extractions silencieusement incomplètes. Le
    tri alphabétique final n'a aucune valeur métier : il est là pour que deux
    déploiements aux catalogues identiques choisissent les mêmes modèles.

    Rendu en liste, et non réduit à son premier élément, parce que le banc
    d'essai (`documents.bench`) compare les *trois premiers* : son choix par
    défaut doit être le même ordre que celui du choix automatique, sans quoi
    on comparerait trois modèles au hasard et le rapport ne serait pas
    reproductible d'un déploiement à l'autre.
    """
    def cle(modele):
        couts = modele.get("costs") or {}
        total = (couts.get("prompt_tokens") or 0.0) + (couts.get("completion_tokens") or 0.0)
        return (-(modele.get("max_context_length") or 0), total, modele.get("id") or "")

    return sorted(candidats, key=cle)


def _auto_select(candidats):
    """Modèle retenu pour un rôle, à défaut de nom épinglé."""
    return ordonner(candidats)[0]


def context_budget(client, model_name, *, reserve_tokens=0):
    """Nombre de caractères de source qu'on peut raisonnablement soumettre.

    Rend `None` quand Albert ne déclare pas de `max_context_length` pour ce
    modèle : l'appelant garde alors sa propre borne plutôt que d'en inventer
    une. `reserve_tokens` retranche ce qu'on sait devoir écrire en plus de la
    source (gabarit d'instructions, liste de champs, schéma de sortie).
    """
    modele = find_model(client, model_name)
    fenetre = (modele or {}).get("max_context_length")
    if not fenetre:
        return None
    jetons_entree = int(fenetre * CONTEXT_INPUT_SHARE) - max(0, reserve_tokens)
    if jetons_entree <= 0:
        return 0
    return int(jetons_entree * CHARS_PER_TOKEN)


def invalidate(portee=""):
    """Oublie un catalogue — après un changement de clé ou de droits.

    Sans argument, celui de la clé du serveur ; sinon celui de la portée donnée
    (`client.portee_de_cle`). Les autres clés gardent le leur.
    """
    cache.delete(_cle_de_cache(portee))
