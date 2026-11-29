import { Routes } from '@angular/router';
import { AuthGuard } from '@shared/auth/auth.guard';
import { RoleGuard } from '@shared/auth/role.guard';
import { ROLE } from '../../app.policies';

/**
 * Module « Bilan thermique » (to_do_bilan_thermique.md, § 4.2).
 *
 * Les pages sont chargées en différé (`loadComponent`) : three.js, dont
 * dépendent les vues 3D, doit rester hors du bundle initial.
 *
 * **Tout le module est réservé à l'ADMIN, lecture comprise** : chaque route
 * porte `RoleGuard` avec `[ROLE.ADMIN]`, aide et carte du site incluses. Un
 * calcul occupe le pod de l'API pendant des minutes et le verrou « un seul
 * travail lourd à la fois » bloque la plateforme pendant ce temps ; seul un
 * administrateur décide d'en lancer, que ce soit par la voie directe
 * (Environnement, Météo, Calcul) ou par l'orchestrateur (Parc). Le serveur
 * applique la même règle à chaque endpoint (`endpoints/thermal_balance/_access.py`) :
 * le garde évite une page vide, il ne protège rien à lui seul.
 *
 * Les résultats repris dans le parc (colonnes « BT … » des cartes d'identité,
 * du tableau et des statistiques) restent lisibles par tous dans « Bâtiments ».
 */
const ADMIN_SEUL = { roles: [ROLE.ADMIN] };

export const ThermalBalanceRoutes: Routes = [
  { path: '', redirectTo: 'help', pathMatch: 'full' },
  {
    path: 'environment',
    loadComponent: () => import('./environment/tb_environment.component').then(m => m.TbEnvironmentComponent),
    canActivate: [AuthGuard, RoleGuard],
    data: ADMIN_SEUL
  },
  {
    path: 'building',
    loadComponent: () => import('./building/tb_building.component').then(m => m.TbBuildingComponent),
    canActivate: [AuthGuard, RoleGuard],
    data: ADMIN_SEUL
  },
  {
    // Chargée en différé : les modules ECharts de la courbe restent hors du bundle initial.
    path: 'weather',
    loadComponent: () => import('./weather/tb_weather.component').then(m => m.TbWeatherComponent),
    canActivate: [AuthGuard, RoleGuard],
    data: ADMIN_SEUL
  },
  {
    // Chargée en différé : three.js (vue des flux) reste hors du bundle initial.
    path: 'run',
    loadComponent: () => import('./run/tb_run.component').then(m => m.TbRunComponent),
    canActivate: [AuthGuard, RoleGuard],
    data: ADMIN_SEUL
  },
  {
    // Transversalité, lot 7 — carte des flux d'un site. Chargée en différé :
    // three.js reste hors du bundle initial.
    path: 'site',
    loadComponent: () => import('./site/tb_site.component').then(m => m.TbSiteComponent),
    canActivate: [AuthGuard, RoleGuard],
    data: ADMIN_SEUL
  },
  {
    // Lot 9 — orchestration du parc : page de groupe (pas d'étude), qui
    // configure et lance le pipeline sur tous les bâtiments.
    path: 'parc',
    loadComponent: () => import('./parc/tb_parc.component').then(m => m.TbParcComponent),
    canActivate: [AuthGuard, RoleGuard],
    data: ADMIN_SEUL
  },
  {
    path: 'help',
    loadComponent: () => import('./help/tb_help.component').then(m => m.TbHelpComponent),
    canActivate: [AuthGuard, RoleGuard],
    data: ADMIN_SEUL
  },
];
