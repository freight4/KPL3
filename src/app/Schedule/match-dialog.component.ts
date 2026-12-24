import { ChangeDetectorRef, Component, EventEmitter, Input, OnInit, Output, inject } from '@angular/core';
import { NgTemplateOutlet } from '@angular/common';
import { FormsModule } from '@angular/forms';
import { Observable } from 'rxjs';
import { UserService } from '../User/user';
import { GameResult, LeagueService, Match, ScoreReport, apiError, hasResult, refresh, winsNeeded } from '../services/league.service';

interface ScoreForm {
  home_score: number | null;
  away_score: number | null;
  winner_id: string;
  games: GameResult[];
}

/**
 * Opened by clicking a game in the schedule or bracket.
 * - Either coach (or an admin, for them) reports the score of an unplayed match; it counts right away.
 *   A playoff series is reported one game at a time; it is decided when a team reaches the wins needed.
 * - Either coach can dispute a reported score with the score they think is right and a note.
 * - From the Admin page (adminMode), an admin can set, correct or clear any score (this also resolves open disputes).
 */
@Component({
  selector: 'app-match-dialog',
  standalone: true,
  imports: [FormsModule, NgTemplateOutlet],
  templateUrl: './match-dialog.component.html'
})
export class MatchDialogComponent implements OnInit {
  private cdr = inject(ChangeDetectorRef);
  @Input({ required: true }) match!: Match;
  /** Opened from the Admin page: also set, correct or clear the score (resolving disputes). An admin can report
   *  a score for either team anywhere. */
  @Input() adminMode = false;
  /** Emits true if the match changed, so the page can reload. */
  @Output() closed = new EventEmitter<boolean>();

  report: ScoreForm = this.emptyForm();
  /** The next game of a series. */
  game: ScoreForm = this.emptyForm();
  dispute: ScoreForm & { note: string } = { ...this.emptyForm(), note: '' };
  adminEdit: ScoreForm = this.emptyForm();

  busy = false;
  error = '';
  scoreOptions = [0, 1, 2, 3, 4, 5, 6];

  constructor(private league: LeagueService, public user: UserService) {}

  ngOnInit() {
    this.report = this.emptyForm();
    this.game = this.emptyForm();
    this.dispute = { ...this.fromMatch(), note: '' };
    this.adminEdit = this.fromMatch();
  }

  get isSeries(): boolean {
    return this.match.best_of > 1;
  }

  get isCoach(): boolean {
    return !!this.user.discordId &&
      (this.user.discordId === this.match.home_id || this.user.discordId === this.match.away_id);
  }

  get teamsKnown(): boolean {
    return !!this.match.home_id && !!this.match.away_id;
  }

  get canReport(): boolean {
    return !this.isSeries && this.teamsKnown && this.match.status === 'scheduled' && (this.isCoach || this.user.isAdmin);
  }

  /** Series: the next game can be reported until a team has the wins needed. */
  get canReportGame(): boolean {
    return this.isSeries && this.teamsKnown && !this.match.winner_id && this.match.status !== 'projected'
      && (this.isCoach || this.user.isAdmin);
  }

  get nextGame(): number {
    return (this.match.games?.length ?? 0) + 1;
  }

  get winsNeeded(): number {
    return winsNeeded(this.match.best_of);
  }

  get hasResult(): boolean {
    return hasResult(this.match);
  }

  get canDispute(): boolean {
    return this.hasResult && this.isCoach;
  }

  get title(): string {
    return this.match.stage === 'regular'
      ? `Week ${this.match.week}`
      : `Playoffs · ${this.match.round_name ?? 'Round ' + this.match.playoff_round} · Best of ${this.match.best_of}`;
  }

  teamName(id: string | null): string {
    if (!id) return 'TBD';
    return id === this.match.home_id ? this.match.home_team || 'Home' : this.match.away_team || 'Away';
  }

  // ---- forms ----

  emptyForm(): ScoreForm {
    return { home_score: null, away_score: null, winner_id: '', games: [this.emptyGame()] };
  }

  emptyGame(): GameResult {
    return { home_score: 0, away_score: 0, winner_id: '' };
  }

  fromMatch(): ScoreForm {
    return {
      home_score: this.match.home_score,
      away_score: this.match.away_score,
      winner_id: this.match.winner_id || '',
      games: this.match.games?.length ? this.match.games.map(g => ({ ...g })) : [this.emptyGame()]
    };
  }

  addGame(form: ScoreForm) {
    if (form.games.length < this.match.best_of) form.games.push(this.emptyGame());
  }

  removeGame(form: ScoreForm, i: number) {
    form.games.splice(i, 1);
  }

  /** In a normal game the loser has 0 left, so pick the winner for them when that's clear. */
  guessWinner(form: { home_score: number | null; away_score: number | null; winner_id: string }) {
    if (form.home_score == null || form.away_score == null) return;
    if (form.home_score > 0 && form.away_score === 0) form.winner_id = this.match.home_id!;
    if (form.away_score > 0 && form.home_score === 0) form.winner_id = this.match.away_id!;
  }

  private toReport(form: ScoreForm): ScoreReport | null {
    if (this.isSeries) {
      if (form.games.some(g => !g.winner_id)) {
        this.error = 'Pick a winner for every game.';
        return null;
      }
      return { games: form.games.map(g => ({ ...g, home_score: +g.home_score, away_score: +g.away_score })) };
    }
    if (form.home_score == null || form.away_score == null || !form.winner_id) {
      this.error = 'Enter both scores and the winner.';
      return null;
    }
    return { home_score: +form.home_score, away_score: +form.away_score, winner_id: form.winner_id };
  }

  // ---- actions ----

  submitGame() {
    this.error = '';
    const f = this.game;
    if (f.home_score == null || f.away_score == null || !f.winner_id) {
      this.error = 'Enter both scores and the winner.';
      return;
    }
    this.run(this.league.reportGame(this.match.match_id, {
      game_number: this.nextGame,
      home_score: +f.home_score,
      away_score: +f.away_score,
      winner_id: f.winner_id
    }));
  }

  submitReport() {
    this.error = '';
    const body = this.toReport(this.report);
    if (!body) return;
    this.run(this.league.reportScore(this.match.match_id, body));
  }

  submitDispute() {
    this.error = '';
    if (!this.dispute.note.trim()) {
      this.error = 'Explain what should be changed.';
      return;
    }
    const proposed = this.toReport(this.dispute);
    if (!proposed) return;
    this.run(this.league.disputeScore(this.match.match_id, {
      proposed_home_score: proposed.home_score,
      proposed_away_score: proposed.away_score,
      proposed_winner_id: proposed.winner_id,
      proposed_games: proposed.games,
      note: this.dispute.note.trim()
    }));
  }

  submitAdmin() {
    this.error = '';
    const body = this.toReport(this.adminEdit);
    if (!body) return;
    this.run(this.league.adminSetScore(this.match.match_id, body));
  }

  clearScore() {
    if (!confirm('Clear this score and mark the match as unplayed?')) return;
    this.error = '';
    this.run(this.league.adminSetScore(this.match.match_id, { clear: true }));
  }

  private run(call: Observable<unknown>) {
    this.busy = true;
    call.pipe(refresh(this.cdr)).subscribe({
      next: () => {
        this.busy = false;
        this.closed.emit(true);
      },
      error: (err) => {
        this.busy = false;
        this.error = apiError(err);
      }
    });
  }

  close() {
    this.closed.emit(false);
  }
}
