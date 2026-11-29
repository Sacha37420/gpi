import { Component, Input, OnChanges, SimpleChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

import {
  EntreeCatalogue, IndicateurCatalogue, MapService, MethodeCatalogue,
} from '../../../services/map_service';
import {
  DonneeAffichee, DonneesBatiments, RepresentationSeuils,
} from '../../../shared/map-page/map-page-template.model';
import {
  AUTRES, ClasseDeLegende, ModeRepresentation, categorieDe, categoriesEffectives, donneeProposee,
  donneesDisponibles, donneesEffectives, estColorable, etatDeDonneeDefaut, legendeDonnee,
  libelleDonnee, manquesDeDonnee, modesPossibles, normaliserDonnee, propositionHeritee,
  representationProposee, seuilsDeLaMethode,
} from '../../../shared/map-page/donnees-batiments';
import { valeursDuType } from '../../../shared/correspondance-valeurs';
import { EchelleEditorComponent } from './echelle-editor.component';
import { STYLES_MPS } from './map-page-settings.styles';

/** Le choix de représentation proposé à l'administrateur. */
type ChoixRepresentation = 'methode' | ModeRepresentation;

/** Une ligne du catalogue : une donnée d'une méthode du groupe. */
interface LigneCatalogue {
  cle: string;
  nom: string;
  nature: DonneeAffichee['nature'];
  type: string;
  final: boolean;
  colorable: boolean;
  methode: MethodeCatalogue;
  element: EntreeCatalogue | IndicateurCatalogue;
}

/** Une méthode du catalogue et ses lignes, telles que le filtre les garde. */
interface MethodeFiltree {
  nom: string;
  lignes: LigneCatalogue[];
}

/**
 * Tout ce que le gabarit lit d'une donnée, calculé une fois par modification
 * — même raison que `VueRegle` : un tableau neuf à chaque cycle fait échouer
 * la vérification de stabilité d'Angular.
 */
interface VueDonnee {
  manques: string[];
  methodes: string;
  choix: ChoixRepresentation;
  choixPossibles: { valeur: ChoixRepresentation; libelle: string }[];
  /** Les seuils de la méthode, pour un indicateur qui en a. */
  seuilsMethode: RepresentationSeuils | null;
  legendeMethode: ClasseDeLegende[];
  candidats: string[];
  remplaceUnDefaut: boolean;
}

interface GroupeDeDonnees {
  categorie: string;
  donnees: DonneeAffichee[];
}

const LIBELLES_CHOIX: Record<ChoixRepresentation, string> = {
  methode: 'Seuils de la méthode',
  seuils: 'Seuils personnalisés',
  numerique: 'Échelle continue (minimum, maximum)',
  liste: 'Échelle ordonnée des possibilités',
};

/**
 * Les données que la page carte propose d'afficher sur les bâtiments.
 *
 * Le réglage vit dans le template du groupe (`donnees_batiments`, modifié en
 * place) : **ce qui est affichable**, rangé par catégorie. La page carte n'en
 * montre que ce que la méthode du filtre porte — en vue toutes méthodes, les
 * seuls indicateurs finaux ; pour une méthode, ses entrées consolidées et ses
 * indicateurs.
 *
 * Les **valeurs par défaut** sont communes à tous les groupes, sur le modèle
 * des règles des fonds : une donnée du groupe du même nom les remplace pour
 * lui seul, il peut en retirer une sans la redéfinir, et une donnée ne devient
 * valeur par défaut que par « Ajouter aux valeurs par défaut ».
 */
@Component({
  standalone: true,
  selector: 'app-donnees-batiments-editor',
  imports: [CommonModule, FormsModule, EchelleEditorComponent],
  template: `
    <div class="dbe">
      <p class="mps-aide">
        La liste « paramètre affiché » de la page carte ne propose que les données
        cochées ici, rangées par catégorie et toujours lues en indicators first.
        En vue <strong>toutes méthodes</strong>, elle n'en montre que les
        indicateurs finaux (le dernier indicateur de chaque méthode) ; pour
        <strong>une méthode</strong>, ses entrées — leur valeur consolidée — et
        ses indicateurs. Sans réglage ni valeur par défaut, la page garde
        l'ancienne liste : les indicateurs « cotation », « note » et « quote ».
      </p>
      <ul class="mps-avertissements" *ngIf="messages.length">
        <li *ngFor="let m of messages">{{ m }}</li>
      </ul>
      <p class="mps-ko" *ngIf="erreurCatalogue">{{ erreurCatalogue }}</p>

      <p class="mps-aide" *ngIf="apercu.length">
        Ce que la page carte proposera :
        <span *ngFor="let a of apercu; let dernier = last">{{ a }}{{ dernier ? '.' : ' · ' }}</span>
      </p>

      <!-- Les catégories -->
      <h5 class="dbe-titre">Catégories, dans l'ordre de la liste</h5>
      <table class="mps-table" *ngIf="categories.length > 1">
        <tbody>
          <tr *ngFor="let c of categories; let r = index; let dernier = last">
            <ng-container *ngIf="c !== autres">
              <td>
                <input type="text" [ngModel]="c" (change)="renommerCategorie(c, $event)"
                       title="Renommer la catégorie pour ce groupe">
              </td>
              <td class="dbe-actions">
                <button type="button" (click)="deplacerCategorie(r, -1)" [disabled]="r === 0" aria-label="Monter">↑</button>
                <button type="button" (click)="deplacerCategorie(r, 1)" [disabled]="r >= categories.length - 2"
                        aria-label="Descendre">↓</button>
                <button type="button" (click)="supprimerCategorie(c)"
                        title="Ses données passent dans « Autres »">Supprimer</button>
              </td>
            </ng-container>
          </tr>
        </tbody>
      </table>
      <div class="mps-ligne">
        <input type="text" [(ngModel)]="nouvelleCategorie" placeholder="Nouvelle catégorie">
        <button type="button" (click)="ajouterCategorie()" [disabled]="!nouvelleCategorie.trim()">Ajouter</button>
        <button type="button" (click)="proposer()" [disabled]="!methodes.length"
                title="Les indicateurs « cotation », « note » et « quote », rangés par leur premier titre">
          Proposer la liste d'avant
        </button>
      </div>

      <!-- Les données du groupe -->
      <h5 class="dbe-titre">Données affichables de ce groupe</h5>
      <p class="mps-aide" *ngIf="!donnees.length">
        Aucune : cochez-en dans le catalogue ci-dessous, ou reprenez la liste d'avant.
      </p>
      <div *ngFor="let g of groupes" class="dbe-categorie">
        <div class="dbe-categorie-titre">{{ g.categorie }}</div>
        <div class="dbe-donnee" *ngFor="let d of g.donnees; trackBy: parNom">
          <div class="dbe-entete">
            <button type="button" class="dbe-nom" (click)="basculer(d)">
              <span>{{ ouverte === d.nom ? '▾' : '▸' }}</span>
              <strong>{{ libelle(d) }}</strong>
              <span class="dbe-detail" *ngIf="d.libelle">{{ d.nom }}</span>
              <span class="dbe-badge">{{ d.nature === 'indicateur' ? 'indicateur' : 'entrée consolidée' }}</span>
              <span class="dbe-badge dbe-defaut" *ngIf="vue(d).remplaceUnDefaut"
                    title="Une donnée par défaut porte ce nom : ce réglage la remplace pour ce groupe seulement">
                remplace la valeur par défaut
              </span>
              <span class="dbe-badge dbe-ko" *ngIf="vue(d).manques.length">{{ vue(d).manques.join(' ; ') }}</span>
            </button>
            <button type="button" (click)="deplacerDonnee(d, -1)" aria-label="Monter">↑</button>
            <button type="button" (click)="deplacerDonnee(d, 1)" aria-label="Descendre">↓</button>
            <button type="button" (click)="ajouterAuxDefauts(d)" [disabled]="!!vue(d).manques.length"
                    title="La copier dans les valeurs par défaut, communes à tous les groupes">
              Ajouter aux valeurs par défaut
            </button>
            <button type="button" (click)="retirer(d)">Retirer</button>
          </div>

          <div class="dbe-corps" *ngIf="ouverte === d.nom">
            <div class="dbe-grille">
              <label>
                Libellé dans la liste
                <input type="text" [ngModel]="d.libelle ?? ''" (ngModelChange)="majLibelle(d, $event)"
                       [placeholder]="d.nom">
              </label>
              <label>
                Catégorie
                <select [ngModel]="categorie(d)" (ngModelChange)="majCategorie(d, $event)">
                  <option *ngFor="let c of categories" [value]="c">{{ c }}</option>
                </select>
              </label>
              <label *ngIf="vue(d).choixPossibles.length > 1">
                Couleurs
                <select [ngModel]="vue(d).choix" (ngModelChange)="majChoix(d, $event)">
                  <option *ngFor="let c of vue(d).choixPossibles" [value]="c.valeur">{{ c.libelle }}</option>
                </select>
              </label>
            </div>
            <p class="mps-aide">Méthode(s) : {{ vue(d).methodes || 'aucune méthode du groupe' }}.</p>

            <ng-container *ngIf="vue(d).choix === 'methode'">
              <p class="mps-aide" *ngIf="vue(d).seuilsMethode">
                Seuils {{ vue(d).seuilsMethode!.seuils.join(' / ') }}, sens {{ vue(d).seuilsMethode!.sens }} —
                suivis si la méthode est réimportée.
              </p>
              <p class="mps-aide" *ngIf="!vue(d).seuilsMethode">
                La méthode ne donne pas de seuils à cet indicateur : échelle continue de 1 à 4.
              </p>
              <div class="dbe-legende">
                <span class="dbe-classe" *ngFor="let c of vue(d).legendeMethode" [style.background]="c.couleur">{{ c.libelle }}</span>
              </div>
            </ng-container>
            <app-echelle-editor *ngIf="vue(d).choix !== 'methode'"
                                [representation]="d.representation ?? null"
                                [candidats]="vue(d).candidats"
                                (modifiee)="rafraichir()"></app-echelle-editor>
          </div>
        </div>
      </div>

      <!-- Le catalogue -->
      <h5 class="dbe-titre">Catalogue des méthodes du groupe</h5>
      <p class="mps-aide" *ngIf="chargementCatalogue">Chargement…</p>
      <label class="mps-ligne" *ngIf="methodes.length">
        Filtrer
        <input type="text" [ngModel]="filtre" (ngModelChange)="filtrer($event)"
               placeholder="une partie du nom ou de la méthode">
      </label>
      <div class="dbe-catalogue" *ngIf="methodes.length">
        <div *ngFor="let m of catalogueFiltre">
          <div class="dbe-methode">{{ m.nom }}</div>
          <div class="dbe-ligne" *ngFor="let l of m.lignes; trackBy: parCle" [class.dbe-grise]="!l.colorable">
            <span class="dbe-ligne-nom">{{ l.nom }}</span>
            <span class="dbe-badge">{{ l.nature === 'indicateur' ? (l.final ? 'indicateur final' : 'indicateur') : 'entrée' }}</span>
            <span class="dbe-detail">{{ libelleType(l.type) }}</span>
            <em *ngIf="!l.colorable">texte : ne se colore pas</em>
            <em *ngIf="l.colorable && etatLigne(l)">{{ etatLigne(l) }}</em>
            <button type="button" *ngIf="l.colorable && !etatLigne(l)" (click)="afficher(l)">Afficher</button>
          </div>
        </div>
        <p class="mps-aide" *ngIf="!catalogueFiltre.length">Aucune donnée ne contient ce texte.</p>
      </div>

      <!-- Les valeurs par défaut -->
      <h5 class="dbe-titre">Valeurs par défaut — communes à tous les groupes</h5>
      <p class="mps-aide">
        Elles valent pour chaque groupe, sauf s'il affiche lui-même une donnée du
        même nom — son réglage les remplace alors pour lui seul — ou s'il les a
        retirées. Retirer une valeur par défaut pour ce groupe ne touche pas les
        autres, et s'enregistre avec le paramétrage.
      </p>
      <ul class="mps-avertissements" *ngIf="messagesDefauts.length">
        <li *ngFor="let m of messagesDefauts">{{ m }}</li>
      </ul>
      <p class="mps-aide" *ngIf="!defauts.length">{{ chargementDefauts ? 'Chargement…' : 'Aucune.' }}</p>
      <table class="mps-table" *ngIf="defauts.length">
        <thead><tr><th>Donnée</th><th>Catégorie</th><th>Pour ce groupe</th><th></th></tr></thead>
        <tbody>
          <tr *ngFor="let d of defauts; trackBy: parNom" [class.dbe-grise]="etatDefaut(d) !== 'appliquee'">
            <td>{{ libelle(d) }}<span class="dbe-detail" *ngIf="vueDefaut(d).manques.length"> — {{ vueDefaut(d).manques.join(' ; ') }}</span></td>
            <td>{{ categorie(d) }}</td>
            <td>{{ libelleEtatDefaut(d) }}</td>
            <td class="dbe-actions">
              <button type="button" *ngIf="etatDefaut(d) === 'appliquee'" (click)="retirerPourCeGroupe(d)">
                Retirer pour ce groupe
              </button>
              <button type="button" *ngIf="etatDefaut(d) === 'retiree'" (click)="retablirPourCeGroupe(d)">
                Rétablir pour ce groupe
              </button>
              <button type="button" *ngIf="etatDefaut(d) !== 'remplacee'" (click)="personnaliser(d)"
                      title="En faire une donnée de ce groupe, modifiable, qui remplacera la valeur par défaut pour lui">
                Personnaliser pour ce groupe
              </button>
              <button type="button" (click)="supprimerDesDefauts(d)" title="Pour tous les groupes">
                Supprimer des valeurs par défaut
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  `,
  styles: [STYLES_MPS, `
    .dbe-titre { margin: 14px 0 4px; font-size: 13px; }
    .dbe-actions { display: flex; flex-wrap: wrap; gap: 4px; }
    .dbe-categorie { margin: 6px 0; }
    .dbe-categorie-titre { font-size: 12px; font-weight: 600; color: #3d4852; margin: 6px 0 2px; }
    .dbe-donnee { border: 1px solid #e3e7eb; border-radius: 6px; margin: 4px 0; }
    .dbe-entete { display: flex; align-items: center; gap: 6px; padding: 4px 8px; background: #f7f9fa; }
    .dbe-nom { flex: 1; text-align: left; background: none; border: none; cursor: pointer; font-size: 13px;
               padding: 2px; display: flex; flex-wrap: wrap; gap: 6px; align-items: baseline; }
    .dbe-corps { padding: 8px 12px; }
    .dbe-grille { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
                  gap: 8px; align-items: end; font-size: 13px; }
    .dbe-grille label { display: flex; flex-direction: column; gap: 2px; }
    .dbe-badge { font-size: 11px; padding: 1px 6px; border-radius: 8px; background: #eef1f4; color: #3d4852; }
    .dbe-defaut { background: #e8eefc; color: #2c4a8a; }
    .dbe-ko { background: #fff3d6; color: #8a6d00; }
    .dbe-detail { font-size: 11px; color: #5b6770; }
    .dbe-catalogue { max-height: 320px; overflow-y: auto; border: 1px solid #e3e7eb; border-radius: 4px;
                     padding: 6px; margin: 6px 0; }
    .dbe-methode { font-size: 12px; font-weight: 600; margin: 8px 0 2px; color: #3d4852; }
    .dbe-ligne { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 12px; padding: 1px 0; }
    .dbe-ligne-nom { flex: 1; min-width: 180px; }
    .dbe-ligne em { font-style: normal; font-size: 11px; color: #8a6d00; }
    .dbe-grise { color: #8a8f94; }
    .dbe-legende { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 6px; font-size: 11px; }
    .dbe-classe { color: #fff; padding: 2px 6px; border-radius: 3px; text-shadow: 0 0 2px rgba(0,0,0,.6); }
  `]
})
export class DonneesBatimentsEditorComponent implements OnChanges {

  /** Le bloc du template, modifié en place. */
  @Input() bloc: DonneesBatiments = {};
  /** Le groupe : ses méthodes sont celles du catalogue. */
  @Input() groupId = -1;

  readonly autres = AUTRES;

  methodes: MethodeCatalogue[] = [];
  chargementCatalogue = false;
  erreurCatalogue = '';
  defauts: DonneeAffichee[] = [];
  chargementDefauts = false;
  messagesDefauts: string[] = [];
  messages: string[] = [];

  filtre = '';
  nouvelleCategorie = '';
  ouverte: string | null = null;

  // Calculés par `rafraichir`, lus par le gabarit.
  categories: string[] = [AUTRES];
  groupes: GroupeDeDonnees[] = [];
  catalogueFiltre: MethodeFiltree[] = [];
  apercu: string[] = [];

  private lignes: LigneCatalogue[] = [];
  /** Nom → type, pour toutes les données des méthodes du groupe. */
  private types: Map<string, string> | null = null;
  private indicateurs = new Map<string, IndicateurCatalogue>();
  private methodesDe = new Map<string, string[]>();
  private vues = new Map<string, VueDonnee>();
  private vuesDefauts = new Map<string, VueDonnee>();
  private etatsLignes = new Map<string, string>();

  constructor(private mapService: MapService) {}

  ngOnChanges(changements: SimpleChanges): void {
    if (changements['bloc']) {
      this.bloc.categories ??= [];
      this.bloc.donnees ??= [];
      this.bloc.defaut_retirees ??= [];
      this.ouverte = null;
      this.rafraichir();
    }
    if (changements['groupId'] && this.groupId >= 0) {
      this.chargerCatalogue();
      this.chargerDefauts();
    }
  }

  get donnees(): DonneeAffichee[] {
    return this.bloc.donnees ?? [];
  }

  parNom = (_: number, donnee: DonneeAffichee) => donnee.nom;
  parCle = (_: number, ligne: LigneCatalogue) => ligne.cle;

  libelle(donnee: DonneeAffichee): string {
    return libelleDonnee(donnee);
  }

  categorie(donnee: DonneeAffichee): string {
    return categorieDe(donnee);
  }

  libelleType(type: string): string {
    if (type === 'float') return 'nombre décimal';
    if (type === 'int') return 'nombre entier';
    const possibilites = valeursDuType(type);
    if (possibilites.length) return `liste de ${possibilites.length} possibilités`;
    return 'texte';
  }

  vue(donnee: DonneeAffichee): VueDonnee {
    return this.vues.get(donnee.nom) ?? this.calculerVue(donnee);
  }

  vueDefaut(donnee: DonneeAffichee): VueDonnee {
    return this.vuesDefauts.get(donnee.nom) ?? this.calculerVue(donnee);
  }

  etatLigne(ligne: LigneCatalogue): string {
    return this.etatsLignes.get(ligne.nom) ?? '';
  }

  // ── Chargements ──────────────────────────────────────────────────────────

  private chargerCatalogue(): void {
    this.chargementCatalogue = true;
    this.erreurCatalogue = '';
    const groupe = this.groupId;
    this.mapService.getCatalogueDonnees(groupe).subscribe({
      next: (reponse) => {
        if (groupe !== this.groupId) return;
        this.methodes = reponse?.methodes ?? [];
        this.chargementCatalogue = false;
        this.indexerCatalogue();
        this.rafraichir();
      },
      error: () => {
        if (groupe !== this.groupId) return;
        this.methodes = [];
        this.chargementCatalogue = false;
        this.erreurCatalogue = 'Le catalogue des méthodes du groupe n\'a pas pu être lu.';
        this.indexerCatalogue();
        this.rafraichir();
      }
    });
  }

  private chargerDefauts(): void {
    this.chargementDefauts = true;
    this.mapService.getDonneesDefaut().subscribe({
      next: (reponse) => {
        this.defauts = (reponse?.donnees ?? [])
          .map(brute => normaliserDonnee(brute))
          .filter((d): d is DonneeAffichee => d !== null);
        this.chargementDefauts = false;
        this.rafraichir();
      },
      error: () => {
        this.defauts = [];
        this.chargementDefauts = false;
        this.messagesDefauts = ['Les valeurs par défaut n\'ont pas pu être lues.'];
        this.rafraichir();
      }
    });
  }

  private indexerCatalogue(): void {
    this.lignes = [];
    this.indicateurs.clear();
    this.methodesDe.clear();
    const types = new Map<string, string>();
    const noter = (nom: string, methode: string) => {
      const liste = this.methodesDe.get(nom) ?? [];
      if (!liste.includes(methode)) liste.push(methode);
      this.methodesDe.set(nom, liste);
    };
    for (const methode of this.methodes) {
      for (const indicateur of methode.indicateurs) {
        types.set(indicateur.name, indicateur.type);
        if (!this.indicateurs.has(indicateur.name)) this.indicateurs.set(indicateur.name, indicateur);
        noter(indicateur.name, methode.nom);
        this.lignes.push({
          cle: `${methode.id}\u001fi\u001f${indicateur.name}`, nom: indicateur.name, nature: 'indicateur',
          type: indicateur.type, final: indicateur.final, colorable: estColorable(indicateur.type),
          methode, element: indicateur,
        });
      }
      for (const entree of methode.entrees) {
        if (!types.has(entree.name)) types.set(entree.name, entree.type);
        noter(entree.name, methode.nom);
        this.lignes.push({
          cle: `${methode.id}\u001fe\u001f${entree.name}`, nom: entree.name, nature: 'entree',
          type: entree.type, final: false, colorable: estColorable(entree.type), methode, element: entree,
        });
      }
    }
    // Sans catalogue lu, on ne sait rien dire des types : ne pas tout déclarer « absent ».
    this.types = this.methodes.length ? types : null;
  }

  // ── Vue calculée ─────────────────────────────────────────────────────────

  rafraichir(): void {
    // Une entrée n'a pas de seuils de méthode à suivre : sa représentation est
    // toujours écrite, pour que l'éditeur et la page carte voient la même.
    for (const donnee of this.donnees) {
      if (donnee.nature === 'entree' && !donnee.representation) {
        const proposee = representationProposee(donnee.type);
        if (proposee) donnee.representation = proposee;
      }
    }
    const effectives = donneesEffectives(this.bloc, this.defauts);
    this.categories = categoriesEffectives(this.bloc, effectives);
    this.groupes = this.categories
      .map(categorie => ({ categorie, donnees: this.donnees.filter(d => categorieDe(d) === categorie) }))
      .filter(g => g.donnees.length);

    this.vues.clear();
    for (const donnee of this.donnees) this.vues.set(donnee.nom, this.calculerVue(donnee));
    this.vuesDefauts.clear();
    for (const donnee of this.defauts) this.vuesDefauts.set(donnee.nom, this.calculerVue(donnee));

    this.etatsLignes.clear();
    for (const donnee of effectives) {
      this.etatsLignes.set(donnee.nom, donnee.origine === 'groupe' ? 'affichée' : 'affichée par défaut');
    }
    this.filtrer(this.filtre);
    this.apercu = this.calculerApercu(effectives);
  }

  private calculerVue(donnee: DonneeAffichee): VueDonnee {
    const meta = donnee.nature === 'indicateur' ? this.indicateurs.get(donnee.nom) ?? null : null;
    const seuilsMethode = seuilsDeLaMethode(meta);
    const modes = modesPossibles(donnee.type);
    const choixPossibles: ChoixRepresentation[] = donnee.nature === 'indicateur' && modes.includes('seuils')
      ? ['methode', ...modes]
      : modes;
    const choix: ChoixRepresentation = donnee.representation?.mode
      ?? (donnee.nature === 'indicateur' ? 'methode' : modes[0] ?? 'methode');
    const possibilites = valeursDuType(donnee.type);
    return {
      manques: manquesDeDonnee(donnee, this.types),
      methodes: (this.methodesDe.get(donnee.nom) ?? []).join(', '),
      choix,
      choixPossibles: choixPossibles.map(valeur => ({ valeur, libelle: LIBELLES_CHOIX[valeur] })),
      seuilsMethode,
      legendeMethode: legendeDonnee(seuilsMethode ?? representationProposee(donnee.type, meta)),
      candidats: possibilites,
      remplaceUnDefaut: this.defauts.some(d => d.nom === donnee.nom),
    };
  }

  /** Combien la page carte proposera, en vue toutes méthodes et pour chaque méthode. */
  private calculerApercu(effectives: DonneeAffichee[]): string[] {
    if (!this.methodes.length || !effectives.length) return [];
    const finaux = this.methodes.flatMap(m => m.indicateurs.filter(i => i.final).map(i => i.name));
    const apercu = [`toutes méthodes : ${donneesDisponibles(effectives, -1, [], finaux).length}`];
    for (const methode of this.methodes) {
      const n = donneesDisponibles(
        effectives, methode.id, methode.entrees.map(e => e.name), methode.indicateurs.map(i => i.name)
      ).length;
      if (n) apercu.push(`${methode.nom} : ${n}`);
    }
    return apercu;
  }

  filtrer(texte: string): void {
    this.filtre = texte ?? '';
    const cherche = simplifier(this.filtre);
    const parMethode = new Map<string, MethodeFiltree>();
    for (const ligne of this.lignes) {
      if (cherche && !simplifier(ligne.nom).includes(cherche) && !simplifier(ligne.methode.nom).includes(cherche)) {
        continue;
      }
      const cle = `${ligne.methode.id}`;
      if (!parMethode.has(cle)) parMethode.set(cle, { nom: ligne.methode.nom, lignes: [] });
      parMethode.get(cle)!.lignes.push(ligne);
    }
    this.catalogueFiltre = [...parMethode.values()];
  }

  // ── Données du groupe ────────────────────────────────────────────────────

  afficher(ligne: LigneCatalogue): void {
    if (this.donnees.some(d => d.nom === ligne.nom)) return;
    const donnee = donneeProposee(ligne.element, ligne.nature, ligne.methode);
    this.donnees.push(donnee);
    // La donnée par défaut du même nom, si elle était retirée, est désormais remplacée.
    this.retablirPourCeGroupe(donnee);
    this.ouverte = donnee.nom;
    this.rafraichir();
  }

  basculer(donnee: DonneeAffichee): void {
    this.ouverte = this.ouverte === donnee.nom ? null : donnee.nom;
  }

  retirer(donnee: DonneeAffichee): void {
    const rang = this.donnees.indexOf(donnee);
    if (rang >= 0) this.donnees.splice(rang, 1);
    if (this.ouverte === donnee.nom) this.ouverte = null;
    this.rafraichir();
  }

  /** Échange avec la donnée voisine de la même catégorie. */
  deplacerDonnee(donnee: DonneeAffichee, pas: -1 | 1): void {
    const memes = this.donnees.filter(d => categorieDe(d) === categorieDe(donnee));
    const voisine = memes[memes.indexOf(donnee) + pas];
    if (!voisine) return;
    const i = this.donnees.indexOf(donnee);
    const j = this.donnees.indexOf(voisine);
    [this.donnees[i], this.donnees[j]] = [this.donnees[j], this.donnees[i]];
    this.rafraichir();
  }

  majLibelle(donnee: DonneeAffichee, libelle: string): void {
    const texte = (libelle ?? '').trim();
    if (texte && texte !== donnee.nom) donnee.libelle = texte;
    else delete donnee.libelle;
  }

  majCategorie(donnee: DonneeAffichee, categorie: string): void {
    if (categorie && categorie !== AUTRES) donnee.categorie = categorie;
    else delete donnee.categorie;
    this.rafraichir();
  }

  majChoix(donnee: DonneeAffichee, choix: ChoixRepresentation): void {
    const meta = this.indicateurs.get(donnee.nom) ?? null;
    if (choix === 'methode') {
      delete donnee.representation;
    } else if (choix === 'seuils') {
      // On part des seuils de la méthode : c'est ce qu'on surcharge.
      const depart = seuilsDeLaMethode(meta);
      donnee.representation = depart
        ? { ...depart, seuils: depart.seuils.slice() }
        : { mode: 'seuils', seuils: [1.5, 2.5, 3.5], sens: meta?.sens === 'indirect' ? 'indirect' : 'direct' };
    } else if (choix === 'numerique') {
      donnee.representation = { mode: 'numerique', min: 1, max: 4, inverse: meta?.sens === 'indirect' };
    } else {
      donnee.representation = representationProposee(donnee.type) ?? undefined;
    }
    this.rafraichir();
  }

  /** « Proposer la liste d'avant » : remplace les données du groupe, pas ses retraits. */
  proposer(): void {
    if (this.donnees.length && !confirm('Remplacer les données affichables de ce groupe par la liste '
        + 'd\'avant (indicateurs « cotation », « note », « quote ») ?')) return;
    const proposition = propositionHeritee(this.methodes);
    this.bloc.categories = proposition.categories ?? [];
    this.bloc.donnees = proposition.donnees ?? [];
    this.ouverte = null;
    this.messages = [`${this.bloc.donnees.length} donnée(s) reprise(s) de la liste d'avant.`];
    this.rafraichir();
  }

  // ── Catégories ───────────────────────────────────────────────────────────

  ajouterCategorie(): void {
    const nom = this.nouvelleCategorie.trim();
    if (!nom || nom === AUTRES || this.categories.includes(nom)) {
      this.messages = nom ? [`« ${nom} » existe déjà.`] : [];
      return;
    }
    this.declarerCategories([...this.categories.filter(c => c !== AUTRES), nom]);
    this.nouvelleCategorie = '';
    this.messages = [];
    this.rafraichir();
  }

  /** Déplacer, c'est déclarer l'ordre de toutes les catégories visibles. */
  deplacerCategorie(rang: number, pas: -1 | 1): void {
    const ordre = this.categories.filter(c => c !== AUTRES);
    const voisin = rang + pas;
    if (voisin < 0 || voisin >= ordre.length) return;
    [ordre[rang], ordre[voisin]] = [ordre[voisin], ordre[rang]];
    this.declarerCategories(ordre);
    this.rafraichir();
  }

  /**
   * Renomme pour ce groupe : sa déclaration et ses données. Une donnée par
   * défaut garde la catégorie de son auteur.
   */
  renommerCategorie(ancien: string, evenement: Event): void {
    const nouveau = ((evenement.target as HTMLInputElement).value ?? '').trim();
    if (!nouveau || nouveau === ancien || nouveau === AUTRES) {
      (evenement.target as HTMLInputElement).value = ancien;
      return;
    }
    this.declarerCategories(this.categories.filter(c => c !== AUTRES).map(c => (c === ancien ? nouveau : c)));
    for (const donnee of this.donnees) {
      if (categorieDe(donnee) === ancien) donnee.categorie = nouveau;
    }
    this.rafraichir();
  }

  supprimerCategorie(nom: string): void {
    for (const donnee of this.donnees) {
      if (categorieDe(donnee) === nom) delete donnee.categorie;
    }
    this.declarerCategories(this.categories.filter(c => c !== AUTRES && c !== nom));
    this.rafraichir();
  }

  private declarerCategories(noms: string[]): void {
    this.bloc.categories = [...new Set(noms)].map(nom => ({ nom }));
  }

  // ── Valeurs par défaut ───────────────────────────────────────────────────

  etatDefaut(defaut: DonneeAffichee): 'appliquee' | 'remplacee' | 'retiree' {
    return etatDeDonneeDefaut(defaut, this.bloc);
  }

  libelleEtatDefaut(defaut: DonneeAffichee): string {
    switch (this.etatDefaut(defaut)) {
      case 'remplacee': return 'remplacée par le réglage de ce groupe';
      case 'retiree': return 'retirée pour ce groupe';
      default: return 'appliquée';
    }
  }

  retirerPourCeGroupe(defaut: DonneeAffichee): void {
    if (this.etatDefaut(defaut) !== 'appliquee') return;
    (this.bloc.defaut_retirees ??= []).push(defaut.nom);
    this.rafraichir();
  }

  retablirPourCeGroupe(defaut: Pick<DonneeAffichee, 'nom'>): void {
    const retirees = this.bloc.defaut_retirees ?? [];
    const rang = retirees.indexOf(defaut.nom);
    if (rang >= 0) retirees.splice(rang, 1);
    this.rafraichir();
  }

  /** Une copie modifiable dans les données du groupe : elle remplacera la valeur par défaut pour lui. */
  personnaliser(defaut: DonneeAffichee): void {
    const copie: DonneeAffichee = JSON.parse(JSON.stringify(defaut));
    this.donnees.push(copie);
    this.retablirPourCeGroupe(defaut);
    this.ouverte = copie.nom;
    this.rafraichir();
  }

  ajouterAuxDefauts(donnee: DonneeAffichee): void {
    const existante = this.defauts.find(d => d.nom === donnee.nom);
    const question = existante
      ? `Remplacer la valeur par défaut « ${libelleDonnee(existante)} » par le réglage de ce groupe ?\n\n`
        + 'Il vaudra pour tous les groupes qui n\'affichent pas eux-mêmes cette donnée et ne l\'ont pas retirée.'
      : `Ajouter « ${libelleDonnee(donnee)} » aux valeurs par défaut ?\n\nElle sera proposée à tous les groupes `
        + 'dont les méthodes la portent. Ce groupe garde son propre réglage.';
    if (!confirm(question)) return;
    this.messagesDefauts = [];
    this.mapService.addDonneeDefaut(donnee).subscribe({
      next: (reponse) => {
        this.messagesDefauts = [
          reponse?.remplacee ? 'Valeur par défaut remplacée.' : 'Donnée ajoutée aux valeurs par défaut.',
          ...(reponse?.avertissements ?? []),
        ];
        this.chargerDefauts();
      },
      error: (erreur: any) => {
        this.messagesDefauts = [
          erreur?.error?.error ?? 'La donnée n\'a pas pu être ajoutée aux valeurs par défaut.',
          ...(erreur?.error?.details ?? []),
        ];
      }
    });
  }

  supprimerDesDefauts(defaut: DonneeAffichee): void {
    if (!confirm(`Supprimer « ${libelleDonnee(defaut)} » des valeurs par défaut ?\n\nElle cessera d'être `
        + 'proposée à TOUS les groupes qui ne l\'affichent pas eux-mêmes.')) return;
    this.messagesDefauts = [];
    this.mapService.deleteDonneeDefaut(defaut.nom).subscribe({
      next: () => {
        this.messagesDefauts = ['Donnée supprimée des valeurs par défaut.'];
        this.chargerDefauts();
      },
      error: (erreur: any) => {
        this.messagesDefauts = [erreur?.error?.error ?? 'La donnée n\'a pas pu être supprimée.'];
      }
    });
  }
}

/** Minuscules, sans accents : « Végétation » se trouve en tapant « vege ». */
function simplifier(texte: string): string {
  return (texte ?? '').normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim();
}
