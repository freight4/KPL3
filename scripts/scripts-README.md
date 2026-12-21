# Pokemon Data Generation Scripts

This folder is a standalone Node project with its own `package.json`, `tsconfig.json` and `node_modules`, kept separate from the Angular app. It holds everything that produces Pokémon data: the generate script, its raw and final outputs per season, the external draft boards, and the sprite sources. The app itself holds no Pokémon data. It reads each season from the MySQL `Pokemon` table through the backend.

## Folder layout

```
scripts/
  generate-pokemon.ts          # orchestrates: raw -> filter -> build -> score -> write
  lib/season-config.ts         # per-season config (tiers, banned, ranges, sources, manual additions)
  lib/filters.ts               # raw -> the season's pool
  lib/external-boards.ts       # load normalized boards, attach tierCostExternalList
  lib/scoring.ts               # assignTierCostCustom(...)
  config/s4-manual-additions.json
  external_draft_boards/       # original CSV exports of external boards (unchanged)
    normalized/brbdl-s4.json   # same boards, names matched to Showdown
    normalized/website-s4.json
  db/schema.sql                # current schema of every table in the `dbmaster` database
  db/migrations/               # numbered SQL scripts that changed the schema
  db/load_pokemon.py           # loads outputs/<season>/pokemon-data.json into the Pokemon table
  outputs/s3/                  # pokemon-raw.json, pokemon-data.json (frozen, see below)
  outputs/s4/                  # pokemon-raw.json, pokemon-data.json, generation-report.json
  data/pokemon-icon-indexes.json  # Showdown's icon-sheet cell for each species (saved copy, see Sprites)
  sprite_folder/               # icon sheets, sprite_splice.py, relabel-sprites.ts, publish-sprites.ts, sprites/<id>.png
```

Outside this folder:

| Path | What it is |
| --- | --- |
| `src/app/Pokemon_API/pokemon_api.py` | `GET /pokemon?season=s4`, which the app's `PokedexService` calls |
| `public/sprite_folder/sprites/` | The sprites the app serves, written by `publish-sprites` |
| `src/app/services/season.service.ts` | The season the app shows (from `ACTIVE_SEASON` on the server, `s4` if it can't be reached) |

## Workflow

### Rebuild the outputs (day to day)

Run these from the repo root unless a step says otherwise. Steps 3 and 5 overwrite tracked files or database rows, so do them on purpose.

1. **Install dependencies** (first time, and after changing the Showdown commit): `cd scripts && npm install`. This also builds Showdown (see below), so it takes about a minute.
2. **Preview without overwriting** (optional, recommended after changing config, filters, scoring or the app's `Pokemon` class): `cd scripts && npm run generate -- s4 --out ../tmp-s4`. Compare `tmp-s4/` with `scripts/outputs/s4/` (`git diff --no-index`), check the per-filter counts and scoring report, then delete `tmp-s4/`.
3. **Generate the season:** `cd scripts && npm run generate -- s4` (or `npm run generate:s4`). Overwrites `outputs/s4/` (`pokemon-raw.json`, `pokemon-data.json`, `generation-report.json`). Look at `git diff scripts/outputs/s4` before committing. A frozen season such as s3 is refused unless you pass `--force` (see "s3 is frozen").
4. **Check the load without touching the database:** `python scripts/db/load_pokemon.py s4 --dry-run`. It validates the JSON and prints the row count.
5. **Load it into MySQL:** `python scripts/db/load_pokemon.py s4`. Replaces that season's `Pokemon` rows in one transaction, so it is safe to re-run, then lists any draft picks (`Team` rows) whose `pokemon_id` is not in the season.
6. **Publish its sprites:** `cd scripts && npm run publish-sprites -- s4`. Clears `public/sprite_folder/sprites/`, copies in only the sprites that season uses, then lists any that are missing.

Re-run steps 3 to 5 whenever anything that feeds the data changes: the season config, filters, scoring, the external boards, the Showdown commit, or the app's `Pokemon` class (its computed costs, stats and `toJSON` key order all end up in the outputs and the table).

Old mode names still work: `gen9ou` means `s3` and `champions` means `s4`.

### First-time setup (database and env files)

1. **Env files:** `env/database.env` (`KPL_DB_HOST`, `KPL_DB_USERNAME`, `KPL_DB_PASSWORD`) and `env/discord.env` live in the repo's `env/` folder, which is git-ignored. `load_pokemon.py` reads `database.env`. See `WORKTREE-COMMANDS.md` for copying them into a new worktree.
2. **Tables:** run `scripts/db/migrations/001_...` then `002_...` in order. Run each statement on its own in DBeaver (Ctrl+Enter) or the whole file with Alt+X. Both drop and recreate tables, so only run them on a database that holds no real picks. `scripts/db/schema.sql` shows the resulting tables. After a schema change, add a numbered migration and update `schema.sql`.
3. Then do steps 3 to 6 above to fill the `Pokemon` table.

### Showdown data version

All species, tier and learnset data comes from the `pokemon-showdown` package in `scripts/node_modules/`, read locally with no network calls. npm releases lag Showdown's GitHub by months: the last one, from July 2026, predates Champions Reg M-D and the RU split. So the package is installed **straight from GitHub, pinned to one commit**, in `scripts/package.json`:

```json
"pokemon-showdown": "git+https://github.com/smogon/pokemon-showdown.git#<commit>"
```

A GitHub install has no pre-built code, so the `postinstall` script runs Showdown's own build (`node node_modules/pokemon-showdown/build`) after every `npm install`. `types/pokemon-showdown.d.ts` stands in for the type declarations the npm release would include.

Each season records its commit as `showdownCommit` in `lib/season-config.ts`. `generate` refuses to run if the installed commit (read from `package-lock.json`) is different, so a season is always generated from the data it was set up with.

**s4** uses `362d397`, the last Champions data commit of 2026-12-02 ("Implement Champions v1.3.0 data", plus that day's build fix and forme learnset fix).

**To update the data, e.g. for a new season or regulation:**
1. Find the commit on GitHub. The history of [`data/mods/champions`](https://github.com/smogon/pokemon-showdown/commits/master/data/mods/champions) shows when the data changed.
2. Put its full commit id in `scripts/package.json`, then run `npm install`.
3. Set the same id as `showdownCommit` on the season in `lib/season-config.ts`.
4. Run `npm run generate -- <season> --out <some dir>` and review the per-filter counts and scoring report before generating for real.

Only one commit can be installed at a time. Regenerating an older season means installing its commit again, so finished seasons are best kept as committed outputs. s3 has no `showdownCommit`: it is frozen, and was generated from an npm release.

### Generate options

| Option | Effect |
| --- | --- |
| `--out <dir>` | Write to `<dir>` instead of `outputs/<season>/`, for example to compare against the committed files |
| `--force` | Allow overwriting a frozen season |

## What generate does

1. **Raw:** writes the season's full scope to `pokemon-raw.json`. With `requireInGame` on (s4), that is every species in the game, i.e. with an empty `isNonstandard` field. A Showdown mod like `champions` still contains every species and flags the rest `Past`, `Future`, `CAP` and so on. With it off (s3), it is the whole dex. Diff raw against `pokemon-data.json` to see everything the filters changed.
2. **Filters** (`lib/filters.ts`), applied in order on the way to `pokemon-data.json`. The script prints what each one removed.
   1. tier (`includeTiers`)
   2. `banned`
   3. redundant formes (`redundantFormes`): Showdown cosmetic formes if `cosmetic` is on, in-battle-only formes that need no item (Mimikyu-Busted, Castform-Sunny, Aegislash-Blade...) if `battleOnly` is on, and every name in `names`. Megas and Primals always stay. A name that isn't in Showdown's dex stops the script.
   4. manual additions (`config/<season>-manual-additions.json`): Showdown names forced into the pool, for Pokémon Showdown's data lags on. Names are looked up in the full dex, so species Showdown marks unavailable can be added. An unknown name stops the script.
3. **Learnsets:** from Showdown's movepools (`moveSource: "showdown"`), or from PokeAPI (`"pokeapi"`), which also records Showdown vs PokeAPI differences in the report's `mismatches` section (`fetch`, `types`, `baseStats.*`, `abilities`, `missing_in_showdown`).
4. **External boards** (`lib/external-boards.ts`): each Pokémon gets `tierCostExternalList`, one `{ source, value, status }` per board. It uses the Pokémon's own entry, then an `externalAliases` entry, then, for formes that need no item, its base species' entry (Raichu-Alola uses Raichu's). Megas never inherit from their base. `value` is the board's points. A banned entry gets the board's `bannedValue` if one is set (in s4 both boards count banned as 22), and otherwise `null`, as do disabled entries.
5. **Custom points** (`lib/scoring.ts`): `tierCostCustom` places each Pokémon inside its Showdown tier's range in `tierRanges`. It is worked out one tier at a time:
   1. **Board score.** Each board value is divided by that board's max points (`value / maxPoints`), and the Pokémon's non-null values are averaged. A Pokémon on one board uses that board alone. A banned entry counts as the board's `bannedValue` (s4: 22), so its scaled value can be above 1. Disabled entries, and banned entries with no `bannedValue`, have no value and are skipped. A Pokémon with no value on any board has no score.
   2. **Dense rank within the tier.** Take the tier's distinct scores, lowest to highest, and space them evenly from 0 to 1. With `n` distinct scores, the score in position `i` (counting from 0) gets `percentile = i / (n - 1)`. Pokémon with the same score share a position, and the number of Pokémon at a score doesn't affect spacing. If the whole tier has one distinct score, the percentile is 0.5.
   3. **Map onto the tier's range.** `tierCostCustom = round(min + percentile * (max - min))`, with `[min, max]` from `tierRanges`. So the lowest score in a tier always gets `min` and the highest always gets `max`. Several neighbouring percentiles can round to the same cost, which is how clumps form.
   4. **Optional tier adjustment** (`costAdjust`, see below).

   `tierCostCustom` is `null` when a Pokémon has no board score or its tier has no range.

   **Example (RU, range 2 to 10, before adjustment):** a tier with 21 distinct scores steps by 1/20 = 0.05. The 4th lowest score has percentile 0.15, so cost `round(2 + 0.15 * 8)` = 3. Because 21 scores share 9 costs (2 to 10), about 2 to 3 distinct scores land on each cost.

   **Tier adjustment (`costAdjust`).** The linear mapping above can leave a tier too bottom-heavy. A season can reshape one tier afterward with `costAdjust: { "<tier>": { liftFrom: N } }`. It runs after step 3 and does two things:
   1. Every Pokémon with cost `>= N` goes up one point, capped at the tier's max. Pokémon already at the max stay there, so the top two costs merge.
   2. The Pokémon below `N` are re-spread evenly **by count** over the costs `min` to `N`, ordered by board score. Pokémon with identical scores always stay at the same cost, so the groups are only approximately equal.

   s4 uses `{ "RU": { liftFrom: 4 } }` with range `[2, 10]`: costs 4 to 10 become 5 to 10, and the roughly 90 Pokémon that were at 2 or 3 are spread over 2, 3 and 4 (about 30 each). After an adjustment, a Pokémon's `percentile` in the report is its final cost's position in the range, `(cost - min) / (max - min)`, instead of its rank. Tiers without a `costAdjust` entry are not affected.
6. **Write:** `pokemon-raw.json`, `pokemon-data.json` and `generation-report.json`.

### generation-report.json

The console only shows progress and what was written. The full detail of each run goes in `outputs/<season>/generation-report.json`:

| Key | Contents |
| --- | --- |
| `generatedAt`, `season`, `formatName`, `showdown` | When the run happened, and which Showdown mod and commit it used |
| `raw` | Raw species count, the dex total, and whether `requireInGame` applied |
| `filters` | Each filter step, with its count, what's left, and the full list of names it removed |
| `manualAdditions` | Names forced into the pool |
| `pool` | Pool size and count per Showdown tier |
| `learnsets` | Learnset source, and any Pokémon whose learnset failed (PokeAPI) |
| `externalBoards` | Each board's settings, how many matched, which values came from an alias or base species (`inherited`), and Pokémon on no board |
| `scoring` | Scored and unscored counts. `byTier`: each tier's count, configured range, and actual min and max points. `tierHasNoRange`, `noBoardValue`, `bannedOrDisabled` |
| `costBreakdown` | Per tier (in `tierRanges` order): `count`, `range`, and `byScore`, one row per distinct board score, lowest first: `score`, `count`, `percentile`, `tierCostCustom`, and `boardValues` (each combination of board values that gave that score, with counts). Also `byCost` (Pokémon per cost) and `noCost` (Pokémon without a cost, by reason). Use it to see how scores turn into costs and whether the spread is right |
| `costTotals` | Pokémon per custom cost across all tiers |
| `sprites` | Check of `public/sprite_folder/sprites/<id>.png` against the pool: `total`, `available`, `missing`, `availableIds` and `missingList` (`id` and `name`). Reflects whatever `publish-sprites` last copied. Written for every season |
| `mismatches` | PokeAPI seasons only: `count` and every Showdown vs PokeAPI difference (`records`). This used to be a separate `mismatches.json` |
| `filesWritten` | What the run wrote |

### Season config (`lib/season-config.ts`)

| Field | Meaning |
| --- | --- |
| `season` | Output folder and `draftSeason`, e.g. `s4` |
| `formatName` | Stored on each Pokémon |
| `dexMod` | Showdown data mod (`"champions"`), or `null` for the base dex |
| `showdownCommit` | The pokemon-showdown GitHub commit the season's data comes from. `generate` checks it against the installed one |
| `moveSource` | `"showdown"` or `"pokeapi"` |
| `requireInGame` | Raw output keeps only species in the game (empty `isNonstandard`) |
| `includeTiers`, `banned` | Filters 1 and 2 |
| `redundantFormes` | Filter 3: `{ cosmetic, battleOnly, names }`. s3 turns `battleOnly` off and lists its 17 formes by name, because the league kept some battle-only formes such as Eiscue-Noice |
| `manualAdditionsFile` | Filter 4 |
| `externalSources` | Boards used for `tierCostExternalList`: `{ file, bannedValue? }`. `bannedValue` is the points a banned entry counts as |
| `externalAliases` | Showdown name → name to look up on the boards instead |
| `tierRanges` | Showdown tier → `[min, max]` points. **s4's ranges are placeholders to tune.** |
| `costAdjust` | Optional per-tier reshaping after the linear mapping: `{ "<tier>": { liftFrom } }` (see "Custom points") |
| `frozen` | Refuse to overwrite `outputs/<season>/` without `--force` |

To add a season, add an entry to `SEASONS`. To make an `npm run generate:<season>` shortcut, add it to `package.json`.

### s3 is frozen

`outputs/s3/pokemon-data.json` is the data the league actually used. Its 84 tiers were fixed by hand (commit 4f35c82, "fixing tiers"), and 18 redundant formes were removed. Those edits exist only in that file, so regenerating s3 would lose them. Its field names also predate the camelCase rename (`format_name` and so on). `load_pokemon.py` and `publish-sprites` handle both versions. `outputs/s3/pokemon-raw.json` is the original raw file it was built from.

### Output fields

Every record in `pokemon-data.json` is the app's `Pokemon` object, written by `Pokemon.toJSON()` in a fixed key order that matches the columns of the `Pokemon` table (`db/schema.sql`):

```
draftSeason, id, name, num, forme, isMega, tier, formatName,
tierCostCustom, tierCost, teraCost, cost, baseStatTotal, effectiveBaseStatTotal,
isTeraCaptain, spritePath,
types, abilities, abilityDefenses, baseStats, defensiveTypes, learnset, tierCostExternalList
```

- `id` is the dex number plus the forme, e.g. `6` or `6_Mega-X`. It is the `Pokemon` table key (`pokemon_id`), what draft picks store, and the sprite file name.
- `isMega` comes from Showdown's `species.isMega` (true for any forme containing "Mega", including `Mega-X/Y/Z`, `F-Mega`, `Curly-Mega`). The class falls back to checking the forme name if the flag is missing.
- `tierCost`, `teraCost`, `cost`, `baseStatTotal`, `effectiveBaseStatTotal`, `spritePath` and `defensiveTypes` are computed by the class. The app recomputes them itself and never reads the stored copies; they are in the file and the table so the data can be queried directly. If the tier-point table changes, regenerate and reload.
- `isTeraCaptain` is a per-team choice in the app, so it is always `false` here.

## How the scripts use the app's classes

Nothing is copied. `tsconfig.json` defines the path alias `@classes/*` → `src/app/classes/*`, and `tsconfig-paths/register` makes it work at runtime. `generate-pokemon.ts` imports `Pokemon` from `@classes/Pokemon`, so edits to the app's `Pokemon` class are picked up on the next run.

## External draft boards

`external_draft_boards/*.csv` are one-time exports, kept unchanged. The `normalized/` files were made from them once (2026-12-05), with every name matched to Showdown's spelling:
- **Prefixes and suffixes:** "Mega Charizard X" → `Charizard-Mega-X`, "Alolan Marowak" → `Marowak-Alola`, "Primal Kyogre" → `Kyogre-Primal`, "Indeedee-Female" → `Indeedee-F`
- **Aliases:** "Mega Floette-Eternal" → `Floette-Mega` and "Mega Magearna-Original" → `Magearna-Original-Mega`. BRBDL's plain "Mega Tatsugiri" → `Tatsugiri-Curly-Mega`.
- **Unmatched:** the website board's `Rockruff-Own Tempo` (disabled) has no Showdown species and is listed under `unresolved`.
- **Ignored:** the BRBDL sheet's unlabeled side column repeats the main grid, so it was not used.

Each entry has `pokemonId`, `showdownId`, `name` (Showdown), `sourceName` (as written on the board), `points` (`null` unless allowed) and `status` (`allowed`, `banned` or `disabled`).

## Sources

- **Custom tier points (s4):** [3rd BRBDL Season draft board](https://docs.google.com/spreadsheets/d/147B7KjC1D-GVoJsv__M2inpHDOxpknZaQvu1vqsDvz8/edit?gid=1462287050#gid=1462287050) (Google Sheets), exported once as CSV to `external_draft_boards/3rd_party_brbdl_draft_board_points_s4.csv`
- **Sprite sheet:** [Pokémon Showdown icon sheet](https://play.pokemonshowdown.com/sprites/pokemonicons-sheet.png), saved as `pokemonicons-sheet.png` and split into 40x30 icons by `sprite_splice.py` (all in `scripts/sprite_folder/`). 87 of the 361 s4 sprites are missing, 78 of them Megas or Primals (`publish-sprites` lists them). `pokemonicons-sheet-20261129.png` may contain them.
- **Species data:** [Pokémon Showdown](https://github.com/smogon/pokemon-showdown), through the `pokemon-showdown` package, installed from GitHub at a pinned commit (see "Showdown data version")
- **Learnsets:** Pokémon Showdown's per-dex learnset data, read through `getMovePool`
- **PokeAPI mode:** [PokeAPI](https://pokeapi.co/), used for learnsets and the mismatch report when a mode sets `moveSource: "pokeapi"`
- **Showdown data mods** (in `scripts/node_modules/pokemon-showdown/data/mods/`), loaded with `Dex.mod("<name>")`. A mod only overrides what it changes and inherits the rest from the base data:
  - `champions/`: Pokémon Champions (`formats-data.ts` has its tiers and `isNonstandard` flags, `learnsets.ts` its learnsets)
  - `championsregmb/`: Champions Regulation M-B, kept for VGC 2026 (at the pinned commit; earlier versions had `championsregma/`)
  - Formats using each mod are defined in `scripts/node_modules/pokemon-showdown/config/formats.ts`
  - Source: [smogon/pokemon-showdown `data/mods`](https://github.com/smogon/pokemon-showdown/tree/master/data/mods)

## Champions regulations

Reference pages (Serebii) for each Pokémon Champions ranked battle regulation, covering the allowed Pokémon, items and rulesets:

- [Regulation M-A](https://www.serebii.net/pokemonchampions/rankedbattle/regulationm-a.shtml)
- [Regulation M-B](https://www.serebii.net/pokemonchampions/rankedbattle/regulationm-b.shtml)
- [Regulation M-C](https://www.serebii.net/pokemonchampions/rankedbattle/regulationm-c.shtml)
- [Regulation M-D](https://www.serebii.net/pokemonchampions/rankedbattle/regulationm-d.shtml)
