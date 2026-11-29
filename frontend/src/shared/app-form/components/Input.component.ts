import { filter } from 'rxjs';
import { Component, Input, OnChanges, SimpleChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { InputTextModule } from 'primeng/inputtext';
import { FloatLabelModule } from 'primeng/floatlabel';
import { KeyFilterModule } from 'primeng/keyfilter';
import { generateUniqueId } from '../utils/unique-id.util';

@Component({
    selector: 'app-dynamic-input',
    template: `<p-floatLabel>
        <input
            [style]="{ width: '100%' }"
            [placeholder]="placeholder"
            [id]="name"
            [(ngModel)]="data[name]"
            type="text"
            [pKeyFilter]="filter"
            pInputText
        />
        <label [for]="name">{{ label }}</label>
    </p-floatLabel>`,
    standalone: true,
    imports: [
        CommonModule,
        FloatLabelModule,
        InputTextModule,
        FormsModule,
        KeyFilterModule,
    ],
})
export class InputComponent implements OnChanges {
    static TYPE = 'input';

    @Input() data: any = {};
    @Input() name!: string;
    @Input() label: string = this.name;
    @Input() placeholder: string = this.label;
    @Input() filter: RegExp | null | undefined = /[a-zA-Z0-9]/;

    ngOnChanges() {
        if (!this.name) this.name = generateUniqueId();
        if (!this.label) this.label = this.name;
        if (!this.placeholder) this.placeholder = this.label;
    }

    ngAfterViewInit() {
        if (!this.label) this.label = this.name;
        if (!this.placeholder) this.placeholder = this.label;
    }
    ngOnInit() {
        if (!this.label) this.label = this.name;
        if (!this.placeholder) this.placeholder = this.label;
    }
}
