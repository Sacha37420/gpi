import { Injectable } from '@angular/core';
import { HttpParams } from '@angular/common/http';
import { BackendRequestManager } from '../shared/backend-request-manager';
import { Observable } from 'rxjs';
import { ApplicationConfigService } from '@cadriciel/core';
import {
  FormulaListItem,
  FormulaTreeResponse,
  FormulaValuesResponse,
} from '../pages/admin/edition/formula-viewer/formula-node.model';
import {
  ConseilsResponse,
  ConseilChampsResponse,
  ConseilRegleCompilee,
  ConseilRegleLue,
  ConseilReglePubliee,
  ConseilRegleLigne,
} from '../pages/admin/edition/conseils-inventaire/conseils.model';

@Injectable({ providedIn: 'root' })
export class FormulaService {
  constructor(
    private backendRequestManager: BackendRequestManager,
    private applicationConfigService: ApplicationConfigService,
  ) {}

  getFormulaList(kind_id: number): Observable<FormulaListItem[]> {
    const url = '/v1/calculationformulalist';
    const params = new HttpParams().set('kind_id', kind_id.toString());
    return this.backendRequestManager.get<FormulaListItem[]>(
      this.applicationConfigService.getEndpointFor(url), { params });
  }

  /**
   * L'arbre d'une formule — par kind, donc stable d'un bâtiment à l'autre.
   * Les valeurs se demandent séparément : elles sont par bâtiment, donc
   * volatiles, et les servir ensemble empêcherait de cacher l'arbre.
   */
  getFormulaTree(indicator_id: number, kind_id: number): Observable<FormulaTreeResponse> {
    const url = '/v1/calculationformula';
    const params = new HttpParams()
      .set('indicator_id', indicator_id.toString())
      .set('kind_id', kind_id.toString());
    return this.backendRequestManager.get<FormulaTreeResponse>(
      this.applicationConfigService.getEndpointFor(url), { params });
  }

  /**
   * Les valeurs d'un bâtiment sous une formule, avec leur nature et l'état
   * d'erreur déjà joint.
   *
   * `refs` sont les **noms de colonne** portés par les nœuds de l'arbre
   * (`FormulaNode.column`), jamais les adresses de cellule : c'est la colonne
   * qui joint l'arbre aux valeurs, aux erreurs, à la provenance et au
   * masquage. Ne jamais recalculer ce nom côté navigateur — une seconde
   * implémentation de la réduction de nom est la cause même des collisions
   * silencieuses entre méthodes.
   *
   * POST et non GET : la liste de références dépasse vite la ligne de requête.
   */
  getFormulaValues(group_id: number, kind_id: number, bat_id: string | number,
                   refs: string[]): Observable<FormulaValuesResponse> {
    const url = '/v1/calculationformulavalues';
    return this.backendRequestManager.post<FormulaValuesResponse>(
      this.applicationConfigService.getEndpointFor(url),
      { group_id, kind_id, bat_id, refs });
  }

  /**
   * L'inventaire des fiches de conseil d'une méthode.
   *
   * `bat_id_pot` est le jumeau « potentiel ». Sans lui, le serveur rend
   * `applicable_a_priori: null` — « on ne sait pas » — et jamais `false` : un
   * parc sans jumeau ne doit pas présenter toutes ses recommandations comme
   * actives.
   */
  getConseils(group_id: number, kind_id: number,
              bat_id?: string | number | null,
              bat_id_pot?: string | number | null): Observable<ConseilsResponse> {
    const url = '/v1/calculationconseils';
    return this.backendRequestManager.post<ConseilsResponse>(
      this.applicationConfigService.getEndpointFor(url),
      { group_id, kind_id, bat_id: bat_id ?? null, bat_id_pot: bat_id_pot ?? null });
  }

  // -------------------------------------------------------------------------
  // Rédaction d'une règle d'affichage de conseil
  //
  // La compilation est **imposée par le serveur**, et ce n'est pas une
  // commodité : « n'est pas » se compile en inversant les branches d'un SI, et
  // surtout pas en `NOT(…)`, absent du compilateur SQL — une règle écrite avec
  // `NOT` ferait basculer le kind entier sur le moteur Python. Ne fabrique
  // donc aucune formule ici.
  // -------------------------------------------------------------------------

  /** Les champs citables dans une règle, avec leur domaine déclaré. */
  getConseilChamps(kind_id: number): Observable<ConseilChampsResponse> {
    const url = '/v1/conseilchamps';
    const params = new HttpParams().set('kind_id', kind_id.toString());
    return this.backendRequestManager.get<ConseilChampsResponse>(
      this.applicationConfigService.getEndpointFor(url), { params });
  }

  /** Compile et juge une règle. N'écrit rien — c'est le bouton « Vérifier ». */
  compilerConseilRegle(kind_id: number, mode: string, numero: string | null,
                       lignes: ConseilRegleLigne[]): Observable<ConseilRegleCompilee> {
    const url = '/v1/conseilreglecompiler';
    return this.backendRequestManager.post<ConseilRegleCompilee>(
      this.applicationConfigService.getEndpointFor(url),
      { kind_id, mode, numero, lignes });
  }

  /**
   * Une règle existante, ramenée au vocabulaire de l'écran.
   * `lignes === null` ⇒ la forme n'entre pas dans ce vocabulaire : afficher en
   * lecture seule avec la `raison`, et ne pas proposer la réécriture.
   */
  lireConseilRegle(kind_id: number, cellule: string): Observable<ConseilRegleLue> {
    const url = '/v1/conseilreglelire';
    const params = new HttpParams()
      .set('kind_id', kind_id.toString())
      .set('cellule', cellule);
    return this.backendRequestManager.get<ConseilRegleLue>(
      this.applicationConfigService.getEndpointFor(url), { params });
  }

  /**
   * Publie une règle. `motif` est **obligatoire** côté serveur : une
   * modification sans motif ne se relit pas et ne s'annule pas en connaissance
   * de cause. La réponse porte un avertissement de réimport à afficher.
   */
  publierConseilRegle(kind_id: number, mode: string, numero: string,
                      lignes: ConseilRegleLigne[],
                      motif: string): Observable<ConseilReglePubliee> {
    const url = '/v1/conseilreglepublier';
    return this.backendRequestManager.post<ConseilReglePubliee>(
      this.applicationConfigService.getEndpointFor(url),
      { kind_id, mode, numero, lignes, motif });
  }
}
