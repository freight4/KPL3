-- Migration 003: seasons on Team_Info, plus the tables for the schedule, standings, playoffs and
-- Discord interactions.
--
--   1. Team_Info gets a draft_season column. A coach now has one row per season, keyed by
--      (discord_id, draft_season). The 3 existing rows become 's4'. unique_id stays as a unique key.
--   2. Results is dropped: it has 0 rows and no code uses it. Matchup replaces it.
--   3. New tables: Season_Settings, Matchup, Discord_API_Log.
--
-- MATCH is a reserved word in MySQL, so the match table is called Matchup.
-- Run each statement on its own (DBeaver: Ctrl+Enter), or the whole script with Alt+X.


-- 1. Team_Info: one row per coach per season ----------------------------------------------------

ALTER TABLE `Team_Info`
  ADD COLUMN `draft_season` varchar(10) NOT NULL DEFAULT 's4' AFTER `discord_id`;

-- unique_id is AUTO_INCREMENT, so it must keep an index: give it a UNIQUE key in the same statement
-- that moves the primary key.
ALTER TABLE `Team_Info`
  ADD UNIQUE KEY `unique_id` (`unique_id`),
  DROP PRIMARY KEY,
  ADD PRIMARY KEY (`discord_id`, `draft_season`),
  DROP INDEX `discord_id`;

-- Every new row must name its season.
ALTER TABLE `Team_Info`
  ALTER COLUMN `draft_season` DROP DEFAULT;


-- 2. Results: unused, replaced by Matchup --------------------------------------------------------

DROP TABLE IF EXISTS `Results`;


-- 3. New tables ---------------------------------------------------------------------------------

CREATE TABLE `Season_Settings` (
  `draft_season` varchar(10) NOT NULL,
  `games_per_team` tinyint NOT NULL,
  `games_per_week` tinyint NOT NULL,
  `playoff_teams` tinyint DEFAULT NULL,
  `playoff_best_of` tinyint NOT NULL DEFAULT 3,
  `playoff_seeding_mode` enum('locked','select') NOT NULL DEFAULT 'locked',
  `playoff_seeds` json DEFAULT NULL,
  `tiebreakers` json NOT NULL,
  `locked` tinyint(1) NOT NULL DEFAULT 0,
  `updated_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`draft_season`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `Matchup` (
  `match_id` int NOT NULL AUTO_INCREMENT,
  `draft_season` varchar(10) NOT NULL,
  `stage` enum('regular','playoff') NOT NULL DEFAULT 'regular',
  `week` tinyint DEFAULT NULL,
  `home_id` varchar(20) DEFAULT NULL,
  `away_id` varchar(20) DEFAULT NULL,
  `home_seed` tinyint DEFAULT NULL,
  `away_seed` tinyint DEFAULT NULL,
  `playoff_round` tinyint DEFAULT NULL,
  `playoff_slot` tinyint DEFAULT NULL,
  `best_of` tinyint NOT NULL DEFAULT 1,
  `status` enum('scheduled','final','disputed') NOT NULL DEFAULT 'scheduled',
  `home_score` tinyint DEFAULT NULL,
  `away_score` tinyint DEFAULT NULL,
  `home_wins` tinyint DEFAULT NULL,
  `away_wins` tinyint DEFAULT NULL,
  `games` json DEFAULT NULL,
  `winner_id` varchar(20) DEFAULT NULL,
  `reported_by` varchar(20) DEFAULT NULL,
  `reported_at` timestamp NULL DEFAULT NULL,
  `finalized_by` varchar(20) DEFAULT NULL,
  `created_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`match_id`),
  UNIQUE KEY `playoff_position` (`draft_season`, `stage`, `playoff_round`, `playoff_slot`),
  KEY `season_week` (`draft_season`, `stage`, `week`),
  KEY `season_home` (`draft_season`, `home_id`),
  KEY `season_away` (`draft_season`, `away_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE `Discord_API_Log` (
  `log_id` int NOT NULL AUTO_INCREMENT,
  `draft_season` varchar(10) NOT NULL,
  `type` enum('reminder_dm','score_report','score_dispute','tiebreak_draw','playoff_pick') NOT NULL,
  `match_id` int DEFAULT NULL,
  `discord_id` varchar(20) DEFAULT NULL,
  `payload` json DEFAULT NULL,
  `status` enum('recorded','sent','failed','open','resolved') NOT NULL DEFAULT 'recorded',
  `created_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP,
  `resolved_by` varchar(20) DEFAULT NULL,
  `resolved_at` timestamp NULL DEFAULT NULL,
  PRIMARY KEY (`log_id`),
  KEY `season_type` (`draft_season`, `type`, `status`),
  KEY `match` (`match_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
