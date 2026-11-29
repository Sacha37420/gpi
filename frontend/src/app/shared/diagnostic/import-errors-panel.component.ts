import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';

import { BatService } from '../../services/bat_service';
import { ImportErrorSurface, ImportErrorsAnalysis } from '../../models/diagnostic.model';
import { resumerConsommation } from '../albert/albert-consommation';
import { messageErreurIa } from '../albert/albert-erreurs';
import { AlbertIndisponibleComponent } from '../albert/albert-indisponible.component';

/**
 * Panneau « expliquer ces erreurs d'import », réemployable par les pages qui
 * ingèrent un fichier : méthode de calcul, bâtiments, formulaires hors ligne,
 * relevés de capteurs, cartes GeoJSON.
 *
 * **Il ne corrige rien.** Il groupe un lot d'erreurs par cause et dit laquelle
 * traiter d'abord. Le fichier de l'utilisateur n'est jamais réécrit : un
 * import corrigé en silence serait pire qu'un import refusé.
 *
 * Trois règles d'affichage, qui viennent du modèle et non du goût :
 *
 * 1. **`appel_effectue` à faux n'est pas un échec.** Le modèle n'a pas été
 *    interrogé — rien à expliquer, ou lot vide — et `erreur` dit lequel. Une
 *    vraie panne arrive en 5xx et s'affiche en rouge. Les confondre ferait
 *    croire à une absence de problème.
 * 2. **Le `hint` de l'équipe technique s'affiche à part du `geste`.** Le
 *    premier est écrit par quelqu'un qui connaissait le cas ; le second est
 *    produit par un modèle. Les mêler ferait perdre la seule information dont
 *    la source est sûre.
 * 3. **Ce qui a été écarté reste visible.** `rejets` explique pourquoi une
 *    explication est plus courte qu'attendu, et `erreurs_non_couvertes` est un
 *    décompte, pas une faute.
 */
@Component({
  standalone: true,
  selector: 'app-import-errors-panel',
  imports: [CommonModule, AlbertIndisponibleComponent],
  template: `
    <div class="diag-panel" *ngIf="erreurs.length">
      <app-albert-indisponible></app-albert-indisponible>
      <!-- Cette action déclenche un appel facturé : elle doit se voir comme
           une commande, pas comme du texte. Le bouton ne portait aucune classe
           et rendait donc un bouton natif nu. -->
      <div class="ui-actions ui-actions--start">
        <button type="button" class="ui-btn ui-btn--secondary ui-btn--sm"
                (click)="expliquer()"
                [attr.aria-busy]="enCours"
                [disabled]="enCours || groupId < 0">
          Expliquer ces {{ erreurs.length }} erreur(s)
        </button>
        <span class="diag-cout" *ngIf="cout">{{ cout }}</span>
      </div>

      <!-- Panne réelle : le service n'a pas répondu. -->
      <div class="diag-erreur" *ngIf="erreurAppel">{{ erreurAppel }}</div>

      <ng-container *ngIf="analyse as a">
        <!-- Pas d'appel : ce n'est pas un échec, et ça ne se colore pas comme tel. -->
        <p class="diag-neutre" *ngIf="!a.appel_effectue">
          Aucune analyse n'a été lancée{{ a.erreur ? ' (' + a.erreur + ')' : '' }}.
        </p>

        <ng-container *ngIf="a.appel_effectue">
          <p class="diag-resume" *ngIf="a.resume">{{ a.resume }}</p>

          <div class="diag-groupe" *ngFor="let g of a.groupes">
            <div class="diag-cause">
              <span class="diag-priorite" *ngIf="g.priorite">{{ g.priorite }}</span>
              {{ g.cause }}
              <span class="diag-compte">{{ g.erreurs.length }} erreur(s)</span>
            </div>

            <p class="diag-geste">{{ g.geste }}</p>

            <!-- Rédigé par l'équipe technique : séparé, et dit comme tel. -->
            <div class="diag-hints" *ngIf="g.hints_humains.length">
              <span class="diag-hints-titre">Indications de l'équipe technique :</span>
              <ul>
                <li *ngFor="let h of g.hints_humains">{{ h }}</li>
              </ul>
            </div>

            <ul class="diag-erreurs-liees">
              <li *ngFor="let i of g.erreurs">
                <code *ngIf="localisation(i)">{{ localisation(i) }}</code>
                {{ message(i) }}
              </li>
            </ul>
          </div>

          <p class="diag-neutre" *ngIf="nonCouvertes.length">
            {{ nonCouvertes.length }} erreur(s) ne se rattachent à aucune cause commune :
            elles restent à traiter une par une.
          </p>

          <ul class="diag-avertissements" *ngIf="a.avertissements.length">
            <li *ngFor="let w of a.avertissements">{{ w }}</li>
          </ul>

          <details class="diag-rejets" *ngIf="a.rejets.length">
            <summary>{{ a.rejets.length }} élément(s) écarté(s) par la vérification</summary>
            <ul>
              <li *ngFor="let r of a.rejets"><em>{{ r.quoi }}</em> — {{ r.motif }}</li>
            </ul>
          </details>
        </ng-container>
      </ng-container>
    </div>
  `,
  styles: [`
    .diag-panel { border: 1px solid #d8dde3; border-radius: 6px; padding: 12px; margin: 12px 0; }
    /* La barre d'actions vient du socle (\`.ui-actions\`) : \`.diag-actions\`
       disposait le conteneur mais ne stylait jamais le bouton. */
    .diag-cout { font-size: 11px; color: #5b6770; }
    .diag-erreur { margin-top: 8px; color: #b02020; font-size: 13px; }
    .diag-neutre { margin: 8px 0 0; font-size: 13px; color: #5b6770; }
    .diag-resume { margin: 10px 0 8px; font-size: 14px; }
    .diag-groupe { border-top: 1px solid #eceff2; padding-top: 8px; margin-top: 8px; }
    .diag-cause { font-weight: 600; font-size: 13px; display: flex; align-items: center; gap: 8px; }
    .diag-priorite {
      background: #2c3e50; color: #fff; border-radius: 10px;
      padding: 0 7px; font-size: 11px; line-height: 18px;
    }
    .diag-compte { font-weight: normal; font-size: 11px; color: #5b6770; }
    .diag-geste { margin: 4px 0; font-size: 13px; }
    .diag-hints { background: #f4f7fa; border-left: 3px solid #90a4ae; padding: 6px 8px; margin: 6px 0; }
    .diag-hints-titre { font-size: 11px; color: #5b6770; text-transform: uppercase; letter-spacing: .03em; }
    .diag-hints ul { margin: 4px 0 0; padding-left: 18px; font-size: 12px; }
    .diag-erreurs-liees { margin: 4px 0 0; padding-left: 18px; font-size: 12px; color: #444; }
    .diag-erreurs-liees code { color: #b02020; margin-right: 4px; }
    .diag-avertissements { margin: 8px 0 0; padding-left: 18px; font-size: 12px; color: #8a6d00; }
    .diag-rejets { margin-top: 8px; font-size: 12px; color: #5b6770; }
    .diag-rejets summary { cursor: pointer; }
  `]
})
export class ImportErrorsPanelComponent {

  /** Groupe courant. -1 : aucun groupe choisi, le bouton reste inactif. */
  @Input() groupId = -1;

  /** Quelle surface d'ingestion a produit ce lot. */
  @Input() surface: ImportErrorSurface = 'BATIMENTS_XLSX';

  /**
   * Le lot tel que l'import vient de le rendre : chaînes libres, objets
   * `error_details`, peu importe — c'est le backend qui normalise. Les
   * groupes désignent les erreurs par leur **indice** dans ce tableau.
   */
  @Input() erreurs: unknown[] = [];

  enCours = false;
  erreurAppel = '';
  analyse: ImportErrorsAnalysis['analyse'] | null = null;
  cout = '';

  constructor(private batService: BatService) {}

  expliquer() {
    if (this.enCours || this.groupId < 0 || !this.erreurs?.length) return;
    this.enCours = true;
    this.erreurAppel = '';
    this.analyse = null;
    this.cout = '';

    this.batService.explainImportErrors(this.groupId, this.surface, this.erreurs).subscribe({
      next: (reponse) => {
        this.enCours = false;
        this.analyse = reponse.analyse;
        this.cout = resumerConsommation(reponse.usage);
      },
      error: (err) => {
        this.enCours = false;
        this.erreurAppel = messageErreurIa(err, "L'analyse n'a pas pu être lancée.");
      }
    });
  }

  /** Indices qu'aucun groupe ne couvre. Un décompte, pas un échec. */
  get nonCouvertes(): number[] {
    return this.analyse?.decomptes?.erreurs_non_couvertes ?? [];
  }

  /** Le message normalisé d'une erreur, par son indice dans le lot soumis. */
  message(index: number): string {
    return this.analyse?.erreurs?.[index]?.message ?? '';
  }

  /** Feuille/cellule ou préfixe de ligne, quand la surface en fournit un. */
  localisation(index: number): string | null {
    return this.analyse?.erreurs?.[index]?.localisation ?? null;
  }
}
