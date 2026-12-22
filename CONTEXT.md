# codeforerunner Context

codeforerunner is a prompt-first documentation tool for keeping repository knowledge aligned with code. Its language separates prompt-pack tasks from thin runtime wrappers.

## Language

**Architecture Review**:
A documentation task that surfaces repo-grounded opportunities to deepen modules and improve maintainability. The command/path name is `arch-review`; the human-facing title is Architecture Review.
_Avoid_: Architecture audit, refactor report

**Deepening Opportunity**:
A candidate architecture improvement that hides more behavior behind a smaller interface, increasing leverage for callers and locality for maintainers. Architecture Reviews rank Deepening Opportunities but do not implement them.
_Avoid_: Refactor idea, cleanup item

**Task Registry**:
A catalog of codeforerunner task identity and policy: task name, output role, refresh inclusion, scan exemption, and installable skill surface. It is the source agents and wrappers consult instead of rediscovering task facts from scattered files.
_Avoid_: Task list, command list

**Prompt Session**:
A run-scoped interaction with codeforerunner prompt tasks that owns task lookup, scan-first enforcement, scan state, and bundle resolution. CLI and MCP code act as adapters to a Prompt Session rather than each reimplementing task ordering rules.
_Avoid_: Prompt runner, execution context

**Distribution Inventory**:
A catalog of codeforerunner distribution artifacts and install policy: canonical skill, skill copies, per-task skills, marketplace manifest, managed markers, and default install destinations. Installer, doctor, and validators consult the Distribution Inventory instead of repeating packaging paths.
_Avoid_: Package list, artifact list

**npm Publishing**:
The release path that makes the Node installer package available through npm-compatible registries. codeforerunner treats npmjs publishing, GitHub Packages publishing, and pinned installer shims as related but separately fixable release surfaces.
_Avoid_: JavaScript release, package upload

**Release Surface Manifest**:
A catalog of release surfaces, versions, registry targets, authentication modes, and validation expectations for codeforerunner releases. npm Publishing uses it to keep npmjs, GitHub Packages, installer shims, Socket badge URL, and release PR checks aligned.
_Avoid_: Release checklist, publish config

**Package Contents Inspector**:
A release validation module that checks the packed npm artifact before publish, including required files, executable entrypoints, skill payloads, lock metadata, and shim pins. It treats the package artifact as the test surface.
_Avoid_: npm pack script, file list check

**Refresh Gate**:
The approval step in an interactive refresh where the agent presents the staleness check report and the user selects which STALE or MISSING docs to regenerate. STALE includes the rule engine's doc-age and out-of-sync findings as well as agent judgment. UNVERIFIABLE docs are reported but never offered. The Refresh Gate is absent from batch refresh and skipped when `auto` is passed.
_Avoid_: Confirmation prompt, review step, interactive mode

**Docs Index**:
The README section (`## Documentation`) listing every user-facing doc in `docs/` with a one-line description. The readme task is its sole writer; the check task flags README STALE when a doc is unlinked or an index link is dead. Internal `.forerunner/` artifacts are never indexed.
_Avoid_: Table of contents, docs section, doc links

**Agent Onboarding**:
A task that creates or refreshes the instructions and domain vocabulary a coding agent needs before working in a repo. Agent Onboarding may create or update `CONTEXT.md` with conservative glossary terms inferred from stable repo evidence.
_Avoid_: Init docs, setup docs

**Freshness Stamp**:
The `forerunner_updated` (ISO-8601 UTC timestamp) and `forerunner_task` (task name) keys a doc-writing task writes into the YAML frontmatter of the tracked doc it produces. It records when codeforerunner last generated the doc, not when it was last edited, and survives squash merges, rebases, `git mv`, and shallow checkouts. Regeneration replaces the stamp in place. Internal `.forerunner/` artifacts never carry it.
_Avoid_: Generated date, timestamp header, last-modified

**Doc Freshness**:
The resolved answer to "when was this doc last updated?": the Freshness Stamp if present, else the doc's last commit date, else unknown. Unknown is a real outcome, not a zero date: a doc of unknown freshness is UNVERIFIABLE and is never reported as stale. Commit dates are only usable with full history, so the doc-age check rule refuses to run on a shallow clone. Filesystem mtime is never a source.
_Avoid_: Modification time, last-modified date

**Out of Sync**:
A doc's state when the code it covers was committed after the doc's own last commit. README covers all source code by default; any other doc covers only the Watch Globs declared for it, and without them is never Out of Sync. Both sides are git dates; the Freshness Stamp is not consulted, because a hand edit resyncs a doc without regenerating it. For README's default, docs, `.forerunner/` artifacts, and ignored paths do not count as source code. Distinct from doc age: an old README in a repo with no newer code is in sync.
_Avoid_: Stale (that is about age), outdated

**Watch Globs**:
The globs in `tasks.check.staleness.watch` that declare which code a doc covers. They live in config rather than in the doc's frontmatter, because generating tasks rewrite whole files and would clobber a hand-written mapping. A glob that matches no tracked file is reported, never treated as "nothing changed".
_Avoid_: Doc dependencies, sources

## Example Dialogue

Dev: "Run arch-review on this repo."

Domain expert: "That means produce an Architecture Review: ranked Deepening Opportunities, grounded in scan evidence, without changing code or proposing final interfaces yet."

Dev: "Run init for this repo."

Domain expert: "That means perform Agent Onboarding: update agent instructions and, when stable terms are evident, maintain the repo glossary in `CONTEXT.md`."

Dev: "Add a new prompt task."

Domain expert: "Register it in the Task Registry so wrappers, skills, docs, and refresh policy read the same task identity."

Dev: "The README doesn't link the docs refresh just generated."

Domain expert: "That is a stale Docs Index: check should mark README STALE, and the readme task — running last in refresh — rebuilds the index from what exists in `docs/`."

Dev: "This doc has no stamp and was never committed. Is it stale?"

Domain expert: "Its Doc Freshness is unknown, so it is UNVERIFIABLE: `forerunner check` stays quiet rather than guessing a date."

Dev: "Make refresh ask before it rewrites docs."

Domain expert: "That is the Refresh Gate: after the staleness check, offer the STALE and MISSING docs for selection; batch refresh and `auto` runs bypass it."

Dev: "Why does scan-first logic exist in both CLI and MCP?"

Domain expert: "That rule belongs to a Prompt Session: adapters should ask the session whether a task can run."

Dev: "Where should canonical skill paths and marketplace paths live?"

Domain expert: "In the Distribution Inventory, so installer, doctor, and validators share distribution facts."

Dev: "Fix npm publishing."

Domain expert: "Treat npm Publishing as three release surfaces: npmjs trusted publish, GitHub Packages publish, and installer shim pins."

Dev: "How do we keep release workflows aligned?"

Domain expert: "Use a Release Surface Manifest, then validate packed npm artifacts with a Package Contents Inspector before publish."
