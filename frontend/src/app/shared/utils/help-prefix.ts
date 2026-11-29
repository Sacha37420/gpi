/**
 * Classe posée sur la liste des suffixes issue d'une factorisation.
 *
 * Simple marqueur, pour reconnaître à l'inspection une liste produite ici : le
 * CSS ne la cible pas. Une liste de suffixes est une sous-liste comme les
 * autres et suit le sort commun — réduite, et masquée si elle ne mène pas à
 * l'encadré.
 */
export const SUFFIX_LIST_CLASS = 'aide-suffixes';

/**
 * Part de la longueur d'un élément de liste que le préfixe commun doit dépasser
 * pour que la factorisation ait un intérêt. En dessous, on masquerait plus de
 * sens qu'on n'en gagnerait en place.
 */
const PREFIX_MIN_RATIO = 0.8;

/**
 * Caractères sur lesquels un préfixe peut se terminer.
 *
 * On ne coupe jamais au milieu d'un mot : « Consommations d'électricité de
 * l'ann » + « ée en cours » serait illisible. L'underscore et le tiret en font
 * partie pour les noms techniques, du genre « exposition_rga_surcout_rcp_45 »,
 * qui ne comportent aucune espace.
 */
const PREFIX_BOUNDARIES = new Set([' ', ' ', '_', '-', '/', ':', ',', ';', '.', "'", '’', '(']);

/**
 * Le libellé propre d'un élément de liste : ses nœuds texte directs, espaces
 * normalisés.
 *
 * `textContent` ne convient pas. Les aides imbriquent couramment un élément
 * porteur d'un libellé *et* d'une sous-liste — « Exposition canicule +2.7 »
 * suivi de sa cotation, par exemple. `textContent` y collerait le libellé, la
 * cotation et la question de l'encadré en une seule chaîne, et aucun préfixe
 * commun n'en sortirait.
 */
function ownText(el: Element): string {
  let text = '';
  for (const node of Array.from(el.childNodes)) {
    if (node.nodeType === Node.TEXT_NODE) text += node.nodeValue ?? '';
  }
  return text.replace(/\s+/g, ' ').trim();
}

/**
 * Un élément de liste factorisable : il a un libellé propre.
 *
 * Ce qu'il porte en plus — une sous-liste, un encadré, un `<br>` — ne l'exclut
 * pas : ces éléments sont déplacés tels quels dans l'entrée du suffixe, donc
 * rien n'est perdu. Seul un élément sans libellé propre est laissé en place,
 * faute de texte à comparer.
 */
function isFactorizableItem(el: Element): boolean {
  return el.tagName.toLowerCase() === 'li' && ownText(el) !== '';
}

/** Le plus long début commun à deux chaînes, au caractère près. */
function commonPrefix(a: string, b: string): string {
  const max = Math.min(a.length, b.length);
  let i = 0;
  while (i < max && a[i] === b[i]) i++;
  return a.slice(0, i);
}

/**
 * Rogne un préfixe jusqu'à la dernière frontière de mot incluse. Rend une
 * chaîne vide s'il n'y en a aucune — il n'y a alors rien à factoriser.
 */
function trimToBoundary(prefix: string): string {
  for (let i = prefix.length - 1; i >= 0; i--) {
    if (PREFIX_BOUNDARIES.has(prefix[i])) return prefix.slice(0, i + 1);
  }
  return '';
}

/** Le suffixe d'un élément, une fois son préfixe commun retiré. */
function suffixOf(item: Element, prefix: string): string {
  return ownText(item).slice(prefix.length).trim();
}

/**
 * Remplace un groupe d'éléments par un seul, porteur du préfixe et d'une
 * sous-liste des suffixes. Ne fait rien s'il reste moins de deux entrées : la
 * transformation n'apporterait alors aucune place.
 */
function mergeGroup(list: Element, items: Element[], prefix: string, doc: Document): void {
  // Un élément qui n'a ni suffixe ni contenu propre est déjà dit par le
  // préfixe. Le filtre passe avant toute modification du document : en deçà de
  // deux entrées, le groupe est abandonné intact.
  const retained = items.filter(
    item => suffixOf(item, prefix) !== '' || item.children.length > 0,
  );
  if (retained.length < 2) return;

  const sub = doc.createElement('ul');
  sub.className = SUFFIX_LIST_CLASS;

  for (const item of retained) {
    const entry = doc.createElement('li');
    const suffix = suffixOf(item, prefix);
    if (suffix !== '') entry.appendChild(doc.createTextNode(suffix));
    // Déplacement et non copie : la sous-liste et l'encadré que portait
    // l'élément suivent son suffixe au lieu de disparaître avec lui.
    while (item.firstElementChild) entry.appendChild(item.firstElementChild);
    sub.appendChild(entry);
  }

  const merged = doc.createElement('li');
  // Les espaces de fin ne se verraient pas ; underscore et tiret, eux, portent
  // du sens et restent attachés au préfixe.
  merged.appendChild(doc.createTextNode(prefix.replace(/[\s ]+$/, '')));
  merged.appendChild(sub);

  list.insertBefore(merged, items[0]);
  for (const item of items) item.remove();
}

/**
 * Factorise les éléments d'une liste, par séries d'éléments factorisables.
 *
 * Un élément sans libellé propre est écarté de la série sans la fermer : les
 * variantes se regroupent même lorsqu'un élément étranger les sépare, et il
 * reste à sa place.
 *
 * L'ordre du document est préservé : l'élément regroupé prend la place du
 * premier de la série, et une aide n'est jamais réordonnée. Le critère est
 * vérifié sur le plus long élément de la série, de sorte qu'il vaille pour tous.
 */
function factorizeList(list: Element, doc: Document): void {
  const items = Array.from(list.children).filter(isFactorizableItem);
  let start = 0;

  while (start < items.length) {
    let prefix = ownText(items[start]);
    let end = start + 1;

    while (end < items.length) {
      const candidate = trimToBoundary(commonPrefix(prefix, ownText(items[end])));
      if (candidate === '') break;
      const longest = Math.max(...items.slice(start, end + 1).map(item => ownText(item).length));
      if (candidate.length <= PREFIX_MIN_RATIO * longest) break;
      prefix = candidate;
      end++;
    }

    if (end - start >= 2) mergeGroup(list, items.slice(start, end), prefix, doc);
    start = end;
  }
}

/**
 * Regroupe, dans les listes d'une aide, les éléments qui partagent un long
 * préfixe commun : ils deviennent un seul élément porteur du préfixe, suivi
 * d'une sous-liste des suffixes, chacun gardant ce qu'il portait.
 *
 * Les quatre scénarios climatiques d'une aide d'exposition — « Exposition
 * canicule +2.7 », « … +4 », « … +2 », « … +0 », chacun suivi de sa cotation —
 * se lisent ainsi « Exposition canicule » puis « +2.7 », « +4 », « +2 », « +0 ».
 * La place gagnée revient à la question posée, qui vit dans l'encadré.
 *
 * « Long » signifie plus de 80 % de la longueur de l'élément : un préfixe plus
 * court, comme le « Cotation » commun à « Cotation Fondations » et « Cotation
 * Végétation (RGA) », ne porte pas assez de sens pour être sorti.
 */
export function factorizeHelpPrefixes(html: string | null | undefined): string {
  if (!html) return '';
  // Pas de liste : rien à factoriser, et surtout rien à re-sérialiser.
  if (!/<li[\s>]/i.test(html)) return html;

  const doc = new DOMParser().parseFromString(html, 'text/html');
  // Liste statique : les sous-listes créées pendant le parcours n'y entrent pas,
  // et n'ont de toute façon plus rien à factoriser.
  doc.body.querySelectorAll('ul').forEach(list => factorizeList(list, doc));
  return doc.body.innerHTML;
}
