/**
 * Organisation des formulaires de saisie d'un groupe (`usergroup.formtemplate`).
 *
 * Sixième réglage du groupe. `null` : le formulaire garde son organisation
 * automatique (une section par méthode, les champs « COTATION … » sous un
 * bouton). Dès qu'un réglage est enregistré, il la **remplace**.
 *
 * Un champ est désigné par le **nom de l'input**, qui est aussi la clé de la
 * saisie. Le gardien serveur (`display/organisation_formulaire.py`) refuse
 * qu'un champ figure à deux endroits ; un champ que le réglage ne range nulle
 * part n'est pas perdu : il s'affiche dans une dernière section
 * (`SECTION_RESTE`), pour qu'une méthode ajoutée au groupe après coup ne
 * disparaisse pas du formulaire.
 */

export interface SousSectionFormulaire {
  titre: string;
  champs: string[];
}

export interface SectionFormulaire {
  titre: string;
  champs: string[];
  sous_sections?: SousSectionFormulaire[];
}

export interface OrganisationFormulaire {
  sections: SectionFormulaire[];
}

/** Titre par défaut de la section des champs non rangés (le serveur le renvoie aussi). */
export const SECTION_RESTE = 'Autres champs';

/**
 * Un bloc du formulaire organisé : les champs directs d'une section, ou ceux
 * d'une de ses sous-sections. `premiere` : premier bloc de sa section, celui
 * qui porte le titre de la section.
 */
export interface BlocFormulaire<T> {
  cle: string;
  section: string;
  sousSection: string | null;
  premiere: boolean;
  champs: T[];
}

/**
 * Range `champs` selon `organisation`, dans l'ordre du réglage.
 *
 * - un nom du réglage absent de `champs` (méthode retirée du groupe, ou autre
 *   méthode sélectionnée) est ignoré ;
 * - un bloc sans champ n'est pas rendu — mais une section dont seules les
 *   sous-sections ont des champs garde son titre ;
 * - les champs non rangés vont, dans leur ordre d'origine, dans la section
 *   `sectionReste`.
 *
 * Fonction pure : le formulaire et l'aperçu de l'écran de réglage s'en servent
 * tous deux, et doivent montrer la même chose.
 */
export function organiserChamps<T extends { name: string }>(
  organisation: OrganisationFormulaire,
  champs: T[],
  sectionReste: string = SECTION_RESTE,
): BlocFormulaire<T>[] {
  const parNom = new Map<string, T>();
  for (const champ of champs) {
    if (!parNom.has(champ.name)) parNom.set(champ.name, champ);
  }
  const ranges = new Set<string>();
  const prendre = (noms: string[] | undefined): T[] => {
    const out: T[] = [];
    for (const nom of noms ?? []) {
      const champ = parNom.get(nom);
      if (champ && !ranges.has(nom)) {
        ranges.add(nom);
        out.push(champ);
      }
    }
    return out;
  };

  const blocs: BlocFormulaire<T>[] = [];
  (organisation?.sections ?? []).forEach((section, i) => {
    const directs = prendre(section.champs);
    const sous = (section.sous_sections ?? []).map((ss, j) => ({
      cle: `s${i}.${j}`, section: section.titre, sousSection: ss.titre, premiere: false,
      champs: prendre(ss.champs),
    })).filter(b => b.champs.length > 0);
    const blocsSection: BlocFormulaire<T>[] = [];
    if (directs.length > 0 || sous.length > 0) {
      blocsSection.push({ cle: `s${i}`, section: section.titre, sousSection: null, premiere: true, champs: directs });
    }
    blocs.push(...blocsSection, ...sous);
  });

  const reste = champs.filter(c => !ranges.has(c.name));
  if (reste.length > 0) {
    blocs.push({ cle: 'reste', section: sectionReste, sousSection: null, premiere: true, champs: reste });
  }
  return blocs;
}

/** Relit un réglage reçu du serveur (texte JSON, objet, ou null). `null` s'il est absent ou illisible. */
export function lireOrganisation(brut: unknown): OrganisationFormulaire | null {
  let objet: any = brut;
  if (typeof brut === 'string') {
    if (!brut.trim()) return null;
    try { objet = JSON.parse(brut); } catch { return null; }
  }
  if (!objet || typeof objet !== 'object' || !Array.isArray(objet.sections)) return null;
  return objet as OrganisationFormulaire;
}
