"""
Génération de texte et **sortie structurée** sur `/v1/chat/completions`.

C'est la couche qui porte la fiabilité. Quatre garde-fous s'y empilent, et
aucun ne remplace les trois autres :

1. **Schéma imposé à la génération.** `response_format={"type":
   "json_schema", ...}` contraint le décodage du modèle. C'est le garde-fou le
   plus efficace — et le seul qu'on ne contrôle pas : son application dépend
   du moteur servi derrière le routeur Albert, et le drapeau `strict` vaut
   `false` par défaut dans son schéma.
2. **Troncature détectée.** `finish_reason == "length"` fait échouer l'appel.
   Sans ce test, un JSON amputé de ses derniers champs passe pour une
   extraction qui n'a « rien trouvé » : l'erreur la plus coûteuse, parce
   qu'elle est indiscernable d'un résultat normal.
3. **Schéma revérifié localement** (`json_guard`), parce que (1) n'est pas
   garanti. Les violations sont nommées, pas seulement comptées.
4. **Une reprise, au plus**, en réinjectant les violations. Elle rattrape le
   cas « modèle qui n'honore pas `strict` » sans masquer une erreur
   structurelle : si la seconde réponse est également hors schéma, l'appel
   échoue et le dit. Mettre `repair_attempts=0` pour l'interdire.

Ce que cette couche ne fait **pas** : vérifier que les valeurs rendues sont
*vraies*. Un modèle peut produire un JSON parfaitement conforme et inventé.
C'est l'objet de `grounding.py`, et c'est indispensable partout où une
réponse alimente la base.
"""

import json
import logging

from .catalog import resolve_model
from .client import AlbertClient, AlbertUsage
from .errors import AlbertInvalidJson, AlbertSchemaViolation, AlbertTruncated
from .json_guard import validate

logger = logging.getLogger("pyabcd.albert")

#: Température nulle partout par défaut. Les usages de pyabcd sont des
#: extractions et des reformulations contraintes, pas de la rédaction libre :
#: on veut qu'un même document traité deux fois donne deux fois la même chose.
DEFAULT_TEMPERATURE = 0.0

#: Graine fixe, pour la même raison. Albert la transmet au moteur en
#: « best effort » — elle ne garantit rien, elle réduit la dispersion.
DEFAULT_SEED = 20260821


def build_messages(system, user):
    """Deux messages, rôle système puis rôle utilisateur.

    La séparation n'est pas cosmétique : les instructions et les interdits
    tiennent dans le message système, la donnée à traiter dans celui de
    l'utilisateur. Un modèle respecte mieux une consigne qui n'est pas noyée
    dans 50 000 caractères d'OCR, et la trace distingue alors le gabarit
    (stable) de la source (variable).
    """
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


def chat_text(
    messages,
    *,
    client=None,
    model=None,
    temperature=DEFAULT_TEMPERATURE,
    max_tokens=None,
    seed=DEFAULT_SEED,
    stop=None,
    timeout=None,
):
    """Génération libre. Rend `(texte, usage, meta)`.

    À réserver à ce qui est destiné à être relu par un humain : résumé,
    reformulation, aide à la rédaction. Tout ce qui repart vers la base passe
    par `chat_json`.
    """
    propre, client_local = _client(client)
    try:
        modele = _model(propre, model)
        payload = {
            "model": modele,
            "messages": messages,
            "temperature": temperature,
            "n": 1,
        }
        if max_tokens:
            payload["max_completion_tokens"] = max_tokens
        if seed is not None:
            payload["seed"] = seed
        if stop:
            payload["stop"] = stop

        reponse = propre.post_json("/v1/chat/completions", payload, label="chat", timeout=timeout)
        choix = _first_choice(reponse)
        _refuse_truncated(choix, modele)
        texte = (choix.get("message") or {}).get("content") or ""
        return texte, AlbertUsage.from_response(reponse), _meta(reponse, choix, modele)
    finally:
        if client_local:
            propre.close()


def chat_json(
    messages,
    *,
    schema,
    schema_name,
    client=None,
    model=None,
    temperature=DEFAULT_TEMPERATURE,
    max_tokens=None,
    seed=DEFAULT_SEED,
    strict=True,
    repair_attempts=1,
    timeout=None,
):
    """Génération contrainte par un schéma JSON. Rend `(donnees, usage, meta)`.

    `schema` est un JSON Schema au sous-ensemble que `json_guard` sait
    vérifier : objet, propriétés, requis, listes fermées (`enum`), tableaux,
    bornes. Le garder dans ce sous-ensemble est volontaire — un schéma plus
    subtil que son validateur ne serait plus vérifié localement, et la
    garantie retomberait entièrement sur le moteur d'inférence.

    `usage` cumule la reprise éventuelle : c'est le coût réel de l'appel, pas
    celui de sa dernière tentative.
    """
    propre, client_local = _client(client)
    cumul = AlbertUsage()
    try:
        modele = _model(propre, model)
        format_reponse = {
            "type": "json_schema",
            "json_schema": {"name": schema_name, "schema": schema, "strict": bool(strict)},
        }
        conversation = list(messages)
        violations = []

        for tentative in range(repair_attempts + 1):
            payload = {
                "model": modele,
                "messages": conversation,
                "temperature": temperature,
                "response_format": format_reponse,
                "n": 1,
            }
            if max_tokens:
                payload["max_completion_tokens"] = max_tokens
            if seed is not None:
                payload["seed"] = seed

            reponse = propre.post_json(
                "/v1/chat/completions",
                payload,
                label="chat_json" if tentative == 0 else "chat_json_reprise",
                timeout=timeout,
            )
            cumul = cumul + AlbertUsage.from_response(reponse)
            choix = _first_choice(reponse)
            # La troncature n'est jamais rattrapable par une reprise : le
            # prompt est déjà trop long, le redemander ne ferait que payer deux
            # fois le même échec.
            _refuse_truncated(choix, modele)
            brut = (choix.get("message") or {}).get("content") or ""

            try:
                donnees = _loads(brut)
            except AlbertInvalidJson as exc:
                violations = [f"JSON illisible : {exc.detail}"]
            else:
                violations = validate(donnees, schema)
                if not violations:
                    return donnees, cumul, _meta(reponse, choix, modele)

            if tentative < repair_attempts:
                logger.warning(
                    "albert chat_json hors schéma (tentative %s/%s) modele=%s violations=%s",
                    tentative + 1,
                    repair_attempts + 1,
                    modele,
                    violations[:5],
                )
                conversation = conversation + [
                    {"role": "assistant", "content": brut},
                    {"role": "user", "content": _repair_prompt(violations)},
                ]

        raise AlbertSchemaViolation(
            "La réponse d'Albert reste hors du schéma demandé après reprise.",
            violations=violations,
            model=modele,
        )
    finally:
        if client_local:
            propre.close()


def _repair_prompt(violations):
    """Consigne de reprise : nomme les écarts, ne réexplique pas la tâche.

    Répéter la tâche entière inviterait le modèle à tout reprendre, donc à
    changer des valeurs qui étaient justes. On ne demande que la mise en
    conformité, à contenu constant.
    """
    liste = "\n".join(f"- {v}" for v in violations[:15])
    return (
        "Ta réponse précédente ne respecte pas le schéma imposé. Écarts relevés :\n"
        f"{liste}\n\n"
        "Renvoie le MÊME contenu, corrigé pour respecter exactement le schéma. "
        "Ne change aucune valeur qui était déjà conforme, n'en ajoute aucune, "
        "n'en invente aucune pour combler un champ requis : si une information "
        "est absente de la source, laisse le champ vide ou omets-le selon ce que "
        "le schéma autorise. Réponds uniquement par l'objet JSON."
    )


def _loads(brut):
    """Analyse le JSON, en tolérant une clôture en bloc de code.

    Certains modèles encadrent leur sortie de ```json … ``` malgré la consigne.
    Le retirer est un nettoyage de forme, pas une correction de contenu : on
    ne touche à rien d'autre, et un JSON réellement invalide échoue.
    """
    texte = (brut or "").strip()
    if texte.startswith("```"):
        lignes = texte.splitlines()
        if len(lignes) >= 2:
            lignes = lignes[1:]
            if lignes and lignes[-1].strip().startswith("```"):
                lignes = lignes[:-1]
            texte = "\n".join(lignes).strip()
    try:
        return json.loads(texte)
    except ValueError as exc:
        raise AlbertInvalidJson(
            "Albert n'a pas renvoyé un JSON analysable.",
            detail=f"{exc} | début de la réponse : {texte[:200]}",
        ) from exc


def _first_choice(reponse):
    choix = (reponse or {}).get("choices") or []
    if not choix:
        raise AlbertInvalidJson(
            "Réponse d'Albert sans `choices`.",
            detail=json.dumps(reponse, ensure_ascii=False)[:300],
        )
    return choix[0]


def _refuse_truncated(choix, modele):
    if choix.get("finish_reason") == "length":
        raise AlbertTruncated(
            "La réponse a atteint la limite de jetons et a été coupée : "
            "réduire la source soumise ou relever max_tokens.",
            model=modele,
        )


def _meta(reponse, choix, modele):
    return {
        "model": reponse.get("model") or modele,
        "finish_reason": choix.get("finish_reason"),
        "id": reponse.get("id"),
    }


def _client(client):
    """Rend `(client, faut_il_le_fermer)` — un appelant peut fournir le sien."""
    if client is not None:
        return client, False
    return AlbertClient(), True


def _model(client, model):
    return resolve_model(client, "text", name=model)
