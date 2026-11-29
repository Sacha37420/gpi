import { inject } from '@angular/core';
import { RedirectFunction, Router, Routes } from '@angular/router';
import { AUTO_ROUTES } from './app.routes.gen';
import { CeremaLayout } from '@shared/layouts/cerema-layout/components/cerema.layout';
import { EmptyLayoutComponent } from '@shared/layouts/empty-layout/empty.layout';
import { AuthGuard } from '@shared/auth/auth.guard';

import { HomeComponent } from './pages/home/home.component';
import { AdminRoutes } from './pages/admin/routes';
import { BatDataRoutes } from './pages/batdata/routes';
import { RealPerformancesRoutes } from './pages/real-performances/routes';
import { ThermalBalanceRoutes } from './pages/thermal-balance/routes';
import { FilterComponent } from './pages/filter/filter.component';
import { publicRoutes } from './pages/public-access/routes';
import { AccesRefuseComponent } from './pages/errors/acces-refuse.component';
import { PageIntrouvableComponent } from './pages/errors/page-introuvable.component';

/**
 * Sections servies à la racine avant leur passage sous `/app`. Leurs adresses
 * survivent dans des favoris et des documents : elles sont redirigées avec la
 * suite du chemin, la requête et le fragment.
 */
const SECTIONS_DEPLACEES = ['batdata', 'real-performances', 'thermal-balance', 'admin', 'filter'];

/**
 * Un `UrlTree` plutôt qu'une chaîne : une redirection absolue écrite en chaîne
 * perdrait les paramètres de requête, donc les filtres d'un lien partagé.
 */
const versApplication = (section: string): RedirectFunction =>
    ({ url, queryParams, fragment }) => inject(Router).createUrlTree(
        ['/app', section, ...url.map(segment => segment.path)],
        { queryParams, fragment: fragment ?? undefined }
    );

export const routes: Routes = [
    { path: '', redirectTo: 'home', pathMatch: 'full' },

    // Routes générées par le processor file-based (pages *.page.ts).
    // Vide tant que le projet utilise le routing manuel ci-dessous.
    ...AUTO_ROUTES,

    // Accès public par clé (utilisateurs externes) — hors layout applicatif.
    { path: 'public-access', children: publicRoutes },

    // Accueil + pages d'authentification — hors layout applicatif.
    {
        path: '',
        component: EmptyLayoutComponent,
        children: [
            { path: 'home', component: HomeComponent },
            { path: 'login', loadComponent: () => import('@shared/auth/login-page').then(m => m.LoginPage) },
            { path: 'deconnexion', loadComponent: () => import('@shared/auth/logout-page').then(m => m.LogoutPage) }
        ]
    },

    // Sections applicatives dans le layout Cerema (menu + topbar), protégées.
    {
        path: 'app',
        component: CeremaLayout,
        canActivate: [AuthGuard],
        children: [
            { path: '', redirectTo: 'batdata', pathMatch: 'full' },
            { path: 'batdata', children: BatDataRoutes },
            { path: 'real-performances', children: RealPerformancesRoutes },
            { path: 'thermal-balance', children: ThermalBalanceRoutes },
            { path: 'filter', component: FilterComponent },
            { path: 'admin', children: AdminRoutes },
            {
                path: 'settings',
                loadComponent: () => import('./pages/settings/settings.component').then(m => m.SettingsComponent)
            },
            { path: 'acces-refuse', component: AccesRefuseComponent },
            // Dans le layout : le menu reste disponible pour repartir d'une adresse erronée.
            { path: '**', component: PageIntrouvableComponent }
        ]
    },

    ...SECTIONS_DEPLACEES.map(section => ({
        path: section,
        children: [{ path: '**', redirectTo: versApplication(section) }]
    })),

    { path: '**', component: PageIntrouvableComponent }
];
