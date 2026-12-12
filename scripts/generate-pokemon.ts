import * as fs from "fs";
import * as path from "path";
import * as PS from "pokemon-showdown";
const Dex = PS.Dex;
import { Pokemon } from "@classes/Pokemon";
import { getSeason, SEASONS, SEASON_ALIASES } from "./lib/season-config";
import { filterSpecies, rawSpecies } from "./lib/filters";
import { attachExternal, loadBoards } from "./lib/external-boards";
import { assignTierCostCustom } from "./lib/scoring";
import { installedShowdownCommit } from "./lib/showdown-version";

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
        // Recorded in generation-report.json (learnsets.failed and mismatches)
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

// Showdown move id/name -> PokeAPI-style slug (e.g. "Throat Chop" -> "throat-chop")
const moveSlug = (name: string) => name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

const USAGE = `Usage: npm run generate -- <season> [--out <dir>] [--force]
  seasons: ${Object.keys(SEASONS).join(" | ")}  (old names: ${Object.keys(SEASON_ALIASES).join(", ")})
  --out <dir>  write to <dir> instead of scripts/outputs/<season>/
  --force      allow overwriting a frozen season's outputs`;

function parseArgs(argv: string[]) {
  const outIdx = argv.indexOf("--out");
  const out = outIdx >= 0 ? argv[outIdx + 1] : undefined;
  if (outIdx >= 0 && (!out || out.startsWith("--"))) throw new Error("--out needs a directory");
  // Positional args, skipping flags and the value that follows --out
  const positional = argv.filter((a, i) => !a.startsWith("--") && !(outIdx >= 0 && i === outIdx + 1));
  return { seasonName: positional[0], out, force: argv.includes("--force") };
}

const writeJson = (file: string, data: unknown) => fs.writeFileSync(file, JSON.stringify(data, null, 2), "utf8");

const countBy = <T>(items: T[], key: (x: T) => string) =>
  items.reduce<Record<string, number>>((m, x) => ((m[key(x)] = (m[key(x)] ?? 0) + 1), m), {});

// Main execution
async function generatePokemonData() {
  const { seasonName, out, force } = parseArgs(process.argv.slice(2));
  const config = getSeason(seasonName);
  if (!config) {
    console.error(seasonName ? `❌ Unknown season "${seasonName}".` : "❌ No season given.");
    console.error(USAGE);
    process.exit(1);
  }

  const outputDir = out ? path.resolve(out) : path.join(__dirname, "outputs", config.season);
  if (config.frozen && !out && !force) {
    console.error(`❌ Season ${config.season} is frozen: outputs/${config.season}/pokemon-data.json holds hand-edited league data.`);
    console.error("   Use --out <dir> to regenerate it somewhere else, or --force to overwrite it.");
    process.exit(1);
  }

  // The season's data must come from the Showdown commit it was configured for
  const installed = installedShowdownCommit(__dirname);
  if (config.showdownCommit && installed !== config.showdownCommit) {
    console.error(`❌ Season ${config.season} needs pokemon-showdown commit ${config.showdownCommit},`);
    console.error(`   but ${installed ? `commit ${installed}` : "an npm release"} is installed.`);
    console.error(`   Set that commit in scripts/package.json and run npm install (see scripts-README.md).`);
    process.exit(1);
  }

  // Everything the run decided, in full, for generation-report.json. The console only tracks progress.
  const report: Record<string, any> = {
    generatedAt: new Date().toISOString(),
    season: config.season,
    formatName: config.formatName,
    showdown: { dexMod: config.dexMod, installedCommit: installed ?? "npm release" },
  };

  const dex = config.dexMod ? Dex.mod(config.dexMod as any) : Dex;
  console.log(`🔍 [${config.season}] Generating from Showdown (${config.dexMod ?? "base"} dex, ${installed ? `commit ${installed.slice(0, 7)}` : "npm release"})`);

  // 1. Raw: every species in the dex, or only in-game ones when requireInGame is on
  const all = dex.species.all();
  const raw = rawSpecies(all, config);
  report.raw = { species: raw.length, speciesInDex: all.length, requireInGame: config.requireInGame };

  // 2. Filters -> the season's pool
  console.log("🔎 Filtering...");
  const { kept, stages, added } = filterSpecies(raw, config, dex, __dirname);
  report.filters = stages.map(s => ({ name: s.name, removedCount: s.removed.length, remaining: s.remaining, removed: s.removed }));
  report.manualAdditions = added;
  report.pool = { count: kept.length, byTier: countBy(kept, (sp: any) => sp.tier) };

  // 3. Build Pokemon objects
  console.log(`🧱 Building ${kept.length} Pokemon (learnsets from ${config.moveSource === "pokeapi" ? "PokeAPI" : "Showdown"})...`);
  const pokemonList: Pokemon[] = kept.map((sp: any) => {
    const pokemon = new Pokemon({ ...sp, formatName: config.formatName, draftSeason: config.season });
    if (config.moveSource === "showdown") {
      // Learnsets from Showdown (handles formes and pre-evolutions for this dex)
      const moves = [...dex.species.getMovePool(sp.id)].map((id: string) => moveSlug(dex.moves.get(id).name));
      pokemon.applyLearnset(moves);
    }
    return pokemon;
  });

  const ids = pokemonList.map(p => p.id);
  const dupIds = ids.filter((id, i) => ids.indexOf(id) !== i);
  if (dupIds.length) throw new Error(`Duplicate Pokemon ids: ${dupIds.join(", ")}`);

  // PokeAPI path: learnsets + mismatch report
  let mismatches: Mismatch[] | null = null;
  if (config.moveSource === "pokeapi") {
    console.log("🌐 Fetching learnsets from PokeAPI...");
    mismatches = await enrichFromPokeApi(pokemonList, kept);
    try {
      mismatches.push(...await findPokeApiOnly(dex));
    } catch (err) {
      mismatches.push({ name: "(all)", field: "pokeapi_list", showdown: null, pokeapi: `could not fetch: ${(err as Error).message}` });
    }
  }
  report.learnsets = {
    source: config.moveSource,
    failed: pokemonList.filter(p => (p as any).learnsetFailed).map(p => p.name),
  };

  // 4. External boards + custom points
  if (config.externalSources.length) {
    console.log("🎯 Scoring against external boards...");
    const boards = loadBoards(config.externalSources, __dirname);
    const attach = attachExternal(pokemonList, kept, boards, config.externalAliases);
    const maxPoints = Object.fromEntries(boards.map(b => [b.source, b.maxPoints]));
    const score = assignTierCostCustom(pokemonList, config.tierRanges, maxPoints, config.costAdjust);

    // Points given out per tier, to check against tierRanges
    const byTier: Record<string, { count: number; range: [number, number] | null; min: number | null; max: number | null }> = {};
    for (const p of pokemonList) {
      const t = (byTier[p.tier] ??= { count: 0, range: config.tierRanges[p.tier] ?? null, min: null, max: null });
      t.count++;
      if (p.tierCostCustom !== null) {
        t.min = t.min === null ? p.tierCostCustom : Math.min(t.min, p.tierCostCustom);
        t.max = t.max === null ? p.tierCostCustom : Math.max(t.max, p.tierCostCustom);
      }
    }

    report.externalBoards = {
      sources: config.externalSources.map((s, i) => ({ ...s, source: boards[i].source, maxPoints: boards[i].maxPoints })),
      aliases: config.externalAliases ?? {},
      matched: attach.matched,
      inherited: attach.inherited,
      onNoBoard: attach.missing,
    };
    report.scoring = {
      scored: score.scored,
      unscored: pokemonList.length - score.scored,
      byTier,
      tierHasNoRange: score.noRange,
      noBoardValue: score.noExternal,
      bannedOrDisabled: score.bannedOrDisabled,
    };

    // Counts of Pokemon per tier and custom cost, for a high-level look at how to adjust costs.
    // Tiers are in tierRanges order; costs ascending; Pokemon with no cost are counted by reason.
    const tierOrder = Object.keys(config.tierRanges);
    const tierPos = (t: string) => (tierOrder.includes(t) ? tierOrder.indexOf(t) : tierOrder.length);
    const tiers = [...new Set(score.details.map(d => d.tier))].sort((a, b) => tierPos(a) - tierPos(b) || a.localeCompare(b));
    report.costBreakdown = Object.fromEntries(tiers.map(tier => {
      const inTier = score.details.filter(d => d.tier === tier);
      const costs = countBy(inTier.filter(d => d.tierCostCustom !== null), d => String(d.tierCostCustom));
      const sortedCosts = Object.fromEntries(Object.entries(costs).sort((x, y) => Number(x[0]) - Number(y[0])));
      const noCost = countBy(inTier.filter(d => d.tierCostCustom === null), d => d.note ?? "unscored");

      // One row per distinct score (tied Pokemon share a row): how many, which board values produced it,
      // and the percentile and cost the range logic gave it. Lowest score first.
      const scored = inTier.filter(d => d.boardScore !== null);
      const byScore = [...new Set(scored.map(d => d.boardScore as number))].sort((x, y) => x - y).map(score => {
        const group = scored.filter(d => d.boardScore === score);
        const boardValues = countBy(group, d => Object.entries(d.boards).map(([src, b]) => `${src}=${b.value ?? b.status}`).join(", "));
        return { score, count: group.length, percentile: group[0].percentile, tierCostCustom: group[0].tierCostCustom, boardValues };
      });
      return [tier, { count: inTier.length, range: config.tierRanges[tier] ?? null, byScore, byCost: sortedCosts, noCost }];
    }));
    report.costTotals = Object.fromEntries(
      Object.entries(countBy(score.details.filter(d => d.tierCostCustom !== null), d => String(d.tierCostCustom)))
        .sort((x, y) => Number(x[0]) - Number(y[0])));
  }

  // Sprite check: public/sprite_folder/sprites/<id>.png for every Pokemon in the pool
  const spriteDir = path.resolve(__dirname, "..", "public", "sprite_folder", "sprites");
  if (fs.existsSync(spriteDir)) {
    const files = new Set(fs.readdirSync(spriteDir));
    const have = pokemonList.filter(p => files.has(`${p.id}.png`));
    const missing = pokemonList.filter(p => !files.has(`${p.id}.png`));
    report.sprites = {
      folder: spriteDir,
      total: pokemonList.length,
      available: have.length,
      missing: missing.length,
      availableIds: have.map(p => p.id),
      missingList: missing.map(p => ({ id: p.id, name: p.name })),
    };
  } else {
    report.sprites = { folder: spriteDir, error: "folder not found" };
  }

  // 5. Write
  fs.mkdirSync(outputDir, { recursive: true });
  const written: string[] = [];
  const write = (file: string, data: unknown) => { writeJson(path.join(outputDir, file), data); written.push(file); };

  write("pokemon-raw.json", raw);
  write("pokemon-data.json", pokemonList);

  // Showdown vs PokeAPI differences (PokeAPI seasons) go in the report, not a file of their own
  if (mismatches) report.mismatches = { count: mismatches.length, records: mismatches };

  // A mismatches.json from before it moved into the report would be stale
  const oldMismatchPath = path.join(outputDir, "mismatches.json");
  if (fs.existsSync(oldMismatchPath)) {
    fs.unlinkSync(oldMismatchPath);
    console.log("🧹 Removed old mismatches.json (now part of generation-report.json)");
  }

  report.filesWritten = [...written, "generation-report.json"];
  write("generation-report.json", report);

  console.log(`✅ [${config.season}] Done: ${pokemonList.length} Pokemon (from ${raw.length} raw species)` +
    (report.scoring ? `, ${report.scoring.scored} scored` : ""));
  console.log(`   Wrote to ${outputDir}: ${written.join(", ")}`);
  console.log("   Details (filters, board matches, scoring): generation-report.json");
}

// Run the script
generatePokemonData().catch((err) => {
  console.error("❌ Error generating Pokemon data:", err);
  process.exit(1);
});
