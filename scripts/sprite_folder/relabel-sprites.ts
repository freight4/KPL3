// Relabel icon-sheet cells (sprites/<n>.png for n > MAX_DEX, positional) to <dex>_<forme>.png using Showdown's BattlePokemonIconIndexes.
// Usage: npm run relabel-sprites            (dry run: prints the plan)
//        npm run relabel-sprites -- --apply (renames files; copy-then-delete, so nothing collides)
//        npm run relabel-sprites -- --refresh (re-download the index table first)
// The table (species id -> sheet cell) is downloaded once from Showdown's client and saved to
// scripts/data/pokemon-icon-indexes.json, which is what later runs read.
import * as fs from "fs";
import * as path from "path";
const { Dex } = require("pokemon-showdown");

const apply = process.argv.includes("--apply");
const refresh = process.argv.includes("--refresh");
const SOURCE_URL = "https://raw.githubusercontent.com/smogon/pokemon-showdown-client/master/play.pokemonshowdown.com/src/battle-dex-data.ts";
const indexFile = path.join(__dirname, "..", "data", "pokemon-icon-indexes.json");
// Cells up to MAX_DEX are the dex number already; only numbered files above it are positional cells to relabel
const MAX_DEX = 1025;
const dir = path.join(__dirname, "sprites");

async function loadIndexes(): Promise<Record<string, number>> {
  if (!refresh && fs.existsSync(indexFile)) return JSON.parse(fs.readFileSync(indexFile, "utf8"));
  console.log(`🌐 Downloading icon index table from ${SOURCE_URL}`);
  const res = await fetch(SOURCE_URL);
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const text = await res.text();
  const block = text.slice(text.indexOf("export const BattlePokemonIconIndexes:"), text.indexOf("export const BattlePokemonIconIndexesLeft"));
  const table: Record<string, number> = {};
  for (const m of block.matchAll(/^\s*([a-z0-9]+)\s*:\s*([0-9+ ]+),/gm)) table[m[1]] = m[2].split("+").reduce((x, y) => x + Number(y), 0);
  if (!Object.keys(table).length) throw new Error("could not parse BattlePokemonIconIndexes");
  fs.writeFileSync(indexFile, JSON.stringify(table, null, 1) + "\n");
  console.log(`💾 Saved ${Object.keys(table).length} entries to ${indexFile}`);
  return table;
}

async function main() {
const table = await loadIndexes();
const pending = new Set(fs.readdirSync(dir).filter(f => /^\d+\.png$/.test(f)).map(f => parseInt(f, 10)).filter(n => n > MAX_DEX));
const plan: { from: number; to: string; name: string }[] = [];
const problems: string[] = [];
const seen = new Map<number, string>();

for (const [id, idx] of Object.entries(table)) {
  if (!pending.has(idx)) continue;
  const sp = Dex.species.get(id);
  if (!sp.exists) { problems.push(`${idx}: unknown species "${id}"`); continue; }
  const to = sp.forme ? `${sp.num}_${sp.forme}` : `${sp.num}`;
  // Showdown points two species at one cell (Toxtricity Gmax/Low-Key Gmax, Meowstic M/F Mega): that sprite is copied to each id
  seen.set(idx, sp.name);
  plan.push({ from: idx, to, name: sp.name });
}
plan.sort((a, b) => a.from - b.from);
for (const i of pending) if (!seen.has(i)) problems.push(`${i}: no species maps to this cell`);
const targets = plan.map(p => p.to);
for (const t of new Set(targets.filter((t, i) => targets.indexOf(t) !== i))) problems.push(`target collision: ${t}`);
for (const p of plan) if (fs.existsSync(path.join(dir, `${p.to}.png`))) problems.push(`${p.from} -> ${p.to}.png already exists`);

for (const p of plan) console.log(`${p.from}.png -> ${p.to}.png   (${p.name})`);
console.log(`\n${plan.length} mappings, ${problems.length} problems`);
problems.forEach(x => console.log("⚠️ ", x));

if (apply) {
  if (problems.length) { console.error("Refusing to apply with problems."); process.exit(1); }
  for (const p of plan) fs.copyFileSync(path.join(dir, `${p.from}.png`), path.join(dir, `${p.to}.png`));
  for (const from of new Set(plan.map(p => p.from))) fs.rmSync(path.join(dir, `${from}.png`));
  console.log("✅ renamed");
}
}
main().catch(e => { console.error(e); process.exit(1); });
