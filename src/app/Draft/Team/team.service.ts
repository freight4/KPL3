
import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, Subject } from 'rxjs';
import { OnTheClock, SeasonState } from '../../Free_Agency/free-agency.service';
import { SeasonService } from '../../services/season.service';
import { environment } from '../../environments/environments';

export interface BoardPick {
  pick_number: number;
  round: number;
  team_id: number;
  team_name: string | null;
  /** The Pokemon originally drafted in this slot. */
  drafted_pokemon_id: string | null;
  /** The Pokemon in this slot now, after swaps and trades. */
  current_pokemon_id: string | null;
  swapped: boolean;
  picked_at: string | null;
}

export interface BoardTeam {
  team_id: number;
  team_name: string | null;
  discord_id: string;
  role: string;
  roster: string[];
}

export interface DraftBoard extends SeasonState {
  season: string;
  on_the_clock: OnTheClock | null;
  draft_order: { team_id: number; team_name: string | null }[];
  picks: BoardPick[];
  teams: BoardTeam[];
}

export interface DraftUpdate {
  action: 'pokemon_drafted' | 'pokemon_removed';
  discord_id: string;
  team_name: string;
  draft_season: string;
  pokemon_id: string;
}

@Injectable({
  providedIn: 'root'
})
export class TeamService {

  //private apiUrl = 'http://localhost:8000';
  private apiUrl = environment.apiUrl;
  private socket!: WebSocket;

  // Emits incoming draft updates to Angular components
  private draftUpdatesSubject = new Subject<DraftUpdate>();

  draftUpdates$ = this.draftUpdatesSubject.asObservable();

  constructor(private http: HttpClient, private season: SeasonService) {}

  // =====================================
  // REST API CALLS
  // =====================================

  /** The draft order, every pick slot (current after swaps and trades), whose turn it is, and each roster. */
  getBoard(): Observable<DraftBoard> {
    return this.http.get<DraftBoard>(
      `${this.apiUrl}/draft/board?season=${this.season.active}`,
      { withCredentials: true }
    );
  }

  /** Admin: save the round-1 order (allowed until the draft starts). */
  setDraftOrder(teamIds: number[]): Observable<DraftBoard> {
    return this.http.post<DraftBoard>(
      `${this.apiUrl}/draft/order`,
      { season: this.season.active, team_ids: teamIds },
      { withCredentials: true }
    );
  }

  /** Pick for the team on the clock. teamId: admins only. */
  saveDraftPick(pokemonId: string, teamId?: number | null): Observable<any> {
    return this.http.post(
      `${this.apiUrl}/draft/pick`,
      { pokemon_id: pokemonId, draft_season: this.season.active, team_id: teamId ?? null },
      { withCredentials: true }
    );
  }

  /** Admin: open picking now (needs a saved order). */
  startDraft(): Observable<DraftBoard> {
    return this.http.post<DraftBoard>(
      `${this.apiUrl}/draft/start`,
      { season: this.season.active },
      { withCredentials: true }
    );
  }

  /** Admin: delete the season's rosters, roster changes and trades, and clear the draft order. */
  resetDraft(confirm: string): Observable<DraftBoard & { deleted: Record<string, number> }> {
    return this.http.post<DraftBoard & { deleted: Record<string, number> }>(
      `${this.apiUrl}/draft/reset`,
      { season: this.season.active, confirm },
      { withCredentials: true }
    );
  }

  /** Admin: take back the most recent pick. */
  undoLastPick(): Observable<DraftBoard> {
    return this.http.post<DraftBoard>(
      `${this.apiUrl}/draft/undo`,
      { season: this.season.active },
      { withCredentials: true }
    );
  }


 // =====================================
// WEBSOCKET CONNECTION
// =====================================

connectToDraft(): void {

  console.log('\n========== WEBSOCKET CONNECTION ==========');

  // Prevent duplicate connections
  if (
    this.socket &&
    (this.socket.readyState === WebSocket.OPEN ||
     this.socket.readyState === WebSocket.CONNECTING)
  ) {
    console.log('⚠️ WebSocket already connected or connecting.');
    console.log('Current readyState:', this.socket.readyState);
    return;
  }

  console.log('Connecting to FastAPI WebSocket...');

  this.socket = new WebSocket(
  `${this.apiUrl.replace(/^http/, 'ws')}/ws/draft`
  );

  // Connection established
  this.socket.onopen = () => {

  
    console.log('🟢 WebSocket successfully connected!');
    console.log('WebSocket URL:', this.socket.url);
    console.log('Ready State:', this.socket.readyState);

  };

  // Receive updates from FastAPI
  this.socket.onmessage = (event) => {

    console.log('\n========== WEBSOCKET MESSAGE ==========');
    console.log('Raw message received:', event.data);

    try {

      const data: DraftUpdate = JSON.parse(event.data);

      console.log('Parsed update:', data);
      console.log('Action:', data.action);
      console.log('Team:', data.team_name);
      console.log('Pokemon ID:', data.pokemon_id);
      console.log('Discord ID:', data.discord_id);

      // Send update to Draft component
      this.draftUpdatesSubject.next(data);

      console.log('Update successfully passed to Draft component.');

    } catch (error) {

      console.error('❌ Failed to parse WebSocket message:', error);

    }

    console.log('=======================================\n');

  };

  // Connection error
  this.socket.onerror = (error) => {

    console.error('🔴 WebSocket connection error:', error);
    console.error('Ready State:', this.socket.readyState);

  };

  // Connection closed
  this.socket.onclose = (event) => {

    console.log('🔴 WebSocket disconnected.');
    console.log('Close Code:', event.code);
    console.log('Close Reason:', event.reason);
    console.log('Clean Disconnect:', event.wasClean);

  };

}


// =====================================
// CLOSE WEBSOCKET CONNECTION
// =====================================

disconnectFromDraft(): void {

  if (this.socket) {

    console.log('Closing WebSocket connection...');

    this.socket.close();

  } else {

    console.log('No active WebSocket connection to close.');

  }

}

}
