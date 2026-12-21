import { ChangeDetectorRef, Component, OnInit, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { UserService } from '../../User/user';
import { SeasonService } from '../../services/season.service';
import { BracketResponse, LeagueService, Match, apiError, hasResult, refresh } from '../../services/league.service';
import { MatchDialogComponent } from '../match-dialog/match-dialog.component';

/** Playoff bracket. Admins generate or reseed it; in seeding-select mode, seeds pick round-1 opponents. */
@Component({
  selector: 'app-playoffs',
  standalone: true,
  imports: [FormsModule, MatchDialogComponent],
  templateUrl: './playoffs.component.html',
  styleUrls: ['../league.css', './playoffs.component.css']
})
export class PlayoffsComponent implements OnInit {
  private cdr = inject(ChangeDetectorRef);
  season = '';
  bracket: BracketResponse | null = null;
  loading = true;
  error = '';
  actionError = '';
  warning = '';

  // Admin form
  players = 4;
  /** Best-of for each round, first round first. Resized when the team count changes. */
  bestOf: number[] = [3, 3];
  seedingMode: 'locked' | 'select' = 'locked';
  busy = false;

  selected: Match | null = null;

  constructor(
    private league: LeagueService,
    private seasonService: SeasonService,
    public user: UserService
  ) {}

  async ngOnInit() {
    this.season = this.seasonService.active;
    await this.user.ensureLoaded();
    this.load();
  }

  load() {
    this.loading = true;
    this.league.getBracket(this.season).pipe(refresh(this.cdr)).subscribe({
      next: res => {
        this.bracket = res;
        if (res.seeds.length) {
          this.players = res.seeds.length;
          this.bestOf = [...res.best_of_rounds];
          this.seedingMode = res.seeding_mode;
        }
        this.syncRounds();
        this.loading = false;
      },
      error: err => {
        this.error = apiError(err);
        this.loading = false;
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
      next: () => this.load(),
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
      next: res => { this.busy = false; this.warning = res?.warning || ''; this.load(); },
      error: err => { this.busy = false; this.actionError = apiError(err); }
    });
  }

  reseed() {
    this.busy = true;
    this.actionError = '';
    this.league.reseedPlayoffs(this.season).pipe(refresh(this.cdr)).subscribe({
      next: res => { this.busy = false; this.warning = res?.warning || ''; this.load(); },
      error: err => { this.busy = false; this.actionError = apiError(err); }
    });
  }

  open(m: Match) {
    this.selected = m;
  }

  onDialogClosed(changed: boolean) {
    this.selected = null;
    if (changed) this.load();
  }
}
