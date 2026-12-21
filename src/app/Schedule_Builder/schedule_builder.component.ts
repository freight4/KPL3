import { ChangeDetectorRef, Component, OnInit, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { UserService } from '../User/user';
import { SeasonService } from '../services/season.service';
import {
  Dispute,
  LeagueService,
  Match,
  PlayoffRound,
  ReminderResult,
  ScheduleWeek,
  SeasonTeam,
  apiError,
  hasResult,
  winsNeeded,
  refresh
} from '../services/league.service';
import { MatchDialogComponent } from '../League/match-dialog/match-dialog.component';

/** One line of the playoff schedule: a single game, or one game of a series. */
interface PlayoffRow {
  series: Match;
  matchNo: number;
  game: number | null;   // null for a single-game match
  home_score: number | null;
  away_score: number | null;
  winner_id: string | null;
  status: string;
}

/**
 * Season schedule, by week. Click a game to report or dispute its score.
 * Disputes show to admins (all of them) and to coaches with a dispute on one of their games.
 * Admins also get schedule generation and Discord reminders.
 */
@Component({
  selector: 'app-schedule',
  standalone: true,
  imports: [CommonModule, FormsModule, MatchDialogComponent],
  templateUrl: './schedule_builder.component.html',
  styleUrls: ['../League/league.css']
})
export class ScheduleBuilderComponent implements OnInit {
  private cdr = inject(ChangeDetectorRef);

  season = '';
  weeks: ScheduleWeek[] = [];
  currentWeek: number | null = null;
  playoffRounds: PlayoffRound[] = [];
  upcoming: Match[] = [];
  loading = true;
  error = '';

  // Filters
  onlyMine = false;
  teamFilter = '';
  /** '' = everything, a week number, or 'playoffs'. */
  weekFilter: number | '' | 'playoffs' = '';

  selected: Match | null = null;

  // Admin: generate
  seasonTeams: SeasonTeam[] = [];
  included = new Set<string>();
  gamesPerTeam = 7;
  gamesPerWeek = 2;
  generating = false;
  generateMessage = '';
  generateError = '';

  // Admin: reminders
  remindWeek: number | null = null;
  reminderResults: ReminderResult[] = [];
  reminderError = '';
  reminding = false;

  // Disputes (open and resolved): all for admins, a coach's own matches otherwise
  disputes: Dispute[] = [];

  constructor(
    private league: LeagueService,
    private seasonService: SeasonService,
    public user: UserService
  ) {}

  async ngOnInit() {
    this.season = this.seasonService.active;
    await this.user.ensureLoaded();
    this.load();
    this.loadDisputes();
    if (this.user.isAdmin) {
      this.loadAdmin();
    }
  }

  load() {
    this.loading = true;
    this.league.getSchedule(this.season).pipe(refresh(this.cdr)).subscribe({
      next: res => {
        this.weeks = res.weeks;
        this.playoffRounds = res.playoff_rounds ?? [];
        this.currentWeek = res.current_week;
        this.remindWeek ??= res.current_week;
        this.loading = false;
      },
      error: err => {
        this.error = apiError(err);
        this.loading = false;
      }
    });
    if (this.user.discordId) {
      this.league.getMyUpcoming().pipe(refresh(this.cdr)).subscribe({
        next: res => this.upcoming = res.matches,
        error: () => this.upcoming = []
      });
    }
  }

  loadAdmin() {
    this.league.getSeasonTeams(this.season).pipe(refresh(this.cdr)).subscribe(res => {
      this.seasonTeams = res.teams;
      this.included = new Set(res.teams.map(t => t.discord_id));
    });
    this.league.getSettings(this.season).pipe(refresh(this.cdr)).subscribe(s => {
      if (s.games_per_team) this.gamesPerTeam = s.games_per_team;
      if (s.games_per_week) this.gamesPerWeek = s.games_per_week;
    });
  }

  loadDisputes() {
    if (!this.user.discordId) return;
    this.league.getDisputes(this.season).pipe(refresh(this.cdr)).subscribe({
      next: res => this.disputes = res.disputes,
      error: () => this.disputes = []
    });
  }

  // ---- display ----

  get teams(): { id: string; name: string }[] {
    const seen = new Map<string, string>();
    for (const w of this.weeks) {
      for (const g of w.games) {
        if (g.home_id) seen.set(g.home_id, g.home_team || g.home_id);
        if (g.away_id) seen.set(g.away_id, g.away_team || g.away_id);
      }
    }
    return [...seen].map(([id, name]) => ({ id, name })).sort((a, b) => a.name.localeCompare(b.name));
  }

  get visibleWeeks(): ScheduleWeek[] {
    const team = this.onlyMine ? this.user.discordId : this.teamFilter;
    return this.weeks
      .filter(w => this.weekFilter === '' || (this.weekFilter !== 'playoffs' && w.week === +this.weekFilter))
      .map(w => ({
        week: w.week,
        games: team ? w.games.filter(g => g.home_id === team || g.away_id === team) : w.games
      }))
      .filter(w => w.games.length);
  }

  get visiblePlayoffRounds(): PlayoffRound[] {
    if (this.weekFilter !== '' && this.weekFilter !== 'playoffs') return [];
    const team = this.onlyMine ? this.user.discordId : this.teamFilter;
    return this.playoffRounds
      .map(r => ({ ...r, games: team ? r.games.filter(g => g.home_id === team || g.away_id === team) : r.games }))
      .filter(r => r.games.length);
  }

  /**
   * The lines of a playoff round: one per game. A best-of-3 shows games 1-3: played games with their score,
   * then the games still to play; games a decided series didn't need are marked "not needed".
   */
  playoffRows(r: PlayoffRound): PlayoffRow[] {
    const all = this.playoffRounds.find(x => x.round === r.round)?.games ?? r.games;
    const rows: PlayoffRow[] = [];
    for (const s of r.games) {
      const matchNo = all.findIndex(x => x.match_id === s.match_id) + 1;
      if (s.best_of === 1) {
        rows.push({ series: s, matchNo, game: null, home_score: s.home_score, away_score: s.away_score,
                    winner_id: s.winner_id, status: s.status });
        continue;
      }
      const played = s.games ?? [];
      const decided = !!s.winner_id;
      for (let i = 0; i < s.best_of; i++) {
        const g = played[i];
        if (g) {
          rows.push({ series: s, matchNo, game: i + 1, home_score: g.home_score, away_score: g.away_score,
                      winner_id: g.winner_id, status: s.status === 'disputed' ? 'disputed' : 'final' });
        } else {
          rows.push({ series: s, matchNo, game: i + 1, home_score: null, away_score: null, winner_id: null,
                      status: decided ? 'not needed' : (s.status === 'disputed' ? 'scheduled' : s.status) });
        }
      }
    }
    return rows;
  }

  /** Series score so far, e.g. "1 – 0" (playoff series with games reported). */
  seriesScore(s: Match): string {
    return s.games?.length ? `${s.home_wins ?? 0} – ${s.away_wins ?? 0}` : '';
  }

  firstTo(s: Match): number {
    return winsNeeded(s.best_of);
  }

  /** "Week 3" or the playoff round name. */
  when(g: Match): string {
    return g.stage === 'regular' ? `Week ${g.week}` : `Playoffs · ${g.round_name ?? 'Round ' + g.playoff_round}`;
  }

  side(g: Match, which: 'home' | 'away'): string {
    const id = which === 'home' ? g.home_id : g.away_id;
    if (!id) return 'TBD';
    const name = (which === 'home' ? g.home_team : g.away_team) ?? id;
    const seed = which === 'home' ? g.home_seed : g.away_seed;
    return g.stage === 'playoff' && seed ? `(${seed}) ${name}` : name;
  }

  isMine(g: Match): boolean {
    return !!this.user.discordId && (g.home_id === this.user.discordId || g.away_id === this.user.discordId);
  }

  score(g: Match): string {
    if (!hasResult(g)) return 'vs';
    if (g.best_of > 1) return `${g.home_wins} – ${g.away_wins}`;
    return `${g.home_score} – ${g.away_score}`;
  }

  open(g: Match) {
    this.selected = g;
  }

  onDialogClosed(changed: boolean) {
    this.selected = null;
    if (changed) {
      this.load();
      this.loadDisputes();
    }
  }

  // ---- admin: generate ----

  toggleTeam(id: string, on: boolean) {
    if (on) this.included.add(id); else this.included.delete(id);
  }

  generate(force = false) {
    const hasScores = this.weeks.some(w => w.games.some(hasResult));
    const warning = hasScores
      ? 'This schedule already has scores. Generating a new one DELETES them. Continue?'
      : this.weeks.length ? 'Replace the current schedule?' : null;
    if (warning && !confirm(warning)) return;

    this.generating = true;
    this.generateMessage = '';
    this.generateError = '';
    this.league.generateSchedule({
      season: this.season,
      games_per_team: +this.gamesPerTeam,
      games_per_week: +this.gamesPerWeek,
      team_ids: [...this.included],
      force: force || hasScores
    }).pipe(refresh(this.cdr)).subscribe({
      next: res => {
        this.generating = false;
        this.generateMessage = `Created ${res.games} games over ${res.weeks} weeks for ${res.teams} teams.`;
        this.load();
      },
      error: err => {
        this.generating = false;
        this.generateError = apiError(err);
      }
    });
  }

  // ---- admin: reminders ----

  remind(dryRun: boolean) {
    if (!dryRun && !confirm('Send a Discord DM to every coach with open matches?')) return;
    this.reminding = true;
    this.reminderError = '';
    this.league.sendReminders({
      season: this.season,
      through_week: this.remindWeek ?? undefined,
      dry_run: dryRun
    }).pipe(refresh(this.cdr)).subscribe({
      next: res => {
        this.reminding = false;
        this.reminderResults = res.results;
      },
      error: err => {
        this.reminding = false;
        this.reminderError = apiError(err);
      }
    });
  }

  // ---- CSV ----

  exportScheduleToCSV() {
    const rows = ['Week,Home Team,Away Team,Home Score,Away Score,Winner,Status'];
    const groups = [
      ...this.weeks.map(w => ({ label: String(w.week), games: w.games })),
      ...this.playoffRounds.map(r => ({ label: `"Playoffs: ${r.name}"`, games: r.games }))
    ];
    for (const w of groups) {
      for (const g of w.games) {
        const winner = g.winner_id === g.home_id ? g.home_team : g.winner_id === g.away_id ? g.away_team : '';
        rows.push([
          w.label, `"${g.home_team ?? ''}"`, `"${g.away_team ?? ''}"`,
          g.home_score ?? '', g.away_score ?? '', `"${winner ?? ''}"`, g.status
        ].join(','));
      }
    }
    const blob = new Blob([rows.join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.setAttribute('download', `kpl_${this.season}_schedule.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }
}
