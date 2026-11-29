import { Component } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { AppFormComponent } from '@shared/app-form/app-form.component';
import { KindService, KindDeletionPreview } from '../../../../services/kind_service'
import { Kind } from '../../../../components/kindEntities';
import { FilterService } from '../../../../shared/filter_service';
import { ExcelService, ExcelSheetsResponse, CalculationAddResponse, BuildingToRecalculate } from '../../../../services/excel_service';
import { BatService } from '../../../../services/bat_service';
import { BackendRequestManager } from '../../../../shared/backend-request-manager';
import { forkJoin, of, from } from 'rxjs';
import { concatMap, delay, finalize } from 'rxjs/operators';
import { ImportErrorsPanelComponent } from '../../../../shared/diagnostic/import-errors-panel.component';
import {
    ImportReportPanelComponent, RapportImport
} from '../../../../shared/diagnostic/import-report-panel.component';
import { ReservedNamesComponent } from '../../../../shared/reserved-names/reserved-names.component';
@Component({
    standalone: true,
    imports: [CommonModule, FormsModule, ImportErrorsPanelComponent,
              ImportReportPanelComponent, ReservedNamesComponent],
    templateUrl: './calculations_import.component.html',
    styleUrls: ['./calculations_import.component.scss']
})
export class CalculationImportComponent {
    datas : {"inputs":{"name":string,"type":string,"help":string|null}[],"calculated_values":{"name":string,"type":string}[]} = {"inputs":[],"calculated_values":[]};
    kind_id : number=-1;
    
    // Propriétés pour la gestion des feuilles Excel
    selectedFile: File | null = null;
    availableSheets: string[] = [];
    selectedInputSheet: string = '';
    selectedIndicatorSheet: string = '';
    headerRowsCount: number = 1;
    isLoadingSheets: boolean = false;
    isProcessing: boolean = false;
    
    // Propriétés pour les résultats d'import
    importResult: CalculationAddResponse | null = null;

    /**
     * Le rapport du vérificateur d'import, rendu par `POST /v1/calculationadd`
     * que l'import ait réussi ou non. Distinct de `importErrors`, qui est le
     * lot brut soumis au panneau d'explication par modèle.
     */
    rapportVerification: RapportImport | null = null;
    nomMethodeVerifiee = '';
    showImportResult: boolean = false;
    
    // Propriétés pour la barre de progression des recalculs
    isRecalculating: boolean = false;
    recalculationProgress: number = 0;
    recalculationTotal: number = 0;
    recalculationCurrent: number = 0;
    recalculationErrors: number = 0;
    recalculationSuccess: number = 0;
    buildingsToRecalculate: BuildingToRecalculate[] = [];
    showRecalculationResults: boolean = false;
    recalculationMessage: string = '';

    // ── Gestion / suppression définitive des kinds existants ────────────────
    allKinds: Kind[] = [];
    isLoadingKinds: boolean = false;
    kindToDelete: Kind | null = null;
    deletionPreview: KindDeletionPreview | null = null;
    isLoadingDeletionPreview: boolean = false;
    deletionConfirmText: string = '';
    isDeletingKind: boolean = false;

    constructor(
        private kindService: KindService, 
        private filterService: FilterService,
        private excelService: ExcelService,
        private batService: BatService,
        private backendRequestManager: BackendRequestManager
    ) {}

    /**
     * Le lot d'erreurs du dernier import refusé, tel que le serveur l'a rendu.
     * Vide tant qu'aucun import n'a échoué avec plus d'une erreur.
     */
    importErrors: unknown[] = [];
    /** Le message de synthèse qui accompagne ce lot. */
    importErrorMessage = '';

    /** Groupe courant, pour le panneau d'analyse. */
    get groupId(): number {
        return this.filterService.group_id;
    }

    ngOnInit() {
        // Nettoie toutes les requêtes en attente au démarrage
        this.backendRequestManager.clean();
        this.kind_id = this.filterService.kind_id;
        this.get_datas();
        this.loadKinds();
    }

    /**
     * Charge la liste des kinds existants (pour la section de suppression).
     */
    loadKinds(): void {
        this.isLoadingKinds = true;
        this.kindService.getKindList().subscribe({
            next: (kinds: Kind[]) => {
                this.allKinds = kinds;
                this.isLoadingKinds = false;
            },
            error: (error: any) => {
                console.error('Erreur lors du chargement des kinds:', error);
                this.isLoadingKinds = false;
            }
        });
    }

    /**
     * Ouvre la boîte de dialogue de suppression pour un kind : charge un aperçu
     * (nombre d'inputs/datas/indicators/metadatas) avant toute confirmation.
     */
    openDeleteKindDialog(kind: Kind): void {
        this.kindToDelete = kind;
        this.deletionPreview = null;
        this.deletionConfirmText = '';
        this.isLoadingDeletionPreview = true;

        // La boîte de dialogue apparaît en bas de la liste des kinds, potentiellement hors
        // champ visible (liste longue) : on l'amène explicitement à l'écran plutôt que de
        // compter sur le défilement manuel de l'utilisateur.
        setTimeout(() => {
            document.querySelector('.delete-kind-modal')?.scrollIntoView({ behavior: 'smooth', block: 'center' });
        });

        this.kindService.previewKindDeletion(kind.id).subscribe({
            next: (preview: KindDeletionPreview) => {
                this.deletionPreview = preview;
                this.isLoadingDeletionPreview = false;
            },
            error: (error: any) => {
                console.error('Erreur lors du chargement de l\'aperçu de suppression:', error);
                this.isLoadingDeletionPreview = false;
                this.showError(error.error?.error || 'Impossible de charger l\'aperçu de suppression.');
                this.cancelDeleteKind();
            }
        });
    }

    /**
     * Ferme la boîte de dialogue de suppression sans rien supprimer.
     */
    cancelDeleteKind(): void {
        this.kindToDelete = null;
        this.deletionPreview = null;
        this.deletionConfirmText = '';
        this.isDeletingKind = false;
    }

    /**
     * Confirme et exécute la suppression définitive du kind sélectionné.
     * Nécessite d'avoir tapé exactement son nom (deletionConfirmText), plus une
     * dernière confirmation navigateur -- suppression irréversible.
     */
    confirmDeleteKind(): void {
        if (!this.kindToDelete || !this.deletionPreview) {
            return;
        }
        if (this.deletionConfirmText !== this.kindToDelete.name) {
            this.showError('Le nom saisi ne correspond pas exactement au nom du kind.');
            return;
        }

        const riskConfirm = window.confirm(
            `🚨 ATTENTION : Cette opération va supprimer DÉFINITIVEMENT le kind ` +
            `"${this.kindToDelete.name}" et tout son contenu ` +
            `(${this.deletionPreview.counts.inputs} inputs, ${this.deletionPreview.counts.datas} données, ` +
            `${this.deletionPreview.counts.indicators} indicateurs, ${this.deletionPreview.counts.metadatas} métadonnées).\n\n` +
            `Cette action est IRRÉVERSIBLE. Les colonnes de données déjà calculées pour les groupes ` +
            `ne sont pas touchées (elles peuvent être partagées avec un autre kind).\n\n` +
            `Assurez-vous d'avoir une sauvegarde récente.\n\n` +
            `Voulez-vous vraiment continuer ?`
        );
        if (!riskConfirm) {
            return;
        }

        this.isDeletingKind = true;
        const kindName = this.kindToDelete.name;
        this.kindService.deleteKind(this.kindToDelete.id, this.deletionConfirmText).subscribe({
            next: () => {
                this.isDeletingKind = false;
                this.showSuccess(`✅ Le kind "${kindName}" a été supprimé définitivement.`);
                this.cancelDeleteKind();
                this.loadKinds();
            },
            error: (error: any) => {
                this.isDeletingKind = false;
                console.error('Erreur lors de la suppression du kind:', error);
                this.showError(error.error?.error || 'Erreur lors de la suppression du kind.');
            }
        });
    }

    get_datas(){
        if (this.filterService.kind_id>=0){
            this.kindService.getColumns(this.filterService.kind_id, this.filterService.group_id).subscribe((data: any) => {
                this.datas = data;
            });
        }
    }

    /**
     * Gère la sélection d'un fichier Excel
     * @param event Event du sélecteur de fichier
     */
    onFileSelected(event: any): void {
        const file: File = event.target.files[0];
        
        if (file) {
            this.selectedFile = file;
            this.loadExcelSheets();
        } else {
            this.resetFileSelection();
        }
    }

    /**
     * Charge la liste des feuilles du fichier Excel sélectionné
     */
    private loadExcelSheets(): void {
        if (!this.selectedFile) return;

        this.isLoadingSheets = true;
        this.availableSheets = [];
        this.selectedInputSheet = '';
        this.selectedIndicatorSheet = '';

        this.excelService.getSheetNames(this.selectedFile).subscribe({
            next: (response: ExcelSheetsResponse) => {
                this.availableSheets = response.sheetnames;
                this.isLoadingSheets = false;
                
                // Sélectionner automatiquement la première feuille si disponible
                if (this.availableSheets.length > 0) {
                    this.selectedInputSheet = this.availableSheets[0];
                    this.selectedIndicatorSheet = this.availableSheets[0];
                }
            },
            error: (error) => {
                console.error('Erreur lors du chargement des feuilles Excel:', error);
                this.isLoadingSheets = false;
                // TODO: Afficher un message d'erreur à l'utilisateur
                alert('Erreur lors du chargement du fichier Excel. Vérifiez que le fichier est valide.');
            }
        });
    }

    /**
     * Remet à zéro la sélection de fichier
     */
    private resetFileSelection(): void {
        this.selectedFile = null;
        this.availableSheets = [];
        this.selectedInputSheet = '';
        this.selectedIndicatorSheet = '';
        this.isLoadingSheets = false;
    }

    /**
     * Gère l'envoi des données d'import
     */
    onSubmit(): void {
        // Validation des champs requis
        if (!this.selectedFile || !this.selectedInputSheet || !this.selectedIndicatorSheet) {
            this.showError('Veuillez sélectionner un fichier et les feuilles nécessaires.');
            return;
        }

        // Validation supplémentaire
        if (this.headerRowsCount < 1 || this.headerRowsCount > 10) {
            this.showError('Le nombre de lignes d\'en-tête doit être entre 1 et 10.');
            return;
        }

        this.isProcessing = true;
        this.showImportResult = false;
        this.importResult = null;
        // Un rapport de la tentative précédente décrirait un autre classeur.
        this.rapportVerification = null;

        console.log('Démarrage de l\'import des calculs:', {
            file: this.selectedFile.name,
            inputSheet: this.selectedInputSheet,
            indicatorSheet: this.selectedIndicatorSheet,
            headerRows: this.headerRowsCount
        });

        // Appel au service pour importer les calculs
        this.excelService.importCalculationsFromSheets(
            this.selectedFile,
            this.selectedInputSheet,
            this.selectedIndicatorSheet,
            this.headerRowsCount
        ).subscribe({
            next: (response: CalculationAddResponse) => {
                console.log('Import réussi:', response);
                this.importResult = response;
                this.showImportResult = true;
                this.isProcessing = false;
                // Le rapport de vérification accompagne **aussi** un import
                // réussi : ce qui est passé en avertissement est ce qu'il
                // faudra surveiller, et c'est le seul moment où quelqu'un le
                // lira.
                this.rapportVerification =
                    (response.rapport as RapportImport | undefined) ?? null;
                this.nomMethodeVerifiee = response.calculation_name ?? 'methode';
                
                // Extraire les bâtiments à recalculer
                this.buildingsToRecalculate = this.excelService.extractBuildingsToRecalculate(response);
                
                this.showSuccess(`Import réussi ! 
                    Calcul "${response.calculation_name}" créé avec :
                    • ${response.summary.inputs_count} données d'entrée
                    • ${response.summary.indicators_count} indicateurs  
                    • ${response.summary.datas_count} données
                    • ${this.buildingsToRecalculate.length} bâtiments à recalculer`);
                
                // Demander si l'utilisateur veut lancer les recalculs
                if (this.buildingsToRecalculate.length > 0) {
                    const confirmRecalc = confirm(
                        `${this.buildingsToRecalculate.length} bâtiments nécessitent un recalcul.\n` +
                        `Voulez-vous lancer les recalculs maintenant ?`
                    );
                    
                    if (confirmRecalc) {
                        this.startRecalculations();
                    }
                }
            },
            error: (error: any) => {
                console.error('Erreur lors de l\'import:', error);
                this.isProcessing = false;

                let errorMessage = 'Erreur lors de l\'import des calculs.';

                if (error.error?.error) {
                    errorMessage = error.error.error;
                } else if (error.message) {
                    errorMessage = error.message;
                }

                // Le lecteur rend désormais TOUTES les erreurs par élément d'un
                // même classeur (`errors`), et non plus seulement la première.
                // Un lot ne se lit pas dans une boîte d'alerte : on l'affiche
                // dans la page, où l'analyse peut s'y appuyer.
                this.importErrors = error.error?.errors ?? [];
                // Le rapport du vérificateur, quand c'est lui qui a refusé.
                // Il dit **ce qui ne s'est pas écrit** avant de dire ce qui est
                // faux : c'est la première chose à lire après vingt lignes
                // rouges.
                this.rapportVerification = error.error?.rapport ?? null;
                if (this.importErrors.length || this.rapportVerification) {
                    this.importErrorMessage = errorMessage;
                } else {
                    this.importErrorMessage = '';
                    this.showError(errorMessage);
                }
            }
        });
    }

    /**
     * Affiche un message d'erreur à l'utilisateur
     */
    private showError(message: string): void {
        alert('❌ Erreur: ' + message);
    }

    /**
     * Affiche un message de succès à l'utilisateur
     */
    private showSuccess(message: string): void {
        alert('✅ ' + message);
    }

    /**
     * Remet à zéro le formulaire complet
     */
    private resetForm(): void {
        this.resetFileSelection();
        this.importResult = null;
        this.rapportVerification = null;
        this.showImportResult = false;
        this.headerRowsCount = 1;
        
        // Reset des propriétés de recalcul
        this.buildingsToRecalculate = [];
        this.isRecalculating = false;
        this.recalculationProgress = 0;
        this.recalculationTotal = 0;
        this.recalculationCurrent = 0;
        this.recalculationErrors = 0;
        this.recalculationSuccess = 0;
        this.showRecalculationResults = false;
        this.recalculationMessage = '';
    }

    /**
     * Ferme le panneau de résultats d'import
     */
    closeImportResult(): void {
        this.showImportResult = false;
        this.importResult = null;
    }

    /**
     * Démarre un nouvel import (reset du formulaire)
     */
    startNewImport(): void {
        this.resetForm();
    }

    /**
     * Lance les recalculs pour tous les bâtiments identifiés
     */
    startRecalculations(): void {
        if (this.buildingsToRecalculate.length === 0) {
            this.showError('Aucun bâtiment à recalculer.');
            return;
        }

        this.isRecalculating = true;
        this.recalculationTotal = this.buildingsToRecalculate.length;
        this.recalculationCurrent = 0;
        this.recalculationProgress = 0;
        this.recalculationErrors = 0;
        this.recalculationSuccess = 0;
        this.showRecalculationResults = false;
        this.recalculationMessage = 'Initialisation des recalculs...';

        console.log(`Démarrage des recalculs pour ${this.recalculationTotal} bâtiments`);

        // Traiter les bâtiments un par un pour éviter la surcharge
        this.processRecalculationsSequentially();
    }

    /**
     * Traite les recalculs de manière séquentielle avec barre de progression
     */
    private processRecalculationsSequentially(): void {
        if (this.recalculationCurrent >= this.buildingsToRecalculate.length) {
            this.finishRecalculations();
            return;
        }

        const currentBuilding = this.buildingsToRecalculate[this.recalculationCurrent];
        this.recalculationMessage = `Calcul du bâtiment ${currentBuilding.building_id} (${this.recalculationCurrent + 1}/${this.recalculationTotal})`;

        console.log(`Recalcul bâtiment ${currentBuilding.building_id} (groupe ${currentBuilding.group_id})`);

        this.batService.calculateAllKinds(currentBuilding.group_id, currentBuilding.building_id)
            .subscribe({
                next: (result) => {
                    this.recalculationCurrent++;
                    this.updateProgress();

                    if (result.status === 'success' || result.status === 'partial_success') {
                        this.recalculationSuccess++;
                        console.log(`✅ Succès bâtiment ${currentBuilding.building_id}: ${result.message}`);
                    } else {
                        this.recalculationErrors++;
                        console.log(`⚠️ Échec partiel bâtiment ${currentBuilding.building_id}: ${result.message}`);
                    }

                    // Petite pause pour éviter la surcharge du serveur
                    setTimeout(() => {
                        this.processRecalculationsSequentially();
                    }, 100);
                },
                error: (error) => {
                    this.recalculationCurrent++;
                    this.recalculationErrors++;
                    this.updateProgress();

                    console.error(`❌ Erreur bâtiment ${currentBuilding.building_id}:`, error);

                    // Continuer même en cas d'erreur
                    setTimeout(() => {
                        this.processRecalculationsSequentially();
                    }, 100);
                }
            });
    }

    /**
     * Met à jour la barre de progression
     */
    private updateProgress(): void {
        this.recalculationProgress = Math.round((this.recalculationCurrent / this.recalculationTotal) * 100);
    }

    /**
     * Finalise le processus de recalcul
     */
    private finishRecalculations(): void {
        this.isRecalculating = false;
        this.showRecalculationResults = true;
        
        const successRate = Math.round((this.recalculationSuccess / this.recalculationTotal) * 100);
        
        this.recalculationMessage = `Recalculs terminés : ${this.recalculationSuccess}/${this.recalculationTotal} réussis (${successRate}%)`;
        
        console.log(`🎉 Recalculs terminés: ${this.recalculationSuccess} succès, ${this.recalculationErrors} erreurs`);
        
        if (this.recalculationErrors === 0) {
            this.showSuccess(`✅ Tous les recalculs ont été effectués avec succès !
                ${this.recalculationSuccess} bâtiments recalculés.`);
        } else if (this.recalculationSuccess > 0) {
            this.showSuccess(`⚠️ Recalculs partiellement réussis :
                • ${this.recalculationSuccess} succès
                • ${this.recalculationErrors} erreurs
                Taux de réussite : ${successRate}%`);
        } else {
            this.showError(`❌ Échec des recalculs :
                Aucun bâtiment n'a pu être recalculé.
                Vérifiez les logs pour plus de détails.`);
        }
    }

    /**
     * Annule les recalculs en cours
     */
    cancelRecalculations(): void {
        if (this.isRecalculating) {
            const confirm = window.confirm('Êtes-vous sûr de vouloir annuler les recalculs en cours ?');
            if (confirm) {
                this.isRecalculating = false;
                this.recalculationMessage = 'Recalculs annulés par l\'utilisateur';
                this.showRecalculationResults = true;
            }
        }
    }

    /**
     * Relance les recalculs manuellement
     */
    retryRecalculations(): void {
        if (this.buildingsToRecalculate.length > 0) {
            this.startRecalculations();
        }
    }

    /**
     * Ferme le panneau de résultats de recalcul
     */
    closeRecalculationResults(): void {
        this.showRecalculationResults = false;
    }

}
