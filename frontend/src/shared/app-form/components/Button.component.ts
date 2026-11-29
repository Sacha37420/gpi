import { Component, EventEmitter, Input, Output } from '@angular/core';
import { ButtonModule } from 'primeng/button';
import { CommonModule } from '@angular/common';
import { generateUniqueId } from '../utils/unique-id.util';

@Component({
    selector: 'app-dynamic-button',
    template: `<button
        [style]="{ width: '100%' }"
        pButton
        [label]="label"
        [icon]="icon"
        (click)="click.emit()"
    ></button>`,
    standalone: true,
    imports: [CommonModule, ButtonModule],
})
export class ButtonComponent {
    static TYPE = 'button';

    @Input() label!: string;
    @Input() icon!: string;
    @Input() name!: string;
    @Output() click = new EventEmitter();

    ngOnChanges() {
        if (!this.name) this.name = generateUniqueId();
    }
    ngOnInit() {
        if (!this.name) this.name = generateUniqueId();
    }
}
