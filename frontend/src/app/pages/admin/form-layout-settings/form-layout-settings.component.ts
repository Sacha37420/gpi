import { Component, Input, OnChanges, SimpleChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { forkJoin, of } from 'rxjs';
import { catchError } from 'rxjs/operators';

import { GroupService } from '../../../services/group_service';
import { BatService } from '../../../services/bat_service';
import { isIdentifierField } from '../../../shared/utils/identifiants';
import {
  OrganisationFormulaire, SECTION_RESTE, SectionFormulaire, lireOrganisation,
} from '../../../shared/form-layout/organisation-formulaire';

/** Un champ du groupe, et la méthode qui le déclare en premier. */
interface ChampDuGroupe {
  name: string;
  methode: string;
}

/**
 * Paramétrage de l'organisation des formulaires de saisie d'un groupe
 * (`usergroup.formtemplate`) : sections, sous-sections, et champs rangés dans
 * chacune.
 *
 * **Sans réglage, rien ne change** : le formulaire garde son organisation
 * automatique (une section par méthode, les champs « COTATION … » sous un
 * bouton). Un réglage enregistré la **remplace** ; « Revenir à
 * l'automatique » l'efface.
 *
 * Deux choix, et leur raison :
 *
 * - **« Partir de l'organisation automatique »** recopie dans l'éditeur ce que
 *   le formulaire montre aujourd'hui (une section par méthode, une
 *   sous-section par cotation). Réorganiser est plus sûr que tout ranger à
 *   partir de rien : aucun champ n'est oublié.
 * - **Un champ non rangé n'est pas perdu** : le formulaire l'affiche dans
 *   « Autres champs ». La colonne de gauche liste ces champs, pour qu'on voie
 *   ce qui reste à ranger.
 *
 * Les identifiants (site, bâtiment, section) ne se rangent pas : le formulaire
 * les montre toujours en tête, et ne les laisse jamais saisir.
 */
@Component({
  standalone: true,
  selector: 'app-form-layout-settings',
  imports: [CommonModule, FormsModule],
  template: `
    <section class="fls">
      <header class="fls-entete">
        <div>
          <h3>Organisation des formulaires de saisie</h3>
          <div class="fls-etat">
            <span *ngIf="!personnalisee" class="fls-badge">Organisation automatique (une section par méthode)</span>
            <span *ngIf="personnalisee" class="fls-badge fls-badge--perso">Organisation personnalisée</span>
            <span *ngIf="modifie" class="fls-badge fls-badge--modifie">Modifications non enregistrées</span>
          </div>
        </div>
        <div class="fls-actions">
          <button type="button" class="ui-btn ui-btn--primary ui-btn--sm"
                  (click)="enregistrer()" [disabled]="enregistrement || groupId < 0 || !sections.length">
            {{ enregistrement ? 'Enregistrement…' : 'Enregistrer' }}
          </button>
          <button type="button" class="ui-btn ui-btn--secondary ui-btn--sm"
                  (click)="partirDeLAutomatique()" [disabled]="!champs.length">
            Partir de l'organisation automatique
          </button>
          <button type="button" class="ui-btn ui-btn--secondary ui-btn--sm"
                  (click)="revenirALAutomatique()" [disabled]="groupId < 0 || (!personnalisee && !sections.length)">
            Revenir à l'automatique
          </button>
          <span class="fls-ok" *ngIf="succes">{{ succes }}</span>
          <span class="fls-ko" *ngIf="erreur">{{ erreur }}</span>
        </div>
      </header>

      <p class="fls-aide">
        Créez des sections et des sous-sections, puis rangez-y les champs des méthodes du groupe.
        Une fois enregistrée, cette organisation <strong>remplace</strong> l'organisation automatique
        du formulaire de saisie et de son export hors ligne. Un champ que vous ne rangez nulle part
        reste saisissable : il s'affiche dans une dernière section « {{ sectionReste }} ».
      </p>

      <ul class="fls-details" *ngIf="details.length"><li *ngFor="let d of details">{{ d }}</li></ul>
      <ul class="fls-avertissements" *ngIf="avertissements.length"><li *ngFor="let a of avertissements">{{ a }}</li></ul>

      <div class="fls-colonnes">
        <!-- Champs restant à ranger -->
        <aside class="fls-reste">
          <h4>Champs à ranger ({{ champsNonRanges().length }})</h4>
          <input type="search" class="fls-filtre" placeholder="Filtrer les champs…"
                 [(ngModel)]="filtre" aria-label="Filtrer les champs à ranger">
          <div class="fls-liste" role="group" aria-label="Champs à ranger">
            <ng-container *ngFor="let m of champsNonRangesParMethode()">
              <div class="fls-methode">{{ m.methode }}</div>
              <label *ngFor="let c of m.champs" class="fls-champ-libre">
                <input type="checkbox" [checked]="coches.has(c.name)" (change)="basculerCoche(c.name)">
                <span>{{ c.name }}</span>
              </label>
            </ng-container>
            <p *ngIf="!champsNonRanges().length" class="fls-vide">
              {{ champs.length ? 'Tous les champs sont rangés.' : 'Aucun champ : le groupe n\\'a pas encore de méthode.' }}
            </p>
          </div>
          <div class="fls-affecter">
            <label for="fls-cible">Ranger dans</label>
            <select id="fls-cible" [(ngModel)]="cible">
              <option value="">— choisir une section —</option>
              <ng-container *ngFor="let s of sections; let i = index">
                <option [value]="'' + i">{{ s.titre || '(sans titre)' }}</option>
                <option *ngFor="let ss of s.sous_sections ?? []; let j = index" [value]="i + '.' + j">
                  &nbsp;&nbsp;↳ {{ ss.titre || '(sans titre)' }}
                </option>
              </ng-container>
            </select>
            <div class="fls-affecter-boutons">
              <button type="button" class="ui-btn ui-btn--secondary ui-btn--sm"
                      (click)="cocherTout()" [disabled]="!champsNonRanges().length">Tout cocher</button>
              <button type="button" class="ui-btn ui-btn--primary ui-btn--sm"
                      (click)="ranger()" [disabled]="!coches.size || cible === ''">
                Ranger {{ coches.size || '' }} champ{{ coches.size > 1 ? 's' : '' }}
              </button>
            </div>
          </div>
        </aside>

        <!-- Sections -->
        <div class="fls-sections">
          <div *ngFor="let s of sections; let i = index; let premier = first; let dernier = last" class="fls-section">
            <div class="fls-ligne-titre">
              <span class="fls-num">{{ i + 1 }}</span>
              <input class="fls-titre" [(ngModel)]="s.titre" (ngModelChange)="marquer()"
                     placeholder="Titre de la section" [attr.aria-label]="'Titre de la section ' + (i + 1)">
              <button type="button" class="ui-btn ui-btn--tertiary ui-btn--sm" title="Monter"
                      [disabled]="premier" (click)="deplacer(sections, i, -1)" aria-label="Monter la section">↑</button>
              <button type="button" class="ui-btn ui-btn--tertiary ui-btn--sm" title="Descendre"
                      [disabled]="dernier" (click)="deplacer(sections, i, 1)" aria-label="Descendre la section">↓</button>
              <button type="button" class="ui-btn ui-btn--danger ui-btn--sm" title="Supprimer la section"
                      (click)="supprimerSection(i)" aria-label="Supprimer la section">✕</button>
            </div>

            <ng-container *ngTemplateOutlet="listeChamps; context: {liste: s.champs}"></ng-container>

            <div *ngFor="let ss of s.sous_sections ?? []; let j = index; let pss = first; let dss = last" class="fls-sous-section">
              <div class="fls-ligne-titre">
                <span class="fls-num fls-num--ss">{{ i + 1 }}.{{ j + 1 }}</span>
                <input class="fls-titre" [(ngModel)]="ss.titre" (ngModelChange)="marquer()"
                       placeholder="Titre de la sous-section" [attr.aria-label]="'Titre de la sous-section ' + (i + 1) + '.' + (j + 1)">
                <button type="button" class="ui-btn ui-btn--tertiary ui-btn--sm" title="Monter"
                        [disabled]="pss" (click)="deplacer(s.sous_sections!, j, -1)" aria-label="Monter la sous-section">↑</button>
                <button type="button" class="ui-btn ui-btn--tertiary ui-btn--sm" title="Descendre"
                        [disabled]="dss" (click)="deplacer(s.sous_sections!, j, 1)" aria-label="Descendre la sous-section">↓</button>
                <button type="button" class="ui-btn ui-btn--danger ui-btn--sm" title="Supprimer la sous-section"
                        (click)="supprimerSousSection(s, j)" aria-label="Supprimer la sous-section">✕</button>
              </div>
              <ng-container *ngTemplateOutlet="listeChamps; context: {liste: ss.champs}"></ng-container>
            </div>

            <button type="button" class="ui-btn ui-btn--tertiary ui-btn--sm" (click)="ajouterSousSection(s)">
              + Sous-section
            </button>
          </div>

          <button type="button" class="ui-btn ui-btn--secondary ui-btn--sm fls-ajout" (click)="ajouterSection()">
            + Ajouter une section
          </button>
          <p *ngIf="!sections.length" class="fls-vide">
            Aucune section : le formulaire utilise l'organisation automatique. Ajoutez une section, ou
            partez de l'organisation automatique pour la réorganiser.
          </p>
        </div>
      </div>

      <ng-template #listeChamps let-liste="liste">
        <ul class="fls-champs" *ngIf="liste.length; else aucunChamp">
          <li *ngFor="let nom of liste; let k = index; let pc = first; let dc = last"
              [class.fls-inconnu]="!estConnu(nom)">
            <span class="fls-nom">{{ nom }}</span>
            <span class="fls-origine">{{ estConnu(nom) ? methodeDe(nom) : 'absent des méthodes du groupe' }}</span>
            <button type="button" class="ui-btn ui-btn--tertiary ui-btn--sm" [disabled]="pc"
                    (click)="deplacer(liste, k, -1)" [attr.aria-label]="'Monter ' + nom">↑</button>
            <button type="button" class="ui-btn ui-btn--tertiary ui-btn--sm" [disabled]="dc"
                    (click)="deplacer(liste, k, 1)" [attr.aria-label]="'Descendre ' + nom">↓</button>
            <button type="button" class="ui-btn ui-btn--tertiary ui-btn--sm"
                    (click)="retirer(liste, k)" [attr.aria-label]="'Retirer ' + nom">Retirer</button>
          </li>
        </ul>
        <ng-template #aucunChamp><p class="fls-vide fls-vide--petit">Aucun champ rangé ici.</p></ng-template>
      </ng-template>
    </section>
  `,
  styles: [`
    .fls { margin-top: 8px; }
    .fls-entete { display: flex; justify-content: space-between; align-items: flex-start; gap: 12px; flex-wrap: wrap; }
    .fls-entete h3 { margin: 0 0 4px; font-size: 16px; }
    .fls-etat { display: flex; gap: 6px; flex-wrap: wrap; }
    .fls-badge { font-size: 11px; padding: 2px 8px; border-radius: 10px; background: #eceff2; color: #4a5560; }
    .fls-badge--perso { background: #e6f0ff; color: #24468f; }
    .fls-badge--modifie { background: #fff4d6; color: #8a6d00; }
    .fls-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .fls-ok { color: #1e7b34; font-size: 12px; }
    .fls-ko { color: #b02020; font-size: 12px; }
    .fls-aide { font-size: 12px; color: #5b6770; margin: 8px 0; }
    .fls-details { margin: 8px 0; padding-left: 18px; color: #b02020; font-size: 12px; }
    .fls-avertissements { margin: 8px 0; padding-left: 18px; color: #8a6d00; font-size: 12px; }
    .fls-colonnes { display: grid; grid-template-columns: minmax(220px, 1fr) 2fr; gap: 16px; align-items: start; }
    @media (max-width: 900px) { .fls-colonnes { grid-template-columns: 1fr; } }
    .fls-reste { border: 1px solid #e1e5e9; border-radius: 6px; padding: 10px; position: sticky; top: 8px; }
    .fls-reste h4 { margin: 0 0 8px; font-size: 13px; }
    .fls-filtre { width: 100%; padding: 6px; margin-bottom: 8px; box-sizing: border-box; }
    .fls-liste { max-height: 420px; overflow: auto; font-size: 12px; }
    .fls-methode { font-weight: 600; color: #667eea; margin: 8px 0 4px; }
    .fls-champ-libre { display: flex; gap: 6px; align-items: flex-start; padding: 2px 0; cursor: pointer; }
    .fls-affecter { margin-top: 10px; display: flex; flex-direction: column; gap: 6px; font-size: 12px; }
    .fls-affecter select { padding: 6px; }
    .fls-affecter-boutons { display: flex; gap: 6px; justify-content: space-between; }
    .fls-section { border: 1px solid #d8dde3; border-radius: 6px; padding: 10px; margin-bottom: 12px; background: #fafbfc; }
    .fls-sous-section { border-left: 3px solid #c8d2f5; margin: 8px 0 8px 16px; padding: 4px 0 4px 10px; }
    .fls-ligne-titre { display: flex; gap: 6px; align-items: center; margin-bottom: 6px; }
    .fls-num { font-weight: 700; color: #667eea; min-width: 22px; }
    .fls-num--ss { font-weight: 600; min-width: 30px; }
    .fls-titre { flex: 1; padding: 6px; font-weight: 600; }
    .fls-champs { list-style: none; padding: 0; margin: 0 0 6px; font-size: 12px; }
    .fls-champs li { display: flex; gap: 6px; align-items: center; padding: 3px 4px; border-bottom: 1px solid #eef1f4; }
    .fls-nom { flex: 1; }
    .fls-origine { color: #8a8f94; font-size: 11px; }
    .fls-inconnu .fls-nom { color: #8a6d00; font-style: italic; }
    .fls-vide { color: #8a8f94; font-size: 12px; }
    .fls-vide--petit { margin: 2px 0 6px; font-size: 11px; }
    .fls-ajout { margin-top: 4px; }
  `]
})
export class FormLayoutSettingsComponent implements OnChanges {

  /** Groupe dont on organise les formulaires. -1 : rien à charger. */
  @Input() groupId = -1;

  /** Les champs du groupe, identifiants exclus, dans l'ordre du serveur. */
  champs: ChampDuGroupe[] = [];
  /** Le réglage en cours d'édition. */
  sections: SectionFormulaire[] = [];
  /** Vrai si un réglage est enregistré pour ce groupe. */
  personnalisee = false;
  modifie = false;
  sectionReste = SECTION_RESTE;

  filtre = '';
  coches = new Set<string>();
  cible = '';

  enregistrement = false;
  succes = '';
  erreur = '';
  details: string[] = [];
  avertissements: string[] = [];

  private methodeParNom = new Map<string, string>();

  constructor(private groupService: GroupService, private batService: BatService) {}

  ngOnChanges(changements: SimpleChanges): void {
    if (changements['groupId'] && this.groupId >= 0) {
      this.charger();
    }
  }

  /**
   * Pose dans l'éditeur l'organisation proposée par l'assistant « Formulaires ».
   * **Rien n'est enregistré** : l'utilisateur la juge, puis clique sur
   * « Enregistrer ». Le serveur l'a déjà passée au gardien ; il la repassera à
   * l'enregistrement.
   */
  appliquerProposition(organisation: OrganisationFormulaire): void {
    const lue = lireOrganisation(organisation);
    if (!lue) return;
    this.sections = this.copier(lue).sections;
    this.coches.clear();
    this.cible = '';
    this.reinitialiserMessages();
    this.marquer();
  }

  /**
   * Le réglage tel qu'il est à l'écran, non enregistré compris. C'est ce que
   * l'assistant « Formulaires » lit et modifie.
   */
  organisationAffichee(): OrganisationFormulaire {
    return {
      sections: this.sections.map(s => ({
        titre: (s.titre || '').trim(),
        champs: [...s.champs],
        sous_sections: (s.sous_sections ?? []).map(ss => ({ titre: (ss.titre || '').trim(), champs: [...ss.champs] })),
      })),
    };
  }

  private charger(): void {
    this.reinitialiserMessages();
    this.coches.clear();
    this.cible = '';
    forkJoin({
      // kind -1 : tous les champs des méthodes du groupe, chacun avec la
      // méthode qui le déclare en premier (`group`).
      valeurs: this.batService.getValuesNames(-1, this.groupId).pipe(catchError(() => of(null))),
      reglage: this.groupService.getFormTemplate(this.groupId).pipe(catchError(() => of(null))),
    }).subscribe(({ valeurs, reglage }) => {
      if (!valeurs) this.erreur = "Les champs du groupe n'ont pas pu être chargés";
      if (!reglage) this.erreur = "L'organisation des formulaires n'a pas pu être chargée";
      this.champs = (valeurs?.inputs ?? [])
        .filter(i => i.name && !isIdentifierField(i.name))
        .map(i => ({ name: i.name, methode: i.group || 'Autres' }));
      this.methodeParNom = new Map(this.champs.map(c => [c.name, c.methode]));
      this.sectionReste = reglage?.section_reste || SECTION_RESTE;
      const organisation = lireOrganisation(reglage?.effectif ?? null);
      this.personnalisee = !!organisation;
      this.sections = organisation ? this.copier(organisation).sections : [];
      this.modifie = false;
    });
  }

  // ---- Champs ------------------------------------------------------------

  estConnu(nom: string): boolean {
    return this.methodeParNom.has(nom);
  }

  methodeDe(nom: string): string {
    return this.methodeParNom.get(nom) ?? '';
  }

  private nomsRanges(): Set<string> {
    const ranges = new Set<string>();
    for (const s of this.sections) {
      s.champs.forEach(n => ranges.add(n));
      (s.sous_sections ?? []).forEach(ss => ss.champs.forEach(n => ranges.add(n)));
    }
    return ranges;
  }

  champsNonRanges(): ChampDuGroupe[] {
    const ranges = this.nomsRanges();
    const filtre = this.filtre.trim().toLowerCase();
    return this.champs.filter(c => !ranges.has(c.name)
      && (!filtre || c.name.toLowerCase().includes(filtre) || c.methode.toLowerCase().includes(filtre)));
  }

  champsNonRangesParMethode(): { methode: string; champs: ChampDuGroupe[] }[] {
    const groupes: { methode: string; champs: ChampDuGroupe[] }[] = [];
    for (const c of this.champsNonRanges()) {
      let g = groupes.find(x => x.methode === c.methode);
      if (!g) { g = { methode: c.methode, champs: [] }; groupes.push(g); }
      g.champs.push(c);
    }
    return groupes;
  }

  basculerCoche(nom: string): void {
    if (this.coches.has(nom)) this.coches.delete(nom); else this.coches.add(nom);
  }

  cocherTout(): void {
    this.champsNonRanges().forEach(c => this.coches.add(c.name));
  }

  /** Range les champs cochés à la fin de la section ou sous-section choisie. */
  ranger(): void {
    const liste = this.listeCible(this.cible);
    if (!liste) return;
    const ranges = this.nomsRanges();
    // Dans l'ordre de la liste de gauche, pas dans l'ordre des clics : c'est
    // l'ordre des méthodes, qu'on retrouve ainsi dans le formulaire.
    for (const c of this.champs) {
      if (this.coches.has(c.name) && !ranges.has(c.name)) liste.push(c.name);
    }
    this.coches.clear();
    this.marquer();
  }

  private listeCible(cible: string): string[] | null {
    if (cible === '') return null;
    const [i, j] = cible.split('.').map(Number);
    const section = this.sections[i];
    if (!section) return null;
    if (j === undefined || Number.isNaN(j)) return section.champs;
    return section.sous_sections?.[j]?.champs ?? null;
  }

  retirer(liste: string[], k: number): void {
    liste.splice(k, 1);
    this.marquer();
  }

  // ---- Sections ----------------------------------------------------------

  ajouterSection(): void {
    this.sections.push({ titre: `Section ${this.sections.length + 1}`, champs: [], sous_sections: [] });
    this.cible = String(this.sections.length - 1);
    this.marquer();
  }

  ajouterSousSection(section: SectionFormulaire): void {
    section.sous_sections = section.sous_sections ?? [];
    section.sous_sections.push({ titre: `Sous-section ${section.sous_sections.length + 1}`, champs: [] });
    this.cible = `${this.sections.indexOf(section)}.${section.sous_sections.length - 1}`;
    this.marquer();
  }

  /** Les champs d'une section supprimée retournent dans « Champs à ranger ». */
  supprimerSection(i: number): void {
    const s = this.sections[i];
    const n = s.champs.length + (s.sous_sections ?? []).reduce((t, ss) => t + ss.champs.length, 0);
    if (n && !confirm(`Supprimer la section « ${s.titre} » ? Ses ${n} champ(s) retourneront dans les champs à ranger.`)) return;
    this.sections.splice(i, 1);
    this.cible = '';
    this.marquer();
  }

  supprimerSousSection(section: SectionFormulaire, j: number): void {
    const ss = section.sous_sections![j];
    if (ss.champs.length && !confirm(`Supprimer la sous-section « ${ss.titre} » ? Ses ${ss.champs.length} champ(s) retourneront dans les champs à ranger.`)) return;
    section.sous_sections!.splice(j, 1);
    this.cible = '';
    this.marquer();
  }

  deplacer<T>(liste: T[], i: number, sens: -1 | 1): void {
    const j = i + sens;
    if (j < 0 || j >= liste.length) return;
    [liste[i], liste[j]] = [liste[j], liste[i]];
    this.cible = '';
    this.marquer();
  }

  /**
   * Recopie l'organisation automatique du formulaire : une section par
   * méthode, et dans chacune une sous-section par cotation — les champs
   * « COTATION X », « Commentaires COTATION X », « Alerte COTATION X » que le
   * formulaire range aujourd'hui sous un bouton.
   */
  partirDeLAutomatique(): void {
    if (this.sections.length && !confirm("Remplacer l'organisation affichée par l'organisation automatique ?")) return;
    const sections: SectionFormulaire[] = [];
    for (const c of this.champs) {
      let s = sections.find(x => x.titre === c.methode);
      if (!s) { s = { titre: c.methode, champs: [], sous_sections: [] }; sections.push(s); }
      const cotation = /^(?:Commentaires |Alerte )?COTATION (.+)$/i.exec(c.name)?.[1];
      if (cotation) {
        const titre = `Cotation ${cotation}`;
        let ss = s.sous_sections!.find(x => x.titre === titre);
        if (!ss) { ss = { titre, champs: [] }; s.sous_sections!.push(ss); }
        ss.champs.push(c.name);
      } else {
        s.champs.push(c.name);
      }
    }
    this.sections = sections;
    this.cible = '';
    this.marquer();
  }

  // ---- Enregistrement ----------------------------------------------------

  enregistrer(): void {
    if (this.groupId < 0 || this.enregistrement) return;
    const organisation = this.organisationAffichee();
    if (organisation.sections.some(s => !s.titre || (s.sous_sections ?? []).some(ss => !ss.titre))) {
      this.erreur = 'Chaque section et chaque sous-section doit avoir un titre.';
      return;
    }
    this.enregistrement = true;
    this.reinitialiserMessages();
    this.groupService.setFormTemplate(this.groupId, organisation).subscribe({
      next: (reponse) => {
        this.enregistrement = false;
        this.personnalisee = true;
        this.modifie = false;
        this.succes = 'Enregistré';
        this.avertissements = reponse?.avertissements ?? [];
        setTimeout(() => { this.succes = ''; }, 3000);
      },
      error: (err: any) => {
        this.enregistrement = false;
        this.erreur = err?.error?.error ?? "L'organisation n'a pas pu être enregistrée";
        this.details = err?.error?.details ?? [];
      }
    });
  }

  /** Efface le réglage : le formulaire retrouve son organisation automatique. */
  revenirALAutomatique(): void {
    if (!confirm("Effacer l'organisation personnalisée ? Le formulaire de ce groupe retrouvera son organisation automatique (une section par méthode).")) return;
    this.reinitialiserMessages();
    this.groupService.setFormTemplate(this.groupId, null).subscribe({
      next: () => {
        this.sections = [];
        this.personnalisee = false;
        this.modifie = false;
        this.succes = 'Organisation automatique rétablie';
        setTimeout(() => { this.succes = ''; }, 3000);
      },
      error: (err: any) => {
        this.erreur = err?.error?.error ?? "Le réglage n'a pas pu être effacé";
      }
    });
  }

  marquer(): void {
    this.modifie = true;
    this.succes = '';
  }

  private copier(o: OrganisationFormulaire): OrganisationFormulaire {
    return {
      sections: o.sections.map(s => ({
        titre: s.titre,
        champs: [...(s.champs ?? [])],
        sous_sections: (s.sous_sections ?? []).map(ss => ({ titre: ss.titre, champs: [...(ss.champs ?? [])] })),
      })),
    };
  }

  private reinitialiserMessages(): void {
    this.erreur = '';
    this.details = [];
    this.avertissements = [];
  }
}
