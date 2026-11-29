import { FICHES_DEFAUT, RapportParc } from './rapport-template.model';

/**
 * Le plan livré avec l'application : le tableau de bord actuel, puis un
 * chapitre par méthode de calcul, puis les fiches des bâtiments critiques.
 *
 * **Il doit passer le gardien sans une erreur et sans un avertissement.**
 * `test_rapport.PlanParDefautTest` l'exige, pour la même raison que pour les
 * deux autres templates par défaut : un gardien qui avertirait sur le plan
 * livré apprendrait à l'utilisateur à ignorer ses avertissements.
 *
 * Deux conséquences de cette exigence, à connaître avant de le retoucher :
 *
 * - **aucun chiffre écrit à la main** dans les textes, pas même une date. Tout
 *   passe par un placeholder, sans quoi le gardien avertit — et il a raison :
 *   un chiffre écrit ici ne serait jamais recalculé ;
 * - **les quatre éléments cités sont en `parameters: 'auto'`**
 *   (`default-dashboard-template.const.ts`), ce qui leur permet de suivre
 *   chaque méthode. Un élément à liste explicite reproduit par méthode est
 *   averti : sous une autre méthode, son intersection avec la liste blanche
 *   peut être vide.
 *
 * Les identifiants cités sont ceux du tableau de bord par défaut. Un groupe qui
 * a enregistré le sien doit citer les siens : le gardien refuse un identifiant
 * absent du `globaltemplate` du groupe, parce qu'un plan n'en définit aucun.
 */
export const DEFAULT_RAPPORT_TEMPLATE: RapportParc = {
  version: '1.0',

  couverture: {
    titre: "Rapport d'analyse du parc",
    sous_titre: '{{parc.filtre_principal}} — instantané du {{parc.date}}',
  },

  sommaire: true,

  pied: 'Parc de {{parc.effectif}} bâtiments — instantané du {{parc.date}}',

  croisement: {
    kind_id: -1,
    methode: 'auto',
    classes: null,
    completude_min: 0.6,
    pires: FICHES_DEFAUT,
  },

  fiches: {
    nombre: FICHES_DEFAUT,
    gabarit: 'groupe',
  },

  // `chapitres_par_methode` est volontairement absent : le chapitre répété
  // parcourt alors les méthodes du groupe, telles que le serveur les rend.
  sections: [
    {
      id: 'introduction',
      type: 'texte',
      titre: 'Ce que décrit ce rapport',
      contenu:
        '<p>Ce rapport décrit un parc de {{parc.effectif}} bâtiments, tel qu\'il ' +
        'était le {{parc.date}}. Tous ses chiffres viennent du même instantané : ' +
        'deux figures côte à côte décrivent donc le même parc au même moment.</p>' +
        '<p>Sélection : {{parc.filtre_principal}}. Chaque indicateur est catégorisé ' +
        'avec les seuils et le sens déclarés par sa propre méthode de calcul ; un ' +
        'bâtiment dont le calcul n\'a pas conclu est compté comme incomplet, jamais ' +
        'comme bon.</p>',
    },
    {
      id: 'synthese',
      type: 'synthese',
      titre: 'Synthèse : familles de profils et bâtiments les plus critiques',
      montrer: ['classes', 'classement', 'non_analysables'],
    },
    {
      id: 'methode-du-croisement',
      type: 'texte',
      titre: 'Comment les familles et le classement ont été obtenus',
      contenu:
        '<p>Le classement répond à « lesquels » : il ordonne les bâtiments par la ' +
        'moyenne de leurs classes de sévérité, au sens des seuils de chaque méthode. ' +
        'Les familles répondent à « pourquoi pas les mêmes raisons » : elles ' +
        'regroupent les bâtiments par la <em>forme</em> de leur profil, sur des ' +
        'écarts au parc.</p>' +
        '<p>Regroupement obtenu par {{croisement.methode}}, en ' +
        '{{croisement.classes}} familles sur {{croisement.effectif}} bâtiments ; ' +
        '{{croisement.ecartes}} ont été écartés faute d\'être assez renseignés, et ' +
        'ils sont nommés plus haut. Sur des notes fortement corrélées, un ' +
        'regroupement retrouve surtout un axe de sévérité globale : son apport est ' +
        'de nommer des familles, pas de désigner les pires.</p>',
    },
    {
      id: 'vue-ensemble',
      type: 'chapitre',
      titre: "Vue d'ensemble — l'indicateur final de chaque méthode",
      kind_id: -1,
      elements: ['radar_global', 'stat_summary', 'box_charts', 'pie_charts'],
    },
    {
      id: 'par-methode',
      type: 'chapitre',
      titre: '{{methode.nom}}',
      kind_id: 'chaque',
      elements: ['radar_global', 'stat_summary', 'box_charts', 'pie_charts'],
    },
    {
      id: 'fiches-critiques',
      type: 'fiches',
      titre: "Cartes d'identité des bâtiments les plus critiques",
      source: 'pires',
    },
  ],
};
