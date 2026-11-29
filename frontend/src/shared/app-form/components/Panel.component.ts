import {
    Component,
    Input,
    AfterViewInit,
    ViewChildren,
    QueryList,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import { DynamicComponentDirective } from '../dynamic-component.directive';

import { generateUniqueId } from '../utils/unique-id.util';

// Components
import { DYNAMIC_COMPONENTS } from './init';

interface ComponentProperties {
    data: any;
    [key: string]: any;
}

@Component({
    standalone: true,
    selector: 'app-dynamic-panel',
    template: `
        <div
            style="text-align:left"
            class="panel-container"
            [ngClass]="cssClass"
        >
            <h3 *ngIf="title">{{ title }}</h3>

            <div class="flex-grid" *ngIf="items.length">
                <div
                    *ngFor="let componentConfig of items"
                    class="col"
                    [ngClass]="componentConfig.cssClass"
                >
                    <ng-container appDynamicComponent></ng-container>
                </div>
            </div>
        </div>
    `,
    imports: [CommonModule, DynamicComponentDirective],
})
export class PanelComponent implements AfterViewInit {
    static TYPE = 'panel';

    @Input() name!: string;
    @Input() items: any[] = [];
    @Input() properties: any = {};
    @Input() data: any;
    @Input() cssClass: string | undefined;
    @Input() title: string | undefined;

    @ViewChildren(DynamicComponentDirective)
    dynamicHosts!: QueryList<DynamicComponentDirective>;

    private componentMap: { [key: string]: any } = {};

    ngAfterViewInit() {
        this.loadComponents();
    }

    ngOnChanges() {
        if (!this.name) this.name = generateUniqueId();
        this.loadComponents();
    }

    loadComponents() {
        if (!this.dynamicHosts || this.dynamicHosts.length === 0) {
            return;
        }

        let hostIndex = 0;

        this.items.forEach((componentConfig: any) => {
            const dynamicHost = this.dynamicHosts.toArray()[hostIndex++];
            if (!dynamicHost) {
                return;
            }
            const viewContainerRef = dynamicHost.viewContainerRef;
            viewContainerRef.clear();

            const resolvedComponent = this.resolveComponent(componentConfig);
            if (resolvedComponent) {
                const componentRef =
                    viewContainerRef.createComponent<any>(resolvedComponent);

                // On injecte "data" et les autres propriétés
                componentConfig.properties = componentConfig.properties || {};
                componentConfig.properties.data = this.data;

                Object.assign(
                    componentRef.instance as ComponentProperties,
                    componentConfig.properties
                );

                // Si tu veux gérer un 2e niveau de conteneur,
                // par exemple un panel dans un panel, tu peux :
                if (componentConfig.items) {
                    // Dans ce cas, il faut que `resolvedComponent` = PanelComponent,
                    // et on lui affecte "items".
                    // (Uniquement si c'est la même structure de conteneur).
                    (componentRef.instance as any).items =
                        componentConfig.items;
                }
            }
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

    constructor() {
        for (const cmp of DYNAMIC_COMPONENTS) {
            this.componentMap[cmp.TYPE] = cmp;
        }
    }
}
