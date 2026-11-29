import { Injectable } from '@angular/core';
import { HttpParams } from '@angular/common/http';
import { Observable } from 'rxjs';
import { BackendRequestManager } from '../shared/backend-request-manager';
import { ApplicationConfigService } from '@cadriciel/core';
// Import de types seulement : rien de three.js n'entre par ici dans le bundle initial.
import type { EnvironmentMesh } from '../components/thermal/building.types';

/** État d'une tâche longue du module, tel que le rend `thermal_balance/jobs.py::describe`. */
export interface ThermalJob {
  id: number;
  study_id: number;
  kind: string;
  status: 'PENDING' | 'RUNNING' | 'DONE' | 'ERROR';
  progress: number;
  message: string;
  created_by: string;
  created_at: string;
  updated_at: string;
}

/** Point moyen d'un bâtiment, tel que le rend `cleanup.summarize_coordinates`. */
export interface TbCoordinates {
  latitude: number | null;
  longitude: number | null;
  /** Lignes géolocalisées, retenues dans la moyenne. */
  rows_used: number;
  /** Lignes sans coordonnées exploitables, écartées de la moyenne. */
  rows_excluded: number;
  /** Distance maximale (m) d'une ligne retenue au point moyen. */
  dispersion_m: number | null;
}

export interface TbWarning {
  code: 'no_coordinates' | 'rows_without_coordinates' | 'dispersion';
  message: string;
}

/** Étude existante, vue depuis la liste — rien n'est écrit pour la produire. */
export interface TbStudyRef {
  id: number;
  needs_review: boolean;
  /** Faux : les lignes ont changé depuis la dernière ouverture, l'étude sera resynchronisée à la suivante. */
  links_match: boolean;
}

export interface TbSiteBuilding {
  id_batiment: string;
  rows: number;
  coordinates: TbCoordinates;
  warnings: TbWarning[];
  study: TbStudyRef | null;
}

export interface TbSite {
  id_site: string;
  buildings: TbSiteBuilding[];
}

/** Réponse de `GET v1/thermalbalancesitesget`. */
export interface TbSitesResponse {
  ok: boolean;
  group_id: number;
  /** L'utilisateur peut-il ouvrir, donc créer, une étude (rôle CONTRIBUTEUR) ? */
  can_write: boolean;
  sites: TbSite[];
  /** Lignes sans Id Site ou sans Id Batiment, qu'aucune étude ne couvre. */
  rows_without_key: number;
}

export interface TbStudy {
  id: number;
  group_id: number;
  id_site: string;
  id_batiment: string;
  latitude: number | null;
  longitude: number | null;
  needs_review: boolean;
  review_reason: string;
  bat_ids: number[];
  created_by: string;
  created_at: string | null;
  updated_at: string | null;
  steps: {
    environment: boolean;
    /** Un bâtiment est validé (une régénération le vide en gardant ses paramètres). */
    building: boolean;
    /** Vitrages, parois et ventilation appliqués à son enveloppe (lot 3). */
    building_configured: boolean;
    /** Une série météo est enregistrée (lot 4). */
    weather: boolean;
    /** Consignes de chaud et de froid saisies — indépendantes de la série. */
    setpoints: boolean;
    result: boolean;
    result_stale: boolean;
  };
}

/** Une ligne (une section) du bâtiment. Les coordonnées sont rendues telles que lues en base. */
export interface TbBuildingLine {
  bat_id: number;
  id_section: string | null;
  latitude: number | string | null;
  longitude: number | string | null;
  geolocated: boolean;
}

export interface TbOpenedBuilding {
  id_site: string;
  id_batiment: string;
  lines: TbBuildingLine[];
  rows: number;
  coordinates: TbCoordinates;
  warnings: TbWarning[];
}

/** Compte rendu de la resynchronisation faite à l'ouverture (to_do § 4.4). */
export interface TbSync {
  created: boolean;
  rows_added: number[];
  /** Lignes détachées parce qu'elles ont disparu du groupe. */
  rows_removed_missing: number[];
  /** Lignes détachées parce que leur Id Site ou leur Id Batiment a changé. */
  rows_removed_rekeyed: number[];
  moved_m: number | null;
  marked_for_review: boolean;
  changed: boolean;
}

/** Réponse de `POST v1/thermalbalancestudyopen`. */
export interface TbOpenResponse {
  ok: boolean;
  study: TbStudy;
  building: TbOpenedBuilding;
  sync: TbSync;
}

/** Enveloppe de base du bâtiment étudié, telle que la contrôle `scene_objects.envelope_report`. */
export interface TbEnvelopeSummary {
  closed: boolean;
  volume_m3: number | null;
  n_triangles: number;
  n_vertices: number;
  /** `mur` est la partie opaque ; `vitrage` (lot 3) les baies insérées — absent
   *  des enveloppes de base enregistrées avant le lot 3. */
  areas_m2: { mur: number; mur_mitoyen: number; vitrage?: number; toiture: number; sol: number;
    /** Lot 12 — appendices (hors volume chauffé, D24) ; absent des enveloppes antérieures. */
    appendice?: number };
  /** Lot 12 — triangles d'appendice, hors du contrôle de fermeture et du volume. */
  n_appendage_triangles?: number;
  walls: number;
}

/** Bâtiment étudié retenu (lot 2a) — `services.describe_building`. */
export interface TbStudiedBuilding {
  object_ids: number[];
  summary: TbEnvelopeSummary | null;
  info: Record<string, unknown> | null;
  /** Vitrages, parois et ventilation appliqués (lot 3). */
  configured: boolean;
  sun_visibility_stale: boolean;
  updated_at: string | null;
}

/** Lot 17 (D32) — famille de protection solaire : son gabarit de saisie. Il n'y
 *  a plus de catalogue : une protection se saisit sur la façade. */
export type TbProtectionFamily = 'casquette' | 'joue' | 'lames';

/** Un champ saisissable d'une famille, tel que `protections.fields()` le rend. */
export interface TbProtectionField {
  name: string;
  label: string;
  unit: string;
  kind: 'number' | 'choice';
  /** `kind: 'number'` — bornes de `protections.SPECS`. */
  min?: number;
  max?: number;
  strict_low?: boolean;
  /** `kind: 'choice'` — `cote`, `orientation`. */
  choices?: { value: string; label: string }[];
}

/** Paramètres saisis d'une protection : la géométrie (noms de D27, en mètres,
 *  angles en degrés), plus sa paroi et sa transmittance. */
export interface TbProtectionParams {
  [param: string]: number | string | null | undefined;
  paroi_model_id?: number | null;
  /** Transmittance d'une protection ajourée ; absente ou null : opaque. */
  k?: number | null;
}

export interface TbProtectionTemplate {
  family: TbProtectionFamily;
  label: string;
  fields: TbProtectionField[];
  defaults: Record<string, number | string>;
  /** Nom de la paroi proposée par défaut, à résoudre contre le catalogue des parois. */
  wall_default_name: string;
}

/** Modèle du catalogue `tb_wall_model` — `GET v1/thermalbalancewallmodelsget`. */
export interface TbWallModel {
  id: number;
  name: string;
  description: string;
  is_glazing: boolean;
  /** Nombre de couches. */
  layers: number;
  frame_u: number | null;
  frame_fraction: number | null;
}

export interface TbVentilationParams {
  /** `rate` : taux en vol/h, multiplié par le volume ; `flow` : débit en m³/h. */
  mode: 'rate' | 'flow';
  rate_vol_h: number | null;
  flow_m3h: number | null;
  /** Rendement de récupération de chaleur (0 à 0,95). */
  heat_recovery: number;
}

/** Lot 8 (D10/D11) — surcharge d'un groupe de façade : un champ absent garde la
 * valeur globale. Champs admis selon la famille (`building_config.OVERRIDABLE`) :
 * mur (wall_model_id, glazing_pct, protected_pct, glazing_model_id, layout), toiture
 * (roof_model_id, alpha_ext), sol (floor_model_id). */
export interface TbGroupOverride {
  wall_model_id?: number | null;
  glazing_pct?: number | null;
  /** Lot 14 — fenêtres posées à la main ; exclusif de `glazing_pct` (refus serveur). */
  layout?: TbLayout | null;
  /** Lot 17 (D32) — protections SAISIES, posées sur chaque fenêtre de la façade ;
   *  une famille présente est une case cochée. Exclusif de `protected_pct` (D28). */
  protections?: Partial<Record<TbProtectionFamily, TbProtectionParams>> | null;
  protected_pct?: number | null;
  glazing_model_id?: number | null;
  roof_model_id?: number | null;
  alpha_ext?: number | null;
  floor_model_id?: number | null;
}

/** Lot 14 (D29) — une rangée de fenêtres, dans le repère de la façade : `s` depuis
 * le bord gauche vu de l'extérieur, `t` (allège) depuis le pied du mur, en mètres.
 * `reparti` : `count` fenêtres de `width_m`, réparties régulièrement et centrées ;
 * `explicite` : une fenêtre par bord gauche `s0_m`, largeur commune ou une par fenêtre. */
export interface TbLayoutRow {
  placement: 'reparti' | 'explicite';
  sill_m: number;
  height_m: number;
  width_m: number | number[];
  count?: number;
  s0_m?: number[];
}

export interface TbLayout {
  rows: TbLayoutRow[];
}

/** Lot 14 — élévation d'une façade : anneaux (s, t) du contour et du cœur du mur, baies posées. */
export interface TbFacadeElevation {
  outline: number[][][];
  core: number[][][];
  windows: { label: string; s0: number; t0: number; s1: number; t1: number }[];
}

/** Lot 12 (D31) — une partie classée d'office en appendice, ou rendue au volume chauffé. */
export interface TbThinPart {
  kind: 'mince' | 'basse';
  /** Point de la partie (repère de l'étude) : c'est par lui qu'on la rend ou la reclasse. */
  point: [number, number];
  area_m2: number;
  height_m?: number;
  /** Seuil franchi : `e_min` (élément mince) ou `h_min` (partie basse). */
  threshold?: 'e_min' | 'h_min';
  width_m?: number;
  length_m?: number;
  /** Numéro du groupe `appendice_<index>` (parties classées seulement). */
  index?: number;
  /** Lot 12c — 1 : trouvée sur l'emprise ; 2 : mesurée par rayons et coupée au plan du nu. */
  level?: 1 | 2;
  /** Lot 12c — hauteur du centre d'une partie du niveau 2 (une dalle, un auvent). */
  z_m?: number;
  /** Parties rendues : `utilisateur` (rendue par vous), `liaison` (elle aurait coupé le volume en deux) ;
   *  parties refusées (niveau 2) : la raison, en clair. */
  reason?: string;
}

/** Lot 12 (D31) — classement des parties minces et basses du bâtiment étudié (`info.thin_parts`). */
export interface TbThinPartsReport {
  e_min_m: number;
  h_min_m: number;
  parts: TbThinPart[];
  given_back: TbThinPart[];
  /** Lot 12c — parties minces que la coupe au plan du nu n'a pas pu séparer : restées chauffées. */
  refused?: TbThinPart[];
  warnings: string[];
  /** Niveau 2 : ce que le contrôle par rayons trouve encore mince — signalé, non séparé. */
  control?: {
    groups: { group: string; triangles: number; area_m2: number; min_m: number }[];
    triangles: number;
    area_m2: number;
    error?: string;
  };
}

/** Lot 8 (D12) — compte rendu du raffinement de maille. */
export interface TbRefineReport {
  /** Null si seule la maille des vitrages est posée (lot 13). */
  max_edge_m: number | null;
  /** Lot 13 — maille des vitrages et appendices, et leur nombre de triangles. */
  max_edge_glazing_m?: number | null;
  fine_triangles?: number;
  triangles_before: number;
  triangles_after: number;
}

/** Ce que l'utilisateur saisit à l'étape Bâtiment — `building_config.validate_params`. */
export interface TbBuildingParams {
  glazing_pct: number;
  protected_pct: number;
  glazing_model_id: number | null;
  wall_model_id: number | null;
  roof_model_id: number | null;
  floor_model_id: number | null;
  ventilation: TbVentilationParams;
  /** Capacité thermique volumique, J/(m³·K). */
  c_vol_j_m3k: number;
  /** Apports internes (D7), W/m² de surface de référence. */
  internal_gains_w_m2: number;
  /** Surface de référence des apports ; null = estimée. */
  reference_area_m2: number | null;
  /** Lot 8 — surcharges par groupe de façade ({groupe: {champ: valeur}}). */
  overrides: Record<string, TbGroupOverride>;
  /** Lot 8 — longueur maximale des côtés des triangles (m) ; null = pas de raffinement. */
  max_edge_m: number | null;
  /** Lot 13 (D26) — maille propre aux vitrages et aux appendices (m) ; null = la maille générale. */
  max_edge_glazing_m?: number | null;
  /** Lot 11 — type de sol (catalogue fermé, D19). */
  soil_type: string;
  /** Lot 11 — couplage du plancher (D20/D21). */
  ground_coupling: 'terre_plein' | 'vide_sanitaire';
  crawl_height_m: number | null;
  crawl_vent_vol_h: number | null;
  crawl_wall_model_id: number | null;
  /** Lot 11 — profondeur enterrée globale, en mètres (D22, arbitré). */
  buried_depth_m: number;
}

export type TbFacadeStatus = 'ok' | 'non_traitable' | 'sans_vitrage' | 'trop_petite' | 'disposition';

/** Une façade exposée et ses baies réellement insérées. */
/** Trame posée sur une façade au-delà du seuil (`bounds.glazing_pct_trame`) :
 * le motif répété qui porte exactement le taux demandé. `ratio_max_pct` est le
 * plafond que la géométrie du mur peut porter, et `saturated` dit que le taux
 * saisi le dépassait — la trame est alors posée à ce maximum. */
export interface TbFacadeTrame {
  rows: number;
  cols: number;
  windows: number;
  window_w_m: number;
  window_h_m: number;
  /** Trumeau (entre deux baies d'une rangée) et bandeau (entre deux rangées). */
  band_w_m: number;
  band_h_m: number;
  /** Cadre opaque laissé au bord du mur. */
  edge_m: number;
  ratio_max_pct: number;
  saturated: boolean;
}

export interface TbFacadeReport {
  group: string;
  azimuth_deg: number;
  orientation: string;
  width_m: number;
  height_m: number;
  area_m2: number;
  requested: number;
  inserted: number;
  glazed_m2: number;
  glazed_ratio: number;
  /** Lot 8 — pourcentage effectivement demandé sur CETTE façade (surcharge comprise) ;
   * null avec une disposition explicite (lot 14) : le pourcentage est alors un résultat. */
  requested_pct?: number | null;
  /** Lot 8 — champs surchargés sur cette façade (vide : tout au global). */
  overridden?: string[];
  /** Part de vitrage protégé effective sur cette façade (surcharge comprise). */
  protected_pct?: number;
  /** Facteur appliqué au rayonnement direct des vitrages de cette façade (1 − protégé). */
  direct_factor?: number;
  /** Lot 11 — cote d'enterrement sur cette façade (0 : rien d'enterré). */
  buried_m?: number;
  status: TbFacadeStatus;
  /** Trame de façade rideau, ou null/absent quand les baies sont les fenêtres types. */
  trame?: TbFacadeTrame | null;
  /** Lot 14 — élévation dessinée à la page Bâtiment (absente des configurations antérieures). */
  elevation?: TbFacadeElevation;
  /** Lot 16 — protections posées sur chaque fenêtre de la façade, triangles d'appendice, recouvrements.
   *  Lot 17 : décrites par leur famille et leurs paramètres saisis, plus de nom de catalogue. */
  protections?: { family: TbProtectionFamily; label: string; summary: string }[];
  protection_triangles?: number;
  protection_overlaps?: number;
  /** Lot 17 — profondeur saillante de la protection la plus avancée, en mètres. */
  protection_reach_m?: number;
  /** Lot 17 (D33) — maille des vitrages en vigueur, maille conseillée pour que l'ombre
   *  des protections soit juste, et si la première est trop grossière. Remarque, pas refus. */
  protection_mesh?: { edge_m: number | null; advised_m: number; coarse: boolean };
  /** Lot 16 — part du direct reçue par les vitrages à midi solaire, 21 juin et 21 décembre
   *  (null : pas de soleil sur la façade, ou latitude inconnue). */
  direct_noon?: { june: number | null; december: number | null } | null;
}

export interface TbOpeningsReport {
  requested_pct: number;
  /** Surface des baies insérées (cadre compris) / surface des façades exposées. */
  obtained_pct: number;
  glazed_m2: number;
  exposed_wall_m2: number;
  windows: number;
  /** Façades dont le taux demandé dépassait ce que leur géométrie peut porter :
   * la trame y est posée à son maximum, jamais refusée. */
  trame_saturated?: string[];
  facades: TbFacadeReport[];
  mitoyen_walls: string[];
  small_walls: string[];
  unassigned_groups: string[];
  /** Facteur du global seul ; une façade surchargée porte le sien (`facades[].direct_factor`). */
  direct_factor: number;
  /** Vrai si au moins une façade vitrée reçoit un autre facteur que le global. */
  direct_factor_varies?: boolean;
  /** Lot 8 — surcharges dont le groupe n'existe pas (ou plus) dans l'enveloppe de base. */
  orphan_overrides?: string[];
  /** Lot 8 — raffinement de maille appliqué, ou null. */
  refine?: TbRefineReport | null;
}

/** Entrées « intérieur » du solveur, dérivées de la saisie et de l'enveloppe. */
export interface TbInterior {
  volume_m3: number;
  debit_vent_m3h: number;
  eta_recup_vent: number;
  /** J/K. */
  c_air_int: number;
  reference_area_m2: number | null;
  reference_area_estimated: boolean;
  storeys_estimated: number | null;
  apports_internes_w: number;
}

export interface TbBuildingTriangle {
  v: [number, number, number];
  group: string | null;
  paroi_model_id: number | null;
}

/** Parois proposées d'après la BD TOPO (chemin LiDAR seulement). */
export interface TbModelSuggestion {
  wall_model_id: number | null;
  roof_model_id: number | null;
  floor_model_id: number | null;
  basis: string;
}

/** `services.describe_building_config`. Les champs facultatifs n'existent que si `validated`. */
export interface TbBuildingConfig {
  validated: boolean;
  params: TbBuildingParams | null;
  defaults: TbBuildingParams;
  object_ids?: number[];
  info?: Record<string, unknown> | null;
  base_summary?: TbEnvelopeSummary | null;
  configured?: boolean;
  /** Des paramètres existent, mais n'ont pas pu être réappliqués à la nouvelle enveloppe. */
  pending?: boolean;
  /** Lot 14 — motif du refus de réapplication (une disposition de fenêtres nomme chaque fenêtre). */
  pending_reason?: string | null;
  summary?: TbEnvelopeSummary | null;
  openings?: TbOpeningsReport | null;
  interior?: TbInterior | null;
  envelope_is_base?: boolean;
  /** Lot 13 — vue allégée (maillage d'avant raffinement) au-delà de 50 000 triangles, ou null. */
  envelope_lightened?: { shown: number; total: number } | null;
  envelope?: { vertices: number[][]; triangles: TbBuildingTriangle[] };
  suggestion?: TbModelSuggestion | null;
  /** Lot 8 — absorptance de toiture mesurée sur l'orthophoto (chemin LiDAR), à
   * proposer en surcharge `alpha_ext` ; null si rien n'a été mesuré. */
  measured_roof_alpha?: number | null;
  sun_visibility_stale?: boolean;
  updated_at?: string | null;
}

export interface TbBuildingBounds {
  glazing_pct_max: number;
  /** Taux au-delà duquel les baies sont posées en trame (façade rideau) et
   * non plus par fenêtres types. */
  glazing_pct_trame?: number;
  vent_rate_max_vol_h: number;
  vent_flow_max_m3h: number;
  heat_recovery_max: number;
  c_vol_min: number;
  c_vol_max: number;
  gains_max_w_m2: number;
  window_w_m: number;
  window_h_m: number;
  storey_m: number;
  /** Lot 8. */
  alpha_ext_min?: number;
  alpha_ext_max?: number;
  max_edge_min_m?: number;
  max_edge_max_m?: number;
  /** Lot 13 — borne basse de la maille des vitrages. */
  max_edge_glazing_min_m?: number;
  max_triangles?: number;
  /** Lot 11 — le sol. */
  soil_types?: { id: string; label: string; lam: number }[];
  ground_couplings?: string[];
  crawl_height_min_m?: number;
  crawl_height_max_m?: number;
  crawl_vent_max_vol_h?: number;
  buried_max_m?: number;
  /** Lot 14 — disposition explicite des fenêtres. */
  layout_max_rows?: number;
  layout_max_windows?: number;
  window_dim_min_m?: number;
  window_w_max_m?: number;
  window_h_max_m?: number;
  edge_margin_m?: number;
  window_gap_m?: number;
}

/** Réponse de `GET v1/thermalbalancebuildingget` et de `POST v1/thermalbalancebuildingconfigure`. */
export interface TbBuildingResponse {
  ok: boolean;
  study_id: number;
  building: TbBuildingConfig;
  bounds: TbBuildingBounds;
  /** Configuration seulement : faux si rien n'a changé (rien n'a été écrit). */
  changed?: boolean;
}

/** Réponse de `GET v1/thermalbalanceenvironmentget`. */
export interface TbEnvironmentResponse {
  ok: boolean;
  study_id: number;
  /** null tant qu'aucune génération n'a abouti. `environment.id` est l'id de l'étude. */
  environment: EnvironmentMesh | null;
  building: TbStudiedBuilding | null;
  /** Dernière tâche de génération de l'étude, pour reprendre le suivi après une navigation. */
  job: ThermalJob | null;
  radius_bounds: [number, number];
}

/** Réponse des écritures qui modifient la scène (objets, sélection du bâtiment). */
export interface TbSceneUpdate {
  ok: boolean;
  environment: EnvironmentMesh;
  building: TbStudiedBuilding | null;
}

export type TbWeatherSource = 'pvgis-tmy' | 'open-meteo-archive';

/** Températures journalières d'une série (la courbe n'a pas besoin des 8 760 heures). */
export interface TbWeatherDaily {
  dates: string[];
  t_min: number[];
  t_mean: number[];
  t_max: number[];
}

export interface TbWeatherSummary {
  t_min_c: number;
  t_max_c: number;
  t_mean_c: number;
  /** Rayonnement global horizontal cumulé sur la série. */
  ghi_kwh_m2: number;
  first_date: string;
  last_date: string;
  days: number;
}

/** Ce qui a produit la série — `weather.run_fetch`. */
export interface TbWeatherInfo {
  source: TbWeatherSource;
  source_label: string;
  requested: { start_date: string; end_date: string } | null;
  /** Point de calcul : centre du repère de l'étude au lancement. */
  point: { latitude: number; longitude: number };
  north_offset_deg: number;
  utc_offset_s: number;
  /** Instant que représente le rayonnement, en minutes après l'horodatage. */
  sun_offset_min: number;
  radiation_db?: string;
  radiation_db_presumed?: boolean;
  /** Année nominale d'une année type (ses mois viennent d'années différentes). */
  nominal_year: number | null;
  months_selected?: { month: number; year: number }[];
  warnings: string[];
  summary: TbWeatherSummary;
  daily: TbWeatherDaily;
  fetched_at: string;
}

/** `weather.describe_weather` — jamais la série elle-même. */
export interface TbWeather {
  has_series: boolean;
  source?: TbWeatherSource | null;
  source_label?: string | null;
  series_start?: string | null;
  hours_count?: number;
  missing_hours_count?: number;
  info?: TbWeatherInfo | null;
  /** La série vaut-elle encore pour le repère actuel de l'étude ? */
  frame?: { matches: boolean; distance_m: number | null; reasons: string[] } | null;
  heating_setpoint_c: number | null;
  cooling_setpoint_c: number | null;
  setpoints_set: boolean;
  updated_at?: string | null;
}

export interface TbWeatherBounds {
  heating_min_c: number;
  heating_max_c: number;
  cooling_min_c: number;
  cooling_max_c: number;
  archive_first_date: string;
  archive_delay_days: number;
  archive_max_days: number;
  default_setpoints: { heating_setpoint_c: number; cooling_setpoint_c: number };
  sources: { id: TbWeatherSource; label: string }[];
}

/** Réponse de `GET v1/thermalbalanceweatherget`. */
export interface TbWeatherResponse {
  ok: boolean;
  study_id: number;
  /** Un environnement a été généré : son repère donne le point de calcul. */
  has_environment: boolean;
  weather: TbWeather;
  /** Dernière tâche de récupération, pour reprendre le suivi après une navigation. */
  job: ThermalJob | null;
  bounds: TbWeatherBounds;
}

export interface TbWeatherFetchRequest {
  study_id: number;
  source: TbWeatherSource;
  start_date?: string;
  end_date?: string;
}

/** Ce qui manque pour lancer un calcul — `calculation.missing_prerequisites`.
 *  `step` est la page où agir. */
export interface TbRunPrerequisite {
  code: 'environment' | 'building' | 'building_configured' | 'unassigned' | 'weather' | 'weather_frame' | 'setpoints';
  step: 'environment' | 'building' | 'weather';
  message: string;
}

/** Échelle de la légende d'un flux — `calculation.flux_scale`. */
export interface TbFluxScale {
  low: number;
  /** Borne haute : quantile pondéré par l'aire, arrondi ; null si tout est nul. */
  high: number | null;
  /** Minimum et maximum réels (mitoyens exclus). */
  min: number | null;
  max: number | null;
  quantile: number;
  quantile_value: number | null;
  classes: number;
  /** Bornes des classes, de `low` à `high` (classes + 1 valeurs). */
  steps: number[];
  /** Triangles au-delà de `high`, et leur aire. */
  above: number;
  above_area_m2: number;
  counted: number;
}

export interface TbFluxSeason {
  /** kWh/m², un par triangle, dans l'ordre de `mesh.triangles`. */
  values: number[];
  hours: number;
  scale: TbFluxScale;
}

export interface TbResultFlux {
  unit: string;
  winter: TbFluxSeason;
  summer: TbFluxSeason;
  /** Triangles mitoyens (adiabatiques, D6) : zéro par construction, pas un flux nul. */
  adiabatic: number[];
  /** Lot 12 — appendices (D24) : aucun lien avec l'air, zéro par construction ; absent avant le lot. */
  appendage?: number[];
  /** Lot 13 — flux moyennés par groupe sur un maillage allégé (calcul au-delà de 50 000 triangles), ou null. */
  aggregated?: { by: string; triangles: number; shown: number } | null;
  area_m2: number[];
  /** Maillage qui a produit les flux, dans leur ordre. */
  mesh: { vertices: number[][]; triangles: [number, number, number][]; groups: (string | null)[] } | null;
}

export interface TbDegreeHours {
  threshold_c: number;
  total_ch: number;
  monthly: Record<string, number>;
  by_season: Record<string, number>;
}

export interface TbResultIndicators {
  heating_kwh: number;
  cooling_kwh: number;
  heating_kwh_m2: number | null;
  cooling_kwh_m2: number | null;
  reference_area_m2: number | null;
  reference_area_estimated: boolean | null;
  degree_hours: Record<string, TbDegreeHours>;
  heating_kwh_b: number;
  t_air_max_a_c: number;
  t_air_max_b_c: number;
  /** Lot 16 — solaire transmis par façade (passe A), en kWh ; absent avant le lot. */
  solar_transmitted_by_facade_kwh?: Record<string, number>;
}

/** Bilan de la passe A par poste — `calculation.balance_table`. */
export interface TbBalance {
  rows: { key: string; label: string; kwh: number }[];
  storage_kwh: number | null;
  closure_error_kwh: number | null;
  closure_relative: number | null;
  tolerance: number;
  closed: boolean;
}

/** Lot 11 — la grille du graphique de sol : moyennes journalières par profondeur. */
export interface TbGroundDaily {
  depths_m: number[];
  days: number;
  t_c: number[][];
}

/** Lot 11 — le sol du calcul : colonne, couplage, enterrement. */
export interface TbGroundReport {
  soil: string;
  soil_label: string;
  lam_w_mk: number;
  t_mean_c: number;
  delta_m: number;
  loops: number;
  converged: boolean;
  coupling: 'terre_plein' | 'vide_sanitaire';
  /** Terre-plein : B′, d_t, U₀, résistance de terre, z_eff… (null en vide sanitaire). */
  slab: Record<string, number> | null;
  /** Vide sanitaire : conductances, h_eq, z_eff… (null en terre-plein). */
  crawl: Record<string, number> | null;
  buried_depth_m: number;
  buried_triangles: number;
  buried_area_m2: number;
  floor_model_id: number | null;
  daily: TbGroundDaily;
}

/** Paramètres qui ont produit le résultat (`simulation.run_study` et la tâche). */
export interface TbResultParams {
  dx_max_m: number;
  h_e_w_m2k: number;
  /** Lot 11 : remplace l'ancien forfait t_ground_c / r_ground_m2k_w. */
  ground?: TbGroundReport;
  heating_setpoint_c: number;
  cooling_setpoint_c: number;
  thresholds_c: number[];
  interior: { c_air_int: number; debit_vent_m3h: number; eta_recup_vent: number; apports_internes_w: number };
  n_triangles: number;
  n_nodes: number;
  adiabatic_triangles: number;
  adiabatic_area_m2: number;
  /** Lot 12 — appendices (hors volume chauffé) ; absents avant le lot. */
  appendage_triangles?: number;
  appendage_area_m2?: number;
  shading: boolean;
  shading_reused?: boolean;
  max_triangles: number;
  series: {
    first: string; last: string; hours: number; filled_hours: number;
    gaps: { start: string; hours: number }[];
    season_hours: Record<string, number>;
    seasons: Record<string, [[number, number], [number, number]]>;
  };
  weather?: { source: string; source_label: string | null; nominal_year: number | null;
              requested: { start_date: string; end_date: string } | null; fetched_at: string | null };
  /** Absorptance de toiture mesurée (chemin LiDAR), non appliquée. */
  roof_alpha?: { albedo: number; measured_alpha: number | null; model_name: string | null;
                 model_alpha: number | null; applied: boolean } | null;
}

export interface TbResult {
  computed_at: string | null;
  stale: boolean;
  stale_reasons: string[];
  warnings: string[];
  params: TbResultParams;
  indicators: TbResultIndicators;
  balance: TbBalance;
  flux: TbResultFlux;
}

/** Un bâtiment montré sur la carte d'un site. */
export interface TbSiteMapBuilding {
  id_batiment: string;
  study_id: number;
  /** Ses triangles occupent `[first_triangle, first_triangle + triangles)`. */
  first_triangle: number;
  triangles: number;
  stale: boolean;
  computed_at: string | null;
  aggregated: { by: string; triangles: number; shown: number } | null;
}

/** Réponse de `GET v1/thermalbalancesiteresultsget` (transversalité, lot 7). */
export interface TbSiteResultsResponse {
  id_site: string;
  map: {
    unit: string;
    /** Sommets dans le repère du site : est, nord, altitude au-dessus du sol le plus bas. */
    vertices: number[][];
    triangles: number[][];
    groups: (string | null)[];
    area_m2: number[];
    winter: { values: number[]; scale: TbFluxScale };
    summer: { values: number[]; scale: TbFluxScale };
    adiabatic: number[];
    appendage: number[];
    aggregated: boolean;
    buildings: TbSiteMapBuilding[];
    /** Bâtiments du site absents de la carte, et pourquoi. */
    excluded: { id_batiment: string; raison: string }[];
  };
}

/** Réponse de `GET v1/thermalbalanceresultsget`. */
export interface TbResultsResponse {
  ok: boolean;
  study_id: number;
  /** L'utilisateur peut-il lancer un calcul (rôle CONTRIBUTEUR) ? */
  can_write: boolean;
  prerequisites: { ready: boolean; missing: TbRunPrerequisite[]; shading_stale: boolean };
  result: TbResult | null;
  /** Dernière tâche de calcul, pour reprendre le suivi après une navigation. */
  job: ThermalJob | null;
}

export interface TbGenerateRequest {
  study_id: number;
  radius_m: number;
  include_vegetation: boolean;
  include_terrain: boolean;
}

// ── Orchestration du parc (lot 9) ────────────────────────────────────────────

/** Un input d'une règle de mappage (D14 étendue) : un discret entre tel quel ;
 * un numérique entre par ses `thresholds` (la CLASSE — son indice — entre dans
 * la clef) ; `default` est la valeur d'input substituée quand le bâtiment ne
 * la précise pas. La forme historique (une chaîne) reste acceptée. */
export interface TbParcRuleInput {
  col: string;
  thresholds?: number[] | null;
  default?: string | number | boolean | null;
}

/** Règle de mappage d'une cible (D14) : une constante (`value`), ou une table
 * de combinaisons d'inputs vers une valeur, avec un défaut de règle. Les
 * clefs de `table` sont `JSON.stringify(parts)` — la même forme que le
 * serveur (`parc.combo_key`) ; pour un input à seuils, la part est l'indice
 * de classe en texte. */
export interface TbParcRule {
  value?: string | number | boolean | null;
  inputs?: (string | TbParcRuleInput)[];
  table?: Record<string, string | number | boolean | null>;
  default?: string | number | boolean | null;
}

export interface TbParcWeather {
  source: TbWeatherSource;
  start_date: string | null;
  end_date: string | null;
}

/** Défauts du pipeline : paramètres bâtiment (mêmes clés que TbBuildingParams),
 * consignes et génération. */
export interface TbParcDefaults extends TbBuildingParams {
  heating_setpoint_c: number;
  cooling_setpoint_c: number;
  radius_m: number;
  include_vegetation: boolean;
  include_terrain: boolean;
}

export interface TbParcConfig {
  mapping: Record<string, TbParcRule>;
  weather: TbParcWeather;
  defaults: TbParcDefaults;
  updated_at?: string;
}

/** Un input du groupe, exploitable (ou non) par le mappage : un discret tel
 * quel, un numérique (float/int) par des seuils (D14 étendue). */
export interface TbParcInput {
  name: string;
  col: string;
  type: string;
  discrete: boolean;
  numeric: boolean;
  choices: string[] | null;
  /** Faux : la colonne physique n'existe pas (encore) dans la table du groupe —
   * l'input se lit vide partout (le défaut d'input s'applique), comme dans le
   * Tableau de données. */
  present: boolean;
}

/** Une combinaison réellement présente dans le parc. `key` est la clef que la
 * table du mappage emploiera — null quand la ligne ne se résout pas (valeur
 * manquante sans défaut d'input, non numérique) et retombera sur le défaut de
 * la règle. `values` : les libellés à afficher (valeur, plage, ∅). */
export interface TbParcCombo {
  key: string | null;
  values: (string | null)[];
  count: number;
}

export interface TbParcBuildingRow {
  id_site: string;
  id_batiment: string;
  rows: number;
  warnings: TbWarning[];
  study_id: number | null;
  needs_review: boolean;
  result: {
    stale: boolean;
    computed_at: string | null;
    heating_kwh_m2: number | null;
    cooling_kwh_m2: number | null;
    heating_kwh: number | null;
    cooling_kwh: number | null;
    t_air_max_b_c: number | null;
  } | null;
}

/** Entrée du rapport d'un passage, pour un bâtiment. */
export interface TbParcReportEntry {
  id_site: string;
  id_batiment: string;
  status: 'traite' | 'a_jour' | 'erreur' | 'sans_batiment' | 'non_traite';
  steps: Record<string, string>;
  sources: { target: string; source: string; value?: unknown; why?: string }[];
  warnings: string[];
  error: string | null;
  indicators: Record<string, unknown> | null;
  duration_s: number | null;
}

export interface TbParcRun {
  id: number;
  group_id: number;
  status: 'PENDING' | 'RUNNING' | 'DONE' | 'ERROR';
  mode: 'completer' | 'tout_refaire';
  progress: number;
  message: string;
  report: {
    buildings?: TbParcReportEntry[];
    summary?: { total: number; counts: Record<string, number>; message: string;
                stopped: boolean; done: boolean };
  };
  stop_requested: boolean;
  created_by: string;
  created_at: string;
  updated_at: string;
}

/** Réglages d'administration du module (lot 10) — globaux, tous les utilisateurs. */
export interface TbSettings {
  max_triangles: number;
  max_triangles_min: number;
  max_triangles_ceiling: number;
  /** Valeur appliquée sans réglage enregistré (20 000) — distincte du plafond d'architecture. */
  max_triangles_default?: number;
  is_overridden: boolean;
  updated_by: string | null;
  updated_at: string | null;
  /** Lot 12 (D31) — seuils de classement en appendice, en mètres. */
  thin_e_min_m?: number;
  thin_e_min_default?: number;
  thin_e_min_bounds?: [number, number];
  thin_h_min_m?: number;
  thin_h_min_default?: number;
  thin_h_min_bounds?: [number, number];
  thin_is_overridden?: boolean;
  /** Lot 13 (D26) — pas de la grille d'ombrage, en degrés. */
  shadow_grid_step_deg?: number;
  shadow_grid_steps?: number[];
  shadow_grid_step_default?: number;
}

/** Ce que la page d'administration envoie : chaque champ est facultatif. */
export interface TbSettingsUpdate {
  max_triangles?: number;
  thin_e_min_m?: number;
  thin_h_min_m?: number;
  shadow_grid_step_deg?: number;
}

/** Couverture obtenue par une règle proposée : ce qui permet de juger une
 * proposition autrement qu'en la croyant. */
export interface TbMappingCoverage {
  combinaisons: number;
  mappees: number;
  sans_valeur: number;
  batiments_mappes: number;
  defaut: string | number | boolean | null;
}

/** Proposition de mappage par Albert (`/v1/albertparcmappingpropose`).
 * `propose` remplit l'éditeur ; `refuse` est montré sans être applicable —
 * le cacher priverait l'utilisateur de ce qui lui permet de comprendre. */
export interface TbMappingProposal {
  appel_effectue: boolean;
  erreur?: string;
  propose: Record<string, TbParcRule> | null;
  refuse: Record<string, TbParcRule> | null;
  retenues: { cible: string; pourquoi: string; commentaire?: string | null; inputs: string[] }[];
  ecartees: { cible: string; motif: string }[];
  couverture: Record<string, TbMappingCoverage>;
  commentaire?: string | null;
  erreurs: string[];
  avertissements: string[];
  appels: number;
}

export interface TbMappingProposalResponse {
  ok: boolean;
  group_id: number;
  proposition: TbMappingProposal;
  usage: Record<string, unknown>;
}

export interface TbParcResponse {
  ok: boolean;
  group_id: number;
  can_write: boolean;
  config: TbParcConfig | null;
  inputs: TbParcInput[];
  targets: string[];
  buildings: TbParcBuildingRow[];
  rows_without_key: number;
  combos: TbParcCombo[];
  combos_truncated: boolean;
  run: TbParcRun | null;
}

/**
 * Appels API du module « Bilan thermique ».
 *
 * Les routes `v1/thermalbalance…` arrivent avec les lots 1 à 6
 * (to_do_bilan_thermique.md, § 4.1), et chaque lot ajoute ici ses méthodes.
 */
@Injectable({ providedIn: 'root' })
export class ThermalBalanceService {
  constructor(
    private backendRequestManager: BackendRequestManager,
    private applicationConfigService: ApplicationConfigService,
  ) {}

  private url(path: string): string {
    return this.applicationConfigService.getEndpointFor(path);
  }

  /** Sites et bâtiments d'un groupe. Lecture seule : rien n'est créé. */
  getSites(groupId: number): Observable<TbSitesResponse> {
    const params = new HttpParams().set('group_id', groupId.toString());
    return this.backendRequestManager.get<TbSitesResponse>(
      this.url('/v1/thermalbalancesitesget'), { params },
    );
  }

  /** Ouvre l'étude d'un couple site + bâtiment : la crée si besoin et la
   *  resynchronise. C'est une écriture (rôle CONTRIBUTEUR). */
  openStudy(groupId: number, idSite: string, idBatiment: string): Observable<TbOpenResponse> {
    return this.backendRequestManager.post<TbOpenResponse>(
      this.url('/v1/thermalbalancestudyopen'),
      { group_id: groupId, id_site: idSite, id_batiment: idBatiment },
      { headers: { 'Content-Type': 'application/json' } },
    );
  }

  /** Orthophoto IGN de l'emprise d'une étude (JPEG), drapée par `env-scene`.
   *  En cas d'échec, la scène reste en couleurs unies. */
  getOrthophoto(studyId: number): Observable<Blob> {
    const params = new HttpParams().set('study_id', studyId.toString());
    return this.backendRequestManager.get<Blob>(
      this.url('/v1/thermalbalanceorthophoto'), { params, responseType: 'blob' },
    );
  }

  /** Scène d'une étude, bâtiment étudié et dernière tâche de génération. Lecture seule. */
  getEnvironment(studyId: number): Observable<TbEnvironmentResponse> {
    const params = new HttpParams().set('study_id', studyId.toString());
    return this.backendRequestManager.get<TbEnvironmentResponse>(
      this.url('/v1/thermalbalanceenvironmentget'), { params },
    );
  }

  /** Lance la génération (tâche). 409 si une autre tâche occupe la plateforme. */
  generateEnvironment(body: TbGenerateRequest): Observable<{ ok: boolean; job: ThermalJob }> {
    return this.backendRequestManager.post<{ ok: boolean; job: ThermalJob }>(
      this.url('/v1/thermalbalanceenvironmentgenerate'), body,
      { headers: { 'Content-Type': 'application/json' } },
    );
  }

  /** État d'une tâche. */
  getJob(jobId: number): Observable<{ ok: boolean; job: ThermalJob }> {
    const params = new HttpParams().set('job_id', jobId.toString());
    return this.backendRequestManager.get<{ ok: boolean; job: ThermalJob }>(
      this.url('/v1/thermalbalancejobget'), { params },
    );
  }

  /** Retire (`removed`) ou restaure (`active`) des obstacles. */
  setObjectsStatus(studyId: number, ids: number[], status: 'active' | 'removed'): Observable<TbSceneUpdate> {
    return this.backendRequestManager.post<TbSceneUpdate>(
      this.url('/v1/thermalbalanceenvironmentobjects'), { study_id: studyId, ids, status },
      { headers: { 'Content-Type': 'application/json' } },
    );
  }

  /** Valide les objets qui forment le bâtiment étudié. */
  selectBuilding(studyId: number, objectIds: number[]): Observable<TbSceneUpdate> {
    return this.backendRequestManager.post<TbSceneUpdate>(
      this.url('/v1/thermalbalancebuildingselect'), { study_id: studyId, object_ids: objectIds },
      { headers: { 'Content-Type': 'application/json' } },
    );
  }

  /** Catalogue des parois et vitrages. Lecture seule. */
  getWallModels(): Observable<{ ok: boolean; models: TbWallModel[] }> {
    return this.backendRequestManager.get<{ ok: boolean; models: TbWallModel[] }>(
      this.url('/v1/thermalbalancewallmodelsget'),
    );
  }

  /** Lot 17 — gabarit de saisie des protections solaires (champs, bornes,
   *  valeurs par défaut), famille par famille. Lecture seule, sans base. */
  getSolarProtections(): Observable<{
    ok: boolean; families: TbProtectionTemplate[]; lames_max: number; k_bounds: [number, number];
  }> {
    return this.backendRequestManager.get<{
      ok: boolean; families: TbProtectionTemplate[]; lames_max: number; k_bounds: [number, number];
    }>(this.url('/v1/thermalbalancesolarprotectionsget'));
  }

  /** Bâtiment étudié : saisie enregistrée, enveloppe configurée, compte rendu. Lecture seule. */
  getBuilding(studyId: number): Observable<TbBuildingResponse> {
    const params = new HttpParams().set('study_id', studyId.toString());
    return this.backendRequestManager.get<TbBuildingResponse>(
      this.url('/v1/thermalbalancebuildingget'), { params },
    );
  }

  /** Applique une configuration (synchrone). 409 avec motif si la saisie est refusée. */
  configureBuilding(studyId: number, params: TbBuildingParams): Observable<TbBuildingResponse> {
    return this.backendRequestManager.post<TbBuildingResponse>(
      this.url('/v1/thermalbalancebuildingconfigure'), { study_id: studyId, params },
      { headers: { 'Content-Type': 'application/json' } },
    );
  }

  /** Lot 12 (D31) — rend au volume chauffé la partie classée appendice qui porte `point`
   *  (`heated = true`), ou l'y reclasse (`false`). Enveloppe reconstruite, configuration réappliquée. */
  setThinPartHeated(studyId: number, point: [number, number], heated: boolean): Observable<TbBuildingResponse> {
    return this.backendRequestManager.post<TbBuildingResponse>(
      this.url('/v1/thermalbalancebuildingthinpart'), { study_id: studyId, point, heated },
      { headers: { 'Content-Type': 'application/json' } },
    );
  }

  /** Météo d'une étude : résumé, températures journalières, consignes, dernière tâche. Lecture seule. */
  getWeather(studyId: number): Observable<TbWeatherResponse> {
    const params = new HttpParams().set('study_id', studyId.toString());
    return this.backendRequestManager.get<TbWeatherResponse>(
      this.url('/v1/thermalbalanceweatherget'), { params },
    );
  }

  /** Lance la récupération de la météo (tâche). 409 si une autre tâche occupe la plateforme. */
  fetchWeather(body: TbWeatherFetchRequest): Observable<{ ok: boolean; job: ThermalJob }> {
    return this.backendRequestManager.post<{ ok: boolean; job: ThermalJob }>(
      this.url('/v1/thermalbalanceweatherfetch'), body,
      { headers: { 'Content-Type': 'application/json' } },
    );
  }

  /** Consignes de chaud et de froid (synchrone). 409 avec motif si la saisie est refusée. */
  setSetpoints(studyId: number, heating: number, cooling: number):
    Observable<{ ok: boolean; changed: boolean; study_id: number; weather: TbWeather }> {
    return this.backendRequestManager.post<{ ok: boolean; changed: boolean; study_id: number; weather: TbWeather }>(
      this.url('/v1/thermalbalancesetpointsset'),
      { study_id: studyId, heating_setpoint_c: heating, cooling_setpoint_c: cooling },
      { headers: { 'Content-Type': 'application/json' } },
    );
  }

  /** Carte des flux d'un site : ses bâtiments dans un repère commun, une seule
   *  légende, les absents nommés. Lecture seule, tout membre du groupe. */
  getSiteResults(groupId: number, idSite: string): Observable<TbSiteResultsResponse> {
    const params = new HttpParams().set('group_id', groupId.toString()).set('id_site', idSite);
    return this.backendRequestManager.get<TbSiteResultsResponse>(
      this.url('/v1/thermalbalancesiteresultsget'), { params },
    );
  }

  /** Résultats, prérequis du calcul et dernière tâche. Lecture seule, tout membre du groupe. */
  getResults(studyId: number): Observable<TbResultsResponse> {
    const params = new HttpParams().set('study_id', studyId.toString());
    return this.backendRequestManager.get<TbResultsResponse>(
      this.url('/v1/thermalbalanceresultsget'), { params },
    );
  }

  /** Lance le calcul (tâche). 409 avec `missing` si un prérequis manque, ou si une
   *  autre tâche occupe la plateforme. */
  runCalculation(studyId: number): Observable<{ ok: boolean; job: ThermalJob }> {
    return this.backendRequestManager.post<{ ok: boolean; job: ThermalJob }>(
      this.url('/v1/thermalbalancerun'), { study_id: studyId },
      { headers: { 'Content-Type': 'application/json' } },
    );
  }

  // ── Orchestration du parc (lot 9) ──────────────────────────────────────

  /** Configuration, inputs, études et dernier passage du groupe. Lecture seule.
   *  `combosSpecs` : inputs de règle (col, seuils, défaut) dont on veut les
   *  combinaisons réellement présentes dans le parc (D14 étendue). */
  getParc(groupId: number, combosSpecs: TbParcRuleInput[] = []): Observable<TbParcResponse> {
    let params = new HttpParams().set('group_id', groupId.toString());
    if (combosSpecs.length) params = params.set('combos', JSON.stringify(combosSpecs));
    return this.backendRequestManager.get<TbParcResponse>(
      this.url('/v1/thermalbalanceparcget'), { params },
    );
  }

  /** Enregistre la configuration d'orchestration (CONTRIBUTEUR). */
  setParcConfig(groupId: number, config: { mapping: Record<string, TbParcRule>;
    weather: Partial<TbParcWeather>; defaults: Record<string, unknown> }):
    Observable<{ ok: boolean; group_id: number; config: TbParcConfig }> {
    return this.backendRequestManager.post<{ ok: boolean; group_id: number; config: TbParcConfig }>(
      this.url('/v1/thermalbalanceparcconfigset'), { group_id: groupId, config },
      { headers: { 'Content-Type': 'application/json' } },
    );
  }

  /** Demande à Albert une proposition de mappage (CONTRIBUTEUR). **N'enregistre
   *  rien** : la réponse remplit l'éditeur, et c'est `setParcConfig` qui écrit.
   *  `defaults` sont ceux que l'éditeur affiche, pour que la vérification juge
   *  ce que l'utilisateur a sous les yeux et non ce qui est en base. */
  proposeParcMapping(groupId: number, defaults: Record<string, unknown>, maxTargets?: number):
    Observable<TbMappingProposalResponse> {
    const body: Record<string, unknown> = { group_id: groupId, defaults };
    if (maxTargets) body['max_targets'] = maxTargets;
    return this.backendRequestManager.post<TbMappingProposalResponse>(
      this.url('/v1/albertparcmappingpropose'), body,
      { headers: { 'Content-Type': 'application/json' } },
    );
  }

  /** Lance le pipeline sur tous les bâtiments du groupe (tâche de groupe).
   *  409 si une tâche d'étude ou un autre passage occupe la plateforme. */
  runParc(groupId: number, mode: 'completer' | 'tout_refaire'):
    Observable<{ ok: boolean; run: TbParcRun }> {
    return this.backendRequestManager.post<{ ok: boolean; run: TbParcRun }>(
      this.url('/v1/thermalbalanceparcrun'), { group_id: groupId, mode },
      { headers: { 'Content-Type': 'application/json' } },
    );
  }

  /** Demande l'arrêt du passage en cours : il s'arrête à la fin du bâtiment courant. */
  stopParc(groupId: number): Observable<{ ok: boolean; run: TbParcRun }> {
    return this.backendRequestManager.post<{ ok: boolean; run: TbParcRun }>(
      this.url('/v1/thermalbalanceparcstop'), { group_id: groupId },
      { headers: { 'Content-Type': 'application/json' } },
    );
  }

  /** État et rapport du dernier passage (ou de `runId`). Lecture seule. */
  getParcRun(groupId: number, runId?: number): Observable<{ ok: boolean; run: TbParcRun | null }> {
    let params = new HttpParams().set('group_id', groupId.toString());
    if (runId !== undefined) params = params.set('run_id', runId.toString());
    return this.backendRequestManager.get<{ ok: boolean; run: TbParcRun | null }>(
      this.url('/v1/thermalbalanceparcrunget'), { params },
    );
  }

  // ── Réglages d'administration (lot 10) ─────────────────────────────────

  /** Plafond de triangles en vigueur et ses bornes. Tout utilisateur connecté. */
  getSettings(): Observable<{ ok: boolean; can_write: boolean; settings: TbSettings }> {
    return this.backendRequestManager.get<{ ok: boolean; can_write: boolean; settings: TbSettings }>(
      this.url('/v1/thermalbalancesettingsget'),
    );
  }

  /** Modifie les réglages (plafond de triangles, seuils D31), pour tous les utilisateurs (ADMIN). */
  setSettings(update: TbSettingsUpdate): Observable<{ ok: boolean; settings: TbSettings }> {
    return this.backendRequestManager.post<{ ok: boolean; settings: TbSettings }>(
      this.url('/v1/thermalbalancesettingsset'), update,
      { headers: { 'Content-Type': 'application/json' } },
    );
  }
}
