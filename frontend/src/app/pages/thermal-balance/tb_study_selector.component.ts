import { Component, EventEmitter, OnInit, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { FilterService } from '../../shared/filter_service';
import { RpGroupSelectorComponent } from '../real-performances/rp_group_selector.component';
import {
  TbCoordinates, TbOpenResponse, TbSite, TbSiteBuilding, TbWarning, ThermalBalanceService,
} from '../../services/thermal_balance_service';
import { TbSelectionService } from './tb_selection.service';

/**
 * Sélecteur groupe → site → bâtiment, en tête de chacune des quatre pages du
 * module, avec le résumé de la sélection : point moyen, lignes utilisées,
 * état de l'étude.
 *
 * Le résumé vit ici et non dans une page : chaque page l'affiche au même
 * endroit, et la page Environnement (lot 2) n'aura rien à déplacer.
 *
 * Choisir un bâtiment **ouvre** son étude quand l'utilisateur peut écrire
 * (`can_write`, rendu par le backend) : elle est créée si besoin, puis
 * resynchronisée. Sinon, rien n'est écrit, et le résumé est celui de la liste —
 * point moyen calculé à la volée, étude telle qu'enregistrée, ou « aucune
 * étude ». Revenir sur une page rouvre l'étude : c'est ce qui rattrape les
 * lignes modifiées entre-temps, et une ouverture sans changement n'écrit rien.
 */
@Component({
  selector: 'app-tb-study-selector',
  standalone: true,
  imports: [CommonModule, FormsModule, RpGroupSelectorComponent],
  templateUrl: './tb_study_selector.component.html',
})
export class TbStudySelectorComponent implements OnInit {
  /** Émis à chaque ouverture réussie d'une étude. */
  @Output() studyOpened = new EventEmitter<TbOpenResponse>();

  groupId: number | null = null;
  sites: TbSite[] = [];
  canWrite = false;
  rowsWithoutKey = 0;
  loadingSites = false;
  sitesError = '';

  idSite: string | null = null;
  idBatiment: string | null = null;
  opening = false;
  openError = '';

  constructor(
    private api: ThermalBalanceService,
    private filterService: FilterService,
    public selection: TbSelectionService,
  ) {}

  ngOnInit(): void {
    const gid = this.filterService.group_id;
    if (gid <= 0) return;
    this.groupId = gid;
    if (this.selection.groupId !== gid) {
      this.selection.reset(gid);
    }
    this.idSite = this.selection.idSite;
    this.idBatiment = this.selection.idBatiment;
    this.loadSites(true);
  }

  onGroupChanged(groupId: number): void {
    this.groupId = groupId;
    this.selection.reset(groupId);
    this.idSite = null;
    this.idBatiment = null;
    this.openError = '';
    this.loadSites(false);
  }

  onSiteChange(idSite: string | null): void {
    this.idSite = idSite;
    this.selection.idSite = idSite;
    this.selection.idBatiment = null;
    this.selection.opened.set(null);
    this.selection.consulted.set(null);
    this.idBatiment = null;
    this.openError = '';
    const buildings = this.buildings;
    if (buildings.length === 1) {
      this.idBatiment = buildings[0].id_batiment;
      this.onBuildingChange(this.idBatiment);
    }
  }

  onBuildingChange(idBatiment: string | null): void {
    this.idBatiment = idBatiment;
    this.selection.idBatiment = idBatiment;
    this.selection.opened.set(null);
    this.openError = '';
    this.publishConsulted();
    if (idBatiment && this.canWrite) {
      this.open();
    }
  }

  /** Sans droit d'écrire, rien n'est ouvert : l'étude existante du bâtiment
   *  choisi est seulement désignée, pour une page consultable (Calcul, lot 6). */
  private publishConsulted(): void {
    this.selection.consulted.set(!this.canWrite ? this.building?.study?.id ?? null : null);
  }

  /** Bâtiments du site choisi. */
  get buildings(): TbSiteBuilding[] {
    return this.sites.find(s => s.id_site === this.idSite)?.buildings ?? [];
  }

  /** Le bâtiment choisi, tel que le décrit la liste. */
  get building(): TbSiteBuilding | null {
    return this.buildings.find(b => b.id_batiment === this.idBatiment) ?? null;
  }

  /** L'étude ouverte, si elle correspond encore à la sélection affichée. */
  get opened(): TbOpenResponse | null {
    const opened = this.selection.opened();
    if (!opened || opened.building.id_site !== this.idSite || opened.building.id_batiment !== this.idBatiment) {
      return null;
    }
    return opened;
  }

  /** Point moyen affiché : celui de l'ouverture, à défaut celui de la liste. */
  get coordinates(): TbCoordinates | null {
    return this.opened?.building.coordinates ?? this.building?.coordinates ?? null;
  }

  get warnings(): TbWarning[] {
    return this.opened?.building.warnings ?? this.building?.warnings ?? [];
  }

  get rows(): number {
    return this.opened?.building.rows ?? this.building?.rows ?? 0;
  }

  open(): void {
    if (!this.groupId || !this.idSite || !this.idBatiment) return;
    const [groupId, idSite, idBatiment] = [this.groupId, this.idSite, this.idBatiment];
    this.opening = true;
    this.openError = '';
    this.api.openStudy(groupId, idSite, idBatiment).subscribe({
      next: res => {
        this.opening = false;
        // La sélection a pu changer pendant l'appel : une réponse en retard ne
        // doit pas s'afficher sous un autre bâtiment.
        if (idSite !== this.idSite || idBatiment !== this.idBatiment) return;
        this.selection.opened.set(res);
        this.studyOpened.emit(res);
      },
      error: err => {
        this.opening = false;
        this.openError = err?.error?.error ?? "L'étude n'a pas pu être ouverte.";
      },
    });
  }

  private loadSites(reopen: boolean): void {
    if (!this.groupId) return;
    this.loadingSites = true;
    this.sitesError = '';
    this.api.getSites(this.groupId).subscribe({
      next: res => {
        this.loadingSites = false;
        this.sites = res.sites;
        this.canWrite = res.can_write;
        this.rowsWithoutKey = res.rows_without_key;
        // Une sélection mémorisée qui n'existe plus dans le groupe est oubliée.
        if (this.idSite && !this.sites.some(s => s.id_site === this.idSite)) {
          this.selection.reset(this.groupId);
          this.idSite = null;
          this.idBatiment = null;
        } else if (this.idBatiment && !this.building) {
          this.selection.idBatiment = null;
          this.selection.opened.set(null);
          this.idBatiment = null;
        }
        this.publishConsulted();
        if (reopen && this.idBatiment && this.canWrite) {
          this.open();
        }
      },
      error: err => {
        this.loadingSites = false;
        this.sites = [];
        this.sitesError = err?.error?.error ?? 'Les bâtiments du groupe n\'ont pas pu être lus.';
      },
    });
  }
}
