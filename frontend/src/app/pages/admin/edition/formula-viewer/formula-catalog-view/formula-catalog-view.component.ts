import { Component, Input } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormulaCatalog } from '../formula-node.model';

/**
 * La consultation d'une table du classeur, à part de l'arbre.
 *
 * C'est la contrepartie de D8 : un nœud `range` n'affiche plus jamais son
 * contenu, donc ce contenu doit être consultable **quelque part**, et une
 * seule fois. Le serveur sert la table entière à la racine — toutes ses
 * colonnes, pas seulement celles que la formule cite — ce qui ressuscite les
 * vingt rubriques métier que plus aucune formule ne citait.
 *
 * Deux champs ne sont pas décoratifs et sont rendus **en clair**, jamais en
 * infobulle : `truncated` (la table servie est incomplète) et
 * `contient_formules` (ce qui est montré est le texte d'une formule, pas son
 * résultat). Le tableau n'est construit qu'à l'ouverture : 85 lignes sur
 * 22 colonnes font près de deux mille cellules, et l'écran peut citer
 * plusieurs tables.
 */
@Component({
  selector: 'app-formula-catalog-view',
  standalone: true,
  imports: [CommonModule],
  templateUrl: './formula-catalog-view.component.html',
  styleUrls: ['../formula-view.scss'],
})
export class FormulaCatalogViewComponent {
  /** La clé du catalogue dans `catalogs` — c'est le nom de la feuille. */
  @Input() nom = '';
  @Input() catalog!: FormulaCatalog;

  ouvert = false;

  toggle(): void {
    this.ouvert = !this.ouvert;
  }

  chevron(): string {
    return this.ouvert ? 'pi pi-chevron-down' : 'pi pi-chevron-right';
  }

  /** La lettre de colonne du classeur, pour retrouver la cellule à la main. */
  lettre(index: number): string {
    return this.catalog?.col_letters?.[index] ?? '';
  }

  /** Les plages qui citent cette table, en une phrase. */
  citations(): string {
    return (this.catalog?.refs ?? []).join(' · ');
  }
}
