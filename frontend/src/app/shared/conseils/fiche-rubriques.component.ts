import { Component, Input, OnChanges } from '@angular/core';
import { CommonModule } from '@angular/common';

import { ConseilFiche, ConseilRubrique } from '../../pages/admin/edition/conseils-inventaire/conseils.model';
import {
    FicheLecture,
    libelleRubrique,
    lireFiche,
    valeurRubrique,
} from './fiche-libelle.util';

/**
 * Le rendu d'une fiche de conseil, depuis ses **rubriques**.
 *
 * Il reprend la forme du gabarit normatif de la chaîne de fabrication
 * (`.ai_wrapper/prompts/ami4bat/4-conseils.md`) et ses noms de classes
 * — `fiche-conseil`, `thematique`, `description` — pour que la continuité
 * visuelle tienne. Mais le contenu est du **texte dans un gabarit Angular** :
 * `ConseilFiche.bloc`, qui porte le HTML pré-assemblé, n'est jamais injecté
 * ici, ni par `innerHTML`, ni par `bypassSecurityTrustHtml`.
 *
 * Deux conséquences assumées :
 *
 * - une rubrique sans valeur **ne s'affiche pas** — le gabarit l'exige — mais
 *   le compte des manquantes s'affiche, parce qu'une fiche incomplète doit se
 *   voir ;
 * - chaque valeur est montrée **avec le libellé de sa rubrique**, y compris le
 *   titre et la thématique : les libellés du classeur en place sont connus pour
 *   être décalés d'une colonne, et un affichage qui tairait la provenance
 *   rendrait ce décalage invisible une fois de plus.
 *
 * Ce composant ne fait aucun appel HTTP et ne porte aucune logique métier :
 * il reçoit une fiche et la rend.
 */
@Component({
    selector: 'app-fiche-rubriques',
    standalone: true,
    imports: [CommonModule],
    templateUrl: './fiche-rubriques.component.html',
    styleUrls: ['./fiche-rubriques.component.scss'],
})
export class FicheRubriquesComponent implements OnChanges {
    @Input() fiche: ConseilFiche | null = null;

    lecture: FicheLecture = lireFiche(null);

    ngOnChanges(): void {
        this.lecture = lireFiche(this.fiche);
    }

    libelle(rubrique: ConseilRubrique): string {
        return libelleRubrique(rubrique);
    }

    valeur(rubrique: ConseilRubrique): string {
        return valeurRubrique(rubrique);
    }
}
