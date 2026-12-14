-- Migration 001: rebuild Pokemon per season, and key draft picks by pokemon_id instead of dex_number.
--
-- Before: Pokemon(dex_number PK, pokemon_Name, ...) and Team(discord_id NULL, dex_number).
-- After:  see ../schema.sql.
--
-- The existing rows in both tables were test data, so this DROPS them and recreates both tables empty.
-- Do not run it against a database with real draft picks.
--
-- Run once:       mysql -h <host> -u <user> -p dbmaster < 001_pokemon_rebuild_and_team_ids.sql
-- Then load data: python scripts/db/load_pokemon.py s4
--
-- MySQL commits DDL statements immediately, so this is not one transaction. It is safe to re-run.
USE dbmaster;

DROP TABLE IF EXISTS `Pokemon`;
DROP TABLE IF EXISTS `Team`;

CREATE TABLE `Pokemon` (
  `draft_season` varchar(10) NOT NULL,
  `pokemon_id` varchar(40) NOT NULL,
  `name` varchar(50) NOT NULL,
  `num` int NOT NULL,
  `forme` varchar(30) DEFAULT NULL,
  `tier` varchar(10) DEFAULT NULL,
  `format_name` varchar(30) NOT NULL,
  `tier_cost_custom` int DEFAULT NULL,
  `types` json NOT NULL,
  `abilities` json NOT NULL,
  `base_stats` json NOT NULL,
  `learnset` json NOT NULL,
  `tier_cost_external_list` json NOT NULL,
  PRIMARY KEY (`draft_season`,`pokemon_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `Team` (
  `discord_id` varchar(100) NOT NULL,
  `draft_season` varchar(10) NOT NULL,
  `pokemon_id` varchar(40) NOT NULL,
  PRIMARY KEY (`discord_id`,`draft_season`,`pokemon_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
