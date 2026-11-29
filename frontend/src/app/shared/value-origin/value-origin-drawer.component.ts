import {
    AfterViewInit,
    Component,
    ElementRef,
    EventEmitter,
    Input,
    OnDestroy,
    OnInit,
    Output,
    ViewChild,
} from '@angular/core';
import { CommonModule } from '@angular/common';
import {
    ConsolidationCas,
    FormulaValue,
} from '../../pages/admin/edition/formula-viewer/formula-node.model';
import { formatConstante } from '../../pages/admin/edition/formula-derivation/derivation.flatten';
import {
    ConsommateurAval,
    DerivationConsolidation,
    DerivationGenre,
    FonctionMarque,
} from '../../pages/admin/edition/formula-derivation/derivation-row.model';
import {
    SaisieRepli,
    Signe,
    SuffixeOrigine,
    Ton,
    ValeurAffichee,
    classeTon as classeTonUtil,
    fonctionsRepliPython,
    fonctionsSansMoteur,
    phraseRetenue,
    saisieRepli,
    signeNature,
    signesEtat,
    suffixeOrigine,
    valeurRetenue,
} from '../../pages/admin/edition/formula-derivation/formula-signes.util';

/** Un identifiant de titre unique par tiroir monté, pour `aria-labelledby`. */
let compteurTiroir = 0;

/**
 * Le tiroir « d'où vient ce nombre » — lot 4, § 4.4 mode C.
 *
 * Réutilisable **tel quel** depuis la table de dérivation, depuis l'arbre et
 * depuis la fiche bâtiment. Trois conditions à cette réutilisabilité, et elles
 * sont des contraintes, pas des préférences :
 *
 * 1. **Aucun appel HTTP ici.** Tout entre par des `@Input()` explicites. Un
 *    tiroir qui irait chercher sa valeur lui-même créerait un second chemin de
 *    lecture, donc une seconde notion de « source » dans la même page — la
 *    cause exacte des ambiguïtés que ce chantier inventorie par ailleurs.
 * 2. **Aucune donnée dérivée d'une mise en page.** Les phrases viennent de
 *    `formula-signes.util` et de `shared/provenance`, en un seul exemplaire.
 * 3. **Aucune unité fabriquée.** Le modèle n'en porte aucune. L'unité, quand
 *    elle existe, vit dans le texte d'aide du champ ou dans son nom : c'est
 *    pourquoi l'aide est affichée ici, et pourquoi aucun suffixe n'est ajouté
 *    à un nombre.
 *
 * Le bouton « Saisir une valeur » édite **une valeur de bâtiment, jamais une
 * formule** (D1) : le libellé et la phrase qui l'accompagne le disent, et ce
 * n'est pas une précaution de style — l'écran « Modifier la méthode de calcul »
 * est aujourd'hui un leurre, et rien ne doit en ajouter un second.
 */
// `FormsModule` n'est pas importé, et c'est volontaire : ce tiroir n'affiche
// aucun contrôle de formulaire — il montre d'où vient un nombre, il ne le
// modifie pas. Angular signale un import de module inutilisé, et un
// avertissement de compilation qu'on apprend à ignorer en masque un vrai.
@Component({
    selector: 'app-value-origin-drawer',
    standalone: true,
    imports: [CommonModule],
    templateUrl: './value-origin-drawer.component.html',
    styleUrls: ['./value-origin-drawer.component.scss'],
})
export class ValueOriginDrawerComponent implements OnInit, AfterViewInit, OnDestroy {
    /** Le nom lisible de la grandeur. */
    @Input() titre = '';
    /** L'ancre durable, affichée telle quelle : c'est elle qui se partage. */
    @Input() ancre: string | null = null;
    /** L'ordinal de rendu de la ligne d'origine, s'il y en a une. Non persisté. */
    @Input() ordinal: number | null = null;
    /** Ce qu'est la grandeur dans la méthode, hors de toute valeur. */
    @Input() genre: DerivationGenre = 'input';
    /** La formule propre de la grandeur est une constante. */
    @Input() constante = false;
    /** La valeur, telle que le serveur l'a résolue. `null` = non interrogée. */
    @Input() valeur: FormulaValue | null = null;
    /** `false` ⇒ la méthode n'a pas tourné : toutes les absences changent de sens. */
    @Input() calcule = true;
    /** Le texte d'aide du champ. C'est là, ou dans le nom, que vit l'unité. */
    @Input() aide: string | null = null;
    @Input() typeChamp: string | null = null;
    @Input() valeursPossibles: string | null = null;
    /** La cellule où le parc saisit, en clair (« feuille sheet_Inputs, ligne 2 »). */
    @Input() adresseSaisie: string | null = null;
    /** La cellule où la méthode calcule le repli, en clair. */
    @Input() adresseRepli: string | null = null;
    /** Le nom de colonne SQL : la clé de jointure, utile à qui diagnostique. */
    @Input() nomColonne: string | null = null;
    /** Les cas de consolidation, quand la grandeur en porte. */
    @Input() consolidation: DerivationConsolidation | null = null;
    /** Les fonctions de l'expression : d'où viennent `repli Python` et `non évaluable`. */
    @Input() fonctions: FonctionMarque[] = [];
    /** Les consommateurs en aval : « Utilisée par § … ». */
    @Input() consommateurs: ConsommateurAval[] = [];
    /** Le bâtiment dont on parle, pour que le tiroir dise de qui il s'agit. */
    @Input() batLibelle: string | null = null;
    /** `false` ⇒ le bouton de saisie n'a pas de sens ici (étape, indicateur). */
    @Input() saisiePossible = true;

    @Output() ferme = new EventEmitter<void>();
    @Output() voirDansLArbre = new EventEmitter<void>();
    @Output() saisirValeur = new EventEmitter<void>();

    @ViewChild('tiroir') tiroirRef?: ElementRef<HTMLElement>;

    readonly idTitre = 'vod-titre-' + (++compteurTiroir);

    /** L'élément qui a ouvert le tiroir ; le focus lui revient à la fermeture. */
    private declencheur: HTMLElement | null = null;

    ngOnInit(): void {
        const actif = document.activeElement;
        this.declencheur = actif instanceof HTMLElement ? actif : null;
    }

    ngAfterViewInit(): void {
        // Le focus est porté sur le tiroir lui-même (`tabindex="-1"`) et non sur
        // son premier bouton : un lecteur d'écran annonce ainsi le titre du
        // dialogue avant son contenu.
        this.tiroirRef?.nativeElement.focus();
    }

    ngOnDestroy(): void {
        // Le parent démonte le tiroir : c'est ici, et nulle part ailleurs, que
        // le focus revient à son déclencheur. Le faire dans `fermer()` seul
        // laisserait le focus sur le `<body>` quand la fermeture vient d'ailleurs.
        const cible = this.declencheur;
        this.declencheur = null;
        if (cible && cible.isConnected) {
            cible.focus();
        }
    }

    fermer(): void {
        this.ferme.emit();
    }

    /**
     * Le piège à tabulation, sans lequel `aria-modal="true"` mentirait.
     *
     * Annoncer un dialogue modal à une technologie d'assistance tout en
     * laissant la tabulation ressortir dans la page derrière, c'est promettre
     * un confinement qui n'existe pas. Dix lignes suffisent à le tenir.
     *
     * Le paramètre est un `Event`, pas un `KeyboardEvent` : sur une liaison à
     * pseudo-événement (`(keydown.tab)`, `(keydown.shift.tab)`), Angular passe
     * par son greffon de touches et ne type plus `$event` qu'en `Event`.
     * Déclarer `KeyboardEvent` ici arrête la compilation du gabarit ; le
     * resserrement se fait donc dans le corps, où il est vérifiable.
     */
    surTabulation(evenement: Event): void {
        const event = evenement as KeyboardEvent;
        const racine = this.tiroirRef?.nativeElement;
        if (!racine) {
            return;
        }
        const selecteur = 'a[href], button:not([disabled]), input:not([disabled]),'
            + ' select:not([disabled]), textarea:not([disabled]), summary,'
            + ' [tabindex]:not([tabindex="-1"])';
        const cibles = Array.from(racine.querySelectorAll<HTMLElement>(selecteur))
            .filter(el => el.offsetParent !== null);
        if (cibles.length === 0) {
            event.preventDefault();
            racine.focus();
            return;
        }
        const premier = cibles[0];
        const dernier = cibles[cibles.length - 1];
        const actif = document.activeElement;
        if (event.shiftKey && (actif === premier || actif === racine)) {
            event.preventDefault();
            dernier.focus();
        } else if (!event.shiftKey && actif === dernier) {
            event.preventDefault();
            premier.focus();
        }
    }

    // -- Les trois axes de signes, composés une fois par cycle de rendu ------

    get retenue(): ValeurAffichee {
        return valeurRetenue(this.valeur, this.calcule);
    }

    get nature(): Signe {
        return signeNature(this.genre, this.constante, this.valeur);
    }

    get etats(): Signe[] {
        return signesEtat(this.valeur, this.calcule, this.fonctions);
    }

    get origine(): SuffixeOrigine | null {
        return suffixeOrigine(this.valeur?.provenance ?? null);
    }

    get sr(): SaisieRepli {
        return saisieRepli(this.valeur);
    }

    get phrase(): string {
        return phraseRetenue(this.titre, this.valeur, this.calcule);
    }

    /** Les causes probables pré-jointes par le serveur, nommées. */
    get causes(): { column: string | null; name: string | null }[] {
        return this.valeur?.erreur_causes ?? [];
    }

    get sansMoteur(): string[] {
        return fonctionsSansMoteur(this.fonctions);
    }

    get repliPython(): string[] {
        return fonctionsRepliPython(this.fonctions);
    }

    /** `lecture_seule` et `cache` ne se devinent pas : ils se disent. */
    get phraseMasquage(): string | null {
        if (!this.valeur) {
            return null;
        }
        if (this.valeur.masquage === 'cache') {
            return 'Le réglage du groupe masque cette valeur : elle existe, le '
                + 'calcul l\'a vue, et elle ne s\'affiche pas.';
        }
        if (this.valeur.masquage === 'lecture_seule') {
            return 'Le réglage du groupe protège cette valeur : elle '
                + 's\'affiche, mais ne se modifie pas depuis un formulaire.';
        }
        return null;
    }

    /** Les cas de la règle de consolidation, quand elle a été reconnue. */
    get cas(): ConsolidationCas[] {
        return this.consolidation?.cas ?? [];
    }

    /**
     * La règle existe mais n'a pas été reconnue (D4).
     *
     * Un échec de reconnaissance est affichable ; une reconnaissance fausse ne
     * l'est pas. On dit donc le nombre de règles, et on n'en déduit rien.
     */
    get consolidationNonReconnue(): boolean {
        return !!this.consolidation && this.consolidation.cas === null;
    }

    /** Un cas de consolidation, en une phrase. */
    libelleCas(c: ConsolidationCas): string {
        let donne: string;
        if (c.donne.node_type === 'constant') {
            donne = formatConstante(c.donne.value);
        } else if (c.donne.node_type === 'input') {
            donne = 'la saisie du bâtiment';
        } else {
            donne = 'une valeur calculée par la méthode';
        }
        if (c.condition === null) {
            return 'sinon → ' + donne;
        }
        if (c.genre === 'repli') {
            return 'rien de saisi → ' + donne;
        }
        if (c.genre === 'reecriture') {
            return 'saisi ' + formatConstante(c.valeur_comparee) + ' → ' + donne;
        }
        return 'si la condition est vraie → ' + donne;
    }

    classeTon(ton: Ton): string {
        return classeTonUtil(ton);
    }

    /** Le jeton de qualité, en valeur CSS. Jamais une couleur littérale. */
    jetonQualite(jeton: string): string {
        return 'var(' + jeton + ')';
    }
}
