import { Component } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { CommonModule } from '@angular/common';
import { GroupKindSelectorComponent } from '../../../../shared/group-kind-selector/group-kind-selector.component';
import { FilterService } from '../../../../shared/filter_service';
import {
    BatService, BatValuesResponse, ValueMasquage, ValueProvenance, ValueSource,
} from '../../../../services/bat_service';
import { TableRecursiveCall } from '../../../../shared/recursive_call/table_recursive_call';
import { MultiServiceManager } from '../../../../shared/recursive_call_manager';
import { BackendRequestManager } from '../../../../shared/backend-request-manager';
import { CalculationErrorsResponse } from '../../../../models/calculation-errors.model';
import { RolesService } from '../../../../services/roles_service';
import {
    ProvenanceNoteComponent
} from '../../../../shared/provenance/provenance-note.component';
import {
    estSourcee, origineConnue,
} from '../../../../shared/provenance/provenance.util';
import {
    NatureValeur, aUneValeur, absenceMot, natureIcone, natureMot, natureTon,
    sourceMot, sourcePhrase, texteValeur,
} from '../../../../shared/provenance/nature-valeur.util';

/** Pourquoi une cellule ne se saisit pas — une cause, un mot, une icône. */
export interface CauseVerrou {
    mot: string;
    phrase: string;
    icone: string;
}

/**
 * Tout ce qu'une cellule doit dire, calculé en **un** appel.
 *
 * Le gabarit appelait une méthode par signal et par widget, soit une dizaine
 * d'appels par cellule à chaque cycle de détection — sur un tableau de cent
 * lignes et cinquante colonnes, c'est cinq mille cellules. Un seul descripteur
 * par cellule, lu par `*ngIf="marqueurs(l, c) as m"`, ramène cela à un appel.
 */
export interface MarqueursCellule {
    /** Le réglage du groupe retire cette valeur de l'affichage. */
    cachee: boolean;
    /** La case est vide — `0` et `false` ne le sont pas. */
    vide: boolean;
    /** Pourquoi elle ne se saisit pas, ou `null` si elle se saisit. */
    verrou: CauseVerrou | null;
    /** Le marqueur d'origine ou de nature : un mot, une icône, un ton. */
    mot: string | null;
    icone: string;
    ton: string;
    provenance: ValueProvenance | null;
    nature: NatureValeur | null;
    /** La suggestion sous une case vide, et d'où elle vient. */
    suggestion: string | null;
    suggestionMot: string | null;
    suggestionPhrase: string | null;
    /** Le libellé de l'option vide d'une liste déroulante. */
    hint: string;
    /** « calcul en échec » · « cause possible » · `null`. */
    erreur: string | null;
    /**
     * Le mot qui **remplace** le nombre dans une case vide en lecture seule.
     *
     * Un vide typographique est interdit : « rien saisi », « rien », « rien,
     * après repli » et « jamais calculé » ne disent pas la même chose, et une
     * case blanche les confondait tous les quatre avec une colonne absente de
     * la méthode.
     */
    absence: string | null;
}

@Component({
    standalone: true,
    imports: [
        CommonModule, FormsModule, GroupKindSelectorComponent,
        ProvenanceNoteComponent,
    ],
    templateUrl: './table.component.html',
    styleUrls: ['./table.component.scss']
    // providers supprimé : MultiServiceManager est injecté globalement
})
export class TableComponent {
    names: string[] = [];
    helps: string[] = [];
    types: string[] = [];
    nrowpages: number = 10;
    pagenum: number = 1;
    totalBuildings: number = 0;
    bats: { id: number, datas: (string|number|boolean|null)[] }[] = [];
    batsPlaceholders: { id: number, datas: (string|number|boolean|null)[] }[] = []; // Données avec priorisation des indicateurs pour placeholders
    isUpdating: { [key: string]: boolean } = {};
    isDownloading = false;
    isLoading = false;
    downloadProgress = { value: 0, text: '' };

    // ─── Ce que le tableau jetait ────────────────────────────────────────────
    //
    // `provenance`, `sources`, `masquage` et `transversal` étaient produits par
    // le serveur pour CHAQUE valeur de ce tableau, et parsés dans le vide : une
    // valeur écrite par un enrichissement, un OCR, une cartographie ou un
    // import s'affichait en texte noir, exactement comme une saisie humaine
    // vérifiée. Tout est indexé par id de bâtiment, car ici chaque LIGNE est un
    // bâtiment distinct, puis par indice de colonne — l'alignement sur
    // `param_names` est le contrat de la réponse.

    /** D'où vient la valeur affichée (lecture inputs d'abord). */
    private provenanceByBat = new Map<number, (ValueProvenance | null)[]>();
    /** Ce que le réglage du groupe fait de la valeur affichée. */
    private masquageByBat = new Map<number, ValueMasquage[]>();
    /** La nature : qui fournit le nombre que le calcul a vu. */
    private natureByBat = new Map<number, NatureValeur[]>();
    /** Colonnes réservées à la transversalité : module producteur et date. */
    private transversalByBat = new Map<number, ({ module?: string; date: string | null } | null)[]>();
    /**
     * De quelle table vient la SUGGESTION (lecture indicateurs d'abord) :
     * c'est ce tableau qui lève l'ambiguïté du placeholder gris, « 1250 »
     * n'ayant jamais dit s'il était un indicateur calculé ou un défaut.
     */
    private suggestionSourceByBat = new Map<number, ValueSource[]>();

    /**
     * Les avertissements du serveur. `BatValuesResponse.warning` existait et
     * personne ne le lisait : un parc sans table d'indicateurs rendait un
     * tableau vide, sans un mot.
     */
    avertissements: string[] = [];

    private stickyColumnNames = ["Nom établissement", "Adresse", "Commune"];
    stickyColumnIndices: number[] = [];

    // ─── Erreurs du dernier calcul, par bâtiment (GET /v1/calculationerrors) ─────
    // Le tableau affiche inputs ET valeurs calculées : les colonnes calculées en
    // échec passent en rouge, les inputs dont elles dépendent en jaune. Indexé par
    // id de bâtiment, car ici chaque LIGNE est un bâtiment distinct (contrairement
    // au formulaire, qui agrège une sélection).
    private errorsByBat: Map<number, { red: Set<string>, yellow: Set<string> }> = new Map();
    
    private tableRecursiveCall: TableRecursiveCall;
    /**
     * Sert uniquement à obtenir les ids de la page courante.
     *
     * Les deux chargements de page passaient par `TableRecursiveCall`, qui ne
     * garde que `.values` de chaque réponse — tout le reste était perdu avant
     * d'arriver ici, et ce fichier-là appartient à un autre chantier. Les deux
     * lectures sont donc faites ici, avec le MÊME nombre de requêtes qu'avant
     * (deux par bâtiment), et une requête `batlist` de moins : l'ancienne
     * version redemandait les ids pour la seconde passe, et faisait reposer
     * l'appariement des deux passes sur l'hypothèse que les deux listes
     * revenaient dans le même ordre.
     */
    private multiServiceManager: MultiServiceManager;

    constructor(
        private batService: BatService,
        private filterService: FilterService,
        private backendRequestManager: BackendRequestManager,
        public rolesService: RolesService
    ) {
        this.tableRecursiveCall = new TableRecursiveCall(
            this.batService,
            this.filterService,
            this.backendRequestManager
        );
        this.multiServiceManager = new MultiServiceManager(
            this.batService,
            null, // BuildingApiService non utilisé
            null, // ConsumptionService non utilisé
            null, // MapService non utilisé
            this.filterService,
            this.backendRequestManager
        );
    }
    
    // Suppression de getAllBuildingIds : remplacé par MultiServiceManager.getFilteredRecordIds
    
    ngOnInit() {
        // Les données seront chargées via onSelectionReady()
    }
    
    private loadData(): void {
        this.backendRequestManager.clean();
        this.tableRecursiveCall.getFieldNames().then(data => {
            this.names = [...data.inputs.map(i => i.name), ...data.calculated_values.map(i => i.name)];
            this.helps = data.inputs.map(input => input.help ? input.help : "");
            this.types = data.inputs.map(input => input.type);
            this.stickyColumnIndices = this.names.map((name, index) => this.stickyColumnNames.includes(name) ? index : -1).filter(i => i >= 0);
            this.refreshBats();
        }).catch(error => {
            console.error('Erreur lors de la récupération des noms de champs:', error);
        });
    }
    
    onSelectionReady(selection: {groupId: number, kindId: number}): void {
        console.log('✅ Sélection groupe/kind prête:', selection);
        this.loadData();
    }
    
    onGroupChanged(groupId: number): void {
        console.log('🔄 Groupe changé:', groupId);
        this.loadData();
    }
    
    onKindChanged(kindId: number): void {
        console.log('🔄 Kind changé:', kindId);
        this.loadData();
    }

    onFiltersChanged(): void {
        this.loadData();
    }

    private async refreshBats() {
        this.isLoading = true;
        this.oublierNatures();
        try {
            this.totalBuildings = await this.tableRecursiveCall.getFilteredCount();
            const offset = Number(this.nrowpages) * (Number(this.pagenum) - 1);
            const ids = await this.multiServiceManager.getFilteredRecordIds(
                offset, Number(this.nrowpages));
            // Les deux lectures que faisait TableRecursiveCall, en gardant
            // cette fois tout ce que le serveur dit de chaque valeur. Les
            // tableaux sont construits à part puis posés d'un coup : écrire
            // directement dans `this.bats` ferait écrire une page périmée
            // par-dessus la suivante si l'utilisateur pagine deux fois de
            // suite.
            const [valeurs, suggestions] = await Promise.all([
                this.chargerValeurs(ids),
                this.chargerSuggestions(ids),
            ]);
            this.bats = valeurs;
            this.batsPlaceholders = suggestions;
        } catch (error) {
            console.error('Erreur lors du rafraîchissement des bâtiments:', error);
            this.bats = [];
            this.batsPlaceholders = [];
            this.totalBuildings = 0;
            this.oublierNatures();
        } finally {
            this.isLoading = false;
        }
        // pour les indicateurs, remplace la valeur réelle par celle du placeholder seulement si c'est un indicateur
        // On suppose que les indicateurs sont à la fin de this.names, après les inputs
        const nInputs = this.types.length; // types.length correspond au nombre d'inputs
        this.bats = this.bats.map((bat, index) => {
            const placeholder = this.batsPlaceholders[index];
            if (placeholder) {
                bat.datas = bat.datas.map((value, colIndex) => {
                    // Si colIndex >= nInputs, c'est un indicateur
                    if (colIndex >= nInputs) {
                        const placeholderValue = placeholder.datas[colIndex];
                        return placeholderValue !== null ? placeholderValue : value;
                    } else {
                        return value;
                    }
                });
            }
            return bat;
        });

        this.loadCalculationErrors();
    }

    /** Tout ce qui décrit les valeurs de la page précédente est oublié. */
    private oublierNatures(): void {
        this.provenanceByBat = new Map();
        this.masquageByBat = new Map();
        this.natureByBat = new Map();
        this.transversalByBat = new Map();
        this.suggestionSourceByBat = new Map();
        this.notesOuvertes = new Set();
        this.avertissements = [];
    }

    /**
     * Les valeurs saisies, **et** d'où chacune vient.
     *
     * Lecture « inputs d'abord » : c'est celle qui décrit ce que l'utilisateur
     * modifie. Le masquage en dépend — il se calcule sur la valeur qui occupe
     * le champ, et un champ vide est toujours visible, donc le lire sur la
     * passe « indicateurs d'abord » cacherait des cases qu'il reste à remplir.
     */
    private async chargerValeurs(
            ids: number[]): Promise<{ id: number, datas: (string|number|boolean|null)[] }[]> {
        const lignes = ids.map(id => ({ id, datas: [] as (string|number|boolean|null)[] }));
        await Promise.all(ids.map(async (batId, index) => {
            try {
                const data = await this.batService.getBatValues(
                    this.filterService.group_id, batId, this.names, false,
                    // Avec le kind, le serveur peut **nommer** la valeur de
                    // repli de la méthode : « repli : 2,70 » plutôt que
                    // « repli appliqué » sans sa valeur.
                    this.filterService.kind_id,
                ).toPromise();
                if (!data) { return; }
                lignes[index].datas = (data.values || []).map(
                    v => typeof v === 'boolean' ? String(v) : v);
                if (data.provenance) { this.provenanceByBat.set(batId, data.provenance); }
                if (data.masquage) { this.masquageByBat.set(batId, data.masquage); }
                if (data.transversal) { this.transversalByBat.set(batId, data.transversal); }
                this.natureByBat.set(batId, this.naturesDeLigne(data));
                this.ajouterAvertissement(data.warning);
            } catch (error) {
                console.error(`Erreur chargement bâtiment ${batId}:`, error);
            }
        }));
        return lignes;
    }

    /**
     * Les suggestions, **et** de quelle table chacune vient.
     *
     * Lecture « indicateurs d'abord » : `sources` y vaut `indicators` pour un
     * indicateur calculé et `defaults` pour une valeur retenue par la méthode.
     * C'est exactement la distinction que le placeholder gris effaçait.
     */
    private async chargerSuggestions(
            ids: number[]): Promise<{ id: number, datas: (string|number|boolean|null)[] }[]> {
        const lignes = ids.map(id => ({ id, datas: [] as (string|number|boolean|null)[] }));
        await Promise.all(ids.map(async (batId, index) => {
            try {
                const data = await this.batService.getBatValues(
                    this.filterService.group_id, batId, this.names, true,
                    this.filterService.kind_id,
                ).toPromise();
                if (!data) { return; }
                lignes[index].datas = (data.values || []).map(
                    v => typeof v === 'boolean' ? String(v) : v);
                if (data.sources) { this.suggestionSourceByBat.set(batId, data.sources); }
                this.ajouterAvertissement(data.warning);
            } catch (error) {
                console.error(`Erreur chargement suggestions du bâtiment ${batId}:`, error);
            }
        }));
        return lignes;
    }

    /** Les tableaux de nature d'une réponse, rangés par indice de colonne. */
    private naturesDeLigne(data: BatValuesResponse): NatureValeur[] {
        const natures: NatureValeur[] = [];
        for (let i = 0; i < this.names.length; i++) {
            natures.push({
                source: data.sources?.[i] ?? null,
                valeur_retenue: data.valeur_retenue?.[i] ?? null,
                valeur_saisie: data.valeur_saisie?.[i] ?? null,
                valeur_repli: data.valeur_repli?.[i] ?? null,
                retenue_de: data.retenue_de?.[i] ?? null,
                repli_ecarte: data.repli_ecarte?.[i] ?? false,
                reecriture: data.reecriture?.[i] ?? null,
                absence: data.absence?.[i] ?? null,
            });
        }
        return natures;
    }

    /**
     * Un avertissement du serveur, une fois.
     *
     * Les mêmes tables manquantes sont signalées pour chaque bâtiment de la
     * page : les répéter cent fois reviendrait à ne rien dire.
     */
    private ajouterAvertissement(message?: string): void {
        if (message && !this.avertissements.includes(message)) {
            this.avertissements.push(message);
        }
    }

    // Suppression des méthodes getBackNames, getBackBatsId, getBackBatsDatas : remplacées par refreshBats
    getCurrPage() {
        return this.pagenum;
    }

    getPlaceholder(lineIndex: number, colIndex: number): string {
        return texteValeur(this.batsPlaceholders[lineIndex]?.datas[colIndex]);
    }

    // ─── Ce que dit le serveur de chaque valeur ──────────────────────────────

    /**
     * Le descripteur complet d'une cellule, en un appel.
     *
     * C'est la SEULE méthode que le gabarit appelle par cellule : tout le
     * reste en découle. Elle rend un objet neuf à chaque appel, ce que la
     * détection de changements d'Angular tolère (`devModeEqual` tient deux
     * objets simples pour égaux), et ce qui évite de maintenir un cache à
     * invalider à chaque écriture.
     */
    marqueurs(lineIndex: number, colIndex: number): MarqueursCellule {
        const provenance = this.cellProvenance(lineIndex, colIndex);
        const nature = this.cellNature(lineIndex, colIndex);
        const vide = this.cellVide(lineIndex, colIndex);
        const suggestionBrute = this.batsPlaceholders[lineIndex]?.datas[colIndex];
        const aSuggestion = vide && aUneValeur(suggestionBrute);
        return {
            cachee: this.cellMasquage(lineIndex, colIndex) === 'cache',
            vide,
            verrou: this.cellVerrou(lineIndex, colIndex),
            mot: this.cellMarqueurMot(provenance, nature),
            icone: this.cellMarqueurIcone(provenance, nature),
            ton: this.cellMarqueurTon(provenance, nature),
            provenance,
            nature,
            suggestion: aSuggestion ? texteValeur(suggestionBrute) : null,
            suggestionMot: aSuggestion ? this.suggestionMot(lineIndex, colIndex) : null,
            suggestionPhrase: aSuggestion ? this.suggestionPhrase(lineIndex, colIndex) : null,
            hint: this.selectHint(lineIndex, colIndex),
            erreur: this.cellErreurMot(colIndex, lineIndex),
            absence: vide ? (absenceMot(nature?.absence) ?? 'rien') : null,
        };
    }

    /** L'id du bâtiment d'une ligne, ou -1 si la ligne n'existe plus. */
    private batIdDe(lineIndex: number): number {
        return this.bats[lineIndex]?.id ?? -1;
    }

    /**
     * Les notes de provenance dépliées, par cellule.
     *
     * Une note fermée n'est pas CONSTRUITE : un tableau de cent lignes sur
     * deux cents colonnes compte vingt mille cellules, et instancier un
     * composant de note dans chacune — même caché par la feuille de style —
     * reviendrait à payer la page entière pour une note que personne n'ouvre.
     * Le marqueur, lui, est toujours rendu : c'est lui qui porte le sens.
     */
    private notesOuvertes = new Set<string>();

    /** La note de cette cellule est-elle dépliée ? */
    noteOuverte(lineIndex: number, colIndex: number): boolean {
        return this.notesOuvertes.has(`${this.batIdDe(lineIndex)}_${colIndex}`);
    }

    /** Suit l'ouverture du `<details>` natif, qui gère seul le clavier. */
    onToggleNote(evenement: Event, lineIndex: number, colIndex: number): void {
        const cible = evenement.target as HTMLDetailsElement | null;
        const cle = `${this.batIdDe(lineIndex)}_${colIndex}`;
        if (cible?.open) {
            this.notesOuvertes.add(cle);
        } else {
            this.notesOuvertes.delete(cle);
        }
    }

    /** D'où vient la valeur affichée. `null` quand on ne sait rien. */
    private cellProvenance(lineIndex: number, colIndex: number): ValueProvenance | null {
        return this.provenanceByBat.get(this.batIdDe(lineIndex))?.[colIndex] ?? null;
    }

    /** La nature de la valeur affichée. `null` quand on ne sait rien. */
    private cellNature(lineIndex: number, colIndex: number): NatureValeur | null {
        return this.natureByBat.get(this.batIdDe(lineIndex))?.[colIndex] ?? null;
    }

    /**
     * Le marqueur visible dans la cellule : un mot et une icône, lisibles sans
     * infobulle et sans survol.
     *
     * Une valeur dont l'origine n'est pas une saisie doit être distinguable au
     * premier regard. Une saisie ordinaire ne porte aucun marqueur : tout
     * marquer, c'est ne rien signaler.
     */
    private cellMarqueurMot(
            provenance: ValueProvenance | null, nature: NatureValeur | null): string | null {
        // La réécriture passe devant tout : c'est le seul cas où ce qui est
        // affiché n'est pas ce que le calcul a vu.
        if (nature?.retenue_de === 'reecriture') { return natureMot('reecriture'); }
        // Une origine inconnue n'est pas une saisie : on ne sait pas, et le
        // marqueur le dit au lieu de se taire.
        if (provenance && !origineConnue(provenance)) { return 'origine inconnue'; }
        if (estSourcee(provenance)) { return 'sourcée'; }
        if (nature && nature.retenue_de && nature.retenue_de !== 'saisie') {
            return natureMot(nature.retenue_de);
        }
        return null;
    }

    private cellMarqueurIcone(
            provenance: ValueProvenance | null, nature: NatureValeur | null): string {
        if (nature?.retenue_de === 'reecriture') { return natureIcone('reecriture'); }
        if (provenance && !origineConnue(provenance)) { return 'pi-question-circle'; }
        if (estSourcee(provenance)) { return 'pi-search'; }
        return natureIcone(nature?.retenue_de);
    }

    private cellMarqueurTon(
            provenance: ValueProvenance | null, nature: NatureValeur | null): string {
        if (nature?.retenue_de === 'reecriture') { return natureTon('reecriture'); }
        if (provenance && !origineConnue(provenance)) { return 'ui-badge--warn'; }
        if (estSourcee(provenance)) { return 'ui-badge--info'; }
        return natureTon(nature?.retenue_de);
    }

    // ─── Le placeholder gris, enfin nommé ────────────────────────────────────

    /**
     * La suggestion affichée dans une case vide, avec le MOT qui dit d'où elle
     * vient — « indicateur », « défaut », « projection ».
     *
     * « 1250 » en gris ne disait pas s'il s'agissait d'un indicateur calculé,
     * d'une valeur par défaut de la méthode, ou de rien du tout ; et la nuance
     * de gris disparaissait à l'impression.
     */
    private suggestionMot(lineIndex: number, colIndex: number): string | null {
        if (!aUneValeur(this.batsPlaceholders[lineIndex]?.datas[colIndex])) { return null; }
        const source = this.suggestionSourceByBat.get(this.batIdDe(lineIndex))?.[colIndex];
        // `retenue_de` départage les deux cas que `sources` laisse ensemble :
        // une colonne `defaults` porte la valeur RETENUE, saisie comprise.
        const nature = this.cellNature(lineIndex, colIndex);
        if (source === 'defaults' && nature?.retenue_de === 'repli') { return 'repli'; }
        return sourceMot(source ?? null);
    }

    /**
     * La cellule est-elle vide ? `0` et `false` ne le sont pas.
     *
     * C'est la condition d'affichage de la suggestion : une suggestion ne
     * s'écrit sous la case que si la case est libre.
     */
    private cellVide(lineIndex: number, colIndex: number): boolean {
        return !aUneValeur(this.bats[lineIndex]?.datas[colIndex]);
    }

    private suggestionPhrase(lineIndex: number, colIndex: number): string | null {
        if (!aUneValeur(this.batsPlaceholders[lineIndex]?.datas[colIndex])) { return null; }
        const source = this.suggestionSourceByBat.get(this.batIdDe(lineIndex))?.[colIndex];
        return sourcePhrase(source ?? null);
    }

    /**
     * Le libellé de l'option vide d'une liste déroulante.
     *
     * `0 || 'Aucune'` vaut `'Aucune'` en JavaScript : une suggestion valant
     * légitimement zéro s'annonçait donc « Aucune », c'est-à-dire l'inverse de
     * ce qu'elle disait. Le test porte maintenant sur `null` / `undefined` /
     * chaîne vide, et le mot de provenance accompagne la valeur.
     */
    private selectHint(lineIndex: number, colIndex: number): string {
        const valeur = this.batsPlaceholders[lineIndex]?.datas[colIndex];
        if (!aUneValeur(valeur)) {
            return '-- Choisir une valeur -- (aucune suggestion)';
        }
        const mot = this.suggestionMot(lineIndex, colIndex);
        return `-- Choisir une valeur -- (suggestion ${mot ?? 'de source inconnue'} : `
            + `${texteValeur(valeur)})`;
    }

    // ─── Masquage ────────────────────────────────────────────────────────────

    private cellMasquage(lineIndex: number, colIndex: number): ValueMasquage {
        return this.masquageByBat.get(this.batIdDe(lineIndex))?.[colIndex] ?? 'visible';
    }

    /**
     * Nombre de valeurs que le réglage du groupe retire de l'affichage, sur la
     * page courante. Une absence silencieuse est un mensonge.
     */
    get valeursMasqueesCount(): number {
        let total = 0;
        for (const etats of this.masquageByBat.values()) {
            total += etats.filter(etat => etat === 'cache').length;
        }
        return total;
    }

    // ─── Les cinq causes de grisage, chacune avec son mot ────────────────────

    /**
     * Pourquoi cette cellule ne se saisit pas.
     *
     * C'était la même case grise sans badge pour cinq causes distinctes :
     * valeur calculée par la méthode, colonne réservée à la transversalité,
     * lecture seule décidée par le masquage, rôle insuffisant, écriture en
     * cours. L'ordre ci-dessous est celui de la cause la plus structurelle à
     * la plus passagère.
     */
    private cellVerrou(lineIndex: number, colIndex: number): CauseVerrou | null {
        if (colIndex >= this.types.length) {
            return {
                mot: 'calculé',
                phrase: 'Valeur calculée par la méthode : elle ne se saisit pas.',
                icone: 'pi-calculator',
            };
        }
        const transversal = this.transversalByBat.get(this.batIdDe(lineIndex))?.[colIndex];
        if (transversal) {
            const date = transversal.date ? `, le ${transversal.date}` : '';
            return {
                mot: 'réservée',
                phrase: `Colonne remplie par le module ${transversal.module ?? 'transversal'}${date}`
                    + ' : elle est projetée, jamais saisie.',
                icone: 'pi-share-alt',
            };
        }
        if (this.cellMasquage(lineIndex, colIndex) === 'lecture_seule') {
            return {
                mot: 'lecture seule',
                phrase: 'Protégée par le réglage du groupe, d\'après l\'origine de '
                    + 'cette valeur : elle se lit et se conteste, elle ne s\'écrase pas.',
                icone: 'pi-lock',
            };
        }
        if (!this.rolesService.peutSaisir()) {
            return {
                mot: 'rôle manquant',
                phrase: 'La saisie demande le rôle CONTRIBUTEUR.',
                icone: 'pi-user',
            };
        }
        if (this.isUpdating[`${this.batIdDe(lineIndex)}_${colIndex}`]) {
            return {
                mot: 'enregistrement',
                phrase: 'Enregistrement en cours.',
                icone: 'pi-sync',
            };
        }
        return null;
    }

    /** La cellule est-elle verrouillée, quelle que soit la cause ? */
    cellVerrouillee(lineIndex: number, colIndex: number): boolean {
        return this.cellVerrou(lineIndex, colIndex) !== null;
    }

    getPagesList() {
        const totalPages = Math.ceil(this.totalBuildings / this.nrowpages);
        if (this.pagenum > totalPages && totalPages > 0) {
            this.pagenum = totalPages;
        }
        return Array.from({ length: totalPages }, (_, i) => i + 1);
    }

    getHeaderClass(index: number): string {
        if (this.stickyColumnIndices.includes(index)) {
            const position = this.stickyColumnIndices.indexOf(index) + 1;
            return `sticky-header sticky-col-${position}`;
        } else {
            return 'sticky-header';
        }
    }

    getCellClass(index: number, line?: number): string {
        const classes: string[] = [];
        if (this.stickyColumnIndices.includes(index)) {
            classes.push(`sticky-col-${this.stickyColumnIndices.indexOf(index) + 1}`);
        }
        const errorClass = this.getCellErrorClass(index, line);
        if (errorClass) { classes.push(errorClass); }
        return classes.join(' ');
    }

    // ─── Erreurs du dernier calcul ───────────────────────────────────────────────

    /**
     * '' | 'cell-error' (rouge) | 'cell-suspect' (jaune) pour une cellule donnée.
     * Le rouge l'emporte, et le backend garantit déjà qu'un nom en rouge n'est
     * jamais aussi renvoyé en jaune.
     */
    getCellErrorClass(index: number, line?: number): string {
        if (line === undefined || !this.bats[line]) { return ''; }
        const entry = this.errorsByBat.get(this.bats[line].id);
        if (!entry) { return ''; }
        const name = this.names[index];
        if (!name) { return ''; }
        if (entry.red.has(name)) { return 'cell-error'; }
        if (entry.yellow.has(name)) { return 'cell-suspect'; }
        return '';
    }

    /** Infobulle d'une cellule colorée — elle ne fait que répéter le mot écrit. */
    getCellErrorTitle(index: number, line?: number): string {
        const cls = this.getCellErrorClass(index, line);
        if (cls === 'cell-error') { return 'Calcul en échec pour cette valeur'; }
        if (cls === 'cell-suspect') { return "Saisie dont dépend une valeur calculée en échec"; }
        return '';
    }

    /**
     * Le mot écrit dans la cellule en échec.
     *
     * La coloration seule ne suffit pas : elle disparaît en niveaux de gris, à
     * l'impression, et pour une partie des lecteurs — et elle n'était ici
     * doublée que par une infobulle, invisible au clavier et sur tactile.
     */
    private cellErreurMot(index: number, line?: number): string | null {
        const cls = this.getCellErrorClass(index, line);
        if (cls === 'cell-error') { return 'calcul en échec'; }
        if (cls === 'cell-suspect') { return 'cause possible'; }
        return null;
    }

    /**
     * Recharge les erreurs pour les bâtiments de la page courante. Ne déclenche
     * aucun calcul : la table est alimentée par /v1/calculationcalculate.
     */
    private loadCalculationErrors() {
        this.errorsByBat = new Map();
        const ids = this.bats.map(b => b.id);
        if (ids.length === 0) { return; }

        this.batService.getCalculationErrors(this.filterService.group_id, ids, this.filterService.kind_id).subscribe({
            next: (data: CalculationErrorsResponse) => {
                const next = new Map<number, { red: Set<string>, yellow: Set<string> }>();
                for (const bat of (data?.results || [])) {
                    const red = new Set<string>();
                    const yellow = new Set<string>();
                    for (const kind of bat.kinds || []) {
                        if (!kind.calculated) { continue; }
                        for (const name of kind.red_names || []) { red.add(name); }
                        for (const name of kind.yellow_names || []) { yellow.add(name); }
                    }
                    for (const name of red) { yellow.delete(name); }
                    if (red.size || yellow.size) { next.set(bat.bat_id, { red, yellow }); }
                }
                this.errorsByBat = next;
            },
            error: (error: any) => {
                // Le tableau reste utilisable sans coloration plutôt que d'afficher
                // un état d'erreur potentiellement faux.
                console.error('Erreur lors du chargement des erreurs de calcul:', error);
                this.errorsByBat = new Map();
            }
        });
    }

    getPlainHelp(index: number): string {
        const html = this.helps[index] || '';
        const parser = new DOMParser();
        const doc = parser.parseFromString(html, 'text/html');
        return doc.body.textContent || '';
    }

    // Getter for current page lines (indices)
    get curr_lines() {
        return Array.from({ length: this.bats.length }, (_, i) => i);
    }
    onInputChange(event: Event, lineIndex: number, colIndex: number) {
        const target = event.target as HTMLInputElement;
        const newValue = target.value;
        this.updateValue(lineIndex, colIndex, newValue);
    }

    // Méthode pour gérer les changements de select
    onSelectChange(lineIndex: number, colIndex: number, newValue: any) {
        this.updateValue(lineIndex, colIndex, newValue);
    }

    // Méthode commune pour mettre à jour les valeurs
    private async updateValue(lineIndex: number, colIndex: number, newValue: any) {
        // Point de passage unique de l'écriture du tableau (saisie et select).
        // Les champs sont déjà désactivés sans le rôle CONTRIBUTEUR ; ce garde
        // couvre ce qui ne passe pas par eux et évite un 403 par cellule.
        //
        // Il couvre maintenant les cinq causes de verrou, et non le seul rôle :
        // une colonne réservée (COLONNE_RESERVEE) et une valeur en lecture
        // seule par masquage seraient refusées par le serveur, une par cellule.
        if (this.cellVerrouillee(lineIndex, colIndex)) {
            return;
        }
        const batId = this.bats[lineIndex].id;
        const paramName = this.names[colIndex];
        const updateKey = `${batId}_${colIndex}`;

        // Éviter les appels multiples simultanés
        if (this.isUpdating[updateKey]) {
            return;
        }

        // Marquer comme en cours de mise à jour
        this.isUpdating[updateKey] = true;

        // Appeler la méthode de TableRecursiveCall
        const result = await this.tableRecursiveCall.updateValue(batId, paramName, newValue);
        if (result.success) {
            // Mettre à jour la valeur localement
            this.bats[lineIndex].datas[colIndex] = newValue;
            console.log(`Valeur mise à jour: ${paramName} = ${newValue} pour le bâtiment ${batId}`);
            
            // Recharger les placeholders pour cette ligne car les indicateurs ont pu changer
            await this.reloadPlaceholdersForLine(lineIndex);
            // Le recalcul déclenché par l'écriture a pu résoudre ou créer des erreurs.
            this.loadCalculationErrors();
        } else {
            console.error('Échec de la mise à jour de la valeur:', result.error);
            // Restaurer l'ancienne valeur
            this.revertValue(lineIndex, colIndex);
        }
        this.isUpdating[updateKey] = false;
    }

    /**
     * Restaure l'ancienne valeur en cas d'échec d'écriture — et ce que le
     * serveur en dit.
     *
     * La relecture ne portait que sur `.values` : la cellule reprenait sa
     * valeur mais gardait la provenance, le masquage et la nature d'avant
     * l'écriture refusée. Le tableau indexant par colonne, la relecture d'un
     * seul nom demande de replacer chaque tableau à son indice.
     */
    private revertValue(lineIndex: number, colIndex: number) {
        const batId = this.bats[lineIndex].id;
        const nom = this.names[colIndex];
        this.batService.getBatValues(this.filterService.group_id, batId, [nom]).subscribe({
            next: (data: BatValuesResponse) => {
                if (data.values && data.values.length > 0) {
                    this.bats[lineIndex].datas[colIndex] = data.values[0];
                }
                this.remplacerCellule(batId, colIndex, data);
                this.ajouterAvertissement(data.warning);
            },
            error: (error: any) => console.error(
                `Erreur lors de la relecture de ${nom} pour le bâtiment ${batId}:`, error),
        });
    }

    /**
     * Replace, à un seul indice de colonne, ce qu'une relecture d'un seul nom
     * vient de rendre. Les tableaux de la réponse n'ont alors qu'un élément,
     * à l'indice 0.
     */
    private remplacerCellule(batId: number, colIndex: number, data: BatValuesResponse): void {
        const provenance = this.provenanceByBat.get(batId);
        if (provenance && data.provenance) { provenance[colIndex] = data.provenance[0] ?? null; }
        const masquage = this.masquageByBat.get(batId);
        if (masquage && data.masquage) { masquage[colIndex] = data.masquage[0] ?? 'visible'; }
        const natures = this.natureByBat.get(batId);
        if (natures) {
            natures[colIndex] = {
                source: data.sources?.[0] ?? null,
                valeur_retenue: data.valeur_retenue?.[0] ?? null,
                valeur_saisie: data.valeur_saisie?.[0] ?? null,
                valeur_repli: data.valeur_repli?.[0] ?? null,
                retenue_de: data.retenue_de?.[0] ?? null,
                repli_ecarte: data.repli_ecarte?.[0] ?? false,
                reecriture: data.reecriture?.[0] ?? null,
                absence: data.absence?.[0] ?? null,
            };
        }
    }

    /**
     * Recharge les suggestions d'une ligne après modification — et la nature.
     *
     * Une écriture déclenche un recalcul côté serveur : les indicateurs
     * changent, mais aussi la nature de la valeur écrite (une saisie qui prend
     * la main sur un repli, une saisie que la consolidation réécrit). Ne
     * relire que `.values` laissait les marqueurs de la ligne décrire l'état
     * d'avant.
     */
    private async reloadPlaceholdersForLine(lineIndex: number) {
        const batId = this.bats[lineIndex].id;
        try {
            const [suggestions, valeurs] = await Promise.all([
                this.batService.getBatValues(
                    this.filterService.group_id, batId, this.names,
                    true, // prioritize_indicators = true pour les suggestions
                ).toPromise(),
                this.batService.getBatValues(
                    this.filterService.group_id, batId, this.names,
                ).toPromise(),
            ]);

            if (suggestions && this.batsPlaceholders[lineIndex]) {
                this.batsPlaceholders[lineIndex].datas = (suggestions.values || []).map(
                    v => typeof v === 'boolean' ? String(v) : v);
                if (suggestions.sources) {
                    this.suggestionSourceByBat.set(batId, suggestions.sources);
                }
                this.ajouterAvertissement(suggestions.warning);
            }

            if (valeurs) {
                if (valeurs.provenance) { this.provenanceByBat.set(batId, valeurs.provenance); }
                if (valeurs.masquage) { this.masquageByBat.set(batId, valeurs.masquage); }
                if (valeurs.transversal) { this.transversalByBat.set(batId, valeurs.transversal); }
                this.natureByBat.set(batId, this.naturesDeLigne(valeurs));
                this.ajouterAvertissement(valeurs.warning);
            }
        } catch (error) {
            console.error(`Erreur lors du rechargement de la ligne du bâtiment ${batId}:`, error);
        }
    }

    // Méthode pour gérer le changement du nombre de lignes par page
    onRowsPerPageChange() {
        this.nrowpages = Number(this.nrowpages);
        this.pagenum = 1;
        this.refreshBats();
    }

    onPageChange() {
        this.pagenum = Number(this.pagenum);
        this.refreshBats();
    }

    // `deleteAllFilteredBuildings()` a été supprimée avec son bouton : celui-ci
    // était câblé en [disabled]="true", la méthode était donc injoignable.
    // `TableRecursiveCall.deleteAllFiltered()` n'a plus d'appelant — à statuer
    // hors de ce composant.

    // Méthode pour télécharger le CSV de tous les bâtiments
    async downloadCSV() {
        if (confirm('Êtes-vous sûr de vouloir télécharger un CSV avec toutes les données de tous les bâtiments ?')) {
            this.isDownloading = true;
            this.downloadProgress = { value: 0, text: 'Initialisation...' };
            try {
                await this.tableRecursiveCall.downloadCSV(this.downloadProgress);
                alert('Téléchargement terminé !');
            } catch (error) {
                console.error('Erreur lors du téléchargement CSV:', error);
                alert('Erreur lors du téléchargement du CSV.');
            } finally {
                this.isDownloading = false;
                this.downloadProgress = { value: 0, text: '' };
            }
        }
    }
}
