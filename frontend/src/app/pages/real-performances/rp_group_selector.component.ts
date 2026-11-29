import { Component, OnInit, Output, EventEmitter } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { GroupService } from '../../services/group_service';
import { FilterService } from '../../shared/filter_service';
import { Group } from '../../components/groupEntities';

@Component({
  selector: 'app-rp-group-selector',
  standalone: true,
  imports: [CommonModule, FormsModule],
  template: `
    <div class="flex items-center gap-2 mb-4 p-3 bg-gray-50 border border-gray-200 rounded">
      <label class="text-sm font-medium text-gray-700 whitespace-nowrap">Groupe :</label>
      <select [(ngModel)]="selectedGroupId" (ngModelChange)="onGroupChange($event)"
              class="p-inputtext text-sm flex-1 max-w-xs">
        <option [ngValue]="null" disabled>— sélectionner —</option>
        <option *ngFor="let g of groups" [ngValue]="g.id">{{ g.name }}</option>
      </select>
      <span *ngIf="isLoading" class="text-gray-400 text-xs">Chargement…</span>
    </div>
  `,
})
export class RpGroupSelectorComponent implements OnInit {
  @Output() groupChanged = new EventEmitter<number>();

  groups: Group[] = [];
  selectedGroupId: number | null = null;
  isLoading = false;

  constructor(
    private groupService: GroupService,
    private filterService: FilterService,
  ) {}

  ngOnInit(): void {
    const gid = this.filterService.group_id;
    this.selectedGroupId = gid > 0 ? gid : null;
    this.isLoading = true;
    this.groupService.getAccessibleGroups().subscribe({
      next: groups => {
        this.groups = groups;
        this.isLoading = false;
        // Un parc retenu d'une navigation précédente peut ne pas être accessible :
        // le garder ferait travailler la page sur un parc absent de la liste.
        if (this.selectedGroupId !== null && !groups.some(g => g.id === this.selectedGroupId)) {
          this.selectedGroupId = null;
          this.filterService.group_id = -1;
        }
      },
      error: () => { this.isLoading = false; },
    });
  }

  onGroupChange(groupId: number): void {
    this.filterService.group_id = groupId;
    this.groupChanged.emit(groupId);
  }
}
