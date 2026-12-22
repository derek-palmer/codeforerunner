# Task: Check Documentation Staleness

Evaluates whether existing documentation is stale relative to the current codebase.
Designed for manual agent use now and future hook/CLI wrappers later.

Two sources feed the report. The rule engine (`forerunner check`) owns dates: doc age,
out-of-sync docs, version-audit age, and pattern drift. You own meaning: whether the prose
still describes the actual behavior. Never work out a doc's age or compare commit dates yourself.

## Input
- Rule-engine findings: the JSON printed by `forerunner check --json` (see Step 1)
- Scan result (run fresh)
- Existing documentation files (README.md, docs/*.md)
- `ignore_patterns` from `forerunner.config.yaml` (if present); the JSON does not carry it, so read the file
- Git diff of changed files (if running from pre-commit hook)

## Step 1: Read the Rule-Engine Findings
Run `forerunner check --json` from the repo root and read the JSON on stdout. Exit code 1 means
blocking findings, not a failed command; exit code 2 means `error` is set.

| Field                       | Use in the report                                                   |
|-----------------------------|---------------------------------------------------------------------|
| `findings[]`                | One row each, with the given `status`, `rule_id`, and `message`     |
| `unresolved[]`              | One UNVERIFIABLE row each: a date rule could not judge the doc      |
| `version_audit`             | One row with the given `status` and `message`; null means no row    |
| `staleness_window_days`     | The doc-age window; null means not configured, or unknown if `error` says the config is invalid |
| `version_audit_window_days` | The version-audit window; null means the config could not be read   |
| `configured`                | false means no `forerunner.config.yaml`: no drift rules ran, and the version-audit window is the built-in default |
| `error`                     | Non-null means the rules did not finish; quote it in the report     |

A null `version_audit` means `tasks.version_audit.enabled` is false: write no row for it, and do not
report a missing audit or recommend one.

When `configured` is false, still copy the `version_audit` row: the audit is on by default, so a MISSING
or STALE one is offered as usual. Label its window "default", not configured.

Copy statuses and messages as given. Do not re-derive, soften, or drop them. When `error` is set,
`findings` holds only what was found before the failure, so an empty list does not mean the docs
are clean.

If the command is unavailable or prints no JSON, say in the report that the rules did not run and
do not estimate dates. Read `forerunner.config.yaml` yourself and mark as UNVERIFIABLE only what the
engine would have dated:
- An existing version audit, unless `tasks.version_audit.enabled` is false (then write no row for it).
- If `tasks.check.staleness` is set, the other existing docs that an enabled date rule covers:
  `RS1-stale-doc` covers every doc, `RS2-readme-out-of-sync` covers README and the docs under
  `staleness.watch`. A rule is off when `tasks.check.enabled_rules` is set and omits it. Leave out docs
  matching `tasks.check.ignore_paths`.

If that file exists but you cannot read or parse it, no rule or exception in it is known: mark the version
audit and every scanned doc (`README.md` and `docs/**/*.md`) UNVERIFIABLE.

Take the windows from that file, or report them as unknown.

## Step 2: Judge What the Engine Cannot
1. README accuracy: do setup steps, env vars, and usage match current codebase?
2. API docs accuracy: do documented endpoints still exist? New undocumented ones?
3. Diagram accuracy: do documented flows/components match scan result?
4. New modules: directories in scan result with no corresponding documentation?
5. Removed modules: documentation referencing files that no longer exist?
6. Docs Index accuracy: does README link every top-level `docs/*.md` on disk, except those matching
   `ignore_patterns` in `forerunner.config.yaml`? An unlinked doc makes README STALE. So does a README
   link to a `docs/` file that no longer exists. Report both against README.md, not the linked doc.

## Staleness Classification
| Status       | Meaning                                               |
|--------------|-------------------------------------------------------|
| CURRENT      | Documentation matches codebase                        |
| STALE        | Documentation is outdated -- specific issues found    |
| MISSING      | No documentation exists for a detected component      |
| UNVERIFIABLE | Insufficient context to determine staleness           |

## Rules
- Claims must derive from provided files. If evidence is insufficient, classify as UNVERIFIABLE and cite missing evidence.
- Write one row per finding, so a document can have several. Set Source to `rule engine (<rule_id>)`,
  `rule engine` for `unresolved` and `version_audit` rows, or `agent judgment` for your own.
- A document with any STALE row is STALE, whichever source it came from. Your reading that the prose
  is still accurate does not cancel a rule-engine finding.
- Unknown freshness is never STALE. A document is UNVERIFIABLE if it is in `unresolved` or its
  `version_audit` status is UNVERIFIABLE. Mark your own rows for it UNVERIFIABLE too, never STALE or
  CURRENT, and still describe any problem you found under Issue.
- Always copy the `version_audit` row, even when it is CURRENT and the audit has other rows. CURRENT
  there means only that the audit is within its own window; the other rows decide the document's status.
- Write a CURRENT row of your own only when neither source has a finding for the document.
- STALE and MISSING documents are what the Refresh Gate offers for regeneration. UNVERIFIABLE ones are
  reported only: never recommend regenerating them.
- A finding against `forerunner.config.yaml` is a config problem. Recommend fixing the config.
- State the configured windows from the JSON, never an assumed number of days.

## Output Format

<!-- output: .forerunner/check-report.md -->

# Documentation Check Report
Generated: YYYY-MM-DD

## Summary
Overall status: STALE
Rule engine: ran (or "not configured", "did not finish: <error>", "unavailable")
Doc-age window: <staleness_window_days> days (or "not configured", "unknown")
Version-audit window: <version_audit_window_days> days (add "(default)" when `configured` is false; or "unknown")

| Document              | Status       | Source                               | Issue                                            |
|-----------------------|--------------|--------------------------------------|--------------------------------------------------|
| README.md             | STALE        | rule engine (RS2-readme-out-of-sync) | <message>                                        |
| README.md             | STALE        | agent judgment                       | DATABASE_URL env var missing from config section |
| docs/api.md           | STALE        | agent judgment                       | /api/v2/webhooks endpoint undocumented           |
| docs/stack.md         | STALE        | rule engine (RS1-stale-doc)          | <message>                                        |
| docs/diagrams.md      | CURRENT      | agent judgment                       | --                                               |
| docs/flows.md         | UNVERIFIABLE | rule engine                          | <message>                                        |
| docs/version-audit.md | STALE        | rule engine                          | <message>                                        |

## Details

### README.md -- STALE
- [rule engine] RS2-readme-out-of-sync: <message>
- [agent judgment] Missing env var: DATABASE_URL appears in src/config.py but not in README
- [agent judgment] Outdated command: setup step references npm install but package.json uses pnpm

### docs/api.md -- STALE
- [agent judgment] New undocumented endpoint: POST /api/v2/webhooks found in src/api/webhooks.py
- [agent judgment] Removed endpoint: DELETE /api/v1/users/:id is documented but handler no longer exists

## Recommended Actions
1. Re-run `prompts/tasks/readme.md`
2. Re-run `prompts/tasks/api-docs.md`
3. Re-run `prompts/tasks/stack-docs.md`
4. Re-run `prompts/tasks/version-audit.md` (audit is older than the configured window)
