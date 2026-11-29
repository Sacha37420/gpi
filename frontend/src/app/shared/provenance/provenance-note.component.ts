import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';

import {
    FiabiliteAffichage, ProvenanceEntree, fiabiliteAffichage,
    provenanceAvertissements, provenanceCitation, provenanceNote,
} from './provenance.util';
import {
    NatureValeur, absencePhrase, estReecrite, natureADire, naturePhrase,
    texteValeur,
} from './nature-valeur.util';

/**
 * D'où vient cette valeur, et qu'a vu le calcul — un seul bloc, pour tous les
 * écrans.
 *
 * Ce bloc était écrit **deux fois à l'identique** dans le seul formulaire qui
 * l'affichait, entièrement en `style=` en ligne, avec cinq couleurs en dur,
 * une classe définie dans aucune feuille, et des emoji en guise d'icônes. Les
 * autres écrans — le tableau de saisie, le formulaire public — n'avaient rien
 * du tout : une valeur écrite par un enrichissement s'y affichait exactement
 * comme une saisie humaine vérifiée.
 *
 * Trois choses que ce composant tient, et qui ne sont pas négociables :
 *
 * 1. **Une origine inconnue n'est pas une saisie.** `origine: null` veut dire
 *    qu'on ne sait pas — c'est le cas de toutes les valeurs écrites avant
 *    l'existence de la table de provenance — et l'avertissement le dit en
 *    toutes lettres.
 * 2. **La fiabilité ne passe jamais par la seule couleur.** Le rang chiffré
 *    (« 4/5 ») accompagne toujours la pastille, qui ne porte qu'un jeton
 *    `--app-quality-*`.
 * 3. **La réécriture s'affiche ici aussi.** Un formulaire qui montre « Mixte »
 *    pendant que le calcul a vu « Artificialisée claire » ment, et aucun
 *    contrôle d'import ne peut détecter ce décalage.
 *
 * Aucune information n'est portée par une infobulle : tout ce qui compte est
 * écrit.
 */
@Component({
    standalone: true,
    selector: 'app-provenance-note',
    imports: [CommonModule],
    templateUrl: './provenance-note.component.html',
    styleUrls: ['./provenance-note.component.scss'],
})
export class ProvenanceNoteComponent {
    /** Ce que le serveur dit de l'origine. `null` = rien de connu. */
    @Input() entree: ProvenanceEntree | null = null;

    /** Ce que le serveur dit de la nature. `null` = rien à signaler. */
    @Input() nature: NatureValeur | null = null;

    /**
     * Le nom du champ, pour que l'avertissement de réécriture se lise seul
     * dans un lecteur d'écran. Facultatif.
     */
    @Input() champ = '';

    // ─── Provenance ──────────────────────────────────────────────────────────

    /** Y a-t-il une note d'origine à afficher ? */
    get aNote(): boolean {
        return !!this.entree;
    }

    get note(): string {
        return provenanceNote(this.entree);
    }

    get citation(): string | null {
        return provenanceCitation(this.entree);
    }

    /**
     * Les avertissements, **en toutes lettres**. `arbitrage` et
     * `maille: groupe` sont les deux signaux les moins intuitifs du lot :
     * les réduire à un glyphe les perdrait.
     */
    get avertissements(): string[] {
        return provenanceAvertissements(this.entree);
    }

    get fiabilite(): FiabiliteAffichage | null {
        return fiabiliteAffichage(this.entree?.fiabilite);
    }

    /**
     * La classe de la pastille de fiabilité, dérivée du jeton rendu par
     * l'util — jamais une couleur écrite ici. `--app-quality-best` devient
     * `prov-fiab--best`, et la feuille du composant fait le lien avec le
     * jeton. Une liaison `[style.background]="'var(' + jeton + ')'"` aurait
     * marché aussi, mais elle remettrait une valeur de couleur dans le
     * gabarit.
     */
    get classeFiabilite(): string {
        const jeton = this.fiabilite?.jeton ?? '--app-quality-unknown';
        return 'prov-fiab--' + jeton.replace('--app-quality-', '');
    }

    /** « 4/5 », ou « rang inconnu » — jamais une couleur seule. */
    get rangFiabilite(): string {
        const f = this.fiabilite;
        if (!f) { return ''; }
        return f.rang === null ? 'rang inconnu' : `${f.rang}/${f.sur}`;
    }

    // ─── Nature ──────────────────────────────────────────────────────────────

    /** La nature mérite-t-elle un bloc ? Une saisie ordinaire, non. */
    get aNature(): boolean {
        return natureADire(this.nature);
    }

    /** Nommée `phraseNature` et non `naturePhrase` : le nom court est celui de
     *  la fonction importée, et deux identifiants identiques dans le même
     *  fichier se lisent mal même quand TypeScript les départage. */
    get phraseNature(): string | null {
        return naturePhrase(this.nature?.retenue_de);
    }

    get phraseAbsence(): string | null {
        return absencePhrase(this.nature?.absence);
    }

    /** Le repli de la méthode **nommé** — il ne l'est qu'avec un `kind_id`. */
    get repliNomme(): string | null {
        const repli = texteValeur(this.nature?.valeur_repli);
        return repli === '' ? null : repli;
    }

    get repliEcarte(): boolean {
        return !!this.nature?.repli_ecarte;
    }

    // ─── Réécriture ──────────────────────────────────────────────────────────

    get estReecrit(): boolean {
        return estReecrite(this.nature);
    }

    /** Ce que le parc a déclaré, et que le formulaire affiche. */
    get reecritureDe(): string {
        const de = texteValeur(this.nature?.reecriture?.de);
        return de === '' ? 'rien' : de;
    }

    /** Ce que le calcul a réellement vu. */
    get reecritureVers(): string {
        const vers = texteValeur(this.nature?.reecriture?.vers);
        return vers === '' ? 'rien' : vers;
    }

    /**
     * Une réécriture **déclarée** par la méthode se cite ; une réécriture
     * seulement constatée — en comparant la saisie à la valeur retenue —
     * s'annonce comme telle. La distinction compte : la seconde peut être le
     * symptôme d'un tout autre défaut.
     */
    get reecriturePhrase(): string {
        return this.nature?.reecriture?.declaree
            ? 'Cette traduction est déclarée par la méthode de calcul.'
            : 'Cette traduction n\'est pas déclarée par la méthode : elle est '
              + 'constatée en comparant la saisie à la valeur retenue.';
    }

    /** Rien à afficher du tout : le composant ne pose alors aucune boîte. */
    get vide(): boolean {
        return !this.aNote && !this.aNature;
    }
}
