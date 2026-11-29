import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { map } from 'rxjs/operators';
import { ApplicationConfigService } from '@cadriciel/core';
import { BackendRequestManager } from '../shared/backend-request-manager';

// Interface pour la réponse de l'endpoint get_sheet_names
export interface ExcelSheetsResponse {
  sheetnames: string[];
}

// Interface pour les erreurs
export interface ExcelErrorResponse {
  error: string;
}

// Interface pour les bâtiments à recalculer
export interface BuildingToRecalculate {
  building_id: number;
  group_id: number;
  group_name: string;
  group_tablename: string;
}

// Interface pour les bâtiments à recalculer (bat_add_xlsx)
export interface BuildingToRecalculateBatAdd {
  building_id: number;
  group_id: number;
  operation: 'created' | 'updated';
  row_number: number;
}

// Interface pour la réponse de l'endpoint calculation_add
export interface CalculationAddResponse {
  filename: string;
  calculation_name: string;
  inputs: string[];
  indicators: string[];
  datas: string[];
  summary: {
    inputs_count: number;
    indicators_count: number;
    datas_count: number;
    metadatas_count?: number;
    transversal_inputs_count?: number;
    refus_count?: number;
    avertissements_count?: number;
  };
  /**
   * Le rapport du vérificateur d'import, rendu **que l'import ait réussi ou
   * non** : en cas de refus il est dans le corps du 400, en cas de succès il
   * porte les avertissements. Typé en `unknown` ici pour ne pas faire dépendre
   * ce service d'un composant d'affichage ; la forme exacte est
   * `RapportImport`, dans
   * `shared/diagnostic/import-report-panel.component.ts`.
   */
  rapport?: unknown;
  recalculation: {
    mode: string;
    status: string;
    buildings_to_recalculate: BuildingToRecalculate[];
    summary: {
      total_buildings: number;
      total_groups: number;
      buildings_count: number;
    };
    message: string;
  };
}

// Interface pour la réponse de l'endpoint bat_add_xlsx
export interface BatAddXlsxResponse {
  filename: string;
  total_rows: number;
  success_count: number;
  error_count: number;
  operations: {
    created: number;
    updated: number;
  };
  buildings_to_recalculate: BuildingToRecalculateBatAdd[];
  columns_found: string[];
  processing_method: string;
  recalculation: {
    mode: string;
    buildings_count: number;
    message: string;
  };
  success_rate: number;
  status_message: string;
  errors?: string[];
  has_more_errors?: boolean;
  sample_values?: any[];
}

// Interface pour les paramètres d'import de calcul
export interface CalculationImportParams {
  file: File;
  input_sheet: string;
  indicator_sheet: string;
  header_rows: number;
}

// Interface pour les paramètres d'ajout de bâtiments
export interface BatAddXlsxParams {
  file: File;
  group_id: number;
  nhead?: number; // optionnel, défaut à 1
}

// Interface pour les paramètres d'export de calcul
export interface CalculationExportParams {
  kind_id: number;
  group_id: number;
}

/**
 * Service pour la gestion des fichiers Excel et des imports/exports
 * 
 * Ce service fournit des méthodes pour :
 * - Importer des calculs depuis des fichiers Excel
 * - Ajouter des bâtiments depuis des fichiers Excel
 * - Récupérer les listes de bâtiments nécessitant un recalcul
 * - Valider et traiter les données Excel
 * 
 * @example
 * ```typescript
 * // Import de calculs
 * this.excelService.importCalculationsFromSheets(file, 'Inputs', 'Indicators', 1)
 *   .subscribe(response => {
 *     console.log(`${response.calculation_name} importé`);
 *     const buildingsToRecalc = this.excelService.extractBuildingsToRecalculate(response);
 *     // Traiter les bâtiments à recalculer...
 *   });
 * 
 * // Ajout de bâtiments
 * this.excelService.addBuildingsWithValidation(file, groupId, 1)
 *   .subscribe(response => {
 *     console.log(this.excelService.getSummaryMessage(response));
 *     const buildingsToRecalc = this.excelService.extractBuildingsToRecalculateFromBatAdd(response);
 *     // Traiter les bâtiments à recalculer...
 *   });
 * ```
 */
@Injectable({ providedIn: 'root' })
export class ExcelService {
  constructor(
    private httpClient: HttpClient,
    private applicationConfigService: ApplicationConfigService,
    private backendRequestManager: BackendRequestManager
  ) {}

  /**
   * Récupère la liste des feuilles d'un fichier Excel
   * @param file Le fichier Excel à analyser
   * @returns Observable contenant la liste des noms des feuilles
   */
  getSheetNames(file: File): Observable<ExcelSheetsResponse> {
    const url = "/v1/getsheetnames";
    // Création du FormData pour l'upload de fichier
    const formData = new FormData();
    formData.append('file', file);
    return this.backendRequestManager.post<ExcelSheetsResponse>(
      this.applicationConfigService.getEndpointFor(url),
      formData
    );
  }

  /**
   * Importe des calculs à partir d'un fichier Excel
   * @param params Paramètres d'import contenant le fichier et la configuration
   * @returns Observable contenant le résultat de l'import
   */
  importCalculations(params: CalculationImportParams): Observable<CalculationAddResponse> {
    const url = "/v1/calculationadd";
    
    // Création du FormData pour l'upload avec tous les paramètres
    const formData = new FormData();
    formData.append('file', params.file);
    formData.append('input_sheet', params.input_sheet);
    formData.append('indicator_sheet', params.indicator_sheet);
    formData.append('header_rows', params.header_rows.toString());

    return this.backendRequestManager.post<CalculationAddResponse>(
      this.applicationConfigService.getEndpointFor(url),
      formData
    );
  }

  /**
   * Ajoute des bâtiments à partir d'un fichier Excel
   * @param params Paramètres contenant le fichier, group_id et configuration
   * @returns Observable contenant le résultat de l'ajout
   */
  addBuildingsFromExcel(params: BatAddXlsxParams): Observable<BatAddXlsxResponse> {
    const url = "/v1/bataddxlsx";
    
    // Création du FormData pour l'upload avec tous les paramètres
    const formData = new FormData();
    formData.append('file', params.file);
    formData.append('group_id', params.group_id.toString());
    
    if (params.nhead !== undefined) {
      formData.append('nhead', params.nhead.toString());
    }

    return this.backendRequestManager.post<BatAddXlsxResponse>(
      this.applicationConfigService.getEndpointFor(url),
      formData
    );
  }

  /**
   * Méthode utilitaire pour importer des calculs avec validation
   * @param file Le fichier Excel
   * @param inputSheet Nom de la feuille d'entrée
   * @param indicatorSheet Nom de la feuille d'indicateurs
   * @param headerRows Nombre de lignes d'en-tête (par défaut 1)
   * @returns Observable contenant le résultat de l'import
   */
  importCalculationsFromSheets(
    file: File,
    inputSheet: string,
    indicatorSheet: string,
    headerRows: number = 1
  ): Observable<CalculationAddResponse> {
    // Validation des paramètres
    if (!file) {
      throw new Error('Le fichier est requis');
    }
    
    if (!inputSheet || !indicatorSheet) {
      throw new Error('Les noms des feuilles sont requis');
    }
    
    if (headerRows < 1) {
      throw new Error('Le nombre de lignes d\'en-tête doit être au moins 1');
    }

    return this.importCalculations({
      file,
      input_sheet: inputSheet,
      indicator_sheet: indicatorSheet,
      header_rows: headerRows
    });
  }

  /**
   * Méthode utilitaire pour ajouter des bâtiments avec validation
   * @param file Le fichier Excel
   * @param groupId ID du groupe auquel ajouter les bâtiments
   * @param headerLine Numéro de la ligne d'en-tête (par défaut 1)
   * @returns Observable contenant le résultat de l'ajout
   */
  addBuildingsWithValidation(
    file: File,
    groupId: number,
    headerLine: number = 1
  ): Observable<BatAddXlsxResponse> {
    // Validation des paramètres
    if (!file) {
      throw new Error('Le fichier est requis');
    }
    
    if (!groupId || groupId <= 0) {
      throw new Error('L\'ID du groupe doit être un nombre positif');
    }
    
    if (headerLine < 1) {
      throw new Error('Le numéro de ligne d\'en-tête doit être au moins 1');
    }

    return this.addBuildingsFromExcel({
      file,
      group_id: groupId,
      nhead: headerLine
    });
  }

  /**
   * Extrait la liste des bâtiments à recalculer depuis une réponse de calculation_add
   * @param response Réponse du service calculation_add
   * @returns Liste des bâtiments à recalculer
   */
  extractBuildingsToRecalculate(response: CalculationAddResponse): BuildingToRecalculate[] {
    return response.recalculation?.buildings_to_recalculate || [];
  }

  /**
   * Extrait la liste des bâtiments à recalculer depuis une réponse de bat_add_xlsx
   * @param response Réponse du service bat_add_xlsx
   * @returns Liste des bâtiments à recalculer
   */
  extractBuildingsToRecalculateFromBatAdd(response: BatAddXlsxResponse): BuildingToRecalculateBatAdd[] {
    return response.buildings_to_recalculate || [];
  }

  /**
   * Convertit les bâtiments de bat_add_xlsx vers le format standard
   * @param buildings Liste des bâtiments depuis bat_add_xlsx
   * @param groupName Nom du groupe (optionnel)
   * @param groupTablename Nom de table du groupe (optionnel)
   * @returns Liste des bâtiments au format standard
   */
  convertBatAddBuildingsToStandard(
    buildings: BuildingToRecalculateBatAdd[],
    groupName: string = '',
    groupTablename: string = ''
  ): BuildingToRecalculate[] {
    return buildings.map(building => ({
      building_id: building.building_id,
      group_id: building.group_id,
      group_name: groupName,
      group_tablename: groupTablename
    }));
  }

  /**
   * Exporte les données d'un groupe et kind donné vers un fichier Excel
   * @param params Paramètres d'export contenant kind_id et group_id
   * @returns Observable contenant le fichier Excel en blob
   */
  exportCalculationData(params: CalculationExportParams): Observable<Blob> {
    const url = "/v1/calculationexport";
    
    // Construction des paramètres de requête
    const queryParams = new URLSearchParams();
    queryParams.append('kind_id', params.kind_id.toString());
    queryParams.append('group_id', params.group_id.toString());

    return this.backendRequestManager.get<Blob>(
      `${this.applicationConfigService.getEndpointFor(url)}?${queryParams.toString()}`,
      { responseType: 'blob' }
    );
  }

  /**
   * Télécharge le fichier Excel exporté
   * @param params Paramètres d'export
   * @param filename Nom du fichier (optionnel)
   * @returns Observable du téléchargement
   */
  downloadCalculationExport(params: CalculationExportParams, filename?: string): Observable<void> {
    return this.exportCalculationData(params).pipe(
      map(blob => {
        const url = window.URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = filename || `export_calcul_${params.kind_id}_${params.group_id}.xlsx`;
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        window.URL.revokeObjectURL(url);
      })
    );
  }

  /**
   * Obtient un résumé des opérations effectuées
   * @param response Réponse de l'un des endpoints
   * @returns Résumé formaté
   */
  getSummaryMessage(response: CalculationAddResponse | BatAddXlsxResponse): string {
    if ('calculation_name' in response) {
      // C'est une réponse de calculation_add
      const calc = response as CalculationAddResponse;
      const buildingsCount = calc.recalculation?.buildings_to_recalculate?.length || 0;
      return `Calcul "${calc.calculation_name}" importé avec succès. ${buildingsCount} bâtiments nécessitent un recalcul.`;
    } else {
      // C'est une réponse de bat_add_xlsx
      const bat = response as BatAddXlsxResponse;
      const recalcCount = bat.buildings_to_recalculate?.length || 0;
      return `${bat.success_count} bâtiments traités avec succès. ${recalcCount} nécessitent un recalcul.`;
    }
  }
}