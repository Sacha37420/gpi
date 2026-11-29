import { Component } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { GroupKindSelectorComponent } from '../../../../shared/group-kind-selector/group-kind-selector.component';
import { FicheRubriquesComponent } from '../../../../shared/conseils/fiche-rubriques.component';
import { lireFiche, valeurRubrique } from '../../../../shared/conseils/fiche-libelle.util';
import { messageErreur } from '../../../../shared/conseils/erreur.util';
import { FormulaService } from '../../../../services/formula_service';
import {
    ConseilColonne,
    ConseilFiche,
    ConseilsResponse,
    ConseilChampsResponse,
    ConseilRegleCompilee,
    ConseilRegleLigne,
    ConseilRegleLue,
    ConseilRegleMode,
    ConseilRegleOperateur,
    ConseilReglePubliee,
    VerdictCondition,
} from '../conseils-inventaire/conseils.model';

/**
 * Un champ citable dans une règle.
 *
 * Le type est pris **par indexation** de la réponse du serveur plutôt que par
 * import de `ConseilChampRegle`. Les deux sont équivalents ; l'indexation dit
 * en plus d'où vient la forme, et elle suit le contrat si le modèle renomme.
 *
 * À ne pas confondre avec `ConseilChamp`, qui décrit un champ **vu depuis une
 * condition déjà écrite** : son `nom` est `string | null`, parce que
 * `inputs.name` peut être nul en base, là où `champs_disponibles` écarte les
 * lignes sans nom.
 */
type ChampDeRegle = ConseilChampsResponse['champs'][number];

/** Une fiche de la liste de gauche, avec son intitulé déjà lu. */
interface FicheListee {
    fiche: ConseilFiche;
    titre: string;
    cleNumero: number;
}

/**
 * L'écran de rédaction d'une règle d'affichage de conseil (lot 7).
 *
 * **Une règle est un tableau de lignes, jamais une expression.** Chaque ligne
 * est un champ, un opérateur (« est » / « n'est pas ») et une valeur choisie
 * dans une liste. Le vocabulaire est délibérément pauvre — deux modes, deux
 * opérateurs, pas de parenthèses, pas de OU dans un ET — et l'écran le dit au
 * lieu de le laisser découvrir : *une règle qui ne tient pas dans cette forme
 * n'est pas écrite ici, elle est écrite dans le classeur.*
 *
 * **Rien n'est compilé ici.** « Vérifier » envoie le tableau de lignes au
 * serveur, qui compile, juge, et n'écrit rien. La raison n'est pas une
 * commodité : *n'est pas* se compile en inversant les branches d'un `SI`, et
 * surtout pas en `NON(…)`, absent du compilateur SQL — une règle écrite avec
 * `NON` ferait basculer la méthode entière sur le moteur Python. Le navigateur
 * ne fabrique donc aucune formule.
 *
 * **Trois choses que l'écran affiche avec leur conséquence**, parce que les
 * énoncer sans elles ne sert à rien : la valeur se choisit dans une liste ; le
 * champ lu est la valeur **consolidée** — la saisie brute n'est pas lue ; deux
 * lignes qui couvrent ensemble tout le domaine d'un champ sont refusées, et la
 * phrase affichée est celle du défaut réel (« cette règle serait vraie pour
 * tous les bâtiments »).
 *
 * **La formule produite s'affiche toujours**, en lecture seule : c'est
 * l'exemple qui enseigne la règle.
 */
@Component({
    selector: 'app-conseils-regles',
    standalone: true,
    imports: [CommonModule, FormsModule, GroupKindSelectorComponent, FicheRubriquesComponent],
    templateUrl: './conseils-regles.component.html',
    styleUrls: ['./conseils-regles.component.scss'],
})
export class ConseilsReglesComponent {
    groupId = -1;
    kindId = -1;

    // --- L'inventaire, pour la liste de gauche ------------------------------
    isLoadingInventaire = false;
    inventaireError = '';
    inventaire: ConseilsResponse | null = null;
    colonne: ConseilColonne | null = null;
    fiches: FicheListee[] = [];
    fichesAffichees: FicheListee[] = [];
    filtresFiches = {
        sansRegle: false,
        toujoursVraie: false,
        rubriquesManquantes: false,
    };

    // --- Les champs citables ------------------------------------------------
    isLoadingChamps = false;
    champsError = '';
    champsReponse: ConseilChampsResponse | null = null;
    champs: ChampDeRegle[] = [];
    modes: { code: ConseilRegleMode; libelle: string }[] = [];
    operateurs: { code: ConseilRegleOperateur; libelle: string }[] = [];
    /** Les trois règles à afficher au rédacteur, telles que le serveur les écrit. */
    regles: string[] = [];

    // --- La fiche choisie et sa règle ---------------------------------------
    ficheChoisie: ConseilFiche | null = null;
    mode: ConseilRegleMode = 'au_moins_une';
    lignes: ConseilRegleLigne[] = [];

    isLoadingRegle = false;
    regleError = '';
    lue: ConseilRegleLue | null = null;

    isCompiling = false;
    compilError = '';
    compilee: ConseilRegleCompilee | null = null;

    motif = '';
    isPublishing = false;
    publishError = '';
    publiee: ConseilReglePubliee | null = null;

    constructor(private formulaService: FormulaService) {}

    // -----------------------------------------------------------------------
    // Sélection
    // -----------------------------------------------------------------------

    onSelectionPrete(selection: { groupId: number; kindId: number }): void {
        this.groupId = selection.groupId;
        this.kindId = selection.kindId;
        this.chargerInventaire();
        this.chargerChamps();
    }

    onGroupChanged(groupId: number): void {
        this.groupId = groupId;
        this.chargerInventaire();
    }

    onKindChanged(kindId: number): void {
        this.kindId = kindId;
        this.oublierFiche();
        this.chargerInventaire();
        this.chargerChamps();
    }

    chargerInventaire(): void {
        this.inventaire = null;
        this.colonne = null;
        this.fiches = [];
        this.fichesAffichees = [];
        this.inventaireError = '';
        if (this.groupId === -1 || this.kindId === -1) {
            return;
        }
        this.isLoadingInventaire = true;
        // Aucun bâtiment : une règle appartient à la méthode, pas à un bâtiment.
        this.formulaService.getConseils(this.groupId, this.kindId, null, null).subscribe({
            next: (res: ConseilsResponse) => {
                this.inventaire = res;
                this.colonne = res.colonnes_de_conseil.length > 0
                    ? res.colonnes_de_conseil[0]
                    : null;
                this.preparerFiches();
                this.isLoadingInventaire = false;
            },
            error: (err: unknown) => {
                this.inventaireError = messageErreur(
                    err, 'Erreur lors du chargement des fiches de conseil.');
                this.isLoadingInventaire = false;
            },
        });
    }

    private chargerChamps(): void {
        this.champsReponse = null;
        this.champs = [];
        this.modes = [];
        this.operateurs = [];
        this.regles = [];
        this.champsError = '';
        if (this.kindId === -1) {
            return;
        }
        this.isLoadingChamps = true;
        this.formulaService.getConseilChamps(this.kindId).subscribe({
            next: (res: ConseilChampsResponse) => {
                this.champsReponse = res;
                this.champs = res.champs || [];
                this.modes = res.modes || [];
                this.operateurs = res.operateurs || [];
                // Les phrases du serveur, mot pour mot. Seuls les marqueurs
                // d'emphase Markdown sont retirés : ils ne sont pas du texte.
                this.regles = (res.regles_a_afficher || [])
                    .map((phrase) => phrase.replace(/\*\*/g, ''));
                this.isLoadingChamps = false;
            },
            error: (err: unknown) => {
                this.champsError = messageErreur(
                    err, 'Erreur lors du chargement des champs citables.');
                this.isLoadingChamps = false;
            },
        });
    }

    choisirColonne(colonne: ConseilColonne): void {
        this.colonne = colonne;
        this.oublierFiche();
        this.preparerFiches();
    }

    private preparerFiches(): void {
        const fiches = this.colonne ? this.colonne.fiches : [];
        this.fiches = fiches.map((fiche) => {
            const lecture = lireFiche(fiche);
            const numero = parseInt(String(fiche.numero).trim(), 10);
            return {
                fiche,
                titre: lecture.titre ? valeurRubrique(lecture.titre) : '',
                cleNumero: isNaN(numero) ? Number.MAX_SAFE_INTEGER : numero,
            };
        });
        this.recomposer();
    }

    recomposer(): void {
        this.fichesAffichees = this.fiches
            .filter((listee) => this.passeLesFiltres(listee))
            .sort((a, b) => a.cleNumero - b.cleNumero
                || a.fiche.numero.localeCompare(b.fiche.numero));
    }

    private passeLesFiltres(listee: FicheListee): boolean {
        if (this.filtresFiches.sansRegle && listee.fiche.a_une_regle) {
            return false;
        }
        if (this.filtresFiches.toujoursVraie
            && (!listee.fiche.condition
                || listee.fiche.condition.verdict !== 'toujours_vraie')) {
            return false;
        }
        if (this.filtresFiches.rubriquesManquantes
            && listee.fiche.rubriques_remplies >= listee.fiche.rubriques_total) {
            return false;
        }
        return true;
    }

    basculerFiltre(cle: 'sansRegle' | 'toujoursVraie' | 'rubriquesManquantes',
                   event: Event): void {
        const cible = event.target as HTMLInputElement | null;
        this.filtresFiches[cle] = cible ? cible.checked : false;
        this.recomposer();
    }

    // -----------------------------------------------------------------------
    // La fiche choisie
    // -----------------------------------------------------------------------

    choisirFiche(listee: FicheListee): void {
        this.ficheChoisie = listee.fiche;
        this.lignes = [];
        this.mode = 'au_moins_une';
        this.lue = null;
        this.regleError = '';
        this.compilee = null;
        this.compilError = '';
        this.publiee = null;
        this.publishError = '';
        this.motif = '';
        if (listee.fiche.cellule) {
            this.lireRegle(listee.fiche.cellule);
        }
    }

    private oublierFiche(): void {
        this.ficheChoisie = null;
        this.lignes = [];
        this.lue = null;
        this.compilee = null;
        this.publiee = null;
        this.motif = '';
    }

    private lireRegle(cellule: string): void {
        this.isLoadingRegle = true;
        this.regleError = '';
        this.lue = null;
        this.formulaService.lireConseilRegle(this.kindId, cellule).subscribe({
            next: (res: ConseilRegleLue) => {
                this.lue = res;
                if (res.lignes) {
                    // On repart des lignes du serveur, sans les champs
                    // d'affichage qu'il y ajoute : ils seront recalculés.
                    this.lignes = res.lignes.map((ligne) => ({
                        champ_ref: ligne.champ_ref,
                        operateur: ligne.operateur,
                        valeur: ligne.valeur,
                    }));
                    this.mode = res.mode || 'au_moins_une';
                } else {
                    // Forme hors vocabulaire : lecture seule, avec la raison.
                    this.lignes = [];
                }
                this.isLoadingRegle = false;
            },
            error: (err: unknown) => {
                this.regleError = messageErreur(
                    err, 'Erreur lors de la lecture de la règle existante.');
                this.isLoadingRegle = false;
            },
        });
    }

    /**
     * `true` ⇒ la règle en place ne se réécrit pas ici : le serveur n'a pas su
     * la ramener au vocabulaire de l'écran. *Une règle qu'on ne sait pas relire
     * ne doit pas être proposée à la réécriture.*
     */
    get lectureSeule(): boolean {
        return !!this.lue && this.lue.lignes === null;
    }

    // -----------------------------------------------------------------------
    // Le tableau de lignes
    // -----------------------------------------------------------------------

    /** Toute modification périme le dernier verdict : il ne doit pas survivre. */
    private invalider(): void {
        this.compilee = null;
        this.compilError = '';
        this.publiee = null;
        this.publishError = '';
    }

    ajouterLigne(): void {
        if (this.champs.length === 0) {
            return;
        }
        this.lignes = this.lignes.concat([{
            champ_ref: this.champs[0].ref,
            operateur: 'est',
            valeur: '',
        }]);
        this.invalider();
    }

    supprimerLigne(index: number): void {
        this.lignes = this.lignes.filter((_ligne, i) => i !== index);
        this.invalider();
    }

    setChamp(index: number, event: Event): void {
        const cible = event.target as HTMLSelectElement | null;
        const ligne = this.lignes[index];
        if (!cible || !ligne) {
            return;
        }
        ligne.champ_ref = cible.value;
        // Le domaine change avec le champ : garder l'ancienne valeur
        // produirait une comparaison hors domaine sans que rien ne le dise.
        ligne.valeur = '';
        this.invalider();
    }

    setOperateur(index: number, event: Event): void {
        const cible = event.target as HTMLSelectElement | null;
        const ligne = this.lignes[index];
        if (!cible || !ligne) {
            return;
        }
        ligne.operateur = cible.value as ConseilRegleOperateur;
        this.invalider();
    }

    setValeur(index: number, event: Event): void {
        const cible = event.target as HTMLSelectElement | HTMLInputElement | null;
        const ligne = this.lignes[index];
        if (!cible || !ligne) {
            return;
        }
        ligne.valeur = cible.value;
        this.invalider();
    }

    choisirMode(code: ConseilRegleMode): void {
        this.mode = code;
        this.invalider();
    }

    /** Le champ d'une ligne, retrouvé par sa référence de formule ou d'input. */
    champDe(ligne: ConseilRegleLigne): ChampDeRegle | null {
        for (const champ of this.champs) {
            if (champ.ref === ligne.champ_ref || champ.input_ref === ligne.champ_ref) {
                return champ;
            }
        }
        return null;
    }

    domaineDe(ligne: ConseilRegleLigne): string[] {
        const champ = this.champDe(ligne);
        return champ && champ.domaine ? champ.domaine : [];
    }

    /** `true` ⇒ le domaine n'est pas déclaré : la valeur devra être tapée. */
    domaineInconnu(ligne: ConseilRegleLigne): boolean {
        const champ = this.champDe(ligne);
        return !champ || champ.domaine === null;
    }

    /**
     * La réécriture qui frappe une valeur, s'il y en a une.
     *
     * Une valeur que la méthode traduit avant le calcul ne peut pas servir de
     * condition : le serveur la refusera. Elle est donc marquée **dans la liste
     * déroulante**, avant que le rédacteur la choisisse.
     */
    reecriturePour(champ: ChampDeRegle | null, valeur: string): { de: string; vers: string } | null {
        if (!champ) {
            return null;
        }
        const cherchee = valeur.trim().toLowerCase();
        for (const reecriture of champ.reecritures || []) {
            if (String(reecriture.de).trim().toLowerCase() === cherchee) {
                return reecriture;
            }
        }
        return null;
    }

    /**
     * La phrase d'avertissement d'une valeur réécrite, ou chaîne vide.
     *
     * Rendue en une seule méthode plutôt qu'en objet : un gabarit qui
     * déréférencerait `…!.de` après un `*ngIf` ne serait vérifié par personne.
     */
    phraseReecriture(ligne: ConseilRegleLigne): string {
        const reecriture = this.reecriturePour(this.champDe(ligne), ligne.valeur);
        if (!reecriture) {
            return '';
        }
        return 'La méthode réécrit « ' + reecriture.de + ' » en « '
            + reecriture.vers + ' » avant le calcul : cette valeur sera refusée, '
            + 'parce que la condition porte sur la valeur consolidée.';
    }

    /** `true` ⇒ le champ de cette ligne est lu après consolidation. */
    estConsolide(ligne: ConseilRegleLigne): boolean {
        const champ = this.champDe(ligne);
        return !!champ && champ.consolide;
    }

    /** Le repli de la méthode pour ce champ, ou chaîne vide. */
    repliDe(ligne: ConseilRegleLigne): string {
        const champ = this.champDe(ligne);
        return champ && champ.repli ? champ.repli : '';
    }

    /** `true` ⇒ aucun champ de la méthode ne porte la référence de cette ligne. */
    champInconnu(ligne: ConseilRegleLigne): boolean {
        return this.champDe(ligne) === null;
    }

    /** Le libellé d'une option, qui dit d'avance qu'elle sera refusée. */
    libelleValeur(champ: ChampDeRegle | null, valeur: string): string {
        const reecriture = this.reecriturePour(champ, valeur);
        if (!reecriture) {
            return valeur;
        }
        return valeur + ' — réécrite en « ' + reecriture.vers + ' », sera refusée';
    }

    /** `true` ⇒ au moins un refus du serveur désigne cette ligne. */
    aUnRefus(index: number): boolean {
        if (!this.compilee) {
            return false;
        }
        return this.compilee.refus.some((refus) => refus.ligne === index);
    }

    // -----------------------------------------------------------------------
    // Vérifier, puis publier
    // -----------------------------------------------------------------------

    private lignesPourServeur(): ConseilRegleLigne[] {
        return this.lignes.map((ligne) => ({
            champ_ref: ligne.champ_ref,
            operateur: ligne.operateur,
            valeur: ligne.valeur,
        }));
    }

    verifier(): void {
        if (!this.ficheChoisie || this.kindId === -1) {
            return;
        }
        this.isCompiling = true;
        this.compilError = '';
        this.compilee = null;
        this.publiee = null;
        this.formulaService
            .compilerConseilRegle(this.kindId, this.mode, this.ficheChoisie.numero,
                                  this.lignesPourServeur())
            .subscribe({
                next: (res: ConseilRegleCompilee) => {
                    this.compilee = res;
                    this.isCompiling = false;
                },
                error: (err: unknown) => {
                    this.compilError = messageErreur(
                        err, 'Erreur lors de la vérification de la règle.');
                    this.isCompiling = false;
                },
            });
    }

    get motifRenseigne(): boolean {
        return this.motif.trim() !== '';
    }

    get peutPublier(): boolean {
        return !!this.compilee
            && this.compilee.publiable
            && this.motifRenseigne
            && !this.isPublishing
            && !this.lectureSeule;
    }

    /**
     * Pourquoi « Publier » est désactivé. Un bouton grisé sans explication est
     * une impasse : la raison s'affiche à côté, en toutes lettres.
     */
    get raisonNonPubliable(): string {
        if (this.lectureSeule) {
            return 'Cette règle ne se réécrit pas ici : le serveur ne sait pas la '
                + 'ramener au vocabulaire de l\'écran.';
        }
        if (!this.compilee) {
            return 'Vérifier d\'abord : seule une règle compilée et jugée par le '
                + 'serveur peut être publiée.';
        }
        if (this.compilee.refus.length > 0) {
            return 'Le serveur refuse cette règle : les refus sont listés '
                + 'ci-dessous, chacun avec sa conséquence et le geste de '
                + 'correction.';
        }
        if (!this.compilee.publiable) {
            return 'Le serveur n\'autorise pas la publication de cette règle. La '
                + 'raison est dans les avertissements ci-dessous.';
        }
        if (!this.motifRenseigne) {
            return 'Le motif est obligatoire : une modification sans motif ne se '
                + 'relit pas six mois plus tard, et ne s\'annule pas en '
                + 'connaissance de cause.';
        }
        return '';
    }

    publier(): void {
        if (!this.ficheChoisie || !this.peutPublier) {
            return;
        }
        this.isPublishing = true;
        this.publishError = '';
        const cellule = this.ficheChoisie.cellule;
        this.formulaService
            .publierConseilRegle(this.kindId, this.mode, this.ficheChoisie.numero,
                                 this.lignesPourServeur(), this.motif.trim())
            .subscribe({
                next: (res: ConseilReglePubliee) => {
                    this.publiee = res;
                    this.motif = '';
                    this.isPublishing = false;
                    // Relire la règle : le journal de révisions vient de
                    // s'allonger, et c'est lui qui atteste l'écriture.
                    if (cellule) {
                        this.lireRegle(cellule);
                    }
                },
                error: (err: unknown) => {
                    this.publishError = messageErreur(
                        err, 'Erreur lors de la publication de la règle.');
                    this.isPublishing = false;
                },
            });
    }

    // -----------------------------------------------------------------------
    // Mots affichés
    // -----------------------------------------------------------------------

    /**
     * Un verdict en mots. `indecidable` se dit « forme non reconnue » et
     * jamais « variable » : les confondre ferait croire à une analyse qui n'a
     * pas eu lieu.
     */
    motVerdictCode(verdict: VerdictCondition | null | undefined): string {
        switch (verdict) {
            case 'toujours_vraie': return 'toujours vraie';
            case 'jamais_vraie': return 'jamais vraie';
            case 'variable': return 'variable';
            case 'indecidable': return 'forme non reconnue';
            default: return '';
        }
    }

    motVerdict(fiche: ConseilFiche): string {
        if (!fiche.condition) {
            return 'aucune règle';
        }
        return this.motVerdictCode(fiche.condition.verdict);
    }

    tonVerdict(fiche: ConseilFiche): string {
        const condition = fiche.condition;
        if (!condition) {
            return 'ui-badge';
        }
        switch (condition.verdict) {
            case 'toujours_vraie': return 'ui-badge ui-badge--warn';
            case 'jamais_vraie': return 'ui-badge ui-badge--warn';
            case 'indecidable': return 'ui-badge ui-badge--info';
            default: return 'ui-badge';
        }
    }

    /** Le verdict rendu par « Vérifier », en mots. */
    motVerdictCompile(): string {
        return this.compilee ? this.motVerdictCode(this.compilee.verdict) : '';
    }

    tonVerdictCompile(): string {
        if (!this.compilee) {
            return 'ui-badge';
        }
        switch (this.compilee.verdict) {
            case 'toujours_vraie': return 'ui-badge ui-badge--warn';
            case 'jamais_vraie': return 'ui-badge ui-badge--warn';
            case 'variable': return 'ui-badge ui-badge--success';
            default: return 'ui-badge ui-badge--info';
        }
    }

    /** L'en-tête : « 84 fiches · 66 règles · 39 toujours vraies · 18 sans règle ». */
    get enTete(): string {
        if (!this.colonne) {
            return '';
        }
        return [
            this.colonne.name,
            `${this.colonne.n_fiches} fiches`,
            `${this.colonne.n_regles} règles`,
            `${this.colonne.n_toujours_vraies} toujours vraies`,
            `${this.colonne.n_sans_regle} sans règle`,
        ].join(' · ');
    }

    rubriquesManquantes(fiche: ConseilFiche): number {
        return Math.max(0, fiche.rubriques_total - fiche.rubriques_remplies);
    }
}
