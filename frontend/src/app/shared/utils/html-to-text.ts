/** Indentation d'un niveau d'imbrication de liste. */
const LIST_INDENT = '  ';

/** Éléments dont le contenu ne fait pas partie du texte. */
const SKIPPED_TAGS = new Set(['script', 'style', 'noscript', 'template', 'head']);

/**
 * Éléments de bloc : leur contenu commence et termine une ligne.
 * Les listes (ul, ol) et les cellules de tableau (td, th) ont leur propre
 * traitement et ne figurent donc pas ici.
 */
const BLOCK_TAGS = new Set([
  'address', 'article', 'aside', 'blockquote', 'caption', 'dd', 'details',
  'div', 'dl', 'dt', 'fieldset', 'figcaption', 'figure', 'footer', 'form',
  'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'header', 'hr', 'legend', 'main',
  'nav', 'p', 'pre', 'section', 'summary', 'table', 'tbody', 'tfoot',
  'thead', 'tr',
]);

/**
 * Accumulateur de lignes.
 *
 * `margin` est posée en tête de chaque nouvelle ligne ; `prefix` (la puce
 * d'un élément de liste) n'est consommé qu'une fois, par le premier texte
 * écrit — c'est ainsi que la puce survit à un élément de bloc ouvert juste
 * après elle, comme dans `<li><div>…</div></li>`.
 */
class PlainTextLines {
  private readonly lines: string[] = [];
  private current = '';
  margin = '';
  prefix = '';

  /** Ajoute du texte sur la ligne courante (espaces déjà normalisés). */
  write(text: string): void {
    if (!text) return;
    if (this.current === '') {
      // Début de ligne : pas d'espace de tête, et on pose puce ou marge.
      const start = text.replace(/^ +/, '');
      if (start === '') return;
      this.current = (this.prefix || this.margin) + start;
      this.prefix = '';
    } else {
      this.current += text;
    }
  }

  /** Termine la ligne courante. Une ligne vide n'est jamais émise. */
  endLine(): void {
    const line = this.current.replace(/ +$/, '');
    if (line.trim() !== '') this.lines.push(line);
    this.current = '';
  }

  /** Termine la dernière ligne et rend le texte accumulé. */
  render(): string {
    this.endLine();
    return this.lines.join('\n');
  }
}

/** Rend une liste : une ligne par `<li>`, indentée selon son imbrication. */
function walkList(list: Element, out: PlainTextLines, depth: number): void {
  const margin = LIST_INDENT.repeat(Math.max(0, depth - 1));
  const ordered = list.tagName.toLowerCase() === 'ol';
  let number = Number(list.getAttribute('start')) || 1;
  const savedMargin = out.margin;
  const savedPrefix = out.prefix;

  for (const child of Array.from(list.children)) {
    if (child.tagName.toLowerCase() !== 'li') {
      walkNode(child, out, depth);
      continue;
    }
    const bullet = ordered ? `${number++}. ` : '- ';
    out.endLine();
    out.prefix = margin + bullet;
    // Les lignes suivantes du même item s'alignent sous le texte de la puce.
    out.margin = margin + ' '.repeat(bullet.length);
    walkChildren(child, out, depth);
    out.endLine();
  }

  out.margin = savedMargin;
  out.prefix = savedPrefix;
}

function walkChildren(node: Node, out: PlainTextLines, listDepth: number): void {
  node.childNodes.forEach(child => walkNode(child, out, listDepth));
}

function walkNode(node: Node, out: PlainTextLines, listDepth: number): void {
  if (node.nodeType === Node.TEXT_NODE) {
    out.write((node.nodeValue ?? '').replace(/\s+/g, ' '));
    return;
  }
  if (node.nodeType !== Node.ELEMENT_NODE) return;

  const el = node as Element;
  const tag = el.tagName.toLowerCase();
  if (SKIPPED_TAGS.has(tag)) return;

  switch (tag) {
    case 'br':
      out.endLine();
      return;
    case 'ul':
    case 'ol':
      walkList(el, out, listDepth + 1);
      return;
    case 'td':
    case 'th':
      if (el.previousElementSibling) out.write(' | ');
      walkChildren(el, out, listDepth);
      return;
    case 'a': {
      walkChildren(el, out, listDepth);
      const href = el.getAttribute('href') ?? '';
      // Un lien perd sa cible en texte brut : on la garde entre parenthèses.
      if (href && !href.startsWith('#') && !(el.textContent ?? '').includes(href)) {
        out.write(` (${href})`);
      }
      return;
    }
  }

  if (BLOCK_TAGS.has(tag)) {
    out.endLine();
    walkChildren(el, out, listDepth);
    out.endLine();
    return;
  }

  // Élément en ligne (span, strong, i, em…) : seul son contenu compte.
  walkChildren(el, out, listDepth);
}

/**
 * Convertit un texte HTML — une aide saisie dans l'éditeur riche, par
 * exemple — en texte brut lisible : une ligne par élément de bloc, les
 * listes en puces « - » indentées selon leur imbrication, les cellules d'un
 * tableau séparées par « | », les entités décodées, les espaces normalisés.
 *
 * Destiné aux exports (Excel, CSV) où le HTML n'a pas de sens. `textContent`
 * ne suffit pas : il collerait bout à bout les éléments de liste, qui sont la
 * structure même des aides.
 */
export function htmlToPlainText(html: string | null | undefined): string {
  if (!html) return '';
  // Déjà du texte brut : rien à reconstruire.
  if (!/[<&]/.test(html)) return html.trim();

  const doc = new DOMParser().parseFromString(html, 'text/html');
  const out = new PlainTextLines();
  walkChildren(doc.body, out, 0);
  return out.render();
}
