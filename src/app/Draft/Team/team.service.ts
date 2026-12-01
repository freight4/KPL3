import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { Observable } from 'rxjs';
import { Pokemon } from '../../classes/Pokemon';
import { Team } from './team.model';


@Injectable({
  providedIn: 'root'
})
export class TeamService {

  private apiUrl = 'http://localhost:8000';

  constructor(private http: HttpClient) {}

  getTeams(): Observable<{ teams: { name: string }[] }> {
    return this.http.get<{ teams: { name: string }[] }>(
      `${this.apiUrl}/teams`
    );
  }
}