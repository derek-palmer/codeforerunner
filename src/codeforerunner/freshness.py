"""Freshness resolver: when was a tracked doc last updated?

Resolution order is stamp, then git, then unknown. Filesystem mtime is
deliberately never consulted; see docs/adr/0003-freshness-resolution-order.md.
"""
from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from enum import Enum
from pathlib import Path

import yaml

STAMP_KEY = "forerunner_updated"

_FRONTMATTER_RE = re.compile(r"\A---[ \t]*\n(.*?)^---[ \t]*$", re.DOTALL | re.MULTILINE)

# Git exports these to its hooks. Inherited, the pathspec ones change what our pathspecs
# mean, and the rest override the repo that `-C` selects.
_GIT_OVERRIDE_ENV = frozenset(
    {
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_COMMON_DIR",
        "GIT_DIR",
        "GIT_GLOB_PATHSPECS",
        "GIT_GRAFT_FILE",
        "GIT_ICASE_PATHSPECS",
        "GIT_INDEX_FILE",
        "GIT_LITERAL_PATHSPECS",
        "GIT_NAMESPACE",
        "GIT_NOGLOB_PATHSPECS",
        "GIT_OBJECT_DIRECTORY",
        "GIT_PREFIX",
        "GIT_SHALLOW_FILE",
        "GIT_WORK_TREE",
    }
)


class HistoryError(Exception):
    """Raised when git cannot read history, which is not the same as empty history."""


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


def _git(repo: Path, *args: str, stdin: str = "") -> str | None:
    """Run a git command in repo; return stripped stdout, or None if it cannot run."""
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), *args],
            input=stdin,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            env={k: v for k, v in os.environ.items() if k not in _GIT_OVERRIDE_ENV},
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


def _stamp_value(frontmatter: str) -> object:
    """Construct only the stamp's value, so tags on unrelated fields cannot hide it."""
    loader = yaml.SafeLoader(frontmatter)
    try:
        root = loader.get_single_node()
        if not isinstance(root, yaml.MappingNode):
            return None
        for key, value in reversed(root.value):  # the last duplicate wins, as in safe_load
            if isinstance(key, yaml.ScalarNode) and key.value == STAMP_KEY:
                return loader.construct_object(value, deep=True)
        return None
    finally:
        loader.dispose()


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
        value = _stamp_value(m.group(1))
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


def _git_history(repo: Path, *args: str, stdin: str = "") -> str:
    """Run a git history query; raise HistoryError if it fails, so failure never reads as empty."""
    out = _git(repo, *args, stdin=stdin)
    if out is None:
        raise HistoryError(f"git could not read the history of {repo}")
    return out


def in_git_repo(repo: Path) -> bool:
    """Return True if repo is inside a git repository, even one with no commits yet."""
    return _find_git_dir(repo) is not None


def has_commits(repo: Path) -> bool:
    """Return False outside a git repository or before its first commit.

    Raises HistoryError if repo is a git repository that git cannot read.
    """
    git_dir = _find_git_dir(repo)
    if git_dir is None:
        return False
    _git_history(repo, "rev-parse", "--git-dir")
    if _git(repo, "rev-parse", "--verify", "--quiet", "HEAD") is not None:
        return True
    # A branch with no commits has no ref file; one that exists but does not resolve is broken.
    if (git_dir / _git_history(repo, "symbolic-ref", "HEAD")).exists():
        raise HistoryError(f"git could not read the history of {repo}")
    return False


def git_date(repo: Path, doc: Path) -> datetime | None:
    """Return the committer date of the last commit touching doc, or None if not in HEAD.

    Raises HistoryError when git cannot tell, including outside a repo with commits.
    """
    rel = doc.relative_to(repo).as_posix()
    # A new doc at a previously deleted path would otherwise get the deletion's date.
    # Only a blob counts: the path may have been a directory in HEAD.
    # `ls-tree` succeeds with no output for an absent path, so failure is never "absent".
    entry = _git_history(repo, "--literal-pathspecs", "ls-tree", "HEAD", "--", rel)
    if entry.split()[1:2] != ["blob"]:
        return None
    out = _git_history(
        repo,
        "--literal-pathspecs",
        "log",
        "-1",
        "--no-show-signature",
        "--format=%ct",
        "--",
        rel,
    )
    return _from_epoch(out) if out else None


def _from_epoch(seconds: str) -> datetime | None:
    """Convert git's `%ct` output to a UTC datetime, or None if out of range."""
    try:
        return datetime.fromtimestamp(int(seconds), tz=timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def _glob_pathspec(glob: str) -> str:
    """Return the pathspec for a glob relative to repo: `*` stops at `/`, `**` spans it."""
    return f":(glob){glob}"


def matches_tracked_file(repo: Path, glob: str) -> bool:
    """Return True if glob matches a file in the index. Raises HistoryError when git fails.

    The index, not the working tree: an untracked match has no commits to compare against.
    """
    return bool(_git_history(repo, "ls-files", "--", _glob_pathspec(glob)))


def newest_commit_after(
    repo: Path,
    after: datetime,
    counts: Callable[[str], bool] = lambda _: True,
    globs: Sequence[str] = (".",),
) -> datetime | None:
    """Return the date of the newest commit later than `after` that touches a counted path.

    A path counts if it matches one of `globs` (default: every path) and `counts` accepts
    it; `counts` receives the path relative to repo. None means no such commit.
    Like `git_date`, this is only meaningful on a full clone. Raises HistoryError when
    git fails.
    """
    pathspecs = [_glob_pathspec(glob) for glob in globs]
    # Filter dates here, not with `--since`: that stops at the first older commit, so one
    # skewed clock would hide newer commits behind it. (`--since-as-filter` needs git 2.37.)
    history = _git_history(
        repo, "log", "--no-show-signature", "--no-follow", "--format=%H %ct", "--", *pathspecs
    )
    later: list[str] = []
    for line in history.splitlines():
        sha, seconds = line.split()
        when = _from_epoch(seconds)
        if when is not None and when > after:
            later.append(sha)
    if not later:
        return None
    # `-c` ignores `--relative` for merges, so take root-relative paths and strip the prefix.
    prefix = _git_history(repo, "rev-parse", "--show-prefix")
    out = _git_history(
        repo,
        "-c",
        "diff.relative=false",
        "log",
        "--no-walk",
        "--stdin",
        "--no-show-signature",
        "--no-follow",
        "-c",  # list what a merge itself changed; by default merges list nothing
        "--name-only",
        "--no-renames",
        "-z",
        "--format=/%ct",  # changed paths are never absolute, so `/` marks a commit
        "--",
        *pathspecs,
        stdin="\n".join(later),
    )
    newest: datetime | None = None
    committed: datetime | None = None
    for token in out.split("\0"):
        if token.startswith("/"):
            committed = _from_epoch(token[1:])
            continue
        path = token.removeprefix("\n")  # git puts a newline before a commit's first path
        if not path or committed is None or (newest is not None and committed <= newest):
            continue
        if counts(path.removeprefix(prefix)):
            newest = committed
    return newest


def resolve(repo: Path, doc: Path) -> Freshness:
    """Resolve when doc (a path under repo) was last updated: stamp, then git, then unknown.

    Git dates are only trustworthy on a full clone; callers must rule out
    `is_shallow(repo)` first.
    """
    stamped = _stamp_date(doc)
    if stamped is not None:
        return Freshness(FreshnessSource.STAMP, stamped)
    try:
        committed = git_date(repo, doc)
    except HistoryError:
        committed = None
    if committed is not None:
        return Freshness(FreshnessSource.GIT, committed)
    return Freshness(FreshnessSource.UNKNOWN)
