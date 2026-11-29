import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';
// Import de types seulement.
import type { TbFluxScale } from '../../services/thermal_balance_service';

export type TbFluxSeasonKey = 'winter' | 'summer';

/** Préfixe des variables de palette de chaque bascule (tb-theme.scss). */
export const FLUX_PALETTE: Record<TbFluxSeasonKey, string> = { winter: '--flux-w-', summer: '--flux-s-' };

/** Arrêts du dégradé (variables `--flux-X-0` à `--flux-X-4`) ; la variable
 *  d'indice 5 est la couleur « au-delà », hors dégradé. */
export const FLUX_STOPS = 5;

/** Arrêts du dégradé et couleur « au-delà », résolus sur un élément qui porte
 *  `.tb-theme` — donc dans le thème (clair ou sombre) en vigueur à l'appel. */
export function resolveFluxStops(el: Element, season: TbFluxSeasonKey): { stops: string[]; above: string } {
  const style = getComputedStyle(el);
  const prefix = FLUX_PALETTE[season];
  const stops = Array.from({ length: FLUX_STOPS }, (_v, i) => style.getPropertyValue(`${prefix}${i}`).trim());
  return { stops, above: style.getPropertyValue(`${prefix}${FLUX_STOPS}`).trim() };
}

function channel(hex: string, i: number): number {
  return parseInt(hex.slice(1 + 2 * i, 3 + 2 * i), 16);
}

/** Interpolation linéaire entre deux couleurs "#rrggbb". */
export function lerpHex(a: string, b: string, t: number): string {
  const mix = (i: number) => Math.round(channel(a, i) + (channel(b, i) - channel(a, i)) * t);
  return `#${[0, 1, 2].map(i => mix(i).toString(16).padStart(2, '0')).join('')}`;
}

/** Couleur **continue** d'une valeur (lot 10) : interpolée le long des arrêts
 *  de la palette entre 0 et la borne haute — le même trajet, par morceaux,
 *  que le `linear-gradient` de la légende. Une valeur au-delà de la borne
 *  garde sa couleur propre, distincte : l'échelle ne cache rien (lot 6). */
export function fluxColor(value: number, scale: TbFluxScale, stops: string[], above: string): string {
  if (scale.high === null || scale.high <= 0) return stops[0];
  if (value > scale.high) return above;
  const t = Math.max(0, Math.min(1, value / scale.high)) * (stops.length - 1);
  const i = Math.min(stops.length - 2, Math.floor(t));
  return lerpHex(stops[i], stops[i + 1], t - i);
}

/**
 * Légende de la vue des flux par triangle (page Calcul, lot 6 ; dégradé
 * continu au lot 10) : saison et période, unité, la barre de dégradé avec ses
 * bornes, la couleur « au-delà », les mitoyens, et les valeurs réelles.
 *
 * Les bornes viennent du serveur (`calculation.flux_scale`) : de 0 — le bout
 * pâle veut dire « presque rien » — au quantile à 98 % pondéré par l'aire,
 * arrondi à un nombre rond. Le maximum réel est dit, et ce qui dépasse la
 * borne garde une couleur propre : rien n'est caché par l'échelle.
 *
 * Couleurs lues sur les variables de `.tb-theme` (thème clair et sombre),
 * que l'hôte porte lui-même, comme `mesh-viewer`.
 */
@Component({
  selector: 'app-tb-legend',
  standalone: true,
  imports: [CommonModule],
  host: { class: 'tb-theme block text-xs' },
  template: `
    <div class="font-semibold text-sm mb-1">{{ title }}</div>
    <div class="text-gray-500 mb-2">
      {{ period }}<span *ngIf="hours !== null"> — {{ hours }} h</span> · {{ unit }} de paroi
    </div>

    <ng-container *ngIf="scale.high !== null; else flat">
      <div style="max-width: 14rem">
        <div class="h-4 rounded-sm border border-gray-300" [style.background]="gradient"></div>
        <div class="flex justify-between font-mono mt-0.5">
          <span>0</span>
          <span>{{ fmt(scale.high / 2) }}</span>
          <span>{{ fmt(scale.high) }}</span>
        </div>
      </div>
      <div class="flex items-center gap-2 mt-1">
        <span class="inline-block w-6 h-4 rounded-sm border border-gray-300" [style.background]="aboveColor"></span>
        <span class="font-mono">&gt; {{ fmt(scale.high) }}</span>
        <span class="text-gray-500">({{ scale.above }} triangle{{ scale.above > 1 ? 's' : '' }},
          {{ scale.above_area_m2 | number:'1.0-1' }} m²)</span>
      </div>
    </ng-container>
    <ng-template #flat>
      <div class="flex items-center gap-2 mb-0.5">
        <span class="inline-block w-6 h-4 rounded-sm border border-gray-300" [style.background]="flatColor"></span>
        <span>flux nul partout{{ hours === 0 ? ' : la série ne couvre pas cette saison' : '' }}</span>
      </div>
    </ng-template>

    <div *ngIf="adiabaticCount > 0" class="flex items-center gap-2 mt-1">
      <span class="inline-block w-6 h-4 rounded-sm border border-gray-300" style="background: var(--flux-mitoyen)"></span>
      <span>mur mitoyen : adiabatique, aucun flux calculé ({{ adiabaticCount }} triangles)</span>
    </div>
    <div *ngIf="appendageCount > 0" class="flex items-center gap-2 mt-1">
      <span class="inline-block w-6 h-4 rounded-sm border border-gray-300" style="background: var(--flux-appendice)"></span>
      <span>appendice — hors enveloppe : aucun échange avec l'air ({{ appendageCount }} triangles)</span>
    </div>
    <div class="flex items-center gap-2 mt-1">
      <span class="inline-block w-6 h-4 rounded-sm border border-gray-300" style="background: var(--flux-context)"></span>
      <span>environnement (obstacles, non calculés)</span>
    </div>

    <div *ngIf="scale.max !== null" class="text-gray-500 mt-2">
      Valeurs réelles : de {{ fmt(scale.min) }} à {{ fmt(scale.max) }} {{ unit }}.
      Dégradé de 0 à {{ fmt(scale.high) }} : {{ scale.quantile * 100 | number:'1.0-0' }} % de la surface
      (hors mitoyens et appendices) est en deçà, arrondi à un nombre rond.
    </div>
  `,
})
export class TbLegendComponent {
  @Input({ required: true }) scale!: TbFluxScale;
  @Input() season: TbFluxSeasonKey = 'winter';
  @Input() unit = 'kWh/m²';
  @Input() hours: number | null = null;
  /** Bornes de la saison, (mois, jour), telles que le calcul les a appliquées. */
  @Input() seasonBounds: [[number, number], [number, number]] | null = null;
  @Input() adiabaticCount = 0;
  /** Lot 12 — triangles d'appendice (hors volume chauffé, D24). */
  @Input() appendageCount = 0;

  get title(): string {
    return this.season === 'winter' ? 'Flux sortant en hiver' : 'Flux entrant en été';
  }

  get period(): string {
    const b = this.seasonBounds;
    if (!b) return this.season === 'winter' ? 'hiver' : 'été';
    const day = ([m, d]: [number, number]) =>
      new Date(2001, m - 1, d).toLocaleDateString('fr-FR', { day: 'numeric', month: 'short' });
    return `du ${day(b[0])} au ${day(b[1])}`;
  }

  /** La barre : le même trajet de couleurs, par morceaux égaux, que `fluxColor`. */
  get gradient(): string {
    const prefix = FLUX_PALETTE[this.season];
    const vars = Array.from({ length: FLUX_STOPS }, (_v, i) => `var(${prefix}${i})`).join(', ');
    return `linear-gradient(to right, ${vars})`;
  }

  get aboveColor(): string {
    return `var(${FLUX_PALETTE[this.season]}${FLUX_STOPS})`;
  }

  get flatColor(): string {
    return `var(${FLUX_PALETTE[this.season]}0)`;
  }

  fmt(value: number | null): string {
    if (value === null || value === undefined) return '—';
    return value.toLocaleString('fr-FR', { maximumFractionDigits: Math.abs(value) < 10 ? 2 : 1 });
  }
}
