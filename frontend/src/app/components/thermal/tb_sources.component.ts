import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';
// Import de types seulement.
import type { EnvironmentMesh } from './building.types';

/**
 * Mentions de source des données du module « Bilan thermique » (lot 7).
 *
 * Une seule formulation pour chaque source, reprise là où la donnée s'affiche
 * (scène de l'environnement, météo, résultats) et dans l'aide. Ce qui est
 * cité est ce que le code interroge réellement :
 *
 * - repli (`services.legacy_objects`) : bâtiments BD TOPO (WFS de la
 *   Géoplateforme), OpenStreetMap (Overpass) si la BD TOPO ne répond pas ou
 *   ne connaît aucun bâtiment, végétation BD TOPO et OpenStreetMap, altitude
 *   RGE ALTI (repli Open-Meteo Elevation, Copernicus DEM) ;
 * - LiDAR (`services.lidar_objects`) : nuage LiDAR HD, emprises BD TOPO,
 *   CoSIA pour l'essence des arbres, orthophotos RVB et infrarouge pour
 *   l'albédo ;
 * - orthophoto drapée sur la scène (`tb_orthophoto`), sur les deux chemins ;
 * - météo : PVGIS TMY (JRC) ou Open-Meteo Archive (réanalyse ERA5).
 */
export type TbSourceKey =
  | 'ign-bdtopo' | 'ign-lidar' | 'ign-rgealti' | 'ign-ortho' | 'ign-cosia'
  | 'osm' | 'open-meteo-elevation' | 'pvgis' | 'open-meteo-archive';

export const TB_SOURCES: Record<TbSourceKey, string> = {
  'ign-bdtopo': 'BD TOPO® — IGN, Licence Ouverte Etalab 2.0',
  'ign-lidar': 'LiDAR HD — IGN, Licence Ouverte Etalab 2.0',
  'ign-rgealti': 'RGE ALTI® — IGN, Licence Ouverte Etalab 2.0',
  'ign-ortho': 'Orthophotographies — IGN, Licence Ouverte Etalab 2.0',
  'ign-cosia': 'CoSIA (couverture du sol par IA) — IGN, Licence Ouverte Etalab 2.0',
  'osm': '© les contributeurs d\'OpenStreetMap, licence ODbL',
  'open-meteo-elevation': 'Open-Meteo, CC BY 4.0 — altitudes Copernicus DEM GLO-90',
  'pvgis': 'PVGIS — © Union européenne, Commission européenne, Centre commun de recherche (JRC)',
  'open-meteo-archive': 'Open-Meteo, CC BY 4.0 — réanalyse ERA5 (Copernicus Climate Change Service, ECMWF)',
};

/** Sources de la scène d'environnement, d'après ce qu'elle porte réellement. */
export function envSourceKeys(env: EnvironmentMesh | null | undefined): TbSourceKey[] {
  if (!env) return [];
  const keys = new Set<TbSourceKey>();
  if (env.generation?.source === 'lidar') {
    keys.add('ign-lidar');
    keys.add('ign-ortho');  // albédo du sol et des toits
  }
  for (const obj of env.objects ?? []) {
    switch (obj.origin) {
      case 'bdtopo':
      case 'bdtopo+lidar':
        keys.add('ign-bdtopo');
        break;
      case 'osm':
        keys.add('osm');
        break;
      case 'bdtopo-osm':  // végétation du repli
        keys.add('ign-bdtopo');
        keys.add('osm');
        break;
      case 'ign':  // terrain du repli
        keys.add('ign-rgealti');
        break;
      case 'open-meteo':
        keys.add('open-meteo-elevation');
        break;
    }
    if (obj.kind === 'vegetation' && typeof obj.info?.['essence'] === 'string') {
      keys.add('ign-cosia');
    }
  }
  if (env.ortho) keys.add('ign-ortho');
  const order = Object.keys(TB_SOURCES) as TbSourceKey[];
  return order.filter(k => keys.has(k));
}

/** Source d'une série météo, d'après son identifiant (`weather.SOURCE_*`). */
export function weatherSourceKeys(source: string | null | undefined): TbSourceKey[] {
  if (source === 'pvgis-tmy') return ['pvgis'];
  if (source === 'open-meteo-archive') return ['open-meteo-archive'];
  return [];
}

/** Ligne « Sources : … » sous une donnée affichée. */
@Component({
  selector: 'app-tb-sources',
  standalone: true,
  imports: [CommonModule],
  host: { class: 'block text-xs text-gray-500' },
  template: `
    <ng-container *ngIf="keys.length">
      {{ label }} :
      <span *ngFor="let k of keys; let last = last">{{ text(k) }}{{ last ? '.' : ' ; ' }}</span>
    </ng-container>
  `,
})
export class TbSourcesComponent {
  @Input() keys: TbSourceKey[] = [];
  @Input() label = 'Sources';

  text(key: TbSourceKey): string {
    return TB_SOURCES[key] ?? key;
  }
}
