import { Component, EventEmitter, Input, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { generateUniqueId } from '../utils/unique-id.util';
import { DatePickerModule } from 'primeng/datepicker';
import { FloatLabelModule } from 'primeng/floatlabel';

@Component({
    selector: 'app-dynamic-combo-calendar',
    template: `<p-floatLabel><p-datepicker
    class="max-w-full"
    [(ngModel)]="data[name]"
    [style]='{ width: "100%" }'
    [showWeek]="true" /><label [for]="name">{{ label }}</label></p-floatLabel>`,
    standalone: true,
    imports: [CommonModule, FormsModule, DatePickerModule, FloatLabelModule],
})
export class ComboCalendarComponent {
    static TYPE = 'combo-calendar';

    @Input() data: any = {};
    @Input() label!: string;
    @Input() icon!: string;
    @Input() name!: string;
    @Input() date: Date = new Date();
    @Output() click = new EventEmitter();

    ngOnChanges() {
        if (!this.name) this.name = generateUniqueId();
        if (this.date) this.date = new Date(this.date);
    }
    ngOnInit() {
        if (!this.name) this.name = generateUniqueId();
        if (this.date) this.date = new Date(this.date);
    }
}
