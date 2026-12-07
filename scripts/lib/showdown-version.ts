// Which pokemon-showdown commit is installed in scripts/node_modules, read from package-lock.json
import * as fs from "fs";
import * as path from "path";

export function installedShowdownCommit(scriptsDir: string): string | null {
  const lock = JSON.parse(fs.readFileSync(path.join(scriptsDir, "package-lock.json"), "utf8"));
  const resolved: string | undefined = lock.packages?.["node_modules/pokemon-showdown"]?.resolved;
  const match = resolved?.match(/#([0-9a-f]{40})$/);
  return match ? match[1] : null; // null for an npm registry install
}
