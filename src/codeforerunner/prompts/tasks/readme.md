# Task: Generate README

Generates or rewrites the top-level README.md.
Requires scan result as input.

## Input
- Scan result
- Existing README.md (if present)
- Entry point file contents
- Key module file contents (up to 10)
- Top-level `docs/*.md` files currently on disk (title and opening section of each)
- `ignore_patterns` from `forerunner.config.yaml` (if present)

## Required Sections
1. Title + one-line description
2. Stack (language, framework, key dependencies as table)
3. Prerequisites
4. Setup (step-by-step, copy-pasteable commands)
5. Configuration (every env var: Variable | Required | Default | Description)
6. Usage (how to run; key endpoints for APIs, key commands for CLIs)
7. Project Structure (file tree snippet of key directories)

## Conditional Sections (include if applicable)
- Testing: if test framework detected
- Deployment: if CI/CD or infra code present
- Documentation: if any top-level `docs/*.md` exists (see Docs Index)
- Contributing: if library or open-source

## Docs Index
The `## Documentation` section lists every top-level `docs/*.md` on disk, generated and hand-written alike.
Omit the section when `docs/` is absent or has no doc to list.

- One bullet per doc: `- [Title](docs/file.md) — one-line description`. Take both from the doc's content.
- List the files on disk now, not the scan result: docs may have been generated since the scan. Never link
  a doc that does not exist yet, even if the check report recommends it.
- Skip docs matching `ignore_patterns`.
- Do not list files in `docs/` subdirectories.
- Never link `.forerunner/` files; they are internal artifacts.

Example:

```markdown
## Documentation

- [Getting started](docs/getting-started.md) — install and first run
- [Architecture diagrams](docs/diagrams.md) — system and data-flow diagrams
- [Stack guide](docs/stack.md) — env setup, modules, env vars
- [Version audit](docs/version-audit.md) — dependency EOL status
```

## Rules
- Never use placeholder text
- All code examples use actual filenames and real commands from the codebase
- Project structure uses a file tree snippet, not a bulleted list
- Claims must derive from provided files. If evidence is absent, omit or document in `## Gaps`.

## Output
<!-- output: README.md -->

Start the file with the freshness stamp below (see Freshness Stamp in output rules). If the file already has a stamp, replace it in place; never add a second frontmatter block or a duplicate `forerunner_updated` key.

```yaml
---
forerunner_updated: YYYY-MM-DDTHH:MM:SSZ
forerunner_task: readme
---
```
