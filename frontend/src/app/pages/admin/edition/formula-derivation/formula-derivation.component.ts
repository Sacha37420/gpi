import { Component } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { GroupKindSelectorComponent } from '../../../../shared/group-kind-selector/group-kind-selector.component';
import { ValueOriginDrawerComponent } from '../../../../shared/value-origin/value-origin-drawer.component';
import { FormulaService } from '../../../../services/formula_service';
import { BatService } from '../../../../services/bat_service';
import {
    FormulaListItem,
    FormulaTreeResponse,
    FormulaValue,
} from '../formula-viewer/formula-node.model';
import { aplatirDerivation } from './derivation.flatten';
import {
    ConsommateurAval,
    DerivationAplatie,
    DerivationRow,
    TableMarque,
} from './derivation-row.model';
// Les fonctions de l'util sont importées sous un alias : une méthode de classe
// qui porterait le même nom que la fonction qu'elle appelle se lit comme une
// récursion infinie alors qu'elle n'en est pas une, et c'est exactement le
// genre de ligne qu'un lecteur « corrige » en introduisant un bug.
import {
    FiltreDerivation,
    SaisieRepli,
    Signe,
    SuffixeOrigine,
    Ton,
    ValeurAffichee,
    classeTon as classeTonUtil,
    libelleCellule,
    passeFiltre,
    rangNature,
    saisieRepli as saisieRepliUtil,
    signeNature,
    signeTable as signeTableUtil,
    signesEtat,
    suffixeOrigine,
    valeurRetenue,
} from './formula-signes.util';

/** Les trois tris offerts par le § 4.4. */
export type TriDerivation = 'calcul' | 'nom' | 'nature';

/**
 * La table de dérivation — lot 2, § 4.4 mode A.
 *
 * Pourquoi un `<table>` fenêtré à la main, et pas un `p-table`
 * ------------------------------------------------------------
 * Le cahier dit « p-table à défilement virtuel ». Ce composant ne l'utilise
 * pas, et c'est un choix assumé : `node_modules` n'était pas installé quand il
 * a été écrit, aucun build n'était possible, il n'existe **aucun** usage de
 * `p-table` ni de `TableModule` dans tout le dépôt, et la syntaxe de gabarit
 * de PrimeNG n'était donc pas vérifiable. Or un `pTemplate` non reconnu
 * échoue **silencieusement** : le tableau compile et ne rend rien. C'est le
 * pire mode de panne possible pour un écran dont tout l'objet est de ne rien
 * cacher.
 *
 * Ce que le cahier cherche vraiment — survivre à 66 lignes et plus sans coût
 * DOM — est obtenu ici par un fenêtrage dans le composant : un conteneur
 * `overflow: auto` de hauteur bornée, un `(scroll)` qui calcule l'index de
 * début, deux lignes de cale dont la hauteur vaut le nombre de lignes
 * masquées, et seules les lignes visibles dans le DOM. L'en-tête est collant
 * par `position: sticky`.
 *
 * **Le passage à `p-table` reste un changement contenu dans ce seul
 * composant** : rien dans `derivation.flatten.ts`, dans le modèle de ligne ni
 * dans la grammaire de signes ne dépend du gabarit du tableau.
 *
 * Le fenêtrage ne s'enclenche qu'au-delà d'un seuil (`SEUIL_FENETRAGE`) :
 * fenêtrer impose une hauteur de ligne fixe, donc de rogner ce qui dépasse, et
 * il n'y a aucune raison de payer ce prix sur une formule de huit lignes.
 */
@Component({
    selector: 'app-formula-derivation',
    standalone: true,
    imports: [
        CommonModule,
        FormsModule,
        GroupKindSelectorComponent,
        ValueOriginDrawerComponent,
    ],
    templateUrl: './formula-derivation.component.html',
    styleUrls: ['./formula-derivation.component.scss'],
})
export class FormulaDerivationComponent {

    // -- Géométrie du fenêtrage ---------------------------------------------

    /**
     * Hauteur d'une ligne quand le fenêtrage est actif, en pixels.
     *
     * Elle doit valoir **exactement** la hauteur rendue d'une ligne fixe,
     * sinon les cales se décalent du contenu et le défilement saute. 44 =
     * 32 (plancher de cible tactile du bouton de libellé, `--sm`) + 2 × 6 de
     * remplissage vertical, posés dans la feuille de cet écran.
     */
    readonly HAUTEUR_LIGNE = 44;
    /** Hauteur bornée du conteneur de défilement, en pixels. */
    readonly HAUTEUR_FENETRE = 560;
    /** Lignes rendues de part et d'autre de la fenêtre, pour un défilement propre. */
    readonly MARGE_LIGNES = 5;
    /** En dessous de ce nombre de lignes, aucun fenêtrage : rien n'est rogné. */
    readonly SEUIL_FENETRAGE = 40;
    /** Bornage de la liste de bâtiments : un parc peut en compter des milliers. */
    readonly LIMITE_BATS = 500;

    // -- Sélection ----------------------------------------------------------

    groupId = -1;
    kindId = -1;

    indicateurs: FormulaListItem[] = [];
    isLoadingList = false;
    listError = '';
    rechercheIndicateur = '';
    selectedIndicatorId: number | null = null;
    selectedIndicatorName = '';

    batIds: number[] = [];
    isLoadingBats = false;
    batsError = '';
    /** La liste a été bornée : il reste des bâtiments non listés, et on le dit. */
    batsTronquee = false;
    batId: number | null = null;
    /** Saisie directe d'un identifiant, quand la liste est bornée. */
    batSaisi: number | null = null;

    // -- L'arbre et son aplatissement ---------------------------------------

    tree: FormulaTreeResponse | null = null;
    isLoadingTree = false;
    treeError = '';
    aplatie: DerivationAplatie | null = null;

    // -- Les valeurs --------------------------------------------------------

    valeurs = new Map<string, FormulaValue>();
    isLoadingValues = false;
    valuesError = '';
    /** `false` ⇒ la méthode n'a pas tourné pour ce bâtiment. */
    calcule = true;
    /** Les avertissements du serveur. Aucun écran ne les affichait. */
    avertissements: string[] = [];
    /** Les valeurs masquées et non rendues : à dire en pied de table. */
    masquees = 0;

    /**
     * Les avertissements de provenance, **en toutes lettres**, regroupés.
     *
     * Ils ne sont pas dans la cellule « Nature » et c'est délibéré : avec le
     * fenêtrage, une ligne a une hauteur fixe, et une phrase rognée n'est plus
     * une phrase. `arbitrage` et `maille: groupe` sont les deux signaux les
     * moins intuitifs du lot — ils se lisent ici entiers, avec les ordinaux
     * des lignes concernées.
     */
    avertissementsProvenance: { phrase: string; ordinaux: number[] }[] = [];

    // -- Filtres, tri, fenêtre ----------------------------------------------

    readonly FILTRES: { cle: FiltreDerivation; libelle: string }[] = [
        { cle: 'tout', libelle: 'tout' },
        { cle: 'trous', libelle: 'trous' },
        { cle: 'replis', libelle: 'replis' },
        { cle: 'reecrits', libelle: 'réécrits' },
        { cle: 'erreurs', libelle: 'erreurs' },
    ];
    filtre: FiltreDerivation = 'tout';
    comptes: Record<string, number> = {
        tout: 0, trous: 0, replis: 0, reecrits: 0, erreurs: 0,
    };

    tri: TriDerivation = 'calcul';
    triDescendant = false;

    lignesAffichees: DerivationRow[] = [];
    lignesVisibles: DerivationRow[] = [];
    fenetrageActif = false;
    espaceHaut = 0;
    espaceBas = 0;
    private scrollTop = 0;

    // -- Le tiroir ----------------------------------------------------------

    ligneOuverte: DerivationRow | null = null;
    consommateursOuverts: ConsommateurAval[] = [];
    /** Ce que l'écran répond quand on demande l'arbre, qui n'est pas branché. */
    messageArbre = '';
    /** Ce que l'écran répond quand on demande la saisie, qui n'est pas branchée. */
    messageSaisie = '';

    constructor(
        private formulaService: FormulaService,
        private batService: BatService,
    ) {}

    // =======================================================================
    // Sélection du parc, de la méthode, de l'indicateur, du bâtiment
    // =======================================================================

    onSelectionReady(selection: { groupId: number; kindId: number }): void {
        this.groupId = selection.groupId;
        this.kindId = selection.kindId;
        this.chargerBatiments();
        this.chargerListeIndicateurs();
    }

    onGroupChanged(groupId: number): void {
        this.groupId = groupId;
        this.batId = null;
        this.batSaisi = null;
        this.fermerTiroir();
        this.oublierValeurs();
        this.chargerBatiments();
    }

    onKindChanged(kindId: number): void {
        this.kindId = kindId;
        this.selectedIndicatorId = null;
        this.selectedIndicatorName = '';
        this.tree = null;
        this.aplatie = null;
        this.treeError = '';
        this.rechercheIndicateur = '';
        this.fermerTiroir();
        this.oublierValeurs();
        this.rafraichirAffichage();
        this.chargerListeIndicateurs();
    }

    get indicateursFiltres(): FormulaListItem[] {
        const terme = this.rechercheIndicateur.trim().toLowerCase();
        if (!terme) {
            return this.indicateurs;
        }
        return this.indicateurs.filter(i =>
            (i.name || '').toLowerCase().includes(terme)
            || (i.excel_simple_name || '').toLowerCase().includes(terme));
    }

    private chargerListeIndicateurs(): void {
        this.indicateurs = [];
        this.listError = '';
        // La table de dérivation demande des valeurs par bâtiment ET par
        // méthode : « toutes les méthodes » n'a donc pas de sens ici, et il
        // vaut mieux le dire que servir un écran qui ne peut rien afficher.
        if (this.kindId === -1) {
            return;
        }
        this.isLoadingList = true;
        this.formulaService.getFormulaList(this.kindId).subscribe({
            next: (liste) => {
                this.indicateurs = liste;
                this.isLoadingList = false;
            },
            error: (err: unknown) => {
                this.listError = messageErreur(err,
                    'Erreur lors du chargement des indicateurs.');
                this.isLoadingList = false;
            },
        });
    }

    private chargerBatiments(): void {
        this.batIds = [];
        this.batsError = '';
        this.batsTronquee = false;
        if (this.groupId === -1) {
            return;
        }
        this.isLoadingBats = true;
        this.batService.getBatList(this.groupId, [], [], 0, this.LIMITE_BATS,
                false, false).subscribe({
            next: (res) => {
                this.batIds = res.batiment_ids || [];
                this.batsTronquee = this.batIds.length >= this.LIMITE_BATS;
                this.isLoadingBats = false;
            },
            error: (err: unknown) => {
                this.batsError = messageErreur(err,
                    'Erreur lors du chargement des bâtiments du parc.');
                this.isLoadingBats = false;
            },
        });
    }

    choisirIndicateur(item: FormulaListItem): void {
        this.selectedIndicatorId = item.id;
        this.selectedIndicatorName = item.name || item.excel_simple_name;
        this.tree = null;
        this.aplatie = null;
        this.treeError = '';
        this.fermerTiroir();
        this.oublierValeurs();
        this.rafraichirAffichage();
        this.isLoadingTree = true;
        this.formulaService.getFormulaTree(item.id, this.kindId).subscribe({
            next: (res) => {
                this.tree = res;
                this.aplatie = aplatirDerivation(res);
                this.isLoadingTree = false;
                this.scrollTop = 0;
                this.chargerValeurs();
            },
            error: (err: unknown) => {
                this.treeError = messageErreur(err,
                    'Erreur lors du chargement de la formule.');
                this.isLoadingTree = false;
            },
        });
    }

    /**
     * Le bâtiment choisi dans la liste.
     *
     * `[ngModel]` + `(ngModelChange)` plutôt que `[(ngModel)]` : l'affectation
     * est explicite, et l'ordre entre l'écriture du modèle et la réaction ne
     * dépend pas de la façon dont la syntaxe à deux voies se développe.
     */
    onBatChoisi(id: number | null): void {
        this.batId = id;
        this.batSaisi = null;
        this.fermerTiroir();
        this.chargerValeurs();
    }

    /**
     * Un identifiant saisi à la main.
     *
     * La liste est bornée à `LIMITE_BATS` : sur un parc plus grand, le
     * bâtiment cherché peut n'y pas figurer. Offrir la saisie directe vaut
     * mieux que laisser croire que le parc s'arrête là.
     */
    appliquerBatSaisi(): void {
        const n = this.batSaisi;
        if (n === null || !isFinite(n) || n <= 0) {
            return;
        }
        this.batId = n;
        this.fermerTiroir();
        this.chargerValeurs();
    }

    // =======================================================================
    // Les valeurs
    // =======================================================================

    private oublierValeurs(): void {
        this.valeurs = new Map<string, FormulaValue>();
        this.valuesError = '';
        this.avertissements = [];
        this.masquees = 0;
        this.calcule = true;
    }

    private chargerValeurs(): void {
        this.oublierValeurs();
        const ap = this.aplatie;
        if (!ap || this.batId === null || this.groupId === -1 || this.kindId === -1
                || ap.colonnes.length === 0) {
            this.rafraichirAffichage();
            return;
        }
        this.isLoadingValues = true;
        this.formulaService.getFormulaValues(this.groupId, this.kindId, this.batId,
                ap.colonnes).subscribe({
            next: (res) => {
                const index = new Map<string, FormulaValue>();
                (res.valeurs || []).forEach(v => index.set(v.ref, v));
                this.valeurs = index;
                this.calcule = res.calcule;
                this.avertissements = res.avertissements || [];
                this.masquees = res.masquees || 0;
                this.isLoadingValues = false;
                this.rafraichirAffichage();
            },
            error: (err: unknown) => {
                this.valuesError = messageErreur(err,
                    'Erreur lors du chargement des valeurs du bâtiment.');
                this.isLoadingValues = false;
                this.rafraichirAffichage();
            },
        });
    }

    /** La valeur d'une ligne, jointe sur `column` et sur rien d'autre. */
    valeurPour(ligne: DerivationRow): FormulaValue | null {
        if (!ligne.column) {
            return null;
        }
        return this.valeurs.get(ligne.column) ?? null;
    }

    // =======================================================================
    // Filtres, tri, fenêtrage
    // =======================================================================

    private rafraichirAffichage(): void {
        const base = this.aplatie ? this.aplatie.lignes : [];
        this.FILTRES.forEach(f => {
            this.comptes[f.cle] = base.filter(
                l => passeFiltre(f.cle, this.valeurPour(l))).length;
        });
        const filtrees = base.filter(l => passeFiltre(this.filtre, this.valeurPour(l)));
        this.lignesAffichees = this.trierLignes(filtrees);
        this.fenetrageActif = this.lignesAffichees.length > this.SEUIL_FENETRAGE;
        this.rafraichirFenetre();
        this.rafraichirAvertissements(base);
    }

    private rafraichirAvertissements(lignes: DerivationRow[]): void {
        const index = new Map<string, number[]>();
        lignes.forEach(ligne => {
            const o = this.origine(ligne);
            if (!o) {
                return;
            }
            o.avertissements.forEach(phrase => {
                const deja = index.get(phrase);
                if (deja) {
                    deja.push(ligne.ordinal);
                } else {
                    index.set(phrase, [ligne.ordinal]);
                }
            });
        });
        this.avertissementsProvenance = Array.from(index.entries())
            .map(entree => ({ phrase: entree[0], ordinaux: entree[1] }));
    }

    private trierLignes(lignes: DerivationRow[]): DerivationRow[] {
        const sens = this.triDescendant ? -1 : 1;
        const copie = lignes.slice();
        if (this.tri === 'nom') {
            copie.sort((a, b) => sens
                * (a.libelle.localeCompare(b.libelle) || a.ordinal - b.ordinal));
        } else if (this.tri === 'nature') {
            copie.sort((a, b) => {
                const ra = rangNature(this.nature(a).mot);
                const rb = rangNature(this.nature(b).mot);
                return sens * ((ra - rb) || (a.ordinal - b.ordinal));
            });
        } else {
            copie.sort((a, b) => sens * (a.ordinal - b.ordinal));
        }
        return copie;
    }

    choisirFiltre(filtre: FiltreDerivation): void {
        this.filtre = filtre;
        this.scrollTop = 0;
        this.rafraichirAffichage();
    }

    trierPar(colonne: TriDerivation): void {
        if (this.tri === colonne) {
            this.triDescendant = !this.triDescendant;
        } else {
            this.tri = colonne;
            this.triDescendant = false;
        }
        this.scrollTop = 0;
        this.rafraichirAffichage();
    }

    /** La valeur de `aria-sort` du `<th>`, qui porte l'état du tri. */
    ariaSort(colonne: TriDerivation): string {
        if (this.tri !== colonne) {
            return 'none';
        }
        return this.triDescendant ? 'descending' : 'ascending';
    }

    iconeTri(colonne: TriDerivation): string {
        if (this.tri !== colonne) {
            return 'pi pi-sort';
        }
        return this.triDescendant ? 'pi pi-sort-down' : 'pi pi-sort-up';
    }

    onScroll(event: Event): void {
        const cible = event.target as HTMLElement | null;
        if (!cible) {
            return;
        }
        this.scrollTop = cible.scrollTop;
        this.rafraichirFenetre();
    }

    private rafraichirFenetre(): void {
        if (!this.fenetrageActif) {
            this.lignesVisibles = this.lignesAffichees;
            this.espaceHaut = 0;
            this.espaceBas = 0;
            return;
        }
        const total = this.lignesAffichees.length;
        const parEcran = Math.ceil(this.HAUTEUR_FENETRE / this.HAUTEUR_LIGNE);
        const debut = Math.max(0,
            Math.floor(this.scrollTop / this.HAUTEUR_LIGNE) - this.MARGE_LIGNES);
        const fin = Math.min(total, debut + parEcran + 2 * this.MARGE_LIGNES);
        this.lignesVisibles = this.lignesAffichees.slice(debut, fin);
        this.espaceHaut = debut * this.HAUTEUR_LIGNE;
        this.espaceBas = (total - fin) * this.HAUTEUR_LIGNE;
    }

    /** Clé de suivi : l'ancre durable, jamais l'ordinal de rendu. */
    parAncre(_index: number, ligne: DerivationRow): string {
        return ligne.excel_simple_name;
    }

    // =======================================================================
    // Les trois axes de signes, pour le gabarit
    // =======================================================================

    nature(ligne: DerivationRow): Signe {
        return signeNature(ligne.genre, ligne.constante, this.valeurPour(ligne));
    }

    retenue(ligne: DerivationRow): ValeurAffichee {
        return valeurRetenue(this.valeurPour(ligne), this.calcule);
    }

    etats(ligne: DerivationRow): Signe[] {
        return signesEtat(this.valeurPour(ligne), this.calcule, ligne.fonctions);
    }

    origine(ligne: DerivationRow): SuffixeOrigine | null {
        return suffixeOrigine(this.valeurPour(ligne)?.provenance ?? null);
    }

    saisieRepli(ligne: DerivationRow): SaisieRepli {
        return saisieRepliUtil(this.valeurPour(ligne));
    }

    signeTable(table: TableMarque): Signe {
        return signeTableUtil(table);
    }

    classeTon(ton: Ton): string {
        return classeTonUtil(ton);
    }

    jetonQualite(jeton: string): string {
        return 'var(' + jeton + ')';
    }

    /**
     * Le texte d'un renvoi d'expression : « §5 », ou le libellé si l'ordinal
     * est inconnu.
     *
     * Résolu **au rendu**, et jamais écrit dans la donnée : l'ordinal est un
     * ordinal d'affichage, et le graver dans une chaîne reviendrait à le
     * persister.
     */
    renvoiTexte(nom: string, libelle: string): string {
        const ordinal = this.aplatie ? this.aplatie.ordinalParNom[nom] : undefined;
        return ordinal ? '§' + ordinal : libelle;
    }

    // =======================================================================
    // Le tiroir
    // =======================================================================

    ouvrirTiroir(ligne: DerivationRow): void {
        this.ligneOuverte = ligne;
        this.messageArbre = '';
        this.messageSaisie = '';
        const index = new Map<string, DerivationRow>();
        (this.aplatie ? this.aplatie.lignes : []).forEach(l => {
            index.set(l.excel_simple_name, l);
        });
        this.consommateursOuverts = ligne.consommateurs
            .map(nom => {
                const aval = index.get(nom);
                return {
                    ordinal: aval ? aval.ordinal : 0,
                    libelle: aval ? aval.libelle : nom,
                    excel_simple_name: nom,
                };
            })
            .sort((a, b) => a.ordinal - b.ordinal);
    }

    fermerTiroir(): void {
        this.ligneOuverte = null;
        this.consommateursOuverts = [];
    }

    estOuverte(ligne: DerivationRow): boolean {
        return this.ligneOuverte !== null
            && this.ligneOuverte.excel_simple_name === ligne.excel_simple_name;
    }

    /** L'adresse de la cellule où le parc saisit, quand la ligne en est une. */
    get adresseSaisieOuverte(): string | null {
        const l = this.ligneOuverte;
        if (!l || l.genre !== 'input') {
            return null;
        }
        return libelleCellule(l.sheet, l.ligne_excel, l.colonne_excel);
    }

    /** L'adresse de la cellule où la méthode calcule le repli. */
    get adresseRepliOuverte(): string | null {
        const l = this.ligneOuverte;
        if (!l || l.genre === 'input') {
            return null;
        }
        return libelleCellule(l.sheet, l.ligne_excel, l.colonne_excel);
    }

    get saisiePossibleOuverte(): boolean {
        const l = this.ligneOuverte;
        return !!l && (l.genre === 'input' || l.genre === 'consolidation');
    }

    get valeurOuverte(): FormulaValue | null {
        return this.ligneOuverte ? this.valeurPour(this.ligneOuverte) : null;
    }

    get batLibelle(): string | null {
        return this.batId === null ? null : 'enregistrement n° ' + this.batId;
    }

    /**
     * « Voir dans l'arbre » : l'arbre annoté est le lot 3.
     *
     * On le dit, plutôt que de laisser un bouton sans effet. Le `@Output()` du
     * tiroir, lui, est bien réel : le jour où l'arbre arrive, c'est ici que la
     * navigation se branche, et nulle part dans le tiroir.
     */
    allerVersArbre(): void {
        const ancre = this.ligneOuverte ? this.ligneOuverte.excel_simple_name : '';
        // Le tiroir se ferme d'abord : le message s'afficherait derrière lui.
        this.fermerTiroir();
        this.messageArbre = 'L\'arbre annoté « chemin pris » est le lot 3 : il '
            + 'n\'est pas encore branché sur cet écran. L\'ancre durable de la '
            + 'ligne est « ' + ancre + ' » — c\'est elle qui s\'y retrouvera, '
            + 'et non son numéro de ligne, qui n\'est qu\'un ordinal '
            + 'd\'affichage.';
    }

    /**
     * « Saisir une valeur » : une valeur de bâtiment, jamais une formule.
     *
     * L'écriture elle-même n'appartient pas à cet écran ; ce qui lui appartient
     * est de ne jamais laisser croire qu'il édite la méthode.
     */
    demanderSaisie(): void {
        const l = this.ligneOuverte;
        const champ = l && l.nom_backend ? ' « ' + l.nom_backend + ' »' : '';
        const colonne = l && l.column ? ' (colonne ' + l.column + ')' : '';
        this.fermerTiroir();
        this.messageSaisie = 'La saisie se fait dans le formulaire du bâtiment, '
            + 'sur le champ' + champ + colonne + '. Elle modifie une valeur de '
            + 'ce bâtiment, et jamais la formule : aucun écran de cette '
            + 'application n\'édite une formule.';
    }
}

/** Le message d'erreur du backend, ou un repli français. */
function messageErreur(err: unknown, defaut: string): string {
    const e = err as { error?: { error?: string } } | null | undefined;
    return e?.error?.error || defaut;
}
