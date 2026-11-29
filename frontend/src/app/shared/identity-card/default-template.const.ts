import { CardTemplate } from './identity-card-template.model';

// Template par défaut reproduisant exactement la carte d'identité de singular_analyse v1.
// Stocker ce JSON dans usergroup.template via groupsetidtemplate pour le personnaliser par groupe.
export const DEFAULT_CARD_TEMPLATE: CardTemplate = {
  version: '1.0',
  card: {
    max_width_px: 1200,
    grid_cols: 12,
    gap_px: 20,
    background_color: '#ffffff',
    border_radius_px: 12,
    padding_px: 20
  },
  elements: [
    // ── Ligne 1 : en-tête identifiant bâtiment ──────────────────────────
    {
      id: 'header',
      type: 'html',
      position: { col: 1, col_span: 12, order: 1 },
      content: `<h3 style="margin:0 0 20px 0;color:#2c3e50;border-bottom:3px solid #3498db;padding-bottom:10px;font-size:20px;">
        🏢 {{id_site}} - {{id_batiment}}{{section_suffix}}
      </h3>`,
      fields: [
        { placeholder: '{{id_site}}',       field: '$id_site' },
        { placeholder: '{{id_batiment}}',   field: '$id_batiment' },
        { placeholder: '{{section_suffix}}', field: '$id_section', fallback: '' }
      ]
    },

    // ── Ligne 2 col 1-3 : photo ─────────────────────────────────────────
    {
      id: 'photo',
      type: 'image',
      position: { col: 1, col_span: 3, order: 2 },
      field: 'admin.photo',
      alt: 'Photo du bâtiment',
      height_px: 200,
      object_fit: 'cover'
    },

    // ── Ligne 2 col 4-12 : données administratives ──────────────────────
    {
      id: 'admin_info',
      type: 'html',
      position: { col: 4, col_span: 9, order: 2 },
      content: `<div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;">
        <div style="padding:10px;background:#f8f9fa;border-radius:6px;">
          <div style="font-weight:600;color:#495057;font-size:11px;margin-bottom:4px;">🏛️ Établissement</div>
          <div style="color:#212529;font-size:13px;">{{nom_etablissement}}</div>
        </div>
        <div style="padding:10px;background:#f8f9fa;border-radius:6px;">
          <div style="font-weight:600;color:#495057;font-size:11px;margin-bottom:4px;">🎯 Usage</div>
          <div style="color:#212529;font-size:13px;">{{usage}}</div>
        </div>
        <div style="padding:10px;background:#f8f9fa;border-radius:6px;">
          <div style="font-weight:600;color:#495057;font-size:11px;margin-bottom:4px;">📍 Adresse</div>
          <div style="color:#212529;font-size:13px;">{{adresse}}</div>
        </div>
        <div style="padding:10px;background:#f8f9fa;border-radius:6px;">
          <div style="font-weight:600;color:#495057;font-size:11px;margin-bottom:4px;">🏘️ Commune</div>
          <div style="color:#212529;font-size:13px;">{{commune}}</div>
        </div>
        <div style="padding:10px;background:#f8f9fa;border-radius:6px;">
          <div style="font-weight:600;color:#495057;font-size:11px;margin-bottom:4px;">👤 Gestionnaire</div>
          <div style="color:#212529;font-size:13px;">{{gestionnaire}}</div>
        </div>
        <div style="padding:10px;background:#f8f9fa;border-radius:6px;">
          <div style="font-weight:600;color:#495057;font-size:11px;margin-bottom:4px;">📅 Année construction</div>
          <div style="color:#212529;font-size:13px;">{{annee_construction}}</div>
        </div>
        <div style="padding:10px;background:#f8f9fa;border-radius:6px;">
          <div style="font-weight:600;color:#495057;font-size:11px;margin-bottom:4px;">👥 Occupants</div>
          <div style="color:#212529;font-size:13px;">{{nombre_occupants}}</div>
        </div>
        <div style="padding:10px;background:#f8f9fa;border-radius:6px;">
          <div style="font-weight:600;color:#495057;font-size:11px;margin-bottom:4px;">📏 Surface (m²)</div>
          <div style="color:#212529;font-size:13px;">{{surface}}</div>
        </div>
      </div>`,
      fields: [
        { placeholder: '{{nom_etablissement}}',  field: 'admin.nomEtablissement',   fallback: '<em style="color:#999">Non renseigné</em>' },
        { placeholder: '{{usage}}',              field: 'admin.usage',              fallback: '<em style="color:#999">Non renseigné</em>' },
        { placeholder: '{{adresse}}',            field: 'admin.adresse',            fallback: '<em style="color:#999">Non renseigné</em>' },
        { placeholder: '{{commune}}',            field: 'admin.commune',            fallback: '<em style="color:#999">Non renseigné</em>' },
        { placeholder: '{{gestionnaire}}',       field: 'admin.gestionnaire',       fallback: '<em style="color:#999">Non renseigné</em>' },
        { placeholder: '{{annee_construction}}', field: 'admin.anneeConstruction',  fallback: '<em style="color:#999">Non renseigné</em>' },
        { placeholder: '{{nombre_occupants}}',   field: 'admin.nombreOccupants',    fallback: '<em style="color:#999">Non renseigné</em>' },
        { placeholder: '{{surface}}',            field: 'admin.surface',            fallback: '<em style="color:#999">Non renseigné</em>' }
      ]
    },

    // ── Ligne 3 : alertes ────────────────────────────────────────────────
    {
      id: 'alerts',
      type: 'alert',
      position: { col: 1, col_span: 12, order: 3 },
      parameters: 'auto',
      auto_pattern: '^alerte',
      title: '⚠️ Alertes détectées'
    },

    // ── Ligne 4 : radar chart ────────────────────────────────────────────
    {
      id: 'radar',
      type: 'plotly_radar',
      position: { col: 1, col_span: 12, order: 4 },
      height_px: 450,
      config: {
        radial_range: [1, 4],
        background_zones: [
          { rMin: 3.5, rMax: 4,   color: 'rgba(231, 76, 60, 0.50)' },
          { rMin: 2.5, rMax: 3.5, color: 'rgba(243, 156, 18, 0.50)' },
          { rMin: 1.5, rMax: 2.5, color: 'rgba(241, 196, 15, 0.50)' },
          { rMin: 1,   rMax: 1.5, color: 'rgba(46, 204, 113, 0.50)' }
        ],
        traces: [
          {
            label: 'Valeurs réelles',
            value_type: 'actual',
            color: '#3498db',
            fill_color: 'rgba(52, 152, 219, 0.2)'
          },
          {
            label: 'Valeurs potentielles',
            value_type: 'potential',
            color: '#27ae60',
            fill_color: 'rgba(39, 174, 96, 0.2)'
          }
        ],
        axes: 'auto',
        auto_pattern: '^(NOTE|Note|note|QUOTE|Quote|quote|COTATION|Cotation|cotation)'
      }
    },

    // ── Ligne 5 : conseils ───────────────────────────────────────────────
    {
      id: 'advices',
      type: 'advice',
      position: { col: 1, col_span: 12, order: 5 },
      parameters: 'auto',
      auto_pattern: '^conseil',
      title: '💡 Conseils d\'amélioration'
    }
  ]
};
