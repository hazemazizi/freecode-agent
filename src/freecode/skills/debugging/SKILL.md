---
name: debugging
description: Find and fix the root cause of a bug or error - reproduce, isolate, fix, prove it with a test.
triggers: [bug, crash, crashes, traceback, stack trace, exception, not working, doesn't work]
---
# Debugging

1. **Reproduce** it first: run the failing command, test or page and read the whole error (the first error in
   the output, not the last). No reproduction = no fix yet; ask for the exact steps if needed.
2. **Locate:** follow the traceback to your code; read the functions involved; check recent changes
   (`git diff`, `git log -5`). Form one hypothesis at a time and test it cheaply (a print/log line, a tiny
   script, a narrower test).
3. **Root cause:** explain why it happens, not only where. Fix the cause, not the symptom (no blanket
   try/except, no sleeps, no special-casing the failing input).
4. **Prove it:** add a test that fails before the fix and passes after; run the related tests and the original
   reproduction again.
5. Remove temporary debug output. Report: cause, fix, how it was verified.

## Common causes worth checking
off-by-one and empty inputs, None/undefined, wrong types from JSON/env vars, encoding (UTF-8 vs cp1252 on
Windows), paths and working directory, async code not awaited, stale caches/builds, version mismatches between
installed and expected packages, environment differences between the user's machine and yours.
