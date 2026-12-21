import { Injectable } from '@angular/core';
import { HttpClient } from '@angular/common/http';
import { firstValueFrom } from 'rxjs';
import { environment } from '../environments/environments';

/** Used only if the server's active season can't be loaded. Must match a season loaded into the Pokemon table. */
const FALLBACK_SEASON = 's4';

/**
 * The season the site is running, from ACTIVE_SEASON on the server (GET /season/active).
 * Loaded once at startup by provideAppInitializer in app.config.ts, before any page renders.
 */
@Injectable({
  providedIn: 'root'
})
export class SeasonService {
  active = FALLBACK_SEASON;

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
      console.warn(`Could not load the active season; using ${FALLBACK_SEASON}.`);
    }
  }
}
