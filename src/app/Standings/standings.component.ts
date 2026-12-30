import { ChangeDetectorRef, Component, OnDestroy, DestroyRef, OnInit, inject, NgZone } from '@angular/core';
import { DecimalPipe } from '@angular/common';
import { UserService } from '../User/user';
import { SeasonService } from '../services/season.service';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { TeamService } from '../Draft/Team/team.service';
import {
  BracketResponse, LeagueService, Match, SeasonSettings, StandingRow, apiError, formatRange, hasResult,
  refresh
} from '../services/league.service';
import { MatchDialogComponent } from '../Schedule/match-dialog.component';

/**
 * Standings with the season's tiebreaker rules, and the playoff bracket (in seeding-select mode, seeds pick
 * round-1 opponents; an admin can pick for that seed). The rules, draws, bracket and dates are set on the Admin page.
 */
@Component({
  selector: 'app-standings',
  standalone: true,
  imports: [DecimalPipe, MatchDialogComponent],
  templateUrl: './standings.component.html',
  styleUrls: ['./standings.component.css']
})
export class StandingsComponent implements OnInit {
  private cdr = inject(ChangeDetectorRef);
  private destroyRef = inject(DestroyRef);
  season = '';
  rows: StandingRow[] = [];
  settings: SeasonSettings | null = null;
  loading = true;
  error = '';

  // Playoff bracket
  bracket: BracketResponse | null = null;
  bracketLoading = true;
  bracketError = '';
  actionError = '';
  selected: Match | null = null;

  readonly formatRange = formatRange;

  constructor(
    private league: LeagueService,
    private seasonService: SeasonService,
    public user: UserService,
    private ngZone: NgZone,
    private teamService: TeamService,
  ) {}

  ngOnInit() {
    this.season = this.seasonService.active;
    this.load();
    this.loadBracket();

    this.teamService.draftUpdates$
    .pipe(takeUntilDestroyed(this.destroyRef))
    .subscribe(update => {

      console.log('WebSocket update received:', update);
      console.log('Inside Angular zone:', NgZone.isInAngularZone());

      switch (update.action) {

        case 'pokemon_drafted':
        case 'pokemon_removed':

          this.ngZone.run(() => {
            console.log('Refreshing draft inside Angular zone');
            this.load();
            this.loadBracket();
          });

        break;

    }

    });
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
    });
  }

  label(key: string): string {
    return this.settings?.tiebreaker_labels[key] ?? key;
  }

  /** "Separated by X" note, shown only between teams with the same record. */
  note(i: number): string | null {
    const r = this.rows[i];
    const next = this.rows[i + 1];
    if (!next || !r.separated_by || r.separated_by === 'win_pct') return null;
    return `Ahead of ${next.team_name} on ${r.separated_by_label}`;
  }

  // ---- playoff bracket ----

  loadBracket() {
    this.bracketLoading = true;
    this.league.getBracket(this.season).pipe(refresh(this.cdr)).subscribe({
      next: res => {
        this.bracket = res;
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

  /** Is it the logged-in coach's turn to pick? (Admins can pick for the seed whose turn it is.) */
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
    return b ? b.unpaired.filter(u => !(u.seed === b.picker_seed && u.discord_id)) : [];
  }

  /** Is the logged-in user the seed whose turn it is? */
  get isPicker(): boolean {
    const b = this.bracket;
    return !!b && b.picker_seed != null && b.seeds[b.picker_seed - 1]?.discord_id === this.user.discordId;
  }

  /** The round the picks are for, e.g. "Semifinals". */
  get pickRoundName(): string {
    const r = this.bracket?.pick_round ?? 1;
    return this.bracket?.round_dates[r - 1]?.name ?? 'first round';
  }

  pick(seed: number, label: string) {
    if (!confirm(`${this.pickerName} picks ${label}?`)) return;
    this.actionError = '';
    this.league.pickOpponent(this.season, seed).pipe(refresh(this.cdr)).subscribe({
      next: () => this.loadBracket(),
      error: err => this.actionError = apiError(err)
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
