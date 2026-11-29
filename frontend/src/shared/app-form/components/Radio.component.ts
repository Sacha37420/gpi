import { Component, EventEmitter, Input, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { RadioButtonModule } from 'primeng/radiobutton';
import { generateUniqueId } from '../utils/unique-id.util';

@Component({
    selector: 'app-dynamic-radio',
    template: `<div *ngIf="orientation==='vertical'" class="flex flex-column gap-3">
    <div *ngFor="let category of store" class="field-checkbox">
        <p-radioButton
            [inputId]="category.key"
            name="category"
            [value]="category"
            [(ngModel)]="data[name]" />
        <label [for]="category.key" class="ml-2">
            {{ category.name }}
        </label>
    </div>
</div><div *ngIf="orientation==='horizontal'" class="flex gap-3">
    <div *ngFor="let category of store" class="field-checkbox">
        <p-radioButton
            [inputId]="category.key"
            name="category"
            [value]="category"
            [(ngModel)]="data[name]" />
        <label [for]="category.key" class="ml-2">
            {{ category.name }}
        </label>
    </div>
</div>`,
    standalone: true,
    imports: [CommonModule, FormsModule, RadioButtonModule],
})
export class RadioComponent {
    static TYPE = 'radio';

    @Input() store: any[] = [];
    @Input() data: any = {};
    @Input() label!: string;
    @Input() icon!: string;
    @Input() name!: string;
    @Input() orientation: string = 'vertical';
    @Output() click = new EventEmitter();

    ngOnChanges() {
        if (!this.name) this.name = generateUniqueId();
    }
    ngOnInit() {
        if (!this.name) this.name = generateUniqueId();
    }
}
