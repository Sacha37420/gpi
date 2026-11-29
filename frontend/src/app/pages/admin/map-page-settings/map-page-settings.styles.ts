/**
 * Les classes `mps-*` communes au paramétrage de la page carte et à ses
 * sous-éditeurs (règles, données affichées, échelle, flux WFS).
 *
 * Les styles d'un composant Angular ne descendent pas dans ses enfants
 * (encapsulation émulée) : déclarées dans le seul parent, ces classes
 * laissaient les sous-éditeurs sans mise en forme — jusqu'aux pastilles de
 * couleur de l'échelle, qui n'avaient plus ni taille ni bordure. Chaque
 * composant reprend donc cette feuille.
 */
export const STYLES_MPS = `
  .mps-ok { color: #1e7b34; font-size: 12px; }
  .mps-ko { color: #b02020; font-size: 12px; }
  .mps-details { margin: 8px 0; padding-left: 18px; color: #b02020; font-size: 12px; }
  .mps-avertissements { margin: 8px 0; padding-left: 18px; color: #8a6d00; font-size: 12px; }
  .mps-aide { font-size: 12px; color: #5b6770; margin: 0 0 8px; }
  .mps-ligne { display: flex; align-items: center; gap: 8px; font-size: 13px; margin: 6px 0; }
  .mps-table { width: 100%; border-collapse: collapse; font-size: 12px; margin: 8px 0; }
  .mps-table th, .mps-table td { border: 1px solid #eceff2; padding: 4px; text-align: left; }
  .mps-table input { width: 100%; box-sizing: border-box; }
  .mps-pastille { display: inline-block; width: 12px; height: 12px; border-radius: 2px;
                  border: 1px solid #c9d1d9; }
  .mps-formule { font-size: 12px; font-family: monospace; color: #33414d;
                 background: #f5f7f9; border-radius: 4px; padding: 6px 8px;
                 margin: 8px 0 0; overflow-wrap: anywhere; }
`;
