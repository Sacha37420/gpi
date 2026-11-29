import { Routes } from '@angular/router';
import { SiteFormPublicComponent } from './site-form/site_form_public.component';
import { SingularAnalysePublicComponent } from './singular-analyse/singular_analyse_public.component';

export const publicRoutes: Routes = [
  { path: 'site-form/:accessKey', component: SiteFormPublicComponent, data: { title: 'Formulaire Site - Accès Public' } },
  { path: 'analyse/:accessKey', component: SingularAnalysePublicComponent, data: { title: 'Analyse Bâtiment - Accès Public' } }
];
