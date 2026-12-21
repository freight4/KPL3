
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
  private socket!: WebSocket;

  // Emits incoming draft updates to Angular components
  private draftUpdatesSubject = new Subject<DraftUpdate>();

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
