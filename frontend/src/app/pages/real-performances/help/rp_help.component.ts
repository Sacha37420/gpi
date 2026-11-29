import { Component } from '@angular/core';
import { CommonModule } from '@angular/common';
import { GroupKindSelectorComponent } from '../../../shared/group-kind-selector/group-kind-selector.component';
import { ReservedNamesComponent } from '../../../shared/reserved-names/reserved-names.component';

@Component({
  standalone: true,
  imports: [CommonModule, GroupKindSelectorComponent, ReservedNamesComponent],
  templateUrl: './rp_help.component.html',
})
export class RpHelpComponent {
  onGroupChanged(_groupId: number): void {}
  onKindChanged(_kindId: number): void {}
  onFiltersChanged(): void {}
}
