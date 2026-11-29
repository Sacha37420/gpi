// ============================================================
// Traduction d'un nom de fonction de l'AST (toujours en anglais — cf.
// `ExcelParser._FR_TO_EN`) vers sa forme d'affichage en pseudo-code français.
//
// RECTIFICATIF — ce commentaire affirmait « le moteur de calcul
// (ExcelCalculator) supporte ~80 fonctions ». C'était le compte de la table de
// **ré-export** vers Excel (`FormulaGenerator._map_function_name`), qui ne dit
// rien de ce qui s'évalue : une formule peut s'importer, s'afficher, se
// ré-exporter, et échouer au calcul.
//
// Le vrai compte, lu dans
// `backend/pyabcd/api/v1/Excel/function_registry.py` :
//
//   • `MOTEUR_PYTHON` dispatche **33 noms**. Seize d'entre eux sont des
//     symboles d'opérateur ou des alias — `+ - * / & = == < > <= >=`, plus
//     `DIFF`, `MULT`, `DIV`, `CONCAT`, `AVERAGE`.
//   • Sept paires se recouvrent (SUM/+, DIFF/-, MULT/*, DIV//, CONCAT/&,
//     =/==, MEAN/AVERAGE), d'où **26 opérations réellement évaluables**.
//   • `MOTEUR_SQL`, qui est le moteur **par défaut**, en connaît moins
//     encore : `OR`, `NOT`, `SQRT` et `HLOOKUP` y manquent, et leur seule
//     présence fait basculer le kind entier en repli Python.
//   • `<>` et `XLOOKUP` se parsent et se ré-exportent sans qu'aucun moteur ne
//     les évalue ; une soixantaine de noms français (`ARRONDI`, `PLAFOND`,
//     `NB.SI`…) sont acceptés à l'import et implémentés par personne.
//
// `function_registry.py` est l'**autorité unique** depuis le lot 0 : c'est lui
// qui pose `operateur`, `evaluable` et `moteur` sur chaque nœud `function` de
// l'arbre. Cette table-ci ne décide donc plus de rien — elle ne fait que
// nommer en français ce que le registre déclare, et ne doit jamais servir à
// deviner si une fonction s'évalue.
// ============================================================

import { FormulaNode } from './formula-node.model';

export type PseudoCodeDisplay =
  | { kind: 'if' }
  | { kind: 'infix'; operator: string }
  | { kind: 'unary'; operator: string }
  | { kind: 'prefix'; label: string };

/**
 * Les opérateurs, rendus en infixe.
 *
 * `<>` y figure désormais : il **se parse et se ré-exporte**, il existe donc
 * en base, et il faut pouvoir le lire à l'écran pour comprendre pourquoi la
 * cellule échoue au calcul. Le badge « non évaluable » du nœud dit la
 * conséquence ; ce signe-ci dit seulement ce qui est écrit.
 */
const INFIX_OPERATORS: Readonly<Record<string, string>> = {
  '+': '+',
  '-': '−',
  '*': '×',
  '/': '÷',
  '&': '&',
  '=': '=',
  '==': '=',
  '<': '<',
  '>': '>',
  '<=': '≤',
  '>=': '≥',
  '<>': '≠',
};

/**
 * Le nom français des fonctions, pour l'affichage en préfixe.
 *
 * Couvre ce que le registre déclare, en trois blocs : ce qui s'évalue, ce qui
 * est connu de la chaîne mais qu'aucun moteur n'évalue, et les cibles
 * françaises acceptées à l'import et implémentées par personne. Un nom absent
 * de cette table s'affiche tel quel — en anglais, donc visiblement non
 * traduit, ce qui vaut mieux qu'un libellé inventé.
 */
const PREFIX_LABELS: Readonly<Record<string, string>> = {
  // --- Évaluables (registry.MOTEUR_PYTHON / MOTEUR_SQL) ---
  SUM: 'SOMME',
  DIFF: 'DIFFÉRENCE',
  MULT: 'PRODUIT',
  DIV: 'QUOTIENT',
  CONCAT: 'CONCAT',
  MEAN: 'MOYENNE',
  AVERAGE: 'MOYENNE',
  AND: 'ET',
  OR: 'OU',
  INT: 'ENT',
  ABS: 'ABS',
  SQRT: 'RACINE',
  POWER: 'PUISSANCE',
  MAX: 'MAX',
  MIN: 'MIN',
  VLOOKUP: 'RECHERCHEV',
  HLOOKUP: 'RECHERCHEH',
  RSQ: 'COEFFICIENT.DETERMINATION',
  SUMPRODUCT: 'SOMMEPROD',

  // --- Connues de la chaîne, évaluées par aucun moteur ---
  XLOOKUP: 'RECHERCHEX',

  // --- Cibles françaises acceptées à l'import, implémentées par personne ---
  MEDIAN: 'MEDIANE',
  ROUND: 'ARRONDI',
  ROUNDUP: 'ARRONDI.SUP',
  ROUNDDOWN: 'ARRONDI.INF',
  CEILING: 'PLAFOND',
  FLOOR: 'PLANCHER',
  TRUNC: 'TRONQUE',
  PRODUCT: 'PRODUIT',
  SIGN: 'SIGNE',
  GCD: 'PGCD',
  LCM: 'PPCM',
  RAND: 'ALEA',
  DEGREES: 'DEGRES',
  STDEV: 'ECARTYPE',
  STDEVP: 'ECARTYPEP',
  LARGE: 'GRANDE.VALEUR',
  SMALL: 'PETITE.VALEUR',
  RANK: 'RANG',
  COUNT: 'NB',
  COUNTA: 'NBVAL',
  COUNTBLANK: 'NB.VIDE',
  COUNTIF: 'NB.SI',
  COUNTIFS: 'NB.SI.ENS',
  SUMIF: 'SOMME.SI',
  SUMIFS: 'SOMME.SI.ENS',
  AVERAGEIF: 'MOYENNE.SI',
  AVERAGEIFS: 'MOYENNE.SI.ENS',
  IFERROR: 'SIERREUR',
  IFS: 'SI.CONDITIONS',
  MATCH: 'EQUIV',
  OFFSET: 'DECALER',
  CHOOSE: 'CHOISIR',
  LEFT: 'GAUCHE',
  RIGHT: 'DROITE',
  MID: 'STXT',
  LEN: 'NBCAR',
  UPPER: 'MAJUSCULE',
  LOWER: 'MINUSCULE',
  PROPER: 'NOMPROPRE',
  TRIM: 'SUPPRESPACE',
  SEARCH: 'CHERCHE',
  FIND: 'TROUVE',
  REPLACE: 'REMPLACER',
  SUBSTITUTE: 'SUBSTITUE',
  TEXT: 'TEXTE',
  VALUE: 'CNUM',
  CONCATENATE: 'CONCATENER',
  YEAR: 'ANNEE',
  MONTH: 'MOIS',
  DAY: 'JOUR',
  HOUR: 'HEURE',
  SECOND: 'SECONDE',
  WEEKDAY: 'JOURSEM',
  WEEKNUM: 'NO.SEMAINE',
  EOMONTH: 'FIN.MOIS',
  EDATE: 'MOIS.DECALER',
  NETWORKDAYS: 'NB.JOURS.OUVRES',
  WORKDAY: 'SERIE.JOUR.OUVRE',
  PMT: 'VPM',
  PV: 'VA',
  FV: 'VC',
  NPER: 'NPM',
  RATE: 'TAUX',
  NPV: 'VAN',
  IRR: 'TRI',
};

/** Les unaires, qui ne sont ni des mots-clés ni des infixes. */
const PREFIX_UNARY: Readonly<Record<string, string>> = {
  NOT: 'NON',
  NEG: '−',
};

/**
 * La forme d'affichage d'un nœud `function`.
 *
 * `operateur` vient du nœud, donc du registre backend : c'est lui qui décide
 * de l'infixe, et non plus une reconnaissance de forme côté navigateur. Un
 * symbole inconnu de la table d'infixes s'affiche tel quel plutôt que d'être
 * traité comme une fonction nommée.
 */
export function getFunctionDisplay(functionName: string, operateur: boolean): PseudoCodeDisplay {
  const brut = (functionName || '').trim();
  const fn = brut in INFIX_OPERATORS ? brut : brut.toUpperCase();

  if (fn === 'IF') {
    return { kind: 'if' };
  }
  if (fn in PREFIX_UNARY) {
    return { kind: 'unary', operator: PREFIX_UNARY[fn] };
  }
  if (operateur || fn in INFIX_OPERATORS) {
    return { kind: 'infix', operator: INFIX_OPERATORS[fn] ?? fn };
  }
  return { kind: 'prefix', label: PREFIX_LABELS[fn] ?? fn };
}

/**
 * Compte grossièrement la taille d'un sous-arbre pour décider s'il démarre
 * replié.
 *
 * Les renvois (`ref`, `repeat_ref`) comptent pour 1 : leur définition vit
 * dans `defs` et n'est résolue qu'au dépliage — c'est tout l'intérêt du
 * dépliage paresseux, et la compter ici reviendrait à parcourir le graphe
 * entier pour décider de l'affichage du premier niveau.
 */
export function countFormulaNodes(node: FormulaNode): number {
  switch (node.node_type) {
    case 'function':
      return 1 + node.arguments.reduce((total, arg) => total + countFormulaNodes(arg), 0);
    case 'concat_list':
      return 1 + node.items.reduce((total, item) => total + countFormulaNodes(item), 0);
    case 'consolidation':
      return 1 + (node.cas ?? []).reduce(
        (total, cas) => total
          + (cas.condition ? countFormulaNodes(cas.condition) : 0)
          + countFormulaNodes(cas.donne),
        0);
    default:
      return 1;
  }
}

/** Au-delà de cette taille, une branche de l'arbre démarre repliée. */
export const AUTOCOLLAPSE_THRESHOLD = 20;
