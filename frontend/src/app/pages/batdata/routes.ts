import { Routes } from '@angular/router';
import { AnalyseRoutes } from './analyse/routes';
import { AutoFillRoutes } from './auto-fill/routes';
import { ManualFillRoutes } from './manual-fill/routes';
import { AuthGuard } from '@shared/auth/auth.guard';

export const BatDataRoutes: Routes = [
  // Le tableau : page d'atterrissage de la section (cf. app.sections.ts).
  { path: '', redirectTo: 'manual-fill', pathMatch: 'full' },
  { path: 'analyse', children: AnalyseRoutes },
  { path: 'auto-fill', children: AutoFillRoutes },
  { path: 'manual-fill', children: ManualFillRoutes }
];
