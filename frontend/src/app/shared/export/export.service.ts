import { Injectable } from '@angular/core';
//@ts-ignore
import * as Plotly from 'plotly.js-dist-min';
import * as echarts from 'echarts/core';
import { jsPDF } from 'jspdf';
import html2canvas from 'html2canvas';
//@ts-ignore
import { saveAs } from 'file-saver';
import { escapeHtml } from '../utils/html-escape';

/** La couverture d'un document exporté. */
export interface CouvertureExport {
  titre: string;
  sousTitre?: string;
  /**
   * Une ligne par fait : effectif du parc, date de l'instantané, filtres. Du
   * texte déjà mis en forme par l'appelant — le service n'invente aucun chiffre
   * et n'en met aucun en forme, faute de savoir d'où il vient.
   */
  lignes: string[];
}

/** Une section à rastériser : son id dans le DOM, et son titre au sommaire. */
export interface SectionExport {
  id: string;
  /** Vide : la section est rastérisée mais ne figure pas au sommaire. */
  titre: string;
}

/** Un document à exporter section par section. */
export interface DocumentExport {
  /** La racine du document. Clonée **une fois**, pour tout l'export. */
  racine: HTMLElement;
  /** Les sections à rastériser, dans l'ordre du document. */
  sections: SectionExport[];
  /** Ids de tous les conteneurs de graphiques du document. */
  chartIds: string[];
  /** `null` : pas de page de couverture. */
  couverture: CouvertureExport | null;
  /** Un sommaire avec les numéros de page réels. */
  sommaire: boolean;
  /** Répété en pied de chaque page, à gauche ; le numéro de page va à droite. */
  pied: string;
  filename: string;
  /** Pour écrire l'avancement : un appel par section, pas un par graphique. */
  etape?: (texte: string) => void;
}

/** Ce qu'un export sectionné rapporte de lui-même. */
export interface ResultatExport {
  pages: number;
  /**
   * Les sections qui n'ont pas pu être posées : absentes du DOM, ou rastérisées
   * en une image vide. **À afficher.** Une section manquante dans un PDF ne se
   * voit pas — le document a l'air complet, il porte un sommaire, et c'est
   * précisément ce qui le rendrait trompeur.
   */
  sectionsManquees: string[];
}

/**
 * Export générique d'un élément du DOM (fiche bâtiment, tableau de bord…) vers un
 * fichier HTML autonome ou un PDF, valeurs et graphiques déjà résolus/figés
 * dans le fichier (aucune dépendance à l'application ou au réseau à l'ouverture).
 *
 * **Trois moteurs de rendu, et pourquoi il faut les connaître tous les trois.**
 * Un export HTML part d'un `cloneNode` du DOM. Or un clone de `<canvas>` ne
 * copie PAS son bitmap : il arrive vide. Tout graphique dessiné sur un canvas
 * doit donc être remplacé, dans le clone, par une image rasterisée depuis
 * l'original — c'est le rôle de `freezeCharts`, et il n'y a pas de repli
 * possible, un canvas cloné n'étant pas « dégradé » mais blanc.
 *
 * Les trois moteurs employés par l'application, dans l'ordre où ils sont
 * essayés :
 *
 *  1. **Plotly** (radars, boîtes, camemberts, distributions) — `Plotly.toImage`.
 *  2. **ECharts** (météo, température du sol, séries temporelles) —
 *     `getInstanceByDom(...).getDataURL()`.
 *  3. **Canvas brut, dont WebGL/three.js** (flux par paroi, enveloppe 3D) —
 *     `canvas.toDataURL()`. **Celui-là a une condition** : un contexte WebGL
 *     vide son tampon de dessin après chaque image, et `toDataURL` rend alors
 *     un PNG transparent. Le renderer doit être construit avec
 *     `preserveDrawingBuffer: true` — c'est fait dans `mesh-viewer`, le seul
 *     renderer WebGL de l'application (`env-scene` l'enveloppe), et c'est la
 *     raison d'être de ce réglage : le retirer ne casserait rien à l'écran, et
 *     viderait silencieusement les exports.
 *
 * L'ordre n'est pas indifférent : ECharts dessine lui aussi sur un canvas, et
 * serait capté par le cas 3 s'il passait après — en perdant le `pixelRatio` et
 * le fond blanc que `getDataURL` sait poser.
 */
@Injectable({ providedIn: 'root' })
export class ExportService {

  /** Densité des images figées : 2 pour rester net en PDF comme à l'écran. */
  private static readonly PIXEL_RATIO = 2;

  /** Marges du document sectionné, en points PostScript (A4 = 595 × 842 pt). */
  private static readonly MARGE_LATERALE = 28;
  private static readonly MARGE_HAUTE = 28;
  /** Bande réservée au pied de page. Aucune image n'y entre. */
  private static readonly BANDE_PIED = 32;
  /** Entrées de sommaire par page. */
  private static readonly LIGNES_SOMMAIRE = 34;

  /**
   * Hauteur maximale d'un canevas rastérisé, en pixels.
   *
   * Les navigateurs plafonnent la dimension d'un `<canvas>` — 32 767 px chez
   * Chrome et Firefox — et **au-delà ils rendent un canevas vide, sans lever**.
   * Un chapitre long ou une fiche richement garnie y arrive : à l'échelle 2, un
   * nœud de 16 000 px de haut est déjà à la limite. On réduit alors l'échelle au
   * lieu de produire une page blanche. 30 000 plutôt que 32 767 : la marge
   * couvre les arrondis et les plafonds plus bas d'autres moteurs.
   */
  private static readonly HAUTEUR_CANEVAS_MAX = 30000;

  /**
   * Remplace, dans le clone fourni, chaque conteneur de graphique (désigné par
   * son id) par une image statique. Le graphique source doit être toujours monté dans
   * le DOM d'origine : c'est lui qui est capturé, pas le clone. Les graphiques sont
   * indépendants les uns des autres : convertis en parallèle plutôt qu'en séquence.
   */
  private async freezeCharts(clone: HTMLElement, chartIds: string[]): Promise<void> {
    await Promise.all(chartIds.map(async id => {
      const liveEl = document.getElementById(id);
      if (!liveEl) return;

      const cloneEl = clone.querySelector<HTMLElement>(`#${CSS.escape(id)}`);
      if (!cloneEl) return;

      try {
        const dataUrl = await this.snapshot(liveEl);
        // Rien de rendu (élément sans données, onglet jamais ouvert) : on laisse
        // le clone tel quel plutôt que d'y poser une image vide, qui ferait
        // croire à un graphique nul.
        if (!dataUrl) return;
        cloneEl.innerHTML =
          `<img src="${dataUrl}" alt="Graphique" style="max-width:100%;height:auto;display:block;margin:0 auto;">`;
      } catch (e) {
        console.warn(`Export : impossible de convertir le graphique "${id}" en image`, e);
      }
    }));
  }

  /**
   * Une image PNG (data URL) de ce conteneur, quel que soit son moteur de
   * rendu. `null` si rien n'y est dessiné.
   */
  private async snapshot(liveEl: HTMLElement): Promise<string | null> {
    if (liveEl.querySelector('.plotly')) {
      return await Plotly.toImage(liveEl, {
        format: 'png',
        width: liveEl.offsetWidth || 800,
        height: liveEl.offsetHeight || 450
      });
    }

    const instance = this.echartsInstanceIn(liveEl);
    if (instance) {
      // Fond explicitement blanc : le thème de l'application laisse le fond
      // transparent, et un PNG transparent posé sur le PDF blanc perdrait les
      // étiquettes claires.
      return instance.getDataURL({
        type: 'png',
        pixelRatio: ExportService.PIXEL_RATIO,
        backgroundColor: '#ffffff'
      });
    }

    const canvas = liveEl instanceof HTMLCanvasElement
      ? liveEl
      : liveEl.querySelector('canvas');
    if (canvas) {
      // WebGL compris : voir la condition `preserveDrawingBuffer` en tête de
      // classe. `toDataURL` peut lever sur un canvas « teinté » par une image
      // d'une autre origine ; l'appelant attrape et prévient.
      return canvas.toDataURL('image/png');
    }

    return null;
  }

  /**
   * L'instance ECharts de ce conteneur, ou de son premier descendant qui en
   * porte une. ECharts marque le nœud qu'il initialise d'un attribut
   * `_echarts_instance_` : c'est ce marqueur qu'on suit, et non la structure
   * interne de `ngx-echarts`, qui n'est pas un contrat.
   */
  private echartsInstanceIn(liveEl: HTMLElement): echarts.ECharts | null {
    const host = liveEl.hasAttribute('_echarts_instance_')
      ? liveEl
      : liveEl.querySelector<HTMLElement>('[_echarts_instance_]');
    if (!host) return null;
    return echarts.getInstanceByDom(host) ?? null;
  }

  // Cache le CSS capturé tant que le nombre de feuilles de style chargées ne change pas
  // (ex. pendant un lot d'exports successifs) : évite de reparcourir toutes les règles à
  // chaque fiche. Un changement de nombre de feuilles (nouvelle route chargée entre deux
  // exports) invalide le cache automatiquement.
  private cachedCss: string | null = null;
  private cachedSheetCount = -1;

  /** Concatène le CSS de toutes les feuilles de style accessibles du document courant. */
  private captureStylesheetsCss(): string {
    const sheets = Array.from(document.styleSheets);
    if (this.cachedCss !== null && sheets.length === this.cachedSheetCount) {
      return this.cachedCss;
    }

    const chunks: string[] = [];
    for (const sheet of sheets) {
      try {
        const rules = sheet.cssRules;
        if (!rules) continue;
        chunks.push(Array.from(rules).map(r => r.cssText).join('\n'));
      } catch {
        // Feuille inaccessible (cross-origin, ex: police externe) : ignorée.
      }
    }

    this.cachedCss = chunks.join('\n');
    this.cachedSheetCount = sheets.length;
    return this.cachedCss;
  }

  /**
   * Exporte un élément du DOM vers un fichier HTML autonome : les valeurs sont déjà
   * résolues dans le markup, les graphiques Plotly sont figés en images, et les styles
   * de l'application sont réinjectés dans le document exporté.
   */
  async exportElementAsHtml(
    element: HTMLElement, chartIds: string[], filename: string, title: string
  ): Promise<void> {
    const clone = element.cloneNode(true) as HTMLElement;
    await this.freezeCharts(clone, chartIds);
    const css = this.captureStylesheetsCss();

    // clone.outerHTML (pas innerHTML) : l'élément racine porte lui-même, en style inline
    // (via [ngStyle]), la disposition en grille (display:grid, grid-template-columns…).
    // Ne garder que ses enfants perdrait cette disposition.
    const html = `<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>${escapeHtml(title)}</title>
<style>
body { font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; margin: 20px; background: #f5f5f5; }
.export-wrapper { max-width: 1200px; margin: 0 auto; background: #fff; padding: 20px; border-radius: 12px; box-shadow: 0 4px 6px rgba(0,0,0,0.1); }
${css}
</style>
</head>
<body>
<div class="export-wrapper">${clone.outerHTML}</div>
</body>
</html>`;

    saveAs(new Blob([html], { type: 'text/html;charset=utf-8' }), filename);
  }

  /**
   * Exporte un élément du DOM vers un PDF multi-pages : rasterisation via html2canvas
   * (graphiques Plotly préalablement figés en images), découpée sur la hauteur d'une
   * page A4.
   */
  async exportElementAsPdf(element: HTMLElement, chartIds: string[], filename: string): Promise<void> {
    const clone = element.cloneNode(true) as HTMLElement;
    clone.style.position   = 'fixed';
    clone.style.left       = '-99999px';
    clone.style.top        = '0';
    clone.style.width      = `${element.offsetWidth}px`;
    clone.style.background = '#ffffff';
    document.body.appendChild(clone);

    try {
      await this.freezeCharts(clone, chartIds);
      const canvas = await html2canvas(clone, { scale: 2, useCORS: true, backgroundColor: '#ffffff' });

      const pdf        = new jsPDF({ orientation: 'p', unit: 'pt', format: 'a4' });
      const pageWidth   = pdf.internal.pageSize.getWidth();
      const pageHeight  = pdf.internal.pageSize.getHeight();
      const imgWidth    = pageWidth;
      const imgHeight   = (canvas.height * imgWidth) / canvas.width;
      const imgData     = canvas.toDataURL('image/png');

      let heightLeft = imgHeight;
      let position   = 0;
      pdf.addImage(imgData, 'PNG', 0, position, imgWidth, imgHeight);
      heightLeft -= pageHeight;
      while (heightLeft > 0) {
        position = heightLeft - imgHeight;
        pdf.addPage();
        pdf.addImage(imgData, 'PNG', 0, position, imgWidth, imgHeight);
        heightLeft -= pageHeight;
      }
      pdf.save(filename);
    } finally {
      document.body.removeChild(clone);
    }
  }

  // ── Export sectionné ───────────────────────────────────────────────────────

  /**
   * Exporte un document **section par section** : une couverture, un sommaire à
   * numéros de page réels, puis une rastérisation par section.
   *
   * **Pourquoi une méthode de plus, et non un réglage de la précédente.**
   * `exportElementAsPdf` rastérise le document entier en une image qu'il tranche
   * sur la hauteur d'une page : la coupure tombe où elle tombe, et un graphique
   * s'y retrouve coupé en deux. Ici chaque section commence sur sa propre page.
   * Les deux méthodes restent : une fiche de bâtiment, un tableau de bord, n'ont
   * pas de sections, et les trancher ne coûte rien.
   *
   * **Un seul clone, un seul gel.** `freezeCharts` capture depuis les nœuds
   * **vivants** : cloner et geler section par section rouvrirait la fenêtre où
   * l'utilisateur démonte le document entre deux captures — les sections
   * suivantes porteraient alors des canvas vides, sans une erreur. Tout est
   * cloné et gelé d'abord, rastérisé ensuite.
   *
   * **La couverture et le sommaire sont écrits en texte jsPDF**, pas rastérisés :
   * leur texte reste sélectionnable, et le sommaire peut porter les numéros de
   * page, qu'on ne connaît qu'une fois les sections posées. Les pages du sommaire
   * sont donc réservées avant les sections, et remplies après.
   *
   * **Deux limites à connaître.** Les sections, elles, restent des images — voir
   * le § 10 du document 11. Et une section plus haute qu'une page est découpée en
   * tuiles : un chapitre qui cite six graphiques se coupera quelque part, et le
   * seul moyen de l'éviter est d'en citer moins. Le découpage est fait sur le
   * canevas, et non en débordant l'image sous le pied de page, pour qu'aucune
   * image ne passe sous le texte du pied.
   *
   * **Rend les sections qu'il n'a pas pu poser**, et l'appelant doit l'afficher :
   * une section absente d'un PDF ne se voit pas. Le document a l'air complet, il
   * porte un sommaire, et seule l'entrée sans numéro de page trahit le manque.
   */
  async exportDocumentAsPdf(doc: DocumentExport): Promise<ResultatExport> {
    const clone = doc.racine.cloneNode(true) as HTMLElement;
    clone.style.position   = 'fixed';
    clone.style.left       = '-99999px';
    clone.style.top        = '0';
    clone.style.width      = `${doc.racine.offsetWidth}px`;
    clone.style.background = '#ffffff';
    document.body.appendChild(clone);

    try {
      doc.etape?.('Gel des graphiques…');
      await this.freezeCharts(clone, doc.chartIds);

      const pdf = new jsPDF({ orientation: 'p', unit: 'pt', format: 'a4' });
      const largeur = pdf.internal.pageSize.getWidth();
      const hauteur = pdf.internal.pageSize.getHeight();
      const largeurImage = largeur - 2 * ExportService.MARGE_LATERALE;
      const hauteurUtile = hauteur - ExportService.MARGE_HAUTE - ExportService.BANDE_PIED;

      // jsPDF ouvre déjà une page : `pageLibre` évite d'en ajouter une vierge
      // avant la première chose qu'on dessine.
      let page = 1;
      let pageLibre = true;
      const pageSuivante = () => { pdf.addPage(); page += 1; pageLibre = true; };
      const prendreUnePage = () => {
        if (!pageLibre) { pageSuivante(); }
        pageLibre = false;
        return page;
      };

      if (doc.couverture) {
        prendreUnePage();
        this.dessinerCouverture(pdf, doc.couverture, largeur, hauteur);
      }

      const entrees = doc.sections.filter(s => !!s.titre);
      const pagesDuSommaire: number[] = [];
      if (doc.sommaire && entrees.length) {
        const nombre = Math.ceil(entrees.length / ExportService.LIGNES_SOMMAIRE);
        for (let i = 0; i < nombre; i++) { pagesDuSommaire.push(prendreUnePage()); }
      }

      // Où commence chaque section, pour que le sommaire soit juste.
      const departs = new Map<string, number>();
      const sectionsManquees: string[] = [];

      for (let i = 0; i < doc.sections.length; i++) {
        const section = doc.sections[i];
        doc.etape?.(`Mise en page ${i + 1}/${doc.sections.length}…`);

        const noeud = clone.querySelector<HTMLElement>(`#${CSS.escape(section.id)}`);
        if (!noeud) {
          sectionsManquees.push(section.titre || section.id);
          continue;
        }

        const canvas = await html2canvas(noeud, {
          scale: this.echelleTenable(noeud), useCORS: true, backgroundColor: '#ffffff',
        });
        // Une image de taille nulle est le signe d'une rastérisation en échec,
        // et c'est le seul que l'on reçoive : on le remonte plutôt que de poser
        // une page blanche.
        if (!canvas.width || !canvas.height) {
          sectionsManquees.push(section.titre || section.id);
          continue;
        }

        departs.set(section.id, prendreUnePage());

        // La tuile se mesure en pixels du canevas : c'est la hauteur utile de la
        // page, ramenée à l'échelle à laquelle l'image y sera posée.
        const hauteurTuile = Math.max(
          1, Math.floor(hauteurUtile * canvas.width / largeurImage));
        const tuiles = this.decouperEnTuiles(canvas, hauteurTuile);

        for (let t = 0; t < tuiles.length; t++) {
          if (t > 0) { prendreUnePage(); }
          const tuile = tuiles[t];
          pdf.addImage(
            tuile.dataUrl, 'PNG',
            ExportService.MARGE_LATERALE, ExportService.MARGE_HAUTE,
            largeurImage, tuile.hauteurPx * largeurImage / canvas.width);
        }
      }

      if (pagesDuSommaire.length) {
        this.dessinerSommaire(
          pdf, entrees.map(e => ({ titre: e.titre, page: departs.get(e.id) ?? null })),
          pagesDuSommaire, largeur);
      }

      this.dessinerLesPieds(pdf, doc.pied, largeur, hauteur);
      pdf.save(doc.filename);
      return { pages: pdf.getNumberOfPages(), sectionsManquees };
    } finally {
      document.body.removeChild(clone);
    }
  }

  /**
   * L'échelle de rastérisation que ce nœud supporte : 2 d'ordinaire, moins s'il
   * est si haut qu'un canevas à 2 dépasserait le plafond du navigateur.
   *
   * Rendre une image moins nette est une dégradation qu'on voit ; dépasser le
   * plafond rend un canevas **vide**, et c'est ce qu'on ne voit pas.
   */
  private echelleTenable(noeud: HTMLElement): number {
    const hauteur = noeud.scrollHeight || noeud.offsetHeight || 0;
    if (hauteur <= 0) { return 2; }
    const echelle = ExportService.HAUTEUR_CANEVAS_MAX / hauteur;
    if (echelle >= 2) { return 2; }
    // En dessous de 1, on n'améliore plus rien en descendant : un nœud de plus
    // de 30 000 px de haut sera tronqué de toute façon, et le dire vaut mieux
    // que de rendre une bouillie illisible.
    return Math.max(1, Math.floor(echelle * 100) / 100);
  }

  /**
   * Découpe un canevas en tuiles d'au plus `hauteurTuile` pixels.
   *
   * Un découpage sur le canevas, et non en posant l'image entière avec un
   * décalage négatif page après page comme le fait `exportElementAsPdf` : ce
   * décalage laisse l'image déborder sous la bande du pied de page, où le texte
   * du pied viendrait s'imprimer par-dessus un graphique.
   *
   * Si le contexte 2D n'est pas disponible — cas théorique, mais `getContext`
   * peut rendre `null` —, on rend le canevas entier d'un bloc : une page trop
   * pleine vaut mieux qu'un export qui échoue.
   */
  private decouperEnTuiles(
    canvas: HTMLCanvasElement, hauteurTuile: number,
  ): Array<{ dataUrl: string; hauteurPx: number }> {
    const entier = [{ dataUrl: canvas.toDataURL('image/png'), hauteurPx: canvas.height }];
    if (canvas.height <= hauteurTuile) { return entier; }

    const tuiles: Array<{ dataUrl: string; hauteurPx: number }> = [];
    for (let y = 0; y < canvas.height; y += hauteurTuile) {
      const h = Math.min(hauteurTuile, canvas.height - y);
      const morceau = document.createElement('canvas');
      morceau.width = canvas.width;
      morceau.height = h;
      const ctx = morceau.getContext('2d');
      if (!ctx) { return entier; }
      // Fond blanc explicite : un canevas neuf est transparent, et une tuile
      // transparente posée sur le PDF perdrait les étiquettes claires.
      ctx.fillStyle = '#ffffff';
      ctx.fillRect(0, 0, morceau.width, h);
      ctx.drawImage(canvas, 0, y, canvas.width, h, 0, 0, canvas.width, h);
      tuiles.push({ dataUrl: morceau.toDataURL('image/png'), hauteurPx: h });
    }
    return tuiles;
  }

  private dessinerCouverture(
    pdf: jsPDF, couverture: CouvertureExport, largeur: number, hauteur: number,
  ): void {
    const centre = largeur / 2;
    const utile = largeur - 2 * (ExportService.MARGE_LATERALE + 32);
    let y = hauteur * 0.3;

    pdf.setFont('helvetica', 'bold');
    pdf.setFontSize(24);
    pdf.setTextColor(34, 34, 34);
    for (const ligne of pdf.splitTextToSize(couverture.titre, utile)) {
      pdf.text(ligne, centre, y, { align: 'center' });
      y += 30;
    }

    if (couverture.sousTitre) {
      y += 8;
      pdf.setFont('helvetica', 'normal');
      pdf.setFontSize(13);
      pdf.setTextColor(85, 85, 102);
      for (const ligne of pdf.splitTextToSize(couverture.sousTitre, utile)) {
        pdf.text(ligne, centre, y, { align: 'center' });
        y += 19;
      }
    }

    y += 30;
    pdf.setFont('helvetica', 'normal');
    pdf.setFontSize(11);
    pdf.setTextColor(102, 102, 119);
    for (const ligne of couverture.lignes) {
      for (const morceau of pdf.splitTextToSize(ligne, utile)) {
        pdf.text(morceau, centre, y, { align: 'center' });
        y += 16;
      }
    }
    pdf.setTextColor(0, 0, 0);
  }

  /**
   * Remplit les pages réservées au sommaire.
   *
   * Une entrée dont la section n'a pas été posée — section absente du DOM —
   * garde son titre et porte un tiret : la retirer ferait croire que le plan ne
   * la contenait pas.
   */
  private dessinerSommaire(
    pdf: jsPDF,
    entrees: Array<{ titre: string; page: number | null }>,
    pages: number[],
    largeur: number,
  ): void {
    const gauche = ExportService.MARGE_LATERALE + 8;
    const droite = largeur - ExportService.MARGE_LATERALE - 8;
    const utile = droite - gauche - 40;

    for (let p = 0; p < pages.length; p++) {
      pdf.setPage(pages[p]);
      let y = ExportService.MARGE_HAUTE + 28;

      if (p === 0) {
        pdf.setFont('helvetica', 'bold');
        pdf.setFontSize(16);
        pdf.setTextColor(34, 34, 34);
        pdf.text('Sommaire', gauche, y);
        y += 28;
      }

      pdf.setFont('helvetica', 'normal');
      pdf.setFontSize(11);
      const debut = p * ExportService.LIGNES_SOMMAIRE;
      for (const entree of entrees.slice(debut, debut + ExportService.LIGNES_SOMMAIRE)) {
        // Un titre trop long est coupé au mot, avec des points de suspension :
        // il vaut mieux un titre tronqué qu'un titre qui chevauche son numéro.
        const lignes = pdf.splitTextToSize(entree.titre, utile);
        const texte = lignes.length > 1
          ? `${String(lignes[0]).replace(/\s+\S*$/, '')} …`
          : String(lignes[0] ?? '');
        pdf.setTextColor(51, 51, 68);
        pdf.text(texte, gauche, y);
        pdf.setTextColor(102, 102, 119);
        pdf.text(entree.page === null ? '—' : String(entree.page), droite, y, { align: 'right' });
        y += 17;
      }
    }
    pdf.setTextColor(0, 0, 0);
  }

  /**
   * Le pied de page de chaque page : ce qui rend un rapport opposable.
   *
   * Dessiné en dernier, parce que le nombre total de pages n'est connu qu'alors.
   * Sur **toutes** les pages, couverture comprise : un « 3 / 12 » qui ne
   * correspond pas au compteur du lecteur de PDF est une gêne de plus, pas une
   * élégance.
   */
  private dessinerLesPieds(pdf: jsPDF, pied: string, largeur: number, hauteur: number): void {
    const total = pdf.getNumberOfPages();
    const y = hauteur - 14;
    for (let i = 1; i <= total; i++) {
      pdf.setPage(i);
      pdf.setFont('helvetica', 'normal');
      pdf.setFontSize(8);
      pdf.setTextColor(119, 119, 136);
      if (pied) {
        const lignes = pdf.splitTextToSize(
          pied, largeur - 2 * ExportService.MARGE_LATERALE - 60);
        pdf.text(String(lignes[0] ?? ''), ExportService.MARGE_LATERALE, y);
      }
      pdf.text(
        `${i} / ${total}`, largeur - ExportService.MARGE_LATERALE, y, { align: 'right' });
    }
    pdf.setTextColor(0, 0, 0);
  }
}
