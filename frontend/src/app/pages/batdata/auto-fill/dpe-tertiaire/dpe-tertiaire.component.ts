import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ActivatedRoute } from '@angular/router';
import { BuildingApiService } from '../../../../services/building_api_service';
import { FilterService } from '../../../../shared/filter_service';

@Component({
    standalone: true,
    imports: [CommonModule],
    templateUrl: './dpe-tertiaire.component.html',
    styleUrls: ['./dpe-tertiaire.component.scss']
})
export class DpeTertiaireComponent implements OnInit {
    siteId: string = '';
    groupId: number = 0;
    dpeData: any[] = [];
    loading: boolean = false;
    error: string = '';
    
    // Colonnes à afficher dans le tableau - vide pour afficher toutes les colonnes dynamiquement
    displayColumns: string[] = [];

    constructor(
        private route: ActivatedRoute,
        private buildingApiService: BuildingApiService,
        private filterService: FilterService
    ) {}

    ngOnInit() {
        // Récupérer le siteId et groupId depuis les query parameters
        this.route.queryParams.subscribe(params => {
            this.siteId = params['siteId'] || '';
            this.groupId = parseInt(params['groupId']) || this.filterService.group_id || 0;
            
            if (this.siteId && this.groupId) {
                this.loadDpeData();
            } else {
                this.error = 'ID du site ou du groupe manquant';
            }
        });
    }

    loadDpeData() {
        if (!this.siteId || !this.groupId) {
            this.error = 'ID du site ou du groupe manquant';
            return;
        }

        this.loading = true;
        this.error = '';

        // Utiliser le groupId récupéré des paramètres plutôt que du filterService
        this.buildingApiService.getDpeTertiaire(
            this.groupId,    // Utiliser le groupId passé en paramètre
            this.siteId,     // Passer l'IdSite
            '',              // columnName vide pour récupérer les données brutes
            ''               // apiParam vide pour récupérer les données brutes
        ).subscribe({
            next: (response) => {
                this.loading = false;
                if (response && response.dpe_tertiaire_api_result) {
                    // Si c'est un tableau, l'utiliser directement
                    if (Array.isArray(response.dpe_tertiaire_api_result)) {
                        this.dpeData = response.dpe_tertiaire_api_result;
                    } 
                    // Si c'est un objet unique, le mettre dans un tableau
                    else if (typeof response.dpe_tertiaire_api_result === 'object' && response.dpe_tertiaire_api_result !== null) {
                        this.dpeData = [response.dpe_tertiaire_api_result];
                    }
                    else {
                        this.dpeData = [];
                        this.error = 'Aucune donnée DPE trouvée pour ce site';
                    }
                } else {
                    this.dpeData = [];
                    this.error = 'Aucune donnée DPE trouvée pour ce site';
                }
            },
            error: (error) => {
                this.loading = false;
                console.error('Erreur lors du chargement des données DPE:', error);
                this.error = 'Erreur lors du chargement des données DPE: ' + (error?.message || 'Erreur inconnue');
            }
        });
    }

    // Méthode pour obtenir les clés disponibles dans les données (colonnes dynamiques)
    getAvailableColumns(): string[] {
        if (this.dpeData.length === 0) return [];
        return Object.keys(this.dpeData[0]);
    }

    // Méthode pour formater les valeurs d'affichage
    formatValue(value: any): string {
        if (value === null || value === undefined) return '-';
        if (typeof value === 'string') return value;
        if (typeof value === 'number') return value.toString();
        if (typeof value === 'object') return JSON.stringify(value);
        return String(value);
    }

    // Méthode pour obtenir le nom d'affichage d'une colonne
    getColumnDisplayName(column: string): string {
        const displayNames: { [key: string]: string } = {
            'geo_adresse': 'Adresse',
            'commune': 'Commune',
            'code_postal': 'Code postal',
            'batiment_id': 'ID Bâtiment',
            'classe_dpe': 'Classe DPE',
            'conso_energetique': 'Consommation énergétique',
            'emissions_ges': 'Émissions GES',
            'surface_habitable': 'Surface habitable',
            'date_etablissement_dpe': 'Date établissement DPE'
        };
        return displayNames[column] || column;
    }

    // Méthode pour comparer si deux DPE sont exactement identiques
    private areDpeIdentical(dpe1: any, dpe2: any): boolean {
        if (!dpe1 || !dpe2) return false;
        return JSON.stringify(dpe1) === JSON.stringify(dpe2);
    }

    // Méthode pour obtenir les DPE à afficher (excluant le premier si il y a un identique)
    getDisplayedDpeData(): any[] {
        if (this.dpeData.length <= 1) return this.dpeData;
        
        // Vérifier si le deuxième DPE est identique au premier
        const hasIdenticalSecond = this.areDpeIdentical(this.dpeData[0], this.dpeData[1]);
        
        if (hasIdenticalSecond) {
            // Exclure le premier (index 0), garder le reste
            return this.dpeData.slice(1);
        } else {
            // Garder tous les DPE
            return this.dpeData;
        }
    }

    // Méthode pour obtenir la classe CSS de couleur pour une colonne
    getColumnColorClass(index: number): string {
        if (this.dpeData.length <= 1) return 'orange-column';
        
        const hasIdenticalSecond = this.areDpeIdentical(this.dpeData[0], this.dpeData[1]);
        
        if (hasIdenticalSecond) {
            // Le premier affiché (qui était le deuxième) doit être vert, les autres orange
            return index === 0 ? 'green-column' : 'orange-column';
        } else {
            // Tous orange
            return 'orange-column';
        }
    }
}