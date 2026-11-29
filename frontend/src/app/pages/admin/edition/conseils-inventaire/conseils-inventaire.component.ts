import { Component } from '@angular/core';
import { CommonModule } from '@angular/common';

import { GroupKindSelectorComponent } from '../../../../shared/group-kind-selector/group-kind-selector.component';
import { FicheRubriquesComponent } from '../../../../shared/conseils/fiche-rubriques.component';
import {
    aUneValeur,
    libelleRubrique,
    lireFiche,
    valeurRubrique,
} from '../../../../shared/conseils/fiche-libelle.util';
import { messageErreur } from '../../../../shared/conseils/erreur.util';
import { FormulaService } from '../../../../services/formula_service';
import { BatService } from '../../../../services/bat_service';
import {
    ConseilColonne,
    ConseilFiche,
    ConseilVote,
    ConseilsResponse,
    VerdictCondition,
} from './conseils.model';

/** Les six vues de la liste. Chacune porte son compte dans son libellé. */
type FiltreInventaire =
    | 'toutes'
    | 'retenues'
    | 'ecartees'
    | 'constantes'
    | 'sans_regle'
    | 'hors_catalogue';

type ColonneTri = 'numero' | 'fiche' | 'votes' | 'retenue' | 'condition';

/** Une ligne de l'inventaire, avec ce que l'affichage a besoin de pré-calculer. */
interface LigneInventaire {
    fiche: ConseilFiche;
    /** L'intitulé lu dans les rubriques, ou chaîne vide si la source n'en donne pas. */
    titre: string;
    /** Le libellé de la rubrique qui a fourni l'intitulé. */
    rubriqueDuTitre: string;
    verdict: VerdictCondition | null;
    cleNumero: number;
}

interface GroupeInventaire {
    cle: string;
    /** `null` ⇒ pas de groupement : la table n'affiche pas d'intertitre. */
    libelle: string | null;
    lignes: LigneInventaire[];
}

/** Le groupe des fiches auxquelles la rubrique de groupement ne donne rien. */
const SANS_VALEUR = 'rubrique non renseignée';

/** Plafond de la liste de bâtiments proposée. Au-delà, l'écran le dit. */
const LIMITE_BATIMENTS = 2000;

/**
 * L'inventaire des fiches de conseil d'une méthode de calcul (lot 5).
 *
 * **Ce que cet écran remplace.** Une colonne de texte par bâtiment contenant du
 * HTML pré-assemblé, injecté tel quel dans la page. Ici, rien n'est injecté :
 * les fiches sont rendues depuis leurs **rubriques** par `app-fiche-rubriques`,
 * et `ConseilFiche.bloc` n'est jamais lu comme du HTML.
 *
 * **Les trois défauts qu'il nomme à l'écran.**
 *
 * 1. *Les conditions structurellement constantes.* 39 conditions sur 66 sont
 *    toujours vraies, et rien ne le disait. Une ligne dont le verdict vaut
 *    `toujours_vraie` ou `jamais_vraie` porte un avertissement, et la phrase du
 *    serveur se déplie **en toutes lettres** — elle énonce la conséquence
 *    (« cette fiche sort pour tous les bâtiments du parc »), pas la forme.
 * 2. *`applicable_a_priori` a trois états.* `null` signifie « on ne sait pas »,
 *    faute de jumeau potentiel, et jamais « applicable ». C'est le défaut
 *    central : sans jumeau, l'écran précédent ne grisait rien et présentait une
 *    cinquantaine de recommandations comme actives.
 * 3. *Les vingt rubriques mortes.* Aucune formule ne les citait, donc aucun
 *    écran ne pouvait les lire. Elles arrivent ici avec leur libellé, se
 *    montrent fiche par fiche, et servent de critère de groupement.
 *
 * `indecidable` n'est pas `variable`, et l'écran ne les confond pas : la
 * première dit « la forme de la règle n'a pas été reconnue », la seconde
 * « la règle dépend du bâtiment ». Les confondre ferait croire à une analyse
 * qui n'a pas eu lieu.
 */
@Component({
    selector: 'app-conseils-inventaire',
    standalone: true,
    // Pas de `FormsModule` : aucun `ngModel` ici. Les deux listes déroulantes
    // passent par un `(change)` explicite, comme le reste du dépôt.
    imports: [CommonModule, GroupKindSelectorComponent, FicheRubriquesComponent],
    templateUrl: './conseils-inventaire.component.html',
    styleUrls: ['./conseils-inventaire.component.scss'],
})
export class ConseilsInventaireComponent {
    groupId = -1;
    kindId = -1;

    // --- Le parc : la liste des bâtiments, et le jumeau potentiel -----------
    /**
     * Les identifiants, en texte : c'est la forme que portent les `value` des
     * options et celle que `getConseils` attend. Les convertir une fois évite
     * de comparer un nombre à une chaîne dans le gabarit.
     */
    batiments: string[] = [];
    isLoadingBatiments = false;
    batimentsError = '';
    batimentsTronques = false;
    /** Chaîne vide ⇒ aucun bâtiment : c'est la vue de la méthode. */
    batId = '';
    /** Chaîne vide ⇒ pas de jumeau : `applicable_a_priori` vaudra `null`. */
    batIdPot = '';

    // --- L'inventaire -------------------------------------------------------
    isLoadingConseils = false;
    conseilsError = '';
    conseils: ConseilsResponse | null = null;
    colonne: ConseilColonne | null = null;

    filtre: FiltreInventaire = 'toutes';
    tri: ColonneTri = 'numero';
    sens: 'asc' | 'desc' = 'asc';
    /** Numéro de colonne de la rubrique de groupement. 0 ⇒ aucun groupement. */
    groupeParCol = 0;

    lignes: LigneInventaire[] = [];
    groupes: GroupeInventaire[] = [];
    rubriquesGroupables: { col: number; libelle: string }[] = [];
    comptes: Record<FiltreInventaire, number> = {
        toutes: 0, retenues: 0, ecartees: 0,
        constantes: 0, sans_regle: 0, hors_catalogue: 0,
    };

    private depliees = new Set<string>();

    readonly filtres: { code: FiltreInventaire; libelle: string; icone: string }[] = [
        { code: 'toutes', libelle: 'toutes', icone: '' },
        { code: 'retenues', libelle: 'retenues', icone: 'pi-check' },
        { code: 'ecartees', libelle: 'écartées', icone: 'pi-times-circle' },
        { code: 'constantes', libelle: 'condition constante', icone: 'pi-exclamation-triangle' },
        { code: 'sans_regle', libelle: 'sans règle', icone: 'pi-minus-circle' },
        { code: 'hors_catalogue', libelle: 'hors catalogue', icone: 'pi-question-circle' },
    ];

    readonly colonnesTriables: { code: ColonneTri; libelle: string }[] = [
        { code: 'numero', libelle: 'N°' },
        { code: 'fiche', libelle: 'Fiche' },
        { code: 'votes', libelle: 'Votes' },
        { code: 'retenue', libelle: 'Retenue' },
        { code: 'condition', libelle: 'Condition' },
    ];

    constructor(
        private formulaService: FormulaService,
        private batService: BatService,
    ) {}

    // -----------------------------------------------------------------------
    // Sélection
    // -----------------------------------------------------------------------

    onSelectionPrete(selection: { groupId: number; kindId: number }): void {
        this.groupId = selection.groupId;
        this.kindId = selection.kindId;
        this.chargerBatiments();
        this.chargerInventaire();
    }

    onGroupChanged(groupId: number): void {
        this.groupId = groupId;
        this.batId = '';
        this.batIdPot = '';
        this.chargerBatiments();
        this.chargerInventaire();
    }

    onKindChanged(kindId: number): void {
        this.kindId = kindId;
        this.chargerInventaire();
    }

    onBatSelect(event: Event): void {
        const cible = event.target as HTMLSelectElement | null;
        this.batId = cible ? cible.value : '';
        this.chargerInventaire();
    }

    onJumeauSelect(event: Event): void {
        const cible = event.target as HTMLSelectElement | null;
        this.batIdPot = cible ? cible.value : '';
        this.chargerInventaire();
    }

    private chargerBatiments(): void {
        this.batiments = [];
        this.batimentsError = '';
        this.batimentsTronques = false;
        if (this.groupId === -1) {
            return;
        }
        this.isLoadingBatiments = true;
        // `with_pot` à vrai : les enregistrements « potentiel » doivent pouvoir
        // être choisis comme jumeau, sinon `applicable_a_priori` reste à null.
        this.batService
            .getBatList(this.groupId, [], [], 0, LIMITE_BATIMENTS, true, false)
            .subscribe({
                next: (res: { batiment_ids: number[] }) => {
                    const ids = res.batiment_ids || [];
                    this.batimentsTronques = ids.length >= LIMITE_BATIMENTS;
                    this.batiments = ids.map((identifiant) => String(identifiant));
                    this.isLoadingBatiments = false;
                },
                error: (err: unknown) => {
                    this.batimentsError = messageErreur(
                        err, 'Erreur lors du chargement des bâtiments du parc.');
                    this.isLoadingBatiments = false;
                },
            });
    }

    chargerInventaire(): void {
        this.conseils = null;
        this.colonne = null;
        this.conseilsError = '';
        this.lignes = [];
        this.groupes = [];
        this.depliees.clear();
        if (this.groupId === -1 || this.kindId === -1) {
            return;
        }
        this.isLoadingConseils = true;
        this.formulaService
            .getConseils(this.groupId, this.kindId, this.batId || null, this.batIdPot || null)
            .subscribe({
                next: (res: ConseilsResponse) => {
                    this.conseils = res;
                    this.colonne = res.colonnes_de_conseil.length > 0
                        ? res.colonnes_de_conseil[0]
                        : null;
                    this.preparer();
                    this.isLoadingConseils = false;
                },
                error: (err: unknown) => {
                    this.conseilsError = messageErreur(
                        err, "Erreur lors du chargement de l'inventaire des conseils.");
                    this.isLoadingConseils = false;
                },
            });
    }

    choisirColonne(colonne: ConseilColonne): void {
        this.colonne = colonne;
        this.depliees.clear();
        this.preparer();
    }

    // -----------------------------------------------------------------------
    // Préparation des lignes
    // -----------------------------------------------------------------------

    private preparer(): void {
        const fiches = this.colonne ? this.colonne.fiches : [];

        this.lignes = fiches.map((fiche) => {
            const lecture = lireFiche(fiche);
            return {
                fiche,
                titre: lecture.titre ? valeurRubrique(lecture.titre) : '',
                rubriqueDuTitre: lecture.titre ? libelleRubrique(lecture.titre) : '',
                verdict: fiche.condition ? fiche.condition.verdict : null,
                cleNumero: this.cleNumerique(fiche.numero),
            };
        });

        // Les rubriques proposées au groupement : toutes celles dont au moins
        // une fiche porte une valeur. C'est ce qui ressuscite les colonnes que
        // personne ne pouvait lire.
        const groupables = new Map<number, string>();
        for (const fiche of fiches) {
            for (const rubrique of fiche.rubriques || []) {
                if (aUneValeur(rubrique) && !groupables.has(rubrique.col)) {
                    groupables.set(rubrique.col, libelleRubrique(rubrique));
                }
            }
        }
        this.rubriquesGroupables = Array.from(groupables.entries())
            .map((entree) => ({ col: entree[0], libelle: entree[1] }))
            .sort((a, b) => a.col - b.col);
        if (this.groupeParCol !== 0 && !groupables.has(this.groupeParCol)) {
            this.groupeParCol = 0;
        }

        this.comptes = {
            toutes: this.lignes.length,
            retenues: this.lignes.filter((l) => l.fiche.retenue === true).length,
            ecartees: this.lignes.filter((l) => l.fiche.retenue === false).length,
            // « Constante » couvre les deux verdicts démontrés : une fiche qui
            // sort toujours et une fiche qui ne sort jamais sont toutes deux
            // indépendantes du bâtiment, et aucun autre filtre ne les montre.
            constantes: this.lignes.filter(
                (l) => l.verdict === 'toujours_vraie' || l.verdict === 'jamais_vraie').length,
            sans_regle: this.lignes.filter((l) => !l.fiche.a_une_regle).length,
            hors_catalogue: this.lignes.filter((l) => !l.fiche.au_catalogue).length,
        };

        this.recomposer();
    }

    private recomposer(): void {
        const triees = this.lignes
            .filter((ligne) => this.passeLeFiltre(ligne))
            .sort((a, b) => this.comparer(a, b));

        if (this.groupeParCol === 0) {
            this.groupes = [{ cle: 'tout', libelle: null, lignes: triees }];
            return;
        }

        const paquets = new Map<string, LigneInventaire[]>();
        for (const ligne of triees) {
            const valeur = this.valeurDeRubrique(ligne.fiche, this.groupeParCol);
            const cle = valeur !== '' ? valeur : SANS_VALEUR;
            const liste = paquets.get(cle);
            if (liste) {
                liste.push(ligne);
            } else {
                paquets.set(cle, [ligne]);
            }
        }
        this.groupes = Array.from(paquets.entries())
            .map((entree) => ({ cle: entree[0], libelle: entree[0], lignes: entree[1] }))
            .sort((a, b) => {
                // Le groupe « non renseignée » reste en dernier, mais il reste
                // affiché : une absence silencieuse est un mensonge.
                if (a.cle === SANS_VALEUR) { return 1; }
                if (b.cle === SANS_VALEUR) { return -1; }
                return a.cle.localeCompare(b.cle);
            });
    }

    private passeLeFiltre(ligne: LigneInventaire): boolean {
        switch (this.filtre) {
            case 'retenues':
                return ligne.fiche.retenue === true;
            case 'ecartees':
                return ligne.fiche.retenue === false;
            case 'constantes':
                return ligne.verdict === 'toujours_vraie' || ligne.verdict === 'jamais_vraie';
            case 'sans_regle':
                return !ligne.fiche.a_une_regle;
            case 'hors_catalogue':
                return !ligne.fiche.au_catalogue;
            default:
                return true;
        }
    }

    private comparer(a: LigneInventaire, b: LigneInventaire): number {
        const facteur = this.sens === 'asc' ? 1 : -1;
        let ecart = 0;
        switch (this.tri) {
            case 'fiche':
                ecart = a.titre.localeCompare(b.titre);
                break;
            case 'votes':
                ecart = (a.fiche.votes_pour - b.fiche.votes_pour)
                    || (a.fiche.votes_total - b.fiche.votes_total);
                break;
            case 'retenue':
                ecart = this.rangRetenue(a.fiche) - this.rangRetenue(b.fiche);
                break;
            case 'condition':
                ecart = this.rangVerdict(a.verdict) - this.rangVerdict(b.verdict);
                break;
            default:
                ecart = a.cleNumero - b.cleNumero
                    || a.fiche.numero.localeCompare(b.fiche.numero);
                break;
        }
        if (ecart === 0) {
            ecart = a.cleNumero - b.cleNumero;
        }
        return ecart * facteur;
    }

    private cleNumerique(numero: string): number {
        const valeur = parseInt(String(numero).trim(), 10);
        return isNaN(valeur) ? Number.MAX_SAFE_INTEGER : valeur;
    }

    private rangRetenue(fiche: ConseilFiche): number {
        if (fiche.retenue === true) { return 0; }
        if (fiche.retenue === false) { return 1; }
        return 2;
    }

    private rangVerdict(verdict: VerdictCondition | null): number {
        switch (verdict) {
            case 'toujours_vraie': return 0;
            case 'jamais_vraie': return 1;
            case 'indecidable': return 2;
            case 'variable': return 3;
            default: return 4;
        }
    }

    valeurDeRubrique(fiche: ConseilFiche, col: number): string {
        for (const rubrique of fiche.rubriques || []) {
            if (rubrique.col === col) {
                return valeurRubrique(rubrique);
            }
        }
        return '';
    }

    // -----------------------------------------------------------------------
    // Commandes de la table
    // -----------------------------------------------------------------------

    choisirFiltre(code: FiltreInventaire): void {
        this.filtre = code;
        this.recomposer();
    }

    trier(colonne: ColonneTri): void {
        if (this.tri === colonne) {
            this.sens = this.sens === 'asc' ? 'desc' : 'asc';
        } else {
            this.tri = colonne;
            this.sens = 'asc';
        }
        this.recomposer();
    }

    ariaSort(colonne: ColonneTri): string {
        if (this.tri !== colonne) {
            return 'none';
        }
        return this.sens === 'asc' ? 'ascending' : 'descending';
    }

    iconeTri(colonne: ColonneTri): string {
        if (this.tri !== colonne) {
            return 'pi-sort-alt';
        }
        return this.sens === 'asc' ? 'pi-arrow-up' : 'pi-arrow-down';
    }

    onGroupementChange(event: Event): void {
        const cible = event.target as HTMLSelectElement | null;
        this.groupeParCol = cible ? parseInt(cible.value, 10) || 0 : 0;
        this.recomposer();
    }

    basculerDetail(numero: string): void {
        if (this.depliees.has(numero)) {
            this.depliees.delete(numero);
        } else {
            this.depliees.add(numero);
        }
    }

    estDepliee(numero: string): boolean {
        return this.depliees.has(numero);
    }

    /** `false` ⇒ le filtre courant ne laisse passer aucune fiche. */
    get aDesLignes(): boolean {
        for (const groupe of this.groupes) {
            if (groupe.lignes.length > 0) {
                return true;
            }
        }
        return false;
    }

    // -----------------------------------------------------------------------
    // Mots affichés — chaque signe tient par le mot, l'icône et la forme
    // -----------------------------------------------------------------------

    get aUnBatiment(): boolean {
        return this.batId.trim() !== '';
    }

    get aUnJumeau(): boolean {
        return this.batIdPot.trim() !== '';
    }

    /** L'en-tête : « Conseil adaptation · 66 fiches · 14 retenues · bât. 10432 ». */
    get enTete(): string {
        if (!this.colonne) {
            return '';
        }
        const morceaux = [
            this.colonne.name,
            `${this.colonne.n_fiches} fiches`,
        ];
        if (this.aUnBatiment) {
            morceaux.push(`${this.colonne.n_retenues} retenues`);
            morceaux.push(`bât. ${this.batId}`);
        } else {
            morceaux.push('vue de la méthode');
        }
        return morceaux.join(' · ');
    }

    libelleRetenue(fiche: ConseilFiche): string {
        if (fiche.retenue === true) { return 'oui'; }
        if (fiche.retenue === false) { return 'non'; }
        return 'sans objet';
    }

    iconeRetenue(fiche: ConseilFiche): string {
        if (fiche.retenue === true) { return 'pi-check'; }
        if (fiche.retenue === false) { return 'pi-times-circle'; }
        return 'pi-minus';
    }

    tonRetenue(fiche: ConseilFiche): string {
        if (fiche.retenue === true) { return 'ui-badge ui-badge--success'; }
        if (fiche.retenue === false) { return 'ui-badge'; }
        return 'ui-badge';
    }

    /**
     * Les trois états d'`applicable_a_priori`, et le troisième compte.
     *
     * `null` n'est pas « applicable » : c'est « on ne sait pas », faute de
     * jumeau potentiel. Sans cette phrase, un parc sans jumeau présenterait
     * toutes ses recommandations comme actives — le défaut qu'on corrige.
     */
    phraseApplicable(fiche: ConseilFiche): string {
        if (!this.aUnBatiment) {
            return 'aucun bâtiment choisi : la question ne se pose pas';
        }
        if (fiche.applicable_a_priori === true) {
            return 'applicable a priori : le jumeau potentiel ne porte pas cette fiche';
        }
        if (fiche.applicable_a_priori === false) {
            return 'non applicable a priori : la fiche sort aussi pour le jumeau potentiel';
        }
        if (!this.aUnJumeau) {
            return 'comparaison impossible : ce bâtiment n\'a pas de jumeau potentiel';
        }
        return 'comparaison impossible : la valeur du jumeau potentiel n\'a pas pu être lue';
    }

    iconeApplicable(fiche: ConseilFiche): string {
        if (!this.aUnBatiment) { return 'pi-minus'; }
        if (fiche.applicable_a_priori === true) { return 'pi-thumbs-up'; }
        if (fiche.applicable_a_priori === false) { return 'pi-stop'; }
        return 'pi-question-circle';
    }

    motApplicable(fiche: ConseilFiche): string {
        if (!this.aUnBatiment) { return 'sans objet'; }
        if (fiche.applicable_a_priori === true) { return 'applicable'; }
        if (fiche.applicable_a_priori === false) { return 'non applicable'; }
        return 'on ne sait pas';
    }

    tonApplicable(fiche: ConseilFiche): string {
        if (fiche.applicable_a_priori === null && this.aUnBatiment) {
            return 'ui-badge ui-badge--warn';
        }
        return 'ui-badge';
    }

    motVerdict(ligne: LigneInventaire): string {
        switch (ligne.verdict) {
            case 'toujours_vraie': return 'toujours vraie';
            case 'jamais_vraie': return 'jamais vraie';
            case 'variable': return 'variable';
            case 'indecidable': return 'forme non reconnue';
            default: return 'aucune règle';
        }
    }

    iconeVerdict(ligne: LigneInventaire): string {
        switch (ligne.verdict) {
            case 'toujours_vraie': return 'pi-exclamation-triangle';
            case 'jamais_vraie': return 'pi-exclamation-triangle';
            case 'variable': return 'pi-sliders-h';
            case 'indecidable': return 'pi-question-circle';
            default: return 'pi-minus';
        }
    }

    tonVerdict(ligne: LigneInventaire): string {
        switch (ligne.verdict) {
            case 'toujours_vraie': return 'ui-badge ui-badge--warn';
            case 'jamais_vraie': return 'ui-badge ui-badge--warn';
            case 'indecidable': return 'ui-badge ui-badge--info';
            default: return 'ui-badge';
        }
    }

    /**
     * La phrase du verdict. Celle du serveur fait foi et s'affiche telle
     * quelle ; les deux cas où il n'en écrit pas sont dits ici, et `indecidable`
     * ne se dit **jamais** comme `variable`.
     */
    phraseVerdict(ligne: LigneInventaire): string {
        const condition = ligne.fiche.condition;
        if (condition && condition.raison) {
            return condition.raison;
        }
        switch (ligne.verdict) {
            case 'variable':
                return 'Cette règle dépend du bâtiment : son verdict est démontré '
                    + 'sur le domaine déclaré des champs qu\'elle cite.';
            case 'indecidable':
                return 'La forme de cette règle n\'a pas été reconnue : aucune '
                    + 'analyse n\'a pu conclure. Ce n\'est pas « variable » — '
                    + 'personne n\'a vérifié que cette règle dépend du bâtiment.';
            default:
                return 'Cette fiche n\'a aucune règle d\'affichage dans la méthode.';
        }
    }

    /** `false` ⇒ le verdict n'est pas démontré, et l'écran le dit. */
    verdictDemontre(ligne: LigneInventaire): boolean {
        return !!ligne.fiche.condition && ligne.fiche.condition.exact;
    }

    votes(fiche: ConseilFiche): ConseilVote[] {
        return fiche.condition ? fiche.condition.votes : [];
    }

    /** Le libellé de la rubrique de groupement, pour les intertitres. */
    get libelleGroupement(): string {
        for (const rubrique of this.rubriquesGroupables) {
            if (rubrique.col === this.groupeParCol) {
                return rubrique.libelle;
            }
        }
        return '';
    }

    /**
     * Les champs dont la condition lit la valeur **consolidée**. C'est
     * contre-intuitif et rien ne le rend visible autrement : la saisie brute
     * n'est pas celle que le calcul compare.
     */
    champsConsolides(fiche: ConseilFiche): string {
        const condition = fiche.condition;
        if (!condition) {
            return '';
        }
        const noms = condition.champs
            .filter((champ) => champ.consolide)
            .map((champ) => champ.nom || champ.input_ref);
        return noms.join(', ');
    }

    /** L'opérateur d'un vote, en mots : un glyphe seul ne se lit pas à voix haute. */
    operateurLisible(operateur: string): string {
        switch (operateur) {
            case '=':
            case '==':
                return 'est';
            case '<>':
                return 'n\'est pas';
            case '>=':
                return 'est au moins';
            case '>':
                return 'est plus que';
            case '<=':
                return 'est au plus';
            case '<':
                return 'est moins que';
            default:
                return operateur;
        }
    }

    /** Le seuil de la condition, en une phrase, quand le serveur le donne. */
    phraseSeuil(fiche: ConseilFiche): string {
        const condition = fiche.condition;
        if (!condition || condition.seuil === null || !condition.operateur) {
            return '';
        }
        return 'La fiche sort quand la somme des votes '
            + this.operateurLisible(condition.operateur) + ' ' + condition.seuil + '.';
    }
}
