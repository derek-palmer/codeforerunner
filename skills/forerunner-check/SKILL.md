---
name: forerunner-check
description: Check whether existing documentation is stale relative to the current codebase. Use when the user wants to detect doc drift before a commit, PR, or release.
---

# forerunner-check

Evaluates documentation staleness from two sources: the rule engine (`forerunner check`), which owns dates, and your own reading of the docs against a fresh scan, which owns meaning. Classifies each doc section as CURRENT, STALE, MISSING, or UNVERIFIABLE. Designed for pre-commit hooks, CI gates, and on-demand runs.

## Activate when

User asks to: check docs, detect stale documentation, verify README accuracy, find doc drift, validate docs before a PR/release. Also triggers when `forerunner check` exits non-zero.

## Collect this context

- Rule-engine findings — run `forerunner check --json` and read the JSON on stdout (exit 1 means blocking findings, not a failed command)
- Scan result — run fresh, not cached: run `/forerunner-scan` first and save the result to `.forerunner/scan.md`, or the CLI refuses the check task
- Existing documentation files: `README.md`, `docs/*.md`
- `ignore_patterns` from `forerunner.config.yaml` (if present); the rule-engine JSON does not carry it
- Git diff of changed files (for pre-commit mode)

## Execute

Run `forerunner doc check` — outputs the assembled prompt bundle to stdout. Read this output and execute the documentation task it describes.

Without CLI, get the prompt from the files below. The rules cannot run then: say so in the report, and do not estimate dates yourself.
- `src/codeforerunner/prompts/tasks/check.md`
- `src/codeforerunner/prompts/system/base.md`

## What to check

**From the rule engine** (copy its findings, never re-derive them): doc age · docs out of sync with their code · version audit age, against the configured `tasks.version_audit.stale_after_days` · pattern and version-pin drift

**Your judgment:** README accuracy · API docs accuracy · Diagram accuracy · Undocumented new modules · Docs referencing removed files · Docs Index accuracy (README is STALE when a top-level `docs/*.md` not matching `ignore_patterns` is unlinked, or a `docs/` link points to a missing file)

- Doc-age and out-of-sync findings are STALE, so the Refresh Gate offers them. Prose that still reads correctly does not cancel them.
- Docs listed under `unresolved` are UNVERIFIABLE, never STALE or CURRENT. Mark your own findings on them UNVERIFIABLE too. UNVERIFIABLE docs are not offered for regeneration.
- An audit whose `version_audit` row is UNVERIFIABLE is treated the same way, even when it is not under `unresolved`.
- A null `version_audit` means `tasks.version_audit.enabled` is false: write no row, and do not report a missing audit.
- The `version_audit` row is copied even when it is CURRENT and the audit has other findings; those decide the doc's status.

## Output

Staleness report with file-level classification. Each row names its source: `rule engine (<rule_id>)`, plain `rule engine` for `unresolved` and `version_audit` rows (they have no rule ID), or `agent judgment`. The summary states the configured doc-age and version-audit windows from the JSON, never an assumed number of days. STALE findings include specific mismatch descriptions. Write to stdout or `.forerunner/check-report.md`. Exit non-zero when STALE or MISSING findings exceed threshold.
