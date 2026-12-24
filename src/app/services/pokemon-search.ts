import { Pokemon } from '../classes/Pokemon';

/**
 * Pokemon search shared by the Draft and Free Agents pages (and the Team Builder later): tiers in league order,
 * and a name-or-type search. Plain functions, so any page can use them on its own list.
 */

export const TIER_ORDER: string[] = [
  'OU', 'UUBL', 'UU', 'RUBL', 'RU', 'NUBL', 'NU',
  'PUBL', 'PU', 'ZUBL', 'ZU', 'NFE', 'LC'
];

/** Tiers present in the list, in league order (unknown tiers last). */
export function getTiers(list: Pokemon[]): string[] {
  const rank = (tier: string) => {
    const i = TIER_ORDER.indexOf(tier);
    return i === -1 ? 999 : i;
  };
  return Array.from(new Set(list.map(p => p.tier))).sort((a, b) => rank(a) - rank(b));
}

/** Does the Pokemon's name or one of its types contain the search term (case-insensitive)? */
export function matchesTerm(p: Pokemon, term: string): boolean {
  const t = term.toLowerCase().trim();
  if (!t) return true;
  return p.name.toLowerCase().includes(t) || p.types.some(type => type.toLowerCase().includes(t));
}

/** The Pokemon matching the search term; everything when the term is empty. */
export function filterByTerm(list: Pokemon[], term: string): Pokemon[] {
  return term.trim() ? list.filter(p => matchesTerm(p, term)) : list;
}

/** The Pokemon of one tier that match the search term. */
export function filterTier(list: Pokemon[], tier: string, term: string): Pokemon[] {
  return filterByTerm(list.filter(p => p.tier === tier), term);
}

/**
 * Which tier sections to open for a search: those with a match, or none when the search is cleared.
 * For an accordion like the Draft page's.
 */
export function expandedTiers(list: Pokemon[], term: string): Record<string, boolean> {
  const open: Record<string, boolean> = {};
  for (const tier of getTiers(list)) {
    open[tier] = !!term.trim() && list.some(p => p.tier === tier && matchesTerm(p, term));
  }
  return open;
}
