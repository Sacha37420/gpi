import { Component, Input, OnChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { ChipModule } from 'primeng/chip';
import { InputTextModule } from 'primeng/inputtext';
import { FloatLabelModule } from 'primeng/floatlabel';
import { generateUniqueId } from '../utils/unique-id.util';

/**
 * PrimeNG a retiré `p-chips` (saisie multi-valeurs) en v18+. On reconstitue le
 * même comportement (texte + Entrée pour ajouter, croix pour retirer) avec un
 * champ texte + une liste de `p-chip` (composant d'affichage conservé en v21).
 */
@Component({
    selector: 'app-dynamic-chip',
    template: `<p-floatLabel>
    <div [id]="name" class="chip-input" style="display:flex; flex-wrap:wrap; gap:0.5rem; align-items:center; width:100%;">
        <p-chip
            *ngFor="let value of data[name]; let i = index"
            [label]="value"
            [removable]="true"
            (onRemove)="removeChip(i)"
        />
        <input
            type="text"
            pInputText
            [placeholder]="placeholder"
            [(ngModel)]="pendingValue"
            (keydown.enter)="addChip($event)"
            style="flex:1; min-width:8rem; border:none; box-shadow:none;"
        />
    </div>
    <label [for]="name">{{ label }}</label>
</p-floatLabel>`,
    standalone: true,
    imports: [CommonModule, FloatLabelModule, ChipModule, InputTextModule, FormsModule],
})
export class ChipComponent implements OnChanges {
    static TYPE = 'chip';

    @Input() data: any = {};
    @Input() name!: string;
    @Input() label: string = this.name;
    @Input() placeholder: string = this.label;

    pendingValue: string = '';

    ngOnChanges() {
        if (!this.name) this.name = generateUniqueId();
        if (!this.label) this.label = this.name;
        if (!this.placeholder) this.placeholder = this.label;
        if (!Array.isArray(this.data[this.name])) this.data[this.name] = [];
    }

    ngAfterViewInit() {
        if (!this.name) this.name = generateUniqueId();
        if (!this.label) this.label = this.name;
        if (!this.placeholder) this.placeholder = this.label;
    }
    ngOnInit() {
        if (!this.name) this.name = generateUniqueId();
        if (!this.label) this.label = this.name;
        if (!this.placeholder) this.placeholder = this.label;
        if (!Array.isArray(this.data[this.name])) this.data[this.name] = [];
    }

    addChip(event: Event) {
        event.preventDefault();
        const value = this.pendingValue.trim();
        if (!value) return;
        if (!Array.isArray(this.data[this.name])) this.data[this.name] = [];
        this.data[this.name].push(value);
        this.pendingValue = '';
    }

    removeChip(index: number) {
        this.data[this.name].splice(index, 1);
    }
}
