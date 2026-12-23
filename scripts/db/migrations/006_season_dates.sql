-- Migration 006: season dates
--
--   Season_Settings.draft_date:          when the draft starts (US Eastern), shown on the Draft page.
--   Season_Settings.season_start_date:   first day of regular-season week 1. Week N runs 7 days from
--                                        start + 7 * (N - 1); nothing is stored per week.
--   Season_Settings.playoff_round_dates: date range for each playoff round, first round first, e.g.
--                                        [{"start": "2027-03-01", "end": "2027-03-07"}, null, null].
--                                        A null round shows TBD, except rounds 1 and 2 (not the final), which
--                                        default to the week after the regular season.
--
-- Run after 005. Run the whole script with Alt+X, or click inside the statement (highlight nothing) and Ctrl+Enter.

ALTER TABLE `Season_Settings`
  ADD COLUMN `draft_date` datetime DEFAULT NULL
    COMMENT 'When the draft starts, US Eastern' AFTER `min_captains`,
  ADD COLUMN `season_start_date` date DEFAULT NULL
    COMMENT 'First day of regular-season week 1; weeks are 7 days' AFTER `games_per_week`,
  ADD COLUMN `playoff_round_dates` json DEFAULT NULL
    COMMENT 'Per playoff round, first round first: {"start", "end"} or null (TBD; rounds 1-2 default to the week after the regular season)' AFTER `playoff_best_of_rounds`;
