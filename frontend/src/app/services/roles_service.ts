import { Injectable, computed, inject } from '@angular/core';
import { Observable } from 'rxjs';
import { map } from 'rxjs/operators';
import { ApplicationConfigService, UserService } from '@cadriciel/core';
import { BackendRequestManager } from '../shared/backend-request-manager';

/** Un rôle du catalogue (table `roles`). */
export interface RoleRow {
  id: number;
  name: string;
}

/** Un utilisateur et les rôles qu'il porte (table `profil`). */
export interface UserRoles {
  id: number;
  email: string;
  roles: string[];
}

/** Réponse de GET /v1/authme. */
export interface MeResponse {
  email: string | null;
  roles: string[];
  is_admin: boolean;
}

/**
 * Rôles applicatifs : ceux de l'utilisateur courant, et leur administration.
 *
 * Les rôles sont **cumulables** et font autorité côté backend (table `profil`).
 * Pour l'utilisateur courant, on lit `UserService.currentUser().roleActifList`,
 * déjà alimenté par `/api/user` au moment de la connexion : c'est la même
 * source que les policies et le RoleGuard, et cela évite un second appel
 * réseau qui pourrait diverger.
 */
@Injectable({ providedIn: 'root' })
export class RolesService {
  private backendRequestManager = inject(BackendRequestManager);
  private applicationConfigService = inject(ApplicationConfigService);
  private userService = inject(UserService);

  /** Rôles de l'utilisateur courant, en signal (réactif à la connexion). */
  readonly currentRoles = computed<string[]>(
    () => this.userService.currentUser()?.roleActifList ?? []
  );

  /** True si l'utilisateur courant porte au moins un des rôles demandés. */
  hasAnyRole(...names: string[]): boolean {
    const roles = this.currentRoles();
    return names.some(name => roles.includes(name));
  }

  /**
   * Capacités, en signaux — à utiliser dans les templates.
   *
   * Lire un signal dans un template rend celui-ci réactif : l'élément
   * apparaît dès que `/api/user` a répondu. La directive `*policy` suit
   * désormais le même signal et convient tout autant ; ces capacités sont
   * plus directes quand la condition tient en un mot (« peut saisir »), la
   * directive quand elle se compose (`Policy.any`, `else`).
   *
   * La hiérarchie est celle du backend (`autorization.contributeur()` et
   * consorts) — les deux doivent rester d'accord, sinon on masque un bouton
   * qui marche, ou on en montre un qui sera refusé.
   */
  readonly peutSaisir = computed(
    () => this.hasAnyRole('CONTRIBUTEUR', 'GESTIONNAIRE', 'ADMIN')
  );

  /** Opérations de masse et suppressions : rôle GESTIONNAIRE. */
  readonly peutGerer = computed(() => this.hasAnyRole('GESTIONNAIRE', 'ADMIN'));

  /** Référentiel, cartes, comptes : rôle ADMIN. */
  readonly estAdmin = computed(() => this.hasAnyRole('ADMIN'));

  /**
   * Rôles de l'utilisateur courant lus directement au backend.
   *
   * À n'utiliser que pour vérifier l'état réel après une modification des
   * rôles : en usage courant, `currentRoles()` suffit et ne coûte rien.
   */
  fetchMe(): Observable<MeResponse> {
    return this.backendRequestManager.get<MeResponse>(
      this.applicationConfigService.getEndpointFor('/v1/authme')
    );
  }

  /** Catalogue des rôles attribuables. Réservé aux administrateurs. */
  getRoles(): Observable<RoleRow[]> {
    return this.backendRequestManager
      .get<{ roles: RoleRow[] }>(this.applicationConfigService.getEndpointFor('/v1/authroleslist'))
      .pipe(map(res => res?.roles ?? []));
  }

  /** Tous les utilisateurs connus et leurs rôles. Réservé aux administrateurs. */
  getUsers(): Observable<UserRoles[]> {
    return this.backendRequestManager
      .get<{ users: UserRoles[] }>(this.applicationConfigService.getEndpointFor('/v1/adminuserslist'))
      .pipe(map(res => res?.users ?? []));
  }

  /**
   * Remplace l'ensemble des rôles d'un utilisateur.
   *
   * La liste envoyée est l'état voulu, pas un delta : une liste vide retire
   * tous les rôles. Le backend refuse de retirer le dernier ADMIN.
   */
  setUserRoles(userId: number, roles: string[]): Observable<UserRoles> {
    return this.backendRequestManager.post<UserRoles>(
      this.applicationConfigService.getEndpointFor('/v1/adminusersetroles'),
      { user_id: userId, roles },
      { headers: { 'Content-Type': 'application/json' } }
    );
  }
}
