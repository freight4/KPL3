import { ChangeDetectorRef, Component, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Observable, forkJoin } from 'rxjs';
import { UserService } from '../User/user';
import { SeasonService } from '../services/season.service';
import {
  BracketResponse, DateRange, Dispute, LeagueService, Match, PlayoffRound, ScheduleWeek, SeasonSettings, SeasonTeam,
  StandingRow, apiError, formatDateTime, formatRange, hasResult, refresh
} from '../services/league.service';
import { BoardTeam, DraftBoard, TeamService } from '../Draft/Team/team.service';
import { FaSettings, FreeAgencyService, PHASE_LABELS, RosterRules, toLocalInput } from '../Free_Agency/free-agency.service';
import { MatchDialogComponent } from '../Schedule/match-dialog.component';

/** Roster rules form: tier limits edited as "OU, UUBL" text. */
interface RulesForm {
  max_roster_size: number;
  roster_points: number | null;
  cost_field: RosterRules['cost_field'];
  tier_limits: { tiers: string; max: number }[];
  captain_type: string | null;
  min_captains: number;
  fa_grace_days: number;
  max_roster_edits: number | null;
}

/** Dates form. Date-times are <input type="datetime-local"> values (the admin's local time). */
interface DatesForm {
  draft_scheduled_start: string;
  draft_scheduled_end: string;
  roster_lock_date: string;
  season_start_date: string;
}

interface OrderTeam {
  team_id: number;
  team_name: string | null;
}

/**
 * The admin controls that need a form of their own, in one place: the season's rules and dates, the draft order,
 * undo and reset, the schedule, scores and disputes, tiebreakers and random draws, and the playoff bracket.
 * Actions taken on a page stay there: Start draft and picking for the team on the clock (Draft), acting for a
 * team (Free Agents), reporting a score for either team (Schedule), a seeding-select pick (Standings).
 * The server checks every action (require_admin), so this page is only a convenience.
 */
@Component({
  selector: 'app-admin',
  standalone: true,
  imports: [CommonModule, FormsModule, MatchDialogComponent],
  templateUrl: './admin.component.html'
})
export class AdminComponent implements OnInit {
  private cdr = inject(ChangeDetectorRef);

  season = '';
  busy = false;

  // Loaded data
  faSettings: FaSettings | null = null;
  league: SeasonSettings | null = null;
  board: DraftBoard | null = null;
  seasonTeams: SeasonTeam[] = [];
  weeks: ScheduleWeek[] = [];
  playoffRounds: PlayoffRound[] = [];
  standings: StandingRow[] = [];
  bracket: BracketResponse | null = null;
  disputes: Dispute[] = [];

  /** Messages per section: key -> text. */
  notice: Record<string, string> = {};
  error: Record<string, string> = {};

  // Roster rules and dates
  rules: RulesForm | null = null;
  dates: DatesForm = { draft_scheduled_start: '', draft_scheduled_end: '', roster_lock_date: '', season_start_date: '' };
  private savedDates: DatesForm = { ...this.dates };
  roundDates: { round: number; name: string; start: string; end: string; fallback: string }[] = [];

  // Draft order: the teams in the draft, in round-1 order (a preview until saved)
  orderPreview: OrderTeam[] = [];
  orderDirty = false;
  resetConfirm = '';

  // Schedule generator
  included = new Set<string>();
  gamesPerTeam = 7;
  gamesPerWeek = 2;

  // Scores
  matchFilter: number | 'playoffs' | '' = '';
  selected: Match | null = null;

  // Tiebreakers
  editing: string[] = [];

  // Playoff bracket form
  players = 4;
  bestOf: number[] = [3, 3];
  seedingMode: 'locked' | 'select' = 'locked';

  readonly phaseLabels = PHASE_LABELS;
  readonly formatDateTime = formatDateTime;
  readonly formatRange = formatRange;

  constructor(
    private leagueService: LeagueService,
    private fa: FreeAgencyService,
    private teamService: TeamService,
    private seasonService: SeasonService,
    public user: UserService
  ) {}

  ngOnInit(): void {
    this.season = this.seasonService.active;
    if (!this.user.isAdmin) return;
    this.loadRules();
    this.loadLeague();
    this.loadBoard();
    this.loadSchedule();
    this.loadStandings();
    this.loadBracket();
    this.loadDisputes();
    this.leagueService.getSeasonTeams(this.season).pipe(refresh(this.cdr)).subscribe(res => {
      this.seasonTeams = res.teams;
      this.included = new Set(res.teams.map(t => t.discord_id));
    });
  }

  // ================================================================================================
  // Loading

  private loadRules(): void {
    this.fa.getSettings(this.season).pipe(refresh(this.cdr)).subscribe({
      next: s => {
        this.faSettings = s;
        this.rules = {
          max_roster_size: s.max_roster_size,
          roster_points: s.roster_points,
          cost_field: s.cost_field,
          tier_limits: s.tier_limits.map(l => ({ tiers: l.tiers.join(', '), max: l.max })),
          captain_type: s.captain_type,
          min_captains: s.min_captains,
          fa_grace_days: s.fa_grace_days,
          max_roster_edits: s.max_roster_edits
        };
        this.dates.draft_scheduled_start = toLocalInput(s.draft_scheduled_start);
        this.dates.draft_scheduled_end = toLocalInput(s.draft_scheduled_end);
        this.dates.roster_lock_date = s.roster_lock_date ?? '';
        this.savedDates = { ...this.dates };
      },
      error: err => this.error['rules'] = apiError(err)
    });
  }

  private loadLeague(): void {
    this.leagueService.getSettings(this.season).pipe(refresh(this.cdr)).subscribe({
      next: s => {
        this.league = s;
        this.editing = [...s.tiebreakers];
        if (s.games_per_team) this.gamesPerTeam = s.games_per_team;
        if (s.games_per_week) this.gamesPerWeek = s.games_per_week;
        this.dates.season_start_date = s.season_start_date ?? '';
        this.savedDates.season_start_date = this.dates.season_start_date;
        this.syncRoundDates();
      },
      error: err => this.error['tiebreakers'] = apiError(err)
    });
  }

  private loadBoard(): void {
    this.teamService.getBoard().pipe(refresh(this.cdr)).subscribe({
      next: board => this.setBoard(board),
      error: err => this.error['draft'] = apiError(err)
    });
  }

  private setBoard(board: DraftBoard): void {
    this.board = board;
    if (!this.orderDirty) {
      this.orderPreview = board.draft_order.length
        ? board.draft_order.map(t => ({ ...t }))
        : this.draftTeams.map(t => ({ team_id: t.team_id, team_name: t.team_name }));
    }
  }

  private loadSchedule(): void {
    this.leagueService.getSchedule(this.season).pipe(refresh(this.cdr)).subscribe({
      next: res => {
        this.weeks = res.weeks;
        this.playoffRounds = res.playoff_rounds ?? [];
      },
      error: err => this.error['scores'] = apiError(err)
    });
  }

  private loadStandings(): void {
    this.leagueService.getStandings(this.season).pipe(refresh(this.cdr)).subscribe({
      next: res => this.standings = res.standings,
      error: err => this.error['draws'] = apiError(err)
    });
  }

  private loadBracket(): void {
    this.leagueService.getBracket(this.season).pipe(refresh(this.cdr)).subscribe({
      next: res => {
        this.bracket = res;
        if (res.seeds.length) {
          this.players = res.seeds.length;
          this.bestOf = [...res.best_of_rounds];
          this.seedingMode = res.seeding_mode;
        }
        this.syncRounds();
        this.syncRoundDates();
      },
      error: err => this.error['playoffs'] = apiError(err)
    });
  }

  private loadDisputes(): void {
    this.leagueService.getDisputes(this.season).pipe(refresh(this.cdr)).subscribe({
      next: res => this.disputes = res.disputes,
      error: () => this.disputes = []
    });
  }

  /** Run a call for a section: shows its error, or its notice and reloads what it changed. */
  private run<T>(key: string, call: Observable<T>, done: (res: T) => string): void {
    this.busy = true;
    this.notice[key] = '';
    this.error[key] = '';
    call.pipe(refresh(this.cdr)).subscribe({
      next: res => {
        this.busy = false;
        this.notice[key] = done(res);
      },
      error: err => {
        this.busy = false;
        this.error[key] = apiError(err);
      }
    });
  }

  // ================================================================================================
  // Roster rules

  addTierLimit(): void {
    this.rules?.tier_limits.push({ tiers: '', max: 1 });
  }

  removeTierLimit(i: number): void {
    this.rules?.tier_limits.splice(i, 1);
  }

  saveRules(): void {
    const f = this.rules;
    if (!f) return;
    const blankToNull = (v: any) => (v === '' || v === undefined ? null : v);
    const body: Partial<RosterRules> = {
      max_roster_size: f.max_roster_size,
      roster_points: blankToNull(f.roster_points),
      cost_field: f.cost_field,
      tier_limits: f.tier_limits
        .map(l => ({ tiers: l.tiers.split(',').map(t => t.trim().toUpperCase()).filter(Boolean), max: Number(l.max) }))
        .filter(l => l.tiers.length),
      captain_type: blankToNull(f.captain_type),
      min_captains: f.min_captains,
      fa_grace_days: f.fa_grace_days,
      max_roster_edits: blankToNull(f.max_roster_edits)
    };
    this.run('rules', this.fa.updateSettings(this.season, body), () => {
      this.loadRules();
      return 'Roster rules saved.';
    });
  }

  setLocked(locked: boolean): void {
    this.run('rules', this.leagueService.updateSettings(this.season, { locked }), () => {
      this.loadLeague();
      this.loadRules();
      return locked ? 'Rules locked for the season.' : 'Rules unlocked.';
    });
  }

  // ================================================================================================
  // Dates

  /** Fill the playoff dates: the dates an admin set, and what an empty round shows instead. */
  private syncRoundDates(): void {
    const stored = this.league?.playoff_round_dates ?? [];
    this.roundDates = (this.bracket?.round_dates ?? []).map((r, i) => ({
      round: r.round,
      name: r.name,
      start: stored[i]?.start ?? '',
      end: stored[i]?.end ?? '',
      fallback: r.default ? `Default: ${formatRange(r)}` : 'TBD'
    }));
  }

  saveDates(): void {
    const d = this.dates;
    const changed = (key: keyof DatesForm) => d[key] !== this.savedDates[key];
    const toIso = (local: string) => (local ? new Date(local).toISOString() : null);

    const rulesBody: Partial<RosterRules> = {};
    if (changed('draft_scheduled_start')) rulesBody.draft_scheduled_start = toIso(d.draft_scheduled_start);
    if (changed('draft_scheduled_end')) rulesBody.draft_scheduled_end = toIso(d.draft_scheduled_end);
    if (changed('roster_lock_date')) rulesBody.roster_lock_date = d.roster_lock_date || null;

    const leagueBody: Partial<SeasonSettings> & { season_start_date?: string | null } = {};
    if (changed('season_start_date')) leagueBody.season_start_date = d.season_start_date || null;
    if (this.roundDates.length) {
      leagueBody.playoff_round_dates = this.roundDates.map(r =>
        r.start || r.end ? { start: r.start || null, end: r.end || null } as DateRange : null
      );
    }

    const calls: Observable<unknown>[] = [];
    if (Object.keys(rulesBody).length) calls.push(this.fa.updateSettings(this.season, rulesBody));
    if (Object.keys(leagueBody).length) calls.push(this.leagueService.updateSettings(this.season, leagueBody));
    if (!calls.length) {
      this.notice['dates'] = 'Nothing changed.';
      return;
    }
    this.run('dates', forkJoin(calls), () => {
      this.loadRules();
      this.loadLeague();
      this.loadBoard();
      this.loadBracket();
      return 'Dates saved.';
    });
  }

  // ================================================================================================
  // Draft

  /** Teams that can be in the draft: not Guests, with a team name. */
  get draftTeams(): BoardTeam[] {
    return (this.board?.teams ?? []).filter(t => t.role !== 'Guest' && t.team_name);
  }

  inOrder(teamId: number): boolean {
    return this.orderPreview.some(t => t.team_id === teamId);
  }

  toggleOrderTeam(team: BoardTeam, on: boolean): void {
    this.orderPreview = on
      ? [...this.orderPreview, { team_id: team.team_id, team_name: team.team_name }]
      : this.orderPreview.filter(t => t.team_id !== team.team_id);
    this.orderDirty = true;
  }

  /** The order can change until the draft starts (and only with no picks on record). */
  get canSetOrder(): boolean {
    return !!this.board && this.board.phase === 'pre_draft' && this.board.picks_made === 0;
  }

  shuffleOrder(): void {
    const order = [...this.orderPreview];
    for (let i = order.length - 1; i > 0; i--) {
      const j = Math.floor(Math.random() * (i + 1));
      [order[i], order[j]] = [order[j], order[i]];
    }
    this.orderPreview = order;
    this.orderDirty = true;
  }

  moveTeam(index: number, by: number): void {
    const target = index + by;
    if (target < 0 || target >= this.orderPreview.length) return;
    const order = [...this.orderPreview];
    [order[index], order[target]] = [order[target], order[index]];
    this.orderPreview = order;
    this.orderDirty = true;
  }

  discardOrder(): void {
    this.orderDirty = false;
    if (this.board) this.setBoard(this.board);
  }

  saveOrder(): void {
    this.run('draft', this.teamService.setDraftOrder(this.orderPreview.map(t => t.team_id)), board => {
      this.orderDirty = false;
      this.setBoard(board);
      this.loadRules();
      return 'Draft order saved. Start the draft from the Draft tab.';
    });
  }

  undoLastPick(): void {
    if (!confirm('Undo the most recent pick?')) return;
    this.run('draft', this.teamService.undoLastPick(), board => {
      this.setBoard(board);
      this.loadRules();
      return 'Last pick undone.';
    });
  }

  resetDraft(): void {
    if (this.resetConfirm !== this.season) return;
    if (!confirm(`Delete every roster, roster change and trade of ${this.season}, and clear the draft order? This can't be undone.`)) return;
    this.run('reset', this.teamService.resetDraft(this.resetConfirm), res => {
      this.resetConfirm = '';
      this.orderDirty = false;
      this.setBoard(res);
      this.loadRules();
      const d = res.deleted;
      return `Draft reset: deleted ${d['Team'] ?? 0} roster rows, ${d['Team_Transaction'] ?? 0} roster changes and ${d['Trade'] ?? 0} trades.`;
    });
  }

  // ================================================================================================
  // Schedule

  toggleScheduleTeam(id: string, on: boolean): void {
    if (on) this.included.add(id); else this.included.delete(id);
  }

  get hasScores(): boolean {
    return this.weeks.some(w => w.games.some(hasResult));
  }

  generateSchedule(): void {
    const warning = this.hasScores
      ? 'This schedule already has scores. Generating a new one DELETES them. Continue?'
      : this.weeks.length ? 'Replace the current schedule?' : null;
    if (warning && !confirm(warning)) return;
    this.run('schedule', this.leagueService.generateSchedule({
      season: this.season,
      games_per_team: +this.gamesPerTeam,
      games_per_week: +this.gamesPerWeek,
      team_ids: [...this.included],
      force: this.hasScores
    }), res => {
      this.loadSchedule();
      this.loadStandings();
      this.loadBracket();
      return `Created ${res.games} games over ${res.weeks} weeks for ${res.teams} teams.`;
    });
  }

  // ================================================================================================
  // Scores and disputes

  get weekNumbers(): number[] {
    return this.weeks.map(w => w.week);
  }

  get filteredMatches(): Match[] {
    const f = this.matchFilter;
    if (f === 'playoffs') return this.playoffRounds.flatMap(r => r.games);
    if (f === '') return [...this.weeks.flatMap(w => w.games), ...this.playoffRounds.flatMap(r => r.games)];
    return this.weeks.find(w => w.week === +f)?.games ?? [];
  }

  get openDisputes(): number {
    return this.disputes.filter(d => d.status === 'open').length;
  }

  matchLabel(m: Match): string {
    const when = m.stage === 'regular' ? `Week ${m.week}` : `Playoffs · ${m.round_name ?? 'Round ' + m.playoff_round}`;
    return `${when}: ${m.home_team ?? 'TBD'} vs ${m.away_team ?? 'TBD'}`;
  }

  score(m: Match): string {
    if (!hasResult(m)) return '–';
    if (m.best_of > 1) return `${m.home_wins} – ${m.away_wins}`;
    return `${m.home_score} – ${m.away_score}`;
  }

  open(m: Match | null): void {
    if (m) this.selected = m;
  }

  onDialogClosed(changed: boolean): void {
    this.selected = null;
    if (changed) {
      this.loadSchedule();
      this.loadDisputes();
      this.loadStandings();
      this.loadBracket();
    }
  }

  // ================================================================================================
  // Tiebreakers and random draws

  label(key: string): string {
    return this.league?.tiebreaker_labels[key] ?? key;
  }

  get unusedTiebreakers(): string[] {
    return (this.league?.default_tiebreakers ?? []).filter(t => !this.editing.includes(t));
  }

  moveTiebreaker(i: number, delta: number): void {
    const j = i + delta;
    if (j < 1 || j >= this.editing.length) return;   // win % stays first
    [this.editing[i], this.editing[j]] = [this.editing[j], this.editing[i]];
  }

  removeTiebreaker(i: number): void {
    if (i > 0) this.editing.splice(i, 1);
  }

  addTiebreaker(key: string): void {
    this.editing.push(key);
  }

  saveTiebreakers(): void {
    this.run('tiebreakers', this.leagueService.updateSettings(this.season, { tiebreakers: this.editing }), () => {
      this.loadLeague();
      this.loadStandings();
      return 'Tiebreaker order saved.';
    });
  }

  teamName(discordId: string): string {
    return this.standings.find(r => r.team_id === discordId)?.team_name || discordId;
  }

  groupNames(group: string[]): string {
    return group.map(id => this.teamName(id)).join(', ');
  }

  /** Pending tie groups, each listed once. */
  get pendingGroups(): string[][] {
    const seen = new Set<string>();
    const groups: string[][] = [];
    for (const r of this.standings) {
      if (r.draw_pending && r.tie_group) {
        const key = r.tie_group.join(',');
        if (!seen.has(key)) {
          seen.add(key);
          groups.push(r.tie_group);
        }
      }
    }
    return groups;
  }

  get hasDrawRanks(): boolean {
    return this.standings.some(r => r.draw_rank !== null);
  }

  runDraw(group: string[]): void {
    if (!confirm(`Run the random draw now for ${this.groupNames(group)}? Do this with the coaches present.`)) return;
    this.run('draws', this.leagueService.runDraw(this.season, group), res => {
      this.loadStandings();
      this.loadBracket();
      return 'Draw result: ' + res.order.map(id => this.teamName(id)).join(' → ');
    });
  }

  clearDraw(): void {
    if (!confirm('Clear every random draw result for this season?')) return;
    this.run('draws', this.leagueService.clearDraw(this.season), () => {
      this.loadStandings();
      this.loadBracket();
      return 'Draw results cleared.';
    });
  }

  // ================================================================================================
  // Playoff bracket

  get hasBracket(): boolean {
    return !!this.bracket?.rounds.length;
  }

  get anyPlayoffScored(): boolean {
    return this.scoredPlayoffMatches.length > 0;
  }

  /** Playoff matches with a score (or games) in: any of them stops the bracket being rebuilt or reseeded. */
  get scoredPlayoffMatches(): Match[] {
    return (this.bracket?.rounds ?? []).flatMap(r => r.matches.filter(hasResult));
  }

  /** Round names for the team count in the form, e.g. 6 -> Round of 6, Semifinals, Final. */
  get formRounds(): string[] {
    const teams = Math.max(2, Math.min(32, Math.floor(+this.players) || 2));
    let size = 2;
    while (size < teams) size *= 2;
    const names: string[] = [];
    for (let left = teams, r = 1; left >= 2; r++) {
      names.push(left === 2 ? 'Final' : left === 4 ? 'Semifinals' : left === 8 ? 'Quarterfinals' : `Round of ${left}`);
      left = size >> r;
    }
    return names;
  }

  /** Keep one best-of entry per round when the team count changes (new rounds copy the last value). */
  syncRounds(): void {
    const n = this.formRounds.length;
    const last = this.bestOf[this.bestOf.length - 1] ?? 3;
    this.bestOf = Array.from({ length: n }, (_, i) => this.bestOf[i] ?? last);
  }

  generateBracket(): void {
    if (this.hasBracket && !confirm('Replace the current bracket?')) return;
    this.run('playoffs', this.leagueService.generatePlayoffs({
      season: this.season,
      players: +this.players,
      best_of: this.bestOf.map(b => +b),
      seeding_mode: this.seedingMode
    }), res => {
      this.loadBracket();
      this.loadSchedule();
      return res?.warning || 'Bracket saved.';
    });
  }

  reseed(): void {
    this.run('playoffs', this.leagueService.reseedPlayoffs(this.season), res => {
      this.loadBracket();
      this.loadSchedule();
      return res?.warning || 'Bracket reseeded.';
    });
  }
}
