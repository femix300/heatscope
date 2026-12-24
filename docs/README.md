# HeatScope Engineering Docs

These docs are the standard for this project. If code and docs disagree, fix one of
them in the same PR. Drift is a bug (lesson from ICE and NACOS, where docs ran ahead
of, or behind, the code).

Adapted from the NACOS-OAU backend docs system, plus the conventions Peter already
uses in ICE and surveytools. See ADOPTION_NOTES.md for what was kept, adapted, or
dropped and why.

## Reading order

Read top to bottom before writing code. After that, each file stands alone as the
reference for its topic.

1. [ARCHITECTURE.md](ARCHITECTURE.md) - system shape, module grammar, layering and
   dependency rules, async pipeline, geospatial rules.
2. [API_CONVENTIONS.md](API_CONVENTIONS.md) - the HTTP contract: versioning,
   envelope, error code catalogue, pagination, status codes.
3. [CODING_STANDARDS.md](CODING_STANDARDS.md) - how code is written in Python and
   TypeScript, including the anti-slop rules: no emojis, sparse comments, no
   placeholders, no over-abstraction.
4. [ADDING_A_FEATURE.md](ADDING_A_FEATURE.md) - the step-by-step recipe for a new
   feature; also the definition of done.
5. [TESTING.md](TESTING.md) - test pyramid, what must be tested, determinism rules.
6. [SECURITY.md](SECURITY.md) - authentication, authorization, input safety,
   secrets and supply chain baseline.
7. [ENVIRONMENT.md](ENVIRONMENT.md) - configuration rules and the full variable
   catalogue, secret handling, per-environment differences.
8. [GIT_WORKFLOW.md](GIT_WORKFLOW.md) - branch naming, Conventional Commits, PR
   structure, merging. Solo-adapted from the NACOS team workflow.
9. [CI_AND_HOOKS.md](CI_AND_HOOKS.md) - enforcement: local hooks, GitHub Actions
   jobs, branch protection, failure policy.
10. [ADOPTION_NOTES.md](ADOPTION_NOTES.md) - where these rules came from: what was
    kept, adapted, or dropped from NACOS, ICE, and surveytools, and the gaps this
    system fixes. Read it when a rule looks arbitrary; the reason is probably there.

The agent-facing summary of all of this lives in [../SKILL.md](../SKILL.md). When a
rule here changes, update SKILL.md in the same PR. CI checks this for rule changes.

## Ground rules (non-negotiable)

1. Python type hints everywhere; mypy strict passes. No `Any` escapes without a
   comment explaining why. Angular TypeScript strict, no `any`.
2. Validate every external input with Pydantic at the boundary (body, query, params).
   Reject invalid input; never coerce silently.
3. Never read `os.environ` outside `backend/app/core/config.py`. Settings are
   Pydantic-validated and fail fast at startup.
4. Never log secrets or PII. Structured JSON logging only; no `print` in backend code.
5. Every HTTP response uses the standard envelope. Every error goes through the
   central exception handlers. Handlers raise typed errors; they never hand-build
   error responses.
6. Services contain business logic and depend on repository protocols, not on
   FastAPI types or SQLAlchemy sessions. Repositories own persistence.
7. Dependencies flow one way: router -> service -> repository -> database.
   External services (weather data, email, storage) sit behind interfaces in
   `backend/app/integrations/`; vendor SDKs never leak into services.
8. Every feature ships with unit tests; endpoint behaviour ships with integration
   tests. A PR without tests for new behaviour is not ready.
9. Dependencies are pinned via lockfiles (`uv.lock`, `package-lock.json`).
   Adding a dependency needs a one-line justification in the PR.
10. Synthetic data is labelled synthetic everywhere: API responses, UI legends,
    reports, README. Never presented as measurements.
11. Docs updated in the same PR as the code they describe.
12. CI must be green before merge. No exceptions, no `--no-verify` without a
    fix-forward commit immediately after.
13. No emojis anywhere in the repository, commit messages, branch names, or PRs.
    Comments are sparse and explain why, never what. No TODO/FIXME, placeholders,
    or stub implementations in merged code. The codebase must read as deliberate
    engineering, not generated filler. See CODING_STANDARDS.md.
14. Branches are `<type>/<short-kebab-description>` off main, one concern each,
    deleted after merge. Commits are Conventional Commits with a scope. See
    GIT_WORKFLOW.md.

## Documentation standards

These docs are part of the product. A reviewer judging this project will read them,
so they are held to the same standard as the code.

- **One topic per file.** Each file owns its subject completely. If a rule belongs
  to two files, it is written once in the file that owns it and linked from the
  other. Duplicated rules drift apart; linked rules cannot.
- **Filenames are SCREAMING_SNAKE_CASE** with a `.md` extension, matching the NACOS
  convention: `API_CONVENTIONS.md`, not `api-conventions.md` or `ApiConventions.md`.
  The index file is `README.md`. New docs follow the pattern or do not get added.
- **Cross-link, do not duplicate.** Link to the owning section by file and heading.
  A link that rots (renamed file, renamed heading) is fixed in the PR that renames
  it.
- **Prescriptive, not descriptive.** Docs state what must happen, with the reason
  where the reason is not obvious. "We generally prefer tests" is not a rule.
  "A PR without tests for new behaviour is not ready" is.
- **Tables, checklists, and examples over prose.** A variable catalogue is a table.
  A recipe is a numbered checklist. A naming rule shows good and bad examples.
  Long paragraphs explaining what a table could show are rewritten as tables.
- **Specific values, not vibes.** Limits, defaults, timeouts, and thresholds are
  written as numbers with units. "Reasonable limits" is not documentation; the
  number in ENVIRONMENT.md is.
- **Plain factual tone.** No marketing language, no emojis, no exclamation marks,
  no claiming behaviour that is not implemented. If something is planned rather
  than built, the doc says so and names the phase or trigger, the way
  CI_AND_HOOKS.md handles deferred items.
- **No placeholders.** No "to be written" sections, no stub files, no TODO markers
  in docs. A section either says something true and useful or does not exist yet.
  An empty doc file is worse than a missing one because it looks like coverage.
- **Templates live with the rule.** The PR description template lives in
  GIT_WORKFLOW.md, the commit format beside the commit rules, the adding-a-variable
  checklist in ENVIRONMENT.md. A template separated from its rule stops being used.
- **Length follows content.** A doc is as long as its rules require and no longer.
  Padding a doc to look thorough is the documentation form of generated filler and
  is treated the same way.

### Docs in the same PR

- Code and the docs describing it change together. A PR that changes behaviour,
  configuration, conventions, or workflow without the corresponding doc change is
  incomplete, and self-review rejects it.
- The reverse also holds: a doc change that describes behaviour the code does not
  have yet is not merged ahead of the code. Docs describe the system as it is, plus
  explicitly-labelled plans with triggers. This is the ICE lesson: its engineering
  doc prescribed a folder structure that never existed, and the doc stopped being
  trustworthy.
- Mechanical guards back this up where they can: CI fails a PR that changes
  `core/config.py` without `.env.example` and ENVIRONMENT.md, and a PR that changes
  these rules without SKILL.md. Everything else is self-review discipline.

### Proposing a rule change

Rules are not permanent, but they change deliberately, never by silent exception.

1. Open a `docs/` branch and PR that changes the rule in its owning file, SKILL.md,
   and any file that links to it.
2. The PR summary states the problem the current rule causes, with a concrete
   example from the codebase, and what the new rule is. "This is annoying" is not
   a reason; "this rule forced X, which caused Y" is.
3. If the rule is enforced by tooling, the same PR updates the tool configuration,
   hook, or CI check. A rule change that leaves enforcement enforcing the old rule
   is incomplete.
4. If existing code violates the new rule, the PR either fixes the violations or
   files issues for them and says so in the risk section. A new rule that the
   codebase immediately breaks teaches everyone to ignore it.
5. Merging the PR is the decision. From that commit, the new rule is the standard
   and code is judged against it.

One-off exceptions do not exist. If a situation genuinely does not fit a rule,
either the rule changes through the process above, or the code changes to fit the
rule. A comment saying "exception to the rule" is a sign the process was skipped.

## How these docs are enforced

A rule nobody checks is a suggestion. Each rule below names its enforcement, in
descending order of strength: tooling that blocks the commit or merge, CI that
blocks the PR, and self-review for what tools cannot judge.

| Rule | Enforced by |
| --- | --- |
| Formatting (Ruff, Prettier) | pre-commit hook on staged files; CI format check |
| Lint rules, banned patterns (`print`, TODO/FIXME, commented-out code, `os.environ` outside config) | Ruff/ESLint in hook and CI |
| Type strictness (mypy strict, TypeScript strict) | CI backend and frontend jobs |
| Tests pass, integration tests against PostGIS | CI backend job with service container |
| Frontend builds, API client matches OpenAPI contract | CI frontend job |
| No secrets committed | gitleaks in CI security job; rotation policy in ENVIRONMENT.md |
| Dependencies pinned, frozen installs | `uv sync --frozen`, `npm ci` in CI; lockfiles reviewed in PRs |
| Dependency vulnerabilities | CI audit step; Dependabot weekly PRs |
| No emojis in files or commit messages | `tools/check_no_emoji.py` in hook and CI style job |
| Branch name format | CI style job on pull requests |
| Conventional Commits, commit and PR title format | commit-msg hook; CI style job for PR titles |
| Config, `.env.example`, and ENVIRONMENT.md change together | CI style job path check |
| Rule changes update SKILL.md | CI style job path check |
| Docker stack builds and starts | CI docker job with health smoke check |
| Main stays deployable, PRs required, squash only | GitHub branch protection (see CI_AND_HOOKS.md) |
| Envelope and error-code contract | Integration tests asserting response shape; API client generation |
| Layering (router -> service -> repository), ownership checks, default-deny auth | Integration tests for 401/403 and cross-user access; self-review |
| Tests ship with behaviour | Self-review against ADDING_A_FEATURE.md; CI proves they pass, review proves they exist and mean something |
| Comment quality, naming, no over-abstraction, docs tone | Self-review against CODING_STANDARDS.md. Tools cannot judge this; the reviewer must. |
| Synthetic data labelled, provenance recorded | Integration tests on analysis results; self-review of UI copy and README |

Where enforcement is self-review, the PR test plan and summary are the evidence.
"I checked" with nothing written down is not evidence.

## Quality gates before merge

Lint, typecheck, unit tests, integration tests where endpoints or DB behaviour
change, frontend build, security and style jobs, docker smoke check, docs updated.
All of it green in CI, plus self-review completed. See CI_AND_HOOKS.md for the job
definitions and GIT_WORKFLOW.md for the PR structure.
