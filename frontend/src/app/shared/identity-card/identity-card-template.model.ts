// ============================================================
// Modèle du template de carte d'identité bâtiment
// Stocké en JSON dans usergroup.template
// ============================================================

export type { AxisLabelTransform } from '../utils/label-transforms';
export { applyLabelTransforms } from '../utils/label-transforms';

export interface CardTemplate {
  version: string;
  card: {
    max_width_px: number;
    grid_cols: number;
    gap_px: number;
    background_color?: string;
    border_radius_px?: number;
    padding_px?: number;
  };
  elements: CardElement[];
}

export type CardElement =
  | HtmlCardElement
  | ImageCardElement
  | PlotlyRadarCardElement
  | AdviceCardElement
  | AlertCardElement
  // Éléments de module : ils n'affichent pas des colonnes du parc mais les
  // résultats des deux modules métier. Voir ModuleCardElement plus bas.
  | PrRelevesCardElement
  | PrQualiteCardElement
  | PrGainsCardElement
  | PrDegresHeuresCardElement
  | BtBesoinsCardElement
  | BtFluxCardElement
  | BtMeteoCardElement
  | BtEnveloppeCardElement
  | BtSolCardElement;

export interface CardElementPosition {
  col: number;       // 1-based column start
  col_span: number;  // nombre de colonnes occupées
  order: number;     // numéro de ligne visuelle (même order = même ligne)
}

export interface BaseCardElement {
  id: string;
  type: 'html' | 'image' | 'plotly_radar' | 'advice' | 'alert';
  position: CardElementPosition;
}

// ----------------------------------------------------------------
// Élément HTML avec placeholders {{placeholder}}
// Les champs "field" suivent ces conventions :
//   $id_site              → building.idSite
//   $id_batiment          → building.idBatiment
//   $id_section           → building.idSection
//   admin.nomEtablissement → building.adminData.nomEtablissement
//   admin.usage           → building.adminData.usage
//   admin.adresse         → building.adminData.adresse
//   admin.commune         → building.adminData.commune
//   admin.gestionnaire    → building.adminData.gestionnaire
//   admin.anneeConstruction → building.adminData.anneeConstruction
//   admin.nombreOccupants → building.adminData.nombreOccupants
//   admin.surface         → building.adminData.surface
//   <nom_colonne>         → building.actualValues[nom_colonne]
// ----------------------------------------------------------------
export interface HtmlFieldRef {
  placeholder: string;   // ex: "{{nom_etablissement}}"
  field: string;         // ex: "admin.nomEtablissement"
  fallback?: string;     // valeur si null (défaut: "Non renseigné")
}

export interface HtmlCardElement extends BaseCardElement {
  type: 'html';
  content: string;         // HTML avec placeholders {{...}}
  fields: HtmlFieldRef[];
}

// ----------------------------------------------------------------
// Élément image
// Le champ "field" suit les mêmes conventions que HtmlFieldRef.field
// ----------------------------------------------------------------
export interface ImageCardElement extends BaseCardElement {
  type: 'image';
  field: string;           // ex: "admin.photo"
  alt?: string;
  height_px?: number;
  object_fit?: string;     // "cover" | "contain" | "fill"
}

// ----------------------------------------------------------------
// Radar chart Plotly — comparaison réel vs potentiel
// ----------------------------------------------------------------
export interface RadarTrace {
  label: string;
  value_type: 'actual' | 'potential';
  color: string;
  fill_color: string;
  line_width?: number;   // épaisseur du trait, défaut: 3
}

export interface RadarLegendConfig {
  show?: boolean;                        // défaut: true
  position?: 'bottom' | 'right' | 'top'; // défaut: 'bottom'
}

export interface RadarGridConfig {
  angular?: { show?: boolean; color?: string };
  radial?:  { show?: boolean; color?: string };
}

export interface RadarBackgroundZone {
  rMin: number;
  rMax: number;
  color: string;
}

export interface RadarAxisDef {
  label: string;   // label affiché sur le graphique
  field: string;   // nom de la colonne dans actualValues / potentialValues
}

export interface PlotlyRadarConfig {
  radial_range: [number, number];
  background_zones?: RadarBackgroundZone[];
  traces: RadarTrace[];
  axes: 'auto' | RadarAxisDef[];
  auto_pattern?: string;             // regex, défaut: "^(NOTE|Note|QUOTE|Quote|COTATION|Cotation)"
  auto_label_transforms?: import('../utils/label-transforms').AxisLabelTransform[];
  title?: string;
  label_max_length?: number;         // troncature des libellés (0 = désactivé)
  radial_decimals?: number;          // décimales sur l'axe radial (défaut: 1)
  axis_font_size?: number;           // taille de police des libellés d'axes (défaut: 12)
  legend?: RadarLegendConfig;
  grid?: RadarGridConfig;
  show_export?: boolean;             // bouton téléchargement PNG dans la modebar
}

export interface PlotlyRadarCardElement extends BaseCardElement {
  type: 'plotly_radar';
  height_px?: number;
  config: PlotlyRadarConfig;
}

// ----------------------------------------------------------------
// Bloc de conseils (texte HTML comparé réel/potentiel)
// ----------------------------------------------------------------
export interface AdviceCardElement extends BaseCardElement {
  type: 'advice';
  parameters: 'auto' | string[];  // 'auto' = tous les champs conseil_*
  auto_pattern?: string;           // regex, défaut: "^conseil"
  kind_id?: number | 'current';    // 'current' ou un kind_id spécifique
  title?: string;
}

// ----------------------------------------------------------------
// Bloc d'alertes (texte brut depuis les inputs)
// ----------------------------------------------------------------
export interface AlertCardElement extends BaseCardElement {
  type: 'alert';
  parameters: 'auto' | string[];  // 'auto' = tous les champs alerte_*
  auto_pattern?: string;           // regex, défaut: "^alerte"
  title?: string;
}

// ================================================================
// Éléments de module (Performances réelles, Bilan thermique)
//
// Ils n'affichent AUCUNE colonne du parc : ils lisent les résultats des deux
// modules métier, par un endpoint dont l'autorisation est le template
// lui-même. Trois conséquences à connaître avant d'en ajouter un :
//
// 1. **Poser l'élément ouvre un accès.** Le module Bilan thermique est
//    réservé à l'ADMIN en lecture ; un membre du groupe voit ces résultats
//    uniquement parce qu'un administrateur a posé l'élément. L'ajouter ouvre
//    cette lecture pour tous les membres et tous les bâtiments du groupe.
//    Source de vérité : backend `api/v1/display/capacites.py`.
// 2. **Aucun `field`, aucun `parameters`.** Le schéma de génération du
//    serveur réécrit toute propriété portant l'un de ces deux noms en
//    énumération de colonnes : un réglage de module qui s'appellerait ainsi
//    deviendrait inconstructible par l'assistant.
// 3. **Un seul réglage change le volume transmis** : `agregation` des
//    relevés. Le reste est de la présentation, appliquée sur l'enveloppe que
//    le serveur a décidé d'envoyer.
//
// Tenu d'accord avec `ELEMENTS_CARTE` (backend `api/v1/display/schemas.py`),
// qui est le gardien de l'écriture : un réglage ajouté ici sans l'être
// là-bas rendrait le template inenregistrable.
// ================================================================

export type CardModuleType =
  | 'pr_releves' | 'pr_qualite' | 'pr_gains' | 'pr_degres_heures'
  | 'bt_besoins' | 'bt_flux' | 'bt_meteo' | 'bt_enveloppe' | 'bt_sol';

export interface BaseModuleCardElement {
  id: string;
  type: CardModuleType;
  position: CardElementPosition;
  title?: string;
  height_px?: number;
  show_export?: boolean;
}

/** Tout élément de module, pour un `switch` exhaustif côté renderer. */
export type ModuleCardElement =
  | PrRelevesCardElement
  | PrQualiteCardElement
  | PrGainsCardElement
  | PrDegresHeuresCardElement
  | BtBesoinsCardElement
  | BtFluxCardElement
  | BtMeteoCardElement
  | BtEnveloppeCardElement
  | BtSolCardElement;

/** Vrai si cet élément lit un module métier plutôt que le parc. Fonction pure. */
export function estElementDeModule(el: CardElement): el is ModuleCardElement {
  return el.type.startsWith('pr_') || el.type.startsWith('bt_');
}

// ── Performances réelles ────────────────────────────────────────

/** Relevés d'un bâtiment : totaux mensuels, ou points bruts. */
export interface PrRelevesCardElement extends BaseModuleCardElement {
  type: 'pr_releves';
  /**
   * Le seul réglage qui change le VOLUME transmis. 'brut' fait envoyer les
   * relevés point par point — un pas de dix minutes sur dix ans fait des
   * mégaoctets par fiche ; 'mensuel' leurs totaux, quelques kilo-octets.
   */
  agregation: 'mensuel' | 'brut';
  /** Types de compteurs montrés. Absent = tous ; liste vide = aucun. */
  meter_types?: string[];
  /** Nombre de mois montrés (1–120). */
  mois?: number;
  /** Plafond de lignes affichées en mode brut (1–2000). */
  max_lignes?: number;
}

/** Résultat du contrôle qualité, en matrice vérification × année. */
export interface PrQualiteCardElement extends BaseModuleCardElement {
  type: 'pr_qualite';
  /** Nombre d'années montrées (1–20). */
  annees?: number;
  /**
   * Vérifications montrées. Absent = celles qui sont pertinentes pour le type
   * de chaque compteur, comme le fait la page du module. Une liste explicite
   * montre ces colonnes et elles seules, y compris vides — ce qui est parfois
   * l'information cherchée.
   */
  verifications?: string[];
  montrer_messages?: boolean;
}

/** Gains de performance : réel, théorique, gain, et la qualité du modèle. */
export interface PrGainsCardElement extends BaseModuleCardElement {
  type: 'pr_gains';
  affichage: 'tableau' | 'graphique' | 'les_deux';
  /** 'derniere' suit le parc sans retoucher le template chaque année. */
  annee?: number | 'derniere';
  par_compteur?: boolean;
  /** Les lignes DJU/DJF du bâtiment. Sans effet sur l'affichage graphique. */
  montrer_climat?: boolean;
  /**
   * Les trois indicateurs IPMVP (R², CV(RMSE), NMBE) avec leur critère. Ils
   * décrivent le modèle d'UN compteur : sans `par_compteur`, il n'y a aucune
   * valeur à afficher, et le gardien l'avertit.
   */
  montrer_qualite_modele?: boolean;
}

/** Degrés-heures mesurés sur les sondes intérieures du bâtiment. */
export interface PrDegresHeuresCardElement extends BaseModuleCardElement {
  type: 'pr_degres_heures';
  mode: 'chauffage' | 'refroidissement' | 'les_deux';
  affichage?: 'tuiles' | 'tableau' | 'graphique';
  /**
   * Les sondes que le contrôle qualité a écartées, et pourquoi. Sans ce
   * compte, un total se lit comme s'il portait sur toutes les sondes.
   */
  montrer_sondes_ecartees?: boolean;
}

// ── Bilan thermique ────────────────────────────────────────────

/** Les besoins calculés : chaud, froid, degrés-heures, température maximale. */
export interface BtBesoinsCardElement extends BaseModuleCardElement {
  type: 'bt_besoins';
  /** 'auto' = tous les indicateurs disponibles du résultat. */
  indicateurs: 'auto' | BtIndicateur[];
  affichage?: 'tuiles' | 'tableau';
  /**
   * Le bilan de l'air par poste, et son erreur de bouclage. Le bouclage est
   * un indicateur de qualité du CALCUL, pas du bâtiment.
   */
  montrer_bilan?: boolean;
  /**
   * La bannière « résultat périmé » et son motif. Désactivable, mais le
   * gardien avertit : un besoin périmé ne décrit plus le bâtiment.
   */
  montrer_peremption?: boolean;
}

/** Les indicateurs d'un résultat de bilan thermique. */
export type BtIndicateur =
  | 'heating_kwh' | 'cooling_kwh'
  | 'heating_kwh_m2' | 'cooling_kwh_m2'
  | 'heating_kwh_b' | 'reference_area_m2'
  | 't_air_max_a_c' | 't_air_max_b_c'
  | 'dh_26' | 'dh_28';

/** Carte 3D des flux par paroi, avec sa légende. */
export interface BtFluxCardElement extends BaseModuleCardElement {
  type: 'bt_flux';
  /** 'bascule' rend le contrôle segmenté hiver/été de la page du module. */
  saison: 'hiver' | 'ete' | 'bascule';
  montrer_legende?: boolean;
  // Pas de réglage `interactif` : `mesh-viewer` est toujours manipulable, et
  // un booléen qui ne décrit que le comportement par défaut serait un contrôle
  // mort — l'assistant le produirait, l'administrateur le décocherait, et rien
  // ne changerait.
}

/** Synthèse de la série météo, et ses courbes journalières. */
export interface BtMeteoCardElement extends BaseModuleCardElement {
  type: 'bt_meteo';
  affichage: 'tuiles' | 'graphique' | 'les_deux';
  /** Sans effet si l'affichage est « tuiles » : le gardien l'avertit. */
  courbes?: ('t_min' | 't_mean' | 't_max')[];
}

/** Vue 3D de l'enveloppe du bâtiment, de son environnement, ou des deux. */
export interface BtEnveloppeCardElement extends BaseModuleCardElement {
  type: 'bt_enveloppe';
  /**
   * **Ce réglage change le volume transmis**, pas seulement le dessin : la
   * scène d'environnement porte végétation, terrain et bâtiments voisins. Il
   * est donc remonté par `capacites.capacites_de_la_carte`, comme `brut` sur
   * les relevés, et le serveur n'envoie la scène que si un élément la demande.
   */
  vue: 'enveloppe' | 'environnement' | 'les_deux';
  /** Coloration par famille de paroi. Sans effet sur la vue environnement. */
  colorer_parois?: boolean;
  // Pas de `interactif` : même raison que sur le flux.
}

/** Température de la colonne de sol, par profondeur. */
export interface BtSolCardElement extends BaseModuleCardElement {
  type: 'bt_sol';
  /**
   * Signaler que la colonne n'a pas atteint le régime périodique. Défaut
   * vrai : une courbe non convergée n'est pas fausse, elle est incertaine.
   */
  montrer_convergence?: boolean;
}

// ----------------------------------------------------------------
// Données résolues pour un bâtiment (passées au renderer)
// ----------------------------------------------------------------
export interface BuildingAdminData {
  nomEtablissement: string | null;
  usage: string | null;
  adresse: string | null;
  commune: string | null;
  gestionnaire: string | null;
  anneeConstruction: string | null;
  nombreOccupants: string | null;
  surface: string | null;
  photo: string | null;
}

export interface CardBuildingData {
  id: number;
  idSite: string;
  idBatiment: string;
  idSection: string;
  actualValues: Record<string, number | string | null>;
  potentialValues: Record<string, number | string | null>;
  hasPotential: boolean;
  adminData: BuildingAdminData | null;
  actualAdvices: Record<string, string | null>;
  potentialAdvices: Record<string, string | null>;
  actualAlerts: Record<string, string | null>;
  potentialAlerts: Record<string, string | null>;
}

/**
 * Une fiche assemblée : les données du bâtiment, et l'identifiant de son jumeau
 * potentiel.
 *
 * Les deux voyagent ensemble parce que la carte a besoin des deux :
 * `hasPotential` dit s'il existe un jumeau, `batIdPot` dit **lequel** — et sans
 * lui le serveur rend `applicable_a_priori: null`, « on ne sait pas », que la
 * fiche écrit en toutes lettres. Les séparer obligeait chaque appelant à tenir
 * sa propre table d'identifiants.
 */
export interface FicheAssemblee {
  building: CardBuildingData;
  potentialId: number | null;
}

// ----------------------------------------------------------------
// Paramètres disponibles (découverts dynamiquement par le parent)
// ----------------------------------------------------------------
export interface AvailableCardParams {
  noteParameters: string[];
  adviceParameters: string[];
  alertParameters: string[];
}
