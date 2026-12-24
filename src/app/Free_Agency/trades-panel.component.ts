import { ChangeDetectorRef, Component, EventEmitter, Input, OnChanges, Output, inject } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Pokemon } from '../classes/Pokemon';
import { apiError, refresh } from '../services/league.service';
import { FaTeam, FreeAgencyService, Phase, Trade } from './free-agency.service';

/**
 * Trades for one team: propose (same number of Pokemon each way), and accept, reject or cancel pending trades.
 * Accepting runs the trade as one transaction on the server, which checks both rosters against the rules.
 * Self-contained so it can move to the team roster page later.
 */
@Component({
  selector: 'app-trades-panel',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './trades-panel.component.html'
})
export class TradesPanelComponent implements OnChanges {
  private cdr = inject(ChangeDetectorRef);

  @Input({ required: true }) season!: string;
  @Input({ required: true }) phase!: Phase;
  @Input({ required: true }) teams: FaTeam[] = [];
  /** The team the trades are for (the user's own, or the one an admin is acting for). */
  @Input({ required: true }) myTeamId!: number;
  /** An admin acting for another team: proposals are sent on that team's behalf. */
  @Input() actingAsAdmin = false;
  @Input({ required: true }) pokemonById = new Map<string, Pokemon>();
  @Input() points: Record<string, number> = {};
  /** Emits after a trade is accepted, so the page reloads rosters. */
  @Output() changed = new EventEmitter<void>();

  trades: Trade[] = [];
  partnerId: number | null = null;
  give = new Set<string>();
  take = new Set<string>();
  busy = false;
  error = '';
  notice = '';

  constructor(private fa: FreeAgencyService) {}

  ngOnChanges(): void {
    this.load();
  }

  load(): void {
    this.fa.getTrades(this.season).pipe(refresh(this.cdr)).subscribe({
      // Admins get every trade from the API; show the ones of the team this panel is for, as its coach sees them
      next: res => this.trades = res.trades.filter(t => t.proposer_team_id === this.myTeamId || t.recipient_team_id === this.myTeamId),
      error: err => this.error = apiError(err)
    });
  }

  get myTeam(): FaTeam | undefined {
    return this.teams.find(t => t.team_id === this.myTeamId);
  }

  get partners(): FaTeam[] {
    return this.teams.filter(t => t.team_id !== this.myTeamId);
  }

  get partner(): FaTeam | undefined {
    return this.teams.find(t => t.team_id === this.partnerId);
  }

  roster(team: FaTeam | undefined): Pokemon[] {
    return (team?.roster ?? []).map(id => this.pokemonById.get(id)).filter((p): p is Pokemon => !!p);
  }

  name(id: string): string {
    return this.pokemonById.get(id)?.name ?? id;
  }

  toggle(set: Set<string>, id: string): void {
    set.has(id) ? set.delete(id) : set.add(id);
  }

  sum(ids: Iterable<string>): number {
    let total = 0;
    for (const id of ids) total += this.points[id] ?? 0;
    return total;
  }

  get canPropose(): boolean {
    return this.phase === 'free_agency' && !!this.partner && this.give.size > 0 && this.give.size === this.take.size;
  }

  choosePartner(): void {
    this.take = new Set();
  }

  propose(): void {
    if (!this.canPropose || this.busy) return;
    this.busy = true;
    this.fa.proposeTrade({
      season: this.season,
      recipient_team_id: this.partnerId!,
      proposer_gives: [...this.give],
      recipient_gives: [...this.take],
      team_id: this.actingAsAdmin ? this.myTeamId : null
    }).pipe(refresh(this.cdr)).subscribe({
      next: () => {
        this.busy = false;
        this.error = '';
        this.notice = `Trade offered to ${this.partner?.team_name}.`;
        this.give = new Set();
        this.take = new Set();
        this.load();
      },
      error: err => {
        this.busy = false;
        this.error = apiError(err);
      }
    });
  }

  incoming(t: Trade): boolean {
    return t.recipient_team_id === this.myTeamId;
  }

  outgoing(t: Trade): boolean {
    return t.proposer_team_id === this.myTeamId;
  }

  resolve(t: Trade, action: 'accept' | 'reject' | 'cancel'): void {
    if (this.busy) return;
    this.busy = true;
    this.fa.resolveTrade(t.trade_id, action).pipe(refresh(this.cdr)).subscribe({
      next: () => {
        this.busy = false;
        this.error = '';
        this.notice = action === 'accept' ? 'Trade accepted: the rosters are updated.' : `Trade ${action === 'reject' ? 'rejected' : 'cancelled'}.`;
        this.load();
        if (action === 'accept') this.changed.emit();
      },
      error: err => {
        this.busy = false;
        this.error = apiError(err);
        this.load();   // it may have been invalidated
        this.changed.emit();
      }
    });
  }
}
