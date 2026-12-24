# Coding Standards

## Write code that looks like an engineer wrote it

This project is portfolio evidence. It must read as deliberate engineering, not
generated filler. The following are hard rules, not preferences.

- **No emojis** anywhere in the repository: code, comments, docstrings, docs, README,
  commit messages, branch names, PR titles/descriptions, log messages, or UI copy.
  Enforced by a CI check over tracked text files and commit messages.
- **Comments are sparse.** Code should explain itself through naming and structure.
  A comment earns its place only when it explains *why* something non-obvious is done
  (a constraint, a tradeoff, a workaround with a reason), never *what* the next line
  does. If a comment restates the code, delete the comment or rename the code.
  - Bad: `# Get the user by id` above `user = repo.get_by_id(user_id)`.
  - Bad: section banner comments (`# ---- Helpers ----`), commented-out code,
    commented-out imports.
  - Good: `# Open-Meteo timestamps are local to the requested timezone; normalise to
    UTC before storage so provenance stays comparable across providers.`
- **Docstrings only where they add contract information** the signature cannot show:
  public service methods with non-obvious behaviour, provider implementations,
  anything with units, coordinate order, or timezone semantics. One to three lines.
  No docstring on every function, no restating parameter names and types that the
  type hints already declare, no boilerplate "Args/Returns/Raises" blocks unless the
  function genuinely needs them.
- **No placeholder anything in merged code.** No TODO/FIXME/HACK comments (file an
  issue), no stub functions returning dummy data, no `pass` bodies waiting for later,
  no mock data outside tests and explicitly-labelled synthetic data generation, no
  "coming soon" UI. If it is not implemented, it is not in the codebase.
- **No over-abstraction.** Do not create a base class, factory, manager, helper, or
  utility for a single caller. Do not add a config option for something that will
  never be configured. Do not build generic frameworks inside the project. The
  abstractions we have (repository protocols, provider interfaces, envelope, error
  catalogue) exist because they have multiple real implementations or enforce a
  contract; new ones need the same justification in the PR.
- **No dumping-ground files.** No `utils.py`, `helpers.py`, `common.py`, or `misc.ts`
  collecting unrelated functions. Shared code goes in `core/` with a specific name
  (`core/pagination.py`, `core/errors.py`) or stays in its module until a second
  module genuinely needs it.
- **Names are specific and domain-flavoured.** `compute_heat_classification`, not
  `process_data`. `monitoring_rule`, not `item`/`obj`/`data`/`result` when a precise
  name exists. No abbreviations that are not standard in the domain (`cfg`, `mgr`,
  `svc`, `tmp` are banned; `id`, `url`, `crs`, `geojson` are fine).
- **Small, single-purpose functions.** If a function needs a comment to separate its
  sections, split it. Early returns over nested conditionals. Guard clauses first.
- **Match the surrounding code.** New code follows the patterns already in the module
  (error handling, logging fields, naming, test style). Consistency beats personal
  preference, and inconsistency is the fastest way code looks machine-generated.
- **Docs and README are plain and factual.** No marketing language ("blazing fast",
  "seamless", "powerful", "cutting-edge"), no badge walls, no feature lists claiming
  things that do not work yet. State what it does, how to run it, how it is built,
  and what is synthetic. Honesty is the brand.
- **No invented APIs or library behaviour.** Verify function signatures, parameters,
  and return values against installed versions or official docs before using them.
  Code that does not run is worse than no code.
- **Every change is verified.** Run the relevant tests, linter, and typechecker
  before committing, and state what was run in the PR test plan. Never claim
  something works without having executed it.

## Python (backend)

- Type hints on every function signature. mypy strict must pass. No `Any` without a
  comment justifying it; prefer precise types and `Protocol` for interfaces.
- Ruff is linter and formatter (line length 100), including rules against TODO/FIXME
  comments, commented-out code, and `print`. Formatting debates are settled by the
  tool, not review comments.
- Naming: modules/files snake_case with role suffixes (module grammar in
  ARCHITECTURE.md); classes PascalCase; functions/variables snake_case; constants
  SCREAMING_SNAKE_CASE; booleans prefixed `is_`/`has_`/`can_`; private members with a
  single leading underscore.
- One responsibility per file. No business logic in routers. No FastAPI or
  SQLAlchemy types in services. Repositories are the only place queries live.
- Errors: raise typed `AppError` subclasses with a catalogue code. Never raise raw
  strings. Catch only where you add context or recover; never swallow silently,
  never bare `except:`.
- Async: `async`/`await` for I/O. No blocking calls in request handlers; CPU-bound
  geospatial work goes to the Celery worker. External HTTP calls always have timeouts.
- Logging: structured logger from `core/logging.py` with bound fields (requestId,
  analysisId, duration, retry count). Log events, not prose paragraphs. Never log
  secrets, tokens, or PII.
- Imports grouped and sorted by Ruff: standard library, third party, local. No
  wildcard imports. No circular imports; if two modules need each other, the
  boundary is wrong.
- Config only via `core/config.py` settings object. `os.environ` anywhere else
  fails lint.

## TypeScript / Angular (frontend)

- Strict tsconfig (`strict`, `noUncheckedIndexedAccess`, `exactOptionalPropertyTypes`).
  No `any`, no `@ts-ignore` escapes. ESLint + Prettier (printWidth 100, singleQuote,
  trailingComma all) enforced in CI.
- Same comment, emoji, naming, and placeholder rules as the backend. Templates carry
  no commented-out markup.
- Standalone components, Signals for local state, RxJS for streams (including job
  status polling with proper teardown). Reactive Forms for input.
- API types generated from the backend OpenAPI spec; never hand-write envelope types.
- Feature folders mirroring backend modules where practical
  (`features/areas/`, `features/analyses/`, ...). Shared UI in `shared/` only when
  genuinely shared by two or more features.
- Access tokens kept in memory only, never localStorage. Refresh via HttpOnly cookie.
- UI copy is plain and specific. Synthetic data is labelled in the legend and
  tooltips, in words a non-technical reader understands.

## Tests as code

- Test names state behaviour: `test_oversized_polygon_is_rejected`, not `test_area_2`.
- Arrange/act/assert, one behaviour per test, factories for test data instead of
  copied object literals. No comments narrating the test steps.
- Tests follow the same style rules as production code. Sloppy tests signal sloppy
  engineering just as loudly.

## Dependencies

- Pinned via lockfiles (`uv.lock`, `package-lock.json`); CI installs frozen.
- Adding a dependency needs a one-line justification in the PR description.
  Prefer the standard library / existing packages. One library per job; do not add a
  second HTTP client, date library, or validation library beside the existing one.
- External services sit behind interfaces in `integrations/`; vendor SDKs do not
  leak into services (the ICE `nomba-client` / surveytools `brevo-email` pattern).
