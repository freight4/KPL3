// Custom point values: place each Pokemon inside its Showdown tier's range, by how the external boards rank it.
import { Pokemon } from "@classes/Pokemon";
import { CostAdjust, TierRanges } from "./season-config";

// How one Pokemon was scored, for generation-report.json
export type PokemonScore = {
  id: string;
  name: string;
  tier: string;
  boards: Record<string, { value: number | null; status: string }>;
  boardScore: number | null;   // average of the board values, each scaled by its board's maxPoints
  spread: number | null;       // gap between the highest and lowest scaled board value (2+ boards)
  percentile: number | null;   // dense-rank position within its tier, 0 = lowest score, 1 = highest
  tierRange: [number, number] | null;
  tierCostCustom: number | null;
  note?: string;               // why tierCostCustom is null
};

export type ScoringReport = {
  scored: number;
  noRange: string[];                 // tier has no range in the season config
  noExternal: string[];              // no value on any board
  bannedOrDisabled: { name: string; sources: string[] }[];
  details: PokemonScore[];           // every Pokemon, in input order
};

const round = (x: number, places = 3) => Math.round(x * 10 ** places) / 10 ** places;

// Average of a Pokemon's board values, each scaled by its board's maxPoints (a banned entry scored via the
// board's bannedValue can go above 1). Entries with no value (disabled, or banned without bannedValue) are skipped.
function scaledValues(p: Pokemon, maxPoints: Record<string, number>): number[] {
  return p.tierCostExternalList
    .filter(e => e.value !== null && maxPoints[e.source])
    .map(e => (e.value as number) / maxPoints[e.source]);
}

// 1. Score each Pokemon from the boards. 2. Dense-rank it within its Showdown tier: the tier's distinct
// scores are spaced evenly from 0 (lowest) to 1 (highest), and tied Pokemon share a step. 3. Map that onto
// the tier's [min, max], so the lowest scores always get min and the highest get max. A tier whose
// Pokemon all score the same gets the midpoint.
export function assignTierCostCustom(
  pokemon: Pokemon[],
  tierRanges: TierRanges,
  maxPoints: Record<string, number>,
  costAdjust: CostAdjust = {},
): ScoringReport {
  const report: ScoringReport = { scored: 0, noRange: [], noExternal: [], bannedOrDisabled: [], details: [] };
  const byTier = new Map<string, { p: Pokemon; score: number; detail: PokemonScore }[]>();

  for (const p of pokemon) {
    p.tierCostCustom = null;

    const blocked = p.tierCostExternalList.filter(e => e.status !== "allowed");
    if (blocked.length) report.bannedOrDisabled.push({ name: p.name, sources: blocked.map(e => `${e.source}:${e.status}`) });

    const scaled = scaledValues(p, maxPoints);
    const score = scaled.length ? scaled.reduce((a, b) => a + b, 0) / scaled.length : null;
    const detail: PokemonScore = {
      id: p.id,
      name: p.name,
      tier: p.tier,
      boards: Object.fromEntries(p.tierCostExternalList.map(e => [e.source, { value: e.value, status: e.status }])),
      boardScore: score === null ? null : round(score),
      spread: scaled.length > 1 ? round(Math.max(...scaled) - Math.min(...scaled)) : null,
      percentile: null,
      tierRange: tierRanges[p.tier] ?? null,
      tierCostCustom: null,
    };
    report.details.push(detail);

    if (!tierRanges[p.tier]) { report.noRange.push(`${p.name} (${p.tier})`); detail.note = "tier has no range"; continue; }
    if (score === null) { report.noExternal.push(p.name); detail.note = "no board value"; continue; }
    if (!byTier.has(p.tier)) byTier.set(p.tier, []);
    byTier.get(p.tier)!.push({ p, score, detail });
  }

  for (const [tier, group] of byTier) {
    const [min, max] = tierRanges[tier];
    // Dense rank: position among the tier's distinct scores
    const distinct = [...new Set(group.map(g => g.score))].sort((a, b) => a - b);
    const step = new Map(distinct.map((s, i) => [s, i]));
    for (const g of group) {
      const pct = distinct.length === 1 ? 0.5 : step.get(g.score)! / (distinct.length - 1);
      const points = Math.round(min + pct * (max - min));
      g.p.tierCostCustom = points;
      g.detail.tierCostCustom = points;
      g.detail.percentile = round(pct);
    }
    report.scored += group.length;

    const adj = costAdjust[tier];
    if (adj) {
      const set = (g: typeof group[number], c: number) => { g.p.tierCostCustom = c; g.detail.tierCostCustom = c; g.detail.percentile = round(max === min ? 0.5 : (c - min) / (max - min)); };
      const low = group.filter(g => g.p.tierCostCustom! < adj.liftFrom).sort((a, b) => a.score - b.score);
      for (const g of group) if (g.p.tierCostCustom! >= adj.liftFrom) set(g, Math.min(g.p.tierCostCustom! + 1, max));
      // Even split by count over [min .. liftFrom]; Pokemon with the same score stay together
      const levels = adj.liftFrom - min + 1;
      let i = 0;
      while (i < low.length) {
        let j = i;
        while (j + 1 < low.length && low[j + 1].score === low[i].score) j++;
        const mid = (i + j) / 2;
        const cost = min + Math.min(levels - 1, Math.floor((mid / low.length) * levels));
        for (let k = i; k <= j; k++) set(low[k], cost);
        i = j + 1;
      }
    }
  }

  return report;
}
