import { CommonModule } from '@angular/common';
import { Component, ElementRef, Input, OnChanges, AfterViewInit, ViewChild } from '@angular/core';
import { FormsModule } from '@angular/forms';
import * as L from 'leaflet';
import { generateUniqueId } from '../utils/unique-id.util';

/**
 * `@asymmetrik/ngx-leaflet` ne supporte que jusqu'à Angular 18 (peer dep) — ce
 * projet est en Angular 21. On pilote Leaflet directement via ViewChild plutôt
 * que d'ajouter une dépendance en décalage de version.
 */
@Component({
    selector: 'app-dynamic-map',
    styles: [
        `
            .map {
                border: 1px solid #aaa;
                border-radius: 5px;
                height: 300px;
            }
            .map:hover {
                border: 1px solid navy;
            }
        `,
    ],
    template: `
        <div class="map" #mapContainer></div>
    `,
    standalone: true,
    imports: [CommonModule, FormsModule],
})
export class MapComponent implements OnChanges, AfterViewInit {
    static TYPE = 'map';

    @Input() data: any = {};
    @Input() name!: string;
    @Input() label: string = '';
    @Input() placeholder: string = '';

    @ViewChild('mapContainer') private mapContainer!: ElementRef<HTMLDivElement>;

    private map!: L.Map;

    private readonly options: L.MapOptions = {
        layers: [
            L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
                maxZoom: 18,
                attribution: 'Map data © OpenStreetMap contributors',
            }),
        ],
        zoom: 5,
        center: L.latLng(46.879966, -121.726909),
    };

    ngOnChanges() {
        if (!this.name) this.name = generateUniqueId();
        if (this.map) {
            this.map.invalidateSize();
        }
    }

    ngAfterViewInit() {
        this.map = L.map(this.mapContainer.nativeElement, this.options);
        this.onMapReady(this.map);
        setTimeout(() => {
            if (this.map) {
                this.map.invalidateSize();
            }
        }, 100);
    }

    ngOnInit() {
        if (!this.name) this.name = generateUniqueId();
    }

    /**
     * Point d'extension pour réagir à l'initialisation de la carte (parité avec
     * l'ancien événement `leafletMapReady`).
     */
    onMapReady(mapInstance: L.Map) {
        console.log('Leaflet Map is ready:', mapInstance);
    }

    /**
     * Méthode utilitaire pour forcer le rafraîchissement de la carte.
     * À appeler si besoin depuis l'extérieur (par ex. après un resize).
     */
    public forceRefresh(): void {
        if (this.map) {
            this.map.invalidateSize();
        }
    }
}
