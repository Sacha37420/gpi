import { Component, EventEmitter, Input, Output } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { generateUniqueId } from '../utils/unique-id.util';
import { DatePickerModule } from 'primeng/datepicker';

@Component({
    selector: 'app-dynamic-calendar',
    template: `<p-datepicker
    class="max-w-full"
    [(ngModel)]="data[name]"
    [inline]="true"
    [showWeek]="true" />`,
    standalone: true,
    imports: [CommonModule, FormsModule, DatePickerModule],
})
export class CalendarComponent {
    static TYPE = 'calendar';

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
