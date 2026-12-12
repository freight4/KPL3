-- Current schema of every table in the `dbmaster` database (MySQL 8.4).
--
-- Keep this file matching the live database: when a table changes, update it here and add a numbered
-- script to migrations/ that makes the change.
-- Written 2026-12-06 to match (after migrations/002_pokemon_all_fields.sql)


-- Pokemon available in each draft season. Loaded from scripts/outputs/<season>/pokemon-data.json
-- by load_pokemon.py. One row per (season, Pokemon). Columns are in the same order as the JSON keys that
-- the app's Pokemon class writes (toJSON in src/app/classes/Pokemon.ts). The app itself recomputes the
-- cost / stat / sprite columns from the other fields; they are stored so the table can be queried directly.
CREATE TABLE `Pokemon` (
  `draft_season` varchar(10) NOT NULL,              -- e.g. 's4'
  `pokemon_id` varchar(40) NOT NULL,                -- dex number + forme, e.g. '6', '6_Mega-X' (also the sprite file name)
  `name` varchar(50) NOT NULL,                      -- Showdown name, e.g. 'Charizard-Mega-X'
  `num` int NOT NULL,                               -- National Dex number
  `forme` varchar(30) DEFAULT NULL,
  `is_mega` tinyint(1) NOT NULL DEFAULT 0,          -- from Showdown's species.isMega (any forme containing "Mega")
  `tier` varchar(10) DEFAULT NULL,                  -- Showdown tier
  `format_name` varchar(30) NOT NULL,               -- e.g. 'champions'
  `tier_cost_custom` int DEFAULT NULL,              -- league point value (scripts/lib/scoring.ts)
  `tier_cost` int NOT NULL,                         -- points for the Showdown tier
  `tera_cost` decimal(3,1) NOT NULL,                -- extra points if Tera captain (0 as stored)
  `cost` decimal(4,1) NOT NULL,                     -- tier_cost + tera_cost
  `base_stat_total` int NOT NULL,
  `effective_base_stat_total` int NOT NULL,         -- BST minus the lower of atk / spa
  `is_tera_captain` tinyint(1) NOT NULL DEFAULT 0,  -- per-team choice in the app, always 0 here
  `sprite_path` varchar(100) NOT NULL,              -- e.g. '/sprite_folder/sprites/6_Mega-X.png'
  `types` json NOT NULL,                            -- ["fire", "flying"]
  `abilities` json NOT NULL,                        -- {"0": "Blaze", "H": "Solar Power"}
  `ability_defenses` json NOT NULL,                 -- {} until abilities are given type matchups
  `base_stats` json NOT NULL,                       -- {"hp": 78, "atk": 84, ...}
  `defensive_types` json NOT NULL,                  -- damage multiplier taken from each attacking type
  `learnset` json NOT NULL,                         -- ["flamethrower", ...]
  `tier_cost_external_list` json NOT NULL,          -- [{"source", "value", "status"}, ...]
  PRIMARY KEY (`draft_season`,`pokemon_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;


-- Draft picks: which team (by Discord id) drafted which Pokemon in which season.
-- No foreign key to Pokemon, so a season can be reloaded without touching picks.
CREATE TABLE `Team` (
  `discord_id` varchar(100) NOT NULL,
  `draft_season` varchar(10) NOT NULL,
  `pokemon_id` varchar(40) NOT NULL,
  PRIMARY KEY (`discord_id`,`draft_season`,`pokemon_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;


-- League members and their teams (Discord login). Unchanged by migration 001.
CREATE TABLE `Team_Info` (
  `unique_id` int NOT NULL AUTO_INCREMENT,
  `discord_id` varchar(20) NOT NULL,
  `discord_name` varchar(100) NOT NULL,
  `team_name` varchar(100) DEFAULT NULL,
  `guest_name` varchar(100) DEFAULT NULL,
  `role` enum('Admin','Player','Guest') NOT NULL DEFAULT 'Guest',
  `created_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`unique_id`),
  UNIQUE KEY `discord_id` (`discord_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
