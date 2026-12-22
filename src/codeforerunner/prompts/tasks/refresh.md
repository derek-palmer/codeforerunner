# Task: Refresh All Documentation

Runs a full documentation refresh cycle: scan, check staleness, then generate or update every stale or missing doc in one pass.

This prompt is the batch form (all bundles concatenated). When running via the `/forerunner-refresh` skill, the agent calls `forerunner doc <task>` for each step individually so it can process each result before moving to the next, and applies the Refresh Gate — asking the user which stale or missing docs to regenerate — between check and generate. The batch form has no gate.

## Steps (execute in order)

1. **Scan** — Execute the scan task bundle. Capture the YAML output. All downstream tasks depend on it.
2. **Check** — Execute the check task bundle using the scan result and the findings from `forerunner check --json`. Identify every doc with a `STALE` or `MISSING` row, whether it came from the rule engine or agent judgment.
3. **Generate / update** — For each stale or missing doc, run the corresponding task bundle in this order:
   `api-docs` → `stack-docs` → `diagrams` → `flows` → `version-audit` → `audit` → `readme`
   Skip any task whose check status is `CURRENT`, **except `readme`**: unless README is
   `UNVERIFIABLE`, run `readme` if its own check status is `STALE`/`MISSING` *or* any other task in
   this step ran, so the Docs Index reflects docs generated earlier in the same pass. Skip `readme` when it was `CURRENT`
   and no other task ran.
   Never regenerate an `UNVERIFIABLE` doc; report it as a gap. This includes README even when other
   tasks ran: note in the summary that its Docs Index may be out of date. If no task in
   this sequence writes a stale doc, leave it unchanged and list it in the summary: `AGENTS.md` and
   `CONTEXT.md` need the `init-agent-onboarding` task, any other doc needs a manual edit.
   Note: `changelog` and `review` are on-demand tasks excluded from automated refresh.

## Rules

- The scan result from step 1 is the input to all downstream tasks.
- The check report from step 2 determines which tasks run, except `readme` per step 3's rule.
- Stop and report if scan fails (non-zero exit or empty output).
- Write each artifact to its task-defined output path.
- Append a `## Gaps` section to any doc where evidence is insufficient — never silently omit content.
- Report a summary of what was updated, skipped, and any gaps found.
