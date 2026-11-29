import { Injectable } from '@angular/core';
import { BackendRequestManager } from '../shared/backend-request-manager';
import { Observable } from 'rxjs';
import { ApplicationConfigService } from '@cadriciel/core';
import type { DonneeAffichee, RegleCarto } from '../shared/map-page/map-page-template.model';

// Interface pour la r├®ponse de l'endpoint map_add
export interface MapAddResponse {
  filename: string;
  name: string;
  table_name: string;
  lot: string;
  import_id: string;
  paquet: number;
  crs: string;
  features_count: number;
  total_features: number;
  features_ecartees: { index: number; type_geometrie: string | null; motif: string; detail: string | null }[];
  success: boolean;
}

/**
 * Clôture d'un import (`/v1/mapfinalize`). Deux issues : le lot est remplacé
 * (200), ou l'import est annulé et l'ancienne version du lot conservée (409,
 * `IMPORT_INCOMPLET` ou `IMPORT_VIDE`). Au premier import d'une carte, il n'y
 * a pas d'ancienne version : la carte vide est retirée (`carte_retiree`), et
 * le `message` le dit.
 */
export interface MapFinalizeParams {
  name: string;
  lot: string;
  importId: string;
  paquets: number;
}

export interface MapFinalizeResponse {
  success: boolean;
  name: string;
  lot: string;
  features_lot: number;
  features_ecartees: number;
  features_remplacees: number;
  features_total: number;
  lots: { [lot: string]: number };
  attributs: string[];
}

/** Description d'un attribut sur toute la carte, calculée à la finalisation. */
export interface ProfilAttribut {
  presents: number;
  absents: number;
  natures: { nombre: number; texte: number; booleen: number; autre: number };
  numeriques: number;
  min: number | null;
  max: number | null;
  /** `[valeur, nombre de features]`, la valeur écrite comme `String()` l'écrit. */
  distinctes: [string, number][];
  /** Faux : la liste est tronquée (plus de 200 valeurs, ou des textes longs). */
  distinctes_completes: boolean;
  /** Source WFS : les valeurs n'ont pas encore été lues (elles le sont à la demande). */
  a_lire?: boolean;
}

export interface ProfilCarte {
  version: number;
  /** `null` pour une source WFS dont aucun attribut n'a encore été lu. */
  features: number | null;
  lots: { [lot: string]: number };
  attributs: { [nom: string]: ProfilAttribut };
  attributs_tronques: boolean;
}

export interface MapProfilResponse {
  name: string;
  type: string;
  features_count: number | null;
  /** `null` : la carte n'a pas encore de profil (import jamais finalisé). */
  profil: ProfilCarte | null;
}

/** Le service WFS de Géorisques, proposé par défaut. */
export const URL_WFS_GEORISQUES = 'https://mapsref.brgm.fr/wxs/georisques/risques';

export interface CoucheWfs {
  nom: string;
  titre: string;
  resume: string;
  formats: string[];
  /** Le format GeoJSON que la couche déclare, `null` si elle n'en rend pas. */
  geojson: string | null;
  /** Le nom du fond qui l'emploie déjà, s'il y en a un. */
  deja_ajoutee: string | null;
}

export interface WfsCapacitesResponse {
  url: string;
  titre: string;
  get_property_value: boolean;
  couches: CoucheWfs[];
}

export interface WfsAjoutResponse {
  ajoutees: { nom: string; libelle: string; attributs: string[] }[];
  refusees: { nom: string; motif: string }[];
}

/** Une entrée d'une méthode de calcul, telle que le catalogue la rend. */
export interface EntreeCatalogue {
  name: string;
  type: string;
}

/** Un indicateur d'une méthode, avec ses seuils et son sens. */
export interface IndicateurCatalogue {
  name: string;
  /** `float`, ou `str` pour un conseil — comme `/v1/valuedatas`. */
  type: string;
  seuils: number[] | null;
  sens: string | null;
  titres: string[] | null;
  /** Le dernier indicateur de la méthode : celui que la vue toutes méthodes propose. */
  final: boolean;
}

/** Une méthode du groupe, ses entrées et ses indicateurs (`/v1/mapdonneescatalogue`). */
export interface MethodeCatalogue {
  id: number;
  nom: string;
  entrees: EntreeCatalogue[];
  indicateurs: IndicateurCatalogue[];
}

// Interface pour les erreurs
export interface MapErrorResponse {
  error: string;
}

// Interface pour les param├¿tres d'ajout de carte
export interface MapAddParams {
  file: File;
  name: string;
  /** Lot (spa_id) : réimporter un lot le remplace, sans toucher aux autres. */
  lot: string;
  /** Identifiant commun à tous les paquets d'un même import. */
  importId: string;
  /** Numéro du paquet dans l'import, à partir de 0. */
  paquet: number;
}

// Interface pour les informations de carte (optionnel pour futures fonctionnalit├®s)
export interface MapInfo {
  id: number;
  name: string;
  table_name: string;
  crs: string;
  created_at?: string;
  updated_at?: string;
}

// Interface pour la r├®ponse de l'endpoint map_get
export interface MapGetResponse {
  type: string; // "FeatureCollection"
  features: GeoJsonFeature[];
  metadata: {
    map_name: string;
    table_name: string;
    crs: string;
    bbox: [number, number, number, number]; // [lngmin, latmin, lngmax, latmax]
    total_features_in_map: number;
    features_in_bbox: number;
    query_params: {
      latmin: number;
      latmax: number;
      lngmin: number;
      lngmax: number;
    };
  };
}

// Interface pour une feature GeoJSON
export interface GeoJsonFeature {
  id: number;
  type: string; // "Feature"
  geometry: {
    type: string;
    coordinates: any;
  };
  properties: { [key: string]: any };
  bbox: [number, number, number, number]; // [xmin, ymin, xmax, ymax]
}

// Interface pour les param├¿tres de requ├¬te g├®ographique
export interface MapBboxParams {
  mapName: string;
  latmin: number;
  latmax: number;
  lngmin: number;
  lngmax: number;
}

// Interface pour une bounding box simple
export interface BoundingBox {
  north: number; // latmax
  south: number; // latmin
  east: number;  // lngmax
  west: number;  // lngmin
}

// Interface pour la r├®ponse de l'endpoint map_list
export interface MapListResponse {
  maps: MapListItem[];
  total_maps: number;
  metadata: {
    request_timestamp: string;
    total_features_across_all_maps: number;
    // Lignes de registre en doublon (même table_name) nettoyées
    // automatiquement par le backend lors de cet appel
    duplicate_registry_rows_removed: number;
  };
}

// Interface pour un ├®l├®ment de la liste des cartes
export interface MapListItem {
  id: number;
  name: string;
  table_name: string;
  type: string;
  crs: string;
  /** Nombre de features par lot (spa_id). */
  lots: { [lot: string]: number };
  features_count: number;
  created_at?: string;
  updated_at?: string;
}

// Interface pour la r├®ponse de l'endpoint map_delete
export interface MapDeleteResponse {
  success: boolean;
  name: string;
  /** Lot supprimé seul, ou `null` quand c'est toute la carte. */
  lot: string | null;
  /** Vrai quand la carte entière a disparu (dernier lot compris). */
  carte_supprimee: boolean;
  /** Présents quand un lot seul a été retiré. */
  features_restantes?: number;
  lots?: { [lot: string]: number };
  table_name: string | null;
  features_deleted: number;
  // Nombre de lignes de registre supprim├®es : >1 si des doublons existaient
  // pour ce nom (cf. course de cr├®ation concurrente dans map_add)
  registry_rows_removed: number;
}

// Interface pour les param├¿tres de get_attribute_value
export interface MapAttributeValueParams {
  mapName: string;
  attribute: string;
  lat: number;
  lon: number;
}

// Interface pour la r├®ponse de get_attribute_value (succ├¿s)
export interface MapAttributeValueResponse {
  value: any;
  feature_id: number;
}

// Interface pour la r├®ponse d'erreur de get_attribute_value
export interface MapAttributeValueErrorResponse {
  error: 'MISSING_PARAMETERS' | 'INVALID_COORDINATES' | 'NO_POLYGON_FOUND';
}

@Injectable({ providedIn: 'root' })
export class MapService {
  constructor(
    private backendRequestManager: BackendRequestManager,
    private applicationConfigService: ApplicationConfigService
  ) {}

  /**
   * Uploade et ajoute une carte GeoJSON
   * @param params Param├¿tres contenant le fichier et le nom de la carte
   * @returns Observable contenant la r├®ponse de l'upload
   */
  addMap(params: MapAddParams): Observable<MapAddResponse> {
    const url = "/v1/mapadd";
    
    // Cr├®ation du FormData pour l'upload
    const formData = new FormData();
    formData.append('file', params.file);
    formData.append('name', params.name);
    formData.append('lot', params.lot);
    formData.append('import_id', params.importId);
    formData.append('paquet', String(params.paquet));

    return this.backendRequestManager.post<MapAddResponse>(
      this.applicationConfigService.getEndpointFor(url),
      formData
    );
  }

  /**
   * Clôt un import, une fois TOUS ses paquets revenus. C'est seulement là que
   * l'ancienne version du lot est remplacée — ou conservée si un paquet manque.
   */
  finalizeMap(params: MapFinalizeParams): Observable<MapFinalizeResponse> {
    return this.backendRequestManager.post<MapFinalizeResponse>(
      this.applicationConfigService.getEndpointFor("/v1/mapfinalize"),
      { name: params.name, lot: params.lot, import_id: params.importId, paquets: params.paquets }
    );
  }

  /** Les règles cartographiques par défaut, communes à tous les groupes. */
  getDefaultRules(): Observable<{ regles: RegleCarto[] }> {
    return this.backendRequestManager.get<{ regles: RegleCarto[] }>(
      this.applicationConfigService.getEndpointFor("/v1/mapreglesdefaut")
    );
  }

  /**
   * Ajoute une règle aux règles par défaut (ADMIN), ou remplace celle qui
   * écrivait déjà la même donnée depuis le même fond — pour TOUS les groupes.
   */
  addDefaultRule(regle: RegleCarto): Observable<{ regle: RegleCarto; remplacee: boolean; avertissements: string[] }> {
    return this.backendRequestManager.post<{ regle: RegleCarto; remplacee: boolean; avertissements: string[] }>(
      this.applicationConfigService.getEndpointFor("/v1/mapreglesdefaut"),
      { regle }
    );
  }

  /**
   * Retire une règle des règles par défaut (ADMIN), pour tous les groupes. Une
   * règle qui n'écrit rien se désigne par son nom (`cible` vide).
   */
  deleteDefaultRule(source: string, cible: string, nom = ''): Observable<{ success: boolean }> {
    return this.backendRequestManager.delete<{ success: boolean }>(
      this.applicationConfigService.getEndpointFor("/v1/mapreglesdefaut"),
      { params: { source, cible, nom } }
    );
  }

  /** Les entrées et indicateurs de chaque méthode du groupe, l'indicateur final marqué. */
  getCatalogueDonnees(groupId: number): Observable<{ methodes: MethodeCatalogue[] }> {
    return this.backendRequestManager.get<{ methodes: MethodeCatalogue[] }>(
      this.applicationConfigService.getEndpointFor("/v1/mapdonneescatalogue"),
      { params: { group_id: String(groupId) } }
    );
  }

  /** Les données affichées sur les bâtiments par défaut, communes à tous les groupes. */
  getDonneesDefaut(): Observable<{ donnees: DonneeAffichee[] }> {
    return this.backendRequestManager.get<{ donnees: DonneeAffichee[] }>(
      this.applicationConfigService.getEndpointFor("/v1/mapdonneesdefaut")
    );
  }

  /** Ajoute une donnée aux valeurs par défaut (ADMIN), ou remplace celle du même nom — pour TOUS les groupes. */
  addDonneeDefaut(donnee: DonneeAffichee): Observable<{ donnee: DonneeAffichee; remplacee: boolean; avertissements: string[] }> {
    return this.backendRequestManager.post<{ donnee: DonneeAffichee; remplacee: boolean; avertissements: string[] }>(
      this.applicationConfigService.getEndpointFor("/v1/mapdonneesdefaut"),
      { donnee }
    );
  }

  /** Retire une donnée des valeurs par défaut (ADMIN), pour tous les groupes. */
  deleteDonneeDefaut(nom: string): Observable<{ success: boolean }> {
    return this.backendRequestManager.delete<{ success: boolean }>(
      this.applicationConfigService.getEndpointFor("/v1/mapdonneesdefaut"),
      { params: { nom } }
    );
  }

  /**
   * Profil des attributs d'une carte, tel que la dernière finalisation l'a
   * calculé. Pour une source WFS, la liste de ses attributs — et, avec
   * `attribut`, les valeurs de celui-là, lues sur toute la couche.
   */
  getMapProfile(mapName: string, attribut?: string): Observable<MapProfilResponse> {
    const params: { [cle: string]: string } = { map_name: mapName };
    if (attribut) params['attribut'] = attribut;
    return this.backendRequestManager.get<MapProfilResponse>(
      this.applicationConfigService.getEndpointFor("/v1/mapprofil"),
      { params }
    );
  }

  /** Les couches publiées par un service WFS (ADMIN), pour choisir celles à ajouter. */
  getWfsCapabilities(url: string): Observable<WfsCapacitesResponse> {
    return this.backendRequestManager.post<WfsCapacitesResponse>(
      this.applicationConfigService.getEndpointFor("/v1/wfscapacites"),
      { url }
    );
  }

  /** Ajoute des couches WFS aux fonds de la page carte (ADMIN), pour toute l'instance. */
  addWfsLayers(url: string, couches: { nom: string; libelle: string }[]): Observable<WfsAjoutResponse> {
    return this.backendRequestManager.post<WfsAjoutResponse>(
      this.applicationConfigService.getEndpointFor("/v1/wfsajout"),
      { url, couches }
    );
  }

  /**
   * M├®thode utilitaire pour uploader une carte GeoJSON avec validation
   * @param file Le fichier GeoJSON
   * @param mapName Le nom de la carte
   * @returns Observable contenant la r├®ponse de l'upload
   */
  uploadGeoJsonMap(file: File, mapName: string, lot: string, importId: string, paquet = 0): Observable<MapAddResponse> {
    // Validation des param├¿tres
    if (!file) {
      throw new Error('Le fichier GeoJSON est requis');
    }
    
    if (!mapName || mapName.trim().length === 0) {
      throw new Error('Le nom de la carte est requis');
    }
    
    // Validation du type de fichier
    if (!this.isValidGeoJsonFile(file)) {
      throw new Error('Le fichier doit ├¬tre un fichier GeoJSON (.geojson ou .json)');
    }
    
    // Validation du nom (caract├¿res autoris├®s)
    if (!this.isValidMapName(mapName)) {
      throw new Error('Le nom ne doit contenir que des lettres, chiffres, espaces, tirets et underscores');
    }

    return this.addMap({
      file,
      name: mapName.trim(),
      lot,
      importId,
      paquet
    });
  }

  /**
   * Valide si le fichier est un fichier GeoJSON valide
   * @param file Le fichier ├á valider
   * @returns true si le fichier est valide
   */
  private isValidGeoJsonFile(file: File): boolean {
    const validExtensions = ['.geojson', '.json'];
    const fileName = file.name.toLowerCase();
    return validExtensions.some(ext => fileName.endsWith(ext));
  }

  /**
   * Valide si le nom de carte respecte les contraintes
   * @param name Le nom ├á valider
   * @returns true si le nom est valide
   */
  private isValidMapName(name: string): boolean {
    const nameRegex = /^[a-zA-Z0-9_\s\-]+$/;
    return nameRegex.test(name.trim());
  }

  /**
   * M├®thode pour lire et pr├®visualiser un fichier GeoJSON avant upload
   * @param file Le fichier GeoJSON
   * @returns Promise contenant les informations de base du GeoJSON
   */
  async previewGeoJsonFile(file: File): Promise<{
    isValid: boolean;
    featuresCount?: number;
    type?: string;
    crs?: string;
    error?: string;
  }> {
    try {
      const content = await this.readFileAsText(file);
      const geoJsonData = JSON.parse(content);
      
      // Validation basique de la structure
      if (!geoJsonData || typeof geoJsonData !== 'object') {
        return { isValid: false, error: 'Le fichier ne contient pas un objet JSON valide' };
      }
      
      if (geoJsonData.type !== 'FeatureCollection') {
        return { isValid: false, error: 'Le GeoJSON doit ├¬tre de type "FeatureCollection"' };
      }
      
      const features = geoJsonData.features || [];
      if (!Array.isArray(features)) {
        return { isValid: false, error: 'Le champ "features" doit ├¬tre un tableau' };
      }
      
      if (features.length === 0) {
        return { isValid: false, error: 'Le GeoJSON doit contenir au moins une feature' };
      }
      
      // Extraction du CRS si pr├®sent
      let crs = 'EPSG:4326'; // Par d├®faut
      if (geoJsonData.crs && geoJsonData.crs.properties && geoJsonData.crs.properties.name) {
        crs = geoJsonData.crs.properties.name;
      }
      
      return {
        isValid: true,
        featuresCount: features.length,
        type: geoJsonData.type,
        crs: crs
      };
      
    } catch (error) {
      return {
        isValid: false,
        error: `Erreur lors de la lecture du fichier: ${error}`
      };
    }
  }

  /**
   * Lit un fichier comme du texte
   * @param file Le fichier ├á lire
   * @returns Promise contenant le contenu du fichier
   */
  private readFileAsText(file: File): Promise<string> {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = (e) => {
        resolve(e.target?.result as string);
      };
      reader.onerror = () => {
        reject(new Error('Erreur lors de la lecture du fichier'));
      };
      reader.readAsText(file);
    });
  }

  /**
   * R├®cup├¿re les features d'une carte dans une zone g├®ographique donn├®e
   * @param params Param├¿tres de la requ├¬te (nom de carte et bounding box)
   * @returns Observable contenant les features GeoJSON et m├®tadonn├®es
   */
  getMapFeatures(params: MapBboxParams): Observable<MapGetResponse> {
    const url = "/v1/mapget";
    
    // Validation des param├¿tres
    this.validateBboxParams(params);
    
    // Construction des param├¿tres de requ├¬te
    const queryParams = {
      map_name: params.mapName,
      latmin: params.latmin.toString(),
      latmax: params.latmax.toString(),
      lngmin: params.lngmin.toString(),
      lngmax: params.lngmax.toString()
    };

    return this.backendRequestManager.get<MapGetResponse>(
      this.applicationConfigService.getEndpointFor(url),
      { params: queryParams }
    );
  }

  /**
   * M├®thode utilitaire pour r├®cup├®rer des features avec une bounding box simple
   * @param mapName Nom de la carte
   * @param bbox Bounding box { north, south, east, west }
   * @returns Observable contenant les features GeoJSON et m├®tadonn├®es
   */
  getMapFeaturesInBbox(mapName: string, bbox: BoundingBox): Observable<MapGetResponse> {
    return this.getMapFeatures({
      mapName,
      latmin: bbox.south,
      latmax: bbox.north,
      lngmin: bbox.west,
      lngmax: bbox.east
    });
  }

  /**
   * M├®thode utilitaire pour r├®cup├®rer des features avec des coordonn├®es s├®par├®es
   * @param mapName Nom de la carte
   * @param latmin Latitude minimale
   * @param latmax Latitude maximale
   * @param lngmin Longitude minimale
   * @param lngmax Longitude maximale
   * @returns Observable contenant les features GeoJSON et m├®tadonn├®es
   */
  getMapFeaturesInArea(
    mapName: string, 
    latmin: number, 
    latmax: number, 
    lngmin: number, 
    lngmax: number
  ): Observable<MapGetResponse> {
    return this.getMapFeatures({
      mapName,
      latmin,
      latmax,
      lngmin,
      lngmax
    });
  }

  /**
   * Valide les param├¿tres de bounding box
   * @param params Param├¿tres ├á valider
   * @throws Error si les param├¿tres sont invalides
   */
  private validateBboxParams(params: MapBboxParams): void {
    if (!params.mapName || params.mapName.trim().length === 0) {
      throw new Error('Le nom de la carte est requis');
    }

    // Validation des coordonn├®es
    if (isNaN(params.latmin) || isNaN(params.latmax) || isNaN(params.lngmin) || isNaN(params.lngmax)) {
      throw new Error('Toutes les coordonn├®es doivent ├¬tre des nombres valides');
    }

    // Validation des limites g├®ographiques
    if (params.latmin < -90 || params.latmin > 90 || params.latmax < -90 || params.latmax > 90) {
      throw new Error('Les latitudes doivent ├¬tre comprises entre -90 et 90 degr├®s');
    }

    if (params.lngmin < -180 || params.lngmin > 180 || params.lngmax < -180 || params.lngmax > 180) {
      throw new Error('Les longitudes doivent ├¬tre comprises entre -180 et 180 degr├®s');
    }

    // Validation de la logique des coordonn├®es
    if (params.latmin >= params.latmax) {
      throw new Error('La latitude minimale doit ├¬tre inf├®rieure ├á la latitude maximale');
    }

    if (params.lngmin >= params.lngmax) {
      throw new Error('La longitude minimale doit ├¬tre inf├®rieure ├á la longitude maximale');
    }
  }

  /**
   * Cr├®e une bounding box ├á partir de coordonn├®es centrales et d'un rayon
   * @param centerLat Latitude du centre
   * @param centerLng Longitude du centre
   * @param radiusKm Rayon en kilom├¿tres
   * @returns BoundingBox calcul├®e
   */
  createBboxFromCenter(centerLat: number, centerLng: number, radiusKm: number): BoundingBox {
    // Approximation simple pour convertir km en degr├®s
    // 1 degr├® de latitude Ôëê 111 km
    // 1 degr├® de longitude Ôëê 111 * cos(latitude) km
    const latDelta = radiusKm / 111;
    const lngDelta = radiusKm / (111 * Math.cos(centerLat * Math.PI / 180));

    return {
      north: centerLat + latDelta,
      south: centerLat - latDelta,
      east: centerLng + lngDelta,
      west: centerLng - lngDelta
    };
  }

  /**
   * Convertit une r├®ponse MapGetResponse en format GeoJSON standard
   * @param response R├®ponse de l'API map_get
   * @returns Objet GeoJSON FeatureCollection standard
   */
  convertToStandardGeoJson(response: MapGetResponse): any {
    return {
      type: response.type,
      features: response.features.map(feature => ({
        type: feature.type,
        id: feature.id,
        geometry: feature.geometry,
        properties: {
          ...feature.properties,
          // Ajouter la bbox comme propri├®t├® si n├®cessaire
          _bbox: feature.bbox
        }
      })),
      // M├®tadonn├®es dans le CRS ou propri├®t├®s personnalis├®es
      crs: {
        type: "name",
        properties: {
          name: response.metadata.crs
        }
      },
      _metadata: response.metadata
    };
  }

  /**
   * R├®cup├¿re la liste de toutes les cartes disponibles avec leurs m├®tadonn├®es
   * @returns Observable contenant la liste des cartes et statistiques globales
   */
  getMapsList(): Observable<MapListResponse> {
    const url = "/v1/maplist";

    return this.backendRequestManager.get<MapListResponse>(
      this.applicationConfigService.getEndpointFor(url)
    );
  }

  /**
   * Supprime une carte (ligne de registre + table de features) par son nom
   * @param mapName Nom de la carte ├á supprimer (tel qu'affich├® dans la liste des cartes)
   * @returns Observable contenant le r├®sultat de la suppression
   */
  deleteMap(mapName: string, lot?: string): Observable<MapDeleteResponse> {
    const url = "/v1/mapdelete";

    if (!mapName || mapName.trim().length === 0) {
      throw new Error('Le nom de la carte est requis');
    }

    // Avec un lot : ce lot seul (un département d'une carte nationale). Le
    // dernier lot retiré emporte la carte.
    const params: { [cle: string]: string } = { map_name: mapName };
    if (lot) params['lot'] = lot;

    return this.backendRequestManager.delete<MapDeleteResponse>(
      this.applicationConfigService.getEndpointFor(url),
      { params }
    );
  }

  /**
   * R├®cup├¿re uniquement la liste des noms de cartes (pour les s├®lecteurs)
   * @returns Observable contenant un tableau de noms de cartes
   */
  getMapNames(): Observable<string[]> {
    return new Observable(observer => {
      this.getMapsList().subscribe({
        next: (response) => {
          const names = response.maps.map(map => map.name);
          observer.next(names);
          observer.complete();
        },
        error: (error) => {
          observer.error(error);
        }
      });
    });
  }

  /**
   * Recherche une carte par son nom
   * @param mapName Nom de la carte ├á rechercher
   * @returns Observable contenant les informations de la carte ou null si non trouv├®e
   */
  getMapByName(mapName: string): Observable<MapListItem | null> {
    return new Observable(observer => {
      this.getMapsList().subscribe({
        next: (response) => {
          const map = response.maps.find(m => m.name === mapName);
          observer.next(map || null);
          observer.complete();
        },
        error: (error) => {
          observer.error(error);
        }
      });
    });
  }

  /**
   * R├®cup├¿re les statistiques globales des cartes
   * @returns Observable contenant les statistiques agr├®g├®es
   */
  getMapsStatistics(): Observable<{
    total_maps: number;
    total_features: number;
    maps_by_crs: { [crs: string]: number };
    average_features_per_map: number;
    last_updated: string;
  }> {
    return new Observable(observer => {
      this.getMapsList().subscribe({
        next: (response) => {
          // Calcul des statistiques
          const mapsByCrs: { [crs: string]: number } = {};
          
          response.maps.forEach(map => {
            const crs = map.crs || 'Unknown';
            mapsByCrs[crs] = (mapsByCrs[crs] || 0) + 1;
          });

          const averageFeatures = response.total_maps > 0 
            ? Math.round(response.metadata.total_features_across_all_maps / response.total_maps)
            : 0;

          const stats = {
            total_maps: response.total_maps,
            total_features: response.metadata.total_features_across_all_maps,
            maps_by_crs: mapsByCrs,
            average_features_per_map: averageFeatures,
            last_updated: response.metadata.request_timestamp
          };

          observer.next(stats);
          observer.complete();
        },
        error: (error) => {
          observer.error(error);
        }
      });
    });
  }

  /**
   * Filtre les cartes par syst├¿me de coordonn├®es
   * @param crs Syst├¿me de coordonn├®es ├á filtrer (ex: 'EPSG:4326')
   * @returns Observable contenant les cartes correspondant au CRS
   */
  getMapsByCrs(crs: string): Observable<MapListItem[]> {
    return new Observable(observer => {
      this.getMapsList().subscribe({
        next: (response) => {
          const filteredMaps = response.maps.filter(map => map.crs === crs);
          observer.next(filteredMaps);
          observer.complete();
        },
        error: (error) => {
          observer.error(error);
        }
      });
    });
  }

  /**
   * V├®rifie si une carte existe par son nom
   * @param mapName Nom de la carte ├á v├®rifier
   * @returns Observable<boolean> - true si la carte existe
   */
  mapExists(mapName: string): Observable<boolean> {
    return new Observable(observer => {
      this.getMapByName(mapName).subscribe({
        next: (map) => {
          observer.next(map !== null);
          observer.complete();
        },
        error: (error) => {
          observer.error(error);
        }
      });
    });
  }

  /**
   * R├®cup├¿re les cartes tri├®es par nombre de features (d├®croissant)
   * @returns Observable contenant les cartes tri├®es
   */
  getMapsSortedByFeatureCount(): Observable<MapListItem[]> {
    return new Observable(observer => {
      this.getMapsList().subscribe({
        next: (response) => {
          const sortedMaps = [...response.maps].sort((a, b) => b.features_count - a.features_count);
          observer.next(sortedMaps);
          observer.complete();
        },
        error: (error) => {
          observer.error(error);
        }
      });
    });
  }

  // =============================================================================
  // POINT-IN-POLYGON & ATTRIBUTE VALUE RETRIEVAL
  // =============================================================================

  /**
   * R├®cup├¿re la valeur d'un attribut pour une position donn├®e (point-in-polygon)
   * @param params Param├¿tres contenant le nom de carte, l'attribut et les coordonn├®es
   * @returns Observable contenant la valeur de l'attribut et l'ID de la feature
   */
  getAttributeValue(params: MapAttributeValueParams): Observable<MapAttributeValueResponse> {
    const url = "/v1/mapgetvalue";
    
    // Validation des param├¿tres
    this.validateAttributeValueParams(params);
    
    // Construction des param├¿tres de requ├¬te
    const queryParams = {
      map_name: params.mapName,
      attribute: params.attribute,
      lat: params.lat.toString(),
      lon: params.lon.toString()
    };

    return this.backendRequestManager.get<MapAttributeValueResponse>(
      this.applicationConfigService.getEndpointFor(url),
      { params: queryParams }
    );
  }

  /**
   * M├®thode utilitaire pour r├®cup├®rer une valeur d'attribut avec gestion d'erreur
   * @param mapName Nom de la carte
   * @param attribute Nom de l'attribut
   * @param lat Latitude
   * @param lon Longitude
   * @returns Observable contenant la valeur ou null si non trouv├®e
   */
  getAttributeValueSafe(mapName: string, attribute: string, lat: number, lon: number): Observable<any | null> {
    return new Observable(observer => {
      this.getAttributeValue({ mapName, attribute, lat, lon }).subscribe({
        next: (response) => {
          observer.next(response.value);
          observer.complete();
        },
        error: (error) => {
          // Si c'est une erreur 404 (NO_POLYGON_FOUND), on retourne null au lieu d'une erreur
          if (error.status === 404) {
            observer.next(null);
            observer.complete();
          } else {
            observer.error(error);
          }
        }
      });
    });
  }

  /**
   * Teste si un point est contenu dans une feature de la carte
   * @param mapName Nom de la carte
   * @param lat Latitude
   * @param lon Longitude
   * @returns Observable<boolean> - true si le point est dans un polygone
   */
  isPointInMap(mapName: string, lat: number, lon: number): Observable<boolean> {
    return new Observable(observer => {
      // On utilise un attribut fictif pour tester la pr├®sence
      this.getAttributeValue({ mapName, attribute: 'id', lat, lon }).subscribe({
        next: (response) => {
          observer.next(true);
          observer.complete();
        },
        error: (error) => {
          if (error.status === 404) {
            observer.next(false);
            observer.complete();
          } else {
            observer.error(error);
          }
        }
      });
    });
  }

  /**
   * R├®cup├¿re toutes les propri├®t├®s d'une feature ├á une position donn├®e
   * @param mapName Nom de la carte
   * @param lat Latitude
   * @param lon Longitude
   * @param attributes Liste des attributs ├á r├®cup├®rer
   * @returns Observable contenant un objet avec toutes les valeurs demand├®es
   */
  getMultipleAttributeValues(
    mapName: string, 
    lat: number, 
    lon: number, 
    attributes: string[]
  ): Observable<{ [key: string]: any }> {
    return new Observable(observer => {
      const results: { [key: string]: any } = {};
      let completed = 0;
      let hasError = false;
      
      if (attributes.length === 0) {
        observer.next(results);
        observer.complete();
        return;
      }
      
      attributes.forEach(attribute => {
        this.getAttributeValueSafe(mapName, attribute, lat, lon).subscribe({
          next: (value) => {
            if (!hasError) {
              results[attribute] = value;
              completed++;
              
              if (completed === attributes.length) {
                observer.next(results);
                observer.complete();
              }
            }
          },
          error: (error) => {
            if (!hasError) {
              hasError = true;
              observer.error(error);
            }
          }
        });
      });
    });
  }

  /**
   * Applique des valeurs de carte GeoJSON aux b├ótiments (pour usage avec MultiServiceManager)
   * @param mapName Nom de la carte
   * @param attribute Attribut ├á r├®cup├®rer
   * @param coordinates Tableau de coordonn├®es [lat, lon][]
   * @returns Observable contenant les valeurs correspondantes
   */
  batchGetAttributeValues(
    mapName: string, 
    attribute: string, 
    coordinates: Array<{lat: number, lon: number, id?: any}>
  ): Observable<Array<{id?: any, value: any, found: boolean}>> {
    return new Observable(observer => {
      const results: Array<{id?: any, value: any, found: boolean}> = [];
      let completed = 0;
      let hasError = false;
      
      if (coordinates.length === 0) {
        observer.next(results);
        observer.complete();
        return;
      }
      
      coordinates.forEach((coord, index) => {
        this.getAttributeValueSafe(mapName, attribute, coord.lat, coord.lon).subscribe({
          next: (value) => {
            if (!hasError) {
              results[index] = {
                id: coord.id,
                value: value,
                found: value !== null
              };
              completed++;
              
              if (completed === coordinates.length) {
                observer.next(results);
                observer.complete();
              }
            }
          },
          error: (error) => {
            if (!hasError) {
              hasError = true;
              observer.error(error);
            }
          }
        });
      });
    });
  }

  /**
   * Valide les param├¿tres pour get_attribute_value
   * @param params Param├¿tres ├á valider
   * @throws Error si les param├¿tres sont invalides
   */
  private validateAttributeValueParams(params: MapAttributeValueParams): void {
    if (!params.mapName || params.mapName.trim().length === 0) {
      throw new Error('Le nom de la carte est requis');
    }

    if (!params.attribute || params.attribute.trim().length === 0) {
      throw new Error('Le nom de l\'attribut est requis');
    }

    // Validation des coordonn├®es
    if (isNaN(params.lat) || isNaN(params.lon)) {
      throw new Error('Les coordonn├®es doivent ├¬tre des nombres valides');
    }

    // Validation des limites g├®ographiques
    if (params.lat < -90 || params.lat > 90) {
      throw new Error('La latitude doit ├¬tre comprise entre -90 et 90 degr├®s');
    }

    if (params.lon < -180 || params.lon > 180) {
      throw new Error('La longitude doit ├¬tre comprise entre -180 et 180 degr├®s');
    }
  }
}
