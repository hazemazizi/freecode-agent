---
name: write-tests
description: Add or improve automated tests - find the project's test framework, cover the behaviour that matters, run them.
triggers: [unit test, unit tests, add tests, write tests, test coverage, pytest, jest, vitest]
---
# Write tests

1. Find how the project tests today: look for `tests/`, `__tests__/`, `*_test.go`, `*.spec.ts`, `pytest.ini`,
   `pyproject.toml [tool.pytest]`, `package.json` scripts (`test`), `vitest.config.*`, `jest.config.*`.
   Use that framework and its file layout. With no tests yet: pytest (Python), Vitest (Vite / modern JS),
   Jest (older Node), `go test`, `cargo test`.
2. Read the code under test first. List the behaviours worth testing: the normal case, edge cases (empty input,
   zero, None/null, very large, unicode), error handling, and every bug that was fixed recently.
3. One test per behaviour, named after it (`test_parse_returns_empty_list_for_blank_input`). Arrange - act -
   assert; no logic in tests; no sleeps; no network (fake it); temp folders for files.
4. Run the tests. A new test must fail when the behaviour is broken: if in doubt, break the code briefly and
   check that the test catches it, then restore it.
5. Fix the code, not the test, unless the test is clearly wrong. Report how to run the tests.

## Rules
- Don't mock what you own when a real object is cheap; mock time, network, randomness and the file system edges.
- Keep tests fast (whole suite in seconds) and independent of order.
- Never delete or skip an existing test to make the suite pass.
