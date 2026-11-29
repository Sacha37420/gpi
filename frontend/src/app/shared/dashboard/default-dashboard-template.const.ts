import { DashboardTemplate } from './dashboard-template.model';

const BG_ZONES = [
  { rMin: 3.5, rMax: 4,   color: 'rgba(231, 76,  60,  0.50)' },
  { rMin: 2.5, rMax: 3.5, color: 'rgba(243, 156, 18,  0.50)' },
  { rMin: 1.5, rMax: 2.5, color: 'rgba(241, 196, 15,  0.50)' },
  { rMin: 1,   rMax: 1.5, color: 'rgba(46,  204, 113, 0.50)' }
];

const PIE_COLORS: Record<string, string> = {
  'Incomplets':    '#95a5a6',
  'Très bons':     '#2ecc71',
  'Bons':          '#f1c40f',
  'Mauvais':       '#f39c12',
  'Très mauvais':  '#e74c3c'
};

export const DEFAULT_DASHBOARD_TEMPLATE: DashboardTemplate = {
  version: '1.0',
  dashboard: {
    max_width_px: 1400,
    grid_cols:    12,
    gap_px:       20,
    background_color: '#f5f7fa',
    padding_px:   0
  },
  elements: [
    // ── 1. Radar global ──────────────────────────────────────────────────────
    {
      id:   'radar_global',
      type: 'radar_global',
      position: { col: 1, col_span: 12, order: 1 },
      title: '📊 Vue d\'ensemble — Moyennes de tous les indicateurs',
      parameters: 'auto',
      auto_pattern: '.*',
      height_px: 600,
      radial_range: [1, 4],
      background_zones: BG_ZONES,
      datasets: {
        no_filter:        { show: true, label: 'Parc entier',             color: '#3498db', fill_color: 'rgba(52,152,219,0.2)' },
        principal_filter: { show: true, label: 'Sélection mots-clés',     color: '#27ae60', fill_color: 'rgba(39,174,96,0.2)'  },
        secondary_filter: { show: true, label: 'Sélection indicateurs',   color: '#e74c3c', fill_color: 'rgba(231,76,60,0.2)'  }
      }
    },

    // ── 2. Tableau de statistiques ───────────────────────────────────────────
    {
      id:   'stat_summary',
      type: 'stat_summary',
      position: { col: 1, col_span: 12, order: 2 },
      parameters:   'auto',
      auto_pattern: '.*',
      show_fields:  ['valid_count', 'null_count', 'mean', 'median', 'q1', 'q3', 'min', 'max', 'categories'],
      datasets: { no_filter: true, principal_filter: true, secondary_filter: true }
    },

    // ── 3. Box charts ────────────────────────────────────────────────────────
    {
      id:   'box_charts',
      type: 'box_chart',
      position: { col: 1, col_span: 12, order: 3 },
      parameters:   'auto',
      auto_pattern: '.*',
      height_px: 500,
      datasets: {
        no_filter:        { show: true, color: 'rgba(52,152,219,0.7)',  fill_color: 'rgba(52,152,219,0.2)'  },
        principal_filter: { show: true, color: 'rgba(46,204,113,0.7)',  fill_color: 'rgba(46,204,113,0.2)'  },
        secondary_filter: { show: true, color: 'rgba(231,76,60,0.7)',   fill_color: 'rgba(231,76,60,0.2)'   }
      }
    },

    // ── 4. Camemberts ────────────────────────────────────────────────────────
    {
      id:   'pie_charts',
      type: 'pie_chart',
      position: { col: 1, col_span: 12, order: 4 },
      parameters:      'auto',
      auto_pattern:    '.*',
      height_px:       480,
      category_colors: PIE_COLORS,
      datasets: { no_filter: true, principal_filter: true, secondary_filter: true }
    }
  ]
};
