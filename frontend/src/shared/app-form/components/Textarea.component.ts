import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { TextareaModule } from 'primeng/textarea';
import { FloatLabelModule } from 'primeng/floatlabel';
import { generateUniqueId } from '../utils/unique-id.util';

@Component({
    selector: 'app-dynamic-input',
    template: `<p-floatLabel>
        <textarea
            [style]="{ width: '100%' }"
            [placeholder]="name"
            [id]="name"
            [rows]="rows"
            [cols]="cols"
            [(ngModel)]="data[name]"
            pInputTextarea
        ></textarea>
        <label [for]="name">{{ name }}</label>
    </p-floatLabel>`,
    standalone: true,
    imports: [CommonModule, FormsModule, FloatLabelModule, TextareaModule],
})
export class TextComponent {
    static TYPE = 'textarea';

    @Input() data: any = {};
    @Input() label!: string;
    @Input() placeholder!: string;
    @Input() name!: string;
    @Input() rows: number = 5;
    @Input() cols: number = 30;

    ngOnChanges() {
        if (!this.name) this.name = generateUniqueId();
        if (!this.label) this.label = this.name;
        if (!this.placeholder) this.placeholder = this.label;
    }
}
