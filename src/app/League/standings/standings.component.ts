import { ChangeDetectorRef, Component, OnInit, inject } from '@angular/core';
import { DecimalPipe } from '@angular/common';
import { UserService } from '../../User/user';
import { SeasonService } from '../../services/season.service';
import { PlayoffsComponent } from '../playoffs/playoffs.component';
import { LeagueService, SeasonSettings, StandingRow, apiError, refresh } from '../../services/league.service';

/** Standings with the season's tiebreaker rules; admins edit the rules and run live draws. */
@Component({
  selector: 'app-standings',
  standalone: true,
  imports: [DecimalPipe, PlayoffsComponent],
  templateUrl: './standings.component.html',
  styleUrls: ['../league.css']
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
}
