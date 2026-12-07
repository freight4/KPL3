// Copy only the sprites one season uses into the app: scripts/sprite_folder/sprites/<id>.png -> public/sprite_folder/sprites/ (served at /sprite_folder/sprites/<id>.png)
// Usage: npm run publish-sprites -- <season>   (clears public/sprite_folder/sprites first)
import * as fs from "fs";
import * as path from "path";
import { getSeason } from "../lib/season-config";

const config = getSeason(process.argv[2]);
if (!config) {
  console.error(`❌ Unknown or missing season "${process.argv[2] ?? ""}". Usage: npm run publish-sprites -- <season>`);
  process.exit(1);
}

const dataFile = path.join(__dirname, "..", "outputs", config.season, "pokemon-data.json");
const sourceDir = path.join(__dirname, "sprites");
const targetDir = path.join(__dirname, "..", "..", "public", "sprite_folder", "sprites");

// Same id rule as pokemonId() in src/app/classes/Pokemon.ts (older s3 data has no id field)
const idOf = (p: any): string => p.id ?? (p.forme && String(p.forme).trim() ? `${p.num}_${p.forme}` : `${p.num}`);

const pokemon: any[] = JSON.parse(fs.readFileSync(dataFile, "utf8"));
const ids = [...new Set(pokemon.map(idOf))];

fs.rmSync(targetDir, { recursive: true, force: true });
fs.mkdirSync(targetDir, { recursive: true });

const missing: string[] = [];
for (const id of ids) {
  const src = path.join(sourceDir, `${id}.png`);
  if (fs.existsSync(src)) fs.copyFileSync(src, path.join(targetDir, `${id}.png`));
  else missing.push(id);
}

console.log(`✅ [${config.season}] Copied ${ids.length - missing.length} of ${ids.length} sprites to ${targetDir}`);
if (missing.length) {
  console.log(`⚠️  ${missing.length} sprites missing from scripts/sprite_folder/sprites:`);
  console.log(`   ${missing.join(", ")}`);
}
