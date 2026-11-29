import { Routes } from '@angular/router';
import { ApiColumnMapperComponent } from './api/api-column-mapper.component';
import { MapComponent } from './map/map.component';
import { DpeTertiaireComponent } from './dpe-tertiaire/dpe-tertiaire.component';
import { CleanDataSelectSummaryComponent } from './clean-data/clean-data-select-summary.component';
import { AuthGuard } from '@shared/auth/auth.guard';
import { RoleGuard } from '@shared/auth/role.guard';
import { ROLES_SAISIE, ROLES_ANALYSE } from '../../../app.policies';

/**
 * Les deux pages de collecte écrivent de la donnée : elles demandent le rôle
 * CONTRIBUTEUR. La carte et le résumé des colonnes restent consultables par
 * tous — sur la carte, ce sont les boutons d'écriture qui sont masqués selon
 * le rôle (cf. map.component.ts), pas la page.
 */
export const AutoFillRoutes: Routes = [
  { path: '', redirectTo: 'map', pathMatch: 'full' },
  {
    path: 'api',
    component: ApiColumnMapperComponent,
    canActivate: [AuthGuard, RoleGuard],
    data: { roles: ROLES_SAISIE }
  },
  { path: 'map', component: MapComponent, canActivate: [AuthGuard] },
  {
    path: 'dpe-tertiaire',
    component: DpeTertiaireComponent,
    canActivate: [AuthGuard, RoleGuard],
    data: { roles: ROLES_SAISIE }
  },
  {
    // Le tableau des valeurs distinctes est une vue d'analyse : ouvert à
    // l'ANALYSTE. Le remapping qu'il propose, lui, réécrit tout le parc et
    // reste réservé à l'ADMIN — c'est le composant qui masque ce bouton.
    path: 'select-summary',
    component: CleanDataSelectSummaryComponent,
    canActivate: [AuthGuard, RoleGuard],
    data: { roles: ROLES_ANALYSE }
  }
];