# 14 — Auto-update

**Goal:** improvements reach the copy you actually use, safely.

## Design
- `freecode update`: if the install is a git clone → `git fetch`, show the new CHANGELOG entries, ask, then
  `git pull --ff-only` + reinstall requirements in the venv; refuse if there are local changes (tell the user).
- At start-up (max once a day, in the background like the scout): check GitHub for a newer version tag and
  show "FreeCode 1.4.0 is available - /update". Setting `update_check` (default on).
- After an update: run the quick self-check (`tests/test_tools.py` subset) and roll back
  (`git reset --keep <old>`) if it fails, telling the user why.
- Works with the private repo through the user's own git credentials.

## Tests
Version comparison, "local changes" refusal, rollback path (temp git repo in the test).
