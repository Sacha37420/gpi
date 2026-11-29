import { Component, EventEmitter, Input, OnChanges, Output, SimpleChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { GroupService } from '../../../services/group_service';
import {
  DashboardElement, DashboardTemplate, estElementDeModule,
} from '../../../shared/dashboard/dashboard-template.model';
import { DEFAULT_DASHBOARD_TEMPLATE } from '../../../shared/dashboard/default-dashboard-template.const';
import { DEFAULT_CARD_TEMPLATE } from '../../../shared/identity-card/default-template.const';
import { FicheDataService } from '../../../shared/identity-card/fiche-data.service';
import { CardElement, CardTemplate } from '../../../shared/identity-card/identity-card-template.model';
import { DEFAULT_RAPPORT_TEMPLATE } from '../../../shared/rapport/default-rapport-template.const';
import {
  LIBELLE_METHODE, MethodeDuRapport, SECTIONS_MAX, kindsDuPlan,
} from '../../../shared/rapport/rapport-rendu';
import {
  CHAMPS_CLASSE, CHAMPS_INDICATEUR, CLASSES_MAX, CLASSES_MIN, CroisementRapport,
  FICHES_DEFAUT, FICHES_MAX, METHODES_CROISEMENT, PARTIES_SYNTHESE, PIRES_MAX,
  PLACEHOLDERS_RAPPORT, PartieSynthese, RapportParc, SectionRapport, TYPES_SECTION,
  TypeDeSection,
} from '../../../shared/rapport/rapport-template.model';

/** Libellé de chaque type de section, dans la liste et dans l'en-tête. */
const LIBELLE_TYPE: Record<string, string> = {
  texte: 'Texte',
  synthese: 'Synthèse du croisement',
  chapitre: 'Chapitre de graphiques',
  modules: 'Blocs de module',
  fiches: "Cartes d'identité des bâtiments critiques",
};

/** Ce que chaque partie d'une synthèse montre, pour cocher sans deviner. */
const LIBELLE_PARTIE: Record<string, string> = {
  classement: 'Le classement des plus critiques — répond à « lesquels »',
  classes: 'Les familles de profils — répond à « pourquoi pas les mêmes raisons »',
  non_analysables: 'Ce qui a été écarté, compté et nommé',
};

/**
 * Le croisement d'un plan neuf : celui du plan livré. L'objet de repli n'est
 * jamais atteint — le plan livré en porte un —, mais le type l'exige, et
 * l'annotation donne aux littéraux leur type étroit.
 */
const CROISEMENT_PAR_DEFAUT: CroisementRapport =
  DEFAULT_RAPPORT_TEMPLATE.croisement ?? {
    kind_id: -1, methode: 'auto', classes: null, completude_min: 0.6, pires: FICHES_DEFAUT,
  };

/** Forme d'identifiant que l'export sait viser : miroir de `_ID_CONSEILLE` du gardien. */
const ANCRE_VALIDE = /^[A-Za-z0-9_-]+$/;

/**
 * Cinquième bloc d'Admin → Paramétrer le groupe : **le plan de rapport de parc**
 * (`usergroup.rapporttemplate`).
 *
 * Il existe pour une raison précise, écrite au § 14 du document 11 : jusqu'ici,
 * modifier un plan demandait de POSTer du JSON sur
 * `/v1/groupsetrapporttemplate`. Un réglage qui n'est accessible qu'à qui sait
 * composer une requête n'est pas un réglage.
 *
 * **Ce qui ne se règle pas ici, et ce n'est pas un oubli** (§ 11) : les
 * indicateurs analysés par méthode (`kind_parameters`) et la forme de chaque
 * graphique vivent dans le bloc « Tableau de bord ». Un plan ne définit aucun
 * graphique — il **cite** les éléments du `globaltemplate` par identifiant et il
 * ordonne. Les régler une seconde fois ici donnerait deux sources pour une même
 * forme, et c'est ainsi qu'un rapport finit par ne pas ressembler à l'analyse
 * qu'il prolonge. Un bouton y conduit plutôt que de les redoubler.
 *
 * **Quatre choix de forme, et chacun répond à une faute qu'on peut nommer :**
 *
 * 1. **les éléments citables viennent du tableau de bord ENREGISTRÉ**, non de
 *    celui qu'affiche le bloc 2. C'est sur l'enregistré que le serveur valide le
 *    plan (`group_catalogue.elements_du_tableau`) : proposer un élément ajouté
 *    mais non enregistré ferait composer un plan que l'enregistrement refuse.
 *    Un bouton « relire » est là pour l'enchaînement « j'enregistre le bloc 2,
 *    puis je cite son nouvel élément » ;
 * 2. **les éléments d'un chapitre sont une liste ordonnée**, et non des cases à
 *    cocher : l'ordre des éléments est l'ordre où le chapitre les montre. Des
 *    cases le perdraient ;
 * 3. **les éléments écartés des fiches se cochent**, ils ne se tapent pas. Le
 *    gardien du serveur ne peut pas les vérifier — il ne connaît que les
 *    éléments du tableau de bord, jamais ceux de la carte d'identité —, si bien
 *    qu'un identifiant mal recopié écarterait zéro élément **en silence**
 *    (`rapport-rendu.gabaritDeFiche` le dit, mais au rendu, donc trop tard) ;
 * 4. **le vocabulaire des placeholders est écrit depuis les constantes du
 *    modèle**, jamais retapé. C'est la seule liste admise, le gardien refuse
 *    tout le reste, et une aide qui divergerait serait un piège.
 *
 * **Et un échappement assumé** : le plan reste visible et modifiable en JSON, en
 * bas du bloc. Cela semble contredire la raison d'être du bloc ; c'est l'inverse.
 * C'est par là qu'un plan proposé par l'assistant « Rapport de parc » sur la page
 * d'analyse se **reprend** — il y est appliqué sans être enregistré, et seul un
 * administrateur peut l'enregistrer, ici. Sans cet échappement, la proposition
 * d'un agent devrait être resaisie à la main, ce qui reviendrait à ne pas en
 * avoir.
 *
 * Les avertissements du gardien sont affichés après enregistrement : le seul
 * garde-fou contre un chiffre écrit à la main dans un texte en est un.
 */
@Component({
  standalone: true,
  selector: 'app-rapport-settings',
  imports: [CommonModule, FormsModule],
  template: `
    <section class="rps">
      <header class="rps-entete">
        <h3>Plan du rapport de parc</h3>
        <div class="rps-actions">
          <button type="button" (click)="enregistrer()"
                  [disabled]="enregistrement || groupId < 0">
            {{ enregistrement ? 'Enregistrement…' : 'Enregistrer' }}
          </button>
          <button type="button" (click)="revenirAuDefaut()">Reprendre le plan livré</button>
          <button type="button" (click)="retirerLePlan()"
                  [disabled]="enregistrement || groupId < 0">
            Effacer le plan enregistré
          </button>
          <span class="rps-ok" *ngIf="succes">Enregistré</span>
          <span class="rps-ko" *ngIf="erreur">{{ erreur }}</span>
        </div>
      </header>

      <p class="rps-aide">
        Le rapport de parc se produit depuis la page d'analyse, en un seul appel
        dont tous les chiffres portent la même date. Ce plan dit ce qu'il
        contient, dans quel ordre, et avec quels textes. <strong>Il ne définit
        aucun graphique</strong> : il cite les éléments du tableau de bord
        (bloc 2) par leur identifiant.
      </p>

      <ul class="rps-details" *ngIf="details.length">
        <li *ngFor="let d of details">{{ d }}</li>
      </ul>
      <ul class="rps-avertissements" *ngIf="avertissements.length">
        <li *ngFor="let a of avertissements">{{ a }}</li>
      </ul>

      <!-- ── Couverture, sommaire, pied ──────────────────────────────────── -->
      <fieldset>
        <legend>Couverture, sommaire et pied de page</legend>

        <label class="rps-ligne">
          <input type="checkbox" [checked]="!!plan.couverture"
                 (change)="basculerCouverture($event)">
          Une page de couverture
        </label>
        <ng-container *ngIf="plan.couverture as couverture">
          <label class="rps-ligne">
            Titre
            <input type="text" [(ngModel)]="couverture.titre">
          </label>
          <p class="rps-ko" *ngIf="!couverture.titre">
            Obligatoire dès qu'une couverture est demandée : le serveur refuse un
            titre vide.
          </p>
          <label class="rps-ligne">
            Sous-titre
            <input type="text" [ngModel]="couverture.sous_titre || ''"
                   (ngModelChange)="majSousTitre($event)">
          </label>
        </ng-container>

        <label class="rps-ligne">
          <input type="checkbox" [checked]="plan.sommaire !== false"
                 (change)="basculerSommaire($event)">
          Un sommaire, bâti depuis les titres de sections
        </label>

        <label class="rps-ligne">
          Pied de page
          <input type="text" [ngModel]="plan.pied || ''" (ngModelChange)="majPied($event)">
        </label>
        <p class="rps-aide">
          C'est là que vit la date de l'instantané :
          <code>{{ exemplePied }}</code>
        </p>
      </fieldset>

      <!-- ── Le vocabulaire des placeholders ─────────────────────────────── -->
      <fieldset>
        <legend>Les valeurs qu'un texte peut citer</legend>
        <p class="rps-aide">
          <strong>Un plan ne porte aucun chiffre.</strong> Les valeurs arrivent
          par des placeholders résolus au rendu, sur l'instantané du moment :
          c'est ce qui permet de reproduire le même plan le mois suivant sans
          qu'une phrase mente. Le serveur <em>refuse</em> un placeholder hors de
          cette liste, et <em>avertit</em> sur un nombre écrit hors placeholder.
        </p>
        <ul class="rps-vocabulaire">
          <li>
            À nom fixe :
            <code *ngFor="let nom of placeholdersFixes">{{ nom }}</code>
          </li>
          <li>
            Une classe du croisement : <code>{{ exempleClasse }}</code> — champs :
            {{ champsDeClasse }}
          </li>
          <li>
            Un indicateur, par son nom d'affichage :
            <code>{{ exempleIndicateur }}</code> — champs : {{ champsDIndicateur }}
          </li>
          <li>
            <code>{{ exempleMethode }}</code> n'est admis que dans un chapitre
            portant sur <strong>une</strong> méthode — « chaque », ou une méthode
            précise. Ailleurs il laisserait un trou, et c'est un refus.
          </li>
        </ul>
      </fieldset>

      <!-- ── Méthodes ayant un chapitre ──────────────────────────────────── -->
      <fieldset>
        <legend>Méthodes parcourues par un chapitre répété</legend>
        <p class="rps-aide">
          Un chapitre réglé sur « chaque méthode » est répété une fois par
          méthode cochée ici. Toutes cochées : le plan n'en nomme aucune et suit
          <strong>les méthodes du parc</strong>, dans l'ordre que rend le serveur
          — c'est le défaut, et c'est ce que le plan livré emploie, de sorte
          qu'une méthode ajoutée au parc gagne son chapitre sans retoucher le
          plan.
        </p>
        <div class="rps-cases" *ngIf="methodes.length">
          <label *ngFor="let m of methodes">
            <input type="checkbox" [checked]="methodeRetenue(m.kind_id)"
                   (change)="basculerMethode(m.kind_id, $event)">
            <span>{{ m.nom }}</span>
          </label>
        </div>
        <p class="rps-aide" *ngIf="!methodes.length">
          Aucune méthode de calcul n'est attachée à ce parc : un chapitre répété
          ne rendrait rien.
        </p>
        <p class="rps-aide">
          Ce plan demandera au plus <strong>{{ chapitresDemandes }}</strong>
          chapitre(s) à l'instantané, pour un plafond de {{ sectionsMax }}.
        </p>
        <p class="rps-avertissements" *ngIf="chapitresDemandes > sectionsMax">
          Au-delà du plafond, les derniers chapitres ne sont pas calculés et
          écrivent qu'ils n'ont pas de données. Restreignez les méthodes cochées.
        </p>
      </fieldset>

      <!-- ── Les sections, dans l'ordre ──────────────────────────────────── -->
      <fieldset>
        <legend>Sections du rapport, dans l'ordre</legend>
        <p class="rps-aide">
          L'ordre de cette liste est l'ordre du document. L'identifiant d'une
          section est son ancre : le sommaire et l'export la visent par lui, et
          seuls les lettres, chiffres, tiret et souligné sont admis.
        </p>

        <ol class="rps-sections">
          <li class="rps-section" *ngFor="let s of plan.sections; let i = index">
            <header class="rps-section-entete">
              <span class="rps-rang">{{ i + 1 }}</span>
              <strong>{{ libelleType(s.type) }}</strong>
              <span class="rps-pousse"></span>
              <button type="button" (click)="monter(i)" [disabled]="i === 0"
                      title="Monter cette section">↑</button>
              <button type="button" (click)="descendre(i)"
                      [disabled]="i === plan.sections.length - 1"
                      title="Descendre cette section">↓</button>
              <button type="button" (click)="retirerSection(i)">Retirer</button>
            </header>

            <div class="rps-grille">
              <label>
                Identifiant
                <input type="text" [(ngModel)]="s.id">
              </label>
              <label>
                Titre
                <input type="text" [ngModel]="s.titre || ''"
                       (ngModelChange)="majTitre(s, $event)">
              </label>
            </div>
            <p class="rps-ko" *ngIf="problemeDIdentifiant(s, i)">
              {{ problemeDIdentifiant(s, i) }}
            </p>

            <!-- Texte -->
            <ng-container *ngIf="s.type === 'texte'">
              <label class="rps-bloc">
                <span class="rps-etiquette">
                  Contenu — HTML admis, placeholders admis
                </span>
                <textarea rows="6" class="rps-contenu" [ngModel]="contenuDe(s)"
                          (ngModelChange)="majContenu(s, $event)"></textarea>
              </label>
            </ng-container>

            <!-- Synthèse -->
            <ng-container *ngIf="s.type === 'synthese'">
              <div class="rps-cases rps-cases--colonne">
                <label *ngFor="let p of partiesDeSynthese">
                  <input type="checkbox" [checked]="montre(s, p)"
                         (change)="basculerPartie(s, p, $event)">
                  <span>{{ libellePartie(p) }}</span>
                </label>
              </div>
              <p class="rps-avertissements" *ngIf="!plan.croisement">
                Ce plan ne demande aucun croisement : il n'y aurait ni familles
                ni classement à montrer.
              </p>
            </ng-container>

            <!-- Chapitre : la méthode, puis les éléments -->
            <ng-container *ngIf="s.type === 'chapitre'">
              <label class="rps-ligne">
                Méthode du chapitre
                <select [ngModel]="kindDuChapitre(s)" (ngModelChange)="majKind(s, $event)">
                  <option value="-1">Toutes les méthodes — les indicateurs finaux</option>
                  <option value="chaque">Chaque méthode — un chapitre par méthode</option>
                  <option *ngFor="let m of methodes" [value]="m.kind_id">{{ m.nom }}</option>
                </select>
              </label>
              <p class="rps-aide" *ngIf="kindDuChapitre(s) === 'chaque'">
                Répété sur : {{ methodesParcourues }}
              </p>
            </ng-container>

            <!-- Les éléments cités, ordonnés : chapitre et blocs de module -->
            <ng-container *ngIf="s.type === 'chapitre' || s.type === 'modules'">
              <div class="rps-bloc">
                <span class="rps-etiquette">
                  Éléments cités, dans l'ordre où la section les montre
                </span>
                <ol class="rps-elements">
                  <li *ngFor="let id of elementsDe(s); let rang = index">
                    <code>{{ id }}</code>
                    <em>{{ etatDeLElement(s, id) }}</em>
                    <span class="rps-pousse"></span>
                    <button type="button" (click)="monterElement(s, rang)"
                            [disabled]="rang === 0" title="Monter">↑</button>
                    <button type="button" (click)="descendreElement(s, rang)"
                            [disabled]="rang === elementsDe(s).length - 1"
                            title="Descendre">↓</button>
                    <button type="button" (click)="retirerElement(s, rang)">retirer</button>
                  </li>
                </ol>
                <p class="rps-avertissements" *ngIf="!elementsDe(s).length">
                  Aucun élément : cette section n'affichera rien.
                </p>
                <select (change)="ajouterElement(s, $event)">
                  <option value="">— ajouter un élément —</option>
                  <ng-container *ngFor="let el of candidats(s)">
                    <option *ngIf="!estCite(s, el.id)" [value]="el.id">
                      {{ el.id }} — {{ el.type }}
                    </option>
                  </ng-container>
                </select>
              </div>
            </ng-container>

            <!-- Fiches -->
            <ng-container *ngIf="s.type === 'fiches'">
              <label class="rps-ligne">
                Bâtiments
                <select [ngModel]="sourceDe(s)" (ngModelChange)="majSource(s, $event)">
                  <option value="pires">Le haut du classement du croisement</option>
                  <option value="liste">Une liste de bâtiments</option>
                </select>
              </label>
              <label class="rps-ligne" *ngIf="sourceDe(s) === 'liste'">
                Identifiants, séparés par des virgules
                <input type="text" [value]="batimentsDe(s)"
                       (change)="majBatiments(s, $event)">
              </label>
              <p class="rps-aide">
                Le nombre de fiches reproduites se règle plus bas, par
                « Bâtiments critiques ».
              </p>
            </ng-container>
          </li>
        </ol>

        <p class="rps-avertissements" *ngIf="!plan.sections.length">
          Aucune section : le rapport serait vide.
        </p>

        <div class="rps-ligne">
          <select [(ngModel)]="typeAAjouter">
            <option *ngFor="let t of typesDeSection" [value]="t">{{ libelleType(t) }}</option>
          </select>
          <button type="button" (click)="ajouterSection()">Ajouter une section</button>
        </div>
      </fieldset>

      <!-- ── Le croisement ───────────────────────────────────────────────── -->
      <fieldset>
        <legend>Croisement automatique et classement</legend>
        <label class="rps-ligne">
          <input type="checkbox" [checked]="!!plan.croisement"
                 (change)="basculerCroisement($event)">
          Calculer un croisement
        </label>
        <p class="rps-aide">
          Le croisement répond à deux questions différentes : le
          <strong>classement</strong> dit « lesquels », les
          <strong>familles</strong> disent « pourquoi pas les mêmes raisons ».
          Une section « synthèse » et une section « fiches » en vivent toutes deux.
        </p>

        <ng-container *ngIf="plan.croisement as croisement">
          <label class="rps-ligne">
            Indicateurs croisés
            <select [ngModel]="kindCroise" (ngModelChange)="majKindCroise($event)">
              <option value="-1">Toutes les méthodes — l'indicateur final de chacune</option>
              <option *ngFor="let m of methodes" [value]="m.kind_id">{{ m.nom }}</option>
            </select>
          </label>
          <p class="rps-aide">
            <strong>La liste des indicateurs ne se règle pas ici</strong> : c'est
            la liste blanche de cette méthode dans le bloc « Tableau de bord »
            (<code>kind_parameters</code>) que le croisement emploie. Sans cela,
            un administrateur qui a restreint la vue « toutes méthodes » à cinq
            indicateurs verrait le classement en employer treize.
            <button type="button" (click)="allerAuBloc.emit('tableau')">
              Aller au tableau de bord
            </button>
          </p>

          <label class="rps-ligne">
            Méthode de regroupement
            <select [(ngModel)]="croisement.methode">
              <option *ngFor="let m of methodesDeRegroupement" [value]="m">
                {{ libelleRegroupement(m) }}
              </option>
            </select>
          </label>
          <p class="rps-aide">
            « Automatique » choisit selon l'effectif : Ward en dessous de 2 000
            bâtiments parce qu'il est déterministe, k-moyennes à graine fixe
            au-delà parce que la matrice des distances de Ward ne tiendrait plus
            en mémoire.
          </p>

          <label class="rps-ligne">
            Nombre de familles
            <select [ngModel]="classesChoisies" (ngModelChange)="majClasses($event)">
              <option value="">Laisser le serveur choisir la meilleure silhouette</option>
              <option *ngFor="let n of nombresDeClasses" [value]="n">{{ n }}</option>
            </select>
          </label>

          <label class="rps-ligne">
            Seuil de complétude (%)
            <input type="number" min="0" max="100" step="5" class="rps-nombre"
                   [ngModel]="seuilDeCompletude" (ngModelChange)="majCompletude($event)">
          </label>
          <p class="rps-aide">
            En dessous, un bâtiment ne participe pas au croisement et est
            <strong>compté à part</strong>, jamais rangé dans les bons : un
            classement qui retiendrait les bâtiments les moins remplis les
            placerait en tête.
          </p>

          <label class="rps-ligne">
            Taille du classement
            <input type="number" min="0" [attr.max]="maxPires" step="1" class="rps-nombre"
                   [ngModel]="croisement.pires" (ngModelChange)="majPires($event)">
          </label>
        </ng-container>
      </fieldset>

      <!-- ── Les fiches ──────────────────────────────────────────────────── -->
      <fieldset>
        <legend>Bâtiments critiques : les cartes d'identité du document</legend>
        <label class="rps-ligne">
          <input type="checkbox" [checked]="!!plan.fiches" (change)="basculerFiches($event)">
          Régler les fiches
        </label>

        <ng-container *ngIf="plan.fiches as fiches">
          <label class="rps-ligne">
            Nombre de fiches reproduites
            <input type="number" min="0" [attr.max]="maxFiches" step="1" class="rps-nombre"
                   [ngModel]="fiches.nombre" (ngModelChange)="majNombreDeFiches($event)">
          </label>
          <p class="rps-aide">
            Chaque fiche coûte quatre lectures et un appariement de jumeau :
            au-delà de {{ fichesMax }}, le serveur refuse le plan plutôt que de
            laisser un export mettre des minutes sans le dire.
          </p>

          <label class="rps-ligne">
            Gabarit employé
            <select [ngModel]="fiches.gabarit" (ngModelChange)="majGabarit($event)">
              <option value="groupe">La carte d'identité de ce groupe (bloc 1)</option>
              <option value="defaut">Le gabarit livré avec l'application</option>
            </select>
          </label>

          <div class="rps-bloc">
            <span class="rps-etiquette">
              Éléments de la carte d'identité à ne pas reproduire
            </span>
            <p class="rps-aide">
              Les vues 3D, typiquement : une scène three.js par fiche pèse lourd
              à l'export. Écarter ici <strong>ne touche pas</strong> au gabarit du
              groupe. Liste lue sur {{ origineDuGabarit }}.
            </p>
            <div class="rps-cases rps-cases--colonne" *ngIf="elementsDeFiche.length">
              <label *ngFor="let el of elementsDeFiche">
                <input type="checkbox" [checked]="estExclu(el.id)"
                       (change)="basculerExclusion(el.id, $event)">
                <span>{{ el.id }} — {{ el.type }}</span>
              </label>
            </div>
            <p class="rps-aide" *ngIf="!elementsDeFiche.length">
              Le gabarit de carte d'identité n'a pas encore été lu.
            </p>
            <ul class="rps-avertissements" *ngIf="exclusionsInconnues.length">
              <li>
                Ce plan écarte des éléments absents du gabarit lu
                ({{ exclusionsInconnues.join(', ') }}) : ils ne retirent rien. Le
                serveur ne peut pas le vérifier — il ne connaît que les éléments du
                tableau de bord.
                <button type="button" (click)="purgerLesExclusions()">Les retirer</button>
              </li>
            </ul>
          </div>
        </ng-container>
      </fieldset>

      <!-- ── Les éléments citables ───────────────────────────────────────── -->
      <fieldset>
        <legend>Éléments citables du tableau de bord</legend>
        <p class="rps-aide">
          Ceux du tableau de bord <strong>enregistré</strong> de ce groupe :
          c'est sur lui que le serveur valide le plan. Si vous venez
          d'enregistrer le bloc 2, relisez-les.
          <button type="button" (click)="chargerLesElements()">Relire</button>
        </p>
        <p class="rps-aide" *ngIf="!elementsDuGroupe">
          Ce groupe n'a pas de tableau de bord enregistré : la liste ci-dessous
          est celle du tableau de bord <strong>livré</strong>, que la page
          d'analyse affiche en attendant. Le serveur ne la connaît pas et ne
          refusera donc aucun identifiant — mais un identifiant mal recopié ne
          serait jamais dessiné.
        </p>
        <ul class="rps-liste-elements">
          <li *ngFor="let el of elementsGraphiques">
            <code>{{ el.id }}</code> — {{ el.type }} <em>graphique</em>
          </li>
          <li *ngFor="let el of elementsDeModule">
            <code>{{ el.id }}</code> — {{ el.type }} <em>bloc de module</em>
          </li>
        </ul>
        <p class="rps-aide">
          Les blocs de module lisent les tables des modules métier, pas les
          indicateurs d'une méthode : ils n'ont pas de version « par méthode » et
          appartiennent à une section « Blocs de module ».
        </p>
      </fieldset>

      <!-- ── Le plan en JSON ─────────────────────────────────────────────── -->
      <fieldset>
        <legend>Le plan en JSON</legend>
        <p class="rps-aide">
          Pour <strong>reprendre un plan proposé par l'assistant</strong> sur la
          page d'analyse — il y est appliqué sans être enregistré, et c'est ici
          qu'il s'enregistre —, pour archiver un plan, ou pour le porter d'un
          groupe à l'autre.
        </p>
        <textarea rows="10" class="rps-json" [(ngModel)]="json"></textarea>
        <div class="rps-ligne">
          <button type="button" (click)="rafraichirJson()">
            Y mettre le plan du formulaire
          </button>
          <button type="button" (click)="reprendreLeJson()">
            Reprendre ce JSON dans le formulaire
          </button>
          <span class="rps-ko" *ngIf="jsonErreur">{{ jsonErreur }}</span>
        </div>
        <p class="rps-aide">
          Reprendre ne l'enregistre pas : le formulaire se remplit, vous jugez,
          puis vous enregistrez.
        </p>
      </fieldset>
    </section>
  `,
  styles: [`
    .rps { border-top: 2px solid #d8dde3; margin-top: 24px; padding-top: 16px; }
    .rps-entete { display: flex; justify-content: space-between; align-items: center; gap: 12px;
                  flex-wrap: wrap; }
    .rps-entete h3 { margin: 0; font-size: 16px; }
    .rps-actions { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .rps-ok { color: #1e7b34; font-size: 12px; }
    .rps-ko { color: #b02020; font-size: 12px; }
    .rps-aide { font-size: 12px; color: #5b6770; margin: 8px 0; }
    .rps-details { margin: 8px 0; padding-left: 18px; color: #b02020; font-size: 12px; }
    .rps-avertissements { margin: 8px 0; padding-left: 18px; color: #8a6d00; font-size: 12px; }
    .rps fieldset { border: 1px solid #e3e7eb; border-radius: 6px; margin: 12px 0;
                    padding: 10px 12px; }
    .rps legend { font-size: 13px; font-weight: 600; padding: 0 4px; }
    .rps-ligne { display: flex; align-items: center; gap: 8px; margin: 6px 0; font-size: 13px;
                 flex-wrap: wrap; }
    .rps-ligne input[type=text], .rps-ligne select { flex: 1 1 220px; }
    .rps-nombre { width: 110px; flex: 0 0 auto; }
    .rps-bloc { margin: 8px 0; display: block; }
    .rps-etiquette { display: block; font-size: 13px; font-weight: 600; margin-bottom: 4px; }
    .rps-contenu, .rps-json { width: 100%; box-sizing: border-box;
                              font-family: monospace; font-size: 12px; }
    .rps-cases { display: flex; flex-wrap: wrap; gap: 4px 16px; font-size: 13px; }
    .rps-cases--colonne { flex-direction: column; gap: 2px; }
    .rps-cases label { display: flex; align-items: center; gap: 6px; }
    .rps-vocabulaire { font-size: 12px; color: #5b6770; padding-left: 18px; }
    .rps-vocabulaire code { margin-right: 6px; }
    .rps-sections { list-style: none; padding: 0; margin: 0; }
    .rps-section { border: 1px solid #eceff2; border-radius: 6px; padding: 8px 10px; margin: 8px 0;
                   background: #fbfcfd; }
    .rps-section-entete { display: flex; align-items: center; gap: 8px; font-size: 13px; }
    .rps-rang { display: inline-flex; align-items: center; justify-content: center;
                width: 20px; height: 20px; border-radius: 50%; background: #d8dde3;
                font-size: 11px; font-weight: 600; }
    .rps-pousse { flex: 1 1 auto; }
    .rps-grille { display: flex; gap: 12px; flex-wrap: wrap; margin-top: 6px; }
    .rps-grille label { display: flex; flex-direction: column; gap: 2px; font-size: 12px;
                        flex: 1 1 200px; }
    .rps-elements { list-style: none; padding: 0; margin: 4px 0; }
    .rps-elements li { display: flex; align-items: center; gap: 8px; font-size: 12px;
                       padding: 2px 0; }
    .rps-elements em, .rps-liste-elements em { font-style: normal; color: #8a6d00; font-size: 11px; }
    .rps-liste-elements { font-size: 12px; padding-left: 18px; color: #5b6770; }
  `]
})
export class RapportSettingsComponent implements OnChanges {

  /** Groupe dont on paramètre le plan. -1 : rien à charger. */
  @Input() groupId = -1;

  /**
   * Les méthodes du parc, telles que le sélecteur de la page les a filtrées.
   *
   * Reçues et non redemandées : le sélecteur les a déjà filtrées sur le
   * `calculation` du parc, avec la convention du serveur (liste vide = toutes
   * les méthodes). Deux sources pour une même liste, et le plan finit par citer
   * une méthode que le parc n'emploie pas — ce que le gardien refuse.
   */
  @Input() methodes: MethodeDuRapport[] = [];

  /** Pour renvoyer vers un autre bloc de la page : la liste blanche vit là-bas. */
  @Output() allerAuBloc = new EventEmitter<string>();

  plan: RapportParc = this.copier(DEFAULT_RAPPORT_TEMPLATE);

  /** Les éléments du tableau de bord, répartis par famille — listes stables. */
  elementsGraphiques: DashboardElement[] = [];
  elementsDeModule: DashboardElement[] = [];
  /** Vrai quand les deux listes viennent du `globaltemplate` enregistré du groupe. */
  elementsDuGroupe = false;

  /** Les éléments du gabarit de carte d'identité que les fiches emploieront. */
  elementsDeFiche: CardElement[] = [];
  origineDuGabarit = 'le gabarit livré';

  typeAAjouter: TypeDeSection = 'texte';

  json = '';
  jsonErreur = '';

  enregistrement = false;
  succes = false;
  erreur = '';
  details: string[] = [];
  avertissements: string[] = [];

  // Les constantes, exposées au gabarit plutôt que recopiées dedans. En
  // tableaux modifiables : `ngFor` ne sait pas itérer un tuple en lecture seule.
  readonly placeholdersFixes = PLACEHOLDERS_RAPPORT.map(nom => `{{${nom}}}`);
  readonly champsDeClasse = CHAMPS_CLASSE.join(', ');
  readonly champsDIndicateur = CHAMPS_INDICATEUR.join(', ');
  readonly partiesDeSynthese: PartieSynthese[] = [...PARTIES_SYNTHESE];
  readonly typesDeSection: TypeDeSection[] = [...TYPES_SECTION];
  readonly methodesDeRegroupement: string[] = [...METHODES_CROISEMENT];
  readonly nombresDeClasses = Array.from(
    { length: CLASSES_MAX - CLASSES_MIN + 1 }, (_valeur, rang) => CLASSES_MIN + rang);
  readonly piresMax = PIRES_MAX;
  readonly fichesMax = FICHES_MAX;
  readonly sectionsMax = SECTIONS_MAX;
  /** Les mêmes plafonds en texte : un attribut HTML n'est pas un nombre. */
  readonly maxPires = String(PIRES_MAX);
  readonly maxFiches = String(FICHES_MAX);

  /**
   * Les quatre exemples de placeholders, portés par des champs et non interpolés
   * dans le gabarit : `{{ '{{nom}}' }}` casse l'analyseur d'Angular, qui ferme
   * l'interpolation sur le premier `}}` rencontré — celui de la chaîne. Même
   * piège, même parade que dans `map-page-settings`.
   */
  readonly exempleClasse = '{{classe:3.distinctifs}}';
  readonly exempleIndicateur = '{{indicateur:NOTE globale Enveloppe.moyenne}}';
  readonly exempleMethode = '{{methode.nom}}';
  readonly exemplePied = 'Parc de {{parc.effectif}} bâtiments — instantané du {{parc.date}}';

  /** Rendu à la place d'une liste absente : la MÊME instance, toujours. */
  private readonly aucunElement: string[] = [];

  constructor(
    private ficheData: FicheDataService,
    private groupService: GroupService,
  ) {}

  ngOnChanges(changements: SimpleChanges): void {
    if (changements['groupId'] && this.groupId >= 0) {
      this.charger();
      this.chargerLesElements();
    }
  }

  // ── Chargement et enregistrement ─────────────────────────────────────────

  private charger(): void {
    this.reinitialiserMessages();
    this.groupService.getRapportTemplate(this.groupId).subscribe({
      next: (reponse) => this.poserLePlan(this.lire(reponse?.rapporttemplate ?? null)),
      error: () => {
        this.poserLePlan(this.copier(DEFAULT_RAPPORT_TEMPLATE));
        this.erreur = "Le plan de rapport n'a pas pu être lu ; le plan livré est affiché";
      }
    });
  }

  /**
   * Pose un plan dans le formulaire, et relit le gabarit de fiche **après**.
   *
   * Dans cet ordre, et pas avant : la liste des éléments écartables dépend de
   * `fiches.gabarit`, que ce plan-ci vient seulement de fixer. La lire plus tôt
   * proposerait les éléments du plan précédent.
   */
  private poserLePlan(plan: RapportParc): void {
    this.plan = plan;
    this.rafraichirJson();
    this.chargerLeGabaritDeFiche();
  }

  /**
   * Les éléments citables : ceux du tableau de bord **enregistré**.
   *
   * Pas ceux qu'affiche le bloc 2 : c'est l'enregistré que le serveur relit pour
   * valider le plan (`group_catalogue.elements_du_tableau`), et proposer un
   * élément ajouté mais non enregistré ferait composer un plan refusé.
   *
   * Aucun template enregistré : le groupe affiche quand même un tableau de bord,
   * celui livré, dont le serveur ne connaît pas les identifiants — il se taira
   * donc. On propose cette liste-là, et on dit que c'est elle.
   */
  chargerLesElements(): void {
    if (this.groupId < 0) return;
    this.groupService.getGlobalTemplate(this.groupId).subscribe({
      next: (reponse) => this.repartir(this.lireTableau(reponse?.globaltemplate ?? null)),
      error: () => this.repartir(null),
    });
  }

  private lireTableau(brut: string | null): DashboardTemplate | null {
    if (!brut) return null;
    try {
      const objet: unknown = JSON.parse(brut);
      const elements = (objet as DashboardTemplate | null)?.elements;
      return Array.isArray(elements) ? (objet as DashboardTemplate) : null;
    } catch {
      return null;
    }
  }

  private repartir(template: DashboardTemplate | null): void {
    this.elementsDuGroupe = !!template;
    const elements = (template ?? DEFAULT_DASHBOARD_TEMPLATE).elements ?? [];
    this.elementsGraphiques = elements.filter(el => !estElementDeModule(el));
    this.elementsDeModule = elements.filter(el => estElementDeModule(el));
  }

  /**
   * Le gabarit de carte d'identité dont les exclusions se cochent.
   *
   * Lu par la **même** règle que le rapport (`FicheDataService.gabaritDuGroupe`,
   * puis le choix `fiches.gabarit`) : la liste proposée est donc celle du gabarit
   * que les fiches emploieront réellement. Une liste tirée d'ailleurs ferait
   * cocher des éléments qui n'écarteraient rien, ce qui est exactement la faute
   * que ces cases à cocher existent pour empêcher.
   */
  private chargerLeGabaritDeFiche(): void {
    if (this.groupId < 0 || this.plan.fiches?.gabarit === 'defaut') {
      this.poserLeGabarit(null, 'le gabarit livré');
      return;
    }
    this.ficheData.gabaritDuGroupe(this.groupId).then(lu => {
      this.poserLeGabarit(
        lu.origine === 'groupe' ? lu.template : null,
        lu.origine === 'groupe' ? 'le gabarit de ce groupe' : 'le gabarit livré',
      );
    }).catch(() => this.poserLeGabarit(null, 'le gabarit livré'));
  }

  private poserLeGabarit(carte: CardTemplate | null, origine: string): void {
    this.origineDuGabarit = origine;
    this.elementsDeFiche = (carte ?? DEFAULT_CARD_TEMPLATE).elements ?? [];
  }

  enregistrer(): void {
    if (this.groupId < 0 || this.enregistrement) return;
    this.enregistrement = true;
    this.reinitialiserMessages();

    this.groupService.setRapportTemplate(this.groupId, this.plan).subscribe({
      next: (reponse) => {
        this.enregistrement = false;
        this.succes = true;
        // Le gardien avertit sur un nombre écrit hors placeholder : c'est le
        // seul garde-fou contre un chiffre qui ne sera jamais recalculé. Le
        // jeter apprendrait à l'ignorer.
        this.avertissements = reponse?.avertissements ?? [];
        this.rafraichirJson();
        setTimeout(() => { this.succes = false; }, 3000);
      },
      error: (err: any) => {
        this.enregistrement = false;
        this.erreur = err?.error?.error ?? "Le plan n'a pas pu être enregistré";
        // Le gardien nomme le chemin de chaque fautif (`$.sections[2].id`) :
        // ces messages sont la seule chose qui permette de corriger.
        this.details = err?.error?.details ?? [];
      }
    });
  }

  revenirAuDefaut(): void {
    if (!confirm('Remplacer le plan affiché par celui livré avec l\'application ?\n\n'
        + 'Rien n\'est enregistré avant que vous ne cliquiez sur « Enregistrer ».')) return;
    this.poserLePlan(this.copier(DEFAULT_RAPPORT_TEMPLATE));
    this.reinitialiserMessages();
  }

  /**
   * Efface le plan enregistré : le groupe retombe sur le plan livré.
   *
   * Distinct de « Reprendre le plan livré », qui remplit le formulaire sans rien
   * écrire. Ici la colonne devient nulle, et un plan livré qui évoluerait avec
   * l'application profiterait au groupe — ce qu'une copie enregistrée ne ferait
   * pas.
   */
  retirerLePlan(): void {
    if (this.groupId < 0 || this.enregistrement) return;
    if (!confirm('Effacer le plan enregistré de ce groupe ?\n\n'
        + 'Le rapport suivra alors le plan livré avec l\'application.')) return;
    this.enregistrement = true;
    this.reinitialiserMessages();
    this.groupService.setRapportTemplate(this.groupId, null).subscribe({
      next: () => {
        this.enregistrement = false;
        this.succes = true;
        this.poserLePlan(this.copier(DEFAULT_RAPPORT_TEMPLATE));
        setTimeout(() => { this.succes = false; }, 3000);
      },
      error: (err: any) => {
        this.enregistrement = false;
        this.erreur = err?.error?.error ?? "Le plan n'a pas pu être effacé";
      }
    });
  }

  // ── Enveloppe ────────────────────────────────────────────────────────────

  basculerCouverture(evenement: Event): void {
    if ((evenement.target as HTMLInputElement).checked) {
      this.plan.couverture = { titre: "Rapport d'analyse du parc" };
    } else {
      delete this.plan.couverture;
    }
  }

  majSousTitre(valeur: string): void {
    if (!this.plan.couverture) return;
    if (valeur) { this.plan.couverture.sous_titre = valeur; }
    else { delete this.plan.couverture.sous_titre; }
  }

  basculerSommaire(evenement: Event): void {
    this.plan.sommaire = (evenement.target as HTMLInputElement).checked;
  }

  majPied(valeur: string): void {
    if (valeur) { this.plan.pied = valeur; } else { delete this.plan.pied; }
  }

  // ── Méthodes parcourues ──────────────────────────────────────────────────

  /**
   * Aucune case cochée vaut « toutes les méthodes du parc » : c'est la
   * convention du plan (`chapitres_par_methode` absent), et non une liste vide —
   * qui, elle, ferait un chapitre répété sur rien.
   */
  methodeRetenue(kindId: number): boolean {
    const declarees = this.plan.chapitres_par_methode;
    return !declarees || !declarees.length || declarees.includes(kindId);
  }

  basculerMethode(kindId: number, evenement: Event): void {
    const coche = (evenement.target as HTMLInputElement).checked;
    const toutes = this.methodes.map(m => m.kind_id);
    const declarees = this.plan.chapitres_par_methode?.length
      ? this.plan.chapitres_par_methode.slice()
      : toutes.slice();

    // L'ordre retenu est celui du parc et non celui des clics : c'est l'ordre
    // des chapitres dans le document.
    const suivantes = coche
      ? toutes.filter(id => id === kindId || declarees.includes(id))
      : declarees.filter(id => id !== kindId);

    // Toutes cochées : on retire la clé, pour que le plan suive les méthodes du
    // parc si une méthode y est ajoutée plus tard.
    //
    // Et **aucune cochée fait la même chose**, parce qu'il n'y a pas d'autre
    // état : `kindsDuChapitre` et le gardien traitent une liste vide comme une
    // liste absente, donc comme « toutes ». Écrire `[]` afficherait toutes les
    // cases cochées à l'instant où l'on vient de décocher la dernière, pour un
    // plan qui dit exactement la même chose — mieux vaut un seul état.
    if (!suivantes.length || suivantes.length === toutes.length) {
      delete this.plan.chapitres_par_methode;
    } else {
      this.plan.chapitres_par_methode = suivantes;
    }
  }

  /** Les méthodes qu'un chapitre « chaque » parcourra, nommées. */
  get methodesParcourues(): string {
    const retenues = this.methodes.filter(m => this.methodeRetenue(m.kind_id));
    return retenues.length ? retenues.map(m => m.nom).join(', ') : 'aucune méthode';
  }

  /**
   * Combien de chapitres l'instantané devra calculer, au plus.
   *
   * `kindsDuPlan` est la fonction du rendu, et non un compte refait ici : c'est
   * elle qui dicte la requête. « Au plus » parce qu'une méthode sans aucun
   * indicateur disponible ne sera pas demandée, et cela ne se sait qu'après la
   * lecture des colonnes.
   */
  get chapitresDemandes(): number {
    return kindsDuPlan(this.plan, this.methodes).length;
  }

  // ── Les sections ─────────────────────────────────────────────────────────

  libelleType(type: string): string {
    return LIBELLE_TYPE[type] ?? type;
  }

  libellePartie(partie: string): string {
    return LIBELLE_PARTIE[partie] ?? partie;
  }

  libelleRegroupement(methode: string): string {
    return methode === 'auto'
      ? "Automatique — selon l'effectif du parc"
      : (LIBELLE_METHODE[methode] ?? methode);
  }

  /**
   * Ce qui clocherait dans l'identifiant de cette section, dit **avant**
   * l'enregistrement : les deux fautes sont des refus du gardien, et les
   * découvrir après avoir cliqué sur « Enregistrer » obligerait à relire une
   * liste de chemins pour retrouver la section fautive.
   */
  problemeDIdentifiant(section: SectionRapport, index: number): string {
    const identifiant = section.id;
    if (!identifiant) { return 'Identifiant obligatoire.'; }
    if (!ANCRE_VALIDE.test(identifiant)) {
      return "Ancre invalide : lettres, chiffres, tiret et souligné seulement. "
           + "L'export cherche la section par cet identifiant et lèverait.";
    }
    const premier = this.plan.sections.findIndex(s => s.id === identifiant);
    if (premier !== index) {
      return `Déjà l'identifiant de la section ${premier + 1} : la seconde serait injoignable.`;
    }
    return '';
  }

  ajouterSection(): void {
    this.plan.sections.push(this.sectionNeuve(this.typeAAjouter));
  }

  private sectionNeuve(type: TypeDeSection): SectionRapport {
    const id = this.identifiantLibre(type);
    switch (type) {
      case 'texte':
        return { id, type: 'texte', contenu: '' };
      case 'synthese':
        return { id, type: 'synthese', montrer: [...PARTIES_SYNTHESE] };
      case 'chapitre':
        return { id, type: 'chapitre', kind_id: -1, elements: [] };
      case 'modules':
        return { id, type: 'modules', elements: [] };
      case 'fiches':
        return { id, type: 'fiches', source: 'pires' };
    }
  }

  private identifiantLibre(base: string): string {
    const pris = new Set(this.plan.sections.map(s => s.id));
    let rang = this.plan.sections.length + 1;
    while (pris.has(`${base}-${rang}`)) { rang += 1; }
    return `${base}-${rang}`;
  }

  retirerSection(index: number): void {
    this.plan.sections.splice(index, 1);
  }

  monter(index: number): void {
    if (index <= 0) return;
    this.echanger(this.plan.sections, index, index - 1);
  }

  descendre(index: number): void {
    if (index >= this.plan.sections.length - 1) return;
    this.echanger(this.plan.sections, index, index + 1);
  }

  majTitre(section: SectionRapport, valeur: string): void {
    if (valeur) { section.titre = valeur; } else { delete section.titre; }
  }

  contenuDe(section: SectionRapport): string {
    return section.type === 'texte' ? section.contenu : '';
  }

  majContenu(section: SectionRapport, valeur: string): void {
    if (section.type === 'texte') { section.contenu = valeur; }
  }

  montre(section: SectionRapport, partie: PartieSynthese): boolean {
    return section.type === 'synthese' && (section.montrer ?? []).includes(partie);
  }

  basculerPartie(section: SectionRapport, partie: PartieSynthese, evenement: Event): void {
    if (section.type !== 'synthese') return;
    const coche = (evenement.target as HTMLInputElement).checked;
    const actuelles = section.montrer ?? [];
    // L'ordre retenu est celui du vocabulaire, et non celui des clics : c'est
    // l'ordre d'affichage dans la synthèse.
    section.montrer = coche
      ? PARTIES_SYNTHESE.filter(p => p === partie || actuelles.includes(p))
      : actuelles.filter(p => p !== partie);
  }

  /** La valeur du sélecteur : `'-1'`, `'chaque'`, ou un kind_id en texte. */
  kindDuChapitre(section: SectionRapport): string {
    return section.type === 'chapitre' ? String(section.kind_id) : '-1';
  }

  majKind(section: SectionRapport, valeur: string): void {
    if (section.type !== 'chapitre') return;
    section.kind_id = valeur === 'chaque' ? 'chaque' : Number(valeur);
  }

  // ── Les éléments cités par une section ───────────────────────────────────

  /**
   * Les identifiants cités, **le tableau du plan lui-même** et non une copie.
   *
   * Un tableau neuf à chaque appel suffirait à faire échouer la vérification de
   * stabilité d'Angular en mode développement : `ngForOf` est comparé par
   * référence après chaque cycle. Même piège, même parade que dans
   * `map-page-settings`.
   */
  elementsDe(section: SectionRapport): string[] {
    if (section.type === 'chapitre' || section.type === 'modules') {
      // Le type la déclare obligatoire, mais ce plan vient d'un JSON : un
      // chapitre sans `elements` est refusé par le gardien, pas par le parseur.
      if (!Array.isArray(section.elements)) { section.elements = []; }
      return section.elements;
    }
    return this.aucunElement;
  }

  /** Les éléments proposés à l'ajout : la famille qui correspond à la section. */
  candidats(section: SectionRapport): DashboardElement[] {
    return section.type === 'modules' ? this.elementsDeModule : this.elementsGraphiques;
  }

  estCite(section: SectionRapport, id: string): boolean {
    return this.elementsDe(section).includes(id);
  }

  /**
   * Ce qu'il faut dire d'un élément cité, et rien quand tout va bien.
   *
   * Deux cas, et un seul est un refus : **introuvable** dans le tableau de bord
   * enregistré, que le gardien refuse ; et **d'une autre famille**, qu'il
   * accepte — un bloc de module dans un chapitre répété serait dessiné treize
   * fois à l'identique, ce qui est un contresens mais pas une panne. On le dit,
   * on ne l'empêche pas.
   */
  etatDeLElement(section: SectionRapport, id: string): string {
    const module = this.elementsDeModule.some(el => el.id === id);
    const graphique = this.elementsGraphiques.some(el => el.id === id);
    if (!module && !graphique) {
      return this.elementsDuGroupe
        ? 'introuvable dans le tableau de bord enregistré — refusé'
        : 'absent du tableau de bord livré : il ne serait jamais dessiné';
    }
    if (section.type === 'modules' && graphique) {
      return 'graphique : sa place est dans un chapitre';
    }
    if (section.type === 'chapitre' && module) {
      return "bloc de module : il n'a pas de version par méthode";
    }
    return '';
  }

  ajouterElement(section: SectionRapport, evenement: Event): void {
    const liste = evenement.target as HTMLSelectElement;
    const id = liste.value;
    liste.value = '';
    if (!id) return;
    const elements = this.elementsDe(section);
    if (elements === this.aucunElement || elements.includes(id)) return;
    elements.push(id);
  }

  retirerElement(section: SectionRapport, rang: number): void {
    const elements = this.elementsDe(section);
    if (elements !== this.aucunElement) { elements.splice(rang, 1); }
  }

  monterElement(section: SectionRapport, rang: number): void {
    if (rang <= 0) return;
    this.echanger(this.elementsDe(section), rang, rang - 1);
  }

  descendreElement(section: SectionRapport, rang: number): void {
    const elements = this.elementsDe(section);
    if (rang >= elements.length - 1) return;
    this.echanger(elements, rang, rang + 1);
  }

  // ── Les fiches d'une section ─────────────────────────────────────────────

  sourceDe(section: SectionRapport): string {
    return section.type === 'fiches' ? section.source : 'pires';
  }

  majSource(section: SectionRapport, valeur: string): void {
    if (section.type !== 'fiches') return;
    section.source = valeur === 'liste' ? 'liste' : 'pires';
    if (section.source === 'pires') { delete section.batiments; }
    else if (!section.batiments) { section.batiments = []; }
  }

  batimentsDe(section: SectionRapport): string {
    return section.type === 'fiches' ? (section.batiments ?? []).join(', ') : '';
  }

  /**
   * Les identifiants saisis, relus à la **sortie** du champ et non à chaque
   * frappe : réécrire la liste pendant la saisie arracherait la virgule que
   * l'utilisateur est en train de taper.
   */
  majBatiments(section: SectionRapport, evenement: Event): void {
    if (section.type !== 'fiches') return;
    const brut = (evenement.target as HTMLInputElement).value;
    section.batiments = brut.split(/[,;\s]+/)
      .map(morceau => Number(morceau.trim()))
      .filter(valeur => Number.isInteger(valeur) && valeur > 0);
  }

  // ── Le croisement ────────────────────────────────────────────────────────

  basculerCroisement(evenement: Event): void {
    if ((evenement.target as HTMLInputElement).checked) {
      this.plan.croisement = this.copier(CROISEMENT_PAR_DEFAUT);
    } else {
      delete this.plan.croisement;
    }
  }

  get kindCroise(): string {
    return String(this.plan.croisement?.kind_id ?? -1);
  }

  majKindCroise(valeur: string): void {
    if (this.plan.croisement) { this.plan.croisement.kind_id = Number(valeur); }
  }

  get classesChoisies(): string {
    const classes = this.plan.croisement?.classes;
    return classes === null || classes === undefined ? '' : String(classes);
  }

  majClasses(valeur: string): void {
    if (!this.plan.croisement) return;
    this.plan.croisement.classes = valeur ? Number(valeur) : null;
  }

  /** Le seuil est stocké en fraction et saisi en pourcentage : plus lisible. */
  get seuilDeCompletude(): number {
    return Math.round((this.plan.croisement?.completude_min ?? 0) * 100);
  }

  majCompletude(valeur: unknown): void {
    if (!this.plan.croisement) return;
    // Borné à la saisie plutôt que refusé à l'enregistrement : le gardien
    // n'admet que [0, 1].
    this.plan.croisement.completude_min = this.entierBorne(valeur, 0, 100) / 100;
  }

  majPires(valeur: unknown): void {
    if (!this.plan.croisement) return;
    this.plan.croisement.pires = this.entierBorne(valeur, 0, PIRES_MAX);
  }

  // ── Les fiches du plan ───────────────────────────────────────────────────

  basculerFiches(evenement: Event): void {
    if ((evenement.target as HTMLInputElement).checked) {
      this.plan.fiches = { nombre: FICHES_DEFAUT, gabarit: 'groupe' };
      this.chargerLeGabaritDeFiche();
    } else {
      delete this.plan.fiches;
    }
  }

  majNombreDeFiches(valeur: unknown): void {
    if (!this.plan.fiches) return;
    this.plan.fiches.nombre = this.entierBorne(valeur, 0, FICHES_MAX);
  }

  /** Changer de gabarit change la liste des éléments écartables : on la relit. */
  majGabarit(valeur: string): void {
    if (!this.plan.fiches) return;
    this.plan.fiches.gabarit = valeur === 'defaut' ? 'defaut' : 'groupe';
    this.chargerLeGabaritDeFiche();
  }

  estExclu(id: string): boolean {
    return (this.plan.fiches?.elements_exclus ?? []).includes(id);
  }

  basculerExclusion(id: string, evenement: Event): void {
    const fiches = this.plan.fiches;
    if (!fiches) return;
    const coche = (evenement.target as HTMLInputElement).checked;
    const actuelles = fiches.elements_exclus ?? [];
    const suivantes = coche
      ? (actuelles.includes(id) ? actuelles : [...actuelles, id])
      : actuelles.filter(exclu => exclu !== id);
    if (suivantes.length) { fiches.elements_exclus = suivantes; }
    else { delete fiches.elements_exclus; }
  }

  /**
   * Les exclusions qui ne retirent rien : elles n'existent pas dans le gabarit
   * lu. Dites ici parce que **personne d'autre ne peut les dire à temps** — le
   * gardien du serveur ne connaît que les éléments du tableau de bord, et le
   * rendu ne s'en aperçoit qu'à la production du rapport.
   */
  get exclusionsInconnues(): string[] {
    const exclus = this.plan.fiches?.elements_exclus ?? [];
    if (!exclus.length || !this.elementsDeFiche.length) { return this.aucunElement; }
    const presents = new Set(this.elementsDeFiche.map(el => el.id));
    return exclus.filter(id => !presents.has(id));
  }

  purgerLesExclusions(): void {
    const fiches = this.plan.fiches;
    if (!fiches) return;
    const presents = new Set(this.elementsDeFiche.map(el => el.id));
    const gardees = (fiches.elements_exclus ?? []).filter(id => presents.has(id));
    if (gardees.length) { fiches.elements_exclus = gardees; }
    else { delete fiches.elements_exclus; }
  }

  // ── Le plan en JSON ──────────────────────────────────────────────────────

  rafraichirJson(): void {
    this.json = JSON.stringify(this.plan, null, 2);
    this.jsonErreur = '';
  }

  /**
   * Reprend un plan écrit ou collé en JSON — typiquement celui que l'assistant a
   * proposé sur la page d'analyse.
   *
   * **Rien n'est validé ici au-delà de la forme JSON** : c'est le gardien du
   * serveur qui juge un plan, et refaire son travail dans le navigateur
   * donnerait deux verdicts à tenir d'accord. Le formulaire se remplit,
   * l'administrateur juge, puis il enregistre — et c'est l'enregistrement qui
   * refuse ou avertit, en nommant le chemin de chaque fautif.
   */
  reprendreLeJson(): void {
    let objet: unknown;
    try {
      objet = JSON.parse(this.json);
    } catch (err: any) {
      this.jsonErreur = `JSON illisible : ${err?.message ?? 'erreur de syntaxe'}`;
      return;
    }
    if (!objet || typeof objet !== 'object' || Array.isArray(objet)
        || !Array.isArray((objet as RapportParc).sections)) {
      this.jsonErreur = "Ce n'est pas un plan de rapport : il lui manque sa liste « sections ».";
      return;
    }
    this.plan = this.normaliser(objet as RapportParc);
    this.jsonErreur = '';
    this.reinitialiserMessages();
    this.chargerLeGabaritDeFiche();
  }

  // ── Détail ───────────────────────────────────────────────────────────────

  private lire(brut: string | null): RapportParc {
    if (!brut) return this.copier(DEFAULT_RAPPORT_TEMPLATE);
    try {
      const objet: unknown = JSON.parse(brut);
      return objet && Array.isArray((objet as RapportParc).sections)
        ? this.normaliser(objet as RapportParc)
        : this.copier(DEFAULT_RAPPORT_TEMPLATE);
    } catch {
      return this.copier(DEFAULT_RAPPORT_TEMPLATE);
    }
  }

  /**
   * Ce que le formulaire exige d'un plan relu, et rien de plus.
   *
   * `version` et `sections` sont requis par le schéma : un plan qui en manque
   * serait inenregistrable, et le formulaire ne saurait même pas l'afficher.
   * Tout le reste est laissé tel quel, **y compris ce que le schéma refuserait**.
   * C'est le parti inverse de celui de `map-page-settings`, et la différence
   * tient à une chose : là-bas, une clé inconnue rendait le template entier
   * inenregistrable **sans offrir le moyen de la retirer**, parce qu'aucun champ
   * ne la montrait. Ici le plan est visible en JSON, juste en dessous : le
   * message du gardien la nomme, et l'administrateur peut l'enlever.
   */
  private normaliser(plan: RapportParc): RapportParc {
    const relu = this.copier(plan);
    if (!relu.version) { relu.version = '1.0'; }
    if (!Array.isArray(relu.sections)) { relu.sections = []; }
    return relu;
  }

  private entierBorne(valeur: unknown, mini: number, maxi: number): number {
    const nombre = Number(valeur);
    if (!isFinite(nombre)) return mini;
    return Math.min(maxi, Math.max(mini, Math.trunc(nombre)));
  }

  private echanger<T>(liste: T[], a: number, b: number): void {
    const garde = liste[a];
    liste[a] = liste[b];
    liste[b] = garde;
  }

  private reinitialiserMessages(): void {
    this.succes = false;
    this.erreur = '';
    this.details = [];
    this.avertissements = [];
  }

  private copier<T>(valeur: T): T {
    return JSON.parse(JSON.stringify(valeur)) as T;
  }
}
