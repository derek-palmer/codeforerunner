---
name: forerunner-refresh
description: Scan repo, check all docs for staleness, then ask which stale or missing docs to regenerate before updating them. Use when the user wants to update all docs, refresh docs, or sync documentation with the current codebase. Pass "auto" to skip the approval step and update everything stale.
---

# forerunner-refresh

Runs a full documentation refresh cycle: scan → check → Refresh Gate → generate/update the approved stale or missing docs.

## Activate when

User asks to: update all docs, refresh documentation, sync docs with code, run a doc sweep, or "update everything."

## Execute

Run each step in order, processing the result before moving to the next:

1. **Scan** — `forerunner doc scan` → follow the bundle, keep its YAML output as the scan result, and save it to `.forerunner/scan.md` (the CLI refuses the later steps without it)
2. **Check** — `forerunner doc check` → follow the bundle: read the rule engine's findings from `forerunner check --json`, add your own judgment of the prose, and classify every doc as `CURRENT`, `STALE`, `MISSING`, or `UNVERIFIABLE`
3. **Refresh Gate** — present the check report (what is stale, what is current, what is missing, what is unverifiable), then ask the user **once**, as a multi-select with all options pre-selected, which of the `STALE` and `MISSING` docs to regenerate. Offer each doc once if any of its rows is `STALE` or `MISSING`, whether the row came from the rule engine (including doc age and out-of-sync findings) or from agent judgment.
   - `UNVERIFIABLE` docs, including those whose freshness could not be resolved, appear in the report but are never offered for regeneration — note them as gaps.
   - Skip the gate entirely when the user passed `auto` as an argument, or when the harness has no way to ask (headless/AFK run): proceed with the full stale set and say so in the summary.
4. **For each approved doc** — run the corresponding task in this order, passing the scan result:
   - `forerunner doc api-docs`
   - `forerunner doc stack-docs`
   - `forerunner doc diagrams`
   - `forerunner doc flows`
   - `forerunner doc version-audit`
   - `forerunner doc audit`
   - `forerunner doc readme`
   - If no task above writes an approved doc, leave it unchanged and list it in the summary: `AGENTS.md` and `CONTEXT.md` are updated with `/forerunner-init` (the `init-agent-onboarding` task), any other doc needs a manual edit.
   - Run order follows this sequence regardless of selection order. Skip any task whose check status is `CURRENT` or `UNVERIFIABLE`, or that the user declined at the gate — **except `readme`**: run it if it was approved/stale/missing *or* if any other task above ran, so the Docs Index reflects docs generated earlier in this same pass. Skip `readme` when it was `CURRENT` and nothing else ran.
   - Never run `readme` when README is `UNVERIFIABLE`, even if other tasks ran: it was not offered at the gate. Note in the summary that its Docs Index may be out of date.

`changelog` and `review` are on-demand tasks — exclude from automated refresh and never offer them at the gate.

## Output

Write each artifact to its task-defined output path. Append `## Gaps` wherever evidence is insufficient. Report a summary of what was updated, what was skipped as `CURRENT`, what was declined at the Refresh Gate, and any gaps found.
