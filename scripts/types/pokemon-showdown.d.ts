// pokemon-showdown is installed from GitHub (see package.json), and that build ships no type declarations
// (the npm release does). The scripts treat Showdown's data as `any`, so an untyped module is enough.
declare module "pokemon-showdown";
