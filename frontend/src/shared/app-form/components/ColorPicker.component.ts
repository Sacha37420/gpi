import { Component, EventEmitter, Input, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { generateUniqueId } from '../utils/unique-id.util';
import { ColorPickerDirective } from 'ngx-color-picker';

@Component({
    selector: 'app-dynamic-color-picker',
    template: `<input
        [(colorPicker)]="data[name]"
        [style.background]="data[name]"
        [style.width]="'100%'"
        [style.border]="'1px solid #ccc'"
    />`,
    standalone: true,
    imports: [CommonModule, FormsModule, ColorPickerDirective],
})
export class ColorPickerComponent {
    static TYPE = 'color-picker';

    @Input() data: any = {};
    @Input() label!: string;
    @Input() icon!: string;
    @Input() name!: string;
    @Input() height: string = '40px';
    @Output() click = new EventEmitter();

    ngOnChanges() {
        if (!this.name) this.name = generateUniqueId();
    }
    ngOnInit() {
        if (!this.name) this.name = generateUniqueId();
    }
}
