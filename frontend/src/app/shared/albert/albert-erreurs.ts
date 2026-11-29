/**
 * Messages d'erreur des fonctions d'IA, dans les mots de l'utilisateur.
 *
 * Le serveur rend des codes (`ALBERT_INSUFFICIENT_BUDGET`) : utiles au diagnostic,
 * illisibles à l'écran. Toute page qui appelle Albert passe par ici, pour qu'une
 * même panne se lise partout de la même façon et dise quoi faire.
 */

const MESSAGES: Record<string, string> = {
  ALBERT_DISABLED: "L'IA n'est pas activée sur cette plateforme.",
  ALBERT_NOT_CONFIGURED:
    "Aucune clé Albert n'est disponible. Vous pouvez renseigner la vôtre dans « Mes paramètres ».",
  ALBERT_INVALID_KEY:
    "La clé Albert a été refusée. Si vous utilisez une clé personnelle, vérifiez-la dans « Mes paramètres ».",
  ALBERT_ACCOUNT_EXPIRED:
    "Le compte Albert associé à la clé a expiré. Si c'est votre clé personnelle, remplacez-la dans « Mes paramètres ».",
  ALBERT_INSUFFICIENT_BUDGET:
    "Le budget Albert est épuisé. Vous pouvez renseigner votre propre clé dans « Mes paramètres ».",
  ALBERT_RATE_LIMITED: "Trop de demandes envoyées à Albert. Réessayez dans quelques instants.",
  ALBERT_BUSY: "Le modèle est très sollicité. Réessayez dans quelques instants ou choisissez-en un autre.",
  ALBERT_TIMEOUT: "Albert n'a pas répondu à temps. Réessayez, ou choisissez un modèle plus rapide.",
  ALBERT_NETWORK_ERROR: "Albert est injoignable pour le moment. Réessayez plus tard.",
  ALBERT_MODEL_NOT_FOUND: "Ce modèle n'est plus disponible pour votre clé. Choisissez-en un autre.",
  ALBERT_PAYLOAD_TOO_LARGE: "Le contenu envoyé est trop volumineux pour Albert.",
  ALBERT_RESPONSE_TRUNCATED: "La réponse a été coupée car elle était trop longue. Réduisez la demande.",
  ALBERT_INVALID_JSON: "Ce modèle n'a pas répondu au format attendu. Essayez un autre modèle.",
  ALBERT_SCHEMA_VIOLATION: "Ce modèle n'a pas répondu au format attendu. Essayez un autre modèle.",
  ALBERT_UNPROCESSABLE: "Albert n'a pas pu traiter cette demande.",
  ALBERT_BAD_REQUEST: "Albert a refusé cette demande.",
  ALBERT_ERROR: "Albert a rencontré une erreur. Réessayez plus tard.",
  AGENT_NON_AUTORISE: "Votre rôle ne permet pas d'utiliser cet agent sur ce parc.",
  AGENT_INCONNU: "Cet agent n'existe plus. Rechargez la page.",
  CONTEXTE_TROP_VOLUMINEUX: "Le contenu de la page est trop volumineux pour être transmis à l'agent.",
};

/** Un code se reconnaît à sa forme ; tout autre texte est déjà un message lisible. */
const FORME_DE_CODE = /^[A-Z][A-Z0-9_]+$/;

/** Code d'erreur porté par une réponse du serveur, s'il y en a un. */
export function codeErreurIa(erreur: unknown): string | null {
  const texte = texteErreur(erreur);
  return texte && FORME_DE_CODE.test(texte) ? texte : null;
}

/** Message à afficher pour une erreur d'appel à une fonction d'IA. */
export function messageErreurIa(erreur: unknown, parDefaut = "Le service d'IA n'a pas pu répondre."): string {
  const texte = texteErreur(erreur);
  if (!texte) return parDefaut;
  if (!FORME_DE_CODE.test(texte)) return texte;
  return MESSAGES[texte] ?? parDefaut;
}

function texteErreur(erreur: unknown): string | null {
  if (typeof erreur === 'string') return erreur.trim() || null;
  const corps = (erreur as { error?: unknown } | null | undefined)?.error;
  if (typeof corps === 'string') return corps.trim() || null;
  const code = (corps as { error?: unknown } | null | undefined)?.error;
  if (typeof code === 'string') return code.trim() || null;
  const message = (corps as { message?: unknown } | null | undefined)?.message;
  return typeof message === 'string' ? message.trim() || null : null;
}
