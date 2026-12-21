-- Testing helpers: random-draw results (Team_Info.tiebreak_rank) for a season.
--
-- These WRITE to the database. For local testing only; change 's4' to the season you are testing.
-- Lower tiebreak_rank wins a tie that no other tiebreaker settles. Every tied team needs a different number,
-- or the tie shows as "draw pending" again. Run each statement on its own (DBeaver: Ctrl+Enter).
--
-- Note: hand edits don't move a projected playoff bracket by themselves (only a game result or the draw
-- button does). Refresh the page to see projected/scheduled status; use "Reseed" to rebuild the bracket.


-- 1. Random distinct numbers for every coach in the season (like running the draw for everyone at once)
UPDATE Team_Info ti
JOIN (
  SELECT discord_id, ROW_NUMBER() OVER (ORDER BY RAND()) AS rn
  FROM Team_Info
  WHERE draft_season = 's4' AND role <> 'Guest'
) r ON r.discord_id = ti.discord_id
SET ti.tiebreak_rank = r.rn
WHERE ti.draft_season = 's4';


-- 2. Check the numbers
SELECT team_name, discord_name, tiebreak_rank
FROM Team_Info
WHERE draft_season = 's4'
ORDER BY tiebreak_rank IS NULL, tiebreak_rank;


-- 3. Set one team by hand
UPDATE Team_Info SET tiebreak_rank = 3
WHERE draft_season = 's4' AND team_name = 'Your Team Name';


-- 4. Give two teams the same number (their tie goes back to "draw pending")
UPDATE Team_Info SET tiebreak_rank = 1
WHERE draft_season = 's4' AND team_name IN ('Team A', 'Team B');


-- 5. Reset to "no draw" (same as "Clear all draw results" on the Standings page)
UPDATE Team_Info SET tiebreak_rank = NULL WHERE draft_season = 's4';
