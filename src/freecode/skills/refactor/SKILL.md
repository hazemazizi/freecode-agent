---
name: refactor
description: Restructure code without changing behaviour - small safe steps, tests before and after, no feature creep.
triggers: [refactor, refactoring, clean up, cleanup, restructure, simplify]
---
# Refactor

1. Define the goal in one sentence (e.g. "split cli.py's 600-line main into one function per command").
2. Make sure behaviour is pinned down: run the existing tests; if the code you will touch has none, add
   characterization tests first (they record what it does today, right or wrong).
3. Change in small steps, each one leaving the code working: rename, extract function, move, inline, replace
   conditionals with lookups, remove dead code. Run the tests after every few steps.
4. Keep the public interface (function names, CLI flags, file formats, API responses) unless the user asked to
   change it; if it must change, update every caller in the same change.
5. No behaviour changes or new features mixed in. Bugs you notice: list them at the end instead of fixing them
   silently.
6. Finish with the tests green and a short summary: what moved where, and why it is simpler now.
