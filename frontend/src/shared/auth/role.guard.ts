import { Injectable, inject } from '@angular/core';
import { CanActivate, ActivatedRouteSnapshot, RouterStateSnapshot, Router, UrlTree } from '@angular/router';
import { UserService } from '@cadriciel/core';
import { AuthService } from './auth.service';

/**
 * RoleGuard - Protects routes based on user roles
 *
 * Usage in routes:
 * {
 *   path: 'admin',
 *   canActivate: [AuthGuard, RoleGuard],
 *   data: { roles: ['admin', 'manager'] }  // User must have at least one of these roles
 * }
 *
 * File naming convention:
 * - dashboard@admin.page.ts → requires 'admin' role (single role)
 *
 * For multiple roles, use a .route.ts file:
 * // dashboard.route.ts
 * export const RouteMeta = {
 *     data: { roles: ['admin', 'manager'] }
 * };
 *
 * Le garde **attend le profil** avant de juger. Lu de façon synchrone, il voyait
 * des rôles vides après chaque connexion ou rechargement, et renvoyait à
 * l'accueil depuis toutes les pages réservées à un rôle.
 */
@Injectable({
    providedIn: 'root'
})
export class RoleGuard implements CanActivate {
    private userService = inject(UserService);
    private authService = inject(AuthService);
    private router = inject(Router);

    async canActivate(route: ActivatedRouteSnapshot, state: RouterStateSnapshot): Promise<boolean | UrlTree> {
        const requiredRoles = route.data['roles'] as string[] | undefined;

        // If no roles required, allow access
        if (!requiredRoles || requiredRoles.length === 0) {
            return true;
        }

        const profileAvailable = await this.authService.whenProfileReady();
        if (!profileAvailable) {
            // Sans session, c'est AuthGuard qui lance la connexion et conservera
            // l'adresse demandée : ne pas y superposer une redirection.
            if (!this.authService.isAuthenticated()) {
                return false;
            }
            return this.router.createUrlTree(['/app/acces-refuse'], {
                queryParams: { page: state.url, raison: 'profil' }
            });
        }

        // Get user roles from UserService (roleActifList in this implementation)
        // currentUser is a Signal, call it as a function
        const userRoles: string[] = this.userService.currentUser()?.roleActifList ?? [];

        // Check if user has at least one of the required roles
        const hasRole = requiredRoles.some(role => userRoles.includes(role));

        if (hasRole) {
            return true;
        }

        // Un refus se dit : renvoyer à l'accueil laissait croire à une panne de navigation.
        console.warn(`RoleGuard: Access denied. Required roles: [${requiredRoles.join(', ')}], User roles: [${userRoles.join(', ')}]`);
        return this.router.createUrlTree(['/app/acces-refuse'], {
            queryParams: { page: state.url }
        });
    }
}
