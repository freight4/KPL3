
import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';

@Injectable({
  providedIn: 'root'
})
export class UserService {

  teamName = '';
  discordName = '';
  role = '';

  private API_URL = 'http://localhost:8000';

  constructor(private http: HttpClient) {}

  // Guest Login
  setGuest() {
    this.teamName = 'Guest';
    this.discordName = 'Guest';
    this.role = 'Guest'
  }

  // Store Discord Information
  setDiscordInfo(response: any) {
    this.teamName = response.team_name || '';
    this.discordName = response.discord_name || '';
    this.role = response.role || '';
  }

  // Save New Team Name
  updateTeamName(teamName: string): Observable<any> {
    return this.http.post<any>(
      `${this.API_URL}/auth/team-name`,
      { team_name: teamName },
      { withCredentials: true }
    );
  }

  // Retrieve Discord Information
  getDiscordInfo(): Observable<any> {
    return this.http.get<any>(
      `${this.API_URL}/auth/me`,
      { withCredentials: true }
    );
  }
}
