import { BatService } from '../../services/bat_service';
import { FilterService } from '../filter_service';
import { BackendRequestManager } from '../backend-request-manager';
import { MultiServiceManager } from '../recursive_call_manager';

export class CleanDataRecursiveCall {
  private multiServiceManager: MultiServiceManager;

  constructor(
    private batService: BatService,
    private filterService: FilterService,
    private backendRequestManager: BackendRequestManager
  ) {
    this.multiServiceManager = new MultiServiceManager(
      this.batService,
      null,
      null,
      null,
      this.filterService,
      this.backendRequestManager
    );
  }

  async loadAllDistinctValues(paramName: string): Promise<string[]> {
    const valuesSet = new Set<string>();
    await this.multiServiceManager.applyToValues(
      [paramName],
      (values: (string | number | null)[]) => {
        if (values[0] !== null && values[0] !== undefined && values[0] !== '') {
          valuesSet.add(String(values[0]));
        }
      },
      { value: 0, text: '' },
      undefined,
      false,
      true
    );
    return Array.from(valuesSet).sort();
  }

  async loadAllDistinctValuesMulti(paramNames: string[]): Promise<{ [colName: string]: string[] }> {
    const valuesSets: { [colName: string]: Set<string> } = {};
    paramNames.forEach(name => valuesSets[name] = new Set<string>());
    await this.multiServiceManager.applyToValues(
      paramNames,
      (values: (string | number | null)[]) => {
        values.forEach((val, idx) => {
          const col = paramNames[idx];
          if (val !== null && val !== undefined && val !== '') {
            valuesSets[col].add(String(val));
          }
        });
      },
      { value: 0, text: '' },
      undefined,
      false,
      true // waitforendofallrequests — attend que toutes les réponses HTTP arrivent avant de lire valuesSets
    );
    const result: { [colName: string]: string[] } = {};
    paramNames.forEach(name => {
      result[name] = Array.from(valuesSets[name]).sort();
    });
    return result;
  }

  /**
   * Pour chaque bâtiment filtré, vérifie les valeurs des colonnes de type select
   * et remplace celles qui sont mappées vers une valeur différente.
   */
  async applyMapping(
    mapping: { [colName: string]: { [distinctValue: string]: string } },
    allColNames: string[],
    progress: { value: number; text: string }
  ): Promise<{ updated: number; skipped: number }> {
    let updated = 0;
    let skipped = 0;

    // Seules les colonnes avec au moins un remapping réel à effectuer
    const colsToProcess = allColNames.filter(col => {
      const colMapping = mapping[col];
      return colMapping && Object.keys(colMapping).length > 0;
    });

    if (colsToProcess.length === 0) {
      return { updated: 0, skipped: 0 };
    }

    await this.multiServiceManager.doOperation(
      async (id: number) => {
        // Lecture des valeurs actuelles pour toutes les colonnes en une seule requête
        const res = await new Promise<{ values: (string | number | boolean | null)[] }>((resolve, reject) => {
          this.batService.getBatValues(this.filterService.group_id, id, colsToProcess, false)
            .subscribe({ next: resolve, error: reject });
        });

        for (let i = 0; i < colsToProcess.length; i++) {
          const col = colsToProcess[i];
          const raw = res.values[i];
          const currentValue = raw !== null && raw !== undefined ? String(raw) : '';
          const colMapping = mapping[col];

          if (!colMapping || !(currentValue in colMapping)) {
            skipped++;
            continue;
          }

          const targetValue = colMapping[currentValue];
          if (targetValue === currentValue) {
            skipped++;
            continue;
          }

          await new Promise<void>((resolve) => {
            this.batService.setValue(this.filterService.group_id, id, col, targetValue, false)
              .subscribe({
                next: () => { updated++; resolve(); },
                error: () => { skipped++; resolve(); }
              });
          });
        }
      },
      -1,
      progress,
      false, // all — respecte les filtres actifs
      [],
      [],
      true,  // waitforcurrentsrequestsbeforefetchnext
      true   // waitforendofallrequests
    );

    return { updated, skipped };
  }
}
