import { MultiServiceManager } from '../recursive_call_manager';
import { BatService } from '../../services/bat_service';
import { FilterService } from '../filter_service';
import { BackendRequestManager } from '../backend-request-manager';

export class TableRecursiveCall {
  private multiServiceManager: MultiServiceManager;

  constructor(
    private batService: BatService,
    private filterService: FilterService,
    backendRequestManager: BackendRequestManager
  ) {
    this.multiServiceManager = new MultiServiceManager(
      this.batService,
      null, // BuildingApiService
      null, // ConsumptionService
      null, // MapService
      this.filterService,
      backendRequestManager
    );
  }
  /**
   * Détermine le nombre d'enregistrements filtrés
   */
  async getFilteredCount(): Promise<number> {
    const counter = { value: 0 };
    console.log('Début du comptage des bâtiments filtrés');
    await this.multiServiceManager.doOperation(async (id: number) => {
      //alert('Alerte debug: ID à traiter ' + id + ', compteur ' + counter.value);
      counter.value++;
      //alert('Alerte debug: ID traité ' + id + ', compteur ' + counter.value);
    },-1,{ value: 0, text: '' },false,[],[],true,true);
    return counter.value;
}
  /**
   * Charge les données des bâtiments pour la page actuelle
   */
  async loadCurrentPageData(
    page: number,
    pageSize: number,
    names: string[]
  ): Promise<{ id: number; datas: (string | number | null)[] }[]> {
    const buildings: { id: number; datas: (string | number | null)[] }[] = [];

    // Calculer l'offset pour la page
    const offset = pageSize * (page - 1);
    console.log('Chargement page', page, 'avec offset', offset, 'et pageSize', pageSize);

    // Récupérer les IDs des bâtiments filtrés pour cette page
    const ids = await this.multiServiceManager.getFilteredRecordIds(offset, pageSize);
    console.log('IDs récupérés pour la page:', ids.length, 'IDs');

    // Initialiser le tableau avec les IDs
    ids.forEach(id => buildings.push({ id, datas: [] }));

    // Charger les données en parallèle pour chaque bâtiment
    const promises = ids.map(async (buildingId, index) => {
      try {
        const data = await this.batService.getBatValues(
          this.filterService.group_id,
          buildingId,
          names
        ).toPromise();
        buildings[index].datas = data!.values.map(v =>
          typeof v === 'boolean' ? String(v) : v
        ) as (string | number | null)[];
        console.log('Données chargées pour bâtiment', buildingId, buildings[index].datas.length, 'valeurs');
      } catch (error) {
        console.error(`Erreur chargement bâtiment ${buildingId}:`, error);
        buildings[index].datas = [];
      }
    });

    // Attendre que toutes les requêtes soient terminées
    await Promise.all(promises);
    console.log('Chargement de la page terminé, bâtiments chargés:', buildings.length);

    return buildings;
  }

  /**
   * Charge les données placeholders des bâtiments (avec priorisation des indicateurs)
   */
  async loadCurrentPageDataPlaceholders(
    page: number,
    pageSize: number,
    names: string[]
  ): Promise<{ id: number; datas: (string | number | null)[] }[]> {
    const buildings: { id: number; datas: (string | number | null)[] }[] = [];

    // Calculer l'offset pour la page
    const offset = pageSize * (page - 1);
    console.log('Chargement placeholders page', page, 'avec offset', offset, 'et pageSize', pageSize);

    // Récupérer les IDs des bâtiments filtrés pour cette page
    const ids = await this.multiServiceManager.getFilteredRecordIds(offset, pageSize);
    console.log('IDs récupérés pour placeholders:', ids.length, 'IDs');

    // Initialiser le tableau avec les IDs
    ids.forEach(id => buildings.push({ id, datas: [] }));

    // Charger les données en parallèle pour chaque bâtiment avec priorisation des indicateurs
    const promises = ids.map(async (buildingId, index) => {
      try {
        const data = await this.batService.getBatValues(
          this.filterService.group_id,
          buildingId,
          names,
          true // prioritize_indicators = true pour les placeholders
        ).toPromise();
        buildings[index].datas = data!.values.map(v =>
          typeof v === 'boolean' ? String(v) : v
        ) as (string | number | null)[];
        console.log('Placeholders chargés pour bâtiment', buildingId, buildings[index].datas.length, 'valeurs');
      } catch (error) {
        console.error(`Erreur chargement placeholders bâtiment ${buildingId}:`, error);
        buildings[index].datas = [];
      }
    });

    // Attendre que toutes les requêtes soient terminées
    await Promise.all(promises);
    console.log('Chargement placeholders terminé, bâtiments chargés:', buildings.length);

    return buildings;
  }

  /**
   * Récupère les noms des champs
   */
  async getFieldNames(): Promise<{
    inputs: { name: string; type: string; help: string | null; group?: string }[];
    calculated_values: { name: string; type: string }[];
  }> {
    const result = await this.batService.getValuesNames(this.filterService.kind_id, this.filterService.group_id).toPromise();
    return result!;
  }

  /**
   * Met à jour une valeur pour un bâtiment
   */
  async updateValue(
    buildingId: number,
    paramName: string,
    value: string | number | boolean | null
  ): Promise<{ success: boolean; error?: string }> {
    try {
      await this.batService.setValue(
        this.filterService.group_id,
        buildingId,
        paramName,
        value?.toString() || ''
      ).toPromise();
      return { success: true };
    } catch (error) {
      console.error(`Erreur mise à jour ${paramName} pour bâtiment ${buildingId}:`, error);
      return { success: false, error: error instanceof Error ? error.message : String(error) };
    }
  }

  /**
   * Supprime tous les bâtiments filtrés
   */
  async deleteAllFiltered(progress?: { value: number; text: string }): Promise<void> {
    await this.multiServiceManager.deleteFilteredBuildings(progress);
  }

  /**
   * Télécharge le CSV de tous les bâtiments filtrés
   */
  async downloadCSV(progress?: { value: number; text: string }, separator?: string): Promise<void> {
    // Récupérer les types (inputs et calculated_values)
    const types = await this.getFieldNames();
    await this.multiServiceManager.downloadCSV(progress, types, separator);
  }

  /**
   * Télécharge le XLSX de tous les bâtiments filtrés
   */
  async downloadXLSX(progress?: { value: number; text: string }): Promise<void> {
    const types = await this.getFieldNames();
    await this.multiServiceManager.downloadXLSX(progress, types);
  }

  /**
   * Télécharge le GeoJSON de tous les bâtiments filtrés
   */
  async downloadGeoJSON(progress?: { value: number; text: string }): Promise<void> {
    const types = await this.getFieldNames();
    await this.multiServiceManager.downloadGeoJSON(progress, types);
  }
}