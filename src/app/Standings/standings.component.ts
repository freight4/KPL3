import { ChangeDetectorRef, Component, OnInit, inject } from '@angular/core';
import { DecimalPipe } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { UserService } from '../User/user';
import { SeasonService } from '../services/season.service';
import {
  BracketResponse, LeagueService, Match, SeasonSettings, StandingRow, apiError, hasResult, refresh
} from '../services/league.service';
import { MatchDialogComponent } from '../Schedule/match-dialog.component';

/**
 * Standings with the season's tiebreaker rules (admins edit the rules and run live draws), and the playoff
 * bracket (admins generate or reseed it; in seeding-select mode, seeds pick round-1 opponents).
 */
@Component({
  selector: 'app-standings',
  standalone: true,
  imports: [DecimalPipe, FormsModule, MatchDialogComponent],
  templateUrl: './standings.component.html',
  styleUrls: ['./standings.component.css']
})
export class StandingsComponent implements OnInit {
  private cdr = inject(ChangeDetectorRef);
  season = '';
  rows: StandingRow[] = [];
  settings: SeasonSettings | null = null;
  loading = true;
  error = '';

  // Admin: tiebreaker editing
  editing: string[] = [];
  saving = false;
  settingsError = '';
  drawResult = '';

  // Playoff bracket
  bracket: BracketResponse | null = null;
  bracketLoading = true;
  bracketError = '';
  actionError = '';
  warning = '';
  selected: Match | null = null;

  // Admin: bracket form
  players = 4;
  /** Best-of for each round, first round first. Resized when the team count changes. */
  bestOf: number[] = [3, 3];
  seedingMode: 'locked' | 'select' = 'locked';
  busy = false;

  constructor(
    private league: LeagueService,
    private seasonService: SeasonService,
    public user: UserService
  ) {}

  ngOnInit() {
    this.season = this.seasonService.active;
    this.load();
    this.loadBracket();
  }

  load() {
    this.loading = true;
    this.league.getStandings(this.season).pipe(refresh(this.cdr)).subscribe({
      next: res => {
        this.rows = res.standings;
        this.loading = false;
      },
      error: err => {
        this.error = apiError(err);
        this.loading = false;
      }
    });
    this.league.getSettings(this.season).pipe(refresh(this.cdr)).subscribe(s => {
      this.settings = s;
      this.editing = [...s.tiebreakers];
    });
  }

  label(key: string): string {
    return this.settings?.tiebreaker_labels[key] ?? key;
  }

  /** Pending tie groups, each listed once. */
  get pendingGroups(): string[][] {
    const seen = new Set<string>();
    const groups: string[][] = [];
    for (const r of this.rows) {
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

  teamName(id: string): string {
    return this.rows.find(r => r.team_id === id)?.team_name || id;
  }

  groupNames(group: string[]): string {
    return group.map(id => this.teamName(id)).join(', ');
  }

  /** "Separated by X" note, shown only between teams with the same record. */
  note(i: number): string | null {
    const r = this.rows[i];
    const next = this.rows[i + 1];
    if (!next || !r.separated_by || r.separated_by === 'win_pct') return null;
    return `Ahead of ${next.team_name} on ${r.separated_by_label}`;
  }

  get hasDrawRanks(): boolean {
    return this.rows.some(r => r.draw_rank !== null);
  }

  // ---- admin ----

  clearDraw() {
    if (!confirm('Clear every random draw result for this season?')) return;
    this.league.clearDraw(this.season).pipe(refresh(this.cdr)).subscribe({
      next: () => {
        this.drawResult = '';
        this.load();
        this.loadBracket();   // a draw can reorder the projected bracket
      },
      error: err => this.settingsError = apiError(err)
    });
  }

  runDraw(group: string[]) {
    if (!confirm(`Run the random draw now for ${this.groupNames(group)}? Do this with the coaches present.`)) return;
    this.league.runDraw(this.season, group).pipe(refresh(this.cdr)).subscribe({
      next: res => {
        this.drawResult = 'Draw result: ' + res.order.map(id => this.teamName(id)).join(' → ');
        this.load();
        this.loadBracket();   // a draw can reorder the projected bracket
      },
      error: err => this.settingsError = apiError(err)
    });
  }

  get unused(): string[] {
    return (this.settings?.default_tiebreakers ?? []).filter(t => !this.editing.includes(t));
  }

  move(i: number, delta: number) {
    const j = i + delta;
    if (j < 1 || j >= this.editing.length) return;   // win % stays first
    [this.editing[i], this.editing[j]] = [this.editing[j], this.editing[i]];
  }

  remove(i: number) {
    if (i === 0) return;
    this.editing.splice(i, 1);
  }

  add(key: string) {
    this.editing.push(key);
  }

  saveTiebreakers() {
    this.save({ tiebreakers: this.editing });
  }

  setLocked(locked: boolean) {
    this.save({ locked });
  }

  private save(body: Partial<SeasonSettings>) {
    this.saving = true;
    this.settingsError = '';
    this.league.updateSettings(this.season, body).pipe(refresh(this.cdr)).subscribe({
      next: () => {
        this.saving = false;
        this.load();
      },
      error: err => {
        this.saving = false;
        this.settingsError = apiError(err);
      }
    });
  }

  // ---- playoff bracket ----

  loadBracket() {
    this.bracketLoading = true;
    this.league.getBracket(this.season).pipe(refresh(this.cdr)).subscribe({
      next: res => {
        this.bracket = res;
        if (res.seeds.length) {
          this.players = res.seeds.length;
          this.bestOf = [...res.best_of_rounds];
          this.seedingMode = res.seeding_mode;
        }
        this.syncRounds();
        this.bracketLoading = false;
      },
      error: err => {
        this.bracketError = apiError(err);
        this.bracketLoading = false;
      }
    });
  }

  get hasBracket(): boolean {
    return !!this.bracket?.rounds.length;
  }

  get anyScored(): boolean {
    return !!this.bracket?.rounds.some(r => r.matches.some(hasResult));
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
  syncRounds() {
    const n = this.formRounds.length;
    const last = this.bestOf[this.bestOf.length - 1] ?? 3;
    this.bestOf = Array.from({ length: n }, (_, i) => this.bestOf[i] ?? last);
  }

  side(m: Match, which: 'home' | 'away'): string {
    const id = which === 'home' ? m.home_id : m.away_id;
    if (!id) return 'TBD';
    const seed = which === 'home' ? m.home_seed : m.away_seed;
    const name = which === 'home' ? m.home_team : m.away_team;
    return `(${seed}) ${name}`;
  }

  wins(m: Match, which: 'home' | 'away'): string {
    if (!hasResult(m)) return '';
    if (m.best_of > 1) return String(which === 'home' ? m.home_wins : m.away_wins);
    return String(which === 'home' ? m.home_score : m.away_score);
  }

  /** Is it the logged-in coach's turn (or an admin's, for them) to pick? */
  get canPick(): boolean {
    const b = this.bracket;
    if (!b || b.picker_seed == null) return false;
    return this.user.isAdmin || b.seeds[b.picker_seed - 1]?.discord_id === this.user.discordId;
  }

  get pickerName(): string {
    const b = this.bracket;
    if (!b || b.picker_seed == null) return '';
    return `(${b.picker_seed}) ${b.seeds[b.picker_seed - 1]?.team_name}`;
  }

  get pickOptions() {
    const b = this.bracket;
    return b ? b.unpaired.filter(u => u.seed !== b.picker_seed) : [];
  }

  pick(seed: number) {
    const opp = this.bracket?.unpaired.find(u => u.seed === seed);
    if (!confirm(`${this.pickerName} picks (${seed}) ${opp?.team_name}?`)) return;
    this.actionError = '';
    this.league.pickOpponent(this.season, seed).pipe(refresh(this.cdr)).subscribe({
      next: () => this.loadBracket(),
      error: err => this.actionError = apiError(err)
    });
  }

  generate() {
    if (this.hasBracket && !confirm('Replace the current bracket?')) return;
    this.busy = true;
    this.actionError = '';
    this.league.generatePlayoffs({
      season: this.season,
      players: +this.players,
      best_of: this.bestOf.map(b => +b),
      seeding_mode: this.seedingMode
    }).pipe(refresh(this.cdr)).subscribe({
      next: res => { this.busy = false; this.warning = res?.warning || ''; this.loadBracket(); },
      error: err => { this.busy = false; this.actionError = apiError(err); }
    });
  }

  reseed() {
    this.busy = true;
    this.actionError = '';
    this.league.reseedPlayoffs(this.season).pipe(refresh(this.cdr)).subscribe({
      next: res => { this.busy = false; this.warning = res?.warning || ''; this.loadBracket(); },
      error: err => { this.busy = false; this.actionError = apiError(err); }
    });
  }

  open(m: Match) {
    this.selected = m;
  }

  onDialogClosed(changed: boolean) {
    this.selected = null;
    if (changed) this.loadBracket();
  }
}
