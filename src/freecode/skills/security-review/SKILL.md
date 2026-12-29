---
name: security-review
description: Review code for security problems (injection, auth, secrets, unsafe input handling) and fix or report them.
triggers: [security review, security audit, vulnerability, vulnerabilities, xss, sql injection, csrf]
---
# Security review

Work through the code that handles input, auth, files, processes and secrets. For each finding give:
file:line, what can go wrong (a concrete attack), severity (high / medium / low), and the fix.

## Checklist
- **Injection:** SQL built with string formatting (use parameters), shell commands with user input
  (`shell=True`, `exec`, backticks; use argument lists), `eval`/`exec`/`pickle`/`yaml.load` on untrusted data,
  template injection, path traversal (`../` in file names; resolve and check the base folder).
- **Web:** XSS (unescaped HTML, `dangerouslySetInnerHTML`, `innerHTML`), CSRF on state-changing requests,
  open redirects, CORS `*` with credentials, missing security headers, SSRF in URL fetchers.
- **Auth:** missing permission checks on each endpoint, IDs the user can change to reach other users' data,
  weak password hashing (use bcrypt/argon2), tokens without expiry, timing-unsafe comparisons.
- **Secrets:** keys or passwords in code, config, logs, error messages or git history; `.env` not git-ignored.
- **Dependencies:** very old or known-vulnerable versions (`npm audit`, `pip-audit` when available).
- **Errors and logging:** stack traces to users, logging of personal data or tokens.

## Rules
- Prove each finding from the code; no generic advice. Fix the high ones (with a test when practical),
  list the rest. Never print a real secret you find - name the file and line only.
