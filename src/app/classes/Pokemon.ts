import TC from "../../../scripts/data/typechart.json";

// One external draft board's opinion of a Pokemon (see scripts/external_draft_boards)
export type ExternalTierCost = {
  source: string;
  value: number | null; // null when the board gives no points (disabled, or banned without a bannedValue)
  status: "allowed" | "banned" | "disabled";
};

// Stable key for a Pokemon: dex number, plus forme when there is one (e.g. "6", "6_Mega-X").
// Also the sprite file name and the DB key.
export function pokemonId(num: number, forme?: string | null): string {
  return forme && forme.trim() !== "" ? `${num}_${forme}` : `${num}`;
}


function multiplyIntersect(a: Record<string, number> = {}, b: Record<string, number> = {}) {
  const result: Record<string, number> = {};

  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);

  for (const key of keys) {
    const av = a[key] ?? 1;
    const bv = b[key] ?? 1;
    result[key] = av * bv;
  }

  return result;
}

type TypeChart = Record<string, Record<string, number>>;
const typechart = TC as TypeChart
// console.log("typechart keys:", Object.keys(typechart).slice(0, 20));

const TIER_POINTS: Record<string, number> = {
  "OU": 10, 
  "UUBL": 9, 
  "UU": 8, 
  "RUBL": 7, 
  "RU": 6, 
  "NUBL": 5, 
  "NU": 4, 
  "PUBL": 4, 
  "PU": 3, 
  "ZUBL": 3, 
  "ZU": 2,
  "NFE": 2,
  "LC": 2
};


export class Pokemon {
  id: string;
  name: string;
  num: number;
  tier: string;
  forme: string;
  isMega: boolean;
  types: string[];
  abilities: string[];
  learnset: string[];
  baseStats: Record<string, number>;
  isTeraCaptain: boolean;
  abilityDefenses: Record<string, number>;
  formatName: string;
  draftSeason: string;
  tierCostCustom: number | null;
  tierCostExternalList: ExternalTierCost[];


  constructor(species: any) {
    // this.name = species.name;
    // this.tier = species.tier ?? "Unknown";
    // this.types = species.types;
    // this.baseStats = species.baseStats;


    this.name = String(species.name);
    this.num = Number(species.num);
    this.tier = species.tier;
    this.forme = species.forme;
    this.types = Array.isArray(species.types) ? species.types.slice():  [];
    // this.types = Array.isArray(species.types) ? species.types.slice():  [];
    this.types = Array.isArray(species.types)
      ? species.types
          .filter((t: unknown): t is string => typeof t === "string") // type guard
          .map((t: string) => t.toLowerCase())
      : [];
    this.abilities = Object.values(species.abilities) ?? {};
    this.learnset = [];
    this.baseStats = {
      hp : species.baseStats?.hp ?? 0,
      atk : species.baseStats?.atk ?? 0,
      def : species.baseStats?.def ?? 0,
      spa : species.baseStats?.spa ?? 0,
      spd : species.baseStats?.spd ?? 0,
      spe : species.baseStats?.spe ?? 0,
    }
    this.abilities = species.abilities ?? {};

    this.isTeraCaptain = false;
    this.abilityDefenses = {};
    // Always derived from num + forme (a Showdown species' own `id` is a different thing, e.g. "charizardmegax")
    this.id = pokemonId(this.num, this.forme);
    // Showdown sets isMega on every Mega forme (Mega, Mega-X/Y/Z, F-Mega, ...). Fall back to the forme name for data without it.
    this.isMega = species.isMega ?? /Mega/.test(String(species.forme ?? ""));
    this.formatName = species.formatName ?? "";
    this.draftSeason = species.draftSeason ?? "";
    this.tierCostCustom = species.tierCostCustom ?? null;
    this.tierCostExternalList = Array.isArray(species.tierCostExternalList)
      ? species.tierCostExternalList.map((e: ExternalTierCost) => ({ ...e }))
      : [];
  }



  get tierCost() {
    return TIER_POINTS[this.tier] ?? 0;
  }

  get teraCost() {
    if (!this.isTeraCaptain) return 0;
    else if (this.tier === "OU") return 2;
    else if (["ZUBL", "ZU", "NFE", "LC"].includes(this.tier)) return 0.5;
    else return 1;
  }

  get cost() {
    return this.tierCost + this.teraCost;
  }

  get baseStatTotal() {
    return Object.values(this.baseStats).reduce((a, b) => a + b, 0);
  }

  get effectiveBaseStatTotal() {
    const bst = Object.values(this.baseStats).reduce((a, b) => a + b, 0);
    const { atk, spa } = this.baseStats;
    return bst - Math.min(atk, spa);
  }

  // Sprites are copied into public/sprite_folder/sprites by scripts/sprite_folder/publish-sprites.ts (public/ is served at the site root)
  get spritePath(): string {
    return `/sprite_folder/sprites/${this.id}.png`;
  }

  // get defensiveTypes() {
  //     if (Object.keys(this.types).length == 1) 
  //       return typechart[this.types[0]]
  //     else if (Object.keys(this.types).length == 0) 
  //       return typechart["stellar"]
  //     else
  //       return multiplyIntersect(typechart[this.types[0]], typechart[this.types[1]])
  get defensiveTypes() {
    if (this.types.length === 2) {
      return multiplyIntersect(
        typechart[this.types[0]],
        typechart[this.types[1]]
      );
    }

  // }
    if (this.types.length === 1) {
      return typechart[this.types[0]];
    }

    else
      return typechart["stellar"];
    
  }

  // get defensiveTotal() {
  //     if (Object.keys(this.abilityDefenses).length == 0)  
  //       return this.defensiveTypes
  //     else
  //       return multiplyIntersect(this.defensiveTypes, this.abilityDefenses)

  // }

    toJSON() {
      const json: any = { ...this }; // all normal fields

      // get all getter names from the prototype
      const proto = Object.getPrototypeOf(this);
      const props = Object.getOwnPropertyDescriptors(proto);

      for (const [key, descriptor] of Object.entries(props)) {
        if (typeof descriptor.get === "function") {
          // call the getter and add the value
          json[key] = (this as any)[key];
        }
      }

      // Fixed key order: one-value fields first, then the JSON-valued ones. Matches the column order of the
      // Pokemon table (scripts/db/schema.sql). Any key not listed here goes last.
      const order = [
        "draftSeason", "id", "name", "num", "forme", "isMega", "tier", "formatName",
        "tierCostCustom", "tierCost", "teraCost", "cost", "baseStatTotal", "effectiveBaseStatTotal",
        "isTeraCaptain", "spritePath",
        "types", "abilities", "abilityDefenses", "baseStats", "defensiveTypes", "learnset", "tierCostExternalList",
      ];
      const ordered: any = {};
      for (const key of order) if (key in json) ordered[key] = json[key];
      for (const key of Object.keys(json)) if (!(key in ordered)) ordered[key] = json[key];
      return ordered;
  }

  toggleTera () {
    this.isTeraCaptain = !this.isTeraCaptain

  }

  addAbility(s: string, n: number) {
    this.abilityDefenses[s] = n;

  }

  removeAbility(s: string) {
    delete this.abilityDefenses[s];

  }

  applyLearnset(movelist: string[]) {
    this.learnset = movelist;

  }
}



//poketeam class needs:
// team
//     size limit
//     list(pokemon, (1<=len<=limit))
//     list(tera_captains (1<=len))
//     sum(price)
