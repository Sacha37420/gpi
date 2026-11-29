import { Routes } from '@angular/router';
import { SiteFormComponent } from './site_form/site_form.component';
import { AuthGuard } from '@shared/auth/auth.guard';

export const BatDataFormRoutes: Routes = [
  { path: 'siteform', component: SiteFormComponent, canActivate: [AuthGuard] }
];
