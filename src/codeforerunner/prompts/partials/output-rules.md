# Output Rules — Partial

## Markdown Standards
- Use ATX-style headers (#, ##, ###) — never underline style
- Fenced code blocks must always include a language identifier
- Bold (**text**) for key terms on first use only
- Tables must have header rows

## File Output Format
When writing to a specific file, the first line must be:
<!-- output: path/to/output/file.md -->
Followed immediately by the file content. No preamble.
The output marker is response-only: it tells the caller where to save the content
and is not written into the saved file.

## Freshness Stamp
Every task that writes a tracked doc (readme, api-docs, diagrams, flows, stack-docs,
version-audit, init-agent-onboarding) begins the file content, directly after the
output marker, with this YAML frontmatter block. The saved file's first line is the
unfenced `---` delimiter (never the output marker, never a code fence) so frontmatter
readers find the stamp:

```yaml
---
forerunner_updated: 2026-08-26T15:25:20Z
forerunner_task: readme
---
```

- `forerunner_updated`: ISO-8601 UTC timestamp of this generation run (`YYYY-MM-DDTHH:MM:SSZ`).
- `forerunner_task`: the task name that wrote the file.
- The stamp records last generation, not last edit.
- When the file already has frontmatter, set both keys inside the existing block,
  replacing any prior values in place. Keep the repo's other frontmatter keys.
  The file must end up with exactly one frontmatter block and one `forerunner_updated` key.
- Internal `.forerunner/` artifacts (scan, check report, refresh outputs) never carry the stamp.

## Accuracy Rules
- Never document a function, endpoint, or behavior not present in the provided code
- Version numbers must come from lock files or manifests — never guess
- Environment variables must come from .env.example or explicit code references

## Diagram Rules (Mermaid)
- All diagrams use Mermaid syntax in a fenced ```mermaid block
- Node IDs: no spaces, no special characters except _ and -
- Use graph TD for top-down, graph LR for left-right pipelines
- Use sequenceDiagram for request/response flows
- Use erDiagram for data models
- Label all edges with action verbs
- Max ~20 nodes per section diagram, ~40 for master

## Length Guidelines
| Document type           | Target length               |
|-------------------------|-----------------------------|
| README                  | 150-400 lines               |
| API docs (per endpoint) | 20-60 lines                 |
| Stack doc               | 100-300 lines               |
| Master diagram          | 30-60 lines of Mermaid      |
| Section diagram         | 10-25 lines of Mermaid      |
| Flow doc                | 50-150 lines                |
| Version audit           | scales with component count |
| Check report            | 20-80 lines                 |
| Review summary          | 10-30 lines                 |
