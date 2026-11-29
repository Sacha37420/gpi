// Types du module « Bilan thermique », repris de `frontend/src/app/core/building.types.ts`
// du dépôt bilan-thermique. Élagués au lot 7 : ne restent que les types de la
// scène d'environnement, seuls importés (`env-scene`, pages Environnement et
// Calcul, `thermal_balance_service.ts`). Ceux des fonctions non reprises —
// façades sur photos de rue, recherche de bâtiment, volets pilotés, bâtiment et
// tâche du module d'origine — sont retirés ; les pages Bâtiment, Météo et Calcul
// ont leurs propres types dans `thermal_balance_service.ts`.

export interface SimpleTriangle {
  v: [number, number, number];
}

export interface SimpleEnvelope {
  vertices: number[][];
  triangles: SimpleTriangle[];
}

/** Lot AH — objet d'un environnement généré : bâtiment, arbre/massif ou
 * terrain, avec son propre maillage (repère de l'environnement). */
export type EnvObjectKind = 'building' | 'vegetation' | 'terrain';
export type EnvObjectStatus = 'active' | 'removed' | 'studied';

export interface EnvironmentObject {
  id: number;
  kind: EnvObjectKind;
  status: EnvObjectStatus;
  /** 'bdtopo+lidar' | 'bdtopo' | 'lidar' | 'osm' | … */
  origin: string;
  label: string;
  reason: string | null;
  building_id: number | null;
  info: Record<string, unknown>;
  footprint: number[][][] | null;
  vertices: number[][];
  triangles: { v: [number, number, number]; group?: string; boundary?: string }[];
  k: number | null;
}

export interface EnvironmentGeneration {
  source?: 'lidar' | 'legacy';
  radius_m?: number;
  lidar?: { tiles?: string[]; acquisition?: string[]; classification?: string[] };
  stats?: Record<string, unknown>;
  warnings?: string[];
  /** Horodatage ISO de la génération : distingue deux générations d'une même étude. */
  generated_at?: string;
  /** pyabcd — point moyen de l'étude au lancement, devenu l'origine du repère. */
  center?: { latitude: number; longitude: number };
  include_vegetation?: boolean;
  include_terrain?: boolean;
  /** pyabcd — motif « à revoir » levé par cette génération, s'il y en avait un. */
  review_cleared?: string | null;
}

/** pyabcd, D2 — bâtiment étudié proposé et ses accolés (`scene_objects.propose_selection`). */
export interface SelectionProposal {
  object_ids: number[];
  seed_id: number | null;
  /** 'contains' : l'emprise contient le point moyen ; 'nearest' : la plus proche,
   * à `seed_distance_m` ; 'none' : rien à moins de `nearest_max_m`. */
  mode: 'contains' | 'nearest' | 'none';
  seed_distance_m: number | null;
  /** Vrai si la propagation s'est arrêtée au plafond, des accolés laissés de côté. */
  capped: boolean;
  left_out_ids: number[];
  max_objects: number;
  tolerance_m: number;
  nearest_max_m: number;
}

export interface EnvironmentMesh {
  id: number;
  name: string;
  description: string;
  envelope: SimpleEnvelope;
  georef_lat: number | null;
  georef_lon: number | null;
  georef_north_offset_deg: number;
  georef_ground_z: number | null;
  objects: EnvironmentObject[];
  generation: EnvironmentGeneration;
  /** id d'objet → bâtiment étudié qui en est issu (null s'il a été supprimé). */
  studied_buildings: Record<string, { id: number; name: string } | null>;
  /** Lot AI — texture : u = u[0]·x + u[1]·y + u[2], idem v ; null si indisponible. */
  ortho: { u: [number, number, number]; v: [number, number, number]; url: string } | null;
  /** pyabcd — proposition D2, recalculée à chaque lecture. Absente dans le module d'origine. */
  proposal?: SelectionProposal;
  /** pyabcd — taille de l'enveloppe d'occlusion, qui n'est pas renvoyée (`envelope` est vide). */
  envelope_triangles?: number;
  created_at: string;
  updated_at: string;
}
