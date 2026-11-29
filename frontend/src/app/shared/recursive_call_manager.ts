import { BatService, BatValuesResponse } from '../services/bat_service';
import { BuildingApiService } from '../services/building_api_service';
import { MapService } from '../services/map_service';
import { FilterService } from '../shared/filter_service';
import { BackendRequestManager } from '../shared/backend-request-manager';
import { origineMot } from './provenance/provenance.util';

/**
 * Les colonnes où `-1` est une **sentinelle** « non évalué » et non une valeur.
 *
 * La règle est bornée volontairement : `-1` est une valeur parfaitement
 * légitime ailleurs — une longitude, un écart, une température. La blanchir
 * partout détruirait des données au lieu d'en clarifier une. Ce sont les mêmes
 * trois familles que les écrans reconnaissent déjà par ces préfixes.
 */
const MOTIF_SENTINELLE = /^(note|quote|cotation|conseil|alerte)/i;

/** `retenue_de` en français, pour une colonne d'origine lisible. */
const MOT_RETENUE: Readonly<Record<string, string>> = Object.freeze({
  saisie: 'saisie',
  repli: 'repli',
  reecriture: 'réécriture',
  indicateur: 'indicateur',
  transversal: 'transversal',
  aucune: 'aucune',
});

/**
 * Les quatre absences nommées. Un export qui rend une cellule vide pour les
 * quatre perd l'information : on écrit le mot.
 */
const MOT_ABSENCE: Readonly<Record<string, string>> = Object.freeze({
  rien_saisi: 'rien saisi',
  rien: 'rien',
  rien_apres_repli: 'rien après repli',
  jamais_calcule: 'jamais calculé',
});

/** Ce qu'une cellule devient dans un export, et ce qu'on dit de son origine. */
interface CelluleExportee {
  valeur: string | number | null;
  /** Le mot — jamais vide : « inconnue » quand le serveur ne dit rien. */
  origine: string;
  masquee: boolean;
  nonEvaluee: boolean;
}

/** Le suffixe de la colonne d'origine qui accompagne chaque valeur. */
const SUFFIXE_ORIGINE = ' — origine';

/** La provenance d'une valeur écrite, telle que `valueset` l'accepte. */
export interface ProvenanceEcrite {
  origine?: 'manuelle' | 'document' | 'cartographie' | 'import';
  source?: string | null;
  libelle_source?: string | null;
  citation?: string | null;
  page?: number | null;
}

/**
 * Ce qu'un fournisseur de valeur rend pour un bâtiment : la valeur, et d'où
 * elle vient. La provenance n'est pas facultative — une valeur écrite
 * automatiquement sans son origine devient indiscernable d'une saisie
 * humaine (cf. `BatService.setValue`).
 */
export interface ValeurFournie {
  valeur: string;
  provenance: ProvenanceEcrite;
}

/**
 * Un bâtiment délibérément laissé de côté, et pourquoi.
 *
 * **Ce n'est pas une erreur, et les confondre serait coûteux dans les deux
 * sens** : compté en erreur, un parc à moitié hors zone cartographiée aurait
 * l'air en panne ; compté en succès, les bâtiments non touchés seraient
 * invisibles et on croirait le parc entier à jour. Ils ont donc leur propre
 * compteur.
 */
export interface MotifIgnore {
  ignore: string;
}

/** Le bilan d'une application, enregistrements actuels et potentiels. */
export interface ResultatApplication {
  processed: number;
  success: number;
  errors: number;
  errorDetails: string[];
  hasMoreErrors: boolean;
  successRate: number;
  /** Bâtiments laissés de côté sur décision du fournisseur de valeur. */
  ignored: number;
  ignoredDetails: string[];
  hasMoreIgnored: boolean;
  potentialProcessed: number;
  potentialSuccess: number;
  potentialErrors: number;
  potentialErrorDetails: string[];
  potentialHasMoreErrors: boolean;
  potentialSuccessRate: number;
}

export interface AsyncBatchDescriptor {
  method: 'get' | 'post' | 'put' | 'patch' | 'delete';
  url: string;
  params?: Record<string, any>;
  body?: any;
  idPlaceholderKey: string;
  idPlaceholderLocation: 'params' | 'body';
  placeholderType: 'single' | 'list';
}

export class MultiServiceManager {
  constructor(
    private batService: BatService,
    private buildingApiService: BuildingApiService | null,
    private consumptionService: any, // ConsumptionService supprimé (module performances réelles)
    // Plus employé depuis que « Appliquer » passe par les règles des fonds
    // (map.component.ts) ; gardé pour ne pas toucher aux quinze appelants.
    private mapService: MapService | null,
    private filterService: FilterService,
    private backendRequestManager: BackendRequestManager
  ) {}
  //1 Récupération des id des enregistrements filtrés
  async getFilteredRecordIds(offset:number=0,limit:number=100,all=false,supprimfilters:{ filter_name: string, filter_value: string[], filter_type: string }[]=[],suppsecfilters:{filter_name: string,min: number,max: number}[]=[]):Promise<number[]> {
    // Utilise le FilterService pour obtenir les filtres actuels
    const filtersPrincipal = [...this.filterService.filtrePrincipal,...supprimfilters];
    // Combine les filtres secondaires avec suppsecfilters
    const filtersSecondaire = [...this.filterService.filtreSecondaire, ...suppsecfilters];
    //appelle batlist pour récupéré les id des enregistrements filtrés
    return new Promise<number[]>((resolve, reject) => {
      let recordIdsObs;
      if (all){
        recordIdsObs = this.batService.getBatList(this.filterService.group_id, supprimfilters, suppsecfilters, offset, limit, this.filterService.with_pot, this.filterService.pot_only);
      }else{
        recordIdsObs = this.batService.getBatList(this.filterService.group_id, filtersPrincipal, filtersSecondaire, offset, limit, this.filterService.with_pot, this.filterService.pot_only);
      }
      recordIdsObs.subscribe({
        next: (recordIds: { batiment_ids: number[] }) => resolve(recordIds.batiment_ids),
        error: (err: any) => reject(err)
      });
    });
  }
  //2 action pour chaque enregistrement
  async doOperation(
    fun: ((id: number) => Promise<void>)|((ids: number[]) => Promise<void>),
    max_records: number = -1,
    progress: { value: number; text: string; header?: string } = { value: 0, text: '' },
    all = false,
    supprimfilters: { filter_name: string, filter_value: string[], filter_type: string }[] = [],
    suppsecfilters: { filter_name: string, min: number, max: number }[] = [],
    waitforcurrentsrequestsbeforefetchnext = false,
    waitforendofallrequests = false,
    grouped_id_function = false,
    maxRetries: number = 0,
    asyncDescriptor?: AsyncBatchDescriptor
  ) {
    // Mode batch backend : délègue l'itération au worker Celery
    if (this.backendRequestManager.getAsyncMode() && asyncDescriptor) {
      const filtersPrincipal = all
        ? supprimfilters
        : [...this.filterService.filtrePrincipal, ...supprimfilters];
      const filtersSecondaire = all
        ? suppsecfilters
        : [...this.filterService.filtreSecondaire, ...suppsecfilters];

      const batchPayload = {
        method: asyncDescriptor.method,
        path: asyncDescriptor.url,
        params: asyncDescriptor.params || {},
        body: asyncDescriptor.body || null,
        do_to_all_ids: true,
        group_id: this.filterService.group_id,
        filtre_principal: filtersPrincipal,
        filtre_secondaire: filtersSecondaire,
        with_pot: this.filterService.with_pot,
        pot_only: this.filterService.pot_only,
        id_placeholder_key: asyncDescriptor.idPlaceholderKey,
        id_placeholder_location: asyncDescriptor.idPlaceholderLocation,
        placeholder_type: asyncDescriptor.placeholderType,
      };

      await this.backendRequestManager.batchDispatch(batchPayload, (prog, processed, total) => {
        progress.value = prog;
        progress.text = `Traitement : ${processed} / ${total}`;
      });
      progress.value = 100;
      return;
    }
    const limit : number = 100;
    var offset : number = 0

    // Encapsule un appel dans une boucle de tentatives avec backoff exponentiel
    const callWithRetry = async (fn: () => Promise<void>): Promise<void> => {
      let attempt = 0;
      while (true) {
        try {
          await fn();
          return;
        } catch (e) {
          if (attempt >= maxRetries) throw e;
          attempt++;
          // Attente exponentielle : 200ms, 400ms, 800ms...
          await new Promise(r => setTimeout(r, 200 * attempt));
        }
      }
    };
    
    // Récupère le nombre total d'enregistrements pour calculer le pourcentage
    let totalRecords = 0;
    if (max_records === -1) {
      const allIds = await this.getFilteredRecordIds(0, -1, all, supprimfilters, suppsecfilters);
      totalRecords = allIds.length;
    } else {
      totalRecords = max_records;
    }
    
    // Récupère les 100 premiers bâtiments 
    var curr_records = await this.getFilteredRecordIds(0,limit, all, supprimfilters, suppsecfilters);
    let processedCount = 0;
    
    // tant qu'il y a des enregistrements
    while (curr_records.length > 0 && (max_records==-1 || offset < max_records)) {
      progress.text = `Traitement des enregistrements de ${offset + 1} à ${offset + curr_records.length}`;
      if (grouped_id_function){
        await callWithRetry(() => (fun as (ids: number[]) => Promise<void>)(curr_records));
        processedCount+=curr_records.length;
        progress.value = totalRecords > 0 ? Math.round((processedCount / totalRecords) * 100) : 0;
      }else{
        for (const id of curr_records) {
          await callWithRetry(() => (fun as (id: number) => Promise<void>)(id));
          processedCount++;
          // Calcul du pourcentage réel basé sur le nombre total
          progress.value = totalRecords > 0 ? Math.round((processedCount / totalRecords) * 100) : 0;
        }
      }
      //attends que les 100 batiments soient traités
      if (waitforcurrentsrequestsbeforefetchnext){
        await this.backendRequestManager.waitForAllRequestsToComplete();
        // Petite pause pour permettre à l'interface de se mettre à jour
        await new Promise(resolve => setTimeout(resolve, 10));
      }
      // Récupère les 100 prochains bâtiments
      offset += limit;
      curr_records = await this.getFilteredRecordIds(offset, limit, all, supprimfilters, suppsecfilters);
    }
    // Attend que toutes les requêtes soient terminées
    if (waitforendofallrequests){await this.backendRequestManager.waitForAllRequestsToComplete();}
  }
  //3 Exemple d'utilisation : affichage des Id Site
  async displaySiteIds(site_id_displayer: (id_site:string)=>void) {
    await this.doOperation(async (id: number) => {
      return new Promise<void>((resolve, reject) => {
        const obs = this.batService.getBatValues(this.filterService.group_id, id, ["Id Site"]);
        obs.subscribe({
          next: (res: { values: (string|number|boolean|null)[] }) => { site_id_displayer(String(res.values[0])); resolve(); },
          error: (err: any) => reject(err)
        });
      });
    },1000);
  }
  async displaySiteIdsAndCo(site_id_displayer: (id_site:string, oth_vals:string[])=>void) {
    await this.doOperation(async (id: number) => {
      return new Promise<void>((resolve, reject) => {
        const obs = this.batService.getBatValues(this.filterService.group_id, id, ["Id Site", "Nom établissement", "Commune"]);
        obs.subscribe({
          next: (res: { values: (string|number|boolean|null)[] }) => { site_id_displayer(String(res.values[0]), [String(res.values[1]), String(res.values[2])]); resolve(); },
          error: (err: any) => reject(err)
        });
      });
    },1000);
  }
  //4 Exemple d'utilisation : affichage des Id Batiments
  async displayBatIds(current_site_id:string, bat_id_displayer: (id_bat:string)=>void) {
    await this.doOperation(async (id: number) => {
      return new Promise<void>((resolve, reject) => {
        const obs = this.batService.getBatValues(this.filterService.group_id, id, ["Id Batiment"]);
        obs.subscribe({
          next: (res: { values: (string|number|boolean|null)[] }) => { bat_id_displayer(String(res.values[0])); resolve(); },
          error: (err: any) => reject(err)
        });
      });
    },
    1000,
    { value : 0, text: '' },
    false,
    [{ filter_name: "Id Site", filter_value: [current_site_id], filter_type: "search" }],
  []);
  }
  //5 Exemple d'utilisation : affichage def Id Section
  async displaySectionIds(current_site_id:string, current_bat_id:string, section_id_displayer: (id_section:string)=>void) {
    await this.doOperation(async (id: number) => {
      return new Promise<void>((resolve, reject) => {
        const obs = this.batService.getBatValues(this.filterService.group_id, id, ["Id Section"]);
        obs.subscribe({
          next: (res: { values: (string|number|boolean|null)[] }) => { section_id_displayer(String(res.values[0])); resolve(); },
          error: (err: any) => reject(err)
        });
      });
    },1000,{ value : 0, text: '' },false,[{ filter_name: "Id Site", filter_value: [current_site_id], filter_type: "search" },{ filter_name: "Id Batiment", filter_value: [current_bat_id], filter_type: "search" }]);
  }
  //6 Exemple d'utilisation : affichage des points selectionnés
  /**
   * `toapply` reçoit les valeurs ET l'identifiant du bâtiment.
   *
   * L'identifiant est un ajout : les appelants qui déclarent un seul paramètre
   * continuent de fonctionner sans changement (TypeScript accepte une fonction
   * de moindre arité). Il est indispensable à tout geste qui ÉCRIT sur le
   * bâtiment affiché — le déplacement d'un point sur la carte, par exemple —
   * puisque les valeurs seules ne disent pas de qui elles parlent.
   */
  async applyToValues(
    names: string[],
    toapply: (values: (string | number | null)[], id?: number) => void,
    progress: { value: number; text: string; header?: string } = { value: 0, text: '' },
    errors?: string[],
    waitforcurrentsrequestsbeforefetchnext: boolean = false,
    waitforendofallrequests: boolean = false,
    prioritize_indicators: boolean = false
  ) {
    await this.doOperation(async (id: number) => {
      // Résoudre immédiatement pour permettre la parallélisation
      return new Promise<void>((resolve) => {
        const obs = this.batService.getBatValues(this.filterService.group_id, id, names, prioritize_indicators);
        obs.subscribe({
          next: (res: { values: (string|number|boolean|null)[] }) => {
            toapply(res.values.map(v => (typeof v === 'boolean' ? String(v) : v)) as (string|number)[], id);
          },
          error: (err: any) => { 
            console.error(`Erreur pour le bâtiment ${id}:`, err); 
            if (errors) errors.push(`Bâtiment ${id}: ${err.message || err}`);
          }
        });
        // Résoudre immédiatement pour lancer les requêtes en parallèle
        resolve();
      });
    },-1,progress, false, [], [], waitforcurrentsrequestsbeforefetchnext, waitforendofallrequests);
  }
  //6 bis Exemple d'utilisation : affichage des points selectionnés
  async applyToAllValues(
    names: string[],
    toapply: (values: (string | number | null)[]) => void,
    progress: { value: number; text: string; header?: string } = { value: 0, text: '' },
    prioritize_indicators: boolean = false
  ) {
    await this.doOperation(async (id: number) => {
      return new Promise<void>((resolve, reject) => {
        const obs = this.batService.getBatValues(this.filterService.group_id, id, names, prioritize_indicators);
        obs.subscribe({
          next: (res: { values: (string|number|boolean|null)[] }) => { toapply(res.values.map(v => (typeof v === 'boolean' ? String(v) : v)) as (string|number)[]); resolve(); },
          error: (err: any) => reject(err)
        });
      });
    },-1,progress, true);
  }
  //6 ters Exemple d'utilisation : affichage des points selectionnés
  async applyToSubValues(
    names: string[],
    toapply: (values: (string | number | null)[]) => void,
    supprimfilters: { filter_name: string, filter_value: string[], filter_type: string }[] = [],
    suppsecfilters: { filter_name: string, min: number, max: number }[] = [],
    progress: { value: number; text: string; header?: string } = { value: 0, text: '' },
    prioritize_indicators: boolean = false
  ) {
    await this.doOperation(async (id: number) => {
      return new Promise<void>((resolve, reject) => {
        const obs = this.batService.getBatValues(this.filterService.group_id, id, names, prioritize_indicators);
        obs.subscribe({
          next: (res: { values: (string|number|boolean|null)[] }) => { toapply(res.values.map(v => (typeof v === 'boolean' ? String(v) : v)) as (string|number)[]); resolve(); },
          error: (err: any) => reject(err)
        });
      });
    },-1,progress,false,supprimfilters,suppsecfilters);
  }
  //7 Exemple d'utilisation : calcul des indicateurs
  async calculateAll(progress: { value: number; text: string; header?: string } = { value: 0, text: '' }) {
    await this.doOperation(async (ids: number[]) => {
      return new Promise<void>((resolve, reject) => {
        this.batService.recalculateBuilding(this.filterService.group_id, ids).subscribe({
          next: () => resolve(),
          error: (err: any) => reject(err)
        });
      });
    }, -1, progress, false, [], [], false, false, true);
  }
  //8 Exemple d'utilisation : suppression des bâtiments filtrés
  async deleteFilteredBuildings(progress: { value: number; text: string; header?: string } = { value: 0, text: '' }) {
    await this.doOperation(async (id: number) => {
      return new Promise<void>((resolve, reject) => {
        this.batService.deleteBatiment(this.filterService.group_id, id).subscribe({
          next: () => resolve(),
          error: (err: any) => reject(err)
        });
      });
    }, -1, progress);
  }
  //9 Exemple d'utilisation affectation des données cartographiques
  // A faire quand l'endpoint sera prêt
  //9 Exemple d'utilisation : echantillonnage d'un champ
  async sampleField(
    field_name: string,
    sampleuser: (value: string | number | null) => void,
    progress: { value: number; text: string; header?: string } = { value: 0, text: '' }
  ) {
    // Création de l'objet d'échantillonnage (avec une fonction de traitement des valeurs)
    const sampler = { 
      samples: new Set<string|number|null>(),
      addSample: function(value: string|number|null) {
        if (!this.samples.has(value)) {
          this.samples.add(value);
          sampleuser(value);
        }
      },
      getSamples: function(){
        return Array.from(this.samples);
      }
    }
    // Création de la fonction d'échantillonnage
    const toapply = (values:(string|number|null)[])=>{
      sampler.addSample(values[0]);
    }
    await this.doOperation(async (id: number) => {
      return new Promise<void>((resolve, reject) => {
        const obs = this.batService.getBatValues(this.filterService.group_id, id, [field_name]);
        obs.subscribe({
          next: (res: { values: (string|number|boolean|null)[] }) => { toapply(res.values.map(v => (typeof v === 'boolean' ? String(v) : v)) as (string|number)[]); resolve(); },
          error: (err: any) => reject(err)
        });
      });
    },-1,progress);
  }

  /**
   * Écrit sur chaque bâtiment filtré **et sur son enregistrement potentiel**
   * une valeur que l'appelant fournit, puis recalcule par lots.
   *
   * C'est le moteur de « Appliquer », extrait de la seule forme qu'il avait —
   * lire un attribut sous le point du bâtiment. Ce geste-là n'est plus qu'un
   * `fournir` parmi d'autres : les surfaces de LCZ dans un tampon en sont un
   * second, et il n'y a aucune raison qu'il réécrive la danse actuel /
   * potentiel / recalcul, qui est tout le coût de cette fonction.
   *
   * `fournir` reçoit la position du bâtiment réel. Trois réponses possibles,
   * et la distinction compte :
   *
   *   • une valeur et sa provenance, qui sont écrites ;
   *   • `{ ignore: motif }` ou `null` — le bâtiment est laissé **intact**, et
   *     compté comme ignoré, pas comme une erreur ;
   *   • une **exception**, dont le message est rapporté tel quel sous
   *     l'identifiant du bâtiment.
   *
   * Le potentiel reçoit la MÊME valeur et la MÊME provenance : c'est la même
   * interrogation, à la position du bâtiment réel.
   */
  async appliquerValeurParBatiment(
    paramName: string,
    fournir: (
      lat: number, lon: number, id: number
    ) => Promise<ValeurFournie | MotifIgnore | null>,
    progress: { value: number; text: string; header?: string } = { value: 0, text: '' }
  ): Promise<ResultatApplication> {
    let processedCount = 0, successCount = 0, errorCount = 0, ignoredCount = 0;
    let potentialProcessedCount = 0, potentialSuccessCount = 0, potentialErrorCount = 0;
    const errors: string[] = [], potentialErrors: string[] = [], ignored: string[] = [];

    await this.doOperation(async (ids: number[]) => {
      const updatedActualIds: number[] = [];
      const updatedPotentialIds: number[] = [];

      await Promise.all(ids.map(id => (async () => {
        try {
          // 1 - Coordonnées + IDs en une seule requête
          const res = await new Promise<{ values: (string|number|boolean|null)[] }>((resolve, reject) => {
            this.batService.getBatValues(this.filterService.group_id, id,
              ['_latitude_', '_longitude_', 'Id Site', 'Id Batiment', 'Id Section']).subscribe({ next: resolve, error: reject });
          });
          const [idSite, idBat, idSect] = [res.values[2], res.values[3], res.values[4]];
          const lat = Number(res.values[0]), lon = Number(res.values[1]);
          if (isNaN(lat) || isNaN(lon)) {
            errorCount++; errors.push(`Bâtiment ${id}: coordonnées invalides`); processedCount++; return;
          }
          // 2 - Valeur fournie par l'appelant (lecture d'un fond, calcul…)
          const fournie = await fournir(lat, lon, id);
          if (fournie == null) { ignoredCount++; return; }
          if ('ignore' in fournie) {
            ignoredCount++;
            ignored.push(`Bâtiment ${id}: ${fournie.ignore}`);
            return;
          }
          const { valeur, provenance } = fournie;
          // 3a - setValue actuel sans recalcul
          const setResult = await new Promise<{ success: boolean }>((resolve, reject) => {
            this.batService.setValue(this.filterService.group_id, id, paramName, valeur, false, provenance)
              .subscribe({ next: resolve, error: reject });
          });
          if (setResult.success) { successCount++; updatedActualIds.push(id); }
          else { errorCount++; errors.push(`Bâtiment ${id}: échec de la mise à jour`); }
          processedCount++;
          // 3b - Recherche et setValue potentiel
          const potFilters: { filter_name: string; filter_value: string[]; filter_type: string }[] = [];
          if (idSite) potFilters.push({ filter_name: 'Id Site', filter_value: [String(idSite) + '_POT'], filter_type: 'search' });
          if (idBat)  potFilters.push({ filter_name: 'Id Batiment', filter_value: [String(idBat) + '_POT'], filter_type: 'search' });
          if (idSect) potFilters.push({ filter_name: 'Id Section', filter_value: [String(idSect) + '_POT'], filter_type: 'search' });
          if (potFilters.length === 0) return;
          const listResult = await new Promise<any>((resolve, reject) => {
            this.batService.getBatList(this.filterService.group_id, potFilters, []).subscribe({ next: resolve, error: reject });
          });
          const potIds = listResult.batiment_ids || [];
          if (potIds.length === 0) return;
          const potentialId = potIds[0];
          const setPotResult = await new Promise<{ success: boolean }>((resolve) => {
            // Même provenance que le réel : c'est la même interrogation de la
            // même carte, à la position du bâtiment réel.
            this.batService.setValue(this.filterService.group_id, potentialId, paramName, valeur, false, provenance)
              .subscribe({ next: resolve, error: () => resolve({ success: false }) });
          });
          if (setPotResult.success) { potentialSuccessCount++; updatedPotentialIds.push(potentialId); }
          else { potentialErrorCount++; potentialErrors.push(`Potentiel ${potentialId}: échec de la mise à jour`); }
          potentialProcessedCount++;
        } catch (e: any) {
          errorCount++; errors.push(`Bâtiment ${id}: ${e.message || e}`); processedCount++;
        }
      })()));

      // Recalcul batch unique (actuels + potentiels)
      const allUpdated = [...updatedActualIds, ...updatedPotentialIds];
      if (allUpdated.length > 0) {
        await new Promise<void>((resolve) => {
          this.batService.recalculateBuilding(this.filterService.group_id, allUpdated).subscribe({ next: () => resolve(), error: () => resolve() });
        });
      }
    }, -1, progress, false, [], [], false, false, true);

    return {
      processed: processedCount, success: successCount, errors: errorCount,
      errorDetails: errors.slice(0, 10), hasMoreErrors: errors.length > 10,
      successRate: processedCount > 0 ? (successCount / processedCount) * 100 : 0,
      ignored: ignoredCount,
      ignoredDetails: ignored.slice(0, 10), hasMoreIgnored: ignored.length > 10,
      potentialProcessed: potentialProcessedCount, potentialSuccess: potentialSuccessCount, potentialErrors: potentialErrorCount,
      potentialErrorDetails: potentialErrors.slice(0, 10), potentialHasMoreErrors: potentialErrors.length > 10,
      potentialSuccessRate: potentialProcessedCount > 0 ? (potentialSuccessCount / potentialProcessedCount) * 100 : 0
    };
  }

  // ── Origine, absence, masquage : le vocabulaire commun des exports ───────
  //
  // Un export sort de l'application : passé lui, plus personne ne peut
  // rattraper une ambiguïté. Trois défauts se corrigent donc ici, et une fois
  // pour les trois formats.
  //
  // 1. **Aucune colonne d'origine.** Une valeur saisie, un repli de méthode,
  //    une réécriture et une valeur calculée sortaient dans la même colonne,
  //    sous la même forme. `retenue_de` et la provenance disent lesquelles.
  // 2. **Absent et vide confondus.** Le serveur nomme quatre absences ; une
  //    cellule vide en disait une seule — rien du tout.
  // 3. **La sentinelle `-1`.** Elle se lisait « -1 » dans un tableur, c'est-
  //    à-dire comme une note. Elle sort maintenant en cellule vide, le mot
  //    « non évalué » étant porté par la colonne d'origine.
  //
  // S'y ajoute le masquage : un champ `cache` ne doit pas fuir par un CSV, et
  // son absence se compte.

  /** Un appel de lecture, réponse complète — origines comprises. */
  private lireValeurs(
    id: number, noms: string[], prioritizeIndicators: boolean
  ): Promise<BatValuesResponse> {
    return new Promise<BatValuesResponse>((resolve, reject) => {
      this.batService
        .getBatValues(this.filterService.group_id, id, noms, prioritizeIndicators)
        .subscribe({
          next: (res: BatValuesResponse) => resolve(res),
          error: (err: unknown) => reject(err),
        });
    });
  }

  /**
   * Ce qu'une colonne devient dans un export, et ce qu'on écrit de son origine.
   *
   * La nature n'est **jamais** déduite ici : elle vient de la fonction de
   * résolution unique du serveur (`value_resolution.resoudre`), par
   * `valuegetrow`. Une quatrième lecture des tables créerait une quatrième
   * notion de « source ».
   */
  private celluleExportee(
    colonne: string, index: number, reponse: BatValuesResponse | null
  ): CelluleExportee {
    if (!reponse) {
      return { valeur: null, origine: 'non lue (erreur de lecture)', masquee: false, nonEvaluee: false };
    }

    const brut = reponse.values?.[index] ?? null;
    const masquage = reponse.masquage?.[index];

    // Un champ masqué ne sort pas. Il est compté, et la colonne d'origine le dit.
    if (masquage === 'cache') {
      return { valeur: null, origine: 'masquée (non exportée)', masquee: true, nonEvaluee: false };
    }

    const morceaux: string[] = [];

    const retenue = reponse.retenue_de?.[index];
    if (retenue) { morceaux.push(MOT_RETENUE[retenue] ?? retenue); }

    // `null` dans la provenance = origine inconnue, et non « saisie à la
    // main » : c'est l'util partagé qui tient cette distinction.
    const porte = origineMot(reponse.provenance?.[index] ?? null);
    if (porte) { morceaux.push(porte); }

    const absence = reponse.absence?.[index];
    if (absence) { morceaux.push(MOT_ABSENCE[absence] ?? absence); }

    if (masquage === 'lecture_seule') { morceaux.push('lecture seule'); }

    const texte = brut === null || brut === undefined ? '' : String(brut).trim();
    const nonEvaluee = texte === '-1' && MOTIF_SENTINELLE.test(colonne);
    if (nonEvaluee) { morceaux.push('non évalué'); }

    const valeur = (nonEvaluee || texte === '')
      ? null
      : (typeof brut === 'boolean' ? String(brut) : brut);

    return {
      valeur,
      origine: morceaux.length > 0 ? morceaux.join(' · ') : 'inconnue',
      masquee: false,
      nonEvaluee,
    };
  }

  /**
   * Lit un bâtiment en deux appels (entrées puis valeurs calculées) et rend,
   * pour chaque colonne, sa valeur et son origine.
   */
  private async ligneExportee(
    id: number, inputNames: string[], indicatorNames: string[], errors: string[]
  ): Promise<Record<string, CelluleExportee>> {
    let entrees: BatValuesResponse | null = null;
    let calculees: BatValuesResponse | null = null;

    if (inputNames.length > 0) {
      try {
        entrees = await this.lireValeurs(id, inputNames, false);
      } catch (err) {
        errors.push(`Bâtiment ${id} (inputs): ${err instanceof Error ? err.message : String(err)}`);
      }
    }
    if (indicatorNames.length > 0) {
      try {
        calculees = await this.lireValeurs(id, indicatorNames, true);
      } catch (err) {
        errors.push(`Bâtiment ${id} (indicateurs): ${err instanceof Error ? err.message : String(err)}`);
      }
    }

    const ligne: Record<string, CelluleExportee> = {};
    inputNames.forEach((nom, i) => { ligne[nom] = this.celluleExportee(nom, i, entrees); });
    indicatorNames.forEach((nom, i) => { ligne[nom] = this.celluleExportee(nom, i, calculees); });
    return ligne;
  }

  /** Le résumé à dire après un export : *une absence silencieuse est un mensonge.* */
  private resumeExport(
    lignes: Record<string, CelluleExportee>[], headers: string[]
  ): { masquees: number; nonEvaluees: number; phrase: string } {
    let masquees = 0;
    let nonEvaluees = 0;
    for (const ligne of lignes) {
      for (const header of headers) {
        const cellule = ligne[header];
        if (!cellule) { continue; }
        if (cellule.masquee) { masquees++; }
        if (cellule.nonEvaluee) { nonEvaluees++; }
      }
    }
    const morceaux = [
      `${lignes.length} bâtiment(s) exporté(s)`,
      `${masquees} valeur(s) masquée(s), non exportée(s)`,
      `${nonEvaluees} valeur(s) « non évalué » rendue(s) vides`,
    ];
    return { masquees, nonEvaluees, phrase: morceaux.join(' · ') };
  }

  //12 Exemple d'utilisation : export des données des bâtiments filtrés en un fichier csv
  async downloadCSV(
    progress: { value: number; text: string; header?: string } = { value: 0, text: '' },
    types: { inputs: { name: string; type: string; help: string | null; group?: string }[]; calculated_values: { name: string; type: string }[] },
    separator?: string
  ) {
    const lignes: Record<string, CelluleExportee>[] = [];
    const errors: string[] = [];

    // Étape 1: Récupérer les noms des champs
    progress.text = 'Récupération des noms de champs...';
    progress.value = 10;

    // On suppose que 'types' est un objet { inputs: [...], calculated_values: [...] }
    const inputNames = types.inputs.map((input: any) => input.name);
    const indicatorNames = types.calculated_values.map((cv: any) => cv.name);
    const headers: string[] = [...inputNames, ...indicatorNames];

    // Étape 2: Récupérer les données bâtiment par bâtiment pour inputs ET indicateurs sur le même id
    progress.text = 'Récupération des données (inputs + indicateurs)...';
    progress.value = 30;

    // Utilisation de doOperation pour garantir l'exhaustivité
    await this.doOperation(async (id: number) => {
      lignes.push(await this.ligneExportee(id, inputNames, indicatorNames, errors));
      // La progression de l'itération est tenue par `doOperation`, qui connaît
      // le total ; le calcul qui vivait ici divisait par un total resté à zéro.
    }, -1, progress, false, [], [], true, true);

    // Étape 5: Générer le CSV
    progress.text = 'Génération du fichier CSV...';
    progress.value = 90;

    const resume = this.resumeExport(lignes, headers);

    // Un fichier plat n'a pas de second onglet : la colonne d'origine se range
    // donc JUSTE À CÔTÉ de sa valeur. C'est ce qui garantit qu'aucun tri ni
    // aucune suppression de colonne ne puisse les désapparier.
    const headersCSV: string[] = [];
    for (const header of headers) {
      headersCSV.push(header, header + SUFFIXE_ORIGINE);
    }
    // Deux colonnes de bilan par bâtiment, en queue de ligne pour ne pas
    // déplacer les colonnes que des consommateurs lisent par position.
    headersCSV.push('_valeurs_masquees', '_valeurs_non_evaluees');

    const donnees = lignes.map(ligne => {
      const plat: Record<string, string | number | null> = {};
      let masquees = 0;
      let nonEvaluees = 0;
      for (const header of headers) {
        const cellule = ligne[header];
        plat[header] = cellule ? cellule.valeur : null;
        plat[header + SUFFIXE_ORIGINE] = cellule ? cellule.origine : 'inconnue';
        if (cellule?.masquee) { masquees++; }
        if (cellule?.nonEvaluee) { nonEvaluees++; }
      }
      plat['_valeurs_masquees'] = masquees;
      plat['_valeurs_non_evaluees'] = nonEvaluees;
      return plat;
    });

    const csvContent = this.convertToCSV(donnees, headersCSV, separator);

    // Étape 6: Télécharger le fichier
    progress.text = 'Téléchargement du fichier...';
    progress.value = 100;

    console.log('Téléchargement CSV avec ' + lignes.length + ' lignes de données');
    this.downloadFile(csvContent, 'batiments_export.csv');

    // Afficher le bilan, et les erreurs si présentes
    let message = `Export CSV : ${resume.phrase}.\n\n`
      + 'Chaque valeur est suivie de sa colonne « — origine » : saisie, repli, '
      + 'réécriture, indicateur, transversal, aucune — et, quand elle manque, '
      + 'le mot de l\'absence (rien saisi, rien, rien après repli, jamais calculé).';
    if (errors.length > 0) {
      message += `\n\n${errors.length} erreur(s) :\n${errors.slice(0, 10).join('\n')}`;
      if (errors.length > 10) {
        message += `\n... et ${errors.length - 10} autres erreurs.`;
      }
    }
    alert(message);
  }

  private convertToCSV(data: any[], headers: string[], separator?: string): string {
    const csvRows = [];

    // Déterminer le séparateur par défaut si non fourni
    let sep = separator;
    if (!sep) {
      try {
        if (typeof navigator !== 'undefined' && navigator.language && navigator.language.startsWith('fr')) {
          sep = ';';
        } else {
          sep = ',';
        }
      } catch (e) {
        sep = ',';
      }
    }

    // Ajouter les headers
    csvRows.push(headers.join(sep));

    // Ajouter les données
    data.forEach(row => {
      const values = headers.map(header => {
        const value = row[header];
        // Valeur vide pour null/undefined
        if (value === null || value === undefined) {
          return '';
        }
        const stringValue = String(value);
        // Échapper si la valeur contient le séparateur, des guillemets ou des retours à la ligne
        if (stringValue.includes(sep) || stringValue.includes('"') || stringValue.includes('\n')) {
          return `"${stringValue.replace(/"/g, '""')}"`;
        }
        return stringValue;
      });
      csvRows.push(values.join(sep));
    });

    return csvRows.join('\n');
  }

  private downloadFile(content: string, filename: string): void {
    const blob = new Blob([content], { type: 'text/csv;charset=utf-8;' });
    const link = document.createElement('a');
    const url = URL.createObjectURL(blob);
    link.setAttribute('href', url);
    link.setAttribute('download', filename);
    link.style.visibility = 'hidden';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  }

  private downloadBinaryFile(buffer: ArrayBuffer | Uint8Array, filename: string, mimeType: string): void {
    const blob = new Blob([buffer as BlobPart], { type: mimeType });
    const link = document.createElement('a');
    const url = URL.createObjectURL(blob);
    link.setAttribute('href', url);
    link.setAttribute('download', filename);
    link.style.visibility = 'hidden';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  }

  //13 Export des données filtrées en fichier XLSX
  //
  // Choix assumé, différent du CSV : **trois onglets** plutôt qu'une colonne
  // d'origine par valeur. Un parc multi-méthodes porte plusieurs centaines de
  // colonnes ; les doubler rendrait l'onglet de valeurs inutilisable en
  // tableau croisé dynamique, alors que c'est son premier usage. Les deux
  // onglets ont les **mêmes en-têtes dans le même ordre**, et la même ligne
  // décrit le même bâtiment : l'appariement est positionnel et total.
  async downloadXLSX(
    progress: { value: number; text: string; header?: string } = { value: 0, text: '' },
    types: { inputs: { name: string; type: string; help: string | null; group?: string }[]; calculated_values: { name: string; type: string }[] }
  ) {
    const lignes: Record<string, CelluleExportee>[] = [];
    const errors: string[] = [];

    const inputNames = types.inputs.map((i: any) => i.name);
    const indicatorNames = types.calculated_values.map((cv: any) => cv.name);
    const headers: string[] = [...inputNames, ...indicatorNames];

    progress.text = 'Récupération des données...';
    progress.value = 10;

    await this.doOperation(async (id: number) => {
      lignes.push(await this.ligneExportee(id, inputNames, indicatorNames, errors));
    }, -1, progress, false, [], [], true, true);

    progress.text = 'Génération du fichier XLSX...';
    progress.value = 90;

    const LIMITE_CELLULE = 32767;
    const tronquer = (v: string | number | null, col: string, rang: number) => {
      if (typeof v === 'string' && v.length > LIMITE_CELLULE) {
        errors.push(`[tronqué] Ligne ${rang} — "${col}" (${v.length} car.)`);
        return v.slice(0, LIMITE_CELLULE);
      }
      return v;
    };

    const valeurs: any[] = [];
    const origines: any[] = [];
    lignes.forEach((ligne, rang) => {
      const ligneValeurs: any = {};
      const ligneOrigines: any = {};
      for (const header of headers) {
        const cellule = ligne[header];
        ligneValeurs[header] = tronquer(cellule ? cellule.valeur : null, header, rang + 2);
        ligneOrigines[header] = cellule ? cellule.origine : 'inconnue';
      }
      valeurs.push(ligneValeurs);
      origines.push(ligneOrigines);
    });

    const resume = this.resumeExport(lignes, headers);

    const xlsxModule = await import('xlsx');
    const XLSX = (xlsxModule as any).default ?? xlsxModule;
    const wb = XLSX.utils.book_new();

    XLSX.utils.book_append_sheet(
      wb, XLSX.utils.json_to_sheet(valeurs, { header: headers }), 'Bâtiments');
    XLSX.utils.book_append_sheet(
      wb, XLSX.utils.json_to_sheet(origines, { header: headers }), 'Origines');

    // Onglet de lecture : le vocabulaire et les décomptes. Sans lui, « rien »
    // et « jamais calculé » ne seraient que deux mots sans contrat.
    const lecture = [
      ['Comment lire cet export', ''],
      ['', ''],
      ['Onglet « Bâtiments »', 'les valeurs, une ligne par bâtiment'],
      ['Onglet « Origines »', 'la même grille : d\'où vient chaque valeur. Même en-tête, même ligne, même bâtiment.'],
      ['', ''],
      ['Bilan', resume.phrase],
      ['Valeurs masquées', `${resume.masquees} — champs « cache » du groupe : non exportées, ni ici ni ailleurs`],
      ['Valeurs non évaluées', `${resume.nonEvaluees} — la sentinelle -1 sort en cellule vide, « non évalué » en origine`],
      ['', ''],
      ['Vocabulaire d\'origine', ''],
      ['saisie', 'le parc a déclaré, et c\'est ce que le calcul a vu'],
      ['repli', 'le parc s\'est tu, la méthode a substitué sa valeur'],
      ['réécriture', 'le parc a déclaré, la méthode a traduit avant de calculer'],
      ['indicateur', 'la valeur est calculée, pas déclarée'],
      ['transversal', 'la valeur est projetée par un autre module'],
      ['aucune', 'ni saisie ni repli'],
      ['', ''],
      ['Les quatre absences', 'une cellule vide ne dit pas laquelle : le mot est en colonne d\'origine'],
      ['rien saisi', 'pas de saisie, mais un repli a joué'],
      ['rien', 'ni saisie ni repli'],
      ['rien après repli', 'le repli lui-même est vide'],
      ['jamais calculé', 'la méthode n\'a pas tourné — ce n\'est pas une erreur'],
      ['', ''],
      ['Porte d\'entrée', 'second mot de la colonne d\'origine, quand elle est connue'],
      ['origine inconnue', 'la valeur est antérieure à la trace : ce n\'est PAS une saisie attestée'],
    ];
    XLSX.utils.book_append_sheet(wb, XLSX.utils.aoa_to_sheet(lecture), 'Lecture');

    const buffer: Uint8Array = XLSX.write(wb, { bookType: 'xlsx', type: 'array' });

    progress.value = 100;
    this.downloadBinaryFile(buffer, 'batiments_export.xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet');

    let msg = `Export XLSX : ${resume.phrase}.\n\n`
      + 'Trois onglets : « Bâtiments » (valeurs), « Origines » (même grille) '
      + 'et « Lecture » (vocabulaire et décomptes).';
    const truncated = errors.filter(e => e.startsWith('[tronqué]'));
    const otherErrors = errors.filter(e => !e.startsWith('[tronqué]'));
    if (truncated.length > 0) {
      msg += `\n\n⚠️ ${truncated.length} valeur(s) tronquée(s) à ${LIMITE_CELLULE} caractères :\n`
        + truncated.slice(0, 10).join('\n');
      if (truncated.length > 10) msg += `\n... et ${truncated.length - 10} autres.`;
    }
    if (otherErrors.length > 0) {
      msg += `\n\n❌ ${otherErrors.length} erreur(s) :\n${otherErrors.slice(0, 5).join('\n')}`;
    }
    alert(msg);
  }

  //14 Export des données filtrées en fichier GeoJSON
  //
  // Choix assumé, troisième forme : un **bloc d'origines** par entité,
  // `properties_origine`, reflet exact de `properties`. Doubler les clés de
  // `properties` casserait les styles et les filtres des SIG, qui s'écrivent
  // sur des noms de propriété ; un objet frère les laisse intacts.
  async downloadGeoJSON(
    progress: { value: number; text: string; header?: string } = { value: 0, text: '' },
    types: { inputs: { name: string; type: string; help: string | null; group?: string }[]; calculated_values: { name: string; type: string }[] }
  ) {
    const features: any[] = [];
    const lignes: Record<string, CelluleExportee>[] = [];
    const errors: string[] = [];

    const inputNames = types.inputs.map((i: any) => i.name);
    const indicatorNames = types.calculated_values.map((cv: any) => cv.name);
    const headers: string[] = [...inputNames, ...indicatorNames];
    const latKey = inputNames.find((n: string) => n.toLowerCase() === '_latitude_') ?? '_latitude_';
    const lngKey = inputNames.find((n: string) => n.toLowerCase() === '_longitude_') ?? '_longitude_';

    progress.text = 'Récupération des données...';
    progress.value = 10;

    await this.doOperation(async (id: number) => {
      const ligne = await this.ligneExportee(id, inputNames, indicatorNames, errors);
      lignes.push(ligne);

      const properties: any = {};
      const origines: any = {};
      let masquees = 0;
      let nonEvaluees = 0;
      for (const header of headers) {
        const cellule = ligne[header];
        properties[header] = cellule ? cellule.valeur : null;
        origines[header] = cellule ? cellule.origine : 'inconnue';
        if (cellule?.masquee) { masquees++; }
        if (cellule?.nonEvaluee) { nonEvaluees++; }
      }
      properties['_valeurs_masquees'] = masquees;
      properties['_valeurs_non_evaluees'] = nonEvaluees;

      const lat = parseFloat(String(properties[latKey]));
      const lng = parseFloat(String(properties[lngKey]));
      const geometry = (!isNaN(lat) && !isNaN(lng))
        ? { type: 'Point', coordinates: [lng, lat] }
        : null;

      features.push({ type: 'Feature', geometry, properties, properties_origine: origines });
    }, -1, progress, false, [], [], true, true);

    progress.text = 'Génération du fichier GeoJSON...';
    progress.value = 90;

    const resume = this.resumeExport(lignes, headers);
    const geojson = {
      type: 'FeatureCollection',
      // Le contrat de lecture voyage avec le fichier : un GeoJSON se relit
      // des mois plus tard, sans l'application qui l'a produit.
      metadata: {
        bilan: resume.phrase,
        valeurs_masquees: resume.masquees,
        valeurs_non_evaluees: resume.nonEvaluees,
        origine: 'properties_origine porte, pour chaque clé de properties, '
          + 'l\'origine de la valeur : saisie, repli, réécriture, indicateur, '
          + 'transversal, aucune — suivie de la porte d\'entrée quand elle est '
          + 'connue, et du mot de l\'absence (rien saisi, rien, rien après '
          + 'repli, jamais calculé). « masquée (non exportée) » signale un '
          + 'champ caché par le réglage du groupe ; « non évalué » remplace la '
          + 'sentinelle -1, qui ne sort jamais telle quelle.',
      },
      features,
    };
    const content = JSON.stringify(geojson, null, 2);

    progress.value = 100;
    const blob = new Blob([content], { type: 'application/geo+json;charset=utf-8;' });
    const link = document.createElement('a');
    link.setAttribute('href', URL.createObjectURL(blob));
    link.setAttribute('download', 'batiments_export.geojson');
    link.style.visibility = 'hidden';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);

    let message = `Export GeoJSON : ${resume.phrase}.\n\n`
      + 'Chaque entité porte un bloc « properties_origine », reflet de « properties ».';
    if (errors.length > 0) {
      message += `\n\n${errors.length} erreur(s) :\n${errors.slice(0, 5).join('\n')}`;
    }
    alert(message);
  }
}