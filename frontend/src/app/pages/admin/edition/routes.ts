import { Routes } from '@angular/router';
import { InputsEditorComponent } from './inputs-editor/inputs-editor.component';
import { IndicatorsEditorComponent } from './indicators-editor/indicators-editor.component';
import { CalculationImportComponent } from './calculations_import/calculations_import.component';
import { FormulaViewerComponent } from './formula-viewer/formula-viewer.component';
import { AuthGuard } from '@shared/auth/auth.guard';

// Le `RoleGuard ADMIN` est porté une fois par le parent (`admin/routes.ts`) :
// une route ajoutée ici est déjà réservée aux administrateurs, il ne faut pas
// redéclarer la garde.
//
// Les trois écrans neufs sont en chargement différé, contrairement aux quatre
// premiers : la table de dérivation, l'inventaire des conseils et l'éditeur de
// règles ne servent qu'à l'administration d'une méthode, et rien ne justifie de
// les faire peser sur le premier chargement de tous les autres écrans.
export const EditionRoutes: Routes = [
  { path: '', redirectTo: 'inputs', pathMatch: 'full' },
  { path: 'inputs', component: InputsEditorComponent, canActivate: [AuthGuard] },
  { path: 'indicators', component: IndicatorsEditorComponent, canActivate: [AuthGuard] },
  { path: 'calculations_import', component: CalculationImportComponent, canActivate: [AuthGuard] },
  { path: 'formula-viewer', component: FormulaViewerComponent, canActivate: [AuthGuard] },
  {
    path: 'formula-derivation',
    loadComponent: () => import('./formula-derivation/formula-derivation.component')
      .then(m => m.FormulaDerivationComponent),
    canActivate: [AuthGuard]
  },
  {
    path: 'conseils-inventaire',
    loadComponent: () => import('./conseils-inventaire/conseils-inventaire.component')
      .then(m => m.ConseilsInventaireComponent),
    canActivate: [AuthGuard]
  },
  {
    path: 'conseils-regles',
    loadComponent: () => import('./conseils-regles/conseils-regles.component')
      .then(m => m.ConseilsReglesComponent),
    canActivate: [AuthGuard]
  }
];