import { Component, EventEmitter, Input, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { generateUniqueId } from '../utils/unique-id.util';
import { ToggleSwitchModule } from 'primeng/toggleswitch';

@Component({
    selector: 'app-dynamic-switch',
    template: `<p-toggleswitch [(ngModel)]="data[name]" />`,
    standalone: true,
    imports: [CommonModule, FormsModule, ToggleSwitchModule],
})
export class SwitchComponent {
    static TYPE = 'switch';

    @Input() data: any = {};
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
