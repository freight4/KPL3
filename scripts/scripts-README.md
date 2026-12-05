# Pokemon Data Generation Scripts

This folder is a standalone Node project. It has its own `package.json`, `tsconfig.json` and `node_modules`, kept separate from the Angular app so the app's build and config are not affected.

## How to use

Run these from the `scripts/` folder.

1. **Install dependencies** (first time only)
   ```bash
   cd scripts
   npm install
   ```

2. **Generate the data** (pick one mode)

   A mode is required. `npm run generate` with no mode prints the usage and exits without writing anything.

   | Command | Mode | Dex | Learnsets from | Extra output |
   | --- | --- | --- | --- | --- |
   | `npm run generate:gen9ou` (or `npm run generate -- gen9ou`) | `gen9ou` (s3) | Showdown base `Dex` | PokeAPI (one request per Pokemon) | `mismatches.json` |
   | `npm run generate:champions` (or `npm run generate -- champions`) | `champions` (s4) | Showdown `Dex.mod("champions")` | Showdown movepools | none |

   Both commands run `generate-pokemon.ts` with the mode as an argument. **Both write to `src/app/outputs/current/`, so running one overwrites the other's output.** Copy or commit the results first if you need both.

   ### gen9ou mode (`npm run generate:gen9ou`)
   The original behavior, kept as-is:
   - Reads species from the base Showdown dex, filtered to the tiers and banned list at the top of `generate-pokemon.ts`
   - Fetches every Pokemon's moves from PokeAPI, so it needs network access and takes longer. Failed fetches are flagged `learnsetFailed`
   - Also writes `mismatches.json`, listing Showdown vs PokeAPI differences: `fetch` (PokeAPI had no match), `types`, `baseStats.*`, `abilities`, and `missing_in_showdown` (PokeAPI Pokemon with no Showdown species)

   ### Champions mode (`npm run generate:champions`)
   - Reads species from Showdown's `champions` mod. The same tier and banned filters apply, and species flagged `isNonstandard` (not in the game) are dropped
   - Learnsets come from Showdown's own movepools (`dex.species.getMovePool`), as PokeAPI-style slugs like `throat-chop`. No PokeAPI calls are made, so it is fast and works offline, and no `mismatches.json` is written (a `mismatches.json` left in `outputs/current/` by an earlier gen9ou run is deleted)
   - Champions tiers are coarser than the gen9ou ones (mostly `OU` and `UU`). Use the empty `tier_custom` field for your own tiering

   ### What both modes produce
   - `pokemon-data.json`: the full Pokemon list. Each record carries `format_name`, `draft_season` and an empty `tier_custom`
   - `pokemon-raw.json`: the filtered raw Showdown species data, for debugging

   | Mode | `format_name` | `draft_season` | `moveSource` |
   | --- | --- | --- | --- |
   | `gen9ou` | `gen9ou` | `s3` | `pokeapi` |
   | `champions` | `champions` | `s4` | `showdown` |

3. **Rerun whenever you want fresh data.** The JSON can be committed or regenerated.

### Adding a new mode
Add an entry to `MODES` in `generate-pokemon.ts` (dex, `formatName`, `draftSeason`, `moveSource: "showdown" | "pokeapi"`, `requireInGame`), then add a script to `package.json`, for example `"generate:mymode": "ts-node -r tsconfig-paths/register -P tsconfig.json generate-pokemon.ts mymode"`. Use `moveSource: "pokeapi"` to get the PokeAPI learnsets and mismatch report.

## Files

- `package.json`: script dependencies and the `generate` (needs a mode), `generate:gen9ou` and `generate:champions` commands
- `tsconfig.json`: TypeScript config for the scripts only
- `generate-pokemon.ts`: main data generation script
- `api.ts`, `filtering.ts`: older experiments. They still import from `./classes/`, which no longer exists, so they won't run as-is

## How the scripts use the app's classes

Nothing is copied. `tsconfig.json` defines the path alias `@classes/*` -> `src/app/classes/*`, and `tsconfig-paths/register` makes it work at runtime. `generate-pokemon.ts` imports `Pokemon` from `@classes/Pokemon`, so edits to the app's `Pokemon` class are picked up on the next run.

## Notes

- Network access is only required for modes with `moveSource: "pokeapi"`
- To change which Pokemon are included, edit `tiers` and `banned` in `generate-pokemon.ts`
- To change the output location, edit `outputDir` in `generate-pokemon.ts` (shared by all modes)

## Sources

- **Custom tier points (s4):** [3rd BRBDL Season draft board](https://docs.google.com/spreadsheets/d/147B7KjC1D-GVoJsv__M2inpHDOxpknZaQvu1vqsDvz8/edit?gid=1462287050#gid=1462287050) (Google Sheets), exported once as CSV to `external_draft_boards/3rd_party_draft_board_points_s4.csv`
- **Sprite sheet:** [Pokémon Showdown icon sheet](https://play.pokemonshowdown.com/sprites/pokemonicons-sheet.png), saved as `pokemonicons-sheet.png` and split into 40x30 icons by `sprite_splice.py` (both in `public/sprite_folder/`)
- **Species data:** [Pokémon Showdown](https://github.com/smogon/pokemon-showdown), through the `pokemon-showdown` npm package
- **Learnsets:** Pokémon Showdown's per-dex learnset data, read through `getMovePool`
- **PokeAPI mode:** [PokeAPI](https://pokeapi.co/), used for learnsets and the mismatch report when a mode sets `moveSource: "pokeapi"`
- **Showdown data mods** (in `scripts/node_modules/pokemon-showdown/data/mods/`), loaded with `Dex.mod("<name>")`. A mod only overrides what it changes and inherits the rest from the base data:
  - `champions/`: Pokémon Champions (`formats-data.ts` has its tiers and `isNonstandard` flags, `learnsets.ts` its learnsets)
  - `championsregma/`: Champions Regulation M-A
  - Formats using each mod are defined in `scripts/node_modules/pokemon-showdown/config/formats.ts`
  - Source: [smogon/pokemon-showdown `data/mods`](https://github.com/smogon/pokemon-showdown/tree/master/data/mods)

## Champions regulations

Reference pages (Serebii) for each Pokémon Champions ranked battle regulation, covering the allowed Pokémon, items and rulesets:

- [Regulation M-A](https://www.serebii.net/pokemonchampions/rankedbattle/regulationm-a.shtml)
- [Regulation M-B](https://www.serebii.net/pokemonchampions/rankedbattle/regulationm-b.shtml)
- [Regulation M-C](https://www.serebii.net/pokemonchampions/rankedbattle/regulationm-c.shtml)
- [Regulation M-D](https://www.serebii.net/pokemonchampions/rankedbattle/regulationm-d.shtml)
