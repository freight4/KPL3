-- Current schema of every table in the `dbmaster` database (MySQL 8.4).
--
-- Keep this file matching the live database: when a table changes, update it here and add a numbered
-- script to migrations/ that makes the change.
-- Written 2026-12-20 to match (after migrations/004_match_submissions.sql)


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


-- League members and their teams (Discord login), one row per coach per season (migration 003).
-- The app works with the season in ACTIVE_SEASON (config.py). A coach's first login in a new season
-- creates that season's row, copying their role and leaving team_name empty.
CREATE TABLE `Team_Info` (
  `unique_id` int NOT NULL AUTO_INCREMENT,
  `discord_id` varchar(20) NOT NULL,
  `draft_season` varchar(10) NOT NULL,              -- e.g. 's4'
  `discord_name` varchar(100) NOT NULL,
  `team_name` varchar(100) DEFAULT NULL,            -- this season's team name
  `guest_name` varchar(100) DEFAULT NULL,
  `role` enum('Admin','Player','Guest') NOT NULL DEFAULT 'Guest',
  `tiebreak_rank` int DEFAULT NULL COMMENT 'Random-draw result for this season; lower wins; NULL = no draw',
  `created_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`discord_id`,`draft_season`),
  UNIQUE KEY `unique_id` (`unique_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;


-- League point value for each Showdown tier. Not read by the app (scoring lives in scripts/lib/scoring.ts).
CREATE TABLE `point_system` (
  `tier` char(5) NOT NULL,
  `point` int NOT NULL,
  PRIMARY KEY (`tier`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;


-- Per-season league rules: schedule shape, playoff format and the tiebreaker order. Set before the draft.
CREATE TABLE `Season_Settings` (
  `draft_season` varchar(10) NOT NULL,
  `games_per_team` tinyint NOT NULL,
  `games_per_week` tinyint NOT NULL,
  `playoff_teams` tinyint DEFAULT NULL,
  `playoff_best_of` tinyint NOT NULL DEFAULT 3,
  `playoff_best_of_rounds` json DEFAULT NULL,           -- best-of per round, first round first, e.g. [1,3,3]
  `playoff_seeding_mode` enum('locked','select') NOT NULL DEFAULT 'locked',  -- select: top seeds pick round-1 opponents
  `playoff_seeds` json DEFAULT NULL,                -- discord_ids in seed order, set when the bracket is generated
  `tiebreakers` json NOT NULL,                      -- ordered list, e.g. ["win_pct","point_diff",...]
  `locked` tinyint(1) NOT NULL DEFAULT 0,           -- 1 once the season starts: settings can no longer change
  `updated_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`draft_season`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;


-- Every regular-season game and playoff series. Rows are created when the schedule or bracket is generated;
-- scores are filled in when a coach or admin reports them. Teams are Team_Info rows: (discord_id, draft_season).
-- (MATCH is a reserved word in MySQL, hence the name.)
CREATE TABLE `Matchup` (
  `match_id` int NOT NULL AUTO_INCREMENT,
  `draft_season` varchar(10) NOT NULL,
  `stage` enum('regular','playoff') NOT NULL DEFAULT 'regular',
  `week` tinyint DEFAULT NULL,                      -- regular season only
  `home_id` varchar(20) DEFAULT NULL,               -- discord_id; NULL = playoff slot not decided yet
  `away_id` varchar(20) DEFAULT NULL,
  `home_seed` tinyint DEFAULT NULL,                 -- playoffs only
  `away_seed` tinyint DEFAULT NULL,
  `playoff_round` tinyint DEFAULT NULL,             -- 1 = first round
  `playoff_slot` tinyint DEFAULT NULL,              -- position within the round, from 1
  `best_of` tinyint NOT NULL DEFAULT 1,
  `status` enum('scheduled','final','disputed') NOT NULL DEFAULT 'scheduled',  -- a reported score is final at once
  `home_score` tinyint DEFAULT NULL,                -- single game: Pokemon left; series: total over games
  `away_score` tinyint DEFAULT NULL,
  `home_wins` tinyint DEFAULT NULL,                 -- series: games won
  `away_wins` tinyint DEFAULT NULL,
  `games` json DEFAULT NULL,                        -- series: [{"home_score", "away_score", "winner_id"}, ...]
  `winner_id` varchar(20) DEFAULT NULL,
  `reported_by` varchar(20) DEFAULT NULL,
  `reported_at` timestamp NULL DEFAULT NULL,
  `finalized_by` varchar(20) DEFAULT NULL,          -- admin who last changed the score, if any
  `created_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`match_id`),
  UNIQUE KEY `playoff_position` (`draft_season`,`stage`,`playoff_round`,`playoff_slot`),
  KEY `season_week` (`draft_season`,`stage`,`week`),
  KEY `season_home` (`draft_season`,`home_id`),
  KEY `season_away` (`draft_season`,`away_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;


-- Every score report, dispute, admin score change and playoff pick, from the Schedule and Standings pages.
-- Final results live in Matchup; this is the history. Disputes have status open/resolved.
CREATE TABLE `Match_Submission` (
  `submission_id` int NOT NULL AUTO_INCREMENT,
  `draft_season` varchar(10) NOT NULL,
  `match_id` int NOT NULL,
  `action` enum('report','dispute','admin_set','admin_clear','playoff_pick') NOT NULL,
  `discord_id` varchar(20) NOT NULL COMMENT 'Who submitted it',
  `home_score` int DEFAULT NULL COMMENT 'Score entered (report, admin_set) or proposed (dispute)',
  `away_score` int DEFAULT NULL,
  `winner_id` varchar(20) DEFAULT NULL,
  `games` json DEFAULT NULL COMMENT 'Per-game results for a playoff series',
  `note` varchar(1000) DEFAULT NULL,
  `status` enum('open','resolved') DEFAULT NULL COMMENT 'Disputes only',
  `resolved_by` varchar(20) DEFAULT NULL,
  `resolved_at` timestamp NULL DEFAULT NULL,
  `created_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`submission_id`),
  KEY `season_match` (`draft_season`,`match_id`),
  KEY `match_action` (`match_id`,`action`,`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;


-- Discord traffic sent by the site: reminder DMs for now. To be reworked with the Discord messenger bot.
CREATE TABLE `Discord_API_Log` (
  `log_id` int NOT NULL AUTO_INCREMENT,
  `draft_season` varchar(10) NOT NULL,
  `type` enum('reminder_dm') NOT NULL,
  `match_id` int DEFAULT NULL,
  `discord_id` varchar(20) DEFAULT NULL,            -- who it was sent to
  `payload` json DEFAULT NULL,                      -- e.g. the match ids in a reminder, or the send error
  `status` enum('sent','failed') NOT NULL,
  `created_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`log_id`),
  KEY `season_type` (`draft_season`,`type`,`status`),
  KEY `match` (`match_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
