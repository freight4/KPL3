# KPL3 worktree cheat sheet

## File structure (one shared .git, two working folders)

```
GitHub/                       <- NOT a repo. Never run git here ("not a git repository").
├── KPL3-main/                <- branch main_4
│   ├── .git/                 <- the ONE real repository (history, branches, stashes)
│   └── ...project files
├── KPL3-feature/             <- branch showdown_api_2
│   ├── .git                  <- a one-line FILE pointing at KPL3-main/.git/worktrees/...
│   └── ...project files
├── KPL3-WORKTREE-COMMANDS.md <- this file
└── KPL3-feature-old.git.bak  <- backup of the old standalone clone's .git (safe to delete)
```

| Folder         | Branch           | Purpose                              |
|----------------|------------------|--------------------------------------|
| `KPL3-main`    | `main_4`         | Home of the repo; tracks origin/main_4 |
| `KPL3-feature` | `showdown_api_2` | Feature work, built on top of main_4 |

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
```powershell
git worktree list                      # all worktrees + their branches (run from either folder)
git status -sb                         # branch + ahead/behind + dirty files
git branch -vv                         # local branches and their upstreams
```

## Pull a new PR into main, then into the feature branch
```powershell
# 1. Update main_4 (from KPL3-main)
cd C:\Users\Kyle\Documents\GitHub\KPL3-main
git fetch origin
git log --oneline main_4..origin/main_4      # preview what's coming
git merge --ff-only origin/main_4            # (or: git pull --ff-only)

# 2. Bring the feature branch up to date (from KPL3-feature)
cd C:\Users\Kyle\Documents\GitHub\KPL3-feature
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
```powershell
git diff main_4..showdown_api_2 --stat       # files changed on the feature
git diff main_4...showdown_api_2             # only the feature's own changes (since merge-base)
git log --oneline main_4..showdown_api_2     # commits only on the feature
git log --oneline showdown_api_2..main_4     # commits feature is missing from main
git diff main_4 showdown_api_2 -- src/app/foo.ts   # one file
```
Or just open both folders side by side in VS Code and run each dev server on a
different port: `ng serve --port 4200` (main) / `ng serve --port 4201` (feature).

## Create / remove worktrees
```powershell
# from KPL3-main
git worktree add ..\KPL3-feature showdown_api_2          # existing branch
git worktree add -b new_branch ..\KPL3-new main_4        # new branch off main_4
git worktree remove ..\KPL3-feature                      # delete folder (refuses if dirty; --force overrides)
git worktree prune                                       # clean up records of folders deleted by hand
git worktree move ..\KPL3-feature ..\KPL3-elsewhere
```

## First-time setup of a new worktree
node_modules is not shared. Either:
```powershell
cd ..\KPL3-feature
npm ci                                                   # clean install from lockfile
```
or move/copy an existing node_modules in if package-lock.json is identical.
Gitignored/untracked files (e.g. `src/app/Database/generate-pokemon.ts`) also
need to be copied by hand.

### The `env/` folder (backend secrets)
The backend's env files live in `env/` at the repo root, outside `src/app`, and the
whole folder is gitignored (`/env/`), so a new worktree starts without it. Copy it over:
```powershell
Copy-Item -Recurse C:\Users\Kyle\Documents\GitHub\KPL3-main\env C:\Users\Kyle\Documents\GitHub\KPL3-feature\env
```
| File | Holds | Read by |
|------|-------|---------|
| `env/database.env` | `KPL_DB_HOST`, `KPL_DB_USERNAME`, `KPL_DB_PASSWORD` | `config.py`, `db_connection.py`, `scripts/db/load_pokemon.py` |
| `env/discord.env` | Discord client id/secret/redirect, `SESSION_SECRET`, `FRONTEND_URL` | `config.py` |

`src/app/config.py` raises `Env file not found` if either file is missing.
Until `KPL3-main` has this branch merged, its env files are still in the old spots
(`src/app/Database/.env`, `src/app/Discord_API/.env`): move them into `env/` after the merge.

## Push the feature / open a PR
```powershell
cd ..\KPL3-feature
git push -u origin showdown_api_2
gh pr create --base main_4 --head showdown_api_2
```
`gh` (GitHub CLI) is not installed on this machine. Without it, open the link that
`git push` prints (`https://github.com/freight4/KPL3/pull/new/showdown_api_2`), or go to
the repo's Pull requests tab -> New pull request. Either way:
- Set **base** to `main_4` (not `main`) and **compare** to `showdown_api_2`.
- The big text box is the PR description: put the summary paragraph there (what changed
  and why, what to run after merging, e.g. DB migrations and env files).
- With `gh`, pass it with `--title "..." --body "..."` or `--body-file pr.md`.
- To edit the description later: the "..." menu on the description -> Edit.

## After the feature PR is merged
```powershell
cd KPL3-main
git fetch origin; git merge --ff-only origin/main_4
git worktree remove ..\KPL3-feature
git branch -d showdown_api_2                             # -D if squash-merged
git push origin --delete showdown_api_2                  # optional
```

## Gotchas
- `fatal: 'X' is already checked out at ...` -> that branch is open in the other worktree.
- Don't `git checkout` the other worktree's branch; make a new worktree or switch that folder first.
- `FileNotFoundError: Env file not found ... env\database.env` -> this worktree has no `env/` folder (gitignored, so not shared). See "The `env/` folder" above.
- `git stash` is shared across worktrees (same stash list).
- Deleting a worktree folder by hand? Run `git worktree prune`.
- Windows "access denied" renaming/removing a folder = something has it open
  (VS Code window, terminal cwd, `ng serve`). Close it and retry.
