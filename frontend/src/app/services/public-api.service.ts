import { Injectable } from '@angular/core';
import { HttpClient, HttpHeaders, HttpParams } from '@angular/common/http';
import { Observable, of, throwError } from 'rxjs';
import { map, catchError, switchMap } from 'rxjs/operators';
import { ApplicationConfigService } from '@cadriciel/core';

/**
 * Interface pour les informations de clé d'accès validée
 */
export interface AccessKeyInfo {
  group_id: number;
  id_site: string;
  id_batiment: string;
  id_section: string;
  established_at: string;
  expiration_date: string;
}

/**
 * Interface pour les valeurs récupérées avec potentiel
 */
export interface BuildingValuesResponse {
  real_values: { [key: string]: string | number | null };
  potential_values: { [key: string]: string | number | null } | null;
  has_potential: boolean;
}

/**
 * Interface pour les valeurs récupérées
 */
export interface ValueResponse {
  value: string | number | null;
  parameter_name: string;
}

/**
 * Interface pour les métadonnées des paramètres
 */
export interface ParameterMetadata {
  name: string;
  type: string;
  help: string;
  group?: string;
  /** Colonne réservée (transversalité) : remplie par un module, jamais saisie. */
  reserved?: boolean;
  reserved_source?: string;
}

/**
 * Une méthode de calcul proposable au porteur de la clé.
 */
export interface KindOption {
  id: number;
  name: string;
}

/**
 * Interface pour la réponse des métadonnées (séparées)
 */
export interface ParametersMetadataResponse {
  inputs: ParameterMetadata[];
  calculated_values: ParameterMetadata[];
  kinds: KindOption[];
}

/**
 * Service pour interagir avec les endpoints publics de l'API (sans JWT)
 * Utilise access_key pour l'authentification au lieu du système JWT/Keycloak
 */
@Injectable({
  providedIn: 'root'
})
export class PublicApiService {
  private apiUrl: string;

  constructor(
    private http: HttpClient,
    private applicationConfigService: ApplicationConfigService
  ) {
    this.apiUrl = this.applicationConfigService.getEndpointFor('/public-api');
  }

  /**
   * Valide une clé d'accès et retourne les informations associées
   * GET /api/v1/batvalidateaccesskey?access_key={key}
   */
  validateAccessKey(accessKey: string): Observable<AccessKeyInfo> {
    const params = new HttpParams().set('access_key', accessKey);
    
    return this.http.get<AccessKeyInfo>(
      this.applicationConfigService.getEndpointFor('/v1/batvalidateaccesskey'),
      { params }
    ).pipe(
      catchError(error => {
        console.error('Erreur validation clé d\'accès:', error);
        return throwError(() => error);
      })
    );
  }

  /**
   * Récupère les métadonnées des paramètres (types, aide, etc.) SÉPARÉES
   * GET /api/public-api/valuedatas?access_key={key}
   * 
   * Note: kind_id est forcé à -1 côté backend (tous les types)
   * Retourne les inputs et calculated_values SÉPARÉMENT (pas de merge)
   */
  getParametersMetadata(accessKey: string, kindId?: number): Observable<ParametersMetadataResponse> {
    let params = new HttpParams().set('access_key', accessKey);

    // -1 (ou rien) = toutes les méthodes, comme le kind_id du FilterService côté
    // interface authentifiée : le backend agrège alors les inputs de tous les
    // kinds du groupe et nomme chaque groupe d'après son kind.
    if (kindId !== undefined && kindId !== null && kindId !== -1) {
      params = params.set('kind_id', String(kindId));
    }

    return this.http.get<ParametersMetadataResponse>(
      `${this.apiUrl}/valuedatas`,
      { params }
    ).pipe(
      map(response => ({
        inputs: response.inputs || [],
        calculated_values: response.calculated_values || [],
        kinds: response.kinds || []
      })),
      catchError(error => {
        console.error('Erreur récupération métadonnées:', error);
        return of({ inputs: [], calculated_values: [], kinds: [] });
      })
    );
  }

  /**
   * Récupère toutes les valeurs d'un bâtiment spécifique via access_key
   * POST /api/public-api/valuebuildingvalues?access_key={key}
   * Body: { param_names: [...], prioritize_indicators: bool }
   *
   * En POST et non en GET : le formulaire demande toutes les colonnes du
   * groupe, soit plusieurs centaines de noms accentués. Encodés dans l'URL,
   * ils dépassaient la ligne de requête que gunicorn accepte (4094 octets),
   * la requête était refusée avant Django, et le formulaire s'affichait vide
   * — sans valeurs, sans suggestions et sans potentiel. Même raison pour
   * laquelle /v1/valuegetrow, côté authentifié, est un POST.
   *
   * Retourne les valeurs réelles ET potentielles (si elles existent) pour le bâtiment identifié par la clé
   *
   * @param prioritize_indicators - Mode basic (false) ou indicatorfirst (true)
   *   - basic (false): Cherche inputs d'abord, puis indicators
   *   - indicatorfirst (true): Cherche indicators d'abord (keyholders), puis defaults, puis inputs
   *
   * Une erreur HTTP est propagée : un formulaire vide par erreur silencieuse
   * est indiscernable d'un bâtiment sans données, et l'appelant doit l'afficher.
   */
  getBuildingValues(accessKey: string, paramNames?: string[], prioritize_indicators: boolean = false): Observable<BuildingValuesResponse> {
    const params = new HttpParams().set('access_key', accessKey);
    const body: { param_names?: string[]; prioritize_indicators: boolean } = { prioritize_indicators };

    if (paramNames && paramNames.length > 0) {
      body.param_names = paramNames;
    }

    return this.http.post<BuildingValuesResponse>(
      `${this.apiUrl}/valuebuildingvalues`,
      body,
      { params }
    ).pipe(
      catchError(error => {
        console.error('Erreur récupération valeurs du bâtiment:', error);
        return throwError(() => error);
      })
    );
  }

  /**
   * Modifie la valeur d'un paramètre pour un bâtiment via access_key
   * POST /api/public-api/valueset?access_key={key}
   * Body: { param_name, value, target }
   * 
   * @param target - 'real' (défaut) pour le bâtiment réel, 'potential' pour le bâtiment potentiel
   * 
   * Déclenche automatiquement le recalcul des indicateurs côté backend
   */
  setValue(accessKey: string, paramName: string, value: any, target: 'real' | 'potential' = 'real'): Observable<any> {
    const params = new HttpParams().set('access_key', accessKey);
    const body = {
      param_name: paramName,
      value: value,
      target: target
    };
    
    return this.http.post<any>(
      `${this.apiUrl}/valueset`,
      body,
      { params }
    ).pipe(
      catchError(error => {
        console.error(`Erreur modification valeur ${paramName} (${target}):`, error);
        return throwError(() => error);
      })
    );
  }

  /**
   * Récupère les métadonnées ET les valeurs d'un bâtiment en une seule requête
   * Optimisation pour réduire le nombre d'appels API
   */
  getMetadataAndValues(accessKey: string): Observable<{
    metadata: ParameterMetadata[],
    real_values: { [key: string]: string | number | null },
    potential_values: { [key: string]: string | number | null } | null,
    has_potential: boolean
  }> {
    return this.getParametersMetadata(accessKey).pipe(
      switchMap((response: ParametersMetadataResponse) => {
        // Merger inputs et calculated_values pour cette méthode
        const metadata = [...response.inputs, ...response.calculated_values];
        
        if (metadata.length === 0) {
          return of({ 
            metadata: [], 
            real_values: {},
            potential_values: null,
            has_potential: false
          });
        }
        
        // Utiliser le nouvel endpoint qui retourne directement les valeurs du bâtiment
        const paramNames = metadata.map((m: ParameterMetadata) => m.name);
        
        return this.getBuildingValues(accessKey, paramNames).pipe(
          map(valuesResponse => ({ 
            metadata, 
            real_values: valuesResponse.real_values,
            potential_values: valuesResponse.potential_values,
            has_potential: valuesResponse.has_potential
          }))
        );
      }),
      catchError(error => {
        console.error('Erreur récupération métadonnées et valeurs:', error);
        return of({ 
          metadata: [], 
          real_values: {},
          potential_values: null,
          has_potential: false
        });
      })
    );
  }

  /**
   * Récupère uniquement les paramètres d'un groupe spécifique
   */
  getParametersByGroup(accessKey: string, groupName: string): Observable<ParameterMetadata[]> {
    return this.getParametersMetadata(accessKey).pipe(
      map(response => {
        const allParams = [...response.inputs, ...response.calculated_values];
        return allParams.filter(p => p.group === groupName);
      })
    );
  }

  /**
   * Regroupe les paramètres par groupe
   */
  getParametersGrouped(accessKey: string): Observable<{ [group: string]: ParameterMetadata[] }> {
    return this.getParametersMetadata(accessKey).pipe(
      map(response => {
        const allParams = [...response.inputs, ...response.calculated_values];
        const grouped: { [group: string]: ParameterMetadata[] } = {};
        
        allParams.forEach(param => {
          const group = param.group || 'Autres';
          if (!grouped[group]) {
            grouped[group] = [];
          }
          grouped[group].push(param);
        });
        
        return grouped;
      })
    );
  }
}
