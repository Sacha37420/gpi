import { Routes } from '@angular/router';
import { GroupsManageComponent } from './groups_manage/groups_manage.component';
import { RolesManageComponent } from './roles_manage/roles_manage.component';
import { BatsImportComponent } from './bats_import/bats_import_simplified.component';
import { EditionRoutes } from './edition/routes';
import { GroupSettingsComponent } from './group-settings/group-settings.component';
import { AsyncTasksComponent } from './async-tasks/async-tasks.component';
import { AuthGuard } from '@shared/auth/auth.guard';
import { RoleGuard } from '@shared/auth/role.guard';
import { ROLE, ROLES_GESTION } from '../../app.policies';

/**
 * Routes d'administration.
 *
 * Le `RoleGuard` lit `data.roles` et redirige vers l'accueil quand aucun des
 * rôles n'est porté. Il double le masquage du menu : masquer une entrée
 * n'empêche pas de taper l'URL. Il ne remplace pas non plus le contrôle
 * backend — c'est l'endpoint qui refuse réellement.
 */
export const AdminRoutes: Routes = [
	{ path: '', redirectTo: 'groups_manage', pathMatch: 'full' },
	{
		path: 'groups_manage',
		component: GroupsManageComponent,
		canActivate: [AuthGuard, RoleGuard],
		data: { roles: [ROLE.ADMIN] }
	},
	{
		path: 'roles_manage',
		component: RolesManageComponent,
		canActivate: [AuthGuard, RoleGuard],
		data: { roles: [ROLE.ADMIN] }
	},
	{
		path: 'bats_import',
		component: BatsImportComponent,
		canActivate: [AuthGuard, RoleGuard],
		data: { roles: ROLES_GESTION }
	},
	{
		// Les quatre réglages d'un groupe en une page : carte d'identité,
		// tableau de bord, page carte, masquage des champs.
		path: 'group_settings',
		component: GroupSettingsComponent,
		canActivate: [AuthGuard, RoleGuard],
		data: { roles: ROLES_GESTION }
	},
	// Les deux anciennes pages redirigent : leurs URL ont pu être mises en
	// favori, et une page qui disparaît sans rien dire passe pour une panne.
	{ path: 'template_editor', redirectTo: 'group_settings', pathMatch: 'full' },
	{ path: 'dashboard_editor', redirectTo: 'group_settings', pathMatch: 'full' },
	{
		path: 'async_tasks',
		component: AsyncTasksComponent,
		canActivate: [AuthGuard, RoleGuard],
		data: { roles: ROLES_GESTION }
	},
	{
		// Lot 10 du Bilan thermique : plafond de triangles, pour tous les
		// utilisateurs. Chargée en différé, comme les pages du module.
		path: 'thermal_settings',
		loadComponent: () => import('./thermal-settings/thermal_settings.component')
			.then(m => m.ThermalSettingsComponent),
		canActivate: [AuthGuard, RoleGuard],
		data: { roles: [ROLE.ADMIN] }
	},
	{
		path: 'edition',
		canActivate: [AuthGuard, RoleGuard],
		data: { roles: [ROLE.ADMIN] },
		children: EditionRoutes
	}
];
