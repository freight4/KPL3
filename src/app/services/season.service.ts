import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';
import { DRAFT_SEASON } from './draft-season';
import { environment } from '../environments/environments';

/**
 * The season the site is running, from ACTIVE_SEASON on the server (GET /season/active).
 * Loaded once at startup by provideAppInitializer in app.config.ts, before any page renders.
 */
@Injectable({
  providedIn: 'root'
})
export class SeasonService {
  /** Falls back to DRAFT_SEASON if the server cannot be reached. */
  active = DRAFT_SEASON;

  constructor(private http: HttpClient) {}

  async load(): Promise<void> {
    try {
      const res = await firstValueFrom(
        this.http.get<{ season: string }>(`${environment.apiUrl}/season/active`)
      );
      if (res?.season) {
        this.active = res.season;
      }
    } catch {
      console.warn(`Could not load the active season; using ${DRAFT_SEASON}.`);
    }
  }
}
