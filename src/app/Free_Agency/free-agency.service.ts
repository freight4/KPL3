import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, Subject } from 'rxjs';
import { environment } from '../environments/environments';
import { Pokemon } from '../classes/Pokemon';

export type Phase = 'pre_draft' | 'draft' | 'free_agency' | 'locked';

export interface TierLimit {
  tiers: string[];
  max: number;
}

export interface FreeAgentUpdate {
  action: 'pokemon_traded' ;
  discord_id: string;
  team_name: string;
  draft_season: string;
  pokemon_id: string;
}

/** A season's roster rules (Season_Settings), checked by the server on every pick, swap and trade. */
export interface RosterRules {
  max_roster_size: number;
  roster_points: number | null;
  cost_field: 'tier_cost' | 'tier_cost_custom' | 'cost';
  tier_limits: TierLimit[];
  captain_type: string | null;
  min_captains: number;
  // Draft times: ISO date-times with the league's offset, or null (TBD / not yet)
  /** Planned start and end, shown to coaches. */
  draft_scheduled_start: string | null;
  draft_scheduled_end: string | null;
  draft_order: number[] | null;
  /** Official start: an admin pressed Start draft (picking opens). */
  draft_started_at: string | null;
  /** Official end: the last pick (free agency opens). */
  draft_ended_at: string | null;
  fa_grace_days: number;
  max_roster_edits: number | null;
  roster_lock_date: string | null;
  locked: boolean;
}

export interface OnTheClock {
  pick_number: number;
  round: number;
  team_id: number;
  team_name?: string | null;
}

export interface SeasonState {
  phase: Phase;
  picks_made: number;
  total_picks: number;
  on_the_clock: OnTheClock | null;
  grace_ends_at: string | null;
  in_grace: boolean;
}

export interface FaSettings extends RosterRules, SeasonState {
  season: string;
  exists: boolean;
  cost_fields: string[];
  captain_types: string[];
}

export interface FaTeam {
  team_id: number;
  team_name: string | null;
  discord_id: string;
  discord_name: string;
  role: string;
  roster: string[];
  points: number;
  /** Swaps left after the grace period; null = no limit. */
  edits_left: number | null;
}

export interface FaStatus extends SeasonState {
  season: string;
  my_team_id: number | null;
  teams: FaTeam[];
  /** Points per pokemon_id under the season's cost_field. */
  points: Record<string, number>;
}

export interface Trade {
  trade_id: number;
  draft_season: string;
  proposer_team_id: number;
  recipient_team_id: number;
  proposer_team: string | null;
  recipient_team: string | null;
  proposer_gives: string[];
  recipient_gives: string[];
  status: 'pending' | 'accepted' | 'rejected' | 'cancelled' | 'invalidated';
  created_at: string | null;
  resolved_at: string | null;
}

export interface TransactionRow {
  row_id: number;
  transaction_id: number;
  trade_id: number | null;
  transaction_type: string;
  primary_team_id: number;
  primary_team: string | null;
  primary_pokemon_id: string;
  primary_pokemon: string | null;
  secondary_team_id: number | null;
  secondary_team: string | null;
  secondary_pokemon_id: string | null;
  secondary_pokemon: string | null;
  counts_against_limit: boolean;
  created_at: string | null;
  created_by: string | null;
}

export const PHASE_LABELS: Record<Phase, string> = {
  pre_draft: 'Before the draft',
  draft: 'Draft',
  free_agency: 'Free agency',
  locked: 'Rosters locked'
};

/** An ISO date-time as the value of an <input type="datetime-local"> (the viewer's local time). */
export function toLocalInput(iso: string | null): string {
  if (!iso) return '';
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** A Pokemon's points under the season's cost_field (the server uses the same columns). */
export function pokemonPoints(p: Pokemon, costField: RosterRules['cost_field']): number {
  if (costField === 'tier_cost_custom') return p.tierCostCustom ?? p.tierCost;
  if (costField === 'cost') return p.cost;
  return p.tierCost;
}

/**
 * Quick check of a roster against the rules, for the page (size, tier limits, point cap, captains once full).
 * The server checks everything again, including whether an unfinished roster can still be completed.
 */
export function rosterProblems(roster: Pokemon[], rules: RosterRules): string[] {
  const problems: string[] = [];
  if (roster.length > rules.max_roster_size) {
    problems.push(`${roster.length} Pokémon; the limit is ${rules.max_roster_size}.`);
  }
  for (const lim of rules.tier_limits) {
    const n = roster.filter(p => lim.tiers.includes(p.tier)).length;
    if (n > lim.max) problems.push(`${n} from ${lim.tiers.join('/')}; the limit is ${lim.max}.`);
  }
  const total = roster.reduce((sum, p) => sum + pokemonPoints(p, rules.cost_field), 0);
  if (rules.roster_points !== null && total > rules.roster_points) {
    problems.push(`${total} points; the cap is ${rules.roster_points}.`);
  }
  if (rules.captain_type === 'mega' && roster.length >= rules.max_roster_size) {
    const captains = roster.filter(p => p.isMega).length;
    if (captains < rules.min_captains) problems.push(`Needs at least ${rules.min_captains} mega captain(s).`);
  }
  return problems;
}

export interface FreeAgentUpdate {
  action: 'pokemon_traded';
  discord_id: string;
  team_name: string;
  draft_season: string;
  pokemon_id: string;
}
/** Calls to the Free Agents API (Free_Agency/free_agency_api.py). */
@Injectable({
  providedIn: 'root'
})
export class FreeAgencyService {
  private api = environment.apiUrl;
  private opts = { withCredentials: true };
  private freeAgentUpdatesSubject = new Subject<FreeAgentUpdate>();
  
  freeAgentUpdates$ = this.freeAgentUpdatesSubject.asObservable();
  constructor(private http: HttpClient) {}

  getSettings(season: string): Observable<FaSettings> {
    return this.http.get<FaSettings>(`${this.api}/fa/settings?season=${season}`, this.opts);
  }

  updateSettings(season: string, body: Partial<RosterRules>): Observable<FaSettings> {
    return this.http.put<FaSettings>(`${this.api}/fa/settings`, { season, ...body }, this.opts);
  }

  getStatus(season: string): Observable<FaStatus> {
    return this.http.get<FaStatus>(`${this.api}/fa/status?season=${season}`, this.opts);
  }

  /** Drop/add pairs as one transaction. Also the Draft page's on-the-clock swap. teamId: admins only. */
  swap(season: string, swaps: { drop_id: string; add_id: string }[], teamId?: number | null): Observable<any> {
    return this.http.post(`${this.api}/fa/swap`, { season, swaps, team_id: teamId ?? null }, this.opts);
  }

  getTrades(season: string): Observable<{ trades: Trade[] }> {
    return this.http.get<{ trades: Trade[] }>(`${this.api}/fa/trades?season=${season}`, this.opts);
  }

  proposeTrade(body: {
    season: string;
    recipient_team_id: number;
    proposer_gives: string[];
    recipient_gives: string[];
    team_id?: number | null;
  }): Observable<Trade> {
    return this.http.post<Trade>(`${this.api}/fa/trades`, body, this.opts);
  }

  resolveTrade(tradeId: number, action: 'accept' | 'reject' | 'cancel'): Observable<Trade> {
    return this.http.post<Trade>(`${this.api}/fa/trades/${tradeId}/${action}`, {}, this.opts);
  }

  getTransactions(season: string, teamId?: number): Observable<{ transactions: TransactionRow[] }> {
    const team = teamId !== undefined ? `&team_id=${teamId}` : '';
    return this.http.get<{ transactions: TransactionRow[] }>(`${this.api}/fa/transactions?season=${season}${team}`, this.opts);
  }
}
