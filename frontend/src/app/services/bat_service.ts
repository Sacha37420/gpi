import { Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';
import { BackendRequestManager } from '../shared/backend-request-manager';
import { Observable, from } from 'rxjs';
import { map, reduce, concatAll } from 'rxjs/operators';
import { Group } from '../components/groupEntities';
import { ApplicationConfigService } from '@cadriciel/core';
import { FiltrePrincipal, FiltreSecondaire} from '../shared/filter_service'
import { CalculationErrorsResponse } from '../models/calculation-errors.model';
import {
  CalculationErrorsExplanation, ImportErrorSurface, ImportErrorsAnalysis
} from '../models/diagnostic.model';

/**
 * D'où vient une valeur déjà en base, telle que le serveur la montre.
 *
 * `null` dans la réponse signifie **origine inconnue**, et non « saisie à la
 * main » : c'est le cas de toutes les valeurs écrites avant l'existence de la
 * table de provenance. Le formulaire ne doit donc rien affirmer dans ce cas.
 *
 * `libelle_source` est la ligne la plus utile de l'ensemble : c'est le libellé
 * sous lequel la source désignait la valeur, et c'est lui qui révèle un
 * mauvais rattachement — une surface juste, rangée dans la mauvaise surface.
 */
export interface ValueProvenance {
  origine: 'manuelle' | 'enrichissement' | 'document' | 'cartographie' | 'import'
         | 'bilan_thermique' | 'performance_reelle' | string | null;
  source: string | null;
  voie: 'projection' | 'arbitrage' | 'interpretation' | string | null;
  libelle_source: string | null;
  citation: string | null;
  /** Page du document où la citation a été lue, quand la source en a une. */
  page: number | null;
  date: string | null;
  fiabilite: string | null;
  maille: string | null;
  methode: string | null;
  score: number | null;
}

/**
 * Ce que le formulaire doit faire d'un champ **occupé**, selon l'origine de sa
 * valeur et le réglage du groupe.
 *
 * Un champ **vide est toujours `visible`** : c'est celui qu'un agent doit
 * remplir. La règle est tenue par le serveur, pas ici.
 */
export type ValueMasquage = 'visible' | 'lecture_seule' | 'cache';

/** De quelle table la valeur a été lue. */
export type ValueSource =
  'inputs' | 'indicators' | 'defaults' | 'transversal' | 'not_found';

/**
 * D'où vient la valeur que **le calcul a vue**.
 *
 * `saisie` et `reecriture` partent tous deux d'une déclaration du parc, et
 * c'est la différence qui compte : une saisie « Mixte » que la méthode traduit
 * en « Artificialisée claire » avant de calculer n'est pas une saisie. Un
 * formulaire qui affiche « Mixte » pendant que le calcul a vu autre chose
 * mente, et aucun contrôle d'import ne peut détecter ce décalage.
 */
export type RetenueDe =
  'saisie' | 'repli' | 'reecriture' | 'indicateur' | 'transversal' | 'aucune';

/**
 * Les quatre absences nommées.
 *
 * Un vide typographique est interdit : le mot **remplace** le nombre, et ces
 * quatre mots ne disent pas la même chose. `rien_saisi` = le parc s'est tu
 * mais un repli a joué · `rien` = ni saisie ni repli · `rien_apres_repli` = le
 * repli lui-même est vide · `jamais_calcule` = le kind n'a pas tourné, ce qui
 * n'est pas une erreur.
 */
export type ValueAbsence =
  'rien_saisi' | 'rien' | 'rien_apres_repli' | 'jamais_calcule';

/**
 * La réponse de `POST /v1/valuegetrow`. **Tous les tableaux sont alignés** sur
 * `param_names`, index par index.
 *
 * Les cinq champs de nature (`valeur_retenue` … `absence`) sont calculés par le
 * serveur et **jamais** déduits ici : la nature croise trois tables et le
 * réglage du groupe, et une page qui la reconstituerait finirait par en avoir
 * une autre. Ils viennent de la même fonction de résolution que l'écran de
 * dérivation des formules, pour qu'une référence interrogée depuis deux écrans
 * rende la même nature.
 */
export interface BatValuesResponse {
  /** La valeur telle que la priorité demandée la désigne. */
  values: (string|number|boolean|null)[];
  /** Aligné sur `param_names`. De quelle table la valeur a été lue. */
  sources?: ValueSource[];
  /** Aligné sur `param_names`. Voir `ValueProvenance`. */
  provenance?: (ValueProvenance | null)[];
  /** Aligné sur `param_names`. Voir `ValueMasquage`. */
  masquage?: ValueMasquage[];
  /** Colonnes réservées à la transversalité : module producteur et date. */
  transversal?: ({ module?: string; date: string | null } | null)[];

  /** Ce que le calcul a vu — pas toujours `values`. */
  valeur_retenue?: (string|number|boolean|null)[];
  /** Ce que le parc a déclaré, avant consolidation. */
  valeur_saisie?: (string|number|boolean|null)[];
  /**
   * Ce que la méthode substitue au silence du parc, quand cette valeur se
   * nomme. `null` si le repli est lui-même calculé, ou si `kind_id` n'a pas
   * été fourni dans la requête.
   */
  valeur_repli?: (string|number|boolean|null)[];
  retenue_de?: RetenueDe[];
  /** Un repli existait et n'a pas servi : la saisie a repris la main. */
  repli_ecarte?: boolean[];
  /** La méthode a traduit la saisie avant de calculer. */
  reecriture?: ({ de: string | null; vers: string | null; declaree: boolean } | null)[];
  absence?: (ValueAbsence | null)[];

  warning?: string;
  priority?: 'indicators_first' | 'inputs_first';
}


// Interface pour les bâtiments à recalculer
export interface BuildingToRecalculate {
  building_id: number;
  group_id: number;
  operation: 'created' | 'updated';
  row_number: number;
}

// Interface pour la réponse d'upload Excel SANS calculs automatiques
export interface BatExcelUploadResponse {
  filename: string;
  total_rows: number;
  success_count: number;
  error_count: number;
  uncalculated:number[];
  operations: {
    created: number;
    updated: number;
  };
  buildings_to_recalculate: BuildingToRecalculate[];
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

// Interface pour une réponse simplifiée (pour d'autres endpoints)
export interface BatOperationResult {
  status: 'success' | 'error';
  operation?: 'created' | 'updated';
  building_id?: number;
  fields_processed?: number;
  auto_calculated?: boolean;
  message?: string;
}

// Interfaces pour les nouveaux endpoints de traitement en 3 étapes

// Interface pour la réponse de préparation d'import
export interface BatPrepareImportResponse {
  ok: boolean;
  session_id: string;
  filename: string;
  total_rows: number;
  columns_found: string[];
  sample_rows: any[];
}

// Interface pour la réponse de traitement d'une entité
export interface BatProcessEntityResponse {
  ok: boolean;
  row_index: number;
  status: 'success' | 'error';
  message: string;
  operation: string;
  building_id: number[];
  operation_type: 'created' | 'updated' | 'error';
  buildings_to_recalculate: BuildingToRecalculate[];
}

// Interface pour la réponse de nettoyage
export interface BatCleanupImportResponse {
  ok: boolean;
  session_id: string;
  records_deleted: number;
}

// Interface pour le workflow complet
export interface BatImportSession {
  session_id: string;
  filename: string;
  total_rows: number;
  columns_found: string[];
  sample_rows: any[];
  processed_rows?: number;
  current_status?: 'prepared' | 'processing' | 'completed' | 'error';
}

// Nombre max d'ids envoyés dans une même requête de suppression
const REMOVE_CHUNK_SIZE = 100;

// Interface pour la réponse de suppression d'enregistrements (remove_bat)
export interface BatRemoveResponse {
  message: string;
  deleted_count: number;
  deleted_ids: number[];
  unknown_ids: number[];
  // Études du module « Bilan thermique » touchées par la suppression :
  // supprimées (plus aucune ligne) ou conservées et marquées « à revoir ».
  thermal_studies_deleted?: number;
  thermal_studies_updated?: number;
}

/**
 * Ce qu'une suppression de lignes ou de groupe a fait aux études « Bilan
 * thermique » (comptes de `remove_bat` et de `groupremove`), ou null si elle
 * n'en a touché aucune. Une étude modifiée a perdu une partie de ses lignes :
 * elle est conservée, « à revoir », et ses résultats sont périmés (D9).
 */
export function thermalStudiesNotice(deleted?: number, updated?: number): string | null {
  const parts: string[] = [];
  if (deleted) {
    parts.push(`${deleted} étude(s) de bilan thermique supprimée(s) avec leurs résultats`);
  }
  if (updated) {
    parts.push(`${updated} étude(s) de bilan thermique conservée(s), à revoir (résultats périmés)`);
  }
  return parts.length ? `Bilan thermique : ${parts.join(' ; ')}.` : null;
}

// Interface pour la suppression d'une entité
export interface BatRemoveEntityResponse {
  ok: boolean;
  row_index: number;
  status: 'deleted';
  message: string;
  records_deleted: number;
}

// Interface pour la liste des imports utilisateur
export interface BatUserImport {
  basename: string;
  owner_email: string;
  type: string;
  created_at?: string;
  session_id: string;
}

export interface BatListUserImportsResponse {
  ok: boolean;
  imports: BatUserImport[];
  total_count: number;
}

// Interface pour une ligne d'import avec aperçu
export interface BatImportRow {
  row_index: number;
  session_id: string;
  group_id: number;
  group_basename: string;
  row_data_preview: any;
}

export interface BatListImportRowsResponse {
  ok: boolean;
  import_basename: string;
  rows: BatImportRow[];
  total_count: number;
  session_id: string;
  group_id: number;
}


@Injectable({ providedIn: 'root' })
export class BatService {
  constructor(
      private backendRequestManager: BackendRequestManager,
      private applicationConfigService: ApplicationConfigService,
      private http: HttpClient
    ) {}
  getBatList(groupId: number, filtresPrincipal : FiltrePrincipal[],filtrefSecondaire : FiltreSecondaire[],offset:number=0,limit:number=100, withPot:boolean=false, potOnly:boolean=false): Observable<{batiment_ids:number[]}> {
    const url = "/v1/batlist";
    const formData = new FormData();
    formData.append('group_id', groupId.toString());
    formData.append("filtrePrincipal",JSON.stringify(filtresPrincipal));
    formData.append("filtreSecondaire",JSON.stringify(filtrefSecondaire));
    formData.append("offset", offset.toString());
    formData.append("limit", limit.toString());
    formData.append("with_pot", withPot ? 'true' : 'false');
    formData.append("pot_only", potOnly ? 'true' : 'false');
    return this.backendRequestManager.post<{batiment_ids:number[]}>(this.applicationConfigService.getEndpointFor(url), formData);
  }
  /**
   * Les valeurs d'un bâtiment, et d'où chacune vient.
   *
   * `kindId` est **facultatif mais utile** : avec lui, le serveur peut *nommer*
   * la valeur de repli de la méthode (`valeur_repli`), qui se lit dans la
   * formule de consolidation et non en base. Sans lui, `retenue_de`,
   * `reecriture`, `repli_ecarte` et `absence` fonctionnent quand même — ils se
   * déduisent des trois tables — mais le repli reste anonyme : l'écran peut
   * dire « repli appliqué » sans pouvoir dire « 2,70 ».
   *
   * Les écrans qui connaissent leur méthode (`filterService.kind_id`) devraient
   * donc le passer.
   */
  getBatValues(groupId: number, batId: number, param_names: string[],
               prioritize_indicators: boolean = false,
               kindId?: number | null): Observable<BatValuesResponse> {
    const url = "/v1/valuegetrow";
    const body: Record<string, unknown> = {
      group_id: groupId, bat_id: batId, param_names, prioritize_indicators
    };
    // `-1` est la convention « tous les kinds » : sans kind unique, le serveur
    // ne peut pas savoir de quelle méthode vient une colonne, et nommer un
    // repli serait une supposition.
    if (kindId !== undefined && kindId !== null && kindId >= 0) {
      body['kind_id'] = kindId;
    }
    return this.backendRequestManager.post<BatValuesResponse>(this.applicationConfigService.getEndpointFor(url), body);
  }
  /**
   * Récupère les métadonnées des inputs et calculated_values pour un kind donné
   * Les inputs incluent désormais le champ 'group' (nom du kind d'origine)
   */
  getValuesNames(kind_id: number, group_id?: number): Observable<{
    inputs: { name: string; type: string; help: string | null; group?: string }[];
    calculated_values: {
      name: string;
      type: string;
      seuils?: number[] | null;
      sens?: 'direct' | 'indirect' | null;
      titres?: string[] | null;
    }[];
  }> {
    const url = "/v1/valuedatas";
    let params = new HttpParams();
    if (kind_id !== null && kind_id !== undefined) {
      params = params.set('kind_id', kind_id.toString());
    }
    if (group_id !== null && group_id !== undefined && group_id >= 0) {
      params = params.set('group_id', group_id.toString());
    }
    return this.backendRequestManager.get<{
      inputs: { name: string; type: string; help: string | null; group?: string }[];
      calculated_values: {
        name: string;
        type: string;
        seuils?: number[] | null;
        sens?: 'direct' | 'indirect' | null;
        titres?: string[] | null;
      }[];
    }>(this.applicationConfigService.getEndpointFor(url), { params });
  }
  /**
   * Déplace un bâtiment sur la carte. Écrit `_latitude_` et `_longitude_` du
   * bâtiment ET de son enregistrement potentiel dans la MÊME transaction, avec
   * une provenance manuelle qui protégera ensuite la coordonnée contre un
   * réécrasement par l'enrichissement automatique.
   *
   * Ne pas remplacer par deux `setValue` : le réel et le potentiel se
   * retrouveraient à deux endroits différents dès que le second échoue, et
   * plus rien ne dirait lequel est juste.
   *
   * Refusé en 403 `DEPLACEMENT_DESACTIVE` si le template de page carte du
   * groupe ne porte pas `deplacement.actif`.
   */
  setBuildingPosition(groupId: number, batId: number, latitude: number, longitude: number):
      Observable<{message: string; bat_ids: number[]; potentiel_deplace: boolean}> {
    const url = "/v1/batsetposition";
    return this.backendRequestManager.post<{message: string; bat_ids: number[]; potentiel_deplace: boolean}>(
      this.applicationConfigService.getEndpointFor(url),
      { group_id: groupId, bat_id: batId, latitude, longitude },
      { headers: { 'Content-Type': 'application/json' } }
    );
  }

  /**
   * Écrit une valeur, en disant d'où elle vient.
   *
   * `origine` omise : le serveur retient `manuelle`, ce qui est juste pour une
   * saisie au formulaire ou au tableau. **Tout appelant automatique doit se
   * déclarer** — une valeur lue par l'IA dans un document ou prise dans une
   * cartographie, enregistrée sans son origine, devient indiscernable d'une
   * saisie humaine : plus rien ne permet de la masquer, de la vérifier par sa
   * citation, ni de la rafraîchir plus tard.
   *
   * Seules `manuelle`, `document`, `cartographie` et `import` sont acceptées ;
   * le serveur ramène tout le reste à `manuelle`.
   */
  setValue(groupId: number, batId: number, paramName: string, value: string,
           recalculate: boolean = true,
           provenance?: {
             origine?: 'manuelle' | 'document' | 'cartographie' | 'import';
             source?: string | null;
             libelle_source?: string | null;
             citation?: string | null;
             page?: number | null;
           }): Observable<{success: boolean}> {
    const url = "/v1/valueset";
    const body = {
      group_id: groupId,
      bat_id: batId,
      param_name: paramName,
      value: value,
      recalculate: recalculate,
      ...(provenance || {})
    };
    return this.backendRequestManager.post<{success: boolean}>(this.applicationConfigService.getEndpointFor(url), body);
  }

  // Nouveaux endpoints de traitement en 3 étapes obligatoire

  /**
   * Étape 1: Prépare l'import d'un fichier Excel de bâtiments
   * Parse le fichier et le stocke temporairement
   */
  prepareBatImport(groupId: number, file: File, nhead?: number): Observable<BatPrepareImportResponse> {
    const url = "/v1/batprepareimport";
    const formData = new FormData();
    formData.append('group_id', groupId.toString());
    formData.append('file', file);
    
    if (nhead !== undefined) {
      formData.append('nhead', nhead.toString());
    }
    
    return this.backendRequestManager.post<BatPrepareImportResponse>(this.applicationConfigService.getEndpointFor(url), formData);
  }

  /**
   * Étape 2a: Traite une ligne spécifique depuis les données temporaires
   */
  processBatEntity(sessionId: string, groupId: number, rowIndex: number): Observable<BatProcessEntityResponse> {
    const url = "/v1/batprocessentity";
    const body = {
      session_id: sessionId,
      group_id: groupId,
      row_index: rowIndex
    };
    
    return this.backendRequestManager.post<BatProcessEntityResponse>(this.applicationConfigService.getEndpointFor(url), body);
  }

  /**
   * Étape 2.5: Supprime une ligne spécifique de la base temporaire après traitement réussi
   */
  removeBatEntity(sessionId: string, groupId: number, rowIndex: number): Observable<BatRemoveEntityResponse> {
    const url = "/v1/batremoveentity";
    const body = {
      session_id: sessionId,
      group_id: groupId,
      row_index: rowIndex
    };
    
    return this.backendRequestManager.post<BatRemoveEntityResponse>(this.applicationConfigService.getEndpointFor(url), body);
  }

  /**
   * Étape 3: Nettoie les données temporaires d'une session d'import
   */
  cleanupBatImport(sessionId: string, groupId: number): Observable<BatCleanupImportResponse> {
    const url = "/v1/batcleanupimport";
    const body = {
      session_id: sessionId,
      group_id: groupId
    };
    
    return this.backendRequestManager.post<BatCleanupImportResponse>(this.applicationConfigService.getEndpointFor(url), body);
  }

  /**
   * Liste les bases de données d'import créées par l'utilisateur connecté
   */
  listUserImports(): Observable<BatListUserImportsResponse> {
    const url = "/v1/batlistuserimports";
    return this.backendRequestManager.get<BatListUserImportsResponse>(this.applicationConfigService.getEndpointFor(url));
  }

  /**
   * Liste les row_index présents dans une base d'import spécifique
   */
  listImportRows(importBasename: string): Observable<BatListImportRowsResponse> {
    const url = "/v1/batlistimportrows";
    const body = {
      import_basename: importBasename
    };
    
    return this.backendRequestManager.post<BatListImportRowsResponse>(this.applicationConfigService.getEndpointFor(url), body);
  }

  /**
   * Extrait la liste des bâtiments à recalculer depuis la réponse
   */
  extractBuildingsToRecalculate(response: BatExcelUploadResponse): BuildingToRecalculate[] {
    return response.buildings_to_recalculate || [];
  }

  /**
   * Déclenche un recalcul pour un ou plusieurs bâtiments en un seul appel HTTP.
   * @param kindId ID du kind à calculer, -1 pour tous les kinds (défaut)
   */
  recalculateBuilding(groupId: number, buildingIds: number | number[], kindId: number = -1): Observable<BatOperationResult> {
    const ids = Array.isArray(buildingIds) ? buildingIds : [buildingIds];
    const url = `/v1/calculationcalculate?kind_id=${kindId}&group_id=${groupId}&bat_ids=${ids.join(',')}`;
    return this.backendRequestManager.get<any>(this.applicationConfigService.getEndpointFor(url)).pipe(
      map((response: any) => {
        if (response.status === 'success' || response.status === 'partial') {
          return {
            status: 'success' as const,
            message: response.message || 'Recalcul effectué avec succès'
          };
        } else {
          return {
            status: 'error' as const,
            message: response.message || response.error || 'Échec du recalcul'
          };
        }
      })
    );
  }

  /**
   * Génère un message de résumé pour les résultats d'import
   */
  getImportSummaryMessage(response: BatExcelUploadResponse): string {
    const { operations, total_rows, success_rate, recalculation } = response;
    
    let message = `Import de ${total_rows} ligne${total_rows > 1 ? 's' : ''} `;
    message += `(${success_rate}% de réussite)\n`;
    
    if (operations.created > 0) {
      message += `• ${operations.created} nouveau${operations.created > 1 ? 'x' : ''} bâtiment${operations.created > 1 ? 's' : ''} créé${operations.created > 1 ? 's' : ''}\n`;
    }
    
    if (operations.updated > 0) {
      message += `• ${operations.updated} bâtiment${operations.updated > 1 ? 's' : ''} mis à jour\n`;
    }
    
    if (recalculation.buildings_count > 0) {
      message += `• ${recalculation.buildings_count} bâtiment${recalculation.buildings_count > 1 ? 's' : ''} nécessite${recalculation.buildings_count > 1 ? 'nt' : ''} un recalcul\n`;
    }

    return message.trim();
  }

  /**
   * Lance les calculs pour tous les types (kinds) d'un bâtiment
   * @param groupId ID du groupe
   * @param batId ID du bâtiment
   * @returns Observable avec les résultats des calculs
   */
  calculateAllKinds(groupId: number, batId: number): Observable<{
    status: 'success' | 'partial_success' | 'unknown';
    successful_kinds: number;
    total_kinds: number;
    failed_kinds?: any[];
    message: string;
    bat_id: number;
    group_basename: string;
  }> {
    const url = "/v1/calculationcalculate";
    const params = new HttpParams()
      .set('group_id', groupId.toString())
      .set('bat_id', batId.toString());
    
    return this.backendRequestManager.get<{
      status: 'success' | 'partial_success' | 'unknown';
      successful_kinds: number;
      total_kinds: number;
      failed_kinds?: any[];
      message: string;
      bat_id: number;
      group_basename: string;
    }>(this.applicationConfigService.getEndpointFor(url), { params: params });
  }

  /**
   * Erreurs du dernier calcul pour un ou plusieurs bâtiments.
   *
   * Renvoie, kind par kind, les indicators/default en erreur (à colorer en
   * rouge) et les inputs dont ils dépendent (causes probables, à colorer en
   * jaune). Ne déclenche aucun calcul : la table est alimentée par
   * /v1/calculationcalculate, donc appeler cette méthode APRÈS un recalcul.
   *
   * @param groupId ID du groupe
   * @param batIds  un ou plusieurs IDs de bâtiments
   * @param kindId  kind ciblé, ou -1 pour tous les kinds du groupe (défaut)
   */
  getCalculationErrors(groupId: number, batIds: number | number[], kindId: number = -1): Observable<CalculationErrorsResponse> {
    const ids = Array.isArray(batIds) ? batIds : [batIds];
    const url = "/v1/calculationerrors";
    const params = new HttpParams()
      .set('group_id', groupId.toString())
      .set('bat_ids', ids.join(','))
      .set('kind_id', kindId.toString());

    return this.backendRequestManager.get<CalculationErrorsResponse>(
      this.applicationConfigService.getEndpointFor(url), { params: params }
    );
  }

  /**
   * Explication en français des erreurs du dernier calcul d'UN bâtiment.
   *
   * N'écrit rien, ne recalcule rien : reprend le rapport de
   * /v1/calculationerrors, y joint la valeur et l'aide de chaque champ en
   * cause, et rend un résumé plus des actions ordonnées du champ qui débloque
   * le plus d'éléments à celui qui en débloque le moins.
   *
   * Un bâtiment à la fois, et c'est voulu : les valeurs sont propres à un
   * bâtiment, et un lot de cent coûterait cent appels d'inférence. Rôle
   * ANALYSTE.
   *
   * `explication.appel_effectue` à faux n'est pas un échec : il signifie
   * qu'il n'y avait rien à expliquer, et `explication.erreur` dit pourquoi.
   * Une panne d'Albert, elle, répond un code 5xx.
   */
  explainCalculationErrors(groupId: number, batId: number, kindId: number = -1):
      Observable<CalculationErrorsExplanation> {
    const url = "/v1/albertcalculationerrorsexplain";
    const params = new HttpParams()
      .set('group_id', groupId.toString())
      .set('bat_id', batId.toString())
      .set('kind_id', kindId.toString());

    return this.backendRequestManager.get<CalculationErrorsExplanation>(
      this.applicationConfigService.getEndpointFor(url), { params: params }
    );
  }

  /**
   * Analyse d'un lot d'erreurs d'import : groupées par cause, ordonnées.
   *
   * `erreurs` est le lot tel que l'import vient de le rendre — les chaînes de
   * `errors` pour /v1/bataddxlsx et /v1/batprocessall, les `warnings` pour
   * l'import de relevés, ou l'objet `error_details` de /v1/calculationadd.
   * Les groupes désignent les erreurs par leur INDICE dans ce lot : une
   * erreur citée hors du lot est impossible.
   *
   * Aucun fichier n'est corrigé. Le `hint` de l'équipe technique est rendu à
   * part (`hints_humains`) et doit s'afficher comme tel, jamais fondu dans le
   * geste proposé par le modèle. Rôle CONTRIBUTEUR.
   */
  explainImportErrors(groupId: number, surface: ImportErrorSurface, erreurs: unknown[]):
      Observable<ImportErrorsAnalysis> {
    const url = "/v1/albertimporterrorsexplain";
    return this.backendRequestManager.post<ImportErrorsAnalysis>(
      this.applicationConfigService.getEndpointFor(url),
      { group_id: groupId, surface, erreurs },
      { headers: { 'Content-Type': 'application/json' } }
    );
  }

  /**
   * Supprime un enregistrement spécifique à partir de son id SQL
   */
  deleteBatiment(groupId: number, batId: number): Observable<BatRemoveResponse> {
    return this.deleteBatiments(groupId, [batId]);
  }

  /**
   * Supprime plusieurs enregistrements en une fois à partir de leurs ids SQL.
   * Les ids sont envoyés par paquets pour ne pas dépasser la taille max d'une URL.
   */
  deleteBatiments(groupId: number, batIds: number[]): Observable<BatRemoveResponse> {
    const url = "/v1/buildings/remove_bat";
    const requests: Observable<BatRemoveResponse>[] = [];
    for (let i = 0; i < batIds.length; i += REMOVE_CHUNK_SIZE) {
      const params = new HttpParams()
        .set('group_id', groupId.toString())
        .set('bat_ids', batIds.slice(i, i + REMOVE_CHUNK_SIZE).join(','));
      requests.push(
        this.backendRequestManager.delete<BatRemoveResponse>(this.applicationConfigService.getEndpointFor(url), { params })
      );
    }
    const empty: BatRemoveResponse = {
      message: '', deleted_count: 0, deleted_ids: [], unknown_ids: [],
      thermal_studies_deleted: 0, thermal_studies_updated: 0
    };
    return from(requests).pipe(
      concatAll(),
      reduce((acc: BatRemoveResponse, res: BatRemoveResponse) => ({
        message: '',
        deleted_count: acc.deleted_count + (res.deleted_count || 0),
        deleted_ids: [...acc.deleted_ids, ...(res.deleted_ids || [])],
        unknown_ids: [...acc.unknown_ids, ...(res.unknown_ids || [])],
        // Une étude dont les lignes tombent dans deux paquets est comptée
        // « modifiée » par le premier puis « supprimée » par le second.
        thermal_studies_deleted: (acc.thermal_studies_deleted || 0) + (res.thermal_studies_deleted || 0),
        thermal_studies_updated: (acc.thermal_studies_updated || 0) + (res.thermal_studies_updated || 0)
      }), empty),
      map(acc => ({ ...acc, message: `${acc.deleted_count} enregistrement(s) supprimé(s)` }))
    );
  }

  /**
   * Génère des clés d'accès pour tous les bâtiments d'un groupe
   * Retourne un CSV avec les triplets (id_site, id_batiment, id_section) et leurs clés
   */
  generateAccessKeys(groupId: number, validityDays: number = 30): Observable<string> {
    const url = "/v1/batgenerateaccesskeys";
    
    // Le backend attend des FormData et retourne du CSV (text/csv)
    const formData = new FormData();
    formData.append('group_id', groupId.toString());
    formData.append('validity_days', validityDays.toString());
    
    // Utiliser HttpClient directement car le backend retourne du texte CSV, pas du JSON
    return this.http.post(
      this.applicationConfigService.getEndpointFor(url),
      formData,
      { responseType: 'text' }
    );
  }
}