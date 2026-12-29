---
name: docs-writer
description: Write or improve documentation - README, usage guides, API docs, changelogs - accurate and easy to scan.
triggers: [readme, documentation, docs, changelog, docstring, docstrings]
---
# Docs writer

1. Read the code and the existing docs first; never document behaviour you have not checked. Run the commands
   you document when you can.
2. Write for the reader's first five minutes:
   - **README:** one-line pitch, what it does (3-5 bullets), install, quick start (copy-paste commands that work),
     configuration, how to run tests, license. Screenshots or a short example output help more than adjectives.
   - **Guides:** task-oriented headings ("Deploy to Render"), numbered steps, expected output, common errors.
   - **API docs:** every public function/endpoint: purpose, parameters (type, default), return value, errors,
     one example.
   - **Changelog:** newest first, grouped Added / Changed / Fixed, user-visible effects, no internal noise.
3. Style: short sentences, active voice, present tense, consistent terms, code in backticks, relative links that
   resolve. Plain words over jargon; define a term the first time.
4. Keep docs next to what they describe and update them in the same change as the code.
