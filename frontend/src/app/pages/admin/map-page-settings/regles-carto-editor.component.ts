import { Component, EventEmitter, Input, OnChanges, Output, SimpleChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { SelectModule } from 'primeng/select';

import { KindService } from '../../../services/kind_service';
import { MapService, ProfilAttribut, ProfilCarte } from '../../../services/map_service';
import { RegleCarto, RetraitRegleDefaut } from '../../../shared/map-page/map-page-template.model';
import {
  DonneeEntree, appliquerRegle, bornesProposees, cleDeRegle, cleDeValeur, entreesDeLaListe,
  etatDeRegleDefaut, manquesDeRegle, natureDeCible, nomProvisoire, nombreDe,
  normaliserRegle, nouvelIdentifiantRegle, regleProposee, reglesEffectives, representationProposee,
  retraitDe, NatureCible,
} from '../../../shared/map-page/regles-carto';
import { EchelleEditorComponent } from './echelle-editor.component';
import { STYLES_MPS } from './map-page-settings.styles';
import { correspondanceExacte, simplifierNom, valeursDuType } from '../../../shared/correspondance-valeurs';

/** Une ligne du tableau de correspondance : une valeur lue sur la carte. */
interface LigneCorrespondance {
  lue: string;
  /** Features qui la portent ; 0 pour une correspondance que la carte ne porte plus. */
  n: number;
  /** Ce qu'elle écrit, ou `null` si elle est ignorée. */
  valeur: string | null;
  motif: string;
  couleur: string;
  colorvalue: string;
  /** Ce qu'elle écrirait sans correspondance déclarée, pour le filigrane. */
  automatique: string;
}

/**
 * Tout ce que le gabarit lit d'une règle, calculé une fois par modification.
 *
 * Pourquoi un cache et non des méthodes appelées par le gabarit : un tableau
 * neuf à chaque cycle, lié à un `*ngFor`, fait échouer la vérification de
 * stabilité d'Angular en développement (`ExpressionChangedAfterItHasBeenChecked`)
 * — le piège est décrit dans map-page-settings.component.ts.
 */
interface VueRegle {
  manques: string[];
  lignes: LigneCorrespondance[];
  possibilites: string[];
  attributs: { nom: string; description: string }[];
  /** Ce qu'une échelle en liste devrait ranger : les possibilités, ou les valeurs écrites. */
  candidatsEchelle: string[];
  profilAbsent: boolean;
  distinctesIncompletes: boolean;
  resume: string;
}

const AUTO = '__auto__';
const IGNORER = '__ignorer__';

/**
 * Éditeur des règles cartographiques d'un groupe — c'est-à-dire des **cartes de
 * sa page carte** : chaque règle y est une carte, sous son nom ; elle dit
 * comment un fond se colore, et ce qu'il écrit, s'il écrit quelque chose.
 *
 * Pour chaque règle, dans l'ordre du besoin :
 *
 * 0. **le nom de la carte** dans la liste — absent, un nom provisoire ;
 * 1. **le fond, l'attribut, la donnée** (facultative) — l'attribut est choisi dans le profil
 *    de la carte (calculé à l'import), la donnée parmi TOUTES les données
 *    d'entrée du parc, par un select qu'on filtre en tapant une partie du nom ;
 * 2. **la correspondance des valeurs** avec le type de la donnée, sur la
 *    logique de l'import de bâtiments : proposée, puis corrigeable ligne à
 *    ligne ;
 * 3. **la représentation** : en liste, une échelle qu'on réordonne en glissant
 *    une valeur sur une autre (leurs colorvalues s'échangent) ou dans la zone
 *    « hors échelle » (-1) ; en nombre, des bornes et une inversion.
 *
 * Le composant **modifie en place** le tableau de règles qu'on lui donne :
 * c'est celui du template du groupe, que le paramétrage enregistre.
 */
@Component({
  standalone: true,
  selector: 'app-regles-carto-editor',
  imports: [CommonModule, FormsModule, SelectModule, EchelleEditorComponent],
  template: `
    <div class="rce">
      <p class="mps-aide">
        Chaque règle est une <strong>carte de la page carte</strong>, sous son nom :
        un fond importé ou une couche WFS n'y apparaît qu'à travers ses règles, et un
        même fond peut en donner plusieurs. Une règle lit un attribut du fond et le
        colore ; elle peut aussi écrire dans une donnée d'entrée, que « Appliquer »
        remplit sous chaque bâtiment.
      </p>
      <p class="mps-aide" *ngIf="!regles.length">
        Aucune règle propre à ce groupe : sa page carte ne montre que les règles par
        défaut ci-dessous.
      </p>
      <p class="mps-aide" *ngIf="erreurDonnees">{{ erreurDonnees }}</p>

      <div class="rce-regle" *ngFor="let regle of regles; let i = index; trackBy: parIdentifiant">
        <div class="rce-entete">
          <button type="button" class="rce-titre" (click)="basculer(regle)"
                  [attr.aria-expanded]="ouverte === regle.id">
            <span>{{ ouverte === regle.id ? '▾' : '▸' }}</span>
            <strong>{{ nomDe(regle) }}</strong>
            <em class="rce-provisoire" *ngIf="!regle.nom">(nom provisoire)</em>
            <span class="rce-detail">
              {{ regle.source || '(fond ?)' }} › {{ regle.attribut || '(attribut ?)' }}
              → {{ regle.cible || 'aucune donnée écrite' }}
            </span>
          </button>
          <span class="rce-etat rce-ok" *ngIf="!vue(regle).manques.length">prête</span>
          <span class="rce-etat rce-ko" *ngIf="vue(regle).manques.length">
            {{ vue(regle).manques.length }} point(s) à régler
          </span>
          <span class="rce-etat rce-defaut" *ngIf="remplaceUnDefaut(regle)"
                title="Une règle par défaut existe pour ce fond et cette clé : celle-ci la remplace pour ce groupe seulement">
            remplace la règle par défaut
          </span>
          <button type="button" (click)="ajouterAuxDefauts(regle)" [disabled]="!!vue(regle).manques.length"
                  title="La copier dans les règles par défaut, communes à tous les groupes">
            Ajouter aux règles par défaut
          </button>
          <button type="button" (click)="retirer(i)">Retirer</button>
        </div>

        <div class="rce-corps" *ngIf="ouverte === regle.id">
          <!-- 0. Le nom de la carte dans la liste -->
          <label class="rce-nom">
            Nom de la carte dans la liste
            <input type="text" maxlength="120" [ngModel]="regle.nom || ''"
                   (ngModelChange)="majNom(regle, $event)" [placeholder]="nomDe(regle)">
          </label>

          <!-- 1. Le fond, l'attribut, la donnée -->
          <div class="rce-grille">
            <label>
              Fond
              <select [ngModel]="regle.source" (ngModelChange)="changerSource(regle, $event)">
                <option value="">— choisir —</option>
                <option *ngFor="let fond of fonds" [value]="fond">{{ fond }}</option>
                <option *ngIf="regle.source && !fonds.includes(regle.source)" [value]="regle.source">
                  {{ regle.source }} (introuvable)
                </option>
              </select>
            </label>

            <label>
              Attribut de la carte
              <select *ngIf="!vue(regle).profilAbsent" [ngModel]="regle.attribut"
                      (ngModelChange)="changerAttribut(regle, $event)" [disabled]="!regle.source">
                <option value="">— choisir —</option>
                <option *ngFor="let a of vue(regle).attributs" [value]="a.nom">
                  {{ a.nom }} — {{ a.description }}
                </option>
              </select>
              <input *ngIf="vue(regle).profilAbsent" type="text" [ngModel]="regle.attribut"
                     (ngModelChange)="changerAttribut(regle, $event)" [disabled]="!regle.source"
                     placeholder="nom de la propriété">
            </label>

            <label>
              Donnée d'entrée écrite (facultative)
              <p-select [options]="donnees" optionLabel="name" optionValue="name"
                        [filter]="true" filterBy="name" [showClear]="true" appendTo="body"
                        [ngModel]="regle.cible || null" (ngModelChange)="changerCible(regle, $event)"
                        placeholder="Aucune : la carte ne fait qu'afficher" [loading]="chargementDonnees"
                        emptyFilterMessage="Aucune donnée ne contient ce texte"
                        [style]="{ width: '100%' }"></p-select>
            </label>
            <span class="mps-aide" *ngIf="regle.cible">Type : {{ libelleType(regle.type_cible) }}</span>
            <span class="mps-aide" *ngIf="!regle.cible">
              Sans donnée, la carte affiche et colore le fond ; « Appliquer » n'écrit rien.
            </span>
          </div>

          <ul class="mps-avertissements" *ngIf="vue(regle).manques.length">
            <li *ngFor="let m of vue(regle).manques">{{ m }}</li>
          </ul>
          <p class="mps-aide" *ngIf="regle.source && vue(regle).profilAbsent">
            Ce fond n'a pas de profil d'attributs (import jamais finalisé, ou fond
            introuvable) : l'attribut se saisit à la main, et aucune valeur ne
            peut être analysée. Réimporter un lot du fond calcule son profil.
          </p>

          <!-- 2. La correspondance des valeurs -->
          <ng-container *ngIf="regle.cible && regle.attribut">
            <h5>Correspondance des valeurs</h5>
            <p class="mps-aide">{{ vue(regle).resume }}</p>
            <button type="button" (click)="reproposer(regle)">Recalculer les correspondances proposées</button>
            <table class="mps-table" *ngIf="vue(regle).lignes.length">
              <thead>
                <tr><th>Valeur lue</th><th>Features</th><th>Valeur écrite</th><th>Couleur</th></tr>
              </thead>
              <tbody>
                <tr *ngFor="let l of vue(regle).lignes; trackBy: parValeurLue"
                    [class.rce-ignoree]="l.valeur === null">
                  <td>{{ l.lue }}</td>
                  <td>{{ l.n ? l.n : 'absente de la carte' }}</td>
                  <td>
                    <select *ngIf="nature(regle) === 'liste'"
                            [ngModel]="choixListe(regle, l.lue)"
                            (ngModelChange)="majChoixListe(regle, l.lue, $event)">
                      <option [value]="AUTO">(automatique : {{ l.automatique }})</option>
                      <option *ngFor="let p of vue(regle).possibilites" [value]="p">{{ p }}</option>
                      <option [value]="IGNORER">(ignorer)</option>
                    </select>
                    <span *ngIf="nature(regle) !== 'liste'" class="rce-saisie">
                      <input type="text" [ngModel]="ecriteDeclaree(regle, l.lue)"
                             (ngModelChange)="majEcrite(regle, l.lue, $event)"
                             [placeholder]="l.automatique" [disabled]="estIgnoree(regle, l.lue)">
                      <label class="rce-case">
                        <input type="checkbox" [checked]="estIgnoree(regle, l.lue)"
                               (change)="basculerIgnoree(regle, l.lue, $event)">
                        ignorer
                      </label>
                    </span>
                    <em class="rce-motif" *ngIf="l.valeur === null">{{ l.motif }}</em>
                  </td>
                  <td>
                    <span class="mps-pastille" [style.background]="l.couleur"></span>
                    {{ l.colorvalue }}
                  </td>
                </tr>
              </tbody>
            </table>
            <p class="mps-aide" *ngIf="vue(regle).distinctesIncompletes">
              La carte porte plus de valeurs distinctes que le profil n'en retient
              (200) : les valeurs absentes de ce tableau s'écrivent
              {{ nature(regle) === 'liste' ? 'seulement si elles portent le nom exact d\\'une possibilité' : 'selon le type de la donnée' }}.
            </p>
          </ng-container>

          <!-- 3. La représentation -->
          <ng-container *ngIf="regle.attribut">
            <h5>Représentation</h5>
            <!-- Une donnée écrite impose son mode ; sans elle, on choisit. -->
            <label class="mps-ligne" *ngIf="!regle.cible">
              Échelle
              <select [ngModel]="regle.representation.mode" (ngModelChange)="changerMode(regle, $event)">
                <option value="liste">par valeur (liste rangée)</option>
                <option value="numerique">numérique (du min au max)</option>
              </select>
            </label>
            <app-echelle-editor [representation]="regle.representation"
                                [candidats]="vue(regle).candidatsEchelle"
                                libelleBornes="Reprendre les bornes de la carte"
                                (bornesDemandees)="reprendreBornes(regle)"
                                (modifiee)="rafraichir(regle)"></app-echelle-editor>
          </ng-container>
        </div>
      </div>

      <button type="button" (click)="ajouter()" [disabled]="!fonds.length">Ajouter une règle</button>
      <span class="mps-aide" *ngIf="!fonds.length">
        — aucune source : importez un fichier ou ajoutez une couche WFS ci-dessous.
      </span>

      <!-- Les règles par défaut, communes à tous les groupes -->
      <h5 class="rce-sous-titre">Règles par défaut — communes à tous les groupes</h5>
      <p class="mps-aide">
        Ce sont des cartes de la liste de chaque groupe, sauf s'il a sa propre
        règle de même clé — même fond et même donnée écrite, ou même nom pour une
        carte qui n'écrit rien : elle les remplace alors pour lui seul — ou s'il
        les a retirées. Retirer une règle par défaut pour ce groupe ne touche pas
        les autres groupes, et s'enregistre avec le paramétrage. Une règle ne
        devient règle par défaut que par « Ajouter aux règles par défaut ».
      </p>
      <ul class="mps-avertissements" *ngIf="messagesDefauts.length">
        <li *ngFor="let m of messagesDefauts">{{ m }}</li>
      </ul>
      <p class="mps-aide" *ngIf="!defauts.length">
        {{ chargementDefauts ? 'Chargement…' : 'Aucune règle par défaut.' }}
      </p>
      <table class="mps-table" *ngIf="defauts.length">
        <thead><tr><th>Carte</th><th>Pour ce groupe</th><th></th></tr></thead>
        <tbody>
          <tr *ngFor="let d of defauts; trackBy: parIdentifiant" [class.rce-ignoree]="etatDefaut(d) !== 'appliquee'">
            <td>
              <strong>{{ nomDe(d) }}</strong>
              <span class="rce-detail">{{ d.source }} › {{ d.attribut }} → {{ d.cible || 'aucune donnée écrite' }}</span>
            </td>
            <td>{{ libelleEtatDefaut(d) }}</td>
            <td class="rce-actions">
              <button type="button" *ngIf="etatDefaut(d) === 'appliquee'" (click)="retirerPourCeGroupe(d)">
                Retirer pour ce groupe
              </button>
              <button type="button" *ngIf="etatDefaut(d) === 'retiree'" (click)="retablirPourCeGroupe(d)">
                Rétablir pour ce groupe
              </button>
              <button type="button" *ngIf="etatDefaut(d) !== 'remplacee'" (click)="personnaliser(d)"
                      title="En faire une règle de ce groupe, modifiable, qui remplacera la règle par défaut pour lui">
                Personnaliser pour ce groupe
              </button>
              <button type="button" (click)="supprimerDesDefauts(d)" title="Pour tous les groupes">
                Supprimer des règles par défaut
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  `,
  styles: [STYLES_MPS, `
    .rce-regle { border: 1px solid #e3e7eb; border-radius: 6px; margin: 8px 0; }
    .rce-entete { display: flex; align-items: center; gap: 8px; padding: 6px 8px; background: #f7f9fa; }
    .rce-titre { flex: 1; text-align: left; background: none; border: none; cursor: pointer;
                 font-size: 13px; padding: 2px; display: flex; gap: 6px; align-items: baseline; }
    .rce-etat { font-size: 11px; padding: 1px 6px; border-radius: 8px; }
    .rce-ok { background: #e4f4e8; color: #1e7b34; }
    .rce-ko { background: #fff3d6; color: #8a6d00; }
    .rce-corps { padding: 8px 12px; }
    .rce-corps h5 { margin: 12px 0 4px; font-size: 13px; }
    .rce-grille { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
                  gap: 8px; align-items: end; font-size: 13px; }
    .rce-grille label { display: flex; flex-direction: column; gap: 2px; }
    .rce-ignoree td { color: #8a8f94; }
    .rce-motif { display: block; font-size: 11px; color: #8a6d00; font-style: normal; }
    .rce-saisie { display: flex; gap: 6px; align-items: center; }
    .rce-saisie input[type=text] { flex: 1; }
    .rce-case { display: flex; gap: 2px; align-items: center; white-space: nowrap; font-size: 11px; }
    .rce-defaut { background: #e8eefc; color: #2c4a8a; }
    .rce-sous-titre { margin: 16px 0 4px; font-size: 13px; }
    .rce-actions { display: flex; flex-wrap: wrap; gap: 4px; }
    .rce-detail { display: block; font-size: 11px; color: #5b6770; }
    .rce-titre .rce-detail { display: inline; margin-left: 6px; }
    .rce-provisoire { font-size: 11px; color: #8a6d00; font-style: normal; }
    .rce-nom { display: flex; flex-direction: column; gap: 2px; font-size: 13px; margin-bottom: 8px; }
    .rce-nom input { max-width: 420px; }
  `]
})
export class ReglesCartoEditorComponent implements OnChanges {

  /** Les règles du groupe — le tableau du template, modifié en place. */
  @Input() regles: RegleCarto[] = [];
  /** Les sources enregistrées (fonds importés et couches WFS), telles que `/v1/maplist` les nomme. */
  @Input() fonds: string[] = [];
  /** Le groupe : ses données d'entrée sont celles qu'une règle peut écrire. */
  @Input() groupId = -1;
  /** Les règles par défaut que ce groupe a retirées — le tableau du template, modifié en place. */
  @Input() retirees: RetraitRegleDefaut[] = [];

  /** Les règles par défaut ont changé (ajout, suppression) : les cartes de la liste aussi. */
  @Output() defautsModifies = new EventEmitter<void>();

  /** Les règles par défaut, communes à tous les groupes. */
  defauts: RegleCarto[] = [];

  /** Le nom de chaque règle dans la liste des cartes, recalculé à chaque changement. */
  private noms: Map<RegleCarto, string> | null = null;
  chargementDefauts = false;
  /** Ce que le serveur a dit du dernier geste sur les règles par défaut. */
  messagesDefauts: string[] = [];

  readonly AUTO = AUTO;
  readonly IGNORER = IGNORER;

  donnees: DonneeEntree[] = [];
  chargementDonnees = false;
  erreurDonnees = '';
  ouverte: string | null = null;

  /** Profil par fond : `undefined` pas encore lu, `null` absent. */
  private profils: Record<string, ProfilCarte | null | undefined> = {};
  /** Profils demandés et pas encore reçus, avec ce qui attend leur arrivée. */
  private enAttente = new Map<string, (() => void)[]>();
  private vues = new Map<string, VueRegle>();

  constructor(private kindService: KindService, private mapService: MapService) {}

  ngOnChanges(changements: SimpleChanges): void {
    if (changements['groupId'] && this.groupId >= 0) {
      this.chargerDonnees();
      this.chargerDefauts();
    }
    if (changements['regles']) {
      this.vues.clear();
      for (const regle of this.regles ?? []) {
        this.chargerProfil(regle.source, () => this.chargerAttribut(regle.source, regle.attribut));
      }
    }
    if (changements['regles'] || changements['retirees']) this.noms = null;
  }

  parIdentifiant = (_: number, regle: RegleCarto) => regle.id;
  parValeurLue = (_: number, ligne: LigneCorrespondance) => ligne.lue;

  // ── Le nom des cartes ────────────────────────────────────────────────────

  /**
   * Le nom sous lequel cette règle apparaît dans la liste de la page carte —
   * le sien, ou le nom provisoire que la liste lui donne. Calculé sur toutes
   * les cartes du groupe, défauts compris : c'est la même liste que la page.
   */
  nomDe(regle: RegleCarto): string {
    if (!this.noms) {
      const effectives = reglesEffectives(this.regles, this.defauts, this.retirees);
      this.noms = new Map(entreesDeLaListe(effectives).map(e => [e.regle, e.nom] as const));
      // Une règle par défaut remplacée ou retirée n'est pas dans la liste : son nom propre.
      for (const defaut of this.defauts) {
        if (!this.noms.has(defaut)) this.noms.set(defaut, defaut.nom?.trim() || nomProvisoire(defaut, effectives));
      }
    }
    return this.noms.get(regle) ?? (regle.nom?.trim() || regle.source || '(sans nom)');
  }

  majNom(regle: RegleCarto, texte: string): void {
    const nom = (texte ?? '').trim();
    if (nom) regle.nom = nom;
    else delete regle.nom;
    this.noms = null;
  }

  /**
   * Le mode de l'échelle d'une règle qui n'écrit rien : aucun type ne l'impose,
   * on choisit. Repart de la proposition du mode choisi — les bornes de la carte
   * en numérique, les valeurs rangées en liste.
   */
  changerMode(regle: RegleCarto, mode: 'liste' | 'numerique'): void {
    if (regle.cible || regle.representation.mode === mode) return;
    const profil = this.profilDe(regle);
    regle.representation = mode === 'numerique'
      ? { mode: 'numerique', ...bornesProposees(profil, regle.correspondances ?? []), inverse: false }
      // « str » : une donnée texte se range par ses valeurs, sans possibilités.
      : representationProposee('str', profil, regle.correspondances ?? []);
    this.rafraichir(regle);
  }

  // ── Chargements ──────────────────────────────────────────────────────────

  private chargerDonnees(): void {
    this.chargementDonnees = true;
    this.erreurDonnees = '';
    // -1 : tous les kinds du groupe — la liste COMPLÈTE des données d'entrée,
    // celle de l'import de bâtiments.
    this.kindService.getColumns(-1, this.groupId).subscribe({
      next: (reponse) => {
        this.donnees = (reponse?.inputs ?? [])
          .slice()
          .sort((a, b) => a.name.localeCompare(b.name, 'fr'));
        this.chargementDonnees = false;
        this.toutRafraichir();
      },
      error: () => {
        this.donnees = [];
        this.chargementDonnees = false;
        this.erreurDonnees = 'Les données d\'entrée du groupe n\'ont pas pu être lues.';
      }
    });
  }

  private chargerProfil(source: string, ensuite?: () => void): void {
    if (!source) { ensuite?.(); return; }
    if (this.profils[source] !== undefined) { ensuite?.(); return; }
    const attente = this.enAttente.get(source);
    if (attente) {
      if (ensuite) attente.push(ensuite);
      return;
    }
    // Tant que la réponse n'est pas là, le profil reste `undefined` : « pas de
    // profil » ne se dit qu'une fois le serveur entendu.
    this.enAttente.set(source, ensuite ? [ensuite] : []);
    const conclure = (profil: ProfilCarte | null) => {
      this.profils[source] = profil;
      const suites = this.enAttente.get(source) ?? [];
      this.enAttente.delete(source);
      this.toutRafraichir();
      suites.forEach(suite => suite());
    };
    this.mapService.getMapProfile(source).subscribe({
      next: (reponse) => conclure(reponse?.profil ?? null),
      error: () => conclure(null),
    });
  }

  private profilDe(regle: RegleCarto): ProfilAttribut | null {
    return this.profils[regle.source]?.attributs?.[regle.attribut] ?? null;
  }

  /** Attributs WFS dont les valeurs sont en cours de lecture, avec ce qui attend leur arrivée. */
  private attributsEnLecture = new Map<string, (() => void)[]>();

  /**
   * Les valeurs d'un attribut d'une source WFS, lues à la demande sur toute la
   * couche : le profil d'une source WFS n'en donne que la liste, car les lire
   * toutes coûterait une requête au service par attribut. Sans objet pour un
   * fond importé, dont le profil est complet.
   */
  private chargerAttribut(source: string, attribut: string, ensuite?: () => void): void {
    const stats = this.profils[source]?.attributs?.[attribut];
    if (!source || !attribut || !stats?.a_lire) { ensuite?.(); return; }
    const cle = `${source}\u001f${attribut}`;
    const attente = this.attributsEnLecture.get(cle);
    if (attente) {
      if (ensuite) attente.push(ensuite);
      return;
    }
    this.attributsEnLecture.set(cle, ensuite ? [ensuite] : []);
    this.toutRafraichir();
    const conclure = (lu: ProfilAttribut | null) => {
      const profil = this.profils[source];
      if (profil?.attributs?.[attribut]) {
        // Lecture impossible : l'attribut reste utilisable, sans analyse.
        profil.attributs[attribut] = lu ?? { ...profil.attributs[attribut], a_lire: false };
      }
      const suites = this.attributsEnLecture.get(cle) ?? [];
      this.attributsEnLecture.delete(cle);
      this.toutRafraichir();
      suites.forEach(suite => suite());
    };
    this.mapService.getMapProfile(source, attribut).subscribe({
      next: (reponse) => conclure(reponse?.profil?.attributs?.[attribut] ?? null),
      error: () => conclure(null),
    });
  }

  // ── Vue calculée ─────────────────────────────────────────────────────────

  vue(regle: RegleCarto): VueRegle {
    let vue = this.vues.get(regle.id);
    if (!vue) {
      vue = this.calculerVue(regle);
      this.vues.set(regle.id, vue);
    }
    return vue;
  }

  rafraichir(regle: RegleCarto): void {
    this.noms = null;
    this.vues.set(regle.id, this.calculerVue(regle));
  }

  private toutRafraichir(): void {
    this.noms = null;
    this.vues.clear();
  }

  private calculerVue(regle: RegleCarto): VueRegle {
    const profilCarte = this.profils[regle.source];
    const profil = this.profilDe(regle);
    const possibilites = valeursDuType(regle.type_cible);
    const nature = natureDeCible(regle.type_cible);

    const attributs = Object.entries(profilCarte?.attributs ?? {}).map(([nom, a]) => ({
      nom, description: decrireAttribut(a),
    }));

    const lignes: LigneCorrespondance[] = [];
    const vues = new Set<string>();
    const ajouter = (lue: string, n: number) => {
      if (vues.has(lue)) return;
      vues.add(lue);
      const resultat = appliquerRegle(regle, lue);
      lignes.push({
        lue, n,
        valeur: 'valeur' in resultat ? resultat.valeur : null,
        motif: 'ignore' in resultat ? resultat.ignore : '',
        couleur: resultat.couleur,
        colorvalue: 'colorvalue' in resultat ? arrondi(resultat.colorvalue) : '—',
        automatique: automatique(regle, lue, nature, possibilites),
      });
    };
    // Sans donnée écrite aussi : une règle qui ne fait qu'afficher colore les
    // valeurs lues, et son échelle en liste les range.
    if (regle.attribut) {
      for (const [lue, n] of profil?.distinctes ?? []) ajouter(lue, n);
      // Une correspondance que la carte ne porte plus (lot réimporté) reste
      // visible : la retirer est un geste, pas un effet de bord.
      for (const c of regle.correspondances ?? []) ajouter(c.lue, 0);
    }

    const candidatsEchelle = possibilites.length
      ? possibilites
      : [...new Set(lignes.map(l => l.valeur).filter((v): v is string => v !== null))];

    const ignorees = lignes.filter(l => l.valeur === null && l.n > 0);
    const features = lignes.reduce((total, l) => total + l.n, 0);
    const featuresIgnorees = ignorees.reduce((total, l) => total + l.n, 0);
    const resume = this.attributsEnLecture.has(`${regle.source}\u001f${regle.attribut}`) || profil?.a_lire
      ? 'Lecture des valeurs de cet attribut sur le service WFS…'
      : !profil
      ? 'Aucune valeur analysable pour cet attribut.'
      : `${lignes.filter(l => l.n > 0).length} valeur(s) distincte(s) sur ${features.toLocaleString('fr-FR')} feature(s)`
        + (ignorees.length
          ? ` — ${ignorees.length} ignorée(s), soit ${featuresIgnorees.toLocaleString('fr-FR')} feature(s) `
            + 'dont les bâtiments resteront intacts.'
          : ' — toutes écrivent une valeur.');

    return {
      manques: manquesDeRegle(regle, this.donnees),
      lignes,
      possibilites,
      attributs,
      candidatsEchelle,
      profilAbsent: !!regle.source && this.profils[regle.source] === null,
      distinctesIncompletes: !!profil && !profil.distinctes_completes,
      resume,
    };
  }

  // ── Fond, attribut, donnée ───────────────────────────────────────────────

  ajouter(): void {
    const regle: RegleCarto = {
      id: nouvelIdentifiantRegle(this.regles.map(r => r.id)),
      source: this.fonds[0] ?? '',
      attribut: '',
      cible: '',
      type_cible: '',
      correspondances: [],
      representation: { mode: 'liste', ordre: [], hors_echelle: [] },
    };
    this.regles.push(regle);
    this.noms = null;
    this.ouverte = regle.id;
    this.chargerProfil(regle.source, () => this.preremplir(regle));
  }

  /**
   * Ce qu'une carte « à l'ancienne » appelle : son attribut `value`, et la
   * donnée qui porte son nom. C'était la convention avant les règles ; elle
   * n'est plus appliquée en silence, mais proposée ici, sous les yeux.
   */
  private preremplir(regle: RegleCarto): void {
    if (regle.attribut || regle.cible) return;
    const attributs = this.profils[regle.source]?.attributs ?? {};
    if ('value' in attributs) regle.attribut = 'value';
    const homonyme = this.donnees.find(d => simplifierNom(d.name) === simplifierNom(regle.source));
    if (homonyme && !this.regles.some(r => r !== regle && r.source === regle.source && r.cible === homonyme.name)) {
      regle.cible = homonyme.name;
      regle.type_cible = homonyme.type;
    }
    this.chargerAttribut(regle.source, regle.attribut, () => this.reprendreProposition(regle));
  }

  basculer(regle: RegleCarto): void {
    this.ouverte = this.ouverte === regle.id ? null : regle.id;
  }

  retirer(index: number): void {
    const regle = this.regles[index];
    if (!regle) return;
    if (!confirm(`Retirer la carte « ${this.nomDe(regle)} » (${regle.source || '?'} › ${regle.attribut || '?'}`
        + ` → ${regle.cible || 'aucune donnée écrite'}) ?`)) return;
    this.regles.splice(index, 1);
    this.vues.delete(regle.id);
    this.noms = null;
  }

  changerSource(regle: RegleCarto, source: string): void {
    regle.source = source ?? '';
    this.chargerProfil(regle.source, () => {
      const attributs = this.profils[regle.source]?.attributs;
      // L'attribut est gardé si le nouveau fond le porte aussi : deux lots
      // d'une même donnée publiés sous deux noms ont souvent le même schéma.
      if (attributs && !(regle.attribut in attributs)) regle.attribut = '';
      this.chargerAttribut(regle.source, regle.attribut, () => this.reprendreProposition(regle));
    });
    this.rafraichir(regle);
  }

  changerAttribut(regle: RegleCarto, attribut: string): void {
    regle.attribut = (attribut ?? '').trim();
    // Pour une source WFS, la proposition attend les valeurs de l'attribut.
    this.chargerAttribut(regle.source, regle.attribut, () => this.reprendreProposition(regle));
    this.rafraichir(regle);
  }

  /**
   * Changer de donnée remet la correspondance et la représentation à leur
   * proposition : elles dépendaient du type de l'ancienne. C'est ce que fait
   * l'import de bâtiments quand une colonne change de champ.
   */
  changerCible(regle: RegleCarto, nom: string | null): void {
    const donnee = this.donnees.find(d => d.name === nom);
    regle.cible = donnee?.name ?? '';
    regle.type_cible = donnee?.type ?? '';
    this.reprendreProposition(regle);
  }

  reproposer(regle: RegleCarto): void {
    if ((regle.correspondances ?? []).length
        && !confirm('Recalculer les correspondances proposées ? Les corrections faites à la main '
          + 'sur cette règle seront perdues, et la représentation remise à sa proposition.')) {
      return;
    }
    this.reprendreProposition(regle);
  }

  private reprendreProposition(regle: RegleCarto): void {
    const proposee = regleProposee(regle, this.profilDe(regle));
    regle.correspondances = proposee.correspondances;
    regle.representation = proposee.representation;
    this.rafraichir(regle);
  }

  nature(regle: RegleCarto): NatureCible {
    return natureDeCible(regle.type_cible);
  }

  libelleType(type: string): string {
    switch (natureDeCible(type)) {
      case 'entier': return 'nombre entier';
      case 'reel': return 'nombre décimal';
      case 'liste': {
        const possibilites = valeursDuType(type);
        return `liste de ${possibilites.length} possibilité(s) : ${possibilites.join(', ')}`;
      }
      default: return type ? 'texte' : '(inconnu)';
    }
  }

  // ── Correspondances ──────────────────────────────────────────────────────

  private declaree(regle: RegleCarto, lue: string) {
    return (regle.correspondances ?? []).find(c => c.lue === lue);
  }

  private declarer(regle: RegleCarto, lue: string, ecrite: string | null | undefined): void {
    const liste = (regle.correspondances ??= []);
    const rang = liste.findIndex(c => c.lue === lue);
    if (ecrite === undefined) {
      if (rang >= 0) liste.splice(rang, 1);
    } else if (rang >= 0) {
      liste[rang] = { lue, ecrite };
    } else {
      liste.push({ lue, ecrite });
    }
    this.rafraichir(regle);
  }

  choixListe(regle: RegleCarto, lue: string): string {
    const c = this.declaree(regle, lue);
    if (!c) return AUTO;
    return c.ecrite === null ? IGNORER : c.ecrite;
  }

  majChoixListe(regle: RegleCarto, lue: string, choix: string): void {
    this.declarer(regle, lue, choix === AUTO ? undefined : choix === IGNORER ? null : choix);
  }

  ecriteDeclaree(regle: RegleCarto, lue: string): string {
    return this.declaree(regle, lue)?.ecrite ?? '';
  }

  majEcrite(regle: RegleCarto, lue: string, texte: string): void {
    // Vide : plus de correspondance déclarée, la valeur lue s'écrit selon le type.
    this.declarer(regle, lue, (texte ?? '').trim() ? texte : undefined);
  }

  estIgnoree(regle: RegleCarto, lue: string): boolean {
    return this.declaree(regle, lue)?.ecrite === null;
  }

  basculerIgnoree(regle: RegleCarto, lue: string, evenement: Event): void {
    const coche = (evenement.target as HTMLInputElement).checked;
    this.declarer(regle, lue, coche ? null : undefined);
  }

  // ── Représentation ───────────────────────────────────────────────────────
  //
  // L'échelle elle-même s'édite dans `app-echelle-editor`, partagé avec les
  // données affichées sur les bâtiments. Reste ici ce qui tient à la carte.

  /**
   * Les bornes de toute la carte. Un objet neuf, et non une modification en
   * place : l'éditeur d'échelle ne recalcule sa légende que sur un changement
   * de son entrée.
   */
  reprendreBornes(regle: RegleCarto): void {
    if (regle.representation.mode !== 'numerique') return;
    const { min, max } = bornesProposees(this.profilDe(regle), regle.correspondances ?? []);
    regle.representation = { ...regle.representation, min, max };
    this.rafraichir(regle);
  }

  // ── Règles par défaut ────────────────────────────────────────────────────

  private chargerDefauts(): void {
    this.chargementDefauts = true;
    this.mapService.getDefaultRules().subscribe({
      next: (reponse) => {
        this.defauts = (reponse?.regles ?? [])
          .map(brute => normaliserRegle(brute))
          .filter((regle): regle is RegleCarto => regle !== null);
        this.chargementDefauts = false;
        this.noms = null;
      },
      error: () => {
        this.defauts = [];
        this.chargementDefauts = false;
        this.noms = null;
        this.messagesDefauts = ['Les règles par défaut n\'ont pas pu être lues.'];
      }
    });
  }

  etatDefaut(defaut: RegleCarto): 'appliquee' | 'remplacee' | 'retiree' {
    return etatDeRegleDefaut(defaut, this.regles, this.retirees);
  }

  libelleEtatDefaut(defaut: RegleCarto): string {
    switch (this.etatDefaut(defaut)) {
      case 'remplacee': return 'remplacée par une règle de ce groupe';
      case 'retiree': return 'retirée pour ce groupe';
      default: return 'appliquée';
    }
  }

  remplaceUnDefaut(regle: RegleCarto): boolean {
    return !!regle.source && this.defauts.some(d => cleDeRegle(d) === cleDeRegle(regle));
  }

  /**
   * Copie une règle du groupe dans les règles par défaut — pour TOUS les
   * groupes. C'est le seul chemin par lequel une règle de groupe touche les
   * défauts, et il se confirme : il remplace la règle par défaut de même clé,
   * s'il y en a une, chez tous ceux qui ne l'ont pas redéfinie.
   */
  ajouterAuxDefauts(regle: RegleCarto): void {
    const existante = this.defauts.find(d => cleDeRegle(d) === cleDeRegle(regle));
    const ecrit = regle.cible ? ` → ${regle.cible}` : ' (aucune donnée écrite)';
    const question = existante
      ? `Remplacer la carte par défaut « ${this.nomDe(existante)} » par « ${this.nomDe(regle)} » `
        + `(${regle.source} › ${regle.attribut}${ecrit}) ?\n\nElle vaudra pour tous les groupes qui n'ont `
        + 'pas leur propre règle de même clé, et qui ne l\'ont pas retirée.'
      : `Ajouter la carte « ${this.nomDe(regle)} » (${regle.source} › ${regle.attribut}${ecrit}) aux `
        + 'règles par défaut ?\n\nElle apparaîtra dans la liste de tous les groupes qui n\'ont pas leur '
        + 'propre règle de même clé. Ce groupe garde la sienne.';
    if (!confirm(question)) return;
    this.messagesDefauts = [];
    // Le nom affiché part avec la règle : une règle sans nom deviendrait, chez
    // les autres groupes, une carte au nom provisoire calculé chez eux.
    this.mapService.addDefaultRule({ ...regle, nom: regle.nom?.trim() || this.nomDe(regle) }).subscribe({
      next: (reponse) => {
        this.messagesDefauts = [
          reponse?.remplacee ? 'Règle par défaut remplacée.' : 'Règle ajoutée aux règles par défaut.',
          ...(reponse?.avertissements ?? []),
        ];
        this.chargerDefauts();
        this.defautsModifies.emit();
      },
      error: (erreur: any) => {
        this.messagesDefauts = [
          erreur?.error?.error ?? 'La règle n\'a pas pu être ajoutée aux règles par défaut.',
          ...(erreur?.error?.details ?? []),
        ];
      }
    });
  }

  retirerPourCeGroupe(defaut: RegleCarto): void {
    if (this.etatDefaut(defaut) !== 'appliquee') return;
    this.retirees.push(retraitDe(defaut));
    this.noms = null;
  }

  retablirPourCeGroupe(defaut: RegleCarto): void {
    const rang = this.retirees.findIndex(r => cleDeRegle(r) === cleDeRegle(defaut));
    if (rang >= 0) this.retirees.splice(rang, 1);
    this.noms = null;
  }

  /** Une copie modifiable dans les règles du groupe : elle remplacera la règle par défaut pour lui. */
  personnaliser(defaut: RegleCarto): void {
    const copie: RegleCarto = JSON.parse(JSON.stringify(defaut));
    copie.id = nouvelIdentifiantRegle(this.regles.map(r => r.id));
    this.regles.push(copie);
    // Un retrait de cette règle n'a plus d'objet : c'est la copie qui vaut.
    this.retablirPourCeGroupe(defaut);
    this.ouverte = copie.id;
    this.chargerProfil(copie.source, () => this.chargerAttribut(copie.source, copie.attribut));
  }

  supprimerDesDefauts(defaut: RegleCarto): void {
    if (!confirm(`Supprimer la carte par défaut « ${this.nomDe(defaut)} » (${defaut.source} › `
        + `${defaut.attribut} → ${defaut.cible || 'aucune donnée écrite'}) ?\n\nElle disparaîtra de la `
        + 'liste de TOUS les groupes qui ne l\'ont pas redéfinie. Les règles propres à chaque groupe ne '
        + 'sont pas touchées.')) return;
    this.messagesDefauts = [];
    const retrait = retraitDe(defaut);
    this.mapService.deleteDefaultRule(retrait.source, retrait.cible, retrait.nom ?? '').subscribe({
      next: () => {
        this.messagesDefauts = ['Règle supprimée des règles par défaut.'];
        this.chargerDefauts();
        this.defautsModifies.emit();
      },
      error: (erreur: any) => {
        this.messagesDefauts = [erreur?.error?.error ?? 'La règle n\'a pas pu être supprimée.'];
      }
    });
  }
}

// ── Détail ─────────────────────────────────────────────────────────────────

function arrondi(colorvalue: number): string {
  return colorvalue < 0 ? '-1' : (Math.round(colorvalue * 100) / 100).toLocaleString('fr-FR');
}

/** Ce qu'une valeur écrirait sans correspondance déclarée. */
function automatique(regle: RegleCarto, lue: string, nature: NatureCible, possibilites: string[]): string {
  switch (nature) {
    case 'liste': return correspondanceExacte(lue, possibilites) ?? 'ignorée';
    case 'entier': {
      const nombre = nombreDe(lue);
      return nombre !== null && Number.isInteger(nombre) ? String(nombre) : 'ignorée';
    }
    case 'reel': {
      const nombre = nombreDe(lue);
      return nombre !== null ? String(nombre) : 'ignorée';
    }
    default: return cleDeValeur(lue) ?? 'ignorée';
  }
}

/** « texte · 3 valeurs », « nombre de 0 à 2,5 », « mixte · 40 valeurs ». */
function decrireAttribut(attribut: ProfilAttribut): string {
  if (attribut.a_lire) return 'valeurs lues sur le service à la sélection';
  const { natures, presents, numeriques } = attribut;
  const n = attribut.distinctes.length;
  const valeurs = `${n}${attribut.distinctes_completes ? '' : '+'} valeur(s)`;
  if (presents && numeriques === presents && attribut.min !== null && attribut.max !== null) {
    return `nombre de ${attribut.min.toLocaleString('fr-FR')} à ${attribut.max.toLocaleString('fr-FR')} · ${valeurs}`;
  }
  const dominantes = Object.entries(natures).filter(([, compte]) => compte > 0);
  const nature = dominantes.length === 1 ? dominantes[0][0] : 'mixte';
  return `${nature} · ${valeurs}`;
}
