import { Routes } from '@angular/router';
import { TableComponent } from './table/table.component';
import { BatDataFormRoutes } from './formulaires/routes';
import { AuthGuard } from '@shared/auth/auth.guard';

/**
 * Le tableau et le formulaire restent accessibles à tous : ils sont la vue de
 * consultation du parc. Sans le rôle CONTRIBUTEUR, leurs champs sont
 * désactivés et un bandeau l'explique (cf. table.component, site_form.component).
 */
export const ManualFillRoutes: Routes = [
  { path: '', redirectTo: 'table', pathMatch: 'full' },
  { path: 'table', component: TableComponent, canActivate: [AuthGuard] },
  { path: 'formulaires', children: BatDataFormRoutes }
];