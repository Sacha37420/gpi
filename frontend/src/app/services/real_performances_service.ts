import { Injectable } from '@angular/core';
import { HttpParams, HttpHeaders } from '@angular/common/http';
import { Observable } from 'rxjs';
import { BackendRequestManager } from '../shared/backend-request-manager';
import { ApplicationConfigService } from '@cadriciel/core';

export interface ColumnMapping {
  id_site?: string;          // mode classique : nom de la colonne dans le fichier
  fixed_id_site?: string;    // mode par-fichier : valeur fixe injectée pour toutes les lignes
  id_batiment?: string;
  id_section?: string;
  datetime: string;
  data_columns: { [colName: string]: string };         // colName → meter_type
  meter_refs?: { [colName: string]: string };          // colName → ref fixe
  meter_refs_columns?: { [colName: string]: string };  // colName → colonne du fichier contenant la ref
  exterior_columns?: string[];
}

export interface RpEntity {
  id_site: string;
  id_batiment: string;
  id_section: string;
  readings_count: number;
}

export interface RpPrepareResponse {
  ok: boolean;
  session_id: string;
  entities: RpEntity[];
  total_readings: number;
  data_columns: { [colName: string]: string };
}

export interface RpImportSession {
  session_id: string;
  created_at: string;
  total_readings: number;
  entities: RpEntity[];
  data_columns: { [colName: string]: string };
  filename: string;
}

export interface RpProcessResponse {
  ok: boolean;
  already_processed?: boolean;
  entity: RpEntity;
  bat_created: boolean;
  meters_created: number;
  readings_inserted: number;
  readings_updated: number;
  readings_skipped: number;
  warnings?: string[];
  error_message?: string;
}

export interface RpCleanupResponse {
  ok: boolean;
  session_id: string;
  records_deleted: number;
}

export interface RpMeter {
  meter_id: number;
  bat_id: number;
  level: 'site' | 'batiment' | 'section';
  meter_type: string;
  meter_ref: string;
  is_exterior: boolean;
  id_site: string;
  id_batiment: string;
  id_section: string;
  reading_count: number;
  dt_min: string | null;
  dt_max: string | null;
}

export interface RpReading {
  id: number;
  dt: string;
  value: number;
}

export const METER_TYPES: { key: string; label: string; category: 'energy' | 'env' | 'energy_param' }[] = [
  { key: 'gaz',           label: 'Gaz naturel',             category: 'energy' },
  { key: 'electricite',   label: 'Électricité',             category: 'energy' },
  { key: 'fioul',         label: 'Fioul',                   category: 'energy' },
  { key: 'bois',          label: 'Bois / Biomasse',         category: 'energy' },
  { key: 'granules',      label: 'Granulés',                category: 'energy' },
  { key: 'reseau_chaleur',label: 'Réseau de chaleur urbain',category: 'energy' },
  { key: 'reseau_froid',  label: 'Réseau de froid urbain',  category: 'energy' },
  { key: 'propane',       label: 'Propane / GPL',           category: 'energy' },
  { key: 'charbon',       label: 'Charbon',                 category: 'energy' },
  { key: 'autre',         label: 'Autre énergie',           category: 'energy' },
  { key: 'temperature',   label: 'Température (°C)',        category: 'env' },
  { key: 'luminosite',    label: 'Luminosité (lux)',        category: 'env' },
  { key: 'humidite',      label: 'Humidité (%)',            category: 'env' },
  { key: 'co2',           label: 'CO₂ (ppm)',               category: 'env' },
  { key: 'dju',           label: 'DJU — Degrés Jours Unifiés (chauffage)',       category: 'energy_param' },
  { key: 'djf',           label: 'DJF — Degrés Jours Unifiés (refroidissement)', category: 'energy_param' },
];

@Injectable({ providedIn: 'root' })
export class RealPerformancesService {
  constructor(
    private backendRequestManager: BackendRequestManager,
    private applicationConfigService: ApplicationConfigService,
  ) {}

  private url(path: string): string {
    return this.applicationConfigService.getEndpointFor(path);
  }

  prepare(groupId: number, file: File, mapping: ColumnMapping): Observable<RpPrepareResponse> {
    const formData = new FormData();
    formData.append('group_id', groupId.toString());
    formData.append('file', file);
    formData.append('column_mapping', JSON.stringify(mapping));
    return this.backendRequestManager.post<RpPrepareResponse>(this.url('/v1/realperformancesimportprepare'), formData);
  }

  process(sessionId: string, groupId: number, entity: RpEntity): Observable<RpProcessResponse> {
    const headers = new HttpHeaders({ 'Content-Type': 'application/json' });
    return this.backendRequestManager.post<RpProcessResponse>(
      this.url('/v1/realperformancesimportprocess'),
      { session_id: sessionId, group_id: groupId, entity },
      { headers },
    );
  }

  cleanup(sessionId: string, groupId: number): Observable<RpCleanupResponse> {
    const headers = new HttpHeaders({ 'Content-Type': 'application/json' });
    return this.backendRequestManager.post<RpCleanupResponse>(
      this.url('/v1/realperformancesimportcleanup'),
      { session_id: sessionId, group_id: groupId },
      { headers, async: true },
    );
  }

  cancelSession(sessionId: string, groupId: number): Observable<RpCleanupResponse> {
    const headers = new HttpHeaders({ 'Content-Type': 'application/json' });
    return this.backendRequestManager.post<RpCleanupResponse>(
      this.url('/v1/realperformancesimportsessioncancel'),
      { session_id: sessionId, group_id: groupId },
      { headers, async: true },
    );
  }

  getActiveSessions(groupId: number): Observable<{ ok: boolean; sessions: RpImportSession[] }> {
    const params = new HttpParams().set('group_id', groupId.toString());
    return this.backendRequestManager.get<{ ok: boolean; sessions: RpImportSession[] }>(
      this.url('/v1/realperformancesimportsessionsget'), { params },
    );
  }

  getSites(groupId: number): Observable<{ ok: boolean; sites: string[] }> {
    const params = new HttpParams().set('group_id', groupId.toString());
    return this.backendRequestManager.get<{ ok: boolean; sites: string[] }>(
      this.url('/v1/realperformancesimportsitesget'), { params },
    );
  }

  getMeters(groupId: number, batIds?: number[]): Observable<{ ok: boolean; meters: RpMeter[] }> {
    let params = new HttpParams().set('group_id', groupId.toString());
    if (batIds?.length) params = params.set('bat_ids', batIds.join(','));
    return this.backendRequestManager.get<{ ok: boolean; meters: RpMeter[] }>(
      this.url('/v1/realperformancemetersget'), { params },
    );
  }

  getReadings(groupId: number, meterId: number, dtFrom?: string, dtTo?: string): Observable<{ ok: boolean; meter_id: number; readings: RpReading[] }> {
    let params = new HttpParams().set('group_id', groupId.toString()).set('meter_id', meterId.toString());
    if (dtFrom) params = params.set('dt_from', dtFrom);
    if (dtTo) params = params.set('dt_to', dtTo);
    return this.backendRequestManager.get<{ ok: boolean; meter_id: number; readings: RpReading[] }>(
      this.url('/v1/realperformancereadingsget'), { params },
    );
  }

  runQualityCheck(groupId: number, dtFrom: string, dtTo: string): Observable<{
    ok: boolean; years_analyzed: number[]; meters_analyzed: number; checks_stored: number;
  }> {
    return this.backendRequestManager.post(this.url('/v1/realperformancequalitycheck'), {
      group_id: groupId, dt_from: dtFrom, dt_to: dtTo,
    });
  }

  getQualityResults(groupId: number, year?: number, meterId?: number): Observable<{ ok: boolean; results: RpQualityResult[] }> {
    let params = new HttpParams().set('group_id', groupId.toString());
    if (year) params = params.set('year', year.toString());
    if (meterId) params = params.set('meter_id', meterId.toString());
    return this.backendRequestManager.get<{ ok: boolean; results: RpQualityResult[] }>(
      this.url('/v1/realperformancequalityresultsget'), { params },
    );
  }

  getAnalysisConfig(groupId: number): Observable<AnalysisConfigResponse> {
    const params = new HttpParams().set('group_id', groupId.toString());
    return this.backendRequestManager.get<AnalysisConfigResponse>(
      this.url('/v1/realperformanceanalysisconfigget'), { params },
    );
  }

  /**
   * Lance l'analyse. `refMonths` affine la période de référence au mois près —
   * `{ '2022': [10, 11, 12, 1] }` — et ne porte QUE les années prises en
   * partie : une année absente est prise en entier, comportement d'avant la
   * sélection mensuelle. Omis, rien ne change.
   */
  runAnalysis(
    groupId: number, refYears: number[], workYears: number[],
    refMonths?: Record<string, number[]>,
  ): Observable<AnalysisRunResponse> {
    const body: Record<string, unknown> = {
      group_id: groupId, ref_years: refYears, work_years: workYears,
    };
    if (refMonths && Object.keys(refMonths).length) body['ref_months'] = refMonths;
    return this.backendRequestManager.post<AnalysisRunResponse>(
      this.url('/v1/realperformanceanalysisrun'), body,
    );
  }

  getAnalysisResults(groupId: number, workYear?: number, batId?: number): Observable<AnalysisResultsResponse> {
    let params = new HttpParams().set('group_id', groupId.toString());
    if (workYear) params = params.set('work_year', workYear.toString());
    if (batId) params = params.set('bat_id', batId.toString());
    return this.backendRequestManager.get<AnalysisResultsResponse>(
      this.url('/v1/realperformanceanalysisresultsget'), { params },
    );
  }

  saveAnalysisModel(req: AnalysisModelSaveRequest): Observable<{ ok: boolean; model_id: number }> {
    return this.backendRequestManager.post<{ ok: boolean; model_id: number }>(
      this.url('/v1/realperformanceanalysismodelsave'), req,
    );
  }

  /** Supprime un modèle manuel : le compteur (meterId > 0) ou le global du fluide (meterId = 0). */
  deleteAnalysisModel(groupId: number, meterId: number, fluidType: string): Observable<{ ok: boolean; deleted: number }> {
    return this.backendRequestManager.post<{ ok: boolean; deleted: number }>(
      this.url('/v1/realperformanceanalysismodeldelete'),
      { group_id: groupId, meter_id: meterId, fluid_type: fluidType },
    );
  }

  /**
   * Modifie les DJU/DJF mensuels d'un bâtiment. Seuls les mois passés sont
   * touchés ; les relevés existants sont mis à l'échelle, aucun n'est créé.
   */
  setClimateMonthly(groupId: number, batId: number, year: number,
                    dju: Record<number, number>, djf: Record<number, number>): Observable<ClimateMonthlySetResponse> {
    return this.backendRequestManager.post<ClimateMonthlySetResponse>(
      this.url('/v1/realperformanceclimatemonthlyset'),
      { group_id: groupId, bat_id: batId, year, dju, djf },
    );
  }

  getWeather(groupId: number, batIds?: number[]): Observable<WeatherResponse> {
    let params = new HttpParams().set('group_id', groupId.toString());
    if (batIds?.length) params = params.set('bat_ids', batIds.join(','));
    return this.backendRequestManager.get<WeatherResponse>(this.url('/v1/realperformanceweatherget'), { params });
  }

  setWeatherConfig(groupId: number, batId: number, baseDju: number, baseDjf: number):
      Observable<{ ok: boolean; bat_id: number; base_dju: number; base_djf: number }> {
    return this.backendRequestManager.post<{ ok: boolean; bat_id: number; base_dju: number; base_djf: number }>(
      this.url('/v1/realperformanceweatherconfigset'),
      { group_id: groupId, bat_id: batId, base_dju: baseDju, base_djf: baseDjf },
    );
  }

  /** Un appel réseau par bâtiment côté serveur : la réponse peut prendre plusieurs secondes. */
  applyWeather(groupId: number, batIds?: number[]): Observable<WeatherApplyResponse> {
    return this.backendRequestManager.post<WeatherApplyResponse>(
      this.url('/v1/realperformanceweatherapply'),
      { group_id: groupId, bat_ids: batIds ?? [] },
    );
  }

  runDegreeHours(
    groupId: number, meterIds: number[], dtFrom: string, dtTo: string,
    tRef: number = 19.0, mode: 'heating' | 'cooling' = 'heating',
  ): Observable<DegreeHoursResponse> {
    return this.backendRequestManager.post<DegreeHoursResponse>(
      this.url('/v1/realperformancedegreehoursrun'),
      { group_id: groupId, meter_ids: meterIds, dt_from: dtFrom, dt_to: dtTo, t_ref: tRef, mode },
    );
  }
}

// ---------------------------------------------------------------------------
// Analysis interfaces
// ---------------------------------------------------------------------------

export interface YearQuality {
  meters_ok: number;
  meters_total: number;
  all_valid: boolean;
  issues: { meter_id: number; check_name: string; message: string }[];
}

export interface AnalysisBuilding {
  bat_id: number;
  id_site: string;
  id_batiment: string;
  id_section: string;
  fluids: string[];
}

export interface AnalysisConfigResponse {
  ok: boolean;
  year_quality: Record<string, YearQuality>;
  available_years: number[];
  fluids_present: string[];
  has_dju: boolean;
  has_djf: boolean;
  buildings: AnalysisBuilding[];
  building_count: number;
}

/** Un écart entre ce qui était demandé et ce que le calcul a pu faire. */
export interface AnalysisRunWarning {
  /** Compteur concerné ; `null` pour un avertissement portant sur l'ensemble. */
  meter_id: number | null;
  /**
   * `BIVARIE_DEGENERE` | `CONSIGNE_ILLISIBLE` | `CONSIGNES_GLOBALES_ILLISIBLES`
   * | `REFERENCE_TROP_COURTE` | `PROJECTION_EN_ECHEC`
   */
  motif: string;
  detail: string;
}

export interface AnalysisRunResponse {
  ok: boolean;
  ref_years: number[];
  /** Années de référence prises en partie seulement. Vide = années entières. */
  ref_months: Record<string, number[]>;
  work_years: number[];
  buildings_analyzed: number;
  models_created: number;
  models_reused: number;
  /** Modèles automatiques périmés effacés avec leurs résultats — un par jeu
   *  (type climatique, années de référence) qu'un essai antérieur avait laissé
   *  derrière lui, et dont les années continuaient de s'afficher. */
  models_purged: number;
  /** Années de travail présentes en base à la fin du passage, tous compteurs
   *  confondus. Ce sont celles demandées, sauf pour un compteur que le passage
   *  n'a pas retraversé, qui garde les siennes. `null` si la relecture a échoué. */
  annees_en_base: number[] | null;
  results_stored: number;
  /**
   * Ce que le calcul a dû faire autrement que demandé. Ces lignes sont la
   * SEULE trace d'un compteur qui n'a pas suivi sa consigne manuelle, ou qui
   * n'a pas été recalculé du tout : les ignorer rend ces cas indiscernables
   * d'un calcul nominal.
   */
  avertissements: AnalysisRunWarning[];
}

export interface AnalysisModel {
  id: number;
  meter_id: number;
  meter_ref: string;
  fluid_type: string;
  bat_id: number;
  climate_type: ClimateType;
  climate_meter_ids: number[];
  ref_years: number[];
  /**
   * Mois retenus dans les années de référence PARTIELLES : `{ '2022': [1, 2] }`.
   * Une année absente a été prise en entier ; `{}` veut dire « années entières ».
   */
  ref_months: Record<string, number[]>;
  /**
   * Mois de chauffe du compteur. Vide = toute l'année. Hors de ces mois, les
   * relevés n'ajustent pas la régression et le théorique vaut zéro.
   */
  heating_months: number[];
  /** Coefficient de la 1re variable : DJU pour 'dju' et 'dju_djf', DJF pour 'djf'. */
  slope: number | null;
  /** Coefficient de la 2de variable, renseigné pour 'dju_djf' seulement. */
  slope_djf: number | null;
  intercept: number | null;
  r2: number | null;
  /**
   * Qualité d'ajustement sur les mois de référence, en POURCENTAGE, au sens
   * de l'ASHRAE Guideline 14 à laquelle renvoie l'IPMVP. `null` quand ils
   * n'ont pas de sens — moins de points que de paramètres ajustés — ou que le
   * modèle date d'avant leur introduction.
   */
  cv_rmse: number | null;
  nmbe: number | null;
  monthly_baseline: number[] | null;
  is_manual: boolean;
  is_global: boolean;
  created_at: string;
}

/**
 * Le modèle d'une consommation mensuelle : les degrés jours unifiés
 * (chauffage), les degrés jours de froid (refroidissement), les deux — cas
 * d'un compteur d'électricité qui porte chauffage d'appoint ET climatisation.
 *
 * Sans variable climatique, deux modèles, et le choix compte :
 *
 * - `constante` — la moyenne de tous les mois de référence, UN paramètre.
 *   C'est le modèle natif, celui qu'on obtient quand aucune corrélation ne se
 *   mesure. Son R² vaut zéro, une constante n'expliquant aucune variance, et
 *   c'est l'information : ce poste n'est pas expliqué.
 * - `profil_mensuel` — une moyenne par mois civil, DOUZE paramètres. Il capte
 *   une saisonnalité non thermique réelle (durée d'éclairement, occupation,
 *   longueur du mois), mais ajusté sur une seule année de référence il recopie
 *   cette année : résidus nuls, R² de 1 sans rien avoir expliqué. D'où un
 *   choix explicite plutôt qu'un comportement par défaut.
 *
 * `none` est l'ancien nom de `profil_mensuel`. Le serveur ne l'écrit plus mais
 * l'accepte en lecture : les modèles déjà en base le portent.
 */
export type ClimateType = 'constante' | 'profil_mensuel' | 'dju' | 'djf' | 'dju_djf' | 'none';

/**
 * Un modèle manuel porte le choix des variables et la saison de chauffe. Les
 * coefficients, eux, sont mesurés par le serveur sur les années de référence
 * au prochain lancement de l'analyse ; en envoyer fait répondre 400
 * COEFFICIENTS_NON_ACCEPTES.
 */
export interface AnalysisModelSaveRequest {
  group_id: number;
  meter_id: number;  // 0 = global (tous les compteurs du même fluide)
  fluid_type: string;
  climate_type: ClimateType;
  /** Mois de chauffe, 1 à 12. Liste vide ou douze mois : aucune restriction. */
  heating_months?: number[];
}

export interface AnalysisResult {
  id: number;
  model_id: number;
  meter_id: number;
  work_year: number;
  work_month: number;
  bat_id: number;
  actual_kwh: number | null;
  theoretical_kwh: number | null;
  gain_kwh: number | null;
  /** Date du calcul qui a écrit cette ligne, en texte comparable.
   *
   * Elle désigne l'APPLICATION, pas le modèle : deux passages sur le même
   * modèle n'ont pas la même. C'est par elle que la vue ne retient que les
   * lignes du dernier calcul de chaque compteur. Vide pour une ligne écrite
   * avant que l'endpoint ne rende ce champ. */
  computed_at: string;
}

/** Consommation mesurée d'un compteur sur un mois de ses années de référence. */
export interface AnalysisReferencePoint {
  model_id: number;
  meter_id: number;
  bat_id: number;
  fluid_type: string;
  year: number;
  month: number;
  actual_kwh: number;
}

/** DJU et DJF mensuels d'un bâtiment, lus sur les relevés tels qu'ils sont maintenant. */
export interface AnalysisClimatePoint {
  bat_id: number;
  year: number;
  month: number;
  dju: number | null;
  djf: number | null;
}

export interface AnalysisResultsResponse {
  ok: boolean;
  models: AnalysisModel[];
  results: AnalysisResult[];
  reference: AnalysisReferencePoint[];
  climate: AnalysisClimatePoint[];
  /** bat_id → compteurs DJU/DJF retenus (même règle que l'analyse). */
  climate_meters: Record<string, { dju: number[]; djf: number[] }>;
  series_error?: string;
}

export interface ClimateMonthlySetResponse {
  ok: boolean;
  bat_id: number;
  year: number;
  updated: { type: 'dju' | 'djf'; month: number; readings_updated: number; previous_total: number;
             new_total: number; meter_ids: number[]; shared: boolean }[];
  refused: { type: 'dju' | 'djf'; month: number; reason: string }[];
}

// ---------------------------------------------------------------------------
// Météo — DJU/DJF calculés depuis la position des bâtiments
// ---------------------------------------------------------------------------

export interface WeatherMeterStatus {
  meter_id: number;
  readings: number;
  dt_min: string | null;
  dt_max: string | null;
}

export interface WeatherBuilding {
  bat_id: number;
  id_site: string;
  id_batiment: string;
  id_section: string;
  latitude: number | null;
  longitude: number | null;
  latitude_brute: unknown;
  longitude_brute: unknown;
  base_dju: number;
  base_djf: number;
  config_saved: boolean;
  coverage: { dt_min: string; dt_max: string; readings: number; meters: number } | null;
  meteo: { dju: WeatherMeterStatus | null; djf: WeatherMeterStatus | null };
  last_applied_at: string | null;
  last_message: string | null;
}

export interface WeatherResponse {
  ok: boolean;
  has_position_columns: boolean;
  position_columns: { latitude: string | null; longitude: string | null };
  defaults: { base_dju: number; base_djf: number };
  archive: { first_date: string; delay_days: number; latest_date: string };
  buildings: WeatherBuilding[];
}

export interface WeatherReport {
  bat_id: number;
  id_site: string;
  id_batiment: string;
  id_section: string;
  status: 'applied' | 'skipped' | 'error';
  message: string;
  period?: { start: string; end: string };
  days?: number;
  dju_total?: number;
  djf_total?: number;
}

export interface WeatherApplyResponse extends WeatherResponse {
  applied: WeatherReport[];
  skipped: WeatherReport[];
  errors: WeatherReport[];
}

export interface DegreeHoursPerMeter {
  meter_id: number;
  id_site: string;
  id_batiment: string;
  id_section: string;
  reading_count: number;
  total_dh: number;
  monthly: Record<string, number>;
}

export interface DegreeHoursExcluded {
  meter_id: number;
  reasons: string[];
}

export interface DegreeHoursResponse {
  ok: boolean;
  mode: 'heating' | 'cooling';
  t_ref: number;
  dt_from: string;
  dt_to: string;
  total_dh: number;
  monthly: Record<string, number>;
  per_meter: DegreeHoursPerMeter[];
  excluded_meters: DegreeHoursExcluded[];
}

export interface RpQualityResult {
  id: number;
  meter_id: number;
  year: number;
  check_name: string;
  is_valid: boolean;
  value: number | null;
  message: string;
  computed_at: string;
  meter_type: string;
  meter_ref: string;
  level: string;
  id_site: string;
  id_batiment: string;
  id_section: string;
}
