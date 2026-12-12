// Showdown species -> the raw scope (written as pokemon-raw.json) -> the season's Pokemon pool.
import * as fs from "fs";
import * as path from "path";
import { RedundantFormes, SeasonConfig } from "./season-config";

// The raw scope: every species in the dex, or only those in the game when requireInGame is on
// (Showdown flags the rest isNonstandard: "Past", "Future", "CAP"...)
export function rawSpecies(all: readonly any[], config: SeasonConfig): any[] {
  return config.requireInGame ? all.filter(sp => sp.exists && !sp.isNonstandard) : [...all];
}

export type FilterStage = { name: string; removed: string[]; remaining: number };
export type FilterResult = { kept: any[]; stages: FilterStage[]; added: string[] };

// A forme that is the same draft pick as its base Pokemon, per the season's redundantFormes setting
function isRedundantForme(sp: any, rules: RedundantFormes): boolean {
  if (rules.names.includes(sp.name)) return true;
  if (rules.cosmetic && sp.isCosmeticForme) return true;
  // Megas and Primals are also battle-only but need an item, so they never match this
  if (rules.battleOnly && sp.battleOnly && !sp.requiredItem && !sp.requiredItems) return true;
  return false;
}

export function filterSpecies(raw: readonly any[], config: SeasonConfig, dex: any, scriptsDir: string): FilterResult {
  const stages: FilterStage[] = [];
  let pool = [...raw];

  const stage = (name: string, keep: (sp: any) => boolean) => {
    const removed = pool.filter(sp => !keep(sp)).map(sp => sp.name);
    pool = pool.filter(keep);
    stages.push({ name, removed, remaining: pool.length });
  };

  stage("tier", sp => config.includeTiers.includes(sp.tier ?? ""));
  stage("banned", sp => !config.banned.includes(sp.name));
  stage("redundant forme", sp => !isRedundantForme(sp, config.redundantFormes));

  // A listed name that matches nothing is probably misspelled
  const known = new Set(dex.species.all().map((sp: any) => sp.name));
  const unknownNames = config.redundantFormes.names.filter(n => !known.has(n));
  if (unknownNames.length) {
    throw new Error(`redundantFormes.names: not found in Showdown's dex: ${unknownNames.join(", ")}`);
  }

  // Manual additions: force-include Pokemon Showdown's data lags on
  const added: string[] = [];
  if (config.manualAdditionsFile) {
    const file = path.join(scriptsDir, config.manualAdditionsFile);
    const names: string[] = JSON.parse(fs.readFileSync(file, "utf8")).additions ?? [];
    const unknown = names.filter(n => !dex.species.get(n).exists);
    if (unknown.length) {
      throw new Error(`${config.manualAdditionsFile}: not found in Showdown's dex: ${unknown.join(", ")}`);
    }
    const have = new Set(pool.map(sp => sp.id));
    for (const n of names) {
      const sp = dex.species.get(n);
      if (have.has(sp.id)) continue;
      pool = [...pool, sp];
      have.add(sp.id);
      added.push(sp.name);
    }
  }

  return { kept: pool, stages, added };
}
