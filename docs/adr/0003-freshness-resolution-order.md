# Resolve doc freshness from the stamp, then git, then unknown; never mtime

The doc-age rule in `forerunner check` needs to know when a doc was last updated. We resolve that in a fixed order: the `forerunner_updated` frontmatter stamp, then the date of the last commit that touched the doc, then unknown. The stamp comes first because it travels with the file, so it survives squash merges, rebases, and `git mv`, all of which can change what git reports. Git is the fallback for docs that predate the stamp or are written by hand. Unknown is an outcome of its own, not a zero date: such a doc is UNVERIFIABLE and never produces a violation, because "we cannot tell" is not evidence of staleness.

We evaluated filesystem mtime and rejected it. A checkout writes every file afresh, so every mtime becomes the clone time. In CI, where the check mainly runs, mtime would report every doc as brand new, and it would do so silently.

Git dates have the same failure on a shallow clone. `actions/checkout` defaults to `fetch-depth: 1`, and at that depth every file's last commit resolves to HEAD, so the rule would pass having measured nothing. When the rule is enabled and the repo is shallow, `forerunner check` therefore exits 2 (could not run, as distinct from exit 1 for drift found) and names the fix, `fetch-depth: 0`. This applies even if every doc is stamped, so that the outcome depends on the checkout and not on which docs happen to carry stamps. The composite action cannot deepen the clone on the consumer's behalf, because the consuming workflow owns its checkout step.

## Status

accepted
