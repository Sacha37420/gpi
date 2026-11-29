import { Component, Input, OnChanges, SimpleChanges, ViewChild } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';

import { GroupService } from '../../../services/group_service';
import { MapService } from '../../../services/map_service';
import { DiffTemplate, PropositionWfs } from '../../../shared/agent-panel/agent.service';
import {
  DonneesBatiments, LczCalcul, LczCerema, LczUnite, MapBubble, MapCategory, MapPageTemplate, RegleCarto,
  RetraitRegleDefaut,
} from '../../../shared/map-page/map-page-template.model';
import { entreesDeLaListe, normaliserRegle, reglesEffectives } from '../../../shared/map-page/regles-carto';
import { normaliserDonneesBatiments } from '../../../shared/map-page/donnees-batiments';
import { DonneesBatimentsEditorComponent } from './donnees-batiments-editor.component';
import { STYLES_MPS } from './map-page-settings.styles';
import { ReglesCartoEditorComponent } from './regles-carto-editor.component';
import { SourcesEditorComponent } from './sources-editor.component';
import { WfsSourcesEditorComponent } from './wfs-sources-editor.component';
import { DEFAULT_MAP_PAGE_TEMPLATE } from '../../../shared/map-page/default-map-page-template.const';
import { resolveBulle } from '../../../shared/map-page/resolve-bulle';
import {
  CODES_LCZ, COUVERTURE_MIN_DEFAUT, URL_TUILES_LCZ_PAR_DEFAUT,
  calculLczParDefaut, couleurLcz, couvertureMinimale, etiquetteLcz,
  lczAffichable, libelleDuFondLcz, libelleLcz, manquesDuCalcul,
} from '../../../shared/map-page/lcz-cerema';

/**
 * Paramétrage de la page carte géographique, à placer SOUS celui de la carte
 * d'identité (cf. group-template-editor.component.html).
 *
 * Huit réglages :
 *
 * 1. **le sommaire à catégories** de la liste déroulante des cartes — une par
 *    règle, sous son nom — : une carte qu'aucune catégorie ne cite n'est pas perdue, elle va dans le
 *    groupe de repli dont on ne fixe ici que le libellé ;
 * 2. **les deux contenus de bulle**, au clic et au survol. Deux contenus et
 *    non un seul réemployé : le survol est un résumé qui suit la souris, le
 *    clic une fiche qui reste. Les réemployer l'un pour l'autre donnerait soit
 *    une infobulle illisible, soit une bulle inutile ;
 * 3. **le déplacement d'un point à la souris**, avec son potentiel écrit dans
 *    la même transaction côté serveur. Ce drapeau n'est pas qu'un réglage
 *    d'interface : `/v1/batsetposition` refuse l'écriture quand il est faux ;
 * 4. **les LCZ du Cerema**, une entrée de plus dans la liste des fonds — qui
 *    n'est pas un fond importé : le navigateur la lit directement à l'adresse
 *    où elle est exposée, et le serveur ne la voit jamais. Aucune adresse
 *    n'est livrée par défaut, parce qu'une adresse écrite dans le code serait
 *    une adresse que personne n'a vérifiée ;
 * 5. **les coefficients de calcul des LCZ** : la colonne à modifier, le rayon
 *    du tampon, un coefficient par type de LCZ et la partie constante. C'est
 *    ce que « Appliquer » fera quand les LCZ seront affichées — un geste tout
 *    autre que sur un fond ordinaire, où la valeur est lue sous le point du
 *    bâtiment. La formule est montrée en clair sous le tableau, et c'est le
 *    seul contrôle qui compte sur dix-sept coefficients ;
 * 6. **les cartes, c'est-à-dire les règles des fonds**
 *    (`regles-carto-editor.component.ts`) : chaque règle est une carte de la
 *    liste, sous son nom ; elle dit quel attribut de quel fond la colore et, si
 *    elle écrit, dans quelle donnée d'entrée, avec quelle correspondance de
 *    valeurs. Un fond sans règle n'apparaît pas sur la page carte ;
 * 7. **les données affichées sur les bâtiments**
 *    (`donnees-batiments-editor.component.ts`) : ce que la liste « paramètre
 *    affiché » propose, par catégorie, et comment chaque donnée colore les
 *    points. Elles remplacent le filtre écrit dans le code (« cotation »,
 *    « note », « quote »), qui reste la liste d'un groupe sans réglage ;
 * 8. **les sources**, communes à toute l'instance : les fichiers GeoJSON
 *    importés par lots (`sources-editor.component.ts` — l'import ne se fait
 *    plus depuis la page carte) et les couches des flux WFS
 *    (`wfs-sources-editor.component.ts`). Une source ne devient une carte que
 *    par une règle.
 *
 * L'assistant « Page carte » propose sur chacun de ces réglages : ses
 * propositions se posent ici sans être enregistrées (`appliquerProposition`),
 * sauf les flux WFS, qui valent pour toute l'instance et se confirment dans leur
 * section (`appliquerPropositionWfs`).
 *
 * L'aperçu des deux bulles est rendu ici avec des valeurs d'exemple, par la
 * MÊME fonction que la page carte (`resolveBulle`) : c'est lui qui rend un
 * template jugeable, et c'est le seul contrôle qui compte.
 *
 * Les avertissements du gardien sont affichés après enregistrement. Un
 * avertissement qu'on jette est un avertissement qu'on apprend à ignorer.
 */
@Component({
  standalone: true,
  selector: 'app-map-page-settings',
  imports: [CommonModule, FormsModule, ReglesCartoEditorComponent, WfsSourcesEditorComponent,
            SourcesEditorComponent, DonneesBatimentsEditorComponent],
  template: `
    <section class="mps">
      <header class="mps-entete">
        <h3>Page carte géographique</h3>
        <div class="mps-actions">
          <button type="button" (click)="enregistrer()" [disabled]="enregistrement || groupId < 0">
            {{ enregistrement ? 'Enregistrement…' : 'Enregistrer' }}
          </button>
          <button type="button" (click)="revenirAuDefaut()">Réinitialiser</button>
          <span class="mps-ok" *ngIf="succes">Enregistré</span>
          <span class="mps-ko" *ngIf="erreur">{{ erreur }}</span>
        </div>
      </header>

      <ul class="mps-details" *ngIf="details.length">
        <li *ngFor="let d of details">{{ d }}</li>
      </ul>
      <ul class="mps-avertissements" *ngIf="avertissements.length">
        <li *ngFor="let a of avertissements">{{ a }}</li>
      </ul>

      <!-- 1. Sommaire des cartes -->
      <fieldset>
        <legend>Sommaire de la liste des cartes</legend>
        <p class="mps-aide">
          La liste de la page carte montre une carte par règle — ci-dessous,
          « Cartes et règles des fonds » —, plus les LCZ si elles sont activées.
          Les cartes qu'aucune catégorie ne cite restent accessibles sous le
          libellé de repli : elles ne disparaissent jamais de la liste.
        </p>

        <label class="mps-ligne">
          Libellé du groupe de repli
          <input type="text" [(ngModel)]="libelleRepli" (ngModelChange)="majRepli($event)">
        </label>

        <table class="mps-table" *ngIf="categories.length">
          <thead>
            <tr><th>Ordre</th><th>Nom</th><th>Cartes</th><th></th></tr>
          </thead>
          <tbody>
            <tr *ngFor="let cat of categories; let i = index">
              <td><input type="number" [(ngModel)]="cat.ordre" class="mps-ordre"></td>
              <td><input type="text" [(ngModel)]="cat.nom"></td>
              <td>
                <!-- Des cases à cocher, et non un « select multiple » : celui-ci
                     n'associe plusieurs fonds que par ctrl+clic, que rien ne
                     signale, et un clic simple remplace TOUTE la sélection de
                     la catégorie. Ici chaque fond se coche indépendamment. -->
                <div class="mps-fonds">
                  <label *ngFor="let nom of fondsDisponibles" class="mps-fond"
                         [class.mps-fond-pris]="estAilleurs(cat, nom)">
                    <input type="checkbox"
                           [checked]="estRange(cat, nom)"
                           [disabled]="estAilleurs(cat, nom)"
                           (change)="basculerFond(cat, nom, $event)">
                    <span>{{ nom }}</span>
                    <em *ngIf="estAilleurs(cat, nom)">dans « {{ categorieDe(nom) }} »</em>
                  </label>
                  <span class="mps-aide" *ngIf="!fondsDisponibles.length">
                    aucune carte à ranger
                  </span>
                </div>
                <!-- Une carte citée par la catégorie mais absente de la liste est
                     CONSERVÉE (sa règle a pu être renommée ou retirée, puis
                     remise) et montrée ici : la retirer reste un geste explicite. -->
                <div class="mps-introuvables" *ngIf="fondsIntrouvables(cat).length">
                  <span *ngFor="let nom of fondsIntrouvables(cat)">
                    {{ nom }} — introuvable, conservée
                    <button type="button" (click)="retirerFond(cat, nom)">retirer</button>
                  </span>
                </div>
              </td>
              <td><button type="button" (click)="retirerCategorie(i)">Retirer</button></td>
            </tr>
          </tbody>
        </table>

        <button type="button" (click)="ajouterCategorie()">Ajouter une catégorie</button>
        <p class="mps-aide" *ngIf="!fondsDisponibles.length">
          Aucune carte : les catégories rangent les cartes, c'est-à-dire les
          règles nommées ci-dessous. Elles ne pourront rien ranger tant qu'il n'y
          en a pas.
        </p>
        <p class="mps-aide" *ngIf="fondsHorsCategorie.length">
          Hors catégorie : {{ fondsHorsCategorie.join(', ') }}
        </p>
      </fieldset>

      <!-- 1 bis. Les cartes : les règles des fonds -->
      <fieldset>
        <legend>Cartes et règles des fonds</legend>
        <p class="mps-aide">
          Une règle fait d'un fond une carte de la liste, sous son nom : elle dit
          quel attribut du fond la colore et, si elle écrit, dans quelle donnée
          d'entrée. « Appliquer » lit alors l'attribut sous chaque bâtiment, le
          traduit par la correspondance, et l'écrit — sur l'enregistrement actuel
          comme sur le potentiel. Une valeur ignorée laisse le bâtiment intact.
        </p>
        <ul class="mps-avertissements" *ngIf="reglesClesIgnorees.length">
          <li>
            Réglages d'une version antérieure écartés au chargement :
            {{ reglesClesIgnorees.join(', ') }}. <strong>Enregistrez pour les
            retirer définitivement</strong> : tant qu'ils sont en base, le
            serveur refuse tout le template.
          </li>
        </ul>
        <app-regles-carto-editor [regles]="regles" [fonds]="fondsEnregistres" [groupId]="groupId"
                                 [retirees]="reglesDefautRetirees"
                                 (defautsModifies)="chargerReglesDefaut()">
        </app-regles-carto-editor>
      </fieldset>

      <!-- 1 bis bis. Ce que la liste « paramètre affiché » propose sur les bâtiments -->
      <fieldset>
        <legend>Données affichées sur les bâtiments</legend>
        <app-donnees-batiments-editor [bloc]="donneesBatiments" [groupId]="groupId">
        </app-donnees-batiments-editor>
      </fieldset>

      <!-- 1 ter. Les sources : fichiers importés et flux WFS, communs à toute l'instance -->
      <fieldset>
        <legend>Sources importées — communes à toute l'instance</legend>
        <app-sources-editor (fondsModifies)="chargerFonds()"></app-sources-editor>
      </fieldset>

      <fieldset>
        <legend>Flux WFS — communs à toute l'instance</legend>
        <app-wfs-sources-editor (fondsModifies)="chargerFonds()"></app-wfs-sources-editor>
      </fieldset>

      <!-- 2. Les deux bulles -->
      <fieldset>
        <legend>Bulle au clic</legend>
        <p class="mps-aide">
          Fiche complète, qui reste à l'écran. Employez des champs
          <code>{{ syntaxeChamp }}</code> déclarés ci-dessous.
        </p>
        <ng-container *ngTemplateOutlet="editeurBulle; context: {bulle: template.bulle_clic, cle: 'clic'}">
        </ng-container>
      </fieldset>

      <fieldset>
        <legend>Bulle au survol</legend>
        <p class="mps-aide">
          Résumé court, qui suit la souris. Au-delà de 400 caractères, le
          serveur avertit : une infobulle qui masque la carte ne sert plus.
        </p>
        <label class="mps-ligne">
          <input type="checkbox" [checked]="!!template.bulle_survol"
                 (change)="basculerSurvol($event)">
          Afficher une infobulle au survol
        </label>
        <ng-container *ngIf="template.bulle_survol">
          <ng-container *ngTemplateOutlet="editeurBulle; context: {bulle: template.bulle_survol, cle: 'survol'}">
          </ng-container>
        </ng-container>
      </fieldset>

      <!-- 3. Déplacement -->
      <fieldset>
        <legend>Déplacement des points</legend>
        <p class="mps-aide">
          Autorise un contributeur à déplacer un bâtiment à la souris. La
          position est écrite comme une saisie manuelle — l'enrichissement
          automatique ne l'écrasera plus — et le bâtiment potentiel est déplacé
          dans la même transaction.
        </p>
        <label class="mps-ligne">
          <input type="checkbox" [checked]="!!template.deplacement?.actif"
                 (change)="basculerDeplacement($event)">
          Autoriser le déplacement
        </label>
        <label class="mps-ligne" *ngIf="template.deplacement?.actif">
          <input type="checkbox" [checked]="!!template.deplacement?.confirmer"
                 (change)="basculerConfirmation($event)">
          Demander une confirmation avant d'enregistrer
        </label>
      </fieldset>

      <!-- 4. Les LCZ du Cerema -->
      <fieldset>
        <legend>LCZ du Cerema</legend>
        <p class="mps-aide">
          Ajoute à la liste des fonds une entrée qui n'est pas un fond importé :
          les zones climatiques locales sont lues par le navigateur sur le
          service de tuiles du Cerema. Rien n'est stocké ici, et le backend
          n'intervient pas.
        </p>
        <label class="mps-ligne">
          <input type="checkbox" [checked]="lczActif" (change)="basculerLcz($event)">
          Afficher les LCZ du Cerema
        </label>

        <ng-container *ngIf="lcz as config">
          <label class="mps-ligne">
            Adresse du service de tuiles
            <input type="text" [ngModel]="config.url || ''"
                   (ngModelChange)="majLcz('url', $event)"
                   [placeholder]="urlParDefaut">
          </label>
          <p class="mps-aide">
            L'adresse jusqu'à <code>/MapServer</code>, sans <code>/tile</code>,
            sans <code>{{ '{z}/{y}/{x}' }}</code>, sans paramètre.
            <strong>Le réglage livré couvre les 93 aires urbaines de plus de
            50 000 habitants</strong> en une seule adresse : il n'y a
            normalement rien à changer ici. Tant que le champ est vide, l'entrée
            n'apparaît pas dans la liste des fonds.
          </p>

          <p class="mps-aide mps-attention">
            <strong>Le Cerema publie deux services pour la même donnée, et un
            seul a des tuiles.</strong> C'est le piège de cet écran :
            <code>l_lcz_spot_000_2022_mil</code> est la couche
            <em>dynamique</em> (« Map Image Layer »), celle qu'on trouve en
            premier — réglée ici, elle répond en erreur sur chaque tuile et la
            carte reste vide. Celle qu'il faut est
            <code>Hosted/l_lcz_spot_000_2022_tl/MapServer</code>, la « Tile
            Layer », c'est-à-dire exactement l'adresse livrée.
          </p>
          <p class="mps-aide">
            <button type="button" (click)="majLcz('url', urlParDefaut)">
              Remettre l'adresse livrée
            </button>
          </p>

          <p class="mps-aide mps-attention">
            <strong>Les surfaces sont comptées sur les images, et c'est un
            choix contraint.</strong> La couche vectorielle du Cerema refuse de
            rendre ses géométries : elle est publiée pour l'affichage, et toute
            requête demandant des polygones échoue. Les tuiles, elles,
            fonctionnent — chaque pixel porte une couleur de la nomenclature,
            donc les compter donne les surfaces. L'écart avec un calcul exact a
            été mesuré à 0,1 %&nbsp;; la résolution au sol est de 6,3 m, et 7 à
            11 % des pixels sont des bordures lissées, comptées en non-couvert,
            où le seuil de couverture ci-dessous les voit.
            <br>
            Conséquence pratique : si le Cerema restyle ses tuiles, les couleurs
            ne correspondront plus à la nomenclature et la couverture s'effondrera
            — le seuil arrêtera alors le calcul au lieu d'écrire des valeurs
            fausses.
          </p>

          <label class="mps-ligne">
            Libellé dans la liste
            <input type="text" [ngModel]="config.libelle || ''"
                   (ngModelChange)="majLcz('libelle', $event)"
                   [placeholder]="libelleParDefaut">
          </label>

          <ul class="mps-avertissements" *ngIf="lczClesIgnorees.length">
            <li>
              Réglages d'une version antérieure écartés au chargement :
              {{ lczClesIgnorees.join(', ') }}. Ils servaient à lire les LCZ sous
              forme de polygones, ce qui n'est plus possible — le service du
              Cerema refuse ses géométries. <strong>Enregistrez pour les retirer
              définitivement</strong> : tant qu'ils sont en base, le serveur
              refuse tout le template.
            </li>
          </ul>
        </ng-container>
      </fieldset>

      <!-- 5. Le calcul au clic sur « Appliquer » -->
      <fieldset *ngIf="lcz as config">
        <legend>Coefficients de calcul des LCZ</legend>
        <p class="mps-aide">
          Ce que « Appliquer » fait <em>quand les LCZ sont affichées</em>. Pour
          chaque bâtiment filtré : surface de chaque type de LCZ dans un tampon
          du rayon choisi, puis écriture dans la colonne nommée de
          <code>Σ coefficient × surface + constante</code>. L'enregistrement
          potentiel reçoit la même valeur, et la formule employée est écrite
          dans la provenance de chaque valeur.
        </p>
        <p class="mps-aide">
          Sur un fond ordinaire, « Appliquer » fait tout autre chose : il lit une
          valeur sous le point du bâtiment. Ce réglage-ci ne le change pas.
        </p>

        <label class="mps-ligne">
          <input type="checkbox" [checked]="!!config.calcul" (change)="basculerCalcul($event)">
          Définir le calcul
        </label>

        <ng-container *ngIf="config.calcul as calcul">
          <label class="mps-ligne">
            Colonne modifiée
            <input type="text" [ngModel]="calcul.colonne"
                   (ngModelChange)="majCalcul('colonne', $event)" list="mps-champs">
          </label>

          <label class="mps-ligne">
            Rayon de travail (m)
            <input type="number" min="1" step="1" class="mps-nombre"
                   [ngModel]="calcul.rayon_m"
                   (ngModelChange)="majCalcul('rayon_m', $event)">
          </label>

          <label class="mps-ligne">
            Partie constante
            <input type="number" step="any" class="mps-nombre"
                   [ngModel]="calcul.constante"
                   (ngModelChange)="majCalcul('constante', $event)">
          </label>

          <label class="mps-ligne">
            Couverture minimale du tampon (%)
            <input type="number" min="0" max="100" step="1" class="mps-nombre"
                   [ngModel]="seuilCouverture"
                   (ngModelChange)="majCalcul('couverture_min_pct', $event)">
          </label>
          <p class="mps-aide">
            Un bâtiment dont le tampon est couvert à moins que cela n'est
            <strong>pas touché</strong> — ni son enregistrement actuel, ni son
            potentiel —, et il est compté à part dans le bilan, comme ignoré et
            non comme erreur. C'est le cas d'un bâtiment en bordure de la zone
            cartographiée : son voisinage à moitié vide donnerait une valeur
            sous-estimée, que plus rien ensuite ne distinguerait d'une mesure
            sur un voisinage complet.
          </p>

          <div class="mps-ligne">
            Coefficients exprimés
            <label class="mps-radio">
              <input type="radio" name="mps-unite-lcz" value="m2"
                     [checked]="calcul.unite === 'm2'"
                     (change)="majUnite('m2')">
              par m² de LCZ
            </label>
            <label class="mps-radio">
              <input type="radio" name="mps-unite-lcz" value="pourcent"
                     [checked]="calcul.unite === 'pourcent'"
                     (change)="majUnite('pourcent')">
              par % du tampon
            </label>
          </div>
          <p class="mps-aide">
            Changer d'unité ne convertit <strong>pas</strong> les coefficients :
            ce sont deux jeux de valeurs différents. Au rayon réglé, le tampon
            fait {{ surfaceDuTampon }}&nbsp;m², donc 1&nbsp;% y vaut
            {{ surfaceDuPourcent }}&nbsp;m². Reprenez-les après le changement.
          </p>

          <table class="mps-table">
            <thead>
              <tr>
                <th></th><th>Type</th><th>Classe</th>
                <th>Coefficient {{ calcul.unite === 'pourcent' ? 'par %' : 'par m²' }}</th>
              </tr>
            </thead>
            <tbody>
              <tr *ngFor="let coefficient of calcul.coefficients">
                <td class="mps-pastille-cell">
                  <span class="mps-pastille"
                        [style.background]="couleurDe(coefficient.lcz)"></span>
                </td>
                <td>{{ etiquetteDe(coefficient.lcz) }}</td>
                <td>{{ libelleDe(coefficient.lcz) }}</td>
                <td>
                  <input type="number" step="any" [(ngModel)]="coefficient.coefficient">
                </td>
              </tr>
            </tbody>
          </table>
          <button type="button" (click)="remettreCoefficientsAZero()">
            Remettre tous les coefficients à zéro
          </button>
          <p class="mps-aide">
            La <strong>LCZ 10</strong> n'est pas employée par la production
            nationale du Cerema : son rendu ne lui donne pas de couleur, donc
            aucun pixel ne lui sera jamais attribué. Son coefficient reste
            saisissable pour une autre source de LCZ, mais sur le service livré
            il ne servira pas.
          </p>

          <p class="mps-formule">{{ formuleLisible }}</p>
          <ul class="mps-avertissements" *ngIf="manquesLcz.length">
            <li *ngFor="let m of manquesLcz">{{ m }}</li>
          </ul>
          <ul class="mps-avertissements" *ngIf="lczCodesIgnores.length">
            <li>
              Codes hors nomenclature écartés au chargement :
              {{ lczCodesIgnores.join(', ') }}. Les classes vont de 1 à 10 pour
              le bâti et de A à G pour les couvertures du sol.
            </li>
          </ul>
        </ng-container>
      </fieldset>

      <!-- Aperçu -->
      <fieldset>
        <legend>Aperçu, sur un bâtiment d'exemple</legend>
        <div class="mps-apercu">
          <div>
            <h5>Au clic</h5>
            <div class="mps-bulle" [innerHTML]="apercuClic"></div>
          </div>
          <div *ngIf="template.bulle_survol">
            <h5>Au survol</h5>
            <div class="mps-bulle mps-bulle-survol" [innerHTML]="apercuSurvol"></div>
          </div>
        </div>
        <p class="mps-aide">
          Les valeurs d'exemple ne viennent d'aucun bâtiment réel : l'aperçu
          montre la mise en forme, pas la donnée.
        </p>
      </fieldset>

      <!-- Éditeur de bulle, commun aux deux -->
      <ng-template #editeurBulle let-bulle="bulle" let-cle="cle">
        <textarea rows="5" class="mps-contenu"
                  [ngModel]="bulle.content"
                  (ngModelChange)="majContenu(cle, $event)"></textarea>
        <table class="mps-table">
          <thead>
            <tr><th>Champ remplacé</th><th>Donnée</th><th>Si absente</th><th></th></tr>
          </thead>
          <tbody>
            <tr *ngFor="let ref of bulle.fields; let i = index">
              <td>
                <input type="text" [ngModel]="ref.placeholder"
                       (ngModelChange)="majChamp(ref, 'placeholder', $event)">
              </td>
              <td>
                <input type="text" [ngModel]="ref.field" list="mps-champs"
                       (ngModelChange)="majChamp(ref, 'field', $event)">
              </td>
              <td>
                <input type="text" [ngModel]="ref.fallback"
                       (ngModelChange)="majChamp(ref, 'fallback', $event)">
              </td>
              <td><button type="button" (click)="retirerChamp(bulle, i)">Retirer</button></td>
            </tr>
          </tbody>
        </table>
        <button type="button" (click)="ajouterChamp(bulle)">Ajouter un champ</button>
      </ng-template>

      <datalist id="mps-champs">
        <option *ngFor="let c of champsProposes" [value]="c"></option>
      </datalist>
    </section>
  `,
  styles: [STYLES_MPS, `
    .mps { border-top: 2px solid #d8dde3; margin-top: 24px; padding-top: 16px; }
    .mps-entete { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
    .mps-entete h3 { margin: 0; font-size: 16px; }
    .mps-actions { display: flex; gap: 8px; align-items: center; }
    .mps fieldset { border: 1px solid #e3e7eb; border-radius: 6px; margin: 12px 0; padding: 10px 12px; }
    .mps legend { font-size: 13px; font-weight: 600; padding: 0 4px; }
    .mps-table .mps-fonds input, .mps-table .mps-introuvables input { width: auto; }
    .mps-ordre { width: 60px; }
    .mps-nombre { width: 120px; }
    .mps-radio { display: flex; align-items: center; gap: 4px; font-size: 13px; }
    .mps-pastille-cell { width: 18px; }
    .mps-attention { border-left: 3px solid #d8a200; padding-left: 8px; }
    .mps-fonds { display: flex; flex-direction: column; gap: 2px;
                 max-height: 132px; overflow-y: auto; }
    .mps-fond { display: flex; align-items: center; gap: 6px; white-space: nowrap; }
    .mps-fond-pris { color: #8a8f94; }
    .mps-fond em { font-style: normal; font-size: 11px; color: #8a8f94; }
    .mps-introuvables { margin-top: 4px; display: flex; flex-direction: column; gap: 2px;
                        font-size: 11px; color: #8a6d00; }
    .mps-contenu { width: 100%; box-sizing: border-box; font-family: monospace; font-size: 12px; }
    .mps-apercu { display: flex; gap: 16px; flex-wrap: wrap; }
    .mps-bulle { border: 1px solid #c9d1d9; border-radius: 4px; padding: 8px; background: #fff;
                 min-width: 240px; font-size: 13px; }
    .mps-bulle-survol { background: #fffbe8; }
  `]
})
export class MapPageSettingsComponent implements OnChanges {

  /** Groupe dont on paramètre la page carte. -1 : rien à charger. */
  @Input() groupId = -1;

  template: MapPageTemplate = this.copier(DEFAULT_MAP_PAGE_TEMPLATE);

  /**
   * Écrit en champ plutôt qu'interpolé dans le gabarit : `{{ '{{nom}}' }}`
   * casse l'analyseur d'Angular, qui ferme l'interpolation sur le premier
   * `}}` rencontré, celui de la chaîne.
   */
  readonly syntaxeChamp = '{{nom}}';

  /** Les sources réellement enregistrées (fonds importés et WFS), telles que `/v1/maplist` les rend. */
  fondsEnregistres: string[] = [];

  /** Les règles par défaut, communes à tous les groupes : des cartes de la liste, elles aussi. */
  reglesDefaut: RegleCarto[] = [];

  /** Clés de règles qu'une version antérieure écrivait, écartées au chargement. */
  reglesClesIgnorees: string[] = [];

  champsProposes: string[] = [
    '$parametre', '$valeur', '$id_site', '$id_batiment', '$id_section',
    'Usage', 'Nom établissement', 'adresse', 'Commune', 'Identifiant Complet',
  ];

  enregistrement = false;
  succes = false;
  erreur = '';
  details: string[] = [];
  avertissements: string[] = [];

  apercuClic = '';
  apercuSurvol = '';

  /** Groupe dont `template` est le reflet. Avant son chargement, c'est le défaut qui s'affiche. */
  private groupeCharge: number | null = null;
  private chargement = false;
  /** Proposition de l'assistant arrivée avant la fin du chargement. */
  private propositionEnAttente: { template: MapPageTemplate; diff: DiffTemplate | null } | null = null;

  @ViewChild(WfsSourcesEditorComponent) private fluxWfs?: WfsSourcesEditorComponent;

  constructor(
    private groupService: GroupService,
    private mapService: MapService
  ) {
    this.rafraichirApercu();
  }

  ngOnChanges(changements: SimpleChanges): void {
    if (changements['groupId']) this.propositionEnAttente = null;
    if (changements['groupId'] && this.groupId >= 0) {
      this.charger();
      this.chargerFonds();
    }
  }

  get categories(): MapCategory[] {
    if (!this.template.categories) this.template.categories = [];
    return this.template.categories;
  }

  /** Les règles du groupe : le tableau du template, que l'éditeur modifie en place. */
  get regles(): RegleCarto[] {
    if (!this.template.regles) this.template.regles = [];
    return this.template.regles;
  }

  /** Le bloc des données affichées, modifié en place par son éditeur. */
  get donneesBatiments(): DonneesBatiments {
    if (!this.template.donnees_batiments) this.template.donnees_batiments = {};
    return this.template.donnees_batiments;
  }

  /** Les règles par défaut que ce groupe a retirées pour lui seul. */
  get reglesDefautRetirees(): RetraitRegleDefaut[] {
    if (!this.template.regles_defaut_retirees) this.template.regles_defaut_retirees = [];
    return this.template.regles_defaut_retirees;
  }

  /**
   * Les cartes que les catégories peuvent ranger : celles de la liste de la
   * page carte — une par règle, les siennes et les règles par défaut qu'il
   * garde, sous leur nom (`entreesDeLaListe`) —, plus l'entrée LCZ quand elle
   * est affichable. Un fond sans règle n'y est pas : il n'est pas une carte.
   *
   * Les LCZ ne sont pas une règle, mais elles occupent une ligne de la même
   * liste déroulante : les laisser hors du sommaire obligerait à les ranger
   * dans le groupe de repli, où elles seraient le seul élément à ne pas venir
   * des règles.
   */
  get fondsDisponibles(): string[] {
    const effectives = reglesEffectives(this.template.regles, this.reglesDefaut,
                                        this.template.regles_defaut_retirees);
    const fonds = entreesDeLaListe(effectives).map(entree => entree.nom);
    if (lczAffichable(this.template.lcz_cerema)) {
      const libelle = libelleDuFondLcz(this.template.lcz_cerema);
      if (!fonds.includes(libelle)) fonds.push(libelle);
    }
    return this.stable('fonds', fonds);
  }

  /** Tableaux rendus par un getter, gardés d'un cycle à l'autre. */
  private listesStables: Record<'fonds' | 'manques', string[]> = { fonds: [], manques: [] };

  /**
   * Rend la **même instance** tant que le contenu ne change pas.
   *
   * Un getter qui rend un tableau neuf à chaque appel suffit à faire échouer la
   * vérification de stabilité d'Angular en mode développement : la liaison
   * `ngForOf` est comparée par référence après chaque cycle, et un tableau
   * différent — au contenu identique — lève
   * `ExpressionChangedAfterItHasBeenCheckedError`. Le piège ne se voit qu'à
   * l'exécution, et seulement en développement.
   */
  private stable(cle: 'fonds' | 'manques', valeurs: string[]): string[] {
    const garde = this.listesStables[cle];
    if (garde.length === valeurs.length && valeurs.every((v, i) => v === garde[i])) {
      return garde;
    }
    this.listesStables[cle] = valeurs;
    return valeurs;
  }

  get libelleRepli(): string {
    return this.template.sans_categorie?.libelle ?? 'Autres';
  }
  set libelleRepli(valeur: string) {
    this.template.sans_categorie = { libelle: valeur || 'Autres' };
  }

  /** Fonds existants qu'aucune catégorie ne range. Dits, jamais masqués. */
  get fondsHorsCategorie(): string[] {
    const rangees = new Set(this.categories.flatMap(c => c.cartes ?? []));
    return this.fondsDisponibles.filter(nom => !rangees.has(nom));
  }

  // ── Chargement et enregistrement ─────────────────────────────────────────

  private charger(): void {
    const groupId = this.groupId;
    this.chargement = true;
    this.reinitialiserMessages();
    this.groupService.getMapTemplate(groupId).subscribe({
      next: (reponse) => {
        this.template = this.lire(reponse?.maptemplate);
        this.rafraichirApercu();
        this.finChargement(groupId);
      },
      error: () => {
        this.template = this.copier(DEFAULT_MAP_PAGE_TEMPLATE);
        this.rafraichirApercu();
        this.finChargement(groupId);
      }
    });
  }

  private finChargement(groupId: number): void {
    this.chargement = false;
    this.groupeCharge = groupId;
    const enAttente = this.propositionEnAttente;
    this.propositionEnAttente = null;
    if (enAttente) this.appliquerProposition(enAttente.template, enAttente.diff);
  }

  /** Vrai quand ce qui est affiché est bien le template du groupe courant. */
  private get pret(): boolean {
    return !this.chargement && this.groupeCharge === this.groupId;
  }

  /**
   * Le template tel qu'il est à l'écran, modifications non enregistrées comprises :
   * c'est lui que l'assistant lit et modifie.
   *
   * `null` tant que le groupe n'est pas chargé : l'écran montre alors le défaut ou le
   * groupe précédent, et le serveur se rabat sur le template enregistré.
   */
  templateAffiche(): MapPageTemplate | null {
    return this.pret ? this.copier(this.template) : null;
  }

  /**
   * Les sources enregistrées, relues après un import, une suppression, l'ajout
   * ou le retrait d'un flux WFS. Une source supprimée emporte ses règles par
   * défaut : elles sont relues aussi.
   */
  chargerFonds(): void {
    this.mapService.getMapsList().subscribe({
      next: (reponse: any) => {
        this.fondsEnregistres = (reponse?.maps ?? [])
          .map((m: any) => m.map_name || m.name)
          .filter((nom: string) => !!nom);
      },
      error: () => { this.fondsEnregistres = []; }
    });
    this.chargerReglesDefaut();
  }

  /** Les règles par défaut : des cartes de la liste, que le sommaire range aussi. */
  chargerReglesDefaut(): void {
    this.mapService.getDefaultRules().subscribe({
      next: (reponse) => {
        this.reglesDefaut = (reponse?.regles ?? [])
          .map(brute => normaliserRegle(brute))
          .filter((regle): regle is RegleCarto => regle !== null);
      },
      error: () => { this.reglesDefaut = []; }
    });
  }

  enregistrer(): void {
    if (this.groupId < 0 || this.enregistrement) return;
    this.enregistrement = true;
    this.reinitialiserMessages();

    this.groupService.setMapTemplate(this.groupId, this.template).subscribe({
      next: (reponse) => {
        this.enregistrement = false;
        this.succes = true;
        this.avertissements = reponse?.avertissements ?? [];
        setTimeout(() => { this.succes = false; }, 3000);
      },
      error: (err: any) => {
        this.enregistrement = false;
        this.erreur = err?.error?.error ?? "Le template n'a pas pu être enregistré";
        // Le gardien nomme le chemin de chaque fautif : ces messages sont la
        // seule chose qui permette de corriger, il faut les montrer.
        this.details = err?.error?.details ?? [];
      }
    });
  }

  /**
   * Remet la présentation de la page carte au défaut livré. Les règles des
   * fonds sont **conservées** : ce sont des réglages de donnée, pas de
   * présentation, et les perdre d'un clic effacerait des correspondances
   * faites à la main valeur par valeur.
   */
  revenirAuDefaut(): void {
    if (!confirm('Réinitialiser le paramétrage de la page carte ?\n\n'
        + 'Les règles des fonds et les données affichées sur les bâtiments sont conservées ; '
        + 'retirez-les une à une si besoin.')) return;
    const regles = this.template.regles;
    const retirees = this.template.regles_defaut_retirees;
    const donnees = this.template.donnees_batiments;
    this.template = this.copier(DEFAULT_MAP_PAGE_TEMPLATE);
    if (regles) this.template.regles = regles;
    if (retirees) this.template.regles_defaut_retirees = retirees;
    if (donnees) this.template.donnees_batiments = donnees;
    this.reinitialiserMessages();
    this.rafraichirApercu();
  }

  /**
   * Proposition de l'assistant posée dans le formulaire — pas enregistrée. Pendant
   * un chargement, elle attend : la réponse l'écraserait sinon.
   *
   * **Seuls les blocs que son diff nomme viennent d'elle.** Le diff compte depuis
   * ce que l'éditeur affichait à l'envoi du message ; l'assistant a pu travailler
   * longtemps, et ce que l'utilisateur a changé entre-temps dans un AUTRE bloc
   * (une échelle retouchée, une bulle corrigée) doit survivre à l'acceptation.
   * Remplacer le template entier l'effacerait sans que rien ne le montre : le diff
   * affiché dans le panneau n'en dirait rien.
   */
  appliquerProposition(propose: MapPageTemplate, diff?: DiffTemplate | null): void {
    if (!this.pret) { this.propositionEnAttente = { template: propose, diff: diff ?? null }; return; }
    this.template = this.completerLcz(this.composer(propose, diff ?? null));
    this.reinitialiserMessages();
    this.rafraichirApercu();
  }

  private composer(propose: MapPageTemplate, diff: DiffTemplate | null): MapPageTemplate {
    const proposition = this.copier(propose) as unknown as Record<string, unknown>;
    if (!diff) {
      // Sans diff, la proposition entière — mais rien de ce qu'elle ne porte pas
      // ne doit être effacé : règles et données du formulaire sont gardées.
      const suivant = proposition as unknown as MapPageTemplate;
      if (!suivant.regles && this.template.regles) suivant.regles = this.template.regles;
      if (!suivant.regles_defaut_retirees && this.template.regles_defaut_retirees) {
        suivant.regles_defaut_retirees = this.template.regles_defaut_retirees;
      }
      if (!suivant.donnees_batiments && this.template.donnees_batiments) {
        suivant.donnees_batiments = this.template.donnees_batiments;
      }
      return suivant;
    }
    const suivant = this.copier(this.template) as unknown as Record<string, unknown>;
    for (const cle of [...diff.ajoutes, ...diff.modifies]) suivant[cle] = proposition[cle];
    for (const cle of diff.retires) delete suivant[cle];
    return suivant as unknown as MapPageTemplate;
  }

  /**
   * Flux WFS proposés par l'assistant : ils valent pour toute l'instance, et se
   * confirment dans leur section, qui dit ensuite ce que le service a accepté.
   */
  appliquerPropositionWfs(proposition: PropositionWfs): void {
    void this.fluxWfs?.appliquerProposition(proposition);
  }

  // ── Édition ──────────────────────────────────────────────────────────────

  ajouterCategorie(): void {
    const ordre = this.categories.length
      ? Math.max(...this.categories.map(c => c.ordre ?? 0)) + 1
      : 1;
    this.categories.push({ nom: `Catégorie ${this.categories.length + 1}`, ordre, cartes: [] });
  }

  retirerCategorie(index: number): void {
    this.categories.splice(index, 1);
  }

  /** Ce fond est-il rangé dans CETTE catégorie ? */
  estRange(categorie: MapCategory, nom: string): boolean {
    return (categorie.cartes ?? []).includes(nom);
  }

  /**
   * Ce fond est-il déjà rangé dans une AUTRE catégorie ?
   *
   * Le gardien côté serveur en fait une erreur — un fond dans deux catégories
   * apparaîtrait deux fois dans la liste déroulante. L'interface rend donc le
   * geste impossible plutôt que de laisser le serveur refuser l'enregistrement
   * après coup.
   */
  estAilleurs(categorie: MapCategory, nom: string): boolean {
    return this.categories.some(
      autre => autre !== categorie && (autre.cartes ?? []).includes(nom)
    );
  }

  /** Nom de la catégorie qui porte ce fond, pour le dire à côté de la case. */
  categorieDe(nom: string): string {
    const trouvee = this.categories.find(c => (c.cartes ?? []).includes(nom));
    return trouvee?.nom ?? '';
  }

  /**
   * Coche ou décoche UN fond, sans toucher aux autres.
   *
   * L'ordre retenu est celui du catalogue et non celui des clics : c'est lui
   * qui devient l'ordre d'affichage du groupe dans la liste déroulante, et il
   * ne doit pas dépendre de la façon dont l'administrateur a cliqué. Les fonds
   * cités mais introuvables sont conservés en fin de liste — les perdre
   * silencieusement serait pire que de les signaler.
   */
  basculerFond(categorie: MapCategory, nom: string, evenement: Event): void {
    const coche = (evenement.target as HTMLInputElement).checked;
    const actuelles = (categorie.cartes ?? []).slice();

    if (!coche) {
      categorie.cartes = actuelles.filter(fond => fond !== nom);
      return;
    }
    if (actuelles.includes(nom)) return;

    const connues = this.fondsDisponibles.filter(
      fond => fond === nom || actuelles.includes(fond)
    );
    const introuvables = actuelles.filter(fond => !this.fondsDisponibles.includes(fond));
    categorie.cartes = [...connues, ...introuvables];
  }

  /** Fonds cités par la catégorie qui n'existent plus dans le catalogue. */
  fondsIntrouvables(categorie: MapCategory): string[] {
    return (categorie.cartes ?? []).filter(nom => !this.fondsDisponibles.includes(nom));
  }

  retirerFond(categorie: MapCategory, nom: string): void {
    categorie.cartes = (categorie.cartes ?? []).filter(fond => fond !== nom);
  }

  majRepli(valeur: string): void {
    this.libelleRepli = valeur;
  }

  majContenu(cle: string, valeur: string): void {
    const bulle = cle === 'survol' ? this.template.bulle_survol : this.template.bulle_clic;
    if (bulle) bulle.content = valeur;
    this.rafraichirApercu();
  }

  basculerSurvol(evenement: Event): void {
    const actif = (evenement.target as HTMLInputElement).checked;
    if (actif) {
      this.template.bulle_survol = this.copier(
        DEFAULT_MAP_PAGE_TEMPLATE.bulle_survol as MapBubble
      );
    } else {
      delete this.template.bulle_survol;
    }
    this.rafraichirApercu();
  }

  basculerDeplacement(evenement: Event): void {
    const actif = (evenement.target as HTMLInputElement).checked;
    this.template.deplacement = {
      actif,
      confirmer: this.template.deplacement?.confirmer ?? true,
    };
  }

  basculerConfirmation(evenement: Event): void {
    const confirmer = (evenement.target as HTMLInputElement).checked;
    this.template.deplacement = {
      actif: !!this.template.deplacement?.actif,
      confirmer,
    };
  }

  // ── LCZ du Cerema ────────────────────────────────────────────────────────

  /** Le libellé employé quand l'administrateur n'en fixe pas. */
  readonly libelleParDefaut = libelleDuFondLcz(null);

  /** L'adresse livrée, affichée en filigrane du champ. */
  readonly urlParDefaut = URL_TUILES_LCZ_PAR_DEFAUT;

  /**
   * Le calcul que l'administrateur vient de retirer, gardé le temps de la
   * session d'édition : décocher une case ne doit pas détruire une colonne,
   * un rayon et dix-sept coefficients sans retour possible.
   */
  private calculRetire: LczCalcul | null = null;

  /**
   * Codes de LCZ trouvés dans le template mais hors nomenclature, écartés au
   * chargement. Dits, parce qu'un coefficient qui disparaît sans un mot est un
   * réglage qu'on croit avoir posé.
   */
  lczCodesIgnores: string[] = [];

  /**
   * Clés du bloc LCZ qu'une version antérieure écrivait et que le schéma ne
   * connaît plus, écartées au chargement. Dites, parce qu'un réglage qui
   * disparaît sans un mot est un réglage qu'on croit avoir posé — et parce que
   * c'est leur présence qui rendait tout le template inenregistrable.
   */
  lczClesIgnorees: string[] = [];

  get lcz(): LczCerema | undefined {
    return this.template.lcz_cerema;
  }

  get lczActif(): boolean {
    return !!this.template.lcz_cerema?.actif;
  }

  /**
   * Active ou désactive l'entrée LCZ. Désactiver **conserve** le bloc : seule
   * l'entrée disparaît de la liste des fonds, l'adresse et les coefficients
   * restent écrits.
   */
  basculerLcz(evenement: Event): void {
    const actif = (evenement.target as HTMLInputElement).checked;
    if (!actif) {
      if (this.template.lcz_cerema) this.template.lcz_cerema.actif = false;
      return;
    }
    const ancien: Partial<LczCerema> = this.template.lcz_cerema ?? {};
    this.template.lcz_cerema = {
      ...ancien,
      // Le service national du Cerema couvre la France : cocher la case suffit,
      // il n'y a pas d'adresse à aller chercher. Une adresse déjà écrite — même
      // vide, parce que l'administrateur l'a effacée exprès — n'est pas touchée.
      url: ancien.url === undefined ? URL_TUILES_LCZ_PAR_DEFAUT : ancien.url,
      actif: true,
    };
  }

  majLcz(cle: 'libelle' | 'url', valeur: string): void {
    const config = this.template.lcz_cerema;
    if (!config) return;
    // Pas de `trim()` ici : il rognerait l'espace que l'administrateur est en
    // train de taper au milieu d'un libellé. Les bords sont rognés à l'usage.
    switch (cle) {
      case 'libelle': config.libelle = valeur ?? ''; break;
      case 'url': config.url = valeur ?? ''; break;
    }
  }

  basculerCalcul(evenement: Event): void {
    const config = this.template.lcz_cerema;
    if (!config) return;
    const actif = (evenement.target as HTMLInputElement).checked;
    if (!actif) {
      this.calculRetire = config.calcul ?? null;
      delete config.calcul;
      return;
    }
    // Le calcul livré : le niveau d'îlot de chaleur urbain du Cerema, colonne,
    // rayon de 600 m et coefficients de régression compris. Un tableau de
    // dix-sept zéros n'aurait servi personne, et l'administrateur reste libre
    // de tout reprendre.
    config.calcul = this.calculRetire ?? calculLczParDefaut();
    this.calculRetire = null;
  }

  majCalcul(
    cle: 'colonne' | 'rayon_m' | 'constante' | 'couverture_min_pct', valeur: unknown
  ): void {
    const calcul = this.template.lcz_cerema?.calcul;
    if (!calcul) return;
    if (cle === 'colonne') { calcul.colonne = String(valeur ?? ''); return; }
    const nombre = Number(valeur);
    const retenu = isFinite(nombre) ? nombre : 0;
    switch (cle) {
      case 'rayon_m': calcul.rayon_m = retenu; break;
      case 'constante': calcul.constante = retenu; break;
      // Un seuil hors de [0, 100] ne veut rien dire, et le gardien le refuse :
      // autant le borner à la saisie plutôt que de le refuser à l'enregistrement.
      case 'couverture_min_pct':
        calcul.couverture_min_pct = Math.min(100, Math.max(0, retenu));
        break;
    }
  }

  /** Le seuil affiché : celui du calcul, ou le défaut s'il n'est pas écrit. */
  get seuilCouverture(): number {
    const calcul = this.template.lcz_cerema?.calcul;
    return calcul ? couvertureMinimale(calcul) : COUVERTURE_MIN_DEFAUT;
  }

  /**
   * Change l'unité SANS convertir les coefficients.
   *
   * Convertir serait pire : le facteur dépend du rayon, si bien qu'un
   * changement de rayon après coup rendrait faux des coefficients qui avaient
   * l'air justes. L'interface dit le facteur, l'administrateur reprend ses
   * valeurs.
   */
  majUnite(unite: LczUnite): void {
    const calcul = this.template.lcz_cerema?.calcul;
    if (calcul) calcul.unite = unite;
  }

  remettreCoefficientsAZero(): void {
    const calcul = this.template.lcz_cerema?.calcul;
    if (!calcul) return;
    calcul.coefficients.forEach(coefficient => { coefficient.coefficient = 0; });
  }

  etiquetteDe(code: string): string { return etiquetteLcz(code); }
  libelleDe(code: string): string { return libelleLcz(code); }
  couleurDe(code: string): string { return couleurLcz(code); }

  /** π r² au rayon réglé, pour que le choix d'unité soit un choix éclairé. */
  get surfaceDuTampon(): string {
    return Math.round(this.surfaceTamponM2()).toLocaleString('fr-FR');
  }

  get surfaceDuPourcent(): string {
    return Math.round(this.surfaceTamponM2() / 100).toLocaleString('fr-FR');
  }

  private surfaceTamponM2(): number {
    const rayon = Number(this.template.lcz_cerema?.calcul?.rayon_m) || 0;
    return Math.PI * rayon * rayon;
  }

  /** Ce qui empêche le calcul de s'appliquer, dit avant l'enregistrement. */
  get manquesLcz(): string[] {
    return this.stable('manques', manquesDuCalcul(this.template.lcz_cerema?.calcul));
  }

  /**
   * La formule telle qu'elle s'appliquera, écrite en clair.
   *
   * C'est le seul contrôle qui compte sur un tableau de dix-sept coefficients :
   * il montre ce qui restera après que les zéros aient été écartés.
   */
  get formuleLisible(): string {
    const calcul = this.template.lcz_cerema?.calcul;
    if (!calcul) return '';
    const unite = calcul.unite === 'pourcent' ? '%' : 'm²';
    const termes = (calcul.coefficients ?? [])
      .filter(c => Number(c.coefficient))
      .map(c => `${c.coefficient} × ${etiquetteLcz(c.lcz)}[${unite}]`);
    const constante = Number(calcul.constante) || 0;
    if (constante) termes.push(String(constante));
    const colonne = (calcul.colonne ?? '').trim() || '(colonne non nommée)';
    return `${colonne} = ${termes.length ? termes.join(' + ') : '0'}`
         + `   — tampon de ${Number(calcul.rayon_m) || 0} m`;
  }

  /**
   * Complète le tableau des coefficients : les dix-sept types, dans l'ordre de
   * la nomenclature, qu'ils aient été écrits ou non.
   *
   * Un template peut venir de l'assistant ou d'une édition JSON à la main, et
   * n'y porter que trois lignes. Les afficher seules laisserait croire que les
   * quatorze autres n'existent pas.
   *
   * Un code hors nomenclature est **écarté, et dit** (`lczCodesIgnores`). Le
   * garder serait pire que de le perdre : le gardien refuse l'énumération
   * ouverte, si bien qu'une ligne « LCZ 23 » rendrait le formulaire entier
   * inenregistrable sans offrir le moyen de la retirer.
   *
   * **Et c'est aussi ici que les clés d'une version antérieure sont écartées**
   * (`lczClesIgnorees`), pour exactement la même raison, apprise à la dure.
   * Le schéma du gardien est une liste fermée : quand `protocole` et
   * `propriete` ont disparu de la lecture des LCZ, les templates déjà
   * enregistrés qui les portaient sont devenus **inenregistrables** — l'éditeur
   * les relisait, les renvoyait, et le serveur refusait tout le template. Plus
   * aucun réglage de la page carte ne pouvait être sauvé, pas même la
   * correction qui aurait réparé le bloc. Une clé retirée du schéma doit donc
   * être retirée du template au chargement, sans quoi retirer une clé est un
   * piège à retardement.
   */
  private completerLcz(template: MapPageTemplate): MapPageTemplate {
    this.lczCodesIgnores = [];
    this.lczClesIgnorees = [];
    this.ecarterLesClesInconnues(template);
    this.normaliserLesRegles(template);

    const calcul = template.lcz_cerema?.calcul;
    if (!calcul) return template;

    const liste = (Array.isArray(calcul.coefficients) ? calcul.coefficients : [])
      .filter(c => c && typeof c.lcz === 'string');
    for (const coefficient of liste) {
      const nombre = Number(coefficient.coefficient);
      coefficient.coefficient = isFinite(nombre) ? nombre : 0;
    }

    const parCode = new Map(liste.map(c => [c.lcz, c] as const));
    this.lczCodesIgnores = liste
      .filter(c => !CODES_LCZ.includes(c.lcz))
      .map(c => c.lcz);

    calcul.coefficients = CODES_LCZ.map(lcz => parCode.get(lcz) ?? { lcz, coefficient: 0 });
    calcul.unite = calcul.unite === 'pourcent' ? 'pourcent' : 'm2';
    calcul.colonne = String(calcul.colonne ?? '');
    return template;
  }

  //: Les seules clés que le schéma du gardien admet dans le bloc LCZ et dans
  //: son calcul. **À tenir à jour avec `_LCZ_CEREMA` et `_CALCUL_LCZ`**
  //: (backend/pyabcd/api/v1/display/schemas.py), qui refusent tout le reste.
  private static readonly CLES_LCZ = ['actif', 'libelle', 'url', 'calcul'];
  private static readonly CLES_CALCUL_LCZ = [
    'colonne', 'rayon_m', 'unite', 'coefficients', 'constante', 'couverture_min_pct',
  ];

  /**
   * Les règles relues, ramenées à la forme que le gardien admet — même leçon
   * que pour le bloc LCZ : une clé inconnue rendrait le template entier
   * inenregistrable. Les clés écartées sont dites.
   */
  private normaliserLesRegles(template: MapPageTemplate): void {
    this.reglesClesIgnorees = [];
    const brutes = (template as any).regles;
    if (brutes !== undefined) {
      template.regles = (Array.isArray(brutes) ? brutes : [])
        .map((brute: any) => normaliserRegle(brute, this.reglesClesIgnorees))
        .filter((regle: RegleCarto | null): regle is RegleCarto => regle !== null);
    }
    const retraits = (template as any).regles_defaut_retirees;
    if (retraits !== undefined) {
      template.regles_defaut_retirees = (Array.isArray(retraits) ? retraits : [])
        .filter((r: any) => r && typeof r.source === 'string' && typeof r.cible === 'string')
        // `nom` désigne une règle par défaut qui n'écrit rien : le perdre ferait
        // réapparaître la carte retirée.
        .map((r: any) => (typeof r.nom === 'string' && r.nom
          ? { source: r.source, cible: r.cible, nom: r.nom }
          : { source: r.source, cible: r.cible }));
    }
    // Même leçon pour les données affichées : une clé inconnue rendrait tout
    // le template inenregistrable.
    const donnees = (template as any).donnees_batiments;
    if (donnees !== undefined) {
      const relu = normaliserDonneesBatiments(donnees);
      if (relu) template.donnees_batiments = relu;
      else delete template.donnees_batiments;
    }
  }

  /**
   * Retire du bloc LCZ les clés qu'une version antérieure y écrivait et que le
   * schéma ne connaît plus. Les noms retirés sont gardés pour être dits.
   */
  private ecarterLesClesInconnues(template: MapPageTemplate): void {
    const config = template.lcz_cerema as Record<string, unknown> | undefined;
    if (!config || typeof config !== 'object') return;

    const retirer = (objet: Record<string, unknown>, admises: string[], ou: string) => {
      for (const cle of Object.keys(objet)) {
        if (admises.includes(cle)) continue;
        delete objet[cle];
        this.lczClesIgnorees.push(ou ? `${ou}.${cle}` : cle);
      }
    };

    retirer(config, MapPageSettingsComponent.CLES_LCZ, '');
    const calcul = config['calcul'];
    if (calcul && typeof calcul === 'object' && !Array.isArray(calcul)) {
      retirer(calcul as Record<string, unknown>,
              MapPageSettingsComponent.CLES_CALCUL_LCZ, 'calcul');
    }
  }

  /**
   * Une seule écriture par champ, puis l'aperçu.
   *
   * `[(ngModel)]` doublé d'un second `(ngModelChange)` sur le même élément
   * lierait deux fois la même sortie : on passe donc par la paire explicite
   * `[ngModel]` / `(ngModelChange)`, qui fait les deux dans l'ordre.
   */
  majChamp(ref: { placeholder: string; field: string; fallback?: string },
           cle: 'placeholder' | 'field' | 'fallback', valeur: string): void {
    if (cle === 'fallback') { ref.fallback = valeur; } else { ref[cle] = valeur; }
    this.rafraichirApercu();
  }

  ajouterChamp(bulle: MapBubble): void {
    if (!bulle.fields) bulle.fields = [];
    bulle.fields.push({ placeholder: '{{champ}}', field: '', fallback: 'N/A' });
    this.rafraichirApercu();
  }

  retirerChamp(bulle: MapBubble, index: number): void {
    bulle.fields.splice(index, 1);
    this.rafraichirApercu();
  }

  // ── Aperçu ───────────────────────────────────────────────────────────────

  /**
   * Rendu des deux bulles par la même fonction que la page carte. Des valeurs
   * d'exemple, jamais celles d'un bâtiment réel : l'aperçu juge la mise en
   * forme, pas la donnée.
   */
  rafraichirApercu(): void {
    const contexte = {
      valeurs: {
        'Usage': 'Enseignement premier degré',
        'Nom établissement': 'École Jean Jaurès',
        'adresse': '12 rue des Écoles',
        'Commune': 'Gennevilliers',
        'Identifiant Complet': 'S001-B01-SEC1',
      },
      parametre: 'Note globale canicule',
      valeur: '2.4',
      idSite: 'S001',
      idBatiment: 'B01',
      idSection: 'SEC1',
    };
    this.apercuClic = this.template.bulle_clic
      ? resolveBulle(this.template.bulle_clic, contexte) : '';
    this.apercuSurvol = this.template.bulle_survol
      ? resolveBulle(this.template.bulle_survol, contexte) : '';
  }

  // ── Détail ───────────────────────────────────────────────────────────────

  private lire(brut: string | null): MapPageTemplate {
    if (!brut) return this.copier(DEFAULT_MAP_PAGE_TEMPLATE);
    try {
      const objet = JSON.parse(brut);
      return objet && objet.bulle_clic
        ? this.completerLcz(objet)
        : this.copier(DEFAULT_MAP_PAGE_TEMPLATE);
    } catch {
      return this.copier(DEFAULT_MAP_PAGE_TEMPLATE);
    }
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
