import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';

/**
 * Le rapport de vérification d'un import de méthode de calcul.
 *
 * À ne pas confondre avec `app-import-errors-panel`, qui demande à un modèle
 * d'**expliquer** un lot d'erreurs. Celui-ci ne demande rien à personne : il
 * rend le rapport déterministe produit par le vérificateur d'import
 * (`backend/pyabcd/api/v1/Excel/import_checks.py`), qui arrive dans la réponse
 * de `POST /v1/calculationadd`, que l'import ait réussi ou non.
 *
 * Quatre règles d'affichage, qui viennent du cahier des charges et non du goût.
 *
 * 1. **Groupé par cause, pas par cellule.** Vingt lignes « la fonction ARRONDI
 *    n'est pas évaluable » sont **un** problème ; les lire une par une fait
 *    manquer les dix-neuf autres causes. Les occurrences sont repliées.
 * 2. **La conséquence d'abord, le geste ensuite.** Un administrateur a besoin
 *    de savoir ce que l'utilisateur verra avant de savoir quoi changer.
 * 3. **Un refus dit ce qui ne s'est PAS écrit.** « La méthode en place est
 *    intacte » est la première chose à lire quand on vient de voir vingt
 *    lignes rouges — avant même de savoir ce qui est faux.
 * 4. **Export CSV**, parce que la correction se fait dans le classeur, hors de
 *    cet écran. Le fichier est fabriqué ici, à partir du rapport déjà reçu :
 *    pas d'aller-retour serveur pour des données qu'on a sous la main.
 */

/** Un constat du vérificateur. Miroir de `import_checks._constat`. */
export interface RapportConstat {
    code: string;
    verdict: 'refus' | 'avertissement';
    titre: string;
    consequence: string | null;
    geste: string | null;
    cellule: string | null;
    feuille: string | null;
    detail: string | null;
}

/** Les constats de même cause, réunis. Miroir de `import_checks.grouper`. */
export interface RapportGroupe {
    code: string;
    verdict: 'refus' | 'avertissement';
    titre: string;
    consequence: string | null;
    geste: string | null;
    n_occurrences: number;
    occurrences: { cellule: string | null; feuille: string | null; detail: string | null }[];
}

export interface RapportImport {
    refus: RapportConstat[];
    avertissements: RapportConstat[];
    groupes: RapportGroupe[];
    fonctions_repli_python: string[];
    rien_na_ete_ecrit: boolean;
    message: string;
}

@Component({
    standalone: true,
    selector: 'app-import-report-panel',
    imports: [CommonModule],
    template: `
    <section class="ui-section" *ngIf="rapport as r">
      <div class="ui-section__header">
        <h2 class="ui-section__title">Vérification du classeur</h2>
      </div>

      <!-- Règle 3 : ce qui ne s'est pas écrit, en premier. -->
      <div class="ui-notice"
           [ngClass]="r.rien_na_ete_ecrit ? 'ui-notice--danger' : (r.avertissements.length ? 'ui-notice--warn' : 'ui-notice--success')"
           [attr.role]="r.rien_na_ete_ecrit ? 'alert' : null">
        <!-- Icônes choisies parmi celles déjà en usage dans le dépôt : un nom
             PrimeIcons inexistant ne rend aucun glyphe, en silence. Le sens
             est de toute façon porté par le mot et par la teinte du bandeau. -->
        <i class="pi"
           [ngClass]="(r.rien_na_ete_ecrit || r.avertissements.length) ? 'pi-exclamation-triangle' : 'pi-check'"
           aria-hidden="true"></i>
        <span>{{ r.message }}</span>
      </div>

      <div class="irp-compte">
        <span class="ui-badge ui-badge--danger" *ngIf="r.refus.length">
          {{ r.refus.length }} refus
        </span>
        <span class="ui-badge ui-badge--warn" *ngIf="r.avertissements.length">
          {{ r.avertissements.length }} avertissement(s)
        </span>
        <span class="ui-badge" *ngIf="!r.refus.length && !r.avertissements.length">
          Aucune réserve
        </span>
        <span class="ui-badge ui-badge--warn" *ngIf="r.fonctions_repli_python.length">
          Repli Python : {{ r.fonctions_repli_python.join(', ') }}
        </span>
      </div>

      <!-- Une fonction absente du compilateur SQL déclasse le kind entier :
           ce n'est pas un détail de performance, c'est un changement de
           granularité des erreurs de calcul. -->
      <p class="irp-note" *ngIf="r.fonctions_repli_python.length">
        Ces fonctions sont absentes du compilateur SQL. Leur seule présence fait
        basculer cette méthode entière — tous bâtiments, toutes colonnes — sur
        le moteur Python, dont la granularité d'erreur s'arrête au bâtiment.
      </p>

      <div class="ui-actions ui-actions--start" *ngIf="r.groupes.length">
        <button type="button" class="ui-btn ui-btn--secondary ui-btn--sm"
                (click)="telechargerCsv()">
          <i class="pi pi-download" aria-hidden="true"></i>
          Exporter en CSV
        </button>
        <span class="irp-note">
          La correction se fait dans le classeur : emportez la liste.
        </span>
      </div>

      <!-- Règle 1 : un bloc par cause, les occurrences repliées. -->
      <div class="irp-groupe" *ngFor="let g of r.groupes; trackBy: parCode">
        <h3 class="irp-cause">
          <span class="ui-badge"
                [ngClass]="g.verdict === 'refus' ? 'ui-badge--danger' : 'ui-badge--warn'">
            {{ g.verdict === 'refus' ? 'Refus' : 'Avertissement' }}
          </span>
          <span class="irp-titre">{{ g.titre }}</span>
          <span class="irp-occurrences" *ngIf="g.n_occurrences > 1">
            {{ g.n_occurrences }} occurrences
          </span>
        </h3>

        <!-- Règle 2 : la conséquence avant le geste. -->
        <p class="irp-consequence" *ngIf="g.consequence">{{ g.consequence }}</p>
        <p class="irp-geste" *ngIf="g.geste">
          <span class="irp-geste__mot">À faire :</span> {{ g.geste }}
        </p>

        <details class="irp-liste" *ngIf="g.occurrences.length">
          <summary>
            {{ g.n_occurrences === 1 ? 'La cellule concernée' : 'Les ' + g.n_occurrences + ' cellules concernées' }}
          </summary>
          <ul>
            <li *ngFor="let o of g.occurrences">
              <code *ngIf="o.cellule">{{ o.cellule }}</code>
              <span *ngIf="!o.cellule && o.feuille">feuille {{ o.feuille }}</span>
              <span class="irp-detail" *ngIf="o.detail">{{ o.detail }}</span>
            </li>
          </ul>
        </details>
      </div>
    </section>
  `,
    styles: [`
    .irp-compte {
      display: flex; flex-wrap: wrap; gap: var(--app-space-2);
      margin-top: var(--app-space-3);
    }
    .irp-note {
      font-size: var(--app-text-xs);
      color: var(--app-neutral-text);
      margin: var(--app-space-2) 0 0;
    }
    .irp-groupe {
      border-top: 1px solid var(--app-surface-outline);
      padding-top: var(--app-space-3);
      margin-top: var(--app-space-3);
    }
    .irp-cause {
      display: flex; flex-wrap: wrap; align-items: baseline;
      gap: var(--app-space-2);
      font-size: var(--app-text-base);
      font-weight: var(--app-weight-semibold);
      margin: 0;
    }
    .irp-titre { flex: 1 1 20rem; }
    .irp-occurrences {
      font-size: var(--app-text-xs);
      font-weight: var(--app-weight-normal);
      color: var(--app-neutral-text);
    }
    .irp-consequence {
      margin: var(--app-space-2) 0 0;
      font-size: var(--app-text-sm);
    }
    .irp-geste {
      margin: var(--app-space-2) 0 0;
      font-size: var(--app-text-sm);
      padding-left: var(--app-space-3);
      border-left: 3px solid var(--app-info-border);
    }
    .irp-geste__mot {
      font-weight: var(--app-weight-semibold);
      color: var(--app-info-text);
    }
    .irp-liste { margin-top: var(--app-space-2); font-size: var(--app-text-xs); }
    .irp-liste summary { cursor: pointer; color: var(--app-neutral-text); }
    .irp-liste ul { margin: var(--app-space-2) 0 0; padding-left: var(--app-space-5); }
    .irp-liste code {
      font-family: var(--app-font-family-mono);
      margin-right: var(--app-space-2);
    }
    .irp-detail { color: var(--app-neutral-text); }
  `]
})
export class ImportReportPanelComponent {

    /** Le rapport tel que `POST /v1/calculationadd` le rend. */
    @Input() rapport: RapportImport | null = null;

    /** Nom de la méthode, pour nommer le fichier exporté. */
    @Input() nomMethode = 'methode';

    parCode(_index: number, g: RapportGroupe): string {
        return g.code + '|' + g.titre;
    }

    /**
     * Le rapport en CSV, fabriqué ici.
     *
     * Point-virgule en séparateur et BOM UTF-8 en tête : sans le BOM, Excel
     * français ouvre le fichier en Latin-1 et les accents deviennent illisibles
     * — ce qui rend le geste de correction incompréhensible, c'est-à-dire
     * exactement ce que l'export existe pour transmettre.
     */
    telechargerCsv(): void {
        if (!this.rapport) { return; }
        const lignes: string[] = [
            ['verdict', 'code', 'feuille', 'cellule', 'titre', 'consequence',
             'geste', 'detail'].join(';')
        ];
        const tous = [...this.rapport.refus, ...this.rapport.avertissements];
        for (const c of tous) {
            lignes.push([
                c.verdict, c.code, c.feuille ?? '', c.cellule ?? '', c.titre,
                c.consequence ?? '', c.geste ?? '', c.detail ?? ''
            ].map(champ => '"' + String(champ).replace(/"/g, '""') + '"').join(';'));
        }
        const contenu = '﻿' + lignes.join('\r\n');
        const blob = new Blob([contenu], { type: 'text/csv;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const lien = document.createElement('a');
        lien.href = url;
        lien.download = `verification-${this.nomMethode.replace(/[^\w-]+/g, '_')}.csv`;
        lien.click();
        URL.revokeObjectURL(url);
    }
}
