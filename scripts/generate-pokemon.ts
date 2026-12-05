import * as fs from "fs";
import * as path from "path";
import * as PS from "pokemon-showdown";
const Dex = PS.Dex;
import { Pokemon } from "@classes/Pokemon";

type Mismatch = { name: string; field: string; showdown: unknown; pokeapi: unknown };

const toId = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");
const sameSet = (a: string[], b: string[]) =>
  a.length === b.length && [...a].sort().every((v, i) => v === [...b].sort()[i]);

// PokeAPI stat names -> Showdown stat keys
const STAT_KEYS: Record<string, string> = {
  hp: "hp", attack: "atk", defense: "def",
  "special-attack": "spa", "special-defense": "spd", speed: "spe",
};

// Compare one Showdown species against its PokeAPI record
function compareRecords(sd: any, api: any): Mismatch[] {
  const out: Mismatch[] = [];
  const add = (field: string, showdown: unknown, pokeapi: unknown) =>
    out.push({ name: sd.name, field, showdown, pokeapi });

  const sdTypes = (sd.types ?? []).map((t: string) => t.toLowerCase());
  const apiTypes = api.types.map((t: any) => t.type.name);
  if (!sameSet(sdTypes, apiTypes)) add("types", sdTypes, apiTypes);

  for (const s of api.stats) {
    const key = STAT_KEYS[s.stat.name];
    const sdVal = sd.baseStats?.[key];
    if (sdVal !== s.base_stat) add(`baseStats.${key}`, sdVal, s.base_stat);
  }

  const sdAbilities: string[] = Object.values(sd.abilities ?? {}).map((a) => toId(String(a)));
  const apiAbilities = api.abilities.map((a: any) => toId(a.ability.name));
  if (!sameSet([...new Set<string>(sdAbilities)], [...new Set<string>(apiAbilities)])) {
    add("abilities", Object.values(sd.abilities ?? {}), api.abilities.map((a: any) => a.ability.name));
  }

  return out;
}

// PokeAPI path (kept for preservation): fetch learnsets from PokeAPI and collect Showdown/PokeAPI mismatches
async function enrichFromPokeApi(pokemonList: Pokemon[], rawSpecs: any[]): Promise<Mismatch[]> {
  const mismatches: Mismatch[] = [];

  await Promise.all(
    rawSpecs.map(async (sd, index) => {
      try {
        const response = await fetch(`https://pokeapi.co/api/v2/pokemon/${sd.name.toLowerCase()}`);
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const data = await response.json() as any;

        pokemonList[index].applyLearnset(data.moves.map((m: any) => m.move.name));
        mismatches.push(...compareRecords(sd, data));
      } catch (err) {
        console.warn(`Failed to fetch learnset for ${sd.name}:`, err);
        (pokemonList[index] as any).learnsetFailed = true;
        mismatches.push({
          name: sd.name,
          field: "fetch",
          showdown: sd.name.toLowerCase(),
          pokeapi: `not found / error: ${(err as Error).message}`,
        });
      }
    })
  );

  return mismatches;
}

// PokeAPI Pokemon that Showdown has no species for (checked against ALL Showdown species, not just the tier-filtered list)
async function findPokeApiOnly(dex: any): Promise<Mismatch[]> {
  const response = await fetch("https://pokeapi.co/api/v2/pokemon?limit=100000");
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  const list = (await response.json() as any).results as { name: string }[];

  const showdownIds = new Set<string>(dex.species.all().map((sp: any) => toId(sp.name)));
  return list
    .filter(p => !showdownIds.has(toId(p.name)))
    .map(p => ({ name: p.name, field: "missing_in_showdown", showdown: null, pokeapi: p.name }));
}

// Configuration
const tiers = ['OU', 'UUBL', 'UU', 'RUBL', 'RU', 'NUBL', 'NU', 'PUBL', 'PU', 'ZUBL', 'ZU', 'NFE', 'LC'];
const banned = [
  'Ogerpon-Teal-Tera', 
  'Ogerpon-Wellspring-Tera', 
  'Ogerpon-Cornerstone-Tera', 
  "Pikachu-Original", 
  "Pikachu-Hoenn", 
  "Pikachu-Sinnoh", 
  "Pikachu-Unova", 
  "Pikachu-Kalos", 
  "Pikachu-Alola", 
  "Pikachu-Partner", 
  "Pikachu-Starter", 
  "Pikachu-World", 
  "Pikachu-Rock-Star", 
  "Pikachu-Belle", 
  "Pikachu-Pop-Star", 
  "Pikachu-PhD", 
  "Pikachu-Libre", 
  "Pikachu-Cosplay"
];

// Modes: which Showdown dex to read, how the output is labelled, and where learnsets come from
//   moveSource "showdown": learnsets from the dex's own movepools (no PokeAPI calls, no mismatches.json)
//   moveSource "pokeapi":  learnsets from PokeAPI, plus the Showdown vs PokeAPI mismatches.json report
// Run with: npm run generate -- <mode>  (or the generate:gen9ou / generate:champions shortcuts)
type Mode = { dex: any; formatName: string; draftSeason: string; moveSource: "showdown" | "pokeapi"; requireInGame: boolean };
const MODES: Record<string, Mode> = {
  gen9ou: { dex: Dex, formatName: "gen9ou", draftSeason: "s3", moveSource: "pokeapi", requireInGame: false },
  // In the champions mod, species not in the game are flagged isNonstandard (e.g. "Past")
  champions: { dex: Dex.mod("champions"), formatName: "champions", draftSeason: "s4", moveSource: "showdown", requireInGame: true },
};

// Showdown move id/name -> PokeAPI-style slug (e.g. "Throat Chop" -> "throat-chop")
const moveSlug = (name: string) => name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

// Main execution
async function generatePokemonData() {
  const args = process.argv.slice(2);
  const modeName = args.find(a => !a.startsWith("--"));
  const mode = modeName ? MODES[modeName] : undefined;
  if (!modeName || !mode) {
    const options = Object.keys(MODES).join(" | ");
    console.error(modeName ? `❌ Unknown mode "${modeName}".` : "❌ No mode given.");
    console.error(`Usage: npm run generate -- <mode>   (modes: ${options})`);
    process.exit(1);
  }
  const dex = mode.dex;

  console.log(`🔍 [${modeName}] Fetching Pokemon species data from Pokemon Showdown...`);

  // Get raw species data
  const raw_specs = dex.species.all().filter((obj: any) =>
    tiers.includes(obj.tier ?? "") &&
    !banned.includes(obj.name) &&
    (!mode.requireInGame || (obj.exists && !obj.isNonstandard))
  );

  console.log(`📊 Found ${raw_specs.length} Pokemon`);

  // Create Pokemon objects, labelled with format / season
  const pokemonList = raw_specs.map((sp: any) => {
    const pokemon = new Pokemon({
      ...sp,
      format_name: mode.formatName,
      draft_season: mode.draftSeason,
      tier_custom: "",
    });
    if (mode.moveSource === "showdown") {
      // Learnsets from Showdown (handles formes and pre-evolutions for this dex)
      const moves = [...dex.species.getMovePool(sp.id)].map((id: string) => moveSlug(dex.moves.get(id).name));
      pokemon.applyLearnset(moves);
    }
    return pokemon;
  });

  // PokeAPI path: learnsets + mismatch report
  let mismatches: Mismatch[] | null = null;
  if (mode.moveSource === "pokeapi") {
    console.log("🌐 Fetching learnsets from PokeAPI...");
    mismatches = await enrichFromPokeApi(pokemonList, raw_specs);
    try {
      mismatches.push(...await findPokeApiOnly(dex));
    } catch (err) {
      console.warn("Could not fetch PokeAPI Pokemon list:", err);
    }
  }

  const outputDir = path.join(__dirname, "..", "src", "app", "outputs", "current");
  if (!fs.existsSync(outputDir)) {
    fs.mkdirSync(outputDir, { recursive: true });
  }

  // Write to JSON
  const outputPath = path.join(outputDir, "pokemon-data.json");
  fs.writeFileSync(outputPath, JSON.stringify(pokemonList, null, 2), "utf8");
  console.log(`✅ Pokemon data written to ${outputPath}`);

  // Optional: Write raw specs for debugging
  const rawOutputPath = path.join(outputDir, "pokemon-raw.json");
  fs.writeFileSync(rawOutputPath, JSON.stringify(raw_specs, null, 2), "utf8");
  console.log(`✅ Raw specs written to ${rawOutputPath}`);

  // mismatches.json only belongs to the run that made it: remove any left over from a previous run
  const mismatchPath = path.join(outputDir, "mismatches.json");
  if (!mismatches && fs.existsSync(mismatchPath)) {
    fs.unlinkSync(mismatchPath);
    console.log("🧹 Removed stale mismatches.json from a previous run");
  }
  if (mismatches) {
    fs.writeFileSync(mismatchPath, JSON.stringify(mismatches, null, 2), "utf8");
    console.log(`⚠️  ${mismatches.length} mismatched records written to ${mismatchPath}`);
  }
}

// Run the script
generatePokemonData().catch((err) => {
  console.error("❌ Error generating Pokemon data:", err);
  process.exit(1);
});
