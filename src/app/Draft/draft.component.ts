import { Component, OnInit, OnDestroy } from '@angular/core';
import { CommonModule } from '@angular/common';
import { HttpClient, HttpClientModule } from '@angular/common/http';
import { PokedexService } from '../services/pokedex.service';
import { Team } from './Team/team.model';
import { Pokemon } from '../classes/Pokemon'; 
import { FormsModule } from '@angular/forms';
import { TeamService } from './Team/team.service';
import { UserService } from '../User/user';
import { interval, Subscription } from 'rxjs';

@Component({
  selector: 'app-draft',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './draft.component.html'
})

export class DraftComponent implements OnInit, OnDestroy {

  teams: Team[] = [];

  private draftPollingSubscription?: Subscription;

  constructor(
    private teamService: TeamService,
    private pokedexService: PokedexService,
    public userService: UserService
  ) {}

  ngOnInit(): void {

  // Establish WebSocket connection
  this.teamService.connectToDraft();

  // Listen for live draft updates
  this.teamService.draftUpdates$.subscribe(update => {

    if (
      update.action === 'pokemon_drafted' ||
      update.action === 'pokemon_removed'
    ) {
      console.log('Draft updated:', update);
      this.loadDraftedTeams();
    }

  });

  // Load teams
  this.loadTeams();

  // Load complete Pokedex
  this.pokedexService.loadPokedex().subscribe({
    next: (pokedex) => {

      this.pokemonPool = pokedex.pokemons;
      this.loading = false;

      console.log(`✅ Loaded ${this.pokemonPool.length} Pokemon for draft`);

      // Load existing drafted Pokemon after Pokedex is available
      this.loadDraftedTeams();

      // Start polling every 10 seconds
      this.draftPollingSubscription = interval(10000).subscribe(() => {
        console.log('🔄 Refreshing drafted Pokemon...');
        this.loadDraftedTeams();
      });

    },
    error: (err) => {
      console.error('❌ Error loading Pokemon:', err);
      this.error = err.message || 'Failed to load Pokemon data';
      this.loading = false;
    }
  });

}

ngOnDestroy(): void {
  this.draftPollingSubscription?.unsubscribe();
  this.teamService.disconnectFromDraft();

  console.log('Stopped draft polling and disconnected WebSocket.');
}
  
  loadTeams(): void {
    this.teamService.getTeams().subscribe({
      next: (response) => {
        this.teams = response.teams.map(team => ({
          name: team.name,
          pokemon: [],
          expanded: false
        }));
      },
      error: (error) => {
        console.error('Error retrieving teams:', error);
      }
    });
  }
  
  tierOrder: string[] = [
    'OU', 'UUBL', 'UU', 'RUBL', 'RU', 'NUBL', 'NU',
    'PUBL', 'PU', 'ZUBL', 'ZU', 'NFE', 'LC'
  ];

  pokemonPool: Pokemon[] = [];
  loading = true;
  error: string | null = null;

  // Accordion state
  tierExpanded: { [tier: string]: boolean } = {};


  toggleTier(tier: string) {
    this.tierExpanded[tier] = !this.tierExpanded[tier];
  }

  removePokemon(team: Team, pokemon: Pokemon) {
    this.teamService.deleteDraftPick(pokemon.id).subscribe({
    next: () => {
      team.pokemon = team.pokemon.filter(
        p => p.id !== pokemon.id
      );
    },
    error: (err) => {
      console.error('Error deleting Pokémon:', err);
      }
    });
  }
  
  filterPokemonByName(pokemon: Pokemon[]): Pokemon[] {
    if (!this.searchTerm) return pokemon;
    const term = this.searchTerm.toLowerCase();
    return pokemon.filter(p => p.name.toLowerCase().includes(term));
  }

  draftPokemon(team: Team, p: Pokemon) {
    // Rule: max 8 Pokémon per team
    if (team.pokemon.length >= 8) {
      alert(`Each team can have a maximum of 8 Pokémon.`);
      return;
    }

    // Prevent duplicates
    if (this.isDrafted(p)) return;

    // Rule: max 2 OU/UUBL Pokémon per team
    if (['OU', 'UUBL'].includes(p.tier)) {
      const count = team.pokemon.filter(poke => ['OU', 'UUBL'].includes(poke.tier)).length;
      if (count >= 2) {
        alert(`Each team can have a maximum of 2 Pokémon from OU or UUBL tiers.`);
        return;
      }
    }

    // Add Pokémon to the team
    team.pokemon.push(p);
  }

  getTotalCost(team: Team): number {
    // Use the Pokemon class's cost getter
    return team.pokemon.reduce((sum, p) => sum + p.cost, 0);
  }

  toggleTeam(team: Team) {
    team.expanded = !team.expanded;
  }

  getTeraCaptainCount(team: Team): number {
    return team.pokemon.filter(p => p.isTeraCaptain).length;
  }
  
  toggleTeraCaptain(team: Team, pokemon: Pokemon) {
    // Use the Pokemon class's toggleTera method
    pokemon.toggleTera();
  }

  getTiers(): string[] {
    const tiers = Array.from(new Set(this.pokemonPool.map(p => p.tier)));
    return tiers.sort((a, b) => {
      const indexA = this.tierOrder.indexOf(a);
      const indexB = this.tierOrder.indexOf(b);
      const posA = indexA === -1 ? 999 : indexA;
      const posB = indexB === -1 ? 999 : indexB;
      return posA - posB;
    });
  }

  getPokemonByTier(tier: string): Pokemon[] {
    return this.pokemonPool.filter(p => p.tier === tier);
  }

  isDrafted(p: Pokemon): boolean {
    return this.teams.some(team =>
      team.pokemon.some(d => d.id === p.id)
    );
  }

  

  draftPokemonByName(p: Pokemon) {

  // Get the authenticated user's team
  const teamName = this.userService.teamName;
  const teamRole = this.userService.role;
  if (!teamName || teamRole === 'Guest') {
    alert('You must be logged in with a team to draft Pokémon.');
    return;
  }

  // Find the user's team
  const team = this.teams.find(t => t.name === teamName);

  if (!team) {
    alert('Your team could not be found.');
    return;
  }

  // Maximum 8 Pokémon per team
  if (team.pokemon.length >= 8) {
    alert('Each team can have a maximum of 8 Pokémon.');
    return;
  }

  // Prevent duplicates
  if (this.isDrafted(p)) return;

  // Maximum 2 OU/UUBL Pokémon
  if (['OU', 'UUBL'].includes(p.tier)) {
    const count = team.pokemon.filter(
      poke => ['OU', 'UUBL'].includes(poke.tier)
    ).length;

    if (count >= 2) {
      alert('Each team can have a maximum of 2 Pokémon from OU or UUBL tiers.');
      return;
    }
  }

  //save to DB 
  this.teamService.saveDraftPick(p.id).subscribe({
    next: (response) => {
      console.log('Successfully saved draft pick:', response);
    },
    error: (error) => {
      console.error('Error saving draft pick:', error);

      // Roll back local change if API fails
      team.pokemon = team.pokemon.filter(
        pokemon => pokemon.name !== p.name
      );

      alert('Unable to save your draft pick. Please try again.');
    }
  });
  }

  loadDraftedTeams(): void {

  console.log('\n========== LOADING DRAFTED TEAMS ==========');

  console.log('Current frontend teams:', this.teams);
  console.log('Pokemon pool size:', this.pokemonPool.length);

  this.teamService.getDraftedTeams().subscribe({

    next: (response) => {

      console.log('\n========== API RESPONSE ==========');
      console.log('Full API response:', response);
      console.log('API success:', response.success);
      console.log('API team names:', Object.keys(response.teams || {}));
      console.log('Angular team names:', this.teams.map(team => team.name));

      if (!response.teams) {
        console.error('ERROR: API response does not contain a teams object.');
        return;
      }

      this.teams.forEach(team => {

        console.log(`\n========== PROCESSING TEAM: ${team.name} ==========`);

        // Retrieve drafted Pokemon for this team
        const draftedPokemon = response.teams[team.name] || [];

        console.log('API data for this team:', response.teams[team.name]);
        console.log('Drafted Pokemon array:', draftedPokemon);
        console.log('Drafted Pokemon count:', draftedPokemon.length);

        // Match database Pokemon against the frontend Pokedex
        team.pokemon = draftedPokemon
          .map((poke: any): Pokemon | undefined => {

            console.log('\nMatching Pokemon:');
            console.log('Database Pokemon ID:', poke.pokemon_id);
            console.log('Database Pokemon Name:', poke.pokemon_Name);

            // Match on id (dex number + forme), so Megas and other formes don't collide with their base
            const matchedPokemon = this.pokemonPool.find(
              (p: Pokemon) => p.id === poke.pokemon_id
            );

            if (!matchedPokemon) {
              console.warn(
                `WARNING: No Pokemon found in Pokedex for id ${poke.pokemon_id}`
              );
            } else {
              console.log('Successfully matched Pokemon:', matchedPokemon.name);
            }

            return matchedPokemon;
          })
          .filter(
            (p: Pokemon | undefined): p is Pokemon =>
              p !== undefined
          );

        console.log(`Final Pokemon assigned to ${team.name}:`, team.pokemon);
        console.log(`Final Pokemon count: ${team.pokemon.length}`);

      });

      console.log('\n========== FINAL TEAM RESULTS ==========');
      console.log(this.teams);
      console.log('========== DRAFT LOADING COMPLETE ==========\n');

    },

    error: (error) => {

      console.error('\n========== DRAFT API ERROR ==========');
      console.error('Unable to load drafted teams:', error);
      console.error('HTTP status:', error.status);
      console.error('Error message:', error.message);
      console.error('Backend response:', error.error);
      console.error('=====================================\n');

    }

  });

}

  // Snake draft
  snakeDraftOrder: Team[] = [];
  draftRounds: number = 8;

  generateSnakeDraft() {
    const shuffled = [...this.teams].sort(() => Math.random() - 0.5);
    const order: Team[] = [];

    for (let round = 0; round < this.draftRounds; round++) {
      order.push(...(round % 2 === 0 ? shuffled : [...shuffled].reverse()));
    }

    this.snakeDraftOrder = order;
    this.currentPickIndex = 0;
  }

  exportDraftResults() {
    // Get all drafted pokemon from the pool
    const drafted = this.flattenDrafted(this.teams);
    const undrafted = this.flattenUndrafted(this.pokemonPool.filter(p => !this.isDrafted(p)));

    const csv_d = this.convertToCSV(drafted);
    const csv_ud = this.convertToCSV(undrafted);

    const csv_res = csv_d + csv_ud

    this.downloadCSV(csv_res, 'draftedResults.csv');
  }

  convertToCSV(data: any[]): string {
    if (data.length === 0) return '';
    
    // Get headers from first object
    const headers = Object.keys(data[0]);
    const csvHeaders = headers.join(',');
    
    // Convert rows
    const csvRows = data.map(row => {
      return headers.map(header => {
        const value = row[header];
        // Escape quotes and wrap in quotes if contains comma
        const escaped = ('' + value).replace(/"/g, '""');
        return escaped.includes(',') ? `"${escaped}"` : escaped;
      }).join(',');
    });
    
    return [csvHeaders, ...csvRows].join('\n');
  }
  flattenUndrafted(data: Pokemon[]): any[] {
    const flattened: any[] = [];
    
    data.forEach(main => {
        flattened.push({
          TeamName: "Null",
          Name: main.name,
          Tier: main.tier,
          Num: main.num,
          Forme: main.forme,
          isTeraCaptain: main.isTeraCaptain
        });
    });
    
    return flattened;
  }

  flattenDrafted(data: Team[]): any[] {
    const flattened: any[] = [];
    data.forEach(main => {
      
      main.pokemon.forEach(sub => {
        flattened.push({
          TeamName: main.name,
          Name: sub.name,
          Tier: sub.tier,
          Num: sub.num,
          Forme: sub.forme,
          isTeraCaptain: sub.isTeraCaptain
        });
      });
    });
    return flattened;
  }

  downloadCSV(csv: string, filename: string) {
    // Ensure filename ends with .csv
    if (!filename.endsWith('.csv')) {
      filename = filename + '.csv';
    }
    
    // Use correct MIME type for CSV
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const link = document.createElement('a');
    
    if (link.download !== undefined) {
      const url = URL.createObjectURL(blob);
      link.setAttribute('href', url);
      link.setAttribute('download', filename);
      link.style.visibility = 'hidden';
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      URL.revokeObjectURL(url); // Clean up
    }
  }

  searchTerm: string = '';

  onSearchChange() {
  const term = this.searchTerm.toLowerCase().trim();

  this.getTiers().forEach(tier => {
    this.tierExpanded[tier] = !term
      ? false
      : this.getPokemonByTier(tier).some(p =>
          p.name.toLowerCase().includes(term) ||
          p.types.some(type => type.toLowerCase().includes(term))
        );
  });
}


  getFilteredPokemonByTier(tier: string) {
  const pokemon = this.getPokemonByTier(tier);
  const term = this.searchTerm.toLowerCase().trim();

  if (!term) {
    return pokemon; // 🔑 SHOW ALL when no search
  }

  return pokemon.filter(p =>
    p.name.toLowerCase().includes(term) ||
    p.types.some(type => type.toLowerCase().includes(term))
  );
  }

  currentPickIndex = 0;

  get previousTeam(): Team | null {
    if (!this.snakeDraftOrder.length) return null;
    return this.currentPickIndex > 0
      ? this.snakeDraftOrder[this.currentPickIndex - 1]
      : null;
  }

  get currentTeam(): Team | null {
    if (!this.snakeDraftOrder.length) return null;
    return this.snakeDraftOrder[this.currentPickIndex];
  }

  get nextTeam(): Team | null {
    if (!this.snakeDraftOrder.length) return null;
    return this.currentPickIndex < this.snakeDraftOrder.length - 1
      ? this.snakeDraftOrder[this.currentPickIndex + 1]
      : null;
  }

  goToPreviousPick() {
    if (this.currentPickIndex > 0) {
      this.currentPickIndex--;
    }
  }

  goToNextPick() {
    if (this.currentPickIndex < this.snakeDraftOrder.length - 1) {
      this.currentPickIndex++;
    }
  }

  get teamsInDraftOrder() {
  if (!this.snakeDraftOrder?.length) {
    return this.teams;
  }

  const orderMap = new Map(
    this.snakeDraftOrder.map((team, index) => [team.name, index])
  );

  return [...this.teams].sort((b,a) => {
    return (orderMap.get(a.name) ?? Infinity) -
           (orderMap.get(b.name) ?? Infinity);
  });
}
}