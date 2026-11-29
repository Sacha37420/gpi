// ============================================================
// Modèle du template de tableau de bord statistique (frontend-stats-v2)
// Stocké en JSON dans usergroup.globaltemplate
// ============================================================

export type { AxisLabelTransform } from '../utils/label-transforms';
export { applyLabelTransforms } from '../utils/label-transforms';

export interface DashboardTemplate {
  version: string;
  dashboard: {
    max_width_px: number;
    grid_cols: number;
    gap_px: number;
    background_color?: string;
    padding_px?: number;
  };
  elements: DashboardElement[];
  /** Liste blanche de paramètres par kind_id (clé = kind_id en string).
   *  Si absent ou liste vide pour un kind → tous les paramètres numériques sont utilisés. */
  kind_parameters?: Record<string, string[]>;
}

export type DashboardElement =
  | RadarGlobalElement
  | BoxChartElement
  | PieChartElement
  | StatSummaryElement
  | DistChartElement
  | HtmlDashboardElement
  // Éléments de module : leurs données ne sont pas dans le parc.
  // Voir DashboardModuleElement plus bas.
  | PrDqcRecapElement
  | PrGainsDistElement
  | PrDhDistElement
  | BtMeteoDistElement;

export interface DashboardElementPosition {
  col: number;
  col_span: number;
  order: number;
}

// ── Résolution des paramètres ─────────────────────────────────────────────────
// "auto"   → utilise auto_pattern (regex) sur availableParameters
// string[] → liste explicite de noms de colonnes
export type ParamSelector = 'auto' | string[];

// ── Config dataset (quelle "population" afficher) ─────────────────────────────
export interface DatasetConfig {
  show: boolean;
  label?: string;       // libellé personnalisé dans la légende
  color?: string;       // couleur de la trace
  fill_color?: string;  // couleur de remplissage (radar / box)
}

// ── Zones de fond colorées (radar) ────────────────────────────────────────────
export interface BackgroundZone {
  rMin: number;
  rMax: number;
  color: string;
}

// ── Configuration de la légende (partagée par tous les graphiques) ────────────
export interface LegendConfig {
  show?: boolean;                         // défaut: true
  position?: 'bottom' | 'right' | 'top'; // défaut selon le graphique
}

// ── Configuration de la grille d'un radar ─────────────────────────────────────
export interface RadarGridConfig {
  angular?: { show?: boolean; color?: string };
  radial?:  { show?: boolean; color?: string };
}

// ── Labels de datasets (dist_chart, box_chart) ────────────────────────────────
export interface DatasetLabels {
  no_filter?:        string;
  principal_filter?: string;
  secondary_filter?: string;
}

// ─────────────────────────────────────────────────────────────────────────────
// 1. Radar global — moyennes de tous les paramètres sélectionnés
// ─────────────────────────────────────────────────────────────────────────────
export interface RadarGlobalElement {
  id: string;
  type: 'radar_global';
  position: DashboardElementPosition;
  title?: string;
  parameters: ParamSelector;
  auto_pattern?: string;          // regex, défaut: ".*" (tous numériques)
  auto_label_transforms?: import('../utils/label-transforms').AxisLabelTransform[];
  height_px?: number;
  radial_range: [number, number]; // [1, 4]
  background_zones?: BackgroundZone[];
  datasets: {
    no_filter:        DatasetConfig;
    principal_filter: DatasetConfig;
    secondary_filter: DatasetConfig;
  };
  legend?: LegendConfig;
  grid?: RadarGridConfig;
  radial_decimals?: number;         // décimales sur l'axe radial (défaut: 1)
  axis_font_size?: number;          // taille de police des libellés d'axes
  axis_sort?: 'none' | 'alpha' | 'mean_asc' | 'mean_desc'; // tri des axes
  label_max_length?: number;        // troncature des libellés
  show_export?: boolean;            // bouton PNG dans la modebar
}

// ─────────────────────────────────────────────────────────────────────────────
// 2. Box chart — un boxplot par paramètre sélectionné
// ─────────────────────────────────────────────────────────────────────────────
export interface BoxChartElement {
  id: string;
  type: 'box_chart';
  position: DashboardElementPosition;
  title?: string;
  parameters: ParamSelector;
  auto_pattern?: string;
  height_px?: number;
  boxmean?: boolean;                // afficher la moyenne sur les boîtes (défaut: true)
  orientation?: 'v' | 'h';         // orientation des boîtes (défaut: 'v')
  legend?: LegendConfig;
  show_export?: boolean;
  dataset_labels?: DatasetLabels;   // libellés personnalisés des datasets
  datasets: {
    no_filter:        DatasetConfig;
    principal_filter: DatasetConfig;
    secondary_filter: DatasetConfig;
  };
}

// ─────────────────────────────────────────────────────────────────────────────
// 3. Camemberts — un jeu de pie charts par paramètre sélectionné
// ─────────────────────────────────────────────────────────────────────────────
export interface PieChartElement {
  id: string;
  type: 'pie_chart';
  position: DashboardElementPosition;
  title?: string;
  parameters: ParamSelector;
  auto_pattern?: string;
  height_px?: number;
  category_colors: { [category: string]: string };
  textinfo?: string;        // 'percent' | 'label+percent' | 'value' | 'label+value+percent' (défaut: 'label+percent')
  hole?: number;            // 0 = camembert, 0.3–0.7 = donut (défaut: 0)
  legend?: LegendConfig;
  show_export?: boolean;
  datasets: {
    no_filter:        boolean;
    principal_filter: boolean;
    secondary_filter: boolean;
  };
}

// ─────────────────────────────────────────────────────────────────────────────
// 4. Tableau de statistiques résumé
// ─────────────────────────────────────────────────────────────────────────────
export type StatField = 'mean' | 'median' | 'q1' | 'q3' | 'min' | 'max'
                      | 'valid_count' | 'null_count' | 'categories';

export interface StatSummaryElement {
  id: string;
  type: 'stat_summary';
  position: DashboardElementPosition;
  title?: string;
  parameters: ParamSelector;
  auto_pattern?: string;
  show_fields: StatField[];
  datasets: {
    no_filter:        boolean;
    principal_filter: boolean;
    secondary_filter: boolean;
  };
}

// ─────────────────────────────────────────────────────────────────────────────
// 5. Distribution (histogramme empilé) — un par paramètre
// ─────────────────────────────────────────────────────────────────────────────
export interface DistChartElement {
  id: string;
  type: 'dist_chart';
  position: DashboardElementPosition;
  title?: string;
  parameters: ParamSelector;
  auto_pattern?: string;
  height_px?: number;
  bins?: number;
  x_label?: string;
  y_label?: string;
  legend?: LegendConfig;
  show_export?: boolean;
  dataset_labels?: DatasetLabels;
  colors?: {
    no_filter:        string;
    principal_filter: string;
    secondary_filter: string;
  };
  /** Afficher une barre pour les valeurs exclues (-1). Défaut : true. */
  show_excluded?: boolean;
  /** Colorier les barres selon les catégories (comme les camemberts) plutôt que par filtre. */
  use_category_colors?: boolean;
  /** Seuils de catégorie pour le mode use_category_colors. Défaut : 1.5 / 2.5 / 3.5. */
  category_thresholds?: {
    tres_bons: number;
    bons:      number;
    mauvais:   number;
  };
  /** Couleurs par catégorie pour le mode use_category_colors. */
  category_colors?: Record<string, string>;
}

// ─────────────────────────────────────────────────────────────────────────────
// 6. Bloc HTML libre
// ─────────────────────────────────────────────────────────────────────────────
export interface HtmlDashboardElement {
  id: string;
  type: 'html';
  position: DashboardElementPosition;
  content: string;
}

// =============================================================================
// 7. Éléments de module (Performances réelles, Bilan thermique)
//
// Quatre éléments, et quatre seulement, parce que ce sont les quatre dont les
// données ne sont PAS dans le parc :
//
//  - le récapitulatif du contrôle qualité se lit sur {groupe}quality_results,
//    que la transversalité ne projette pas ;
//  - les deux distributions de performance réelle doivent recouper le contrôle
//    qualité sur les années du modèle de chaque compteur, jointure qu'aucune
//    statistique sur colonne ne sait faire ;
//  - les indicateurs météo vivent dans ThermalWeather.fetch_info.
//
// **Ce qui n'est pas ici, et pourquoi.** Les besoins, degrés-heures et
// températures maximales du Bilan thermique SONT des colonnes réservées du parc
// (noms « BT … »). Ils se donnent donc en `parameters` d'un StatSummaryElement,
// d'un BoxChartElement ou d'un DistChartElement, sans élément propre : un
// élément de plus aurait dupliqué une machinerie existante, avec deux chemins à
// garder d'accord pour le même dessin.
//
// **Attention à l'échelle.** Ces colonnes portent des unités physiques (kWh,
// kWh/m², °C·h, °C). Les cinq catégories (`show_fields: ['categories']`,
// `use_category_colors`) reposent sur les seuils 1,5 / 2,5 / 3,5 écrits en dur
// dans le SQL : elles ne décrivent qu'une note de 1 à 4, et sur des kWh elles
// rangent tout le parc dans la même catégorie. Le gardien serveur l'avertit.
// Décision du 2026-11-24 : unités physiques natives, aucune conversion.
//
// Tenu d'accord avec `ELEMENTS_TABLEAU` (backend api/v1/display/schemas.py).
// =============================================================================

export type DashboardModuleType =
  | 'pr_dqc_recap' | 'pr_gains_dist' | 'pr_dh_dist' | 'bt_meteo_dist';

/**
 * Population sur laquelle porte un élément de module.
 *
 * **Les trois éléments de performance réelle n'acceptent que
 * `filtre_final`**, et c'est une règle de lecture, pas une limite technique :
 * un parc porte des relevés de capteurs sur une poignée de bâtiments, parfois
 * trois sur six cents. Une distribution calculée « sur le parc » décrirait
 * donc surtout des bâtiments sans compteur, et sa moyenne serait un artefact
 * du filtre. La météo, elle, existe pour tout bâtiment étudié : ses trois
 * populations sont ouvertes.
 */
export type DashboardPopulation = 'filtre_final' | 'filtre_principal' | 'parc';

export interface BaseModuleDashboardElement {
  id: string;
  type: DashboardModuleType;
  position: DashboardElementPosition;
  title?: string;
  height_px?: number;
  show_export?: boolean;
  legend?: LegendConfig;
}

export type DashboardModuleElement =
  | PrDqcRecapElement
  | PrGainsDistElement
  | PrDhDistElement
  | BtMeteoDistElement;

/** Vrai si cet élément lit un module métier plutôt que le parc. Fonction pure. */
export function estElementDeModule(el: DashboardElement): el is DashboardModuleElement {
  return el.type.startsWith('pr_') || el.type.startsWith('bt_');
}

/** Les trois façons de montrer une distribution. Aucune n'applique les notes. */
export type AffichageDistribution = 'tableau' | 'boites' | 'histogramme';

/** Récapitulatif du contrôle qualité : échecs par étape, et ce qui reste fiable. */
export interface PrDqcRecapElement extends BaseModuleDashboardElement {
  type: 'pr_dqc_recap';
  population: 'filtre_final';
  /** Vérifications montrées. Absent = les dix. */
  verifications?: string[];
  /**
   * Le compte de compteurs dont aucune vérification pertinente n'échoue sur
   * les années de leur analyse. C'est la ligne qui donne son sens au tableau,
   * et le gardien avertit quand elle est absente.
   */
  montrer_fiabilite?: boolean;
  montrer_par_type?: boolean;
}

/** Distribution des gains, éventuellement recoupée par le contrôle qualité. */
export interface PrGainsDistElement extends BaseModuleDashboardElement {
  type: 'pr_gains_dist';
  population: 'filtre_final';
  grandeurs: ('gain_kwh' | 'gain_pct' | 'conso_mesuree_kwh' | 'conso_theorique_kwh')[];
  affichage: AffichageDistribution;
  /**
   * Écarte de la distribution les bâtiments dont un compteur échoue au
   * contrôle qualité sur une année de son modèle ou sur son année de travail,
   * et les compte à part. Le serveur les rend sous un compte d'exclus ; rien
   * n'écrit de -1 dans le parc, où une formule le sommerait comme −1 kWh.
   */
  exclure_dqc_invalide?: boolean;
  /** Nombre de classes. Ne sert qu'à l'histogramme. */
  bins?: number;
}

/** Distribution des degrés-heures mesurés. */
export interface PrDhDistElement extends BaseModuleDashboardElement {
  type: 'pr_dh_dist';
  population: 'filtre_final';
  mode: 'chauffage' | 'refroidissement' | 'les_deux';
  statistiques: ('min' | 'moy' | 'max')[];
  affichage: AffichageDistribution;
  exclure_dqc_invalide?: boolean;
  bins?: number;
}

/** Distribution des indicateurs de la série météo des études du parc. */
export interface BtMeteoDistElement extends BaseModuleDashboardElement {
  type: 'bt_meteo_dist';
  population: DashboardPopulation;
  grandeurs: ('t_mean_c' | 't_min_c' | 't_max_c' | 'ghi_kwh_m2' | 'days')[];
  affichage: AffichageDistribution;
  bins?: number;
}

// ─────────────────────────────────────────────────────────────────────────────
// Données statistiques (output de l'analyse)
// ─────────────────────────────────────────────────────────────────────────────
export interface StatisticalData {
  min: number; max: number; mean: number; median: number;
  q1: number;  q3: number;
  count: number; valid_count: number; null_count: number;
  categories: {
    incomplets: number; tres_bons: number; bons: number;
    mauvais: number;    tres_mauvais: number;
  };
}

export interface ParameterStats {
  no_filter:        StatisticalData;
  principal_filter: StatisticalData | null;
  secondary_filter: StatisticalData | null;
}

// ─────────────────────────────────────────────────────────────────────────────
// Données de distribution (output de statsgetdistrib)
// ─────────────────────────────────────────────────────────────────────────────
export interface BinData {
  bin_start: number;
  bin_end:   number;
  no_filter:        number;
  principal_filter: number | null;
  secondary_filter: number | null;
}

export interface ParameterDistribution {
  bins:  BinData[];
  range: { min: number; max: number };
}

export interface DashboardData {
  rawData?: {
    no_filter:        Record<string, number[]>;
    principal_filter: Record<string, number[]> | null;
    secondary_filter: Record<string, number[]> | null;
  };
  statisticsData:   Record<string, ParameterStats>;
  distributionData?: Record<string, ParameterDistribution>;
  availableParameters: string[];
  /** col_name → nom lisible pour l'affichage dans les graphiques */
  parameterLabels?: Record<string, string>;
  filterLabels: {
    no_filter:        string;
    principal_filter: string;
    secondary_filter: string;
  };
}
