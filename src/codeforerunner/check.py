"""Drift detection for docs vs repo state."""
from __future__ import annotations

import fnmatch
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from codeforerunner import freshness
from codeforerunner.config import CONFIG_FILENAME, CheckConfig, ForerunnerConfig


class CheckError(Exception):
    """The check could not run, as opposed to running and finding drift.

    `violations` holds what earlier rules found before the failure.
    """

    def __init__(self, message: str, violations: Sequence[Violation] = ()) -> None:
        super().__init__(message)
        self.violations = list(violations)


@dataclass(frozen=True)
class Violation:
    """Single rule match: which doc, which line, which rule, and what it means."""

    path: Path
    line: int
    rule_id: str
    message: str
    severity: str = "HIGH"  # one of config.SEVERITIES


@dataclass(frozen=True)
class _Rule:
    """Drift detection rule: pattern to match, trigger files, and violation message."""

    id: str
    pattern: re.Pattern
    triggers: tuple[str, ...]
    message: str
    severity: str  # one of config.SEVERITIES; gated by tasks.check.block_on / warn_on
    invert: bool = False  # True = fire when triggers ABSENT (doc claims feature exists but file gone)


_RULES: list[_Rule] = [
    # Normal rules: fire when trigger EXISTS and phrase matches (doc denies a thing that's present)
    _Rule(
        "R1-no-cli",
        re.compile(
            r"(?i)no\s+CLI\s+exists"
            r"|CLI\s+does\s+not\s+exist"
            r"|not\s+currently\s+present:[^.]*\bCLI\b"
            r"|Do\s+not\s+run\s+`forerunner`"
        ),
        ("src/codeforerunner/cli.py",),
        "doc claims no CLI exists, but src/codeforerunner/cli.py is present",
        "HIGH",
    ),
    _Rule(
        "R2-no-pre-commit",
        re.compile(r"(?i)no\s+pre[- ]commit(\s+hook)?"),
        (".pre-commit-hooks.yaml",),
        "doc claims no pre-commit hook, but .pre-commit-hooks.yaml is present",
        "HIGH",
    ),
    _Rule(
        "R3-no-ci",
        re.compile(r"(?i)no\s+CI(\s+workflow)?"),
        (".github/workflows/*.yml",),
        "doc claims no CI workflow, but .github/workflows/*.yml is present",
        "HIGH",
    ),
    _Rule(
        "R4-no-installer",
        re.compile(r"(?i)no\s+installer"),
        ("src/codeforerunner/installer.py",),
        "doc claims no installer, but src/codeforerunner/installer.py is present",
        "HIGH",
    ),
    _Rule(
        "R5-no-python-package",
        re.compile(r"(?i)no\s+Python\s+package"),
        ("pyproject.toml",),
        "doc claims no Python package, but pyproject.toml is present",
        "HIGH",
    ),
    _Rule(
        "R6-no-docker",
        re.compile(r"(?i)no\s+Docker(\s+image)?|no\s+Dockerfile"),
        ("Dockerfile", "compose.yml", "docker-compose.yml"),
        "doc claims no Docker, but Dockerfile/compose file is present",
        "HIGH",
    ),
    _Rule(
        "R6b-no-makefile",
        re.compile(r"(?i)no\s+Makefile"),
        ("Makefile",),
        "doc claims no Makefile, but Makefile is present",
        "HIGH",
    ),
    _Rule(
        "R7-no-mcp",
        re.compile(r"(?i)no\s+MCP(\s+server)?"),
        ("src/codeforerunner/mcp_server.py",),
        "doc claims no MCP server, but src/codeforerunner/mcp_server.py is present",
        "HIGH",
    ),
    _Rule(
        "R8-no-marketplace",
        re.compile(r"(?i)no\s+marketplace(\s+manifest)?"),
        ("plugins/codex/marketplace.json",),
        "doc claims no marketplace, but plugins/codex/marketplace.json is present",
        "HIGH",
    ),
    # Inverse rules: fire when trigger ABSENT and phrase matches (doc claims thing exists but file gone)
    _Rule(
        "RI1-missing-cli",
        re.compile(
            r"(?i)\bforerunner\s+(?:init|scan|doc|check|generate|doctor)\b"
        ),
        ("src/codeforerunner/cli.py",),
        "doc references forerunner CLI commands, but src/codeforerunner/cli.py is absent",
        "HIGH",
        invert=True,
    ),
    _Rule(
        "RI5-missing-python-package",
        re.compile(r"(?i)\bpipx?\s+install\s+codeforerunner\b"),
        ("pyproject.toml",),
        "doc claims package is installable via pip/pipx, but pyproject.toml is absent",
        "HIGH",
        invert=True,
    ),
    _Rule(
        "RI7-missing-mcp",
        re.compile(r"(?i)\bforerunner\s+mcp-server\b"),
        ("src/codeforerunner/mcp_server.py",),
        "doc references forerunner mcp-server, but src/codeforerunner/mcp_server.py is absent",
        "HIGH",
        invert=True,
    ),
]

_VERSION_PIN_RE = re.compile(
    r"(?:codeforerunner==|codeforerunner@v)"
    r"(\d+\.\d+\.\d+)"
)
_PYPROJECT_VERSION_RE = re.compile(r'^version\s*=\s*"(\d+\.\d+\.\d+)"', re.MULTILINE)
_CHANGELOG_FILENAME = "CHANGELOG.md"
_VERSION_DRIFT_SEVERITY = "HIGH"
_STALE_DOC_RULE_ID = "RS1-stale-doc"
_STALE_DOC_SEVERITY = "MEDIUM"
# Named for README, its first subject; kept stable because `enabled_rules` lists IDs.
_OUT_OF_SYNC_RULE_ID = "RS2-readme-out-of-sync"
_OUT_OF_SYNC_SEVERITY = "MEDIUM"
_README = "README.md"
_VERSION_AUDIT_DOC = "docs/version-audit.md"


def _trigger_exists(repo: Path, patterns: tuple[str, ...]) -> bool:
    """Return True if any pattern matches an existing file in repo."""
    for pat in patterns:
        if "*" in pat:
            parent = repo / Path(pat).parent
            name = Path(pat).name
            if parent.is_dir() and any(parent.glob(name)):
                return True
        else:
            if (repo / pat).exists():
                return True
    return False


def _scanned_docs(repo: Path) -> list[Path]:
    """Collect README.md and all *.md files under docs/ from repo."""
    docs: list[Path] = []
    readme = repo / "README.md"
    if readme.is_file():
        docs.append(readme)
    docs_dir = repo / "docs"
    if docs_dir.is_dir():
        docs.extend(sorted(p for p in docs_dir.rglob("*.md") if p.is_file()))
    return docs


def _path_ignored(repo: Path, doc: Path, ignore_patterns: tuple[str, ...]) -> bool:
    """Return True if doc's repo-relative path matches any ignore pattern."""
    if not ignore_patterns:
        return False
    try:
        rel = doc.relative_to(repo).as_posix()
    except ValueError:
        rel = doc.as_posix()
    return any(fnmatch.fnmatch(rel, pat) for pat in ignore_patterns)


def _current_version(repo: Path) -> str | None:
    """Extract the package version from pyproject.toml, or None if absent/unparseable."""
    pyproject = repo / "pyproject.toml"
    if not pyproject.is_file():
        return None
    try:
        text = pyproject.read_text(encoding="utf-8")
    except OSError:
        return None
    m = _PYPROJECT_VERSION_RE.search(text)
    return m.group(1) if m else None


def _check_version_drift(
    repo: Path,
    docs: list[Path],
    ignore_patterns: tuple[str, ...],
    enabled: set[str] | None,
) -> list[Violation]:
    """Scan docs for pinned version strings that don't match pyproject.toml."""
    if enabled is not None and "RV1-version-drift" not in enabled:
        return []
    current = _current_version(repo)
    if current is None:
        return []
    violations: list[Violation] = []
    for doc in docs:
        if doc.name == _CHANGELOG_FILENAME:
            continue
        if _path_ignored(repo, doc, ignore_patterns):
            continue
        try:
            text = doc.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for m in _VERSION_PIN_RE.finditer(line):
                pinned = m.group(1)
                if pinned != current:
                    violations.append(
                        Violation(
                            path=doc,
                            line=lineno,
                            rule_id="RV1-version-drift",
                            message=f"version pin {pinned!r} does not match current {current!r}",
                            severity=_VERSION_DRIFT_SEVERITY,
                        )
                    )
    return violations


def _require_full_history(repo: Path) -> None:
    """Raise CheckError on a shallow clone, where commit dates per file are meaningless."""
    if freshness.is_shallow(repo):
        raise CheckError(
            "tasks.check.staleness needs full git history, but this is a shallow clone, "
            "where every doc looks as new as the latest commit. In GitHub Actions, set "
            "`fetch-depth: 0` on the actions/checkout step; "
            "locally, run `git fetch --unshallow`."
        )


def _check_staleness(
    repo: Path,
    docs: list[Path],
    config: CheckConfig | None,
    enabled: set[str] | None,
    now: datetime,
) -> list[Violation]:
    """Flag docs older than the configured window; docs of unknown age are never flagged."""
    if config is None or config.staleness is None:
        return []
    if enabled is not None and _STALE_DOC_RULE_ID not in enabled:
        return []
    _require_full_history(repo)
    window = config.staleness.stale_after_days
    violations: list[Violation] = []
    for doc in docs:
        if _path_ignored(repo, doc, config.ignore_paths):
            continue
        resolved = freshness.resolve(repo, doc)
        age = resolved.age_days(now)
        if age is None or age <= window:
            continue
        violations.append(
            Violation(
                path=doc,
                line=1,
                rule_id=_STALE_DOC_RULE_ID,
                message=(
                    f"doc last updated {age} days ago "
                    f"({resolved.updated:%Y-%m-%d}, from {resolved.source.value}), "
                    f"exceeding stale_after_days {window}"
                ),
                severity=_STALE_DOC_SEVERITY,
            )
        )
    return violations


def _is_doc_path(rel: str) -> bool:
    """Return True if a repo-relative path is documentation or a `.forerunner/` artifact.

    Markdown below the root counts as source unless it is a README, because some repos
    (this one included) ship Markdown prompts as product code.
    """
    path = PurePosixPath(rel)
    if len(path.parts) == 1:
        return path.suffix.lower() == ".md"
    return path.parts[0] in ("docs", ".forerunner") or path.name.lower() == "readme.md"


def _check_out_of_sync(
    repo: Path, config: CheckConfig | None, enabled: set[str] | None
) -> list[Violation]:
    """Flag docs whose code was committed after the doc's own last commit.

    A doc's code is its `staleness.watch` globs. README without an entry is compared
    against all source code; any other doc without one is not checked. A glob that matches
    no tracked file is flagged too, since it would leave the doc checked against nothing.

    Git dates only: a hand edit resyncs a doc without touching its stamp.
    """
    if config is None or config.staleness is None:
        return []
    if enabled is not None and _OUT_OF_SYNC_RULE_ID not in enabled:
        return []
    _require_full_history(repo)
    watch = config.staleness.watch
    docs = _sync_docs(repo, config)
    violations: list[Violation] = []
    try:
        if not docs:
            return []
        if not freshness.in_git_repo(repo):
            watched = [rel for rel in docs if rel in watch]
            if not watched:
                return []
            raise CheckError(
                "tasks.check.staleness.watch cannot be checked for "
                f"{', '.join(watched)}: {repo} is not a git repository"
            )
        has_commits = freshness.has_commits(repo)
        for rel in docs:
            globs = watch.get(rel)
            # Globs match against the index, so they can be checked before the first commit.
            violations.extend(_check_globs_match(repo, rel, globs or ()))
            if has_commits:
                violations.extend(_check_doc_sync(repo, rel, globs, config.ignore_paths))
    except freshness.HistoryError as e:
        raise CheckError(
            f"{_OUT_OF_SYNC_RULE_ID} needs git history, but {e}. "
            "Run `git log --name-only` there to see why."
        ) from e
    return violations


def _sync_docs(repo: Path, config: CheckConfig) -> list[str]:
    """Return the repo-relative docs the out-of-sync rule covers: README plus watched docs."""
    watch = config.staleness.watch if config.staleness else {}
    return [
        rel
        for rel in dict.fromkeys((_README, *watch))
        if (repo / rel).is_file() and not _path_ignored(repo, repo / rel, config.ignore_paths)
    ]


def _check_globs_match(repo: Path, rel: str, globs: tuple[str, ...]) -> list[Violation]:
    """Flag each of a doc's watch globs that matches no tracked file."""
    return [
        Violation(
            path=repo / CONFIG_FILENAME,
            line=1,
            rule_id=_OUT_OF_SYNC_RULE_ID,
            message=(
                f"tasks.check.staleness.watch: glob {glob!r} for {rel} matches no tracked "
                "files; fix the glob, or remove it if the code is gone"
            ),
            severity=_OUT_OF_SYNC_SEVERITY,
        )
        for glob in globs
        if not freshness.matches_tracked_file(repo, glob)
    ]


def _check_doc_sync(
    repo: Path, rel: str, globs: tuple[str, ...] | None, ignore_paths: tuple[str, ...]
) -> list[Violation]:
    """Compare one doc against its globs, or against all source code when globs is None."""
    updated = freshness.git_date(repo, repo / rel)
    if updated is None:
        return []
    if globs is None:
        code = "source code"
        newest = freshness.newest_commit_after(
            repo,
            updated,
            lambda path: not _is_doc_path(path)
            and not _path_ignored(repo, repo / path, ignore_paths),
        )
    else:
        code = "watched code"
        newest = freshness.newest_commit_after(repo, updated, globs=globs)
    if newest is None:
        return []
    return [
        Violation(
            path=repo / rel,
            line=1,
            rule_id=_OUT_OF_SYNC_RULE_ID,
            # Times, not just dates: both commits often land on the same day.
            message=(
                f"{code} last committed {newest:%Y-%m-%d %H:%M:%S} UTC, "
                f"after {rel} was last committed {updated:%Y-%m-%d %H:%M:%S} UTC"
            ),
            severity=_OUT_OF_SYNC_SEVERITY,
        )
    ]


def run(
    repo: Path, config: CheckConfig | None = None, now: datetime | None = None
) -> list[Violation]:
    """Scan repo docs for drift; return list of violations.

    `config` filters rules via `enabled_rules` and skips docs matching `ignore_paths`.
    `None` config (default) preserves the pre-T25 behavior: all rules, no ignores.
    The doc-age and out-of-sync rules run only when `config.staleness` is set; age is
    measured against `now` (default: current time). Raises CheckError when a rule cannot run,
    carrying what the earlier rules found.
    """
    repo = Path(repo)
    enabled = set(config.enabled_rules) if (config and config.enabled_rules is not None) else None
    ignore_patterns = config.ignore_paths if config else ()

    docs = _scanned_docs(repo)

    active_rules: list[_Rule] = []
    for rule in _RULES:
        if enabled is not None and rule.id not in enabled:
            continue
        trigger_found = _trigger_exists(repo, rule.triggers)
        if (not rule.invert and trigger_found) or (rule.invert and not trigger_found):
            active_rules.append(rule)

    violations: list[Violation] = []
    for doc in docs:
        if _path_ignored(repo, doc, ignore_patterns):
            continue
        try:
            text = doc.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for lineno, line in enumerate(text.splitlines(), start=1):
            for rule in active_rules:
                if rule.pattern.search(line):
                    violations.append(
                        Violation(
                            path=doc,
                            line=lineno,
                            rule_id=rule.id,
                            message=rule.message,
                            severity=rule.severity,
                        )
                    )

    violations.extend(_check_version_drift(repo, docs, ignore_patterns, enabled))
    try:
        violations.extend(
            _check_staleness(repo, docs, config, enabled, now or datetime.now(timezone.utc))
        )
        violations.extend(_check_out_of_sync(repo, config, enabled))
    except CheckError as e:
        e.violations = violations
        raise
    return violations


def is_blocking(v: Violation, config: CheckConfig | None = None) -> bool:
    """Return True if v's severity is in `block_on` (default config when None).

    Config load guarantees every severity sits in `block_on` or `warn_on`;
    a severity in both lists blocks.
    """
    cfg = config or CheckConfig()
    return v.severity in cfg.block_on


def format_violations(vs: list[Violation], config: CheckConfig | None = None) -> str:
    """Format violations one per line for stderr, tagged BLOCK or WARN plus severity."""
    lines = []
    for v in vs:
        tier = "BLOCK" if is_blocking(v, config) else "WARN"
        lines.append(f"{v.path}:{v.line}: [{tier} {v.severity}] {v.rule_id}: {v.message}")
    return "\n".join(lines)


def _dated_docs(repo: Path, config: CheckConfig) -> tuple[list[Path], list[Path]]:
    """Return the docs the doc-age rule and the out-of-sync rule cover, empty for a rule that is off."""
    if config.staleness is None:
        return [], []
    enabled = config.enabled_rules
    aged: list[Path] = []
    synced: list[Path] = []
    if enabled is None or _STALE_DOC_RULE_ID in enabled:
        aged = [d for d in _scanned_docs(repo) if not _path_ignored(repo, d, config.ignore_paths)]
    if enabled is None or _OUT_OF_SYNC_RULE_ID in enabled:
        synced = [repo / rel for rel in _sync_docs(repo, config)]
    return aged, synced


def _unresolved_docs(repo: Path, config: CheckConfig | None, error: str | None) -> dict[Path, str]:
    """Map each doc that an enabled date rule could not judge to the reason.

    Each rule is held to the date it needs: a stamp settles a doc's age, but the
    out-of-sync rule compares commits. `config` is None when it could not be loaded.
    """
    aged, synced = _dated_docs(repo, config) if config else (_scanned_docs(repo), [])
    if error is not None:
        return dict.fromkeys([*aged, *synced], error)  # the rules did not finish
    unresolved = {
        doc: "no valid stamp and no commit date, so its age is unknown"
        for doc in aged
        if freshness.resolve(repo, doc).source is freshness.FreshnessSource.UNKNOWN
    }
    for doc in synced:
        try:
            committed = freshness.git_date(repo, doc)
        except freshness.HistoryError:  # no repository, or no commits yet
            committed = None
        if committed is None:
            unresolved.setdefault(
                doc, "no commit date, so it could not be compared with the code it covers"
            )
    return unresolved


def _version_audit_status(repo: Path, window: int | None, now: datetime) -> dict[str, str]:
    """Classify the version audit's age against its window; None means the window is unknown."""

    def row(status: str, message: str) -> dict[str, str]:
        return {"path": _VERSION_AUDIT_DOC, "status": status, "message": message}

    doc = repo / _VERSION_AUDIT_DOC
    if window is None:  # the config is unreadable, so the audit may even be turned off
        return row("UNVERIFIABLE", "the configured window could not be read")
    if not doc.is_file():
        return row("MISSING", "no version audit exists")
    resolved = freshness.resolve(repo, doc)
    age = resolved.age_days(now)
    if resolved.updated is None or age is None:
        return row("UNVERIFIABLE", "no valid stamp and no commit date, so its age is unknown")
    if resolved.source is freshness.FreshnessSource.GIT and freshness.is_shallow(repo):
        return row("UNVERIFIABLE", "no valid stamp, and commit dates are wrong in a shallow clone")
    return row(
        "STALE" if age > window else "CURRENT",
        f"last updated {age} days ago ({resolved.updated:%Y-%m-%d}, from {resolved.source.value}); "
        f"tasks.version_audit.stale_after_days is {window}",
    )


def report(
    repo: Path,
    config: ForerunnerConfig | None,
    violations: list[Violation],
    error: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build the JSON-ready result of a check for the agent-facing check task.

    Adds what the violations leave out: docs whose freshness could not be resolved, the
    configured windows, and the version audit's age. `config` is None when there is no
    config file (defaults apply), or when `error` says that it could not be loaded.

    A doc is either unresolved or has STALE findings, never both. A date finding settles
    its freshness; without one, its other findings are reported as UNVERIFIABLE.
    """
    if config is None and error is None:
        config = ForerunnerConfig()
    audit_window = config.version_audit.stale_after_days if config else None
    staleness = config.check.staleness if config else None

    # None when the config turns the audit off: nothing should ask for one.
    version_audit = (
        None
        if config and not config.version_audit.enabled
        else _version_audit_status(repo, audit_window, now or datetime.now(timezone.utc))
    )
    audit_status = version_audit["status"] if version_audit else None

    unresolved = _unresolved_docs(repo, config.check if config else None, error)
    for v in violations:
        if v.rule_id in (_STALE_DOC_RULE_ID, _OUT_OF_SYNC_RULE_ID):
            unresolved.pop(v.path, None)
    if audit_status == "STALE":
        unresolved.pop(repo / _VERSION_AUDIT_DOC, None)

    # A bad watch glob is reported against the config file. Regenerating a doc cannot fix
    # that; it only means the glob's code could not be compared.
    unverifiable = {repo / CONFIG_FILENAME, *unresolved}
    if audit_status == "UNVERIFIABLE":
        unverifiable.add(repo / _VERSION_AUDIT_DOC)

    return {
        "configured": (repo / CONFIG_FILENAME).is_file(),
        "error": error,
        "staleness_window_days": staleness.stale_after_days if staleness else None,
        "version_audit_window_days": audit_window,
        "findings": [
            {
                "path": v.path.relative_to(repo).as_posix(),
                "line": v.line,
                "rule_id": v.rule_id,
                "severity": v.severity,
                "status": "UNVERIFIABLE" if v.path in unverifiable else "STALE",
                "message": v.message,
            }
            for v in violations
        ],
        "unresolved": [
            {
                "path": d.relative_to(repo).as_posix(),
                "status": "UNVERIFIABLE",
                "message": message,
            }
            for d, message in unresolved.items()
        ],
        "version_audit": version_audit,
    }
