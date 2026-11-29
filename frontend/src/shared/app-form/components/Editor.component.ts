import { Component, EventEmitter, Input, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { EditorModule } from 'primeng/editor';
import { generateUniqueId } from '../utils/unique-id.util';

@Component({
    selector: 'app-dynamic-editor',
    template: `<p-editor [(ngModel)]="data[name]" [style]="{ height: '320px' }" />`,
    standalone: true,
    imports: [CommonModule, FormsModule, EditorModule],
})
export class EditorComponent {
    static TYPE = 'editor';

    @Input() data: any = {};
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
