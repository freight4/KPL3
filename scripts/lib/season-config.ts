// Per-season settings for generate-pokemon.ts. One entry per draft season.

// Showdown tier -> [min, max] custom points. A Pokemon's tierCostCustom is placed inside its tier's range
// by how the external boards rank it against the other Pokemon in the same tier (see lib/scoring.ts).
export type TierRanges = Record<string, [number, number]>;
// Reshapes a tier after the linear range mapping: costs >= liftFrom go up one point (capped at the tier's max),
// and the Pokemon below liftFrom are re-spread evenly by count over [tier min .. liftFrom].
export type CostAdjust = Record<string, { liftFrom: number }>;

// Formes that are the same draft pick as their base Pokemon, removed by the "redundant forme" filter
export type RedundantFormes = {
  cosmetic: boolean;   // drop Showdown's cosmetic formes (most Vivillon patterns, Alcremie flavors...)
  battleOnly: boolean; // drop in-battle-only formes that need no item (Mimikyu-Busted, Castform-Sunny...).
                       // Megas and Primals need an item, so they always stay.
  names: string[];     // plus these Showdown names
};

// One external draft board
export type ExternalSource = {
  file: string;         // normalized board JSON, relative to scripts/
  bannedValue?: number; // points to count a "banned" entry as (e.g. above the board's max). Unset: banned = no value
};

export type SeasonConfig = {
  season: string;                   // output folder and draftSeason, e.g. "s4"
  formatName: string;               // stored on each Pokemon as formatName
  dexMod: string | null;            // Showdown data mod to read (Dex.mod(name)), or null for the base dex
  showdownCommit?: string;          // pokemon-showdown GitHub commit this season's data comes from. generate refuses
                                    // to run if the installed copy (scripts/package.json) is a different commit
  moveSource: "showdown" | "pokeapi"; // where learnsets come from ("pokeapi" also adds a Showdown vs PokeAPI
                                    // mismatch section to generation-report.json)
  requireInGame: boolean;           // raw output keeps only species in the game (Showdown's isNonstandard is empty)
  includeTiers: string[];           // Showdown tiers kept in pokemon-data.json
  banned: string[];                 // Showdown names always removed
  redundantFormes: RedundantFormes; // duplicate formes removed
  manualAdditionsFile?: string;     // JSON list of Showdown names to force-include (relative to scripts/)
  externalSources: ExternalSource[]; // boards used for tierCostExternalList
  externalAliases?: Record<string, string>; // Showdown name -> name to look up on the boards instead
  tierRanges: TierRanges;
  costAdjust?: CostAdjust;          // optional per-tier reshaping of the assigned costs
  frozen?: boolean;                 // refuse to overwrite outputs/<season>/ without --force
};

const GEN9_TIERS = ["OU", "UUBL", "UU", "RUBL", "RU", "NUBL", "NU", "PUBL", "PU", "ZUBL", "ZU", "NFE", "LC"];

const PIKACHU_CAPS = [
  "Pikachu-Original", "Pikachu-Hoenn", "Pikachu-Sinnoh", "Pikachu-Unova", "Pikachu-Kalos", "Pikachu-Alola",
  "Pikachu-Partner", "Pikachu-Starter", "Pikachu-World", "Pikachu-Rock-Star", "Pikachu-Belle",
  "Pikachu-Pop-Star", "Pikachu-PhD", "Pikachu-Libre", "Pikachu-Cosplay",
];

export const SEASONS: Record<string, SeasonConfig> = {
  // Season 3: gen9ou. Frozen: outputs/s3/pokemon-data.json holds the league's hand-fixed tiers.
  s3: {
    season: "s3",
    formatName: "gen9ou",
    dexMod: null,
    moveSource: "pokeapi",
    requireInGame: false,
    includeTiers: GEN9_TIERS,
    banned: ["Ogerpon-Teal-Tera", "Ogerpon-Wellspring-Tera", "Ogerpon-Cornerstone-Tera", ...PIKACHU_CAPS, "Roaring Moon"],
    // The 17 formes the league removed by hand. battleOnly is off because the league kept some
    // battle-only formes (Eiscue-Noice, Morpeko-Hangry).
    redundantFormes: {
      cosmetic: true,
      battleOnly: false,
      names: [
        "Keldeo-Resolute", "Meloetta-Pirouette", "Greninja-Bond", "Vivillon-Fancy", "Vivillon-Pokeball",
        "Minior-Meteor", "Mimikyu-Busted", "Cramorant-Gulping", "Cramorant-Gorging", "Toxtricity-Low-Key",
        "Polteageist-Antique", "Zarude-Dada", "Squawkabilly-Blue", "Squawkabilly-Yellow", "Squawkabilly-White",
        "Dudunsparce-Three-Segment", "Sinistcha-Masterpiece",
      ],
    },
    externalSources: [],
    tierRanges: {},
    frozen: true,
  },

  // Season 4: Pokemon Champions
  s4: {
    season: "s4",
    formatName: "champions",
    dexMod: "champions",
    // Last Champions data commit of 2026-12-02: "Implement Champions v1.3.0 data" (Reg M-D tiers, RU split)
    // plus that day's build fix and forme learnset fix
    showdownCommit: "362d3972f02ecc7a1cf69de7d4415e37754202df",
    moveSource: "showdown",
    requireInGame: true,
    // Uber and (OU) included so Pokemon like Mega Starmie and Gholdengo are in the pool
    includeTiers: ["(OU)", "OU", "UUBL", "UU", "RU", "NFE", "LC"],
    banned: [...PIKACHU_CAPS],
    redundantFormes: {
      cosmetic: true,   // Vivillon patterns, Alcremie flavors
      battleOnly: true, // Castform weather, Aegislash-Blade, Mimikyu-Busted, Morpeko-Hangry...
      names: [
        "Vivillon-Fancy", "Vivillon-Pokeball", // event patterns Showdown doesn't mark cosmetic
        "Gourgeist-Small", "Gourgeist-Large", "Gourgeist-Super",
        "Maushold-Four", "Polteageist-Antique", "Sinistcha-Masterpiece",
        // In game since the 2026-12-02 data; same picks as their base forme (as in s3)
        "Greninja-Bond", "Toxtricity-Low-Key",
        "Squawkabilly-Blue", "Squawkabilly-Yellow", "Squawkabilly-White",
        "Tatsugiri-Droopy", "Tatsugiri-Stretchy", "Tatsugiri-Droopy-Mega", "Tatsugiri-Stretchy-Mega",
      ],
    },
    manualAdditionsFile: "config/s4-manual-additions.json",
    externalSources: [
      // Banned on these boards means stronger than their top value (21), so it scores as 22
      { file: "external_draft_boards/normalized/brbdl-s4.json", bannedValue: 22 },
      { file: "external_draft_boards/normalized/website-s4.json", bannedValue: 22 },
    ],
    externalAliases: {
      // Neither board lists the female Mega separately
      "Meowstic-F-Mega": "Meowstic-M-Mega",
    },
    // PLACEHOLDER ranges on the boards' 1-20 scale. Tune these.
    tierRanges: {
      "OU": [17, 20],
      "(OU)": [15, 16],
      "UUBL": [15, 16],
      "UU": [11, 14],
      "RU": [2, 10],
      "NFE": [2, 2],
      "LC": [2, 2],
    },
    // RU was bottom heavy: lift 4+ by one, spread the old 2-3 group over 2, 3 and 4
    costAdjust: { "RU": { liftFrom: 4 } },
  },
};

// Old mode names from before seasons were configured here
export const SEASON_ALIASES: Record<string, string> = { gen9ou: "s3", champions: "s4" };

export function getSeason(name: string | undefined): SeasonConfig | undefined {
  if (!name) return undefined;
  return SEASONS[SEASON_ALIASES[name] ?? name];
}
