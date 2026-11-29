import { Component, EventEmitter, Input, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { CheckboxModule } from 'primeng/checkbox';
import { generateUniqueId } from '../utils/unique-id.util';

@Component({
    selector: 'app-dynamic-checkbox',
    template: `<div *ngIf="orientation==='vertical'" class="flex flex-column gap-3">
    <div *ngFor="let category of store" class="field-checkbox">
    <p-checkbox
        [(ngModel)]="data[name]"
        name="group"
        [value]="category" />
        <label [for]="category.key" class="ml-2">
            {{ category.name }}
        </label>
    </div>
</div><div *ngIf="orientation==='horizontal'" class="flex gap-3">
    <div *ngFor="let category of store" class="field-checkbox">
    <p-checkbox
        [(ngModel)]="data[name]"
        name="group"
        [value]="category" />
        <label [for]="category.key" class="ml-2">
            {{ category.name }}
        </label>
    </div>
</div>`,
    standalone: true,
    imports: [CommonModule, FormsModule, CheckboxModule],
})
export class CheckboxComponent {
    static TYPE = 'checkbox';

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
