// Load the normalized external draft boards and attach their values to each Pokemon as tierCostExternalList.
import * as fs from "fs";
import * as path from "path";
import { ExternalTierCost, Pokemon } from "@classes/Pokemon";
import { ExternalSource } from "./season-config";

export type BoardEntry = {
  pokemonId: string;
  showdownId: string;
  name: string;
  sourceName: string;
  points: number | null;
  status: "allowed" | "banned" | "disabled";
};

export type Board = {
  source: string;
  maxPoints: number;
  bannedValue?: number;
  entries: BoardEntry[];
  byShowdownId: Map<string, BoardEntry>;
};

const toId = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");

export function loadBoards(sources: ExternalSource[], scriptsDir: string): Board[] {
  return sources.map(({ file, bannedValue }) => {
    const data = JSON.parse(fs.readFileSync(path.join(scriptsDir, file), "utf8"));
    const entries: BoardEntry[] = data.entries;
    return {
      source: data.source,
      maxPoints: data.maxPoints,
      bannedValue,
      entries,
      byShowdownId: new Map(entries.map(e => [e.showdownId, e])),
    };
  });
}

// Points an entry counts for: its points, or the board's bannedValue for a banned entry (null otherwise)
function entryValue(entry: BoardEntry, board: Board): number | null {
  if (entry.status === "banned" && board.bannedValue !== undefined) return board.bannedValue;
  return entry.points;
}

// A Pokemon whose value on a board came from another entry (an alias, or its base species)
export type Inherited = { name: string; source: string; via: "alias" | "base species"; usedEntry: string };
export type AttachReport = { matched: number; inherited: Inherited[]; missing: string[] };

// Looks each species up on each board: its own entry, then an alias from the season config, then (for
// non-item formes only, e.g. Rotom-Wash -> Rotom) its base species. Megas and Primals never inherit,
// since their value differs from the base Pokemon's.
export function attachExternal(
  pokemon: Pokemon[],
  species: any[],
  boards: Board[],
  aliases: Record<string, string> = {},
): AttachReport {
  const report: AttachReport = { matched: 0, inherited: [], missing: [] };

  pokemon.forEach((p, i) => {
    const sp = species[i];
    const list: ExternalTierCost[] = [];

    for (const board of boards) {
      let entry = board.byShowdownId.get(sp.id);
      let via: Inherited["via"] | null = null;
      if (!entry && aliases[sp.name]) {
        entry = board.byShowdownId.get(toId(aliases[sp.name]));
        via = "alias";
      }
      if (!entry && !sp.requiredItem && !sp.requiredItems && sp.baseSpecies !== sp.name) {
        entry = board.byShowdownId.get(toId(sp.baseSpecies));
        via = "base species";
      }
      if (!entry) continue;
      if (via) report.inherited.push({ name: p.name, source: board.source, via, usedEntry: entry.name });
      list.push({ source: board.source, value: entryValue(entry, board), status: entry.status });
    }

    p.tierCostExternalList = list;
    if (list.length === 0) report.missing.push(p.name);
    else report.matched++;
  });

  return report;
}
