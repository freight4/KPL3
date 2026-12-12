-- Migration 002: store every field of the app's Pokemon object in the Pokemon table (is_mega, sprite_path,
-- ability_defenses, the computed costs and stats...), with columns in the same order as the JSON.
--
-- The Pokemon table is reloaded from scripts/outputs/<season>/pokemon-data.json, so this DROPS it and recreates
-- it empty. Team (draft picks) is not touched.
--
-- Run each statement on its own (DBeaver: Ctrl+Enter), or the whole script with Alt+X.
-- Then regenerate if needed (npm run generate -- s4 in scripts/) and load: python scripts/db/load_pokemon.py s4

DROP TABLE IF EXISTS `Pokemon`;

CREATE TABLE `Pokemon` (
  `draft_season` varchar(10) NOT NULL,
  `pokemon_id` varchar(40) NOT NULL,
  `name` varchar(50) NOT NULL,
  `num` int NOT NULL,
  `forme` varchar(30) DEFAULT NULL,
  `is_mega` tinyint(1) NOT NULL DEFAULT 0,
  `tier` varchar(10) DEFAULT NULL,
  `format_name` varchar(30) NOT NULL,
  `tier_cost_custom` int DEFAULT NULL,
  `tier_cost` int NOT NULL,
  `tera_cost` decimal(3,1) NOT NULL,
  `cost` decimal(4,1) NOT NULL,
  `base_stat_total` int NOT NULL,
  `effective_base_stat_total` int NOT NULL,
  `is_tera_captain` tinyint(1) NOT NULL DEFAULT 0,
  `sprite_path` varchar(100) NOT NULL,
  `types` json NOT NULL,
  `abilities` json NOT NULL,
  `ability_defenses` json NOT NULL,
  `base_stats` json NOT NULL,
  `defensive_types` json NOT NULL,
  `learnset` json NOT NULL,
  `tier_cost_external_list` json NOT NULL,
  PRIMARY KEY (`draft_season`,`pokemon_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
