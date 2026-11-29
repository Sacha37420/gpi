import { Injectable } from '@angular/core';
import { Observable, of } from 'rxjs';
import { map, shareReplay, catchError } from 'rxjs/operators';
import { ApplicationConfigService } from '@cadriciel/core';
import { BackendRequestManager } from '../shared/backend-request-manager';

/** Réponse de l'endpoint GET /v1/authisadmin. */
export interface IsAdminResponse {
  is_admin: boolean;
  email: string | null;
}

/**
 * Indique si l'utilisateur courant est administrateur *selon le backend*
 * (autorization.admin() : porte le rôle ADMIN dans la table `profil`).
 *
 * À utiliser pour conditionner l'affichage des actions réservées aux admins
 * (ex. l'export Excel « avec formules »). Les deux définitions de « admin »
 * ne divergent plus : `adminPolicy` (app.policies.ts) et `roleActifList`
 * lisent désormais la même table que le backend. Ce service reste utile quand
 * on veut la réponse du serveur plutôt que le profil chargé à la connexion —
 * après un changement de rôles, par exemple.
 *
 * ⚠️ Masquer un bouton n'est pas une protection : l'endpoint sécurisé refuse
 * de toute façon un non-admin (cf `admin_required`).
 */
@Injectable({ providedIn: 'root' })
export class AdminService {
  private isAdmin$?: Observable<boolean>;

  constructor(
    private backendRequestManager: BackendRequestManager,
    private applicationConfigService: ApplicationConfigService,
  ) {}

  /**
   * True si l'utilisateur courant est admin. Résultat mis en cache
   * (shareReplay) : un seul appel réseau, partagé par tous les abonnés pour la
   * durée de vie du service (singleton providedIn: 'root'). En cas d'erreur
   * (réseau, 401...), renvoie false — on masque le bouton par défaut.
   */
  isAdmin(): Observable<boolean> {
    if (!this.isAdmin$) {
      const url = this.applicationConfigService.getEndpointFor('/v1/authisadmin');
      this.isAdmin$ = this.backendRequestManager.get<IsAdminResponse>(url).pipe(
        map(res => !!res?.is_admin),
        catchError(() => of(false)),
        shareReplay(1),
      );
    }
    return this.isAdmin$;
  }
}
