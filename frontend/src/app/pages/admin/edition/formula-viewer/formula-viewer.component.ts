import { Component, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { forkJoin } from 'rxjs';
import { map } from 'rxjs/operators';
import { GroupKindSelectorComponent } from '../../../../shared/group-kind-selector/group-kind-selector.component';
import { FormulaService } from '../../../../services/formula_service';
import { KindService } from '../../../../services/kind_service';
import { BatService } from '../../../../services/bat_service';
import { FormulaListItem, FormulaTreeResponse, FormulaValuesResponse } from './formula-node.model';
import { FormulaNodeViewComponent, ExpandAllSignal } from './formula-node-view/formula-node-view.component';
import { FormulaCatalogViewComponent } from './formula-catalog-view/formula-catalog-view.component';
import { colonnesDeLArbre, FormulaViewContext, ValeursParColonne } from './formula-values.util';

// Un indicateur de la liste, avec le kind auquel il appartient : nécessaire
// en mode "Toutes les méthodes de calcul" où la liste agrège plusieurs kinds
// et où chaque clic doit charger la formule dans le bon kind_id.
interface IndicatorListItem extends FormulaListItem {
  kindId: number;
  kindName: string;
}

/**
 * Les deux vues de l'arbre.
 *
 * `structure` : la méthode, sans aucune valeur — c'est la seule vue possible
 * sans bâtiment, et l'écran le dit au lieu de laisser croire qu'il n'y a rien
 * à voir. `chemin` : le mode B du § 4.4, où la branche prise est marquée.
 */
export type VueFormule = 'structure' | 'chemin';

/** Nombre d'enregistrements proposés dans le sélecteur de bâtiment. */
const BAT_LIMIT = 500;

@Component({
  selector: 'app-formula-viewer',
  standalone: true,
  imports: [
    CommonModule, FormsModule, GroupKindSelectorComponent,
    FormulaNodeViewComponent, FormulaCatalogViewComponent,
  ],
  templateUrl: './formula-viewer.component.html',
  styleUrls: ['./formula-view.scss'],
})
export class FormulaViewerComponent implements OnInit {
  kindId: number = -1;
  groupId: number = -1;

  indicators: IndicatorListItem[] = [];
  isLoadingList = false;
  listError = '';
  searchTerm = '';
  private indicateursFiltres: IndicatorListItem[] = [];

  selectedIndicatorId: number | null = null;
  selectedIndicatorName = '';
  /** Le kind de l'indicateur affiché — pas celui du sélecteur, qui peut valoir -1. */
  selectedKindId: number | null = null;

  tree: FormulaTreeResponse | null = null;
  isLoadingTree = false;
  treeError = '';

  vue: VueFormule = 'structure';
  legendeVisible = true;
  excelVisible = false;

  batiments: number[] = [];
  batId: number | null = null;
  isLoadingBatiments = false;
  batimentsError = '';
  readonly batLimit = BAT_LIMIT;

  valeurs: FormulaValuesResponse | null = null;
  valeursParColonne: ValeursParColonne = {};
  isLoadingValeurs = false;
  valeursError = '';

  /** Ce que tout l'arbre partage. Remplacé — jamais muté — à chaque changement. */
  ctx: FormulaViewContext = { defs: {}, valeurs: {}, chemin: false };

  expandAllSignal: ExpandAllSignal | null = null;
  private expandAllNonce = 0;

  constructor(
    private formulaService: FormulaService,
    private kindService: KindService,
    private batService: BatService,
  ) {}

  ngOnInit(): void {
    // Le sélecteur pré-sélectionne "Toutes les méthodes de calcul" (kind_id=-1)
    // par défaut sans émettre kindChanged tant que l'utilisateur n'a pas
    // touché la liste déroulante : on charge donc nous-mêmes l'état initial
    // pour que la page affiche quelque chose dès l'arrivée.
    this.onKindChanged(this.kindId);
  }

  /**
   * La liste filtrée, **mémoïsée**.
   *
   * Un accesseur qui rendrait un tableau neuf à chaque appel est lié à
   * `*ngFor` : sa référence changerait à chaque cycle de détection, ce qui
   * déclenche `NG0100` en mode développement et refait le différentiel de
   * liste pour rien. Le filtre est donc recalculé quand la saisie ou la liste
   * changent, et pas autrement.
   */
  get filteredIndicators(): IndicatorListItem[] {
    return this.indicateursFiltres;
  }

  onRechercheChanged(terme: string): void {
    this.searchTerm = terme ?? '';
    this.recalculerFiltre();
  }

  private recalculerFiltre(): void {
    const terme = this.searchTerm.trim().toLowerCase();
    if (!terme) {
      this.indicateursFiltres = this.indicators;
      return;
    }
    this.indicateursFiltres = this.indicators.filter(i =>
      (i.name || '').toLowerCase().includes(terme)
      || (i.kindName || '').toLowerCase().includes(terme)
    );
  }

  // --- Sélections ----------------------------------------------------------

  onSelectionReady(selection: { groupId: number; kindId: number }): void {
    this.groupId = selection.groupId;
    this.chargerBatiments();
    if (selection.kindId !== this.kindId) {
      this.onKindChanged(selection.kindId);
    }
  }

  onGroupChanged(groupId: number): void {
    this.groupId = groupId;
    // Changer de parc invalide le bâtiment choisi, donc les valeurs.
    this.chargerBatiments();
    this.chargerValeurs();
  }

  onKindChanged(kindId: number): void {
    this.kindId = kindId;
    this.selectedIndicatorId = null;
    this.selectedIndicatorName = '';
    this.selectedKindId = null;
    this.tree = null;
    this.treeError = '';
    this.indicators = [];
    this.searchTerm = '';
    this.recalculerFiltre();
    this.oublierValeurs();
    this.majContexte();
    if (kindId === -1) {
      this.loadAllKindsIndicatorList();
    } else {
      this.loadIndicatorList(kindId);
    }
  }

  onBatChanged(batId: number | null): void {
    this.batId = batId;
    this.chargerValeurs();
  }

  choisirVue(vue: VueFormule): void {
    if (this.vue === vue) {
      return;
    }
    this.vue = vue;
    this.chargerValeurs();
  }

  // --- Listes --------------------------------------------------------------

  private loadIndicatorList(kindId: number): void {
    this.isLoadingList = true;
    this.listError = '';
    this.formulaService.getFormulaList(kindId).subscribe({
      next: (list) => {
        this.indicators = list.map(item => ({ ...item, kindId, kindName: '' }));
        this.recalculerFiltre();
        this.isLoadingList = false;
      },
      error: (err: unknown) => {
        this.listError = this.messageErreur(err, 'Erreur lors du chargement des indicateurs.');
        this.isLoadingList = false;
      }
    });
  }

  /** Mode "Toutes les méthodes de calcul" : une requête de liste par kind, en parallèle. */
  private loadAllKindsIndicatorList(): void {
    this.isLoadingList = true;
    this.listError = '';
    this.kindService.getKindList().subscribe({
      next: (kinds) => {
        if (kinds.length === 0) {
          this.indicators = [];
          this.recalculerFiltre();
          this.isLoadingList = false;
          return;
        }
        const requests = kinds.map(kind =>
          this.formulaService.getFormulaList(kind.id).pipe(
            map(list => list.map(item => ({ ...item, kindId: kind.id, kindName: kind.name })))
          )
        );
        forkJoin(requests).subscribe({
          next: (perKindLists) => {
            this.indicators = perKindLists
              .flat()
              .sort((a, b) => a.kindName.localeCompare(b.kindName) || a.name.localeCompare(b.name));
            this.recalculerFiltre();
            this.isLoadingList = false;
          },
          error: (err: unknown) => {
            this.listError = this.messageErreur(err, 'Erreur lors du chargement des indicateurs.');
            this.isLoadingList = false;
          }
        });
      },
      error: (err: unknown) => {
        this.listError = this.messageErreur(err, 'Erreur lors du chargement des méthodes de calcul.');
        this.isLoadingList = false;
      }
    });
  }

  private chargerBatiments(): void {
    this.batiments = [];
    this.batId = null;
    this.batimentsError = '';
    if (this.groupId === -1) {
      return;
    }
    this.isLoadingBatiments = true;
    // La liste des enregistrements du parc vient du service existant : aucune
    // requête nouvelle n'est inventée ici, et aucun second chemin de lecture.
    this.batService.getBatList(this.groupId, [], [], 0, BAT_LIMIT).subscribe({
      next: (res) => {
        this.batiments = res.batiment_ids ?? [];
        this.isLoadingBatiments = false;
      },
      error: (err: unknown) => {
        this.batimentsError = this.messageErreur(err, 'Erreur lors du chargement du parc.');
        this.isLoadingBatiments = false;
      }
    });
  }

  // --- Arbre et valeurs ----------------------------------------------------

  selectIndicator(item: IndicatorListItem): void {
    this.selectedIndicatorId = item.id;
    this.selectedIndicatorName = item.kindName ? `${item.name} (${item.kindName})` : item.name;
    this.selectedKindId = item.kindId;
    this.tree = null;
    this.treeError = '';
    this.isLoadingTree = true;
    this.oublierValeurs();
    this.majContexte();
    this.formulaService.getFormulaTree(item.id, item.kindId).subscribe({
      next: (res) => {
        this.tree = res;
        this.isLoadingTree = false;
        this.majContexte();
        this.chargerValeurs();
      },
      error: (err: unknown) => {
        this.treeError = this.messageErreur(err, 'Erreur lors du chargement de la formule.');
        this.isLoadingTree = false;
        this.majContexte();
      }
    });
  }

  /**
   * Les valeurs du bâtiment choisi, pour les colonnes que l'arbre cite.
   *
   * `refs` sont les `column` de l'arbre, produits par le `simplify()` du
   * backend : jamais recalculés ici. Sans bâtiment, sans parc ou en mode
   * structure, l'écran oublie les valeurs et le dit.
   */
  private chargerValeurs(): void {
    this.oublierValeurs();
    // Capturés dans des variables locales : le rétrécissement de type d'une
    // propriété de `this` se perd au premier appel, et ces trois-là sont
    // nullables.
    const tree = this.tree;
    const groupId = this.groupId;
    const kindId = this.selectedKindId;
    const batId = this.batId;
    if (!tree || this.vue !== 'chemin' || batId === null
        || groupId === -1 || kindId === null) {
      this.majContexte();
      return;
    }
    const refs = colonnesDeLArbre(tree.root, tree.defs);
    if (refs.length === 0) {
      this.valeursError = 'Cette formule ne cite aucune colonne : il n\'y a aucune '
        + 'valeur à demander. L\'arbre reste en structure.';
      this.majContexte();
      return;
    }
    this.isLoadingValeurs = true;
    this.formulaService
      .getFormulaValues(groupId, kindId, batId, refs)
      .subscribe({
        next: (res) => {
          this.valeurs = res;
          const index: ValeursParColonne = {};
          for (const valeur of res.valeurs ?? []) {
            index[valeur.ref] = valeur;
          }
          this.valeursParColonne = index;
          this.isLoadingValeurs = false;
          this.majContexte();
        },
        error: (err: unknown) => {
          this.valeursError = this.messageErreur(err, 'Erreur lors du chargement des valeurs.');
          this.isLoadingValeurs = false;
          this.majContexte();
        }
      });
  }

  private oublierValeurs(): void {
    this.valeurs = null;
    this.valeursParColonne = {};
    this.valeursError = '';
    this.isLoadingValeurs = false;
  }

  /**
   * Reconstruit le contexte partagé.
   *
   * Un objet NEUF, jamais une mutation : c'est son changement d'identité qui
   * fait recalculer les verdicts et les natures dans tous les nœuds déjà
   * rendus, sans toucher à leur état de pliage.
   */
  private majContexte(): void {
    this.ctx = {
      defs: this.tree?.defs ?? {},
      valeurs: this.valeursParColonne,
      chemin: this.vue === 'chemin' && this.valeurs !== null,
    };
  }

  // --- Ce que l'écran dit de lui-même --------------------------------------

  /** Pourquoi l'écran reste en structure alors que le mode « chemin » est demandé. */
  get phraseModeStructure(): string | null {
    if (this.vue !== 'chemin') {
      return null;
    }
    if (this.groupId === -1) {
      return 'Aucun parc sélectionné : l\'écran reste en mode structure.';
    }
    if (this.batId === null) {
      return 'Aucun bâtiment choisi : l\'écran reste en mode structure. Choisissez '
        + 'un bâtiment pour que la branche prise soit marquée et les conditions '
        + 'valorisées avec leurs deux opérandes.';
    }
    if (!this.selectedIndicatorId) {
      return 'Aucun indicateur sélectionné.';
    }
    return null;
  }

  /** Les cellules où la troncature a frappé, en une phrase. */
  get cellulesTronquees(): string {
    return (this.tree?.depth_limited?.at ?? []).join(' · ');
  }

  get cycles(): string {
    return (this.tree?.cycles ?? []).join(' · ');
  }

  get aDesCatalogues(): boolean {
    return !!this.tree && Object.keys(this.tree.catalogs ?? {}).length > 0;
  }

  expandAllNodes(): void {
    this.expandAllSignal = { nonce: ++this.expandAllNonce, expand: true };
  }

  collapseAllNodes(): void {
    this.expandAllSignal = { nonce: ++this.expandAllNonce, expand: false };
  }

  basculerLegende(): void {
    this.legendeVisible = !this.legendeVisible;
  }

  basculerExcel(): void {
    this.excelVisible = !this.excelVisible;
  }

  chevron(ouvert: boolean): string {
    return ouvert ? 'pi pi-chevron-down' : 'pi pi-chevron-right';
  }

  /** Le message d'une erreur HTTP, sans jamais recourir à `any`. */
  private messageErreur(err: unknown, defaut: string): string {
    const detail = err as { error?: { error?: string }; message?: string } | null;
    return detail?.error?.error || detail?.message || defaut;
  }
}
