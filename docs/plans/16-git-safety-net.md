# 16 — Git safety net (checkpoints)

**Goal:** roll back further than `/undo`: every turn that changes files leaves a hidden git checkpoint,
without touching your branch, staging area or history.

## Design
- New `src/freecode/checkpoints.py`. In a git repo, before the first file change of a turn: snapshot the working
  tree with a temporary index (`GIT_INDEX_FILE=<tmp> git add -A` → `git write-tree` → `git commit-tree`) and
  store it as `refs/freecode/checkpoints/<n>` with a message: time, prompt (first 80 chars), files changed.
  Untracked files are included; `.gitignore`d files are not.
- `/checkpoints` lists them (number, age, prompt, files). `/rollback <n>` restores those files after a
  confirmation, first saving a checkpoint of the current state (so a rollback can itself be undone).
  `/rollback <n> <path>` restores a single file.
- Keep the last 50 per repo (prune older refs). Not a git repo → existing `/undo` behaviour, plus a hint
  "run `git init` to get checkpoints".
- Never runs `git commit`, `checkout`, `stash` or anything that changes branches/index.

## Tests
Temp git repo: checkpoint created per turn, branch/index untouched (`git status` identical), rollback of all
files and of one file, rollback undo, pruning, non-git folder.
