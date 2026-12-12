export interface DraftPokemon {
  id: string;        // Pokemon.id: dex number + forme, e.g. "6_Mega-X" (the key in the Pokemon and Team tables)
  num: number;
  forme?: string;
  name: string;
  tier: string;
  cost?: number;
  isTeraCaptain: boolean;
  sprite?: string;
  types?: string[];
}
