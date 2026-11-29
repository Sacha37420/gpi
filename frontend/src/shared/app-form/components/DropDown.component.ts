import { Component, EventEmitter, Input, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { SelectModule } from 'primeng/select';
import { generateUniqueId } from '../utils/unique-id.util';

@Component({
    selector: 'app-dynamic-dropdown',
    template: `<p-select
        [style]="{ width: '100%','text-align':'left' }"
        [options]="store"
        [optionLabel]="fieldLabel"
        [optionValue]="fieldValue"
        [placeholder]="placeholder"
        (click)="click.emit($event)"
    optionLabel="name"
    placeholder="placeholder" />`,
    standalone: true,
    imports: [CommonModule, FormsModule, SelectModule],
})
export class DropDownComponent {
    static TYPE = 'dropdown';

    @Input() label!: string;
    @Input() icon!: string;
    @Input() name!: string;
    @Input() placeholder!: string;
    @Input() store: any[] = [];
    @Input() fieldLabel: string | undefined;
    @Input() fieldValue: string | undefined;
    @Output() click = new EventEmitter();

    ngOnChanges() {
        if (!this.name) this.name = generateUniqueId();
    }
    ngOnInit() {
        if (!this.name) this.name = generateUniqueId();
    }
}
