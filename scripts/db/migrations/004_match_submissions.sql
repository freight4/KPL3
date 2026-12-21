-- Migration 004: match submissions table, tiebreak draw on Team_Info, Discord_API_Log for Discord only
--
--   1. New table Match_Submission: every score report, dispute, admin score change and playoff pick.
--      Final results still live in Matchup.
--   2. Team_Info.tiebreak_rank: the season's random-draw result for each team (NULL = no draw).
--      Lower wins. Admins can also type values in by hand.
--   3. Existing score_report / score_dispute rows move from Discord_API_Log to Match_Submission.
--      Existing tiebreak_draw rows are not converted: re-run the draw, or set tiebreak_rank by hand.
--   4. Discord_API_Log keeps only Discord traffic (reminder DMs for now).
--   5. Season_Settings.playoff_best_of_rounds: best-of for each playoff round, e.g. [1, 3, 3].
--
-- Run after 003. Run each statement on its own (DBeaver: Ctrl+Enter), or the whole script with Alt+X.


-- 1. Match_Submission ----------------------------------------------------------------------------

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
  KEY `season_match` (`draft_season`, `match_id`),
  KEY `match_action` (`match_id`, `action`, `status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;


-- 2. Team_Info.tiebreak_rank ---------------------------------------------------------------------

ALTER TABLE `Team_Info`
  ADD COLUMN `tiebreak_rank` int DEFAULT NULL
  COMMENT 'Random-draw result for this season; lower wins; NULL = no draw'
  AFTER `role`;


-- 3. Move existing reports and disputes ---------------------------------------------------------
-- JSON null reads back as the string 'null' with ->>, hence the NULLIFs.

INSERT INTO `Match_Submission`
  (draft_season, match_id, action, discord_id, home_score, away_score, winner_id, games, created_at)
SELECT draft_season, match_id, 'report', discord_id,
       NULLIF(payload->>'$.home_score', 'null'),
       NULLIF(payload->>'$.away_score', 'null'),
       NULLIF(payload->>'$.winner_id', 'null'),
       CASE WHEN JSON_TYPE(JSON_EXTRACT(payload, '$.games')) = 'ARRAY' THEN JSON_EXTRACT(payload, '$.games') END,
       created_at
FROM `Discord_API_Log`
WHERE type = 'score_report' AND match_id IS NOT NULL AND discord_id IS NOT NULL
ORDER BY log_id;

INSERT INTO `Match_Submission`
  (draft_season, match_id, action, discord_id, home_score, away_score, winner_id, games, note,
   status, resolved_by, resolved_at, created_at)
SELECT draft_season, match_id, 'dispute', discord_id,
       NULLIF(payload->>'$.proposed_home_score', 'null'),
       NULLIF(payload->>'$.proposed_away_score', 'null'),
       NULLIF(payload->>'$.proposed_winner_id', 'null'),
       CASE WHEN JSON_TYPE(JSON_EXTRACT(payload, '$.proposed_games')) = 'ARRAY'
            THEN JSON_EXTRACT(payload, '$.proposed_games') END,
       NULLIF(payload->>'$.note', 'null'),
       IF(status = 'resolved', 'resolved', 'open'), resolved_by, resolved_at, created_at
FROM `Discord_API_Log`
WHERE type = 'score_dispute' AND match_id IS NOT NULL AND discord_id IS NOT NULL
ORDER BY log_id;


-- 4. Discord_API_Log: Discord traffic only -------------------------------------------------------

DELETE FROM `Discord_API_Log` WHERE type <> 'reminder_dm';

ALTER TABLE `Discord_API_Log`
  MODIFY `type` enum('reminder_dm') NOT NULL,
  MODIFY `status` enum('sent','failed') NOT NULL,
  DROP COLUMN `resolved_by`,
  DROP COLUMN `resolved_at`;


-- 5. Season_Settings.playoff_best_of_rounds ----------------------------------------------------

ALTER TABLE `Season_Settings`
  ADD COLUMN `playoff_best_of_rounds` json DEFAULT NULL
  COMMENT 'Best-of for each playoff round, first round first, e.g. [1, 3, 3]'
  AFTER `playoff_best_of`;
