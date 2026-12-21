"""Freshness resolver: when was a tracked doc last updated?

Resolution order is stamp, then git, then unknown. Filesystem mtime is
deliberately never consulted; see docs/adr/0003-freshness-resolution-order.md.
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from enum import Enum
from pathlib import Path

import yaml

STAMP_KEY = "forerunner_updated"

_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\n(.*?)^---[ \t]*$", re.DOTALL | re.MULTILINE)


class FreshnessSource(Enum):
    """Where a doc's resolved date came from."""

    STAMP = "stamp"
    GIT = "git"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Freshness:
    """Resolved freshness: `updated` is None exactly when the source is UNKNOWN."""

    source: FreshnessSource
    updated: datetime | None = None  # timezone-aware

    def age_days(self, now: datetime) -> int | None:
        """Return whole days elapsed between `updated` and `now`, or None when unknown."""
        if self.updated is None:
            return None
        return (now - self.updated).days


def _git(repo: Path, *args: str) -> str | None:
    """Run a git command in repo; return stripped stdout, or None if it cannot run."""
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def is_shallow(repo: Path) -> bool:
    """Return True if repo is a shallow clone, where per-file commit dates are meaningless."""
    answer = _git(repo, "rev-parse", "--is-shallow-repository")
    if answer in ("true", "false"):
        return answer == "true"
    # Git is missing or refused the repo (e.g. mounted into a slim container). That
    # is not evidence of full history, so look for git's own shallow marker instead.
    git_dir = _find_git_dir(repo)
    return git_dir is not None and (git_dir / "shallow").is_file()


def _find_git_dir(repo: Path) -> Path | None:
    """Locate the git directory holding repo's history without running git, or None."""
    root = repo.resolve()
    for parent in (root, *root.parents):
        dot_git = parent / ".git"
        if dot_git.is_dir():
            return dot_git
        if dot_git.is_file():
            break
    else:
        return None
    # A linked worktree or submodule has a `.git` file pointing at its git directory;
    # a worktree's `commondir` file in turn points at the main one.
    try:
        target = dot_git.read_text(encoding="utf-8").strip()
        git_dir = dot_git.parent / target.removeprefix("gitdir:").strip()
        common = git_dir / "commondir"
        if common.is_file():
            git_dir = git_dir / common.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return None
    return git_dir


def _stamp_date(doc: Path) -> datetime | None:
    """Return the doc's `forerunner_updated` date, or None if absent or unparseable."""
    try:
        text = doc.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None
    m = _FRONTMATTER_RE.match(text)
    if m is None:
        return None
    try:
        meta = yaml.safe_load(m.group(1))
        value = meta.get(STAMP_KEY) if isinstance(meta, dict) else None
        if isinstance(value, str):
            value = datetime.fromisoformat(value)
    except Exception:
        # Malformed tagged scalars (`!!timestamp x`, `!!bool x`) make PyYAML leak
        # AttributeError, KeyError and others, not just YAMLError.
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        value = datetime.combine(value, time())
    if not isinstance(value, datetime):
        return None
    # The stamp is specified as UTC, so a missing offset means UTC.
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _git_date(repo: Path, doc: Path) -> datetime | None:
    """Return the committer date of the last commit touching doc, or None if not in HEAD."""
    rel = doc.relative_to(repo).as_posix()
    # A new doc at a previously deleted path would otherwise get the deletion's date.
    if _git(repo, "rev-parse", "--verify", "--quiet", f"HEAD:./{rel}") is None:
        return None
    out = _git(
        repo,
        "--literal-pathspecs",
        "log",
        "-1",
        "--no-show-signature",
        "--format=%ct",
        "--",
        rel,
    )
    if not out:
        return None
    try:
        return datetime.fromtimestamp(int(out), tz=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def resolve(repo: Path, doc: Path) -> Freshness:
    """Resolve when doc (a path under repo) was last updated: stamp, then git, then unknown.

    Git dates are only trustworthy on a full clone; callers must rule out
    `is_shallow(repo)` first.
    """
    stamped = _stamp_date(doc)
    if stamped is not None:
        return Freshness(FreshnessSource.STAMP, stamped)
    committed = _git_date(repo, doc)
    if committed is not None:
        return Freshness(FreshnessSource.GIT, committed)
    return Freshness(FreshnessSource.UNKNOWN)
