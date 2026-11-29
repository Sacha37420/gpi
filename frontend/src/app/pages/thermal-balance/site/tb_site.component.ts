import { Component, ElementRef, OnInit, ViewChild } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { FilterService } from '../../../shared/filter_service';
import { TbSelectionService } from '../tb_selection.service';
import { MeshViewerComponent, ViewerTriangle } from '../../../components/thermal/mesh-viewer/mesh-viewer.component';
import {
  TbFluxSeasonKey, TbLegendComponent, fluxColor, resolveFluxStops,
} from '../../../components/thermal/tb_legend.component';
import {
  TbSiteMapBuilding, TbSiteResultsResponse, ThermalBalanceService,
} from '../../../services/thermal_balance_service';

/**
 * Carte des flux d'un site (transversalité, lot 7) : tous les bâtiments
 * étudiés du site, ramenés par le serveur dans un repère commun, sous une
 * seule légende calculée sur l'ensemble — deux couleurs identiques y disent
 * le même flux, quel que soit le bâtiment.
 *
 * Les bâtiments absents (sans étude, sans résultat, sans altitude, au-delà du
 * plafond…) sont listés à côté avec leur raison : une demi-carte qui ne le dit
 * pas laisserait croire à un site complet. Lecture seule.
 */
@Component({
  standalone: true,
  imports: [CommonModule, FormsModule, MeshViewerComponent, TbLegendComponent],
  templateUrl: './tb_site.component.html',
})
export class TbSiteComponent implements OnInit {
  @ViewChild(MeshViewerComponent) private viewer?: MeshViewerComponent;
  @ViewChild(MeshViewerComponent, { read: ElementRef }) private viewerEl?: ElementRef<HTMLElement>;

  groupId: number | null = null;
  sites: string[] = [];
  idSite: string | null = null;
  loading = false;
  error = '';
  result: TbSiteResultsResponse | null = null;
  season: TbFluxSeasonKey = 'winter';

  vertices: number[][] = [];
  triangles: ViewerTriangle[] = [];
  private adiabatic = new Set<number>();
  private appendage = new Set<number>();
  private fluxStops: { stops: string[]; above: string } | null = null;
  picked: { building: string; group: string | null; area_m2: number; winter: number; summer: number;
            noFlux: boolean } | null = null;

  constructor(
    private api: ThermalBalanceService,
    private filterService: FilterService,
    private selection: TbSelectionService,
  ) {}

  ngOnInit(): void {
    const gid = this.filterService.group_id;
    if (gid <= 0) return;
    this.groupId = gid;
    // Le site choisi ailleurs dans le module est repris, s'il est du même groupe.
    const site = this.selection.groupId === gid ? this.selection.idSite : null;
    this.api.getSites(gid).subscribe({
      next: (data) => {
        this.sites = data.sites.map(s => s.id_site);
        if (site && this.sites.includes(site)) {
          this.onSiteChange(site);
        }
      },
      error: (err) => this.error = err?.error?.error || 'Lecture des sites impossible.',
    });
  }

  onSiteChange(idSite: string | null): void {
    this.idSite = idSite;
    this.result = null;
    this.picked = null;
    this.error = '';
    if (!idSite || this.groupId === null) return;
    this.loading = true;
    this.api.getSiteResults(this.groupId, idSite).subscribe({
      next: (data) => {
        this.loading = false;
        this.result = data;
        this.buildScene();
      },
      error: (err) => {
        this.loading = false;
        this.error = err?.error?.error || 'Lecture de la carte du site impossible.';
      },
    });
  }

  get fluxSeason() {
    return this.result ? this.result.map[this.season] : null;
  }

  private buildScene(): void {
    const map = this.result?.map;
    this.vertices = map?.vertices ?? [];
    this.triangles = (map?.triangles ?? []).map(t => ({ v: [t[0], t[1], t[2]] as [number, number, number] }));
    this.adiabatic = new Set(map?.adiabatic ?? []);
    this.appendage = new Set(map?.appendage ?? []);
    this.fluxStops = null;
  }

  colorFor = (index: number): string => {
    if (this.adiabatic.has(index)) return '--flux-mitoyen';
    if (this.appendage.has(index)) return '--flux-appendice';
    const season = this.fluxSeason;
    const host = this.viewerEl?.nativeElement;
    if (!season || !host) return '--flux-context';
    this.fluxStops ??= resolveFluxStops(host, this.season);
    return fluxColor(season.values[index] ?? 0, season.scale, this.fluxStops.stops, this.fluxStops.above);
  };

  setSeason(season: TbFluxSeasonKey): void {
    if (season === this.season) return;
    this.season = season;
    this.fluxStops = null;
    this.viewer?.repaint();
  }

  private buildingOf(index: number): TbSiteMapBuilding | undefined {
    return this.result?.map.buildings.find(b => index >= b.first_triangle && index < b.first_triangle + b.triangles);
  }

  onTriangleClick(index: number): void {
    const map = this.result?.map;
    const building = this.buildingOf(index);
    if (!map || !building) {
      this.picked = null;
      return;
    }
    this.picked = {
      building: building.id_batiment,
      group: map.groups[index] ?? null,
      area_m2: map.area_m2[index],
      winter: map.winter.values[index],
      summer: map.summer.values[index],
      noFlux: this.adiabatic.has(index) || this.appendage.has(index),
    };
  }
}
