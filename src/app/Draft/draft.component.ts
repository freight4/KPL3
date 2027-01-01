import { ChangeDetectorRef, Component, OnDestroy, DestroyRef, OnInit, inject, NgZone } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { interval, Subscription } from 'rxjs';
import { PokedexService } from '../services/pokedex.service';
import { SeasonService } from '../services/season.service';
import { Pokemon } from '../classes/Pokemon';
import { TeamService, DraftBoard, BoardPick, BoardTeam } from './Team/team.service';
import { UserService } from '../User/user';
import { apiError, formatDateTime, refresh } from '../services/league.service';
import { expandedTiers, filterTier, getTiers } from '../services/pokemon-search';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import {
  FaSettings,
  FreeAgencyService,
  PHASE_LABELS,
  pokemonPoints,
  rosterProblems
} from '../Free_Agency/free-agency.service';

/**
 * The draft: the snake board (every pick slot, whose turn it is, and the Pokemon in each slot now, after swaps and
 * trades), then the search to pick from. The team on the clock swaps earlier picks on the Free Agents tab.
 * Turns, rules and the board all come from the server (Draft/draft_api.py, transactions.py).
 * Everyone sees the draft's scheduled and official times and the Start draft button; only an admin can press it.
 * Admins can also pick or swap for whichever team is on the clock. The draft order, undo and reset are on the
 * Admin page.
 */
@Component({
  selector: 'app-draft',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './draft.component.html',
  styleUrl: './draft.component.css'
})
export class DraftComponent implements OnInit, OnDestroy {
  private cdr = inject(ChangeDetectorRef);
  private destroyRef = inject(DestroyRef);
  private pollSubscription?: Subscription;
  private updatesSubscription?: Subscription;
  
  pokemonPool: Pokemon[] = [];
  private byId = new Map<string, Pokemon>();
  board: DraftBoard | null = null;
  settings: FaSettings | null = null;

  loading = true;
  error: string | null = null;
  actionError = '';
  notice = '';
  busy = false;

  // Search
  searchTerm = '';
  tierExpanded: Record<string, boolean> = {};

  readonly phaseLabels = PHASE_LABELS;
  readonly formatDateTime = formatDateTime;

  constructor(
    private teamService: TeamService,
    private faService: FreeAgencyService,
    private pokedexService: PokedexService,
    private seasonService: SeasonService,
    public userService: UserService,
    private ngZone: NgZone
  ) {}

  ngOnInit(): void {
    // Live updates over the existing WebSocket, plus polling until the board is pushed by socket
    this.teamService.connectToDraft();
    this.updatesSubscription = this.teamService.draftUpdates$.subscribe(() => this.loadBoard());

    this.loadSettings();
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
            this.loadBoard();
            this.loadSettings();
          });

        break;

    }

    });
    this.pokedexService.loadPokedex().pipe(refresh(this.cdr)).subscribe({
      next: pokedex => {
        this.pokemonPool = pokedex.pokemons;
        this.byId = new Map(this.pokemonPool.map(p => [p.id, p]));
        this.loading = false;
        this.loadBoard();
        this.pollSubscription = interval(10000).subscribe(() => this.loadBoard());
      },
      error: err => {
        this.error = err.message || 'Failed to load Pokemon data';
        this.loading = false;
      }
    });
  }

  ngOnDestroy(): void {
    this.pollSubscription?.unsubscribe();
    this.updatesSubscription?.unsubscribe();
    this.teamService.disconnectFromDraft();
  }

  get season(): string {
    return this.seasonService.active;
  }

  loadSettings(): void {
    this.faService.getSettings(this.season).pipe(refresh(this.cdr)).subscribe({
      next: s => {
        this.settings = s;
      },
      error: err => this.actionError = apiError(err)
    });
  }

  loadBoard(): void {
    this.teamService.getBoard().pipe(refresh(this.cdr)).subscribe({
      next: board => this.setBoard(board),
      error: err => this.actionError = apiError(err)
    });
  }

  private setBoard(board: DraftBoard): void {
    const phaseChanged = this.board?.phase !== board.phase;
    this.board = board;
    if (phaseChanged) {
      // Draft end changes the phase: reload the rules (draft_ended_at, grace period)
      this.loadSettings();
    }
  }

  // ------------------------------------------------------------------------------------------------
  // Whose turn, and what the user may do

  get myTeam(): BoardTeam | null {
    return this.board?.teams.find(t => t.discord_id === this.userService.discordId) ?? null;
  }

  get clockTeam(): BoardTeam | null {
    const clock = this.board?.on_the_clock;
    return clock ? this.board!.teams.find(t => t.team_id === clock.team_id) ?? null : null;
  }

  get isMyTurn(): boolean {
    return !!this.clockTeam && this.clockTeam.team_id === this.myTeam?.team_id;
  }

  /** The user picks for the team on the clock: their own, or any team if they're an admin. */
  get canAct(): boolean {
    return this.board?.phase === 'draft' && !!this.clockTeam && (this.isMyTurn || this.userService.isAdmin);
  }

  /** An admin acting for the team on the clock, which isn't their own. */
  get actingForOther(): boolean {
    return this.canAct && !this.isMyTurn;
  }

  // ------------------------------------------------------------------------------------------------
  // Start draft: shown to everyone, pressed by an admin

  get canStart(): boolean {
    return !!this.board && this.board.phase === 'pre_draft' && !!this.board.draft_order.length
      && this.board.picks_made === 0;
  }

  startDraft(): void {
    if (!this.userService.isAdmin || !this.canStart || this.busy) return;
    if (!confirm('Start the draft now? Picking opens and the draft order is fixed.')) return;
    this.busy = true;
    this.teamService.startDraft().pipe(refresh(this.cdr)).subscribe({
      next: board => {
        this.busy = false;
        this.actionError = '';
        this.notice = 'The draft has started.';
        this.setBoard(board);
        this.loadSettings();
      },
      error: err => {
        this.busy = false;
        this.actionError = apiError(err);
      }
    });
  }

  /** The roster of the team the user is acting for (the team on the clock). */
  get myRoster(): Pokemon[] {
    return this.rosterOf(this.clockTeam);
  }

  rosterOf(team: BoardTeam | null): Pokemon[] {
    return (team?.roster ?? []).map(id => this.byId.get(id)).filter((p): p is Pokemon => !!p);
  }

  isDrafted(p: Pokemon): boolean {
    return !!this.board?.teams.some(t => t.roster.includes(p.id));
  }

  points(p: Pokemon): number {
    return this.settings ? pokemonPoints(p, this.settings.cost_field) : p.cost;
  }

  teamPoints(team: BoardTeam): number {
    return this.rosterOf(team).reduce((sum, p) => sum + this.points(p), 0);
  }

  teamPointsById(teamId: number): number {
    const team = this.board?.teams.find(t => t.team_id === teamId);
    return team ? this.teamPoints(team) : 0;
  }

  pokemon(id: string | null): Pokemon | undefined {
    return id ? this.byId.get(id) : undefined;
  }

  // ------------------------------------------------------------------------------------------------
  // Search

  getTiers(): string[] {
    return getTiers(this.pokemonPool);
  }

  getFilteredPokemonByTier(tier: string): Pokemon[] {
    return filterTier(this.pokemonPool, tier, this.searchTerm);
  }

  toggleTier(tier: string): void {
    this.tierExpanded[tier] = !this.tierExpanded[tier];
  }

  onSearchChange(): void {
    this.tierExpanded = expandedTiers(this.pokemonPool, this.searchTerm);
  }

  // ------------------------------------------------------------------------------------------------
  // Pick and swap

  private check(roster: Pokemon[]): boolean {
    const problems = this.settings ? rosterProblems(roster, this.settings) : [];
    this.actionError = problems.join(' ');
    return !problems.length;
  }

  draftPokemon(p: Pokemon): void {
    const team = this.clockTeam;
    if (!this.canAct || !team || this.isDrafted(p) || this.busy) return;
    if (!this.check([...this.myRoster, p])) return;

    this.busy = true;
    this.notice = '';
    const teamId = this.actingForOther ? team.team_id : null;
    this.teamService.saveDraftPick(p.id, teamId).pipe(refresh(this.cdr)).subscribe({
      next: res => {
        this.busy = false;
        this.actionError = '';
        this.notice = `${team.team_name} drafted ${p.name}.` + (res.draft_complete ? ' The draft is complete.' : '');
        this.loadBoard();
      },
      error: err => {
        this.busy = false;
        this.actionError = apiError(err);
      }
    });
  }

  // ------------------------------------------------------------------------------------------------
  // Board: rounds by teams, in round-1 order

  /** The columns of the board: the teams in round-1 order. */
  get boardTeams(): { team_id: number; team_name: string | null }[] {
    return this.board?.draft_order ?? [];
  }

  get rounds(): number[] {
    const n = this.settings?.max_roster_size ?? 8;
    return Array.from({ length: n }, (_, i) => i + 1);
  }

  /** The pick number of a team's slot in a round (snake order). */
  pickNumber(round: number, column: number): number {
    const n = this.boardTeams.length;
    const position = round % 2 === 1 ? column : n - 1 - column;
    return (round - 1) * n + position + 1;
  }

  slot(round: number, column: number): BoardPick | undefined {
    const number = this.pickNumber(round, column);
    return this.board?.picks.find(s => s.pick_number === number);
  }

  isOnClock(round: number, column: number): boolean {
    return this.board?.on_the_clock?.pick_number === this.pickNumber(round, column);
  }

  // ------------------------------------------------------------------------------------------------
  // CSV export: every roster, then the undrafted Pokemon

  exportDraftResults(): void {
    if (!this.board) return;
    const rows: Record<string, string | number>[] = [];
    for (const team of this.board.teams) {
      for (const p of this.rosterOf(team)) {
        rows.push({ TeamName: team.team_name ?? '', Name: p.name, Tier: p.tier, Num: p.num, Forme: p.forme ?? '', Points: this.points(p) });
      }
    }
    for (const p of this.pokemonPool.filter(p => !this.isDrafted(p))) {
      rows.push({ TeamName: 'Null', Name: p.name, Tier: p.tier, Num: p.num, Forme: p.forme ?? '', Points: this.points(p) });
    }
    this.downloadCSV(this.convertToCSV(rows), 'draftedResults.csv');
  }

  private convertToCSV(data: Record<string, string | number>[]): string {
    if (!data.length) return '';
    const headers = Object.keys(data[0]);
    const escape = (value: unknown) => {
      const text = ('' + value).replace(/"/g, '""');
      return text.includes(',') ? `"${text}"` : text;
    };
    return [headers.join(','), ...data.map(row => headers.map(h => escape(row[h])).join(','))].join('\n');
  }

  private downloadCSV(csv: string, filename: string): void {
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    link.style.visibility = 'hidden';
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }
}
