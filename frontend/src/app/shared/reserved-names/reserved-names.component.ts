import { Component, Input, OnInit } from '@angular/core';
import { CommonModule } from '@angular/common';
import {
  ReservedNamesCatalogue, TransversaliteService,
} from '../../services/transversalite_service';

/**
 * Les noms réservés du Bilan thermique et des Performances réelles
 * (transversalité, lot 9), lus dans `v1/transversalitecatalogueget` — jamais
 * recopiés ici. Chaque nom se copie d'un clic, pour l'écrire tel quel dans un
 * classeur : l'unité fait partie du nom.
 *
 * Employé dans la page d'import des méthodes (tous les modules, replié) et
 * dans l'aide de chaque module (`source`, déplié).
 */
@Component({
  selector: 'app-reserved-names',
  standalone: true,
  imports: [CommonModule],
  template: `
    <details class="border border-gray-200 rounded p-2 text-sm" [open]="open">
      <summary class="cursor-pointer font-semibold">{{ title }}</summary>
      <div *ngIf="error" class="ui-notice ui-notice--danger mt-2">{{ error }}</div>
      <ng-container *ngIf="catalogue as c">
        <p class="text-xs text-gray-600 mt-2">
          Ces noms désignent des valeurs <strong>produites</strong> par les modules et recopiées
          automatiquement dans le parc. Une méthode de calcul peut les <strong>lire</strong> (déclarez-les
          comme données d'entrée, nom exact, unité comprise) mais jamais les <strong>produire</strong>.
          Tout nom commençant par {{ prefixesText(c) }} doit être l'un d'eux.
        </p>
        <ul class="text-xs text-gray-700 mt-2 space-y-1 list-disc ml-5">
          <li *ngFor="let p of c.pieges"><strong>{{ p.titre }}.</strong> {{ p.texte }}</li>
        </ul>
        <div *ngFor="let s of sourcesOf(c)" class="mt-3">
          <div class="font-semibold text-xs mb-1">{{ s.libelle }} — {{ s.entrees.length }} noms</div>
          <div class="overflow-x-auto">
            <table class="text-xs w-full">
              <thead>
                <tr class="text-left text-gray-500">
                  <th class="pr-2">Nom</th><th class="pr-2">Type</th><th class="pr-2">Échelle</th>
                  <th class="pr-2">Au site</th><th>À tester avant usage</th>
                </tr>
              </thead>
              <tbody>
                <tr *ngFor="let e of s.entrees" class="border-t border-gray-100 align-top">
                  <td class="pr-2 py-0.5">
                    <!--
                      Commande dense dans une ligne de tableau : niveau
                      tertiaire du socle. Était un "hover:underline" sans
                      affordance au repos — rien ne disait que le nom se
                      cliquait. "rn-name" ne porte que la géométrie : la police
                      à chasse fixe, indispensable puisque c'est ce nom-là qu'on
                      recopie, unité comprise.
                    -->
                    <button type="button" class="ui-btn ui-btn--tertiary rn-name"
                            [attr.aria-label]="'Copier le nom ' + e.nom"
                            title="Copier le nom"
                            (click)="copy(e.nom)">{{ e.nom }}</button>
                    <span *ngIf="copied === e.nom" class="rn-copied ml-1">copié</span>
                  </td>
                  <td class="pr-2">{{ e.type }}</td>
                  <td class="pr-2">{{ e.echelle_libelle }}</td>
                  <td class="pr-2">{{ e.echelle === 'site' ? e.regle_libelle : '—' }}</td>
                  <td>{{ e.couverture ?? '—' }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </div>
      </ng-container>
    </details>
  `,
  // Géométrie seule : le socle est hors calque de cascade et un utilitaire
  // Tailwind ne peut donc pas l'écraser (cf l'en-tête de styles.scss).
  // `font-mono` posé sur un `.ui-btn` ne faisait plus rien.
  styles: [
    `
      .rn-name {
        font-family: var(--app-font-family-mono);
        text-align: left;
        white-space: normal;
      }

      .rn-copied {
        color: var(--app-success-text);
      }
    `
  ],
})
export class ReservedNamesComponent implements OnInit {
  /** Un seul module (`bilan_thermique`, `performance_reelle`), ou tous. */
  @Input() source: 'bilan_thermique' | 'performance_reelle' | null = null;
  @Input() title = 'Noms réservés (Bilan thermique, Performances réelles)';
  @Input() open = false;

  catalogue: ReservedNamesCatalogue | null = null;
  error = '';
  copied: string | null = null;

  constructor(private api: TransversaliteService) {}

  ngOnInit(): void {
    this.api.getCatalogue().subscribe({
      next: (c) => this.catalogue = c,
      error: () => this.error = 'Lecture du catalogue des noms réservés impossible.',
    });
  }

  sourcesOf(c: ReservedNamesCatalogue) {
    return this.source ? c.sources.filter(s => s.source === this.source) : c.sources;
  }

  prefixesText(c: ReservedNamesCatalogue): string {
    return c.prefixes.map(p => `« ${p} »`).join(' ou ');
  }

  copy(nom: string): void {
    navigator.clipboard?.writeText(nom).then(() => {
      this.copied = nom;
      setTimeout(() => { if (this.copied === nom) this.copied = null; }, 1500);
    });
  }
}
