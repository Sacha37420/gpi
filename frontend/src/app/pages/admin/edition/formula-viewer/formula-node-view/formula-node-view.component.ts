import { Component, Input, OnChanges, SimpleChanges } from '@angular/core';
import { CommonModule } from '@angular/common';
import { ConsolidationCas, FormulaNode, FormulaValue } from '../formula-node.model';
import {
  AUTOCOLLAPSE_THRESHOLD,
  countFormulaNodes,
  getFunctionDisplay,
  PseudoCodeDisplay,
} from '../formula-pseudocode.util';
import {
  origineMot,
  provenanceAvertissements,
} from '../../../../../shared/provenance/provenance.util';
import {
  etatDeCalcul,
  FormulaViewContext,
  iconeDuVerdict,
  motDuVerdict,
  natureDeLaValeur,
  NatureValeur,
  OperandeValorise,
  texteDeLaValeur,
  texteOperande,
  TonBadge,
  tonDuVerdict,
  valeurDuNoeud,
  VerdictCondition,
  verdictDeCondition,
} from '../formula-values.util';

export interface ExpandAllSignal {
  nonce: number;
  expand: boolean;
}

/** Le genre d'une branche de `SI`, une fois le verdict connu. */
export type MarqueDeBranche = 'prise' | 'ecartee' | null;

@Component({
  selector: 'app-formula-node-view',
  standalone: true,
  imports: [CommonModule, FormulaNodeViewComponent],
  templateUrl: './formula-node-view.component.html',
  styleUrls: ['../formula-view.scss'],
  // Le composant ne doit pas introduire de boîte propre : les puces et le texte
  // pseudo-code doivent s'enchaîner dans le flux du parent (fonction infixe,
  // cellule de tableau, ligne de formule dépliée...).
  host: { class: 'contents' },
})
export class FormulaNodeViewComponent implements OnChanges {
  @Input() node!: FormulaNode;
  /** Les définitions, les valeurs et le mode — partagés par tout l'arbre. */
  @Input() ctx!: FormulaViewContext;
  @Input() expandAll: ExpandAllSignal | null = null;
  /** Ce nœud est dans une branche que le calcul n'a pas prise. */
  @Input() nonPrise = false;

  expanded = false;

  /**
   * Tout ce qui est dérivé est **mémoïsé ici**, et non rendu par un getter.
   *
   * Un getter qui construit un objet rend une référence neuve à chaque cycle
   * de détection de changement ; liée à un `*ngIf … as …`, elle déclenche
   * `NG0100 ExpressionChangedAfterItHasBeenChecked` en mode développement.
   * Ces champs sont recalculés quand `node` ou `ctx` changent — c'est-à-dire
   * quand l'arbre change ou quand les valeurs d'un bâtiment arrivent — et pas
   * à chaque cycle.
   */
  affichage: PseudoCodeDisplay | null = null;
  libelle = '';
  valeur: FormulaValue | null = null;
  nature: NatureValeur | null = null;
  etatCalcul: NatureValeur | null = null;
  verdict: VerdictCondition | null = null;
  /**
   * L'axe 2 du § 4.3 : par quelle porte la valeur est entrée, en suffixe de
   * ligne et jamais en badge. Le mot vient de l'util partagé — une seconde
   * copie divergerait de la première — et vaut « origine inconnue » quand le
   * backend rend `null`, ce qui n'est **pas** « saisie à la main ».
   */
  origine: string | null = null;
  /**
   * `arbitrage` et `maille: groupe`, en toutes lettres.
   *
   * Ce sont les deux signaux les moins intuitifs du lot : les réduire à un
   * glyphe les perd. Ils ne s'affichent que si l'origine est connue — sinon
   * l'util y ajoute l'avertissement d'origine inconnue, qui serait répété sur
   * chaque nœud d'un parc écrit avant la table de provenance ; ce cas-là est
   * dit par le suffixe `origine`.
   */
  avertissementsProvenance: string[] = [];

  private lastExpandAllNonce: number | null = null;
  private defaultApplied = false;

  ngOnChanges(changes: SimpleChanges): void {
    if (changes['node'] || changes['ctx']) {
      this.recalculer();
    }

    // Un signal "tout déplier/replier" explicite prévaut toujours sur l'état
    // par défaut calculé ci-dessous, y compris pour un noeud qui vient d'être
    // révélé pour la première fois (ses deux inputs changent alors ensemble).
    if (changes['expandAll'] && this.expandAll
        && this.expandAll.nonce !== this.lastExpandAllNonce) {
      this.lastExpandAllNonce = this.expandAll.nonce;
      // Exception : « tout déplier » ne déplie PAS un `repeat_ref`. Sa
      // définition est déjà détaillée plus haut, et un graphe de références en
      // losange — le cas normal, pas le cas rare — se redéplierait alors sur
      // chaque branche, ce que la mémoïsation du serveur vient précisément
      // d'éviter.
      if (!(this.expandAll.expand && this.node?.node_type === 'repeat_ref')) {
        this.expanded = this.expandAll.expand;
      }
      this.defaultApplied = true;
    }

    if (changes['node'] && !this.defaultApplied) {
      this.expanded = this.computeDefaultExpanded();
      this.defaultApplied = true;
    }

    // Une branche que le calcul n'a pas prise se replie : c'est la seconde
    // moitié de « repliée et dégradée » du § 4.4.
    if (changes['nonPrise'] && this.nonPrise) {
      this.expanded = false;
    }
  }

  toggle(): void {
    this.expanded = !this.expanded;
  }

  chevron(): string {
    return this.expanded ? 'pi pi-chevron-down' : 'pi pi-chevron-right';
  }

  // --- Valeurs -------------------------------------------------------------

  texteValeur(): string {
    return texteDeLaValeur(this.valeur);
  }

  texteOperande(operande: OperandeValorise): string {
    return texteOperande(operande);
  }

  motDuVerdict(verdict: VerdictCondition): string {
    return motDuVerdict(verdict.etat);
  }

  iconeDuVerdict(verdict: VerdictCondition): string {
    return iconeDuVerdict(verdict.etat);
  }

  tonDuVerdict(verdict: VerdictCondition): TonBadge {
    return tonDuVerdict(verdict.etat);
  }

  /**
   * La branche est-elle prise, écartée, ou ni l'un ni l'autre ?
   *
   * `null` quand le verdict n'est pas établi : on ne marque alors **aucune**
   * branche. Marquer la mauvaise serait pire que ne rien marquer.
   */
  brancheMarquee(branche: 'alors' | 'sinon'): MarqueDeBranche {
    if (!this.verdict || this.verdict.etat === 'indetermine') {
      return null;
    }
    const prise = this.verdict.etat === 'vrai' ? 'alors' : 'sinon';
    return branche === prise ? 'prise' : 'ecartee';
  }

  brancheEcartee(branche: 'alors' | 'sinon'): boolean {
    return this.brancheMarquee(branche) === 'ecartee';
  }

  branchePrise(branche: 'alors' | 'sinon'): boolean {
    return this.brancheMarquee(branche) === 'prise';
  }

  // --- Renvois -------------------------------------------------------------

  /**
   * Le contenu d'une cellule nommée, résolu dans `defs`.
   *
   * N'est appelée que depuis une branche dépliée : c'est le dépliage paresseux
   * par niveau. La référence rendue est celle de la réponse du serveur, donc
   * stable d'un cycle à l'autre.
   */
  contenuDeLaDefinition(): FormulaNode | null {
    const nom = this.nomDuRenvoi();
    if (!nom) {
      return null;
    }
    const def = this.ctx?.defs?.[nom];
    if (!def) {
      return null;
    }
    // Une consolidation **est** un nœud : elle se rend telle quelle.
    return def.node_type === 'consolidation' ? def : def.formula;
  }

  /** `defs` ne porte pas cette définition : à dire, jamais à combler. */
  definitionAbsente(): boolean {
    const nom = this.nomDuRenvoi();
    return !!nom && !this.ctx?.defs?.[nom];
  }

  private nomDuRenvoi(): string | null {
    const n = this.node;
    if (!n) {
      return null;
    }
    return (n.node_type === 'ref' || n.node_type === 'repeat_ref')
      ? n.excel_simple_name
      : null;
  }

  // --- Vocabulaire des renvois --------------------------------------------

  motDeRefType(refType: string): string {
    switch (refType) {
      case 'indicator': return 'indicateur';
      case 'consolidation': return 'consolidation';
      case 'data': return 'étape';
      default: return 'cellule';
    }
  }

  iconeDeRefType(refType: string): string {
    switch (refType) {
      case 'indicator': return 'pi pi-flag';
      case 'consolidation': return 'pi pi-sliders-h';
      case 'data': return 'pi pi-cog';
      default: return 'pi pi-question-circle';
    }
  }

  tonDeRefType(refType: string): TonBadge {
    switch (refType) {
      case 'indicator': return 'ui-badge--success';
      case 'consolidation': return 'ui-badge--warn';
      default: return '';
    }
  }

  // --- Consolidation -------------------------------------------------------

  /** Le genre d'un cas, en français. */
  genreDuCas(cas: ConsolidationCas): string {
    switch (cas.genre) {
      case 'repli': return 'repli';
      case 'reecriture': return 'réécrit';
      default: return 'passage';
    }
  }

  /**
   * Le membre gauche d'un cas, en phrase.
   *
   * Aucune invention : quand le serveur n'a pas reconnu la règle, `cas` vaut
   * `null` et cette méthode n'est jamais appelée.
   */
  phraseDuCas(cas: ConsolidationCas): string {
    if (cas.condition === null) {
      return 'sinon';
    }
    if (cas.genre === 'repli'
        && (cas.valeur_comparee === '' || cas.valeur_comparee === null)) {
      return 'si la saisie est vide';
    }
    if (cas.valeur_comparee === null) {
      return 'si la condition est vraie';
    }
    const op = cas.operateur ?? '=';
    if (op === '=' || op === '==') {
      return `si la saisie vaut « ${cas.valeur_comparee} »`;
    }
    return `si la saisie ${op} « ${cas.valeur_comparee} »`;
  }

  /**
   * Le cas rend la saisie elle-même : on écrit « la saisie » plutôt que de
   * répéter le nom du champ, qui est déjà dans l'en-tête du nœud.
   */
  donneEstLaSaisie(cas: ConsolidationCas, inputRef: string | null): boolean {
    if (cas.genre !== 'passage' || !inputRef) {
      return false;
    }
    const donne = cas.donne;
    return (donne.node_type === 'input' || donne.node_type === 'ref'
            || donne.node_type === 'repeat_ref')
      && donne.excel_simple_name === inputRef;
  }

  // --- Interne -------------------------------------------------------------

  private recalculer(): void {
    const n = this.node;
    this.affichage = n && n.node_type === 'function'
      ? getFunctionDisplay(n.function_name, n.operateur)
      : null;
    this.libelle = this.calculerLibelle();
    this.valeur = valeurDuNoeud(n, this.ctx);
    this.nature = natureDeLaValeur(this.valeur);
    this.etatCalcul = etatDeCalcul(this.valeur);
    const provenance = this.valeur?.provenance ?? null;
    this.origine = provenance ? origineMot(provenance) : null;
    this.avertissementsProvenance = provenance && provenance.origine
      ? provenanceAvertissements(provenance)
      : [];
    this.verdict = (n && n.node_type === 'function' && this.affichage?.kind === 'if')
      ? verdictDeCondition(n.arguments[0], this.ctx)
      : null;
  }

  private calculerLibelle(): string {
    const n = this.node;
    if (!n) {
      return '';
    }
    switch (n.node_type) {
      case 'input':
      case 'ref':
      case 'repeat_ref':
      case 'cycle_ref':
        return n.name ?? n.excel_simple_name;
      case 'consolidation':
        return n.input_name ?? n.excel_simple_name;
      case 'unresolved_ref':
        return n.excel_simple_name;
      case 'truncated':
        return n.excel_simple_name ?? '';
      case 'range':
        return n.catalog;
      default:
        return '';
    }
  }

  private computeDefaultExpanded(): boolean {
    const n = this.node;
    if (!n) {
      return true;
    }
    if (this.nonPrise) {
      return false;
    }
    switch (n.node_type) {
      case 'ref':
        // Une cellule nommée est une abstraction : on ne résout sa définition
        // qu'à la demande. C'est le dépliage paresseux par niveau.
        return false;
      case 'repeat_ref':
        // Déjà détaillée plus haut : jamais dépliée d'office.
        return false;
      case 'consolidation':
        // Les cas sont le propos du nœud. La formule brute d'une règle non
        // reconnue, elle, ne s'ouvre qu'à la demande.
        return n.cas !== null;
      case 'function':
        // Une branche démarre repliée si son sous-arbre est trop volumineux
        // pour être digeste d'un coup (ex. RECHERCHEV à 4 niveaux).
        return countFormulaNodes(n) <= AUTOCOLLAPSE_THRESHOLD;
      case 'concat_list':
        return n.items.length <= AUTOCOLLAPSE_THRESHOLD;
      default:
        return true;
    }
  }
}
