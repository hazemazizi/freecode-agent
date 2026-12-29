# FreeCode as a GitHub Action

Label an issue `freecode` (or comment `/freecode <task>`) and FreeCode opens a pull request with the fix, using
free models. Comment `/freecode review` on a pull request for a free AI review comment.

## Set-up (any repository)

1. **Keys:** add at least one free provider key as a repository secret (*Settings → Secrets and variables →
   Actions → New repository secret*): `NVIDIA_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `GROQ_API_KEY`,
   `CEREBRAS_API_KEY`, `MISTRAL_API_KEY` or `ZAI_API_KEY` (where to get them: the README's *Free providers*).
   More keys = more fallbacks when one provider is rate limited.
2. **Allow pull requests:** *Settings → Actions → General → Workflow permissions* → tick **Allow GitHub
   Actions to create and approve pull requests** (otherwise `fix` mode can push the branch but not open the PR).
3. **Label:** create an issue label named `freecode`.
4. **Workflow:** add `.github/workflows/freecode.yml`:

```yaml
name: freecode
on:
  issues:
    types: [labeled]
  issue_comment:
    types: [created]
permissions:
  contents: write
  pull-requests: write
  issues: write
jobs:
  freecode:
    if: >-
      (github.event_name == 'issues' && github.event.label.name == 'freecode' &&
       contains(fromJSON('["OWNER","MEMBER","COLLABORATOR"]'), github.event.issue.author_association)) ||
      (github.event_name == 'issue_comment' && startsWith(github.event.comment.body, '/freecode') &&
       contains(fromJSON('["OWNER","MEMBER","COLLABORATOR"]'), github.event.comment.author_association))
    runs-on: ubuntu-latest
    timeout-minutes: 20
    env:
      NVIDIA_API_KEY: ${{ secrets.NVIDIA_API_KEY }}
      GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
      OPENROUTER_API_KEY: ${{ secrets.OPENROUTER_API_KEY }}
    steps:
      - uses: actions/checkout@v5
      - uses: hazemazizi/freecode-agent@v1
```

This repository itself uses `uses: ./` and ignores pull request comments, because a review would then run the pull
request's own code with the repository secrets (see [.github/workflows/freecode.yml](https://github.com/hazemazizi/freecode-agent/blob/main/.github/workflows/freecode.yml)).

### Automatic review of every pull request (optional)

```yaml
on:
  pull_request:
    types: [opened, ready_for_review]
# same permissions, env and checkout as above, then:
      - uses: hazemazizi/freecode-agent@v1
        with:
          mode: review
```

Pull requests from forks get no secrets, so they are not reviewed; every review spends free quota.

## Inputs

| input | default | what it does |
|---|---|---|
| `task` | issue title + body, or the text after `/freecode` | what to do |
| `mode` | `fix` | `fix` = commit on `freecode/issue-<n>`, push, open a PR ("Closes #n", body = FreeCode's summary); `review` = read-only (plan mode) look at the PR diff, one review comment. Comments on a PR always review |
| `max_steps` | `40` | stop after this many model calls |
| `model` | `auto` | e.g. `nvidia:moonshotai/kimi-k3` |
| `github_token` | `github.token` | token for pushing, the PR and comments |

Output: `pr_url`.

## Safety

- Issue and comment text is **untrusted input** (prompt injection). FreeCode only runs when the issue / comment
  / PR author is `OWNER`, `MEMBER` or `COLLABORATOR` — checked in the workflow's `if:` *and* again inside the
  action. A maintainer's `/freecode <task>` on an outsider's issue uses only the maintainer's words.
- The text reaches FreeCode through a file, never pasted into a shell command.
- `permissions:` limited to contents, pull-requests and issues; job timeout 20 minutes.
- In CI FreeCode runs with a fresh settings folder: no model scout, no web tools, no start-up health check.
  Changes under `.github/` are thrown away before committing.
- Keys stay in env; FreeCode never prints them. Review mode cannot edit files or run commands.
- Pull requests opened with the default `GITHUB_TOKEN` don't trigger other workflows (GitHub's rule): close and
  reopen the PR, or pass a personal access token as `github_token`, to run your tests on it.
