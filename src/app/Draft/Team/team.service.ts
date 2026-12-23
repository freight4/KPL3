
import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable, Subject } from 'rxjs';
import { Pokemon } from '../../classes/Pokemon';
import { Team } from './team.model';
import { SeasonService } from '../../services/season.service';
import { environment } from '../../environments/environments';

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
  private socket: WebSocket | null = null;

  // Emits incoming draft updates to Angular components
  private draftUpdatesSubject = new Subject<DraftUpdate>();
  private reconnectAttempts = 0;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private shouldReconnect = false;
  draftUpdates$ = this.draftUpdatesSubject.asObservable();

  constructor(private http: HttpClient, private season: SeasonService) {}

  // =====================================
  // REST API CALLS
  // =====================================

  getTeams(): Observable<{ teams: { name: string }[] }> {
    return this.http.get<{ teams: { name: string }[] }>(
      `${this.apiUrl}/teams`,
      { withCredentials: true }
    );
  }

  saveDraftPick(pokemonId: string): Observable<any> {
    return this.http.post(
      `${this.apiUrl}/draft/pick`,
      { pokemon_id: pokemonId, draft_season: this.season.active },
      { withCredentials: true }
    );
  }

  deleteDraftPick(pokemonId: string): Observable<any> {
    return this.http.post(
      `${this.apiUrl}/draft/delete_pick`,
      { pokemon_id: pokemonId, draft_season: this.season.active },
      { withCredentials: true }
    );
  }

  getDraftedTeams(): Observable<any> {
  return this.http.get(
    `${this.apiUrl}/draft/teams?season=${this.season.active}`,
    { withCredentials: true }
  );
}


 // =====================================
// WEBSOCKET CONNECTION
// =====================================

connectToDraft(): void {

  console.log('Connecting to FastAPI WebSocket...');

  this.shouldReconnect = true;

  if (
    this.socket &&
    (this.socket.readyState === WebSocket.OPEN ||
     this.socket.readyState === WebSocket.CONNECTING)
  ) {
    console.log('WebSocket already connected or connecting.');
    return;
  }

  const wsUrl = `${this.apiUrl.replace(/^http/, 'ws')}/ws/draft`;

  const socket = new WebSocket(wsUrl);
  this.socket = socket;

  socket.onopen = () => {

    console.log('🟢 WebSocket successfully connected!');
    console.log('WebSocket URL:', this.socket?.url);

    this.reconnectAttempts = 0;

    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }

  };

  socket.onmessage = (event) => {

    try {

      const data: DraftUpdate = JSON.parse(event.data);

      console.log('WebSocket update received:', data);

      this.draftUpdatesSubject.next(data);

    } catch (error) {

      console.error('Failed to parse WebSocket message:', error);

    }

  };

  socket.onerror = (error) => {
    console.error('WebSocket connection error:', error);
  };

  socket.onclose = (event) => {

    console.log('WebSocket disconnected:', event.code, event.reason);

    if (this.socket === socket && this.shouldReconnect) {
      this.scheduleReconnect();
    }

  };

}

private scheduleReconnect(): void {

  if (!this.shouldReconnect || this.reconnectTimer) {
    return;
  }

  this.reconnectAttempts++;

  const delay = Math.min(
    1000 * Math.pow(2, this.reconnectAttempts - 1),
    30000
  );

  console.log(`Reconnecting in ${delay / 1000} seconds...`);

  this.reconnectTimer = setTimeout(() => {

    this.reconnectTimer = null;
    this.connectToDraft();

  }, delay);

}

disconnectFromDraft(): void {

  this.shouldReconnect = false;

  if (this.reconnectTimer) {
    clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
  }

  if (this.socket) {
    this.socket.close();
    this.socket = null;
  }

}

}
