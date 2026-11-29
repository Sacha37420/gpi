import { ChangeDetectorRef, Component, Input, AfterViewInit, ViewChildren, QueryList, Output, EventEmitter } from '@angular/core';
import { CommonModule } from '@angular/common';
import { DynamicComponentDirective } from './dynamic-component.directive';
import { ButtonModule } from 'primeng/button';
import { SelectModule } from 'primeng/select';
import { DYNAMIC_COMPONENTS } from './components/init';

interface ComponentProperties {
    data: any;
    [key: string]: any;
}

@Component({
    standalone: true,
    selector: 'app-form',
    templateUrl: './app-form.component.html',
    styleUrls: ['./app-form.component.scss'],
    imports: [CommonModule, DynamicComponentDirective, ButtonModule, SelectModule],
})
export class AppFormComponent implements AfterViewInit {
    @Input() grid: any[] = [];
    @Input() data: any = {};
    @Input() design: boolean = true;
    @Output() events = new EventEmitter<{ component: string; event: string; payload: any }>();

    @ViewChildren(DynamicComponentDirective)
    dynamicHosts!: QueryList<DynamicComponentDirective>;

    private componentMap: { [key: string]: any } = {};
    showDropdown: boolean = false;
    activeRow: number | null = null;
    activeCol: number | null = null;

    constructor(private cdr: ChangeDetectorRef) {
        for (const cmp of DYNAMIC_COMPONENTS) {
            this.componentMap[cmp.TYPE] = cmp;
        }
    }

    ngAfterViewInit() {
        this.loadComponents();
        this.dynamicHosts.changes.subscribe(() => {
            setTimeout(() => this.loadComponents(), 0);
        });
    }

    addRow() {
        this.grid.push([{ slots: 1 }]);
        this.grid = [...this.grid];
        this.cdr.detectChanges();
        console.log('After addRow:', this.grid);
    }

    toggleDropdown(rowIndex: number, colIndex: number) {
        if (this.activeRow === rowIndex && this.activeCol === colIndex && this.showDropdown) {
            this.showDropdown = false;
        } else {
            this.activeRow = rowIndex;
            this.activeCol = colIndex;
            this.showDropdown = true;
        }
        console.log(`Toggle dropdown: row=${rowIndex}, col=${colIndex}, remainingSlots=${this.getRemainingSlots(rowIndex)}`);
    }

    addColumn(rowIndex: number, slots: number) {
        this.grid[rowIndex][this.activeCol!] = { type: 'blank', properties: {}, slots: slots };
        if (this.getRemainingSlots(rowIndex) > 0) {
            this.grid[rowIndex].push({ slots: 1 });
        }
        this.grid = [...this.grid];
        this.showDropdown = false;
        this.cdr.detectChanges();
        console.log('After addColumn:', this.grid, 'Remaining slots:', this.getRemainingSlots(rowIndex));
    }


    
    extendColumn(rowIndex: number, colIndex: number) {
        const remainingSlots = this.getRemainingSlots(rowIndex);
        if (remainingSlots > 0 && this.grid[rowIndex][colIndex].type) {
            this.grid[rowIndex][colIndex].slots += 1;
            this.grid = [...this.grid]; // Trigger change detection
            this.loadComponents(); // Update the rendered components
            this.cdr.detectChanges(); // Ensure DOM syncs
            console.log(`Extended column: row=${rowIndex}, col=${colIndex}`, this.grid[rowIndex]);
        }
    }

    shrinkColumn(rowIndex: number, colIndex: number) {
        const component = this.grid[rowIndex][colIndex];
        if (component.type && component.slots > 1) {
            component.slots -= 1;
            console.log(`Shrinking column: row=${rowIndex}, col=${colIndex}, new slots=${component.slots}`);
            if (this.getRemainingSlots(rowIndex) > 0 && !this.grid[rowIndex].some((comp: any) => !comp.type)) {
                this.grid[rowIndex].push({ slots: 1 });
                console.log('Added placeholder due to remaining slots:', this.grid[rowIndex]);
            }
            this.grid = [...this.grid];
            this.loadComponents(); // Ensure UI updates
            this.cdr.detectChanges();
            console.log(`Shrunk column: row=${rowIndex}, col=${colIndex}`, this.grid[rowIndex]);
        }
    }

    deleteColumn(rowIndex: number, colIndex: number) {
        console.log(`Before delete: row=${rowIndex}, col=${colIndex}`, this.grid);
        if (this.grid[rowIndex]) {
            this.grid[rowIndex].splice(colIndex, 1);
            const remainingSlots = this.getRemainingSlots(rowIndex);
            if (this.grid[rowIndex].length === 0) {
                this.grid.splice(rowIndex, 1);
            } else if (remainingSlots > 0 && !this.grid[rowIndex].some((comp: any) => !comp.type)) {
                this.grid[rowIndex].push({ slots: 1 });
            }
            this.grid = [...this.grid];
            if (this.activeRow === rowIndex && this.activeCol === colIndex) {
                this.showDropdown = false;
                this.activeRow = null;
                this.activeCol = null;
            }
            this.cdr.detectChanges();
            console.log('After delete:', this.grid);
            this.grid.forEach((row, idx) => {
                console.log(`Row ${idx} remaining slots: ${this.getRemainingSlots(idx)}`);
            });
        }
    }
    

    getAvailableSlots(rowIndex: number): { label: string; value: number }[] {
        const remainingSlots = this.getRemainingSlots(rowIndex);
        const options = [];
        for (let i = 1; i <= Math.min(remainingSlots, 12); i++) {
            options.push({ label: `${i} slot${i > 1 ? 's' : ''}`, value: i });
        }
        return options;
    }

    getRemainingSlots(rowIndex: number): number {
        if (!this.grid[rowIndex]) return 0; // Guard against undefined rows
        const totalSlots = 12;
        const usedSlots = this.grid[rowIndex]
            .filter((comp: any) => comp.type)
            .reduce((sum: number, comp: any) => sum + (comp.slots || 0), 0);
        return totalSlots - usedSlots;
    }


    loadComponents() {
        if (!this.dynamicHosts || this.dynamicHosts.length === 0) {
            console.error('No dynamic hosts found');
            return;
        }

        let hostIndex = 0;

        this.grid.forEach((line: any, rowIdx: number) => {
            line.forEach((componentConfig: any, colIdx: number) => {
                if (!componentConfig.type) return; // Skip placeholders

                const dynamicHost = this.dynamicHosts.toArray()[hostIndex++];
                const viewContainerRef = dynamicHost.viewContainerRef;
                viewContainerRef.clear();

                if (componentConfig.slots) {
                    const slotClass = componentConfig.slots === '*' ? 'col-x' : `col-${componentConfig.slots}`;
                    componentConfig.cssClass = componentConfig.cssClass
                        ? `${componentConfig.cssClass.split(' ').filter((c:any) => !c.startsWith('col-')).join(' ')} ${slotClass}`
                        : slotClass;
                    console.log(`Loading component: row=${rowIdx}, col=${colIdx}, slots=${componentConfig.slots}, cssClass=${componentConfig.cssClass}`);
                }

                const resolvedComponent = this.resolveComponent(componentConfig);
                if (!resolvedComponent) return;

                const componentRef = viewContainerRef.createComponent<any>(resolvedComponent);
                componentConfig.properties = componentConfig.properties || {};
                componentConfig.properties.data = this.data;

                const instance = componentRef.instance;
                for (const propKey of Object.keys(instance)) {
                    const propValue = instance[propKey];
                    if (propValue instanceof EventEmitter) {
                        propValue.subscribe((payload: any) => {
                            this.events.emit({
                                component: componentConfig.type + ':' + (componentConfig.name || ''),
                                event: propKey,
                                payload,
                            });
                        });
                    }
                }
                Object.assign(componentRef.instance as ComponentProperties, componentConfig.properties);

                if (componentConfig.items) {
                    (componentRef.instance as any).items = componentConfig.items;
                }
            });
        });
    }

    resolveComponent(component: any) {
        const resolvedComponent = this.componentMap[component.type];
        if (!resolvedComponent) {
            console.error(`Component not found: ${component.type}`);
            return null;
        }
        return resolvedComponent;
    }

    ngOnChanges() {
        this.loadComponents();
    }


}