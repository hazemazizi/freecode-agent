# 01 — Tests on GitHub (CI) + badge

**Goal:** every push runs the test suites on Windows and Linux, and the README shows a green "tests" badge.
Recruiters see at a glance that the project is tested.

## Step 1 — workflow file
Create `.github/workflows/tests.yml`:

```yaml
name: tests
on:
  push:
    branches: [main]
  pull_request:
jobs:
  test:
    strategy:
      fail-fast: false
      matrix:
        os: [ubuntu-latest, windows-latest]
        python: ["3.10", "3.14"]
    runs-on: ${{ matrix.os }}
    env:
      PYTHONUTF8: "1"
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-python@v6
        with:
          python-version: ${{ matrix.python }}
      - run: pip install -r requirements.txt
      - run: python tests/test_tools.py
      - run: python tests/test_routing.py
      - run: python tests/test_e2e.py
```
Don't change any other file in this step.

## Step 2 — badge
At the top of `README.md`, right under the title line, add:
`[![tests](https://github.com/hazemazizi/freecode-agent/actions/workflows/tests.yml/badge.svg)](https://github.com/hazemazizi/freecode-agent/actions/workflows/tests.yml)`

## Step 3 — push and check
`/commit`, `git push`, then open the repo's **Actions** tab on GitHub: all 4 jobs should turn green.
If one fails, paste its error log into FreeCode: "CI fails on windows-latest / Python 3.14 with this error: … fix it".
(While the repo is private the badge only shows to you; it works for everyone once the repo is public.)

**Later:** every new test file (plans 02–04) gets its own `- run: python tests/<file>.py` line here.

**Done when:** the Actions tab shows 4 green jobs and the README shows the badge.
