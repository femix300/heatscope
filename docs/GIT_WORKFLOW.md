# Git Workflow

Solo-adapted from the NACOS team workflow: keep the parts that create portfolio
signal and self-review discipline, drop the parts that would block a solo developer
(mandatory approving review, long-lived develop branches).

## Branches

- `main` is always deployable. No direct commits to main. No long-lived `develop`,
  `staging`, or personal branches. Trunk-based development with short-lived branches.
- Every branch is created from an up-to-date `main`, does one thing, and is deleted
  after merge. If a branch lives longer than a few days, it is probably too big:
  split it.
- Branch name format: `<type>/<short-kebab-description>`, optionally prefixed with
  an issue number: `<type>/<issue>-<short-kebab-description>`.
  Lowercase only, hyphens only, no underscores, no spaces, no emojis, no initials,
  no dates. Keep it under about 50 characters. The description says what the branch
  does, not who wrote it or that it is a work in progress.

| Type | Use for | Example |
| --- | --- | --- |
| `feature/` | New functionality | `feature/area-geometry-validation` |
| `fix/` | Bug fix | `fix/analysis-retry-duplicate-results` |
| `refactor/` | Behaviour-preserving restructure | `refactor/extract-weather-provider` |
| `test/` | Tests only | `test/monitoring-alert-dedup` |
| `docs/` | Documentation only | `docs/api-error-catalogue` |
| `chore/` | Tooling, deps, config | `chore/upgrade-fastapi` |
| `ci/` | CI/hooks changes | `ci/add-gitleaks-scan` |
| `perf/` | Performance work | `perf/grid-generation-crs-transform` |

Good: `feature/monitoring-rules`, `fix/refresh-token-rotation`,
`docs/adding-a-feature-checklist`.
Bad: `peter-branch`, `new-feature-2`, `fix-stuff`, `feature/HeatScope_Auth_FINAL`,
`wip`, `test123`, anything with an emoji.

## Commits

Conventional Commits, enforced by a commit-msg hook:

```
type(scope): imperative lowercase summary

Optional body explaining why, wrapped at 72 characters.
Bullet points are fine. Reference issues in the footer.

Closes #123
```

- Types: `feat`, `fix`, `docs`, `style`, `refactor`, `perf`, `test`, `build`, `ci`,
  `chore`, `revert`.
- Scope is the module or area touched: `api`, `auth`, `areas`, `analyses`, `backend`, `core`, `monitoring`,
  `alerts`, `api-keys`, `weather`, `workers`, `frontend`, `ci`, `docs`, `db`. One scope; if a
  commit needs two scopes, it is probably two commits.
- Summary: imperative mood ("add", "fix", "remove", not "added"/"adding"), lowercase
  after the colon, no trailing period, aim for 72 characters or less.
- Body explains why when it is not obvious from the summary. It does not restate the
  diff file by file.
- No emojis anywhere in commit messages. No "update code", "fix bug", "changes",
  "final version", or other content-free summaries.
- Small, logical commits: each commit compiles, passes its relevant tests, and could
  be reverted on its own. Do not mix a refactor with a behaviour change. Do not
  commit generated files, `.env`, editor files, or unrelated formatting churn.
- Examples:
  - `feat(analyses): add idempotency key handling`
  - `fix(workers): stop duplicate alerts on task retry`
  - `refactor(weather): extract provider protocol`
  - `test(areas): cover oversized polygon rejection`
  - `docs(api): document error code catalogue`

## Pull requests

- One concern per PR. Small and reviewable beats complete and sprawling. If the diff
  is hard to review in one sitting, split it into stacked PRs.
- PR title follows Conventional Commits, same rules as commit summaries.
- Description uses exactly these sections, plainly written, no emojis, no marketing
  language, no generated filler:

```markdown
## Summary
What changed and why, in a few sentences.

## Test plan
Commands run and their results. New tests added, named specifically.

## Risk / notes
Migrations, env changes, breaking changes, anything a reviewer should look at twice.
Write "None" if there is genuinely nothing.
```

- Link the issue if one exists. Mark the PR as draft until CI is green and
  self-review is done.
- Self-review before requesting merge: read the full diff as a reviewer would.
  Check correctness, tests, security (auth, ownership, validation, PII in logs),
  API contract consistency, comment quality, and docs updates. Formatting is the
  tools' job, not the review's.
- Respond to every review comment, even solo self-review notes. Unresolved threads
  block merge.

## Merging and history

- Squash merge into main, using the PR title as the commit message, so main reads as
  one logical commit per PR. Delete the branch after merge.
- Rebase your branch on main (or merge main in) if it falls behind or conflicts.
  Never force-push main. Force-push only your own feature branch, with
  `--force-with-lease`.
- Reverts are normal commits (`revert(scope): ...`), not history rewrites.
- Release tags, when deployment starts, are semantic versions: `v0.1.0`, `v1.0.0`.
  No other tags.

## Definition of done

CI green, tests added or updated, docs updated in the same PR, env/migration notes
in the PR description, self-review completed, branch deleted after merge.

## Templates (enforced by tooling, not memory)

The structure above is not left to memory. Two template files live in the repo root
and are set up in Phase 1:

- `.github/PULL_REQUEST_TEMPLATE.md` - GitHub pre-fills every PR description with the
  Summary / Test plan / Risk sections. Delete the guidance comments as you fill it in;
  a PR submitted with template comments still in it is not ready.
- `.gitmessage` - commit message template, enabled with
  `git config commit.template .gitmessage`. It carries the subject format, the scope
  list, and reminders for body and footer. Lines starting with `#` are stripped by git.

## Worked examples

Commit with body and footer:

```
feat(analyses): add idempotency key handling

Analysis submission can be retried by clients and by the frontend
polling flow. Without a key, a retry creates a second job and a
second set of result cells for the same request.

Store the client-supplied key on the analysis row with a unique
constraint per user. A repeat submission returns the original job
instead of enqueueing a new one.

Closes #42
```

Small commit, subject only (body not needed when the why is obvious):

```
fix(alerts): exclude disabled rules from scheduled evaluation
```

PR description, filled in properly:

```markdown
## Summary
Adds idempotency key handling to analysis submission. A repeat POST with the
same key returns the original job instead of creating a duplicate. The key is
stored on the analysis row with a per-user unique constraint.

## Test plan
- `uv run pytest tests/unit/analyses tests/integration/test_analyses_api.py`
  (14 passed, including new duplicate-submission and cross-user key tests)
- `uv run ruff check . && uv run mypy app` (clean)
- Manual: submitted the same analysis twice from the dashboard, one job created.

## Risk / notes
Migration adds `idempotency_key` column and unique index. Existing rows get
NULL, which Postgres treats as distinct, so no backfill is needed.
```

What not to submit: a PR titled "Update analyses", a description that says "fixed
stuff and added features", a test plan that says "tested locally" with no commands,
emoji section headers, or a summary generated from the diff that lists every file
changed. The description explains intent and verification; the diff already shows
what changed.
