import { Routes } from '@angular/router';
import { RpImportComponent } from './import/rp_import.component';
import { RpViewComponent } from './view/rp_view.component';
import { RpQualityCheckComponent } from './quality-check/rp_quality_check.component';
import { RpAnalysisComponent } from './analysis/rp_analysis.component';
import { RpDegreeHoursComponent } from './degree-hours/rp_degree_hours.component';
import { RpWeatherComponent } from './weather/rp_weather.component';
import { RpHelpComponent } from './help/rp_help.component';
import { AuthGuard } from '@shared/auth/auth.guard';
import { RoleGuard } from '@shared/auth/role.guard';
import { ROLES_SAISIE } from '../../app.policies';

/**
 * L'import de relevés et le contrôle qualité écrivent en base : rôle
 * CONTRIBUTEUR. La consultation, l'analyse et les degrés-heures restent
 * ouvertes — la redirection par défaut pointe donc sur `view`, sans quoi un
 * GUEST arrivant sur la section serait renvoyé à l'accueil par le garde.
 */
export const RealPerformancesRoutes: Routes = [
  { path: '', redirectTo: 'view', pathMatch: 'full' },
  {
    path: 'import',
    component: RpImportComponent,
    canActivate: [AuthGuard, RoleGuard],
    data: { roles: ROLES_SAISIE }
  },
  { path: 'view', component: RpViewComponent, canActivate: [AuthGuard] },
  {
    path: 'quality-check',
    component: RpQualityCheckComponent,
    canActivate: [AuthGuard, RoleGuard],
    data: { roles: ROLES_SAISIE }
  },
  // La météo écrit des relevés DJU/DJF et des positions : rôle CONTRIBUTEUR.
  {
    path: 'weather',
    component: RpWeatherComponent,
    canActivate: [AuthGuard, RoleGuard],
    data: { roles: ROLES_SAISIE }
  },
  { path: 'analysis', component: RpAnalysisComponent, canActivate: [AuthGuard] },
  { path: 'degree-hours', component: RpDegreeHoursComponent, canActivate: [AuthGuard] },
  { path: 'help', component: RpHelpComponent, canActivate: [AuthGuard] },
];
