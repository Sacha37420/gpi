import { Injectable } from '@angular/core';
import { HttpParams } from '@angular/common/http';
import { BackendRequestManager } from '../shared/backend-request-manager';
import { Observable } from 'rxjs';
import { map } from 'rxjs/operators';
import { Kind } from '../components/kindEntities';
import { ApplicationConfigService } from '@cadriciel/core';

// Interfaces pour l'endpoint value_resume
export interface FiltrePrincipal {
  filter_name: string;
  filter_value: string[];
  filter_type: string;
}

export interface FiltreSecondaire {
  filter_name: string;
  min?: number;
  max?: number;
}

/**
 * Une colonne de parc telle que `/v1/valuedatas` la rend.
 *
 * `col_name` est le **nom de colonne SQL** (`simplify(name)`), et c'est la clé
 * de toutes les statistiques — `name` est le nom d'affichage. Les deux
 * voyagent ensemble, et les confondre est l'erreur qui fait qu'un graphique ne
 * trouve rien : il est déclaré optionnel parce qu'un appel ancien pouvait ne
 * pas le porter, et les appelants font `col_name || name`.
 */
export interface ColonneValueDatas {
  name: string;
  col_name?: string;
  type: string;
}

/** Une colonne de saisie : elle porte en plus l'aide du formulaire. */
export interface EntreeValueDatas extends ColonneValueDatas {
  help: string | null;
}

export interface ColonnesValueDatas {
  inputs: EntreeValueDatas[];
  calculated_values: ColonneValueDatas[];
}

// Interfaces pour l'endpoint kinddelete
export interface KindElementCounts {
  inputs: number;
  datas: number;
  indicators: number;
  metadatas: number;
}

export interface KindDeletionPreview {
  kind_id: number;
  kind_name: string;
  counts: KindElementCounts;
  total: number;
}

export interface KindDeletionResult {
  ok: boolean;
  kind_id: number;
  kind_name: string;
  deleted_counts: KindElementCounts;
}


@Injectable({ providedIn: 'root' })
export class KindService {
  constructor(
      private backendRequestManager: BackendRequestManager,
      private applicationConfigService: ApplicationConfigService
    ) {}
  getKindList(): Observable<Kind[]> {
    const url = "/v1/kindlist";
    return this.backendRequestManager.get<Kind[]>(this.applicationConfigService.getEndpointFor(url))
      .pipe(
        map(kinds => kinds.sort((a, b) => a.name.localeCompare(b.name)))
      );
  }
  getColumns(kind_id: number, group_id?: number): Observable<ColonnesValueDatas> {
    const url = "/v1/valuedatas";
    let params = new HttpParams();
    if (kind_id !== null && kind_id !== undefined) {
      params = params.set('kind_id', kind_id.toString());
    }
    if (group_id !== null && group_id !== undefined && group_id >= 0) {
      params = params.set('group_id', group_id.toString());
    }
    return this.backendRequestManager.get<ColonnesValueDatas>(
      this.applicationConfigService.getEndpointFor(url), { params: params });
  }

  /**
   * Aperçu (sans suppression) du contenu d'un kind -- nombre d'inputs/datas/
   * indicators/metadatas -- avant suppression définitive éventuelle.
   * @param kindId - ID du kind concerné
   * @returns Observable avec les compteurs par table
   */
  previewKindDeletion(kindId: number): Observable<KindDeletionPreview> {
    const url = "/v1/kinddelete";
    const params = new HttpParams().set('kind_id', kindId.toString());
    return this.backendRequestManager.get<KindDeletionPreview>(
      this.applicationConfigService.getEndpointFor(url), { params }
    );
  }

  /**
   * Supprime DÉFINITIVEMENT un kind (inputs/datas/indicators/metadatas puis le
   * kind lui-même). N'affecte pas les données de groupe (colonnes potentiellement
   * partagées avec un autre kind). Le nom exact du kind doit être fourni en
   * confirmation, en plus des droits admin -- opération irréversible.
   * @param kindId - ID du kind à supprimer
   * @param confirmName - Nom exact du kind, tel que retourné par previewKindDeletion
   * @returns Observable avec les compteurs effectivement supprimés
   */
  deleteKind(kindId: number, confirmName: string): Observable<KindDeletionResult> {
    const url = "/v1/kinddelete";
    const params = new HttpParams()
      .set('kind_id', kindId.toString())
      .set('confirm_name', confirmName);
    return this.backendRequestManager.delete<KindDeletionResult>(
      this.applicationConfigService.getEndpointFor(url), { params }
    );
  }
}