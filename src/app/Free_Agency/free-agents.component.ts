import { ChangeDetectorRef, Component, OnDestroy, DestroyRef, OnInit, inject, NgZone } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Pokemon } from '../classes/Pokemon';
import { PokedexService } from '../services/pokedex.service';
import { SeasonService } from '../services/season.service';
import { apiError, formatDateTime, formatDay, refresh } from '../services/league.service';
import { expandedTiers, filterTier, getTiers } from '../services/pokemon-search';
import { UserService } from '../User/user';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import {
  FaSettings,
  FaStatus,
  FaTeam,
  FreeAgencyService,
  PHASE_LABELS,
  TransactionRow,
  pokemonPoints,
  rosterProblems
} from './free-agency.service';
import { TradesPanelComponent } from './trades-panel.component';

/**
 * Free agency: sign free agents by dropping the same number of Pokemon (one or more pairs as one transaction).
 * During the draft the team on the clock swaps here too (free, and it keeps its turn),
 * trades (TradesPanelComponent), and the log of every roster change. The server checks the rules, the phase
 * and the edit limit (Free_Agency/free_agency_api.py, transactions.py), so nothing needs admin approval.
 * Admins can act for any team here ("Acting for"); the rules are edited on the Admin page.
 */
@Component({
  selector: 'app-free-agents',
  standalone: true,
  imports: [CommonModule, FormsModule, TradesPanelComponent],
  templateUrl: './free-agents.component.html'
})
export class FreeAgentsComponent implements OnInit {

  
  
  private cdr = inject(ChangeDetectorRef);
  private destroyRef = inject(DestroyRef);
  season = '';
  settings: FaSettings | null = null;
  status: FaStatus | null = null;
  transactions: TransactionRow[] = [];
  pokemonPool: Pokemon[] = [];
  private byId = new Map<string, Pokemon>();

  loading = true;
  error = '';
  actionError = '';
  notice = '';
  busy = false;

  // Swap cart: drops[i] is swapped for adds[i]
  drops: string[] = [];
  adds: string[] = [];

  /** Admins: the team they're acting for (default: their own). */
  actingTeamId: number | null = null;

  // Free-agent search
  searchTerm = '';
  tierExpanded: Record<string, boolean> = {};

  // Transaction log filter
  logTeamId: number | '' = '';

  readonly phaseLabels = PHASE_LABELS;
  readonly formatDateTime = formatDateTime;
  readonly formatDay = formatDay;

  constructor(
    private fa: FreeAgencyService,
    private pokedex: PokedexService,
    private seasonService: SeasonService,
    public user: UserService,
    private ngZone: NgZone
  ) {}

  ngOnInit(): void {
    this.season = this.seasonService.active;
    this.pokedex.loadPokemonList().pipe(refresh(this.cdr)).subscribe({
      next: list => {
        this.pokemonPool = list;
        this.byId = new Map(list.map(p => [p.id, p]));
        this.loading = false;
      },
      error: err => {
        this.error = apiError(err);
        this.loading = false;
      }
    });
    this.loadSettings();
    this.load();


    this.fa.freeAgentUpdates$
    .pipe(takeUntilDestroyed(this.destroyRef))
    .subscribe(update => {

      console.log('WebSocket update received:', update);
      console.log('Inside Angular zone:', NgZone.isInAngularZone());

      switch (update.action) {

        case 'pokemon_traded':
        

          this.ngZone.run(() => {
            console.log('Refreshing draft inside Angular zone');
            this.load();
          });

        break;

    }

    });
  }

  load(): void {
    this.fa.getStatus(this.season).pipe(refresh(this.cdr)).subscribe({
      next: status => {
        this.status = status;
        if (this.actingTeamId === null) this.actingTeamId = status.my_team_id;
        // Drop anything no longer on the roster
        const roster = this.actingTeam?.roster ?? [];
        this.drops = this.drops.filter(id => roster.includes(id));
        this.adds = this.adds.filter(id => !this.isOwned(id)).slice(0, this.drops.length);
      },
      error: err => this.error = apiError(err)
    });
    this.loadTransactions();
  }

  loadSettings(): void {
    this.fa.getSettings(this.season).pipe(refresh(this.cdr)).subscribe({
      next: s => {
        this.settings = s;
      },
      error: err => this.error = apiError(err)
    });
  }

  loadTransactions(): void {
    const team = this.logTeamId === '' ? undefined : this.logTeamId;
    this.fa.getTransactions(this.season, team).pipe(refresh(this.cdr)).subscribe({
      next: res => this.transactions = res.transactions,
      error: err => this.actionError = apiError(err)
    });
  }

  // ------------------------------------------------------------------------------------------------
  // Teams and rosters

  get teams(): FaTeam[] {
    return this.status?.teams ?? [];
  }


  get actingTeam(): FaTeam | null {
    return this.teams.find(t => t.team_id === this.actingTeamId) ?? null;
  }

  /** May the user make moves for the acting team? (Their own team, or any team as an admin.) */
  get canAct(): boolean {
    const team = this.actingTeam;
    return !!team && (this.user.isAdmin || team.discord_id === this.user.discordId);
  }

  /** Is the acting team on the clock in the draft? */
  get onTheClock(): boolean {
    return this.status?.phase === 'draft' && this.status.on_the_clock?.team_id === this.actingTeamId;
  }

  /** Swaps: any time in free agency, and during the draft while the team is on the clock (free; it keeps its turn). */
  get canSwap(): boolean {
    return this.canAct && (this.status?.phase === 'free_agency' || this.onTheClock);
  }

  roster(team: FaTeam | null): Pokemon[] {
    return (team?.roster ?? []).map(id => this.byId.get(id)).filter((p): p is Pokemon => !!p);
  }

  get pokemonMap(): Map<string, Pokemon> {
    return this.byId;
  }

  pokemon(id: string | null): Pokemon | undefined {
    return id ? this.byId.get(id) : undefined;
  }

  isOwned(id: string): boolean {
    return this.teams.some(t => t.roster.includes(id));
  }

  points(p: Pokemon): number {
    return this.status?.points[p.id] ?? (this.settings ? pokemonPoints(p, this.settings.cost_field) : p.cost);
  }

  total(list: Pokemon[]): number {
    return list.reduce((sum, p) => sum + this.points(p), 0);
  }

  // ------------------------------------------------------------------------------------------------
  // Swap cart

  toggleDrop(p: Pokemon): void {
    if (this.drops.includes(p.id)) {
      const i = this.drops.indexOf(p.id);
      this.drops = this.drops.filter(id => id !== p.id);
      this.adds = this.adds.filter((_, j) => j !== i);
    } else {
      this.drops = [...this.drops, p.id];
    }
    this.notice = '';
  }

  addFreeAgent(p: Pokemon): void {
    if (this.adds.includes(p.id) || this.adds.length >= this.drops.length) return;
    this.adds = [...this.adds, p.id];
    this.notice = '';
  }

  /** Take a signing out of the cart; its drop stays, waiting for another signing. */
  removeAdd(id: string): void {
    this.adds = this.adds.filter(a => a !== id);
  }

  clearCart(): void {
    this.drops = [];
    this.adds = [];
  }

  /** The acting team's roster if the cart goes through. */
  get rosterAfter(): Pokemon[] {
    const kept = this.roster(this.actingTeam).filter(p => !this.drops.includes(p.id));
    return [...kept, ...this.adds.map(id => this.byId.get(id)).filter((p): p is Pokemon => !!p)];
  }

  get cartProblems(): string[] {
    return this.settings && this.adds.length ? rosterProblems(this.rosterAfter, this.settings) : [];
  }

  /** Swaps this cart uses: one per pair, unless still in the grace period. */
  get cartEdits(): number {
    return this.status?.in_grace || this.status?.phase === 'draft' ? 0 : this.adds.length;
  }

  get cartReady(): boolean {
    return this.canSwap && this.adds.length > 0 && this.adds.length === this.drops.length && !this.cartProblems.length;
  }

  confirmSwap(): void {
    if (!this.cartReady || this.busy) return;
    const swaps = this.drops.map((drop_id, i) => ({ drop_id, add_id: this.adds[i] }));
    const teamId = this.actingTeamId === this.status?.my_team_id ? null : this.actingTeamId;
    this.busy = true;
    this.fa.swap(this.season, swaps, teamId).pipe(refresh(this.cdr)).subscribe({
      next: () => {
        this.busy = false;
        this.actionError = '';
        const names = swaps.map(s => `${this.pokemon(s.drop_id)?.name} → ${this.pokemon(s.add_id)?.name}`);
        this.notice = `Done: ${names.join(', ')}.`;
        this.clearCart();
        this.load();
      },
      error: err => {
        this.busy = false;
        this.actionError = apiError(err);
      }
    });
  }

  // ------------------------------------------------------------------------------------------------
  // Free-agent search (unowned Pokemon only)

  get freeAgents(): Pokemon[] {
    return this.pokemonPool.filter(p => !this.isOwned(p.id));
  }

  getTiers(): string[] {
    return getTiers(this.freeAgents);
  }

  freeAgentsInTier(tier: string): Pokemon[] {
    return filterTier(this.freeAgents, tier, this.searchTerm);
  }

  toggleTier(tier: string): void {
    this.tierExpanded[tier] = !this.tierExpanded[tier];
  }

  onSearchChange(): void {
    this.tierExpanded = expandedTiers(this.freeAgents, this.searchTerm);
  }

  // ------------------------------------------------------------------------------------------------
  // Labels

  editsLabel(team: FaTeam | null): string {
    if (!team) return '';
    if (team.edits_left === null) return 'No limit';
    return `${team.edits_left} of ${this.settings?.max_roster_edits} left`;
  }

  describe(t: TransactionRow): string {
    const gained = t.primary_pokemon ?? t.primary_pokemon_id;
    const gave = t.secondary_pokemon ?? t.secondary_pokemon_id;
    if (t.transaction_type === 'pick') return `${t.primary_team} drafted ${gained}`;
    if (t.transaction_type === 'swap') return `${t.primary_team} dropped ${gave}, signed ${gained}`;
    if (t.transaction_type === 'trade') return `${t.primary_team} traded ${gave} to ${t.secondary_team} for ${gained}`;
    return `${t.transaction_type}: ${t.primary_team} ${gained}`;
  }
}
