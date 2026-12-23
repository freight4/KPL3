-- Migration 007: draft start/end times, and times new in this release kept in US Eastern
--
-- 1. Season_Settings draft times, all DATETIME in league time:
--      draft_scheduled_start  planned start (was draft_date, added in 006)
--      draft_scheduled_end    planned end (new)
--      draft_started_at       official start: an admin pressed Start draft (new)
--      draft_ended_at         official end: the last pick (was draft_end_date, a DATE)
-- 2. Team_Transaction.created_at and Trade.created_at / resolved_at become DATETIME in league time
--    (America/New_York, daylight saving included). TIMESTAMP columns are always stored in UTC.
--
-- The app has written the times in step 2 in Eastern since migration 005, so they keep their values. Only the
-- picks that 005 backfilled got the column default (UTC); step 3 converts just those.
-- Older tables (Matchup, Match_Submission, ...) are unchanged and still UTC.
--
-- Run after 006, ONCE (step 1 renames columns; step 3 would shift the backfilled picks again). Run the whole
-- script with Alt+X.

-- Keep this session in UTC, so the TIMESTAMP -> DATETIME change copies the stored values unchanged
SET time_zone = '+00:00';


-- 1. Season_Settings draft times ------------------------------------------------------------------

ALTER TABLE `Season_Settings`
  RENAME COLUMN `draft_date` TO `draft_scheduled_start`,
  CHANGE COLUMN `draft_end_date` `draft_ended_at` datetime DEFAULT NULL COMMENT 'last pick, US Eastern';

ALTER TABLE `Season_Settings`
  ADD COLUMN `draft_scheduled_end` datetime DEFAULT NULL COMMENT 'planned draft end, US Eastern' AFTER `draft_scheduled_start`,
  ADD COLUMN `draft_started_at` datetime DEFAULT NULL COMMENT 'Start draft pressed, US Eastern' AFTER `draft_order`;

-- A draft already ended (draft_ended_at set) counts as started
UPDATE `Season_Settings` SET draft_started_at = draft_ended_at
WHERE draft_ended_at IS NOT NULL AND draft_started_at IS NULL;


-- 2. Team_Transaction and Trade times -------------------------------------------------------------

ALTER TABLE `Team_Transaction`
  MODIFY `created_at` datetime NOT NULL DEFAULT (CONVERT_TZ(UTC_TIMESTAMP(), '+00:00', 'America/New_York'))
    COMMENT 'US Eastern';

ALTER TABLE `Trade`
  MODIFY `created_at` datetime NOT NULL DEFAULT (CONVERT_TZ(UTC_TIMESTAMP(), '+00:00', 'America/New_York'))
    COMMENT 'US Eastern',
  MODIFY `resolved_at` datetime DEFAULT NULL COMMENT 'US Eastern';


-- 3. The picks 005 backfilled (one INSERT, so they share the earliest created_at) -----------------

-- Check first: these rows are converted
SELECT row_id, draft_season, primary_pokemon_id, created_at
FROM `Team_Transaction`
WHERE transaction_type = 'pick'
  AND created_at = (SELECT m.first_at FROM (SELECT MIN(created_at) AS first_at FROM `Team_Transaction`) m);

UPDATE `Team_Transaction`
SET created_at = CONVERT_TZ(created_at, '+00:00', 'America/New_York')
WHERE transaction_type = 'pick'
  AND created_at = (SELECT m.first_at FROM (SELECT MIN(created_at) AS first_at FROM `Team_Transaction`) m);
