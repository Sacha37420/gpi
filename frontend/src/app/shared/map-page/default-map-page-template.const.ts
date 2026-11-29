// ============================================================
// Template de page carte livré par défaut
//
// `bulle_clic` reproduit EXACTEMENT la bulle écrite en dur dans
// createBuildingMarker (map.component.ts) : mêmes six lignes, mêmes libellés,
// même repli « N/A ». Un groupe qui n'a pas de template voit donc la page
// qu'il voyait, et la seule nouveauté visible est l'infobulle de survol —
// qui n'existait pas.
//
// Ce fichier est la référence : sa transcription Python vit dans
// backend/pyabcd/api/v1/display/test_display.py, et le test qui compte vérifie
// qu'il passe le gardien sans erreur NI avertissement.
// ============================================================

import { MapPageTemplate } from './map-page-template.model';

export const DEFAULT_MAP_PAGE_TEMPLATE: MapPageTemplate = {
  version: '1.0',

  // Aucune catégorie : la liste des fonds reste plate, comme aujourd'hui.
  // Un administrateur en ajoute depuis le paramétrage de la page carte.
  categories: [],
  sans_categorie: { libelle: 'Toutes les cartes' },

  bulle_clic: {
    content: [
      '<b>Usage :</b> {{usage}}<br>',
      '<b>Nom établissement :</b> {{nom}}<br>',
      '<b>Adresse :</b> {{adresse}}<br>',
      '<b>Commune :</b> {{commune}}<br>',
      '<b>Identifiant :</b> {{identifiant}}<br>',
      '<b>{{parametre}} :</b> {{valeur}}',
    ].join(''),
    fields: [
      { placeholder: '{{usage}}', field: 'Usage', fallback: 'N/A' },
      { placeholder: '{{nom}}', field: 'Nom établissement', fallback: 'N/A' },
      { placeholder: '{{adresse}}', field: 'adresse', fallback: 'N/A' },
      { placeholder: '{{commune}}', field: 'Commune', fallback: 'N/A' },
      { placeholder: '{{identifiant}}', field: 'Identifiant Complet', fallback: 'N/A' },
      { placeholder: '{{parametre}}', field: '$parametre', fallback: '' },
      { placeholder: '{{valeur}}', field: '$valeur', fallback: 'N/A' },
    ],
  },

  // Le survol ne répète pas le clic : un nom et la valeur affichée, de quoi
  // balayer une carte sans cliquer. Au-delà de 400 caractères, le gardien
  // avertit — une infobulle qui suit la souris et masque la carte ne sert
  // plus à rien.
  bulle_survol: {
    content: '<b>{{nom}}</b><br>{{parametre}} : {{valeur}}',
    fields: [
      { placeholder: '{{nom}}', field: 'Nom établissement', fallback: 'Sans nom' },
      { placeholder: '{{parametre}}', field: '$parametre', fallback: '' },
      { placeholder: '{{valeur}}', field: '$valeur', fallback: 'N/A' },
    ],
  },

  // Fermé par défaut, et le serveur le vérifie : un réglage d'activation
  // s'active.
  deplacement: { actif: false, confirmer: true },
};
