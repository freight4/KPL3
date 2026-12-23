# KPL3 worktree cheat sheet

Shell: blocks marked `bash` are for **Git Bash** (forward slashes, `~` = `C:\Users\Kyle`).
Blocks marked `powershell` are PowerShell-only (robocopy). In Git Bash a backslash is an
escape character, so `..\KPL3-feature` becomes `..KPL3-feature`: always use `/`.

## File structure (one shared .git, two working folders)

```
GitHub/                       <- NOT a repo. Never run git here ("not a git repository").
├── KPL3-main/                <- branch main_4
│   ├── .git/                 <- the ONE real repository (history, branches, stashes)
│   └── ...project files
├── KPL3-feature/             <- permanent; holds whichever feature branch is current
│   ├── .git                  <- a one-line FILE pointing at KPL3-main/.git/worktrees/...
│   └── ...project files
├── KPL3-WORKTREE-COMMANDS.md <- this file
└── KPL3-feature-old.git.bak  <- backup of the old standalone clone's .git (safe to delete)
```

| Folder         | Branch           | Purpose                              |
|----------------|------------------|--------------------------------------|
| `KPL3-main`    | `main_4`         | Home of the repo; tracks origin/main_4 |
| `KPL3-feature` | current feature branch | Permanent folder for feature work; the branch changes after each merged PR |

- `KPL3-main` is the repo's home: don't delete it while the feature worktree exists.
- `KPL3-feature` has no history of its own; it's a second set of working files.
- A branch can only be checked out in ONE worktree at a time.
- Shared: branches, commits, stashes, remotes. Per-folder: working files,
  uncommitted changes, node_modules, gitignored files.

## Which folder do I run commands from?

Always from INSIDE a worktree. Git acts on whichever folder you're in.

| Task                                                        | Run from        |
|-------------------------------------------------------------|-----------------|
| Edit, `git add`, `git commit`, `git push`, `git status`     | `KPL3-feature`  |
| `git fetch`, pull new PRs into main (`merge --ff-only`)     | `KPL3-main`     |
| Merge/rebase main_4 into the feature branch                 | `KPL3-feature`  |
| `ng serve` / build the feature                              | `KPL3-feature`  |
| `ng serve` / build main for comparison                      | `KPL3-main`     |
| `git worktree list/add/remove`, `git branch -vv`, `git diff main_4..showdown_api_2`, `git log` | either (same result) |

Tip: open `KPL3-feature` as your VS Code folder so terminals start in the right place.
Check your terminal's folder before committing. It decides which branch gets the commit.

## How this setup came about (what had to change)

Originally `KPL3-main` and `KPL3-feature` were two SEPARATE full clones, each with its
own `.git` folder, so they couldn't see each other's branches or commits. Git can't
convert a clone into a worktree in place, so `KPL3-feature` was rebuilt:

1. Verified the old clone held nothing unique (all commits/stashes already in KPL3-main).
2. Renaming the folder failed on Windows (VS Code's file watcher had it locked), so
   instead the old `.git` FOLDER was moved aside (to `KPL3-feature-old.git.bak`).
3. `git worktree add --no-checkout` created a temp worktree; its `.git` link file was
   moved into `KPL3-feature/`, then `git worktree repair` fixed the paths.
4. `git reset --hard` synced the files to `showdown_api_2`. node_modules and the
   untracked `generate-pokemon.ts` were left in place.

Cosmetic quirk: git's internal record for this worktree is named `_kpl3_tmp_wt`.
It doesn't affect anything.

Quick check that it's healthy: `git worktree list` should show both folders.
`KPL3-feature/.git` should be a small file, not a folder.

## See what you have
```bash
git worktree list                      # all worktrees + their branches (run from either folder)
git status -sb                         # branch + ahead/behind + dirty files
git branch -vv                         # local branches and their upstreams
```

## Pull a new PR into main, then into the feature branch
```bash
# 1. Update main_4 (from KPL3-main)
cd ~/Documents/GitHub/KPL3-main
git fetch origin
git log --oneline main_4..origin/main_4      # preview what's coming
git merge --ff-only origin/main_4            # (or: git pull --ff-only)

# 2. Bring the feature branch up to date (from KPL3-feature)
cd ~/Documents/GitHub/KPL3-feature
git status                                   # commit or stash your work first
git merge main_4                             # fast-forwards if you have no commits of
                                             # your own, otherwise makes a merge commit
# git rebase main_4                          # alternative: linear history; rewrites your
#                                            # commits (force-push needed if already pushed)
npm ci                                       # only if package-lock.json changed
```
If the merge reports conflicts: fix the files, `git add` them, then `git commit`.
To back out instead: `git merge --abort`.

### When the feature branch has its own changes

Same commands. `git merge main_4` combines both sides and keeps your feature work.
`main_4` itself is not changed.

```
main_4:          A---B---C---D        <- D = new PR
                          \   \
showdown_api_2:            E---F---M---G   <- M = merge, then keep developing
```

| Situation | What happens |
|-----------|--------------|
| No commits of your own | Fast-forward, no merge commit |
| Your commits are in unrelated areas | Automatic merge commit (save and close the editor if it opens) |
| Both sides changed the same or adjacent lines | Conflict: fix, `git add`, `git commit` |

- Commit first (a WIP commit is fine), or `git stash` -> merge -> `git stash pop`.
- "Unrelated" work can still collide in shared files (`package.json`, routes, global styles).
- Run the app after merging: a clean merge doesn't prove the code works together.
- Merge main in after each PR lands so conflicts stay small.
- See only your feature's changes: `git diff main_4...showdown_api_2` (three dots).

## Compare main vs. feature
```bash
git diff main_4..showdown_api_2 --stat       # files changed on the feature
git diff main_4...showdown_api_2             # only the feature's own changes (since merge-base)
git log --oneline main_4..showdown_api_2     # commits only on the feature
git log --oneline showdown_api_2..main_4     # commits feature is missing from main
git diff main_4 showdown_api_2 -- src/app/foo.ts   # one file
```
Or just open both folders side by side in VS Code and run each dev server on a
different port: `ng serve --port 4200` (main) / `ng serve --port 4201` (feature).

## Create / remove worktrees
```bash
# from KPL3-main
git worktree add ../KPL3-feature showdown_api_2          # existing branch
git worktree add -b new_branch ../KPL3-new main_4        # new branch off main_4
git worktree remove ../KPL3-feature                      # delete folder (refuses if dirty; --force overrides)
git worktree prune                                       # clean up records of folders deleted by hand
git worktree move ../KPL3-feature ../KPL3-elsewhere
```

## First-time setup of a new worktree
node_modules is not shared. Either:
```bash
cd ../KPL3-feature
npm ci                                                   # clean install from lockfile
```
or move/copy an existing node_modules in if package-lock.json is identical.
Gitignored/untracked files (e.g. `src/app/Database/generate-pokemon.ts`) also
need to be copied by hand.

### Rebuilding folders that are not meant to be committed
These are rebuilt from the repo; never commit them by hand. They are gitignored, except
that `main_4` still tracks an old copy of `node_modules` (a separate clean-up PR will untrack
it). Until then, don't `git add -A` blindly after an `npm install`: check `git status` first.

| Folder / files | How to rebuild |
|----------------|----------------|
| `node_modules/` (repo root, the Angular app) | `npm ci` in the repo root |
| `scripts/node_modules/` (data tooling) | `cd scripts` then `npm ci`. This also builds Showdown (about a minute) |
| `__pycache__/`, `*.pyc` | Nothing to do: Python recreates them the first time the backend or a script runs |
| `dist/` (Angular build) | `npm run build` in the repo root |
| `scripts/outputs/<season>/` | `cd scripts` then `npm run generate -- s4`, then load into MySQL. Full steps, including the safe `--out` preview: `scripts/scripts-README.md` ("Rebuild the outputs") |
| `public/sprite_folder/sprites/` | `cd scripts` then `npm run publish-sprites -- s4` |
| `env/` | Not rebuildable (secrets): copy it from another worktree, see below |

### The `env/` folder (backend secrets)
The backend's env files live in `env/` at the repo root, outside `src/app`, and the
whole folder is gitignored (`/env/`), so a new worktree starts without it. Copy it over:
```bash
cp -r ~/Documents/GitHub/KPL3-main/env ~/Documents/GitHub/KPL3-feature/env
```
| File | Holds | Read by |
|------|-------|---------|
| `env/database.env` | `KPL_DB_HOST`, `KPL_DB_USERNAME`, `KPL_DB_PASSWORD` | `config.py`, `db_connection.py`, `scripts/db/load_pokemon.py` |
| `env/discord.env` | Discord client id/secret/redirect, `SESSION_SECRET`, `FRONTEND_URL` | `config.py` |

`src/app/config.py` raises `Env file not found` if either file is missing.
Until `KPL3-main` has this branch merged, its env files are still in the old spots
(`src/app/Database/.env`, `src/app/Discord_API/.env`): move them into `env/` after the merge.

## Push the feature / open a PR (against main_4)

### 1. Check what goes in, then push
```bash
cd ~/Documents/GitHub/KPL3-feature
git status -sb                           # nothing important left uncommitted or untracked
git log --oneline main_4..showdown_api_2 # the commits the PR will contain
git push -u origin showdown_api_2        # -u only the first time; later just: git push
```
Never commit `env/` (it is gitignored) or `__pycache__` / `.pyc` files.

### 2. Open the PR
`gh` (GitHub CLI) is not installed on this machine, so use the browser:
1. Open the link `git push` prints, `https://github.com/freight4/KPL3/pull/new/showdown_api_2`
   (or repo -> Pull requests -> New pull request).
2. Set **base: `main_4`** (NOT `main`) and **compare: `showdown_api_2`**.
3. Fill in the **title** (one line: what the PR does).
4. Paste the explanation paragraph into the big **description** box (template below).
5. Click Create pull request. To change the description later: "..." on it -> Edit.

With `gh` installed it is one command:
```bash
gh pr create --base main_4 --head showdown_api_2 --title "..." --body-file pr.md
```

### 3. What goes in the description
One paragraph on what changed and why, then a line on anything the reviewer or the next
person to pull must do. Say "nothing" when nothing is needed, so they don't have to guess.

Write each block as one unwrapped line: GitHub keeps hard line breaks in PR descriptions.

Template:
```
<What changed, in plain words: the main idea first, then the notable pieces.>

**To run after merging:** <commands or steps, or "nothing">
```

Example (the Pokemon-to-MySQL PR):
```
This PR moves Pokemon data out of static JSON and into MySQL, and keys everything by a unique pokemon_id (dex number plus forme, e.g. 6_Mega-X) instead of the dex number alone. The Pokemon table is now per season and stores every field on the Pokemon object, including a new is_mega flag from Showdown. Draft picks in Team use the same id, and the app loads the pool from a new GET /pokemon?season= endpoint. All data tooling (the generate script, per-season outputs, sprites, DB schema, migrations and loader) now lives in scripts/, and the backend env files moved to a git-ignored env/ folder at the repo root.

**To run after merging:** no database migrations are needed, because they were already run on the shared database. Only move your own env files into env/ (database.env and discord.env).
```

## After the feature PR is merged: keep KPL3-feature, start the next branch
`KPL3-feature` is permanent: never remove it. After each merge, only the branch checked out
in it changes. Git will not delete a branch that is checked out, so switch first.
```bash
# 1. Bring main_4 up to date (from KPL3-main)
cd ~/Documents/GitHub/KPL3-main
git fetch origin --prune && git merge --ff-only origin/main_4

# 2. Move the feature folder to a new branch, then delete the old one (from KPL3-feature)
cd ~/Documents/GitHub/KPL3-feature
git status -sb                                 # anything uncommitted? see the stash note below
git switch -c <new-branch> origin/main_4       # new branch off the merged main_4
git branch -d <old-branch>                     # -D if the PR was squash/rebase-merged
git push origin --delete <old-branch>          # optional: or click "Delete branch" on the merged PR
git worktree list                              # check: KPL3-feature now shows [<new-branch>]
```
- Branch from `origin/main_4`, not `main_4`: `main_4` is checked out in `KPL3-main`, and git
  allows a branch in only one worktree at a time.
- Do not switch before the PR merges, or the new branch starts without the PR's changes.
- `git status` only checks the folder you run it in: run it in `KPL3-feature`, not `KPL3-main`.
- Uncommitted edits you want to keep: `git stash push -u -m "<msg>"` before switching,
  `git stash pop` after (add `-- <file>` to stash just one file). The stash list is shared by
  all worktrees, so you can also `git stash pop` in `KPL3-main` to move the edits there.
- Files that were tracked on the old branch but are gitignored on `main_4` (e.g. `node_modules/`)
  stay on disk after the switch. If a folder looks broken, rebuild it (see the table above).

## Find leftover files: untracked, ignored, to-be-deleted
Read-only, except `git clean -fd` (which really deletes).
```bash
git status -sb -uall                          # untracked files (??), listed one by one, not just folders
git ls-files --others --exclude-standard      # same list, one path per line
git status --ignored -sb | grep '^!!'         # ignored files (node_modules, env, __pycache__, dist)
git clean -nd                                 # dry run: what `git clean` WOULD delete (-n = nothing deleted)
```
For each untracked file decide:
- **Track it:** it is source or docs the project needs -> `git add <file>`.
- **Ignore it:** generated, secret or machine-specific -> add a rule to `.gitignore`.
- **Delete it:** an old copy or scratch file -> `rm <file>`.

Only run `git clean -fd` after reading the `git clean -nd` list.

## Don't lose ignored files when pulling or switching
Git deletes files from disk only when they were tracked and the move you are making untracks or
removes them (merge, fast-forward, `git switch`). Ignored files that were never tracked are safe.
Preview before any pull or switch:
```bash
git fetch origin
git diff --diff-filter=D --name-only HEAD origin/main_4    # files the move will DELETE from your disk
git ls-files -ci --exclude-standard                        # tracked files that are also ignored (risky: should be empty on main_4)
```
If the list contains `node_modules/` (any branch from before the cleanup PR, #11, still tracks it),
copy those folders out first, move, then copy them back (PowerShell, because robocopy's `/E`-style
flags get mangled into paths by Git Bash):
```powershell
$bk = "C:\Users\Kyle\kpl3-backup"
robocopy node_modules         "$bk\node_modules"         /E /NFL /NDL /NJH /NJS
robocopy scripts\node_modules "$bk\scripts\node_modules" /E /NFL /NDL /NJH /NJS
robocopy env                  "$bk\env"                  /E /NFL /NDL /NJH /NJS
git switch -c <new-branch> origin/main_4                   # or the pull / merge
robocopy "$bk\node_modules"         node_modules         /E /NFL /NDL /NJH /NJS
robocopy "$bk\scripts\node_modules" scripts\node_modules /E /NFL /NDL /NJH /NJS
robocopy "$bk\env"                  env                  /E /NFL /NDL /NJH /NJS
```
robocopy exit codes 0-7 mean success. `__pycache__/` needs no backup: Python recreates it.
`env/` is the one that cannot be rebuilt, so always keep a copy outside the repo.

Copy ignored folders from one worktree to the other (e.g. feature -> main):
```powershell
robocopy C:\Users\Kyle\Documents\GitHub\KPL3-feature\scripts\node_modules C:\Users\Kyle\Documents\GitHub\KPL3-main\scripts\node_modules /E /NFL /NDL /NJH /NJS
robocopy C:\Users\Kyle\Documents\GitHub\KPL3-feature\env C:\Users\Kyle\Documents\GitHub\KPL3-main\env /E /NFL /NDL /NJH /NJS
```
Once a worktree's branch is based on a `main_4` that has them ignored, later pulls leave them alone.

## Branches: local vs live on GitHub
```bash
git fetch origin --prune                      # sync the remote list; drops branches deleted on GitHub
git branch -vv                                # local branches, upstream, [ahead/behind]; [gone] = deleted on GitHub
git branch -vv | grep ': gone\]'              # only local branches whose remote is deleted
git branch -r                                 # branches on GitHub, as of your last fetch
git ls-remote --heads origin                  # live truth straight from GitHub, no fetch needed
git branch --merged origin/main_4             # local branches already merged: safe to delete with -d
git branch --no-merged origin/main_4          # local branches with work not in main_4: don't delete
git worktree list                             # which branch is checked out in each worktree
```
A branch that is `[gone]` and also in `--merged` is safe to delete with `git branch -d`.

## Gotchas
- `fatal: 'X' is already checked out at ...` -> that branch is open in the other worktree.
- Don't `git checkout` the other worktree's branch; make a new worktree or switch that folder first.
- `FileNotFoundError: Env file not found ... env\database.env` -> this worktree has no `env/` folder (gitignored, so not shared). See "The `env/` folder" above.
- `git stash` is shared across worktrees (same stash list).
- Deleting a worktree folder by hand? Run `git worktree prune`.
- Windows "access denied" renaming/removing a folder = something has it open
  (VS Code window, terminal cwd, `ng serve`). Close it and retry.
