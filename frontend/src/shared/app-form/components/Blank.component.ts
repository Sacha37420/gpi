import { Component, EventEmitter, Input, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { generateUniqueId } from '../utils/unique-id.util';

@Component({
    selector: 'app-dynamic-blank',
    template: `<div
        [style]="{
            'background-color': '#ccc',
            'border-radius': '5px',
            width: '100%'
        }"
        [style.height]="height"
        (click)="click.emit()"
    ></div>`,
    standalone: true,
    imports: [CommonModule, FormsModule],
})
export class BlankComponent {
    static TYPE = 'blank';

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
