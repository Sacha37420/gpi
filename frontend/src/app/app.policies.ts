import { Policy } from '@shared/auth';

/**
 * Application Policies
 *
 * Registre central des règles de visibilité. Les noms de rôles sont ceux que
 * seede la migration backend `0001_initial` et que `/api/user` renvoie dans
 * `roleActifList` : ils sont **en MAJUSCULES**.
 *
 * Les policies déclaraient auparavant 'admin', 'manager', 'verified' en
 * minuscules : aucune ne pouvait correspondre, et aucune n'était utilisée.
 *
 * Les rôles sont **cumulables** — un utilisateur peut en porter plusieurs, et
 * ses droits sont l'union de ce qu'ils accordent. C'est pourquoi les policies
 * ci-dessous listent tous les rôles qui ouvrent l'accès, en OR.
 *
 * Usage dans un composant :
 *   import { adminPolicy } from '../../app.policies';
 * Dans un template :
 *   <button *policy="adminPolicy">Supprimer</button>
 *
 * ⚠️ Une policy masque, elle ne protège pas : l'endpoint backend refuse de
 * toute façon un appel non autorisé (cf `admin_required`).
 */

/** Rôles applicatifs. Source de vérité : migration 0001_initial. */
export const ROLE = {
    /** Lecture seule. */
    GUEST: 'GUEST',
    /** Saisie et import de données. */
    CONTRIBUTEUR: 'CONTRIBUTEUR',
    /** Contributeur + suppressions métier et gabarits de groupe. */
    GESTIONNAIRE: 'GESTIONNAIRE',
    /** Statistiques, exports et performances réelles, en lecture seule. */
    ANALYSTE: 'ANALYSTE',
    /** Administration complète, dont la gestion des rôles. */
    ADMIN: 'ADMIN',
} as const;

export type RoleName = typeof ROLE[keyof typeof ROLE];

/** Rôles qui ouvrent la saisie et l'import de données. */
export const ROLES_SAISIE: string[] = [ROLE.CONTRIBUTEUR, ROLE.GESTIONNAIRE, ROLE.ADMIN];

/** Rôles qui ouvrent les suppressions métier et la configuration des groupes. */
export const ROLES_GESTION: string[] = [ROLE.GESTIONNAIRE, ROLE.ADMIN];

/** Rôles qui ouvrent les analyses et exports. */
export const ROLES_ANALYSE: string[] = [ROLE.ANALYSTE, ROLE.GESTIONNAIRE, ROLE.ADMIN];

// --- Role-based policies ---

/** Administration : gestion des rôles, édition du référentiel de calcul. */
export const adminPolicy = new Policy({ roles: [ROLE.ADMIN] });

/** Gestion : suppressions métier, gabarits de groupe, imports en masse. */
export const gestionnairePolicy = new Policy({ roles: ROLES_GESTION });

/** Saisie : formulaires, imports de bâtiments et de relevés. */
export const contributeurPolicy = new Policy({ roles: ROLES_SAISIE });

/** Analyse : statistiques, exports, performances réelles. */
export const analystePolicy = new Policy({ roles: ROLES_ANALYSE });

// --- Functional policies ---

/** User must be authenticated (any role) */
export const authenticatedPolicy = Policy.authenticated();

/** Public access (always true) */
export const publicPolicy = new Policy({ check: () => true });
