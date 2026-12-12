import { DraftPokemon } from '../Team/draft-pokemon.model';
import { Pokemon } from '../../classes/Pokemon';

// Builds the draft pool from the season's Pokemon (PokedexService.loadPokemonList(), which reads the Pokemon table).
// Everything comes from the Pokemon class: id (dex number + forme), spritePath and tierCost.
export function getPokemonPool(pokemon: Pokemon[]): DraftPokemon[] {
  return pokemon.map(p => ({
    id: p.id,
    num: p.num,
    forme: p.forme,
    name: p.name,
    tier: p.tier,
    cost: p.tierCost,
    isTeraCaptain: p.isTeraCaptain,
    sprite: p.spritePath,
    types: p.types
  }));
}
