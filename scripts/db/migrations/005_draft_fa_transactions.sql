-- Migration 005: draft turns, free agency and the roster transaction log
--
--   1. Season_Settings: roster rules (size, point cap, cost column, tier limits, captains), the draft order,
--      and free agency settings (draft end date, grace days, edit limit, roster lock date).
--   2. Team: one Pokemon can be on only one roster per season.
--   3. New table Trade: trade proposals. Accepted trades are written to Team_Transaction.
--   4. New table Team_Transaction: every roster change (pick, swap, trade). Team keeps the current rosters.
--   5. Backfill: one 'pick' row for each existing Team row.
--   6. Captain rule for the active season (s4): at least one mega. Set the tier limits, point cap and edit
--      limit on the Free Agents tab.
--
-- Run after 004. Run the whole script with Alt+X (DBeaver runs each statement on its own), or one statement at a
-- time: click inside it, highlight nothing, Ctrl+Enter. Highlighting several statements sends them as one query
-- and MySQL rejects it.
--
-- Steps 3 to 6 are safe to run again. Steps 1 and 2 are not (MySQL has no "ADD COLUMN/KEY IF NOT EXISTS"):
-- if step 1 or 2 already ran, start after it. To check: SHOW COLUMNS FROM Season_Settings LIKE 'max_roster_size';
-- and SHOW INDEX FROM Team WHERE Key_name = 'season_pokemon'; (a row back = that step is done).


-- 1. Season_Settings ----------------------------------------------------------------------------

ALTER TABLE `Season_Settings`
  ADD COLUMN `max_roster_size` tinyint NOT NULL DEFAULT 8
    COMMENT 'Pokemon per roster; also the number of draft rounds' AFTER `locked`,
  ADD COLUMN `roster_points` smallint DEFAULT NULL
    COMMENT 'Point cap per roster; NULL = no cap' AFTER `max_roster_size`,
  ADD COLUMN `cost_field` enum('tier_cost','tier_cost_custom','cost') NOT NULL DEFAULT 'tier_cost_custom'
    COMMENT 'Which Pokemon column counts toward roster_points' AFTER `roster_points`,
  ADD COLUMN `tier_limits` json DEFAULT NULL
    COMMENT 'Max Pokemon per group of tiers, e.g. [{"tiers": ["OU", "UUBL"], "max": 2}]' AFTER `cost_field`,
  ADD COLUMN `captain_type` varchar(16) DEFAULT NULL
    COMMENT 'What counts as a captain: mega (tera in a future season); NULL = no captain rule' AFTER `tier_limits`,
  ADD COLUMN `min_captains` tinyint NOT NULL DEFAULT 0
    COMMENT 'Captains every roster must have' AFTER `captain_type`,
  ADD COLUMN `draft_order` json DEFAULT NULL
    COMMENT 'Team_Info.unique_id values in round-1 order; the snake rounds are derived from it' AFTER `min_captains`,
  ADD COLUMN `draft_end_date` date DEFAULT NULL
    COMMENT 'Set by the last draft pick; free agency starts after it' AFTER `draft_order`,
  ADD COLUMN `fa_grace_days` tinyint NOT NULL DEFAULT 2
    COMMENT 'Swaps are free until end of day (US Eastern) draft_end_date + fa_grace_days' AFTER `draft_end_date`,
  ADD COLUMN `max_roster_edits` tinyint DEFAULT NULL
    COMMENT 'Roster edits per team after the grace period (each swapped or traded pair is one); NULL = no limit' AFTER `fa_grace_days`,
  ADD COLUMN `roster_lock_date` date DEFAULT NULL
    COMMENT 'No swaps or trades after this day; NULL = no deadline' AFTER `max_roster_edits`;


-- 2. Team: one roster per Pokemon -----------------------------------------------------------------
-- Check first: this must return no rows. Remove the duplicates by hand before adding the key (the ALTER fails
-- with "Duplicate entry" while any remain, and changes nothing).

-- 2a
SELECT draft_season, pokemon_id, COUNT(*) AS teams
FROM `Team`
GROUP BY draft_season, pokemon_id
HAVING COUNT(*) > 1;

--2b
ALTER TABLE `Team`
  ADD UNIQUE KEY `season_pokemon` (`draft_season`, `pokemon_id`);


-- 3. Trade -----------------------------------------------------------------------------------------

CREATE TABLE IF NOT EXISTS `Trade` (
  `trade_id` int NOT NULL AUTO_INCREMENT,
  `draft_season` varchar(10) NOT NULL,
  `proposer_team_id` int NOT NULL COMMENT 'Team_Info.unique_id',
  `recipient_team_id` int NOT NULL COMMENT 'Team_Info.unique_id',
  `proposer_gives` json NOT NULL COMMENT 'pokemon_ids the proposer sends',
  `recipient_gives` json NOT NULL COMMENT 'pokemon_ids the recipient sends (same count)',
  `status` enum('pending','accepted','rejected','cancelled','invalidated') NOT NULL DEFAULT 'pending',
  `created_by` varchar(20) NOT NULL COMMENT 'discord_id of who proposed it (the coach or an admin)',
  `created_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP,
  `resolved_by` varchar(20) DEFAULT NULL COMMENT 'discord_id of who accepted, rejected or cancelled it',
  `resolved_at` timestamp NULL DEFAULT NULL,
  PRIMARY KEY (`trade_id`),
  KEY `season_status` (`draft_season`, `status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;


-- 4. Team_Transaction ----------------------------------------------------------------------------
-- One row per roster movement. The primary team gains primary_pokemon_id and gives up secondary_pokemon_id.
--   pick:  one row, nothing given up.
--   swap:  one row per dropped/added pair.
--   trade: one row per pair of Pokemon; the secondary team gains secondary_pokemon_id and gives up primary_pokemon_id.

CREATE TABLE IF NOT EXISTS `Team_Transaction` (
  `row_id` int NOT NULL AUTO_INCREMENT,
  `transaction_id` int DEFAULT NULL COMMENT 'row_id of the first row of the transaction; shared by its rows',
  `trade_id` int DEFAULT NULL,
  `draft_season` varchar(10) NOT NULL,
  `transaction_type` varchar(32) NOT NULL COMMENT 'pick, swap or trade (see TRANSACTION_TYPES in transactions.py)',
  `primary_team_id` int NOT NULL COMMENT 'Team_Info.unique_id',
  `primary_pokemon_id` varchar(40) NOT NULL COMMENT 'Gained by the primary team',
  `secondary_team_id` int DEFAULT NULL COMMENT 'Trades only',
  `secondary_pokemon_id` varchar(40) DEFAULT NULL COMMENT 'Given up by the primary team',
  `counts_against_limit` tinyint(1) NOT NULL DEFAULT 0,
  `created_by_discord_id` varchar(20) NOT NULL,
  `created_at` timestamp NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`row_id`),
  KEY `season_type` (`draft_season`, `transaction_type`),
  KEY `season_primary` (`draft_season`, `primary_team_id`),
  KEY `season_secondary` (`draft_season`, `secondary_team_id`),
  KEY `transaction` (`transaction_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;


-- 5. Backfill existing rosters as picks ----------------------------------------------------------
-- Skips Team rows that already have a transaction, so it can be run again (e.g. after deploying, for picks
-- made through the old app in the meantime). Team rows with no Team_Info row are skipped; this lists them
-- (should be none):

-- 5a
SELECT t.* FROM `Team` t
LEFT JOIN `Team_Info` ti ON ti.discord_id = t.discord_id AND ti.draft_season = t.draft_season
WHERE ti.unique_id IS NULL;

-- 5b
INSERT INTO `Team_Transaction`
  (draft_season, transaction_type, primary_team_id, primary_pokemon_id, counts_against_limit, created_by_discord_id)
SELECT t.draft_season, 'pick', ti.unique_id, t.pokemon_id, 0, t.discord_id
FROM `Team` t
JOIN `Team_Info` ti ON ti.discord_id = t.discord_id AND ti.draft_season = t.draft_season
WHERE NOT EXISTS (
  SELECT 1 FROM `Team_Transaction` tt
  WHERE tt.draft_season = t.draft_season
    AND tt.primary_team_id = ti.unique_id
    AND tt.primary_pokemon_id = t.pokemon_id
)
ORDER BY t.draft_season, ti.unique_id, t.pokemon_id;

-- 5c
UPDATE `Team_Transaction` SET transaction_id = row_id WHERE transaction_id IS NULL;


-- 6. This season's captain rule (only if the season already has a Season_Settings row; otherwise set it on
--    the Free Agents tab). Tier limits, roster_points and max_roster_edits are set there too.

UPDATE `Season_Settings`
SET captain_type = 'mega',
    min_captains = 1
WHERE draft_season = 's4';



-- 7. testing selections
 --7a
SELECT (SELECT COUNT(*) FROM Team) AS team_rows,
       (SELECT COUNT(*) FROM Team_Transaction) AS transactions;

-- 7b
SELECT draft_season, captain_type, min_captains, max_roster_size FROM Season_Settings WHERE draft_season = 's4';
