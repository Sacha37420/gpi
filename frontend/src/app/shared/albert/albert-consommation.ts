/**
 * Ce qu'a coûté un appel à l'IA, sous une seule forme dans toute l'application.
 * Les clés sont celles de `AlbertUsage.as_dict()` côté serveur.
 */
export function resumerConsommation(usage: Record<string, number> | null | undefined): string {
  if (!usage) return '';
  const morceaux: string[] = [];
  const jetons = usage['total_tokens'];
  const cout = usage['cost'];
  const energie = usage['kWh'];
  if (jetons) morceaux.push(`${jetons.toLocaleString('fr-FR')} jetons`);
  if (cout) morceaux.push(`${cout.toLocaleString('fr-FR', { maximumFractionDigits: 4 })} €`);
  if (energie) morceaux.push(`${energie.toLocaleString('fr-FR', { maximumFractionDigits: 4 })} kWh`);
  return morceaux.join(' · ');
}
