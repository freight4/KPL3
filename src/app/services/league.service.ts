import { ChangeDetectorRef, Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { MonoTypeOperatorFunction, Observable, tap } from 'rxjs';
import { environment } from '../environments/environments';

export interface GameResult {
  home_score: number;
  away_score: number;
  winner_id: string;
}

export interface Match {
  match_id: number;
  draft_season: string;
  stage: 'regular' | 'playoff';
  week: number | null;
  home_id: string | null;
  away_id: string | null;
  home_team: string | null;
  away_team: string | null;
  home_discord: string | null;
  away_discord: string | null;
  home_seed: number | null;
  away_seed: number | null;
  playoff_round: number | null;
  playoff_slot: number | null;
  best_of: number;
  /** 'projected': a playoff game whose teams aren't settled yet (regular season or seeding not finished). */
  status: 'scheduled' | 'projected' | 'final' | 'disputed';
  home_score: number | null;
  away_score: number | null;
  home_wins: number | null;
  away_wins: number | null;
  games: GameResult[] | null;
  winner_id: string | null;
  reported_by: string | null;
  reported_at: string | null;
  /** Playoff games only, e.g. "Round of 6", "Semifinals", "Final". */
  round_name?: string;
  // Only on /schedule/me/upcoming
  opponent_team?: string | null;
  opponent_discord?: string | null;
}

export interface ScheduleWeek {
  week: number;
  games: Match[];
}

export interface PlayoffRound {
  round: number;
  name: string;
  best_of: number;
  games: Match[];
}

export interface ScheduleResponse {
  season: string;
  current_week: number | null;
  weeks: ScheduleWeek[];
  playoff_rounds: PlayoffRound[];
}

/** Does the match have a score: final, disputed, or a playoff series with some games reported? */
export function hasResult(m: Match): boolean {
  return m.status === 'final' || m.status === 'disputed' || !!m.games?.length;
}

/** Wins needed to take a best-of-N series. */
export function winsNeeded(bestOf: number): number {
  return Math.floor(bestOf / 2) + 1;
}

export interface StandingRow {
  rank: number;
  team_id: string;
  team_name: string | null;
  discord_name: string | null;
  wins: number;
  losses: number;
  points_for: number;
  points_against: number;
  point_diff: number;
  win_pct: number;
  opp_win_pct: number;
  opp_seed: number;
  separated_by: string | null;
  separated_by_label: string | null;
  draw_pending: boolean;
  tie_group: string[] | null;
  /** Random-draw result (Team_Info.tiebreak_rank), lower wins; null if no draw has placed this team. */
  draw_rank: number | null;
}

export interface SeasonSettings {
  draft_season: string;
  games_per_team: number | null;
  games_per_week: number | null;
  playoff_teams: number | null;
  playoff_best_of: number;
  playoff_seeding_mode: 'locked' | 'select';
  tiebreakers: string[];
  locked: boolean;
  tiebreaker_labels: Record<string, string>;
  default_tiebreakers: string[];
}

export interface SeasonTeam {
  discord_id: string;
  discord_name: string;
  team_name: string;
  role: string;
  picks: number;
}

export interface BracketResponse {
  season: string;
  seeding_mode: 'locked' | 'select';
  best_of: number;
  /** Best-of for each round, first round first. */
  best_of_rounds: number[];
  /** True while the matchups are projections (regular season or seeding not finished). */
  projected: boolean;
  seeds: { seed: number; discord_id: string; team_name: string | null }[];
  picker_seed: number | null;
  unpaired: { seed: number; discord_id: string; team_name: string | null }[];
  rounds: { round: number; name: string; best_of: number; matches: Match[] }[];
}

/** A dispute: a Match_Submission row with action 'dispute'. The score fields are the proposed score. */
export interface Dispute {
  submission_id: number;
  match_id: number;
  discord_id: string;
  raised_by_team: string | null;
  home_score: number | null;
  away_score: number | null;
  winner_id: string | null;
  games: GameResult[] | null;
  note: string | null;
  status: 'open' | 'resolved';
  created_at: string;
  resolved_by: string | null;
  resolved_by_name: string | null;
  resolved_at: string | null;
  /** The match as it stands now (null if the schedule was regenerated since). */
  match: Match | null;
}

export interface ScoreReport {
  home_score?: number;
  away_score?: number;
  winner_id?: string;
  games?: GameResult[];
}

export interface ReminderResult {
  discord_id: string;
  team_name: string | null;
  matches: number;
  status: 'preview' | 'sent' | 'failed' | 'skipped';
  message?: string;
  error?: string;
  reason?: string;
}

/** Calls to the league API (src/app/League_API). */
@Injectable({
  providedIn: 'root'
})
export class LeagueService {
  private api = environment.apiUrl;
  private opts = { withCredentials: true };

  constructor(private http: HttpClient) {}

  // Season
  getSettings(season: string): Observable<SeasonSettings> {
    return this.http.get<SeasonSettings>(`${this.api}/season/${season}/settings`, this.opts);
  }

  updateSettings(season: string, body: Partial<SeasonSettings>): Observable<SeasonSettings> {
    return this.http.put<SeasonSettings>(`${this.api}/season/${season}/settings`, body, this.opts);
  }

  getSeasonTeams(season: string): Observable<{ teams: SeasonTeam[] }> {
    return this.http.get<{ teams: SeasonTeam[] }>(`${this.api}/season/${season}/teams`, this.opts);
  }

  // Schedule
  generateSchedule(body: {
    season: string;
    games_per_team: number;
    games_per_week: number;
    team_ids?: string[];
    force?: boolean;
  }): Observable<{ games: number; weeks: number; teams: number }> {
    return this.http.post<any>(`${this.api}/schedule/generate`, body, this.opts);
  }

  getSchedule(season: string): Observable<ScheduleResponse> {
    return this.http.get<ScheduleResponse>(`${this.api}/schedule/${season}`, this.opts);
  }

  getMyUpcoming(): Observable<{ season: string; current_week: number | null; matches: Match[] }> {
    return this.http.get<any>(`${this.api}/schedule/me/upcoming`, this.opts);
  }

  // Scores
  reportScore(matchId: number, body: ScoreReport): Observable<Match> {
    return this.http.post<Match>(`${this.api}/matches/${matchId}/report`, body, this.opts);
  }

  /** One game of a playoff series; gameNumber must be the next game. */
  reportGame(matchId: number, body: GameResult & { game_number: number }): Observable<Match> {
    return this.http.post<Match>(`${this.api}/matches/${matchId}/game`, body, this.opts);
  }

  disputeScore(matchId: number, body: {
    proposed_home_score?: number;
    proposed_away_score?: number;
    proposed_winner_id?: string;
    proposed_games?: GameResult[];
    note: string;
  }): Observable<{ dispute_id: number }> {
    return this.http.post<any>(`${this.api}/matches/${matchId}/dispute`, body, this.opts);
  }

  adminSetScore(matchId: number, body: ScoreReport & { clear?: boolean }): Observable<Match> {
    return this.http.put<Match>(`${this.api}/matches/${matchId}`, body, this.opts);
  }

  getDisputes(season: string): Observable<{ disputes: Dispute[] }> {
    return this.http.get<{ disputes: Dispute[] }>(`${this.api}/disputes?season=${season}`, this.opts);
  }

  // Standings
  getStandings(season: string): Observable<{ season: string; tiebreakers: string[]; standings: StandingRow[] }> {
    return this.http.get<any>(`${this.api}/standings/${season}`, this.opts);
  }

  runDraw(season: string, discordIds: string[]): Observable<{ order: string[] }> {
    return this.http.post<any>(`${this.api}/standings/${season}/draw`, { discord_ids: discordIds }, this.opts);
  }

  clearDraw(season: string): Observable<{ cleared: number }> {
    return this.http.delete<any>(`${this.api}/standings/${season}/draw`, this.opts);
  }

  // Playoffs
  generatePlayoffs(body: {
    season: string;
    players: number;
    /** One best-of per round, first round first (or one number for every round). */
    best_of: number | number[];
    seeding_mode: 'locked' | 'select';
  }): Observable<any> {
    return this.http.post<any>(`${this.api}/playoffs/generate`, body, this.opts);
  }

  reseedPlayoffs(season: string): Observable<any> {
    return this.http.post<any>(`${this.api}/playoffs/${season}/reseed`, {}, this.opts);
  }

  getBracket(season: string): Observable<BracketResponse> {
    return this.http.get<BracketResponse>(`${this.api}/playoffs/${season}`, this.opts);
  }

  pickOpponent(season: string, opponentSeed: number): Observable<{ next_picker: number | null }> {
    return this.http.post<any>(`${this.api}/playoffs/${season}/pick`, { opponent_seed: opponentSeed }, this.opts);
  }

  // Discord
  sendReminders(body: {
    season?: string;
    through_week?: number;
    dry_run?: boolean;
    force?: boolean;
  }): Observable<{ season: string; through_week: number | null; results: ReminderResult[] }> {
    return this.http.post<any>(`${this.api}/discord/remind`, body, this.opts);
  }
}

/**
 * This app is zoneless (no zone.js), so Angular does not re-render when an HTTP response arrives.
 * Pipe API calls through this so the component updates when data or an error comes back.
 */
export function refresh<T>(cdr: ChangeDetectorRef): MonoTypeOperatorFunction<T> {
  return tap({ next: () => cdr.markForCheck(), error: () => cdr.markForCheck() });
}

/** The error message from a failed API call. */
export function apiError(err: any): string {
  const detail = err?.error?.detail;
  if (typeof detail === 'string') return detail;
  if (Array.isArray(detail)) return detail.map((d: any) => d.msg).join('; ');
  return err?.message || 'Something went wrong.';
}
