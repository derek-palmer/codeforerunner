---
name: forerunner-version-audit
description: Audit all pinned runtime versions, base images, and key dependencies against end-of-life data. Use when the user wants to check for outdated or EOL software versions.
---

# forerunner-version-audit

Scans every pinned version in the repository — runtimes, base images, language versions, container versions, key dependencies — and cross-references against end-of-life data from https://endoflife.date.

## Activate when

User asks to: audit versions, check for EOL software, find outdated dependencies, run a version audit, check if anything is past end-of-life.

## Collect this context

- All manifest and lockfiles: `package.json`, `package-lock.json`, `pyproject.toml`, `poetry.lock`, `go.mod`, `go.sum`, `Cargo.toml`, `Cargo.lock`, `requirements*.txt`
- `Dockerfile` and `docker-compose.yml`
- CI/CD workflow files (`.github/workflows/*.yml`, etc.)
- IaC files (Terraform, Pulumi, etc.)
- `.tool-versions`, `.nvmrc`, `.python-version`, `.ruby-version`

## Execute

Run `forerunner doc version-audit` — outputs the assembled prompt bundle to stdout. Read this output and execute the documentation task it describes. If the CLI refuses with `scan-first required`, run `/forerunner-scan` first and save its result to `.forerunner/scan.md`.

Without CLI, get the prompt from:
- `src/codeforerunner/prompts/tasks/version-audit.md`
- `src/codeforerunner/prompts/system/base.md`
- `src/codeforerunner/prompts/partials/output-rules.md`

## Output

Version audit report: table of all detected versions with columns Version | Status | EOL Date | Latest | Notes. Severity-tagged findings (EOL = HIGH, approaching EOL within 6 months = MEDIUM, current = OK). Write to `docs/version-audit.md`. Re-run when versions change — the check task flags this as stale once it is older than `tasks.version_audit.stale_after_days` in `forerunner.config.yaml`.

Begin the file with the freshness stamp frontmatter (`forerunner_updated: <ISO-8601 UTC timestamp>`, `forerunner_task: version-audit`); replace an existing stamp in place, never add a second frontmatter block.
