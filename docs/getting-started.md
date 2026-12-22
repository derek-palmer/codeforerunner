# Getting Started

`codeforerunner` ships a prompt pack as the core product, wrapped by a `forerunner` CLI, MCP server, pre-commit/CI hook wiring, and a PyPI package. Use the CLI to assemble bundles and serve prompts over MCP — or use the prompts manually with your editor/agent.

## Install

```bash
pipx install codeforerunner   # recommended — isolated environment
pip install codeforerunner    # alternative
forerunner --help
```

From source:

```bash
git clone https://github.com/derek-palmer/codeforerunner
cd codeforerunner
python -m pip install -e .
```

## Use Manually

Prompts are in `src/codeforerunner/prompts/` (source) or retrieved via `forerunner doc <task>`.

1. Put `system/base.md` in your agent's system or project instructions.
2. Read `partials/context-format.md` for context shape.
3. Gather target repo file tree plus relevant config, manifest, entrypoint, and docs files.
4. Run `tasks/scan.md` first.
5. Feed the scan result into one downstream task prompt. For tasks that write docs (readme, api-docs, diagrams, flows, stack-docs, version-audit, init-agent-onboarding), also include `partials/output-rules.md`.

## Example Flow

```text
base.md + context-format.md + target repo context + scan.md
→ scan result
→ readme.md or stack-docs.md or check.md
→ Markdown output
```

## What To Include In Context

- Full file tree, respecting ignore rules.
- Root manifests and lockfiles.
- Build/test/lint config.
- Entry points and key modules.
- Existing docs when updating or checking documentation.

## Use The CLI

```bash
forerunner doc scan                 # prints base + partials + tasks/scan.md to stdout
forerunner scan                     # shortcut for `forerunner doc scan`
forerunner init                     # resolves init-agent-onboarding bundle
forerunner init --agents-only       # explicit: AGENTS.md onboarding bundle only
forerunner init --full              # prepends scan bundle before onboarding (scan-first per SPEC V2)
forerunner refresh                  # output scan + check + all doc-task bundles in sequence
forerunner doctor                   # health report: skill parity, config
forerunner doctor --fix             # write starter forerunner.config.yaml if absent
forerunner install codex --check    # dry-run the skill installer for Codex target
forerunner install claude           # idempotent write into ~/.claude/plugins/...
forerunner check                    # run drift rules; silent no-op without forerunner.config.yaml
forerunner check --json             # same rules, as JSON on stdout for the check task
forerunner mcp-server               # serve prompt bundles as MCP tools over stdio JSON-RPC
```

## Configuration

Generate a starter config:

```bash
forerunner doctor --fix
```

Or copy `forerunner.config.yaml.example` to `forerunner.config.yaml` at the repo root. When the file is absent, `forerunner check` exits 0 silently and the pre-commit/CI hooks do nothing. The schema has these groups:

- `approaching_eol_threshold_months`: integer (default 6).
- `ignore_patterns`: list of glob patterns.
- `tasks.version_audit`: `enabled`, `stale_after_days`, `fetch_live_eol_data`.
- `tasks.check`: `block_on` / `warn_on` severity lists, `enabled_rules` (allowlist of rule IDs; omit for all), `ignore_paths` (fnmatch globs of docs to skip; also excluded from the source code that `RS2-readme-out-of-sync` looks at), and `staleness` (opt-in doc-age and out-of-sync rules, see below).

### How `block_on` and `warn_on` gate `forerunner check`

Every check rule declares a severity (`HIGH`, `MEDIUM`, or `LOW`), and each violation carries the severity of the rule that produced it. The doc-age rule `RS1-stale-doc` and the out-of-sync rule `RS2-readme-out-of-sync` are `MEDIUM`; every other built-in rule is `HIGH`.

- `block_on` (default `[HIGH, MEDIUM]`): violations at these severities are printed with a `[BLOCK <severity>]` tag and make `forerunner check` exit 1.
- `warn_on` (default `[LOW]`): violations at these severities are printed with a `[WARN <severity>]` tag but do not fail the run. When every violation is warn-tier, `forerunner check` exits 0.
- Each of `HIGH`, `MEDIUM`, and `LOW` must appear in at least one list. A severity in neither list is rejected when the config loads, so it can never pass silently. If a severity appears in both lists, it blocks.

With the default config, every built-in rule blocks. To report a severity without failing the build, move it to `warn_on` (for example `block_on: [HIGH]`, `warn_on: [MEDIUM, LOW]` makes those two rules warn-only).

Exit codes: `0` means no blocking violations (warnings may still be printed), `1` means at least one `block_on` violation was found, and any other non-zero code (currently `2`) means the check could not run.

Invalid YAML, unknown severity levels, or a severity missing from both lists surface as a `ConfigError`, and `forerunner check` exits 2.

### Flag stale docs with `staleness`

`RS1-stale-doc` flags docs that have gone too long without an update. It is opt-in: without this block the rule does not run. The same block turns on [`RS2-readme-out-of-sync`](#flag-readme-when-code-has-moved-on), which can also cover [other docs](#watch-the-code-each-doc-covers).

```yaml
tasks:
  check:
    staleness:
      stale_after_days: 90   # required, positive integer
```

A doc is flagged once its age in whole days exceeds `stale_after_days`; at exactly 90 days it still passes. The rule covers the same docs as the others (`README.md` and `docs/**/*.md`). Use `ignore_paths` for docs that are not meant to change, such as ADRs. If you set `enabled_rules`, add `RS1-stale-doc` to it as well, or the rule stays off.

The doc's date is resolved in this order:

1. The `forerunner_updated` stamp in its frontmatter.
2. The date of the last commit that touched it. Uncommitted edits do not count, so a pre-commit hook still sees the old date.
3. Unknown, when there is no valid stamp and the doc is not in the current commit. Docs of unknown age are never flagged.

**CI needs full history.** `actions/checkout` fetches only the latest commit by default, which makes every doc look freshly updated. With `staleness` configured and either rule enabled, `forerunner check` exits 2 on a shallow clone instead of passing. Set `fetch-depth: 0` on the checkout step of the workflow that runs the check or the composite action:

```yaml
steps:
  - uses: actions/checkout@v6.0.2
    with:
      fetch-depth: 0
```

### Flag README when code has moved on

`RS2-readme-out-of-sync` flags `README.md` when the newest commit touching source code is later than the last commit touching README. It runs whenever `staleness` is configured, needs full history in the same way, and ignores `stale_after_days`. If you set `enabled_rules`, add `RS2-readme-out-of-sync` to it to turn the rule on, or leave it out to run `RS1-stale-doc` alone.

Both dates come from git, never from the `forerunner_updated` stamp, so committing a hand edit to README clears the violation. A commit that changes code and README together does not trigger it.

Every file counts as source code except:

- Markdown files at the repo root, everything under `docs/`, and any `README.md` in a subdirectory.
- Everything under `.forerunner/`.
- Paths matching `ignore_paths`. Add globs here for files README does not describe, such as `tests/*` or lockfiles. `*` also matches `/`.

Uncommitted edits do not count. If you run the check as a pre-commit hook, the commit that updates README is still flagged; run it with `SKIP=forerunner-check git commit`, or move `MEDIUM` to `warn_on`.

### Watch the code each doc covers

By default `RS2-readme-out-of-sync` checks only README. Add a `watch` mapping to check other docs, each against the code it describes:

```yaml
tasks:
  check:
    staleness:
      stale_after_days: 90
      watch:
        docs/api.md: ["src/**/routes/**", "src/**/handlers/**"]
        docs/stack.md: ["pyproject.toml", "src/**/config*"]
```

Suppose `docs/api.md` was last committed on June 1. A June 10 commit to `src/build.py` matches none of its globs, so the doc still passes. A June 12 commit to `src/app/routes/users.py` does match, and the check fails until you commit an update to `docs/api.md`:

```text
docs/api.md:1: [BLOCK MEDIUM] RS2-readme-out-of-sync: watched code last committed 2026-06-12 09:30:00 UTC, after docs/api.md was last committed 2026-06-01 14:00:00 UTC
```

- **Keys** are doc paths relative to the repo root, with forward slashes. A key that names a missing file is a config error, and `forerunner check` exits 2.
- **Globs** are relative to the repo root too. `*` stops at `/` and `**` spans directories, so `src/**/config*` matches both `src/config.py` and `src/app/config.py`. This differs from `ignore_paths`, where `*` also matches `/`.
- **A glob that matches no tracked file** is reported as an `RS2-readme-out-of-sync` violation against `forerunner.config.yaml`, because it is usually a typo or a path that moved. Staged files count as tracked, even before the first commit. Outside a git repository, a `watch` mapping cannot be checked and `forerunner check` exits 2. The doc's other globs are still checked.
- **Docs without an entry** are not checked by this rule. `RS1-stale-doc` still applies to them.
- **README** without an entry is compared against all source code, as described above. With an entry, only its globs count.
- **`ignore_paths`** skips a watched doc, but does not filter its globs: a doc that watches `tests/**` is checked even if `tests/*` is ignored for README.

## Rule Findings And Agent Findings

`forerunner check` runs the rules. The check task (`/forerunner-check`, or `forerunner doc check`) is an agent task that reads the rules' findings, adds its own, and writes `.forerunner/check-report.md`. Each row in the report names its source:

| Source | What it finds | Status |
|--------|---------------|--------|
| Rule engine | Doc age (`RS1-stale-doc`), docs behind their code (`RS2-readme-out-of-sync`), pattern drift, and version-pin drift | `STALE` |
| Rule engine | Age of `docs/version-audit.md`, against `tasks.version_audit.stale_after_days` (default 30) | `STALE` or `CURRENT`; `MISSING` if there is no audit; `UNVERIFIABLE` if its age or the window cannot be determined; no row if `tasks.version_audit.enabled` is false |
| Rule engine | Docs whose freshness could not be resolved, docs with no commit to compare with their code, and `watch` globs that match no file | `UNVERIFIABLE` |
| Agent judgment | Whether the text still matches the code: setup steps, env vars, endpoints, diagrams, undocumented or removed modules | Any |

The rule engine owns dates and the agent never works them out itself. A doc with a `STALE` row from either source is stale, even if the agent finds the text accurate. The report also states the configured windows.

If a date rule could not judge a doc, everything found in it is reported as `UNVERIFIABLE`, including pattern drift and the agent's findings. A new README, for example, has no commit to compare with its code, even if it is stamped. Commit it and the next check can judge it. The exception is a doc that another date finding already shows to be stale: it stays `STALE`.

`/forerunner-refresh` offers `STALE` and `MISSING` docs for regeneration. `UNVERIFIABLE` docs are reported but not offered, because an unknown date is not evidence that a doc is stale. README is normally rebuilt whenever another doc is, to keep its index of docs current, but not while it is `UNVERIFIABLE`.

The agent gets the rule findings from `forerunner check --json`, which prints one JSON object to stdout: the violations in `findings`, docs a date rule could not judge in `unresolved`, the version audit's status in `version_audit`, and both windows. Exit codes are the same as without the flag. If the check could not finish, `error` says why, `findings` keeps what the earlier rules found, and every other doc the staleness rules cover is listed as `unresolved`, except a version audit whose stamp already shows it to be stale.

The version audit's age appears only in this JSON. It is not a drift rule, so it never affects the exit code. It is reported even without `forerunner.config.yaml`, when no rules run.

## Generated Doc Frontmatter

Docs written by the readme, api-docs, diagrams, flows, stack-docs, version-audit, and init-agent-onboarding tasks (`README.md`, `docs/*.md`, `AGENTS.md`, `CONTEXT.md`) start with a freshness stamp:

```yaml
---
forerunner_updated: 2026-08-26T15:25:20Z
forerunner_task: readme
---
```

- `forerunner_updated` is the ISO-8601 UTC time codeforerunner last generated the file; `forerunner_task` is the task that wrote it.
- The stamp records last generation, not last edit. Hand-editing a generated doc leaves the stamp as-is; do not bump it yourself.
- Keep the block as the first thing in the file and do not duplicate it. You may add your own frontmatter keys to the same block; regeneration replaces only the two `forerunner_*` values in place.
- Internal `.forerunner/` artifacts are not stamped.
- The version audit no longer carries a prose `Generated:` line; its date lives in the stamp.

## What Not To Do

- Do not assume Docker or a Makefile exists in this repo.
- Do not accept generated docs until claims match target repo files.

## Next References

- Prompt composition: `docs/prompt-guide.md`
- Editor setup: `docs/editor-agent-setup.md`
- Issue tracker: `github.com/derek-palmer/codeforerunner/issues`
