
import { Injectable } from '@angular/core';
import { HttpParams } from '@angular/common/http';
import { BackendRequestManager } from '../shared/backend-request-manager';
import { Observable } from 'rxjs';
import { ApplicationConfigService } from '@cadriciel/core';

@Injectable({ providedIn: 'root' })
export class BuildingApiService {
	constructor(
		private backendRequestManager: BackendRequestManager,
		private applicationConfigService: ApplicationConfigService
	) {}

	getAdresse(
		groupId: number,
		siteId: string
	): Observable<any> {
		const url = '/v1/buildings/get_batiment_adresse_unit';
		let params = new HttpParams()
			.set('group_id', groupId)
			.set('site_id', siteId);
		return this.backendRequestManager.get(this.applicationConfigService.getEndpointFor(url), { params });
	}

	getBdnb(
		groupId: number,
		siteId: string,
		columnName: string,
		apiParam: string,
		mapping?: object
	): Observable<any> {
		const url = '/v1/buildings/get_batiment_bdnb_unit';
		let params = new HttpParams()
			.set('group_id', groupId)
			.set('site_id', siteId)
			.set('column_name', columnName)
			.set('api_param', apiParam);
		if (mapping) {
			params = params.set('mapping', JSON.stringify(mapping));
		}
		return this.backendRequestManager.get(this.applicationConfigService.getEndpointFor(url), { params });
	}

	getDpeTertiaire(
		groupId: number,
		siteId: string,
		columnName: string,
		apiParam: string,
		mapping?: object
	): Observable<any> {
		const url = '/v1/buildings/get_batiment_dpe_tertiaire_unit';
		let params = new HttpParams()
			.set('group_id', groupId)
			.set('site_id', siteId)
			.set('column_name', columnName)
			.set('api_param', apiParam);
		if (mapping) {
			params = params.set('mapping', JSON.stringify(mapping));
		}
		return this.backendRequestManager.get(this.applicationConfigService.getEndpointFor(url), { params });
	}

	getRnb(
		groupId: number,
		siteId: string,
		columnName?: string,
		apiParam?: string,
		mapping?: object
	): Observable<any> {
		const url = '/v1/batrnbfromsite';
		let params = new HttpParams()
			.set('group_id', groupId)
			.set('site_id', siteId);
		return this.backendRequestManager.get(this.applicationConfigService.getEndpointFor(url), { params });
	}
}
