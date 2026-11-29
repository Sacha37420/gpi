import { Injectable } from '@angular/core';

export interface FiltrePrincipal {
  filter_name: string;
  filter_value: string[];
  filter_type:string;
}

export interface FiltreSecondaire {
  filter_name: string;
  min: number;
  max: number;
}

@Injectable({providedIn: 'root'})
export class FilterService {
  public filtrePrincipal: FiltrePrincipal[] = [];
  public filtreSecondaire: FiltreSecondaire[] = [];
  public kind_id: number = -1;
  public group_id: number = -1;
  public with_pot: boolean = false;
  public pot_only: boolean = false;
  
  // État pour savoir si les filtres ont été initialisés
  private isInitialized: boolean = false;
  
  // Sauvegarde des axes du graphique
  public selectedX: string = '';
  public selectedY: string = '';
  removeFiltrePrincipal(attributeName: string, attributeValue: string) {
    // Cherche l'index du filtre principal correspondant
    const idx = this.filtrePrincipal.findIndex(
      fp => fp.filter_name === attributeName && fp.filter_type === 'rem'
    );
    if (idx !== -1) {
      const fp = this.filtrePrincipal[idx];
      const valueIdx = fp.filter_value.indexOf(attributeValue);
      if (valueIdx !== -1) {
        fp.filter_value.splice(valueIdx, 1);
        // Si plus de valeurs, retire le filtre principal
        if (fp.filter_value.length === 0) {
          this.filtrePrincipal.splice(idx, 1);
        }
      }
    }
  }
  addFiltrePrincipal(attributeName: string, attributeValue: string) {
    // Cherche un filtre existant avec le même nom et type 'rem'
    const existing = this.filtrePrincipal.find(
      fp => fp.filter_name === attributeName && fp.filter_type === 'rem'
    );
    if (existing) {
      // Ajoute la valeur seulement si elle n'existe pas déjà
      if (!existing.filter_value.includes(attributeValue)) {
        existing.filter_value.push(attributeValue);
      }
    } else {
      // Crée un nouveau filtre principal
      const fp: FiltrePrincipal = {
        filter_name: attributeName,
        filter_value: [attributeValue],
        filter_type: 'rem'
      };
      this.filtrePrincipal.push(fp);
    }
  }
  searchFiltrePrincipal(attributeName: string, attributeValue: string) {
    // Cherche l'index du filtre principal de type 'search'
    const idx = this.filtrePrincipal.findIndex(
      fp => fp.filter_name === attributeName && fp.filter_type === 'search'
    );
    if (attributeValue === "") {
      // Si la valeur est vide, retire le filtre s'il existe
      if (idx !== -1) {
        this.filtrePrincipal.splice(idx, 1);
      }
    } else {
      // Si le filtre existe déjà, on le remplace par le nouveau
      if (idx !== -1) {
        this.filtrePrincipal.splice(idx, 1);
      }
      const fp: FiltrePrincipal = {
        filter_name: attributeName,
        filter_value: [attributeValue],
        filter_type: 'search'
      };
      this.filtrePrincipal.push(fp);
    }
  }
  addNumFilter(name:string,min:number,max:number){
    // Chercher si un filtre existe déjà pour ce paramètre
    const existingIndex = this.filtreSecondaire.findIndex(fs => fs.filter_name === name);
    
    // Arrondir les valeurs pour éviter les problèmes de précision
    const roundedMin = Math.round(min * 1000) / 1000;
    const roundedMax = Math.round(max * 1000) / 1000;
    
    const fs: FiltreSecondaire = {
      "filter_name": name,
      "min": roundedMin,
      "max": roundedMax
    };
    
    if (existingIndex !== -1) {
      // Remplacer le filtre existant
      this.filtreSecondaire[existingIndex] = fs;
      console.log(`🔄 Filtre numérique remplacé pour ${name}: [${roundedMin}, ${roundedMax}]`);
    } else {
      // Ajouter un nouveau filtre
      this.filtreSecondaire.push(fs);
      console.log(`➕ Nouveau filtre numérique pour ${name}: [${roundedMin}, ${roundedMax}]`);
    }
  }
  removeNumFilter(name: string) {
    const index = this.filtreSecondaire.findIndex(fs => fs.filter_name === name);
    if (index !== -1) {
      this.filtreSecondaire.splice(index, 1);
      console.log(`🗑️ Filtre numérique supprimé pour ${name}`);
    }
  }
  
  reinit(){
    this.filtrePrincipal=[];
    this.filtreSecondaire=[];
    this.isInitialized = false;
    this.selectedX = '';
    this.selectedY = '';
    this.with_pot = false;
    this.pot_only = false;
  }
  
  // Méthodes pour gérer la persistance
  hasFilters(): boolean {
    return this.isInitialized && (this.filtrePrincipal.length > 0 || this.filtreSecondaire.length > 0);
  }
  
  markAsInitialized(): void {
    this.isInitialized = true;
  }
  
  isFiltersInitialized(): boolean {
    return this.isInitialized;
  }
  
  /**
   * Génère une URL avec les filtres actuels comme query parameters
   * @param baseUrl - L'URL de base (ex: '/batdata/filter')
   * @returns L'URL complète avec les paramètres de filtres
   */
  generateUrlWithFilters(baseUrl: string): string {
    const params: string[] = [];
    
    // Ajouter group_id et kind_id
    if (this.group_id !== -1) {
      params.push(`group_id=${this.group_id}`);
    }
    if (this.kind_id !== -1) {
      params.push(`kind_id=${this.kind_id}`);
    }
    
    // Ajouter filtres principaux (JSON encodé)
    if (this.filtrePrincipal.length > 0) {
      const fpJson = encodeURIComponent(JSON.stringify(this.filtrePrincipal));
      params.push(`fp=${fpJson}`);
    }
    
    // Ajouter filtres secondaires (JSON encodé)
    if (this.filtreSecondaire.length > 0) {
      const fsJson = encodeURIComponent(JSON.stringify(this.filtreSecondaire));
      params.push(`fs=${fsJson}`);
    }
    
    // Ajouter les axes du graphique
    if (this.selectedX) {
      params.push(`x=${encodeURIComponent(this.selectedX)}`);
    }
    if (this.selectedY) {
      params.push(`y=${encodeURIComponent(this.selectedY)}`);
    }
    
    // Retourner l'URL complète
    return params.length > 0 ? `${baseUrl}?${params.join('&')}` : baseUrl;
  }
  
  /**
   * Copie l'URL avec les filtres actuels dans le presse-papier
   * @param baseUrl - L'URL de base
   * @returns Promise résolue quand la copie est effectuée
   */
  async copyUrlWithFilters(baseUrl: string): Promise<void> {
    const fullUrl = window.location.origin + this.generateUrlWithFilters(baseUrl);
    try {
      await navigator.clipboard.writeText(fullUrl);
      console.log('✅ URL copiée dans le presse-papier:', fullUrl);
    } catch (err) {
      console.error('❌ Erreur lors de la copie:', err);
      throw err;
    }
  }
}
