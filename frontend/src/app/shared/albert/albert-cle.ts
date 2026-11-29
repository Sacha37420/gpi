import { HttpInterceptorFn, HttpRequest } from '@angular/common/http';
import { Injectable, inject } from '@angular/core';
import { ApplicationConfigService } from '@cadriciel/core';
import { OAuthService } from 'angular-oauth2-oidc';

/**
 * La clé d'API Albert personnelle vit ici, dans le navigateur.
 *
 * Le serveur ne la conserve pas : il la reçoit avec chaque requête d'IA, le temps de
 * la traiter, et emploie la clé de l'application quand il n'en reçoit aucune.
 *
 * Elle est rangée **par compte**, pour que sur un poste partagé le suivant à se
 * connecter ne dépense pas le budget du précédent. Elle reste en place après la
 * déconnexion, en clair comme tout ce que contient `localStorage` : c'est pourquoi
 * « Mes paramètres » invite à la retirer d'un poste partagé.
 */

export const ENTETE_CLE_ALBERT = 'X-Albert-Key';

const PREFIXE_STOCKAGE = 'pyabcd.albert.cle.';

/** Mêmes bornes que le serveur (`pyabcd/cle_albert.py`). */
const FORME_CLE = /^[A-Za-z0-9._~+/-]+=*$/;
const LONGUEUR_MIN = 16;
const LONGUEUR_MAX = 4096;

const CARACTERES_APERCU = 4;

/** Requêtes qui peuvent appeler Albert. Tout nouvel endpoint d'IA doit en relever. */
const CHEMIN_IA = /\/v1\/(?:albert|agent|enrichment)/;

const ENVOI_EN_TACHE_DE_FOND = /\/v1\/async\/dispatch(?:_file)?$/;

export function formeDeCleValide(cle: string): boolean {
  return cle.length >= LONGUEUR_MIN && cle.length <= LONGUEUR_MAX && FORME_CLE.test(cle);
}

/**
 * Où la clé a pu être retenue : dans le navigateur, seulement pour cette page si le
 * navigateur refuse de stocker, ou nulle part si le compte n'a pas pu être identifié.
 */
export type ConservationCle = 'navigateur' | 'page' | 'impossible';

@Injectable({ providedIn: 'root' })
export class CleAlbertService {
  private readonly oauth = inject(OAuthService);

  /** En navigation privée, ou données de site bloquées, `localStorage` lève. */
  private readonly enMemoire = new Map<string, string>();

  /** La clé du compte connecté dans ce navigateur, ou `null`. */
  lire(): string | null {
    const emplacement = this.emplacement();
    if (!emplacement) return null;
    const cle = this.enMemoire.get(emplacement) ?? this.lireStockage(emplacement);
    // Une valeur abîmée ferait échouer l'envoi de l'en-tête : elle ne compte pas.
    return cle !== null && formeDeCleValide(cle) ? cle : null;
  }

  /** Fin de la clé, par exemple « …a1b2 », pour que l'utilisateur la reconnaisse. */
  apercu(): string | null {
    const cle = this.lire();
    return cle ? `…${cle.slice(-CARACTERES_APERCU)}` : null;
  }

  enregistrer(cle: string): ConservationCle {
    const emplacement = this.emplacement();
    if (!emplacement) return 'impossible';
    try {
      localStorage.setItem(emplacement, cle);
      this.enMemoire.delete(emplacement);
      return 'navigateur';
    } catch {
      this.enMemoire.set(emplacement, cle);
      return 'page';
    }
  }

  retirer(): void {
    const emplacement = this.emplacement();
    if (!emplacement) return;
    this.enMemoire.delete(emplacement);
    try {
      localStorage.removeItem(emplacement);
    } catch {
      // Stockage indisponible : la clé n'y a donc pas été écrite.
    }
  }

  /** `sub` plutôt que l'email : il ne change pas, et ne dit rien de la personne. */
  private emplacement(): string | null {
    const sujet = (this.oauth.getIdentityClaims() as { sub?: unknown } | null)?.sub;
    return typeof sujet === 'string' && sujet ? `${PREFIXE_STOCKAGE}${sujet}` : null;
  }

  private lireStockage(emplacement: string): string | null {
    try {
      return localStorage.getItem(emplacement);
    } catch {
      return null;
    }
  }
}

/** Pour une tâche de fond, ce qui compte est la requête qu'elle exécutera. */
function cheminVise(req: HttpRequest<unknown>): string {
  if (!ENVOI_EN_TACHE_DE_FOND.test(req.url)) return req.url;
  const corps = req.body;
  const chemin = corps instanceof FormData
    ? corps.get('path')
    : (corps as { path?: unknown } | null)?.path;
  return typeof chemin === 'string' ? chemin : '';
}

/**
 * Joint la clé aux requêtes d'IA, et à elles seules. Elle ne part jamais vers un autre
 * serveur que celui de l'application.
 *
 * Une requête qui porte déjà l'en-tête est laissée telle quelle : c'est la vérification
 * d'une nouvelle clé, qui ne doit pas être remplacée par l'ancienne.
 */
export const cleAlbertInterceptor: HttpInterceptorFn = (req, next) => {
  if (req.headers.has(ENTETE_CLE_ALBERT) || !CHEMIN_IA.test(cheminVise(req))) {
    return next(req);
  }
  if (!req.url.startsWith(inject(ApplicationConfigService).getEndpointFor('/v1/'))) {
    return next(req);
  }
  const cle = inject(CleAlbertService).lire();
  return next(cle ? req.clone({ setHeaders: { [ENTETE_CLE_ALBERT]: cle } }) : req);
};
