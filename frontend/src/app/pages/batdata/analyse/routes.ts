import { Routes } from '@angular/router';
import { AnalyseComponent as SingularAnalyseComponent } from './singular/singular_analyse.component';
import { FrontendAnalyseComponent } from './frontend-stats/frontend-analyse.component';
import { SingularAnalyseV2Component } from './singularv2/singular_analysev2.component';
import { FrontendStatsV2Component } from './frontend-stats-v2/frontend_statsv2.component';
import { AuthGuard } from '@shared/auth/auth.guard';

export const AnalyseRoutes: Routes = [
  // La fiche du menu ; `singular` reste joignable pour les liens existants.
  { path: '', redirectTo: 'singularv2', pathMatch: 'full' },
  { path: 'singular', component: SingularAnalyseComponent, canActivate: [AuthGuard] },
  { path: 'singularv2', component: SingularAnalyseV2Component, canActivate: [AuthGuard] },
  { path: 'frontend-stats', component: FrontendAnalyseComponent, canActivate: [AuthGuard] },
  { path: 'frontend-stats-v2', component: FrontendStatsV2Component, canActivate: [AuthGuard] }
];