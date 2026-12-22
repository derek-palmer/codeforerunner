"""Freshness resolver (stamp > git > unknown) and the RS1 doc-age and RS2 out-of-sync rules."""
from __future__ import annotations

import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from codeforerunner import check, config, freshness
from codeforerunner.cli import main
from codeforerunner.config import CheckConfig, StalenessConfig
from codeforerunner.freshness import Freshness, FreshnessSource, is_shallow, resolve

NOW = datetime(2026, 6, 30, 12, 0, tzinfo=timezone.utc)
STAMPED = datetime(2026, 5, 1, 8, 30, tzinfo=timezone.utc)
UNKNOWN = Freshness(FreshnessSource.UNKNOWN)
STALENESS_YAML = "tasks:\n  check:\n    staleness:\n      stale_after_days: 30\n"


@pytest.fixture(autouse=True)
def _isolated_git(monkeypatch):
    """Keep the runner's git config, and any enclosing git hook's env, out of the tests."""
    for name in [n for n in os.environ if n.startswith("GIT_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", os.devnull)


def _git(repo: Path, *args: str, when: datetime = NOW) -> None:
    env = {
        **os.environ,
        "GIT_AUTHOR_DATE": when.isoformat(),
        "GIT_COMMITTER_DATE": when.isoformat(),
    }
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        check=True,
        capture_output=True,
        env=env,
    )


def _commit(repo: Path, rel: str, text: str, when: datetime) -> Path:
    if not (repo / ".git").exists():
        repo.mkdir(parents=True, exist_ok=True)
        _git(repo, "init")
    doc = _write(repo, rel, text)
    _git(repo, "add", "--", rel)
    _git(repo, "commit", "-m", rel, when=when)
    return doc


def _write(repo: Path, rel: str, text: str) -> Path:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _stamp(value: str) -> str:
    return f"---\ntitle: x\nforerunner_updated: {value}\nforerunner_task: readme\n---\n\n# Doc\n"


def _shallow_clone(tmp_path: Path) -> Path:
    """Depth-1 clone of a repo whose README is a year old but whose HEAD is current."""
    origin = tmp_path / "origin"
    _commit(origin, "README.md", "# Old\n", NOW - timedelta(days=365))
    _commit(origin, "other.txt", "x\n", datetime.now(timezone.utc))
    clone = tmp_path / "clone"
    _git(tmp_path, "clone", "--depth", "1", origin.as_uri(), str(clone))
    return clone


def _stale(repo: Path, days: int = 30, **kwargs) -> list[check.Violation]:
    cfg = CheckConfig(staleness=StalenessConfig(stale_after_days=days), **kwargs)
    return [v for v in check.run(repo, cfg, now=NOW) if v.rule_id == "RS1-stale-doc"]


def _out_of_sync(repo: Path, watch=None, **kwargs) -> list[check.Violation]:
    staleness = StalenessConfig(stale_after_days=30, watch=watch or {})
    cfg = CheckConfig(staleness=staleness, **kwargs)
    return [v for v in check.run(repo, cfg, now=NOW) if v.rule_id == "RS2-readme-out-of-sync"]


# ── Resolver ──────────────────────────────────────────────────────────────────


def test_stamp_beats_git(tmp_path):
    doc = _commit(tmp_path, "README.md", _stamp("2026-05-01T08:30:00Z"), NOW)
    assert resolve(tmp_path, doc) == Freshness(FreshnessSource.STAMP, STAMPED)


@pytest.mark.parametrize(
    "value,expected",
    [
        ("'2026-05-01T08:30:00Z'", STAMPED),
        ("2026-05-01T08:30:00", STAMPED),
        ("2026-05-01T10:30:00+02:00", STAMPED),
        ("2026-05-01", datetime(2026, 5, 1, tzinfo=timezone.utc)),
    ],
    ids=["quoted", "no-offset-is-utc", "offset", "date-only"],
)
def test_stamp_formats(tmp_path, value, expected):
    doc = _write(tmp_path, "README.md", _stamp(value))
    assert resolve(tmp_path, doc) == Freshness(FreshnessSource.STAMP, expected)


def test_stamp_in_a_crlf_checkout(tmp_path):
    doc = tmp_path / "README.md"
    doc.write_bytes(_stamp("2026-05-01T08:30:00Z").replace("\n", "\r\n").encode())
    assert resolve(tmp_path, doc) == Freshness(FreshnessSource.STAMP, STAMPED)


def test_git_fallback_uses_the_docs_own_last_commit(tmp_path):
    old = NOW - timedelta(days=90)
    doc = _commit(tmp_path, "docs/a.md", "# A\n", old)
    _commit(tmp_path, "docs/b.md", "# B\n", NOW)
    assert resolve(tmp_path, doc) == Freshness(FreshnessSource.GIT, old)


@pytest.mark.parametrize(
    "text",
    [
        _stamp("yesterday"),
        _stamp("2026-13-45T00:00:00Z"),
        _stamp(""),
        _stamp("!!timestamp invalid"),
        _stamp("!!bool invalid"),
        _stamp("!!int ''"),
        "---\n: [bad\n---\n",
        "# Doc\n\n```yaml\n---\nforerunner_updated: 2026-05-01T08:30:00Z\n---\n```\n",
    ],
    ids=[
        "not-a-date",
        "impossible-date",
        "empty",
        "bad-timestamp-tag",
        "bad-bool-tag",
        "bad-int-tag",
        "bad-yaml",
        "example-in-body",
    ],
)
def test_unusable_stamp_falls_back_to_git(tmp_path, text):
    doc = _commit(tmp_path, "README.md", text, NOW)
    assert resolve(tmp_path, doc) == Freshness(FreshnessSource.GIT, NOW)


def test_unknown_outside_a_git_repo(tmp_path):
    doc = _write(tmp_path, "README.md", "# Doc\n")
    os.utime(doc, (0, 0))  # an ancient mtime must not be consulted
    assert resolve(tmp_path, doc) == UNKNOWN


def test_unknown_when_untracked(tmp_path):
    _commit(tmp_path, "other.txt", "x\n", NOW)
    assert resolve(tmp_path, _write(tmp_path, "README.md", "# Doc\n")) == UNKNOWN


def test_unknown_when_a_new_doc_reuses_a_deleted_path(tmp_path):
    _commit(tmp_path, "docs/plan.md", "# Old\n", NOW - timedelta(days=90))
    _git(tmp_path, "rm", "docs/plan.md")
    _git(tmp_path, "commit", "-m", "drop", when=NOW - timedelta(days=60))
    doc = _write(tmp_path, "docs/plan.md", "# New\n")
    assert resolve(tmp_path, doc) == UNKNOWN


def test_git_date_reads_a_name_with_glob_characters_literally(tmp_path):
    old = NOW - timedelta(days=90)
    doc = _commit(tmp_path, "docs/[a].md", "# A\n", old)
    _commit(tmp_path, "docs/a.md", "# B\n", NOW)
    assert resolve(tmp_path, doc) == Freshness(FreshnessSource.GIT, old)
    _git(tmp_path, "rm", "docs/[[]a].md")
    _git(tmp_path, "commit", "-m", "drop")
    assert resolve(tmp_path, _write(tmp_path, "docs/[a].md", "# New\n")) == UNKNOWN


def test_unknown_when_a_new_doc_replaces_a_tracked_directory(tmp_path):
    inner = _commit(tmp_path, "docs/guide.md/part.md", "# Part\n", NOW - timedelta(days=90))
    inner.unlink()
    inner.parent.rmdir()
    doc = _write(tmp_path, "docs/guide.md", "# New\n")
    assert resolve(tmp_path, doc) == UNKNOWN


def test_inherited_git_env_does_not_redirect_to_another_repo(tmp_path, monkeypatch):
    clone = _shallow_clone(tmp_path)
    old = NOW - timedelta(days=90)
    doc = _commit(tmp_path / "target", "README.md", "# Doc\n", old)
    other = tmp_path / "other"
    _commit(other, "README.md", "# Other\n", NOW)
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    assert is_shallow(clone)
    assert resolve(tmp_path / "target", doc) == Freshness(FreshnessSource.GIT, old)


@pytest.mark.parametrize(
    "field",
    ["title: !ENV DOC_TITLE", "nav: !custom {a: 1}", "draft: !!bool invalid"],
    ids=["custom-scalar", "custom-mapping", "bad-standard-tag"],
)
def test_stamp_survives_unrelated_tagged_fields(tmp_path, field):
    text = f"---\n{field}\nforerunner_updated: 2026-05-01T08:30:00Z\n---\n\n# Doc\n"
    doc = _commit(tmp_path, "README.md", text, NOW)
    assert resolve(tmp_path, doc) == Freshness(FreshnessSource.STAMP, STAMPED)


def test_git_date_when_repo_is_a_subdirectory(tmp_path):
    doc = _commit(tmp_path, "pkg/docs/a.md", "# A\n", NOW)
    assert resolve(tmp_path / "pkg", doc) == Freshness(FreshnessSource.GIT, NOW)


def test_unknown_when_git_is_not_installed(tmp_path, monkeypatch):
    doc = _commit(tmp_path, "README.md", "# Doc\n", NOW)
    monkeypatch.setenv("PATH", "")
    assert resolve(tmp_path, doc) == UNKNOWN
    assert not is_shallow(tmp_path)


def test_shallow_detection(tmp_path):
    clone = _shallow_clone(tmp_path)
    assert is_shallow(clone)
    assert not is_shallow(tmp_path / "origin")
    assert not is_shallow(tmp_path)  # not a git repo


def test_shallow_detection_without_git(tmp_path, monkeypatch):
    clone = _shallow_clone(tmp_path)
    (clone / "docs").mkdir()
    worktree = tmp_path / "worktree"
    _git(clone, "worktree", "add", str(worktree))
    monkeypatch.setenv("PATH", "")
    assert is_shallow(clone)
    assert is_shallow(clone / "docs")
    assert is_shallow(worktree)
    assert not is_shallow(tmp_path / "origin")
    assert not is_shallow(tmp_path)


# ── RS1 rule ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "age,flagged",
    [
        (timedelta(days=30), False),
        (timedelta(days=31) - timedelta(seconds=1), False),
        (timedelta(days=31), True),
        (timedelta(days=-1), False),
    ],
    ids=["at-window", "under-one-day-past", "past-window", "future"],
)
def test_window_boundary(tmp_path, age, flagged):
    _write(tmp_path, "README.md", _stamp((NOW - age).isoformat()))
    assert bool(_stale(tmp_path)) is flagged


def test_violation_names_doc_age_and_severity(tmp_path):
    doc = _commit(tmp_path, "docs/a.md", "# A\n", NOW - timedelta(days=45))
    (v,) = _stale(tmp_path)
    assert v.path == doc
    assert v.severity == "MEDIUM"
    assert "45 days ago" in v.message
    assert "from git" in v.message


def test_unknown_date_is_not_flagged(tmp_path):
    _write(tmp_path, "README.md", "# Doc\n")
    assert _stale(tmp_path, days=1) == []


def test_rule_respects_ignore_paths(tmp_path):
    for rel in ("docs/a.md", "docs/adr/0001.md"):
        _write(tmp_path, rel, _stamp("2020-01-01T00:00:00Z"))
    vs = _stale(tmp_path, ignore_paths=("docs/adr/*",))
    assert [v.path.name for v in vs] == ["a.md"]


def test_rule_respects_enabled_rules(tmp_path):
    _write(tmp_path, "README.md", _stamp("2020-01-01T00:00:00Z"))
    assert _stale(tmp_path, enabled_rules=("R1-no-cli",)) == []
    assert len(_stale(tmp_path, enabled_rules=("RS1-stale-doc",))) == 1


# ── RS2 rule ──────────────────────────────────────────────────────────────────

HOUR = timedelta(hours=1)


def test_code_newer_than_readme_is_flagged_with_both_dates(tmp_path):
    readme = _commit(tmp_path, "README.md", "# Doc\n", NOW - timedelta(days=3))
    _commit(tmp_path, "src/a.py", "a\n", NOW - timedelta(days=1))
    _commit(tmp_path, "docs/a.md", "# A\n", NOW)
    (v,) = _out_of_sync(tmp_path)
    assert (v.path, v.severity) == (readme, "MEDIUM")
    assert "2026-06-29 12:00:00 UTC" in v.message
    assert "2026-06-27 12:00:00 UTC" in v.message


def test_readme_newer_than_code_is_in_sync(tmp_path):
    _commit(tmp_path, "src/a.py", "a\n", NOW - timedelta(days=800))
    _commit(tmp_path, "README.md", "# Doc\n", NOW - timedelta(days=730))
    assert _out_of_sync(tmp_path) == []


def test_code_and_readme_in_one_commit_is_in_sync(tmp_path):
    _commit(tmp_path, "README.md", "# Doc\n", NOW - HOUR)
    _write(tmp_path, "README.md", "# Doc 2\n")
    _write(tmp_path, "a.py", "a\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "both")
    assert _out_of_sync(tmp_path) == []


def test_one_second_newer_is_flagged(tmp_path):
    _commit(tmp_path, "README.md", "# Doc\n", NOW)
    _commit(tmp_path, "a.py", "a\n", NOW + timedelta(seconds=1))
    assert len(_out_of_sync(tmp_path)) == 1


@pytest.mark.parametrize("stamp,code_age,flagged", [(NOW, 1, True), (STAMPED, 3, False)])
def test_sync_ignores_the_stamp(tmp_path, stamp, code_age, flagged):
    _commit(tmp_path, "a.py", "a\n", NOW - 4 * HOUR)
    _commit(tmp_path, "README.md", _stamp(stamp.isoformat()), NOW - 2 * HOUR)
    _commit(tmp_path, "b.py", "b\n", NOW - code_age * HOUR)
    assert bool(_out_of_sync(tmp_path)) is flagged


@pytest.mark.parametrize(
    "rel,flagged",
    [
        ("docs/a.md", False),
        ("docs/img/flow.svg", False),
        ("CHANGELOG.md", False),
        ("packages/a/README.md", False),
        (".forerunner/scan.md", False),
        ("src/prompts/task.md", True),
        ("src/docs/a.py", True),
        ("src/na\u00efve x.py", True),
    ],
)
def test_what_counts_as_source(tmp_path, rel, flagged):
    _commit(tmp_path, "README.md", "# Doc\n", NOW - HOUR)
    _commit(tmp_path, rel, "x\n", NOW)
    assert bool(_out_of_sync(tmp_path)) is flagged


def test_sync_respects_ignore_paths(tmp_path):
    _commit(tmp_path, "README.md", "# Doc\n", NOW - 3 * HOUR)
    _commit(tmp_path, "vendor/x/na\u00efve.py", "x\n", NOW)
    assert _out_of_sync(tmp_path, ignore_paths=("vendor/*/na\u00efve.py",)) == []
    assert _out_of_sync(tmp_path, ignore_paths=("README.md",)) == []
    # An ignored commit must not hide an older one that does count.
    _commit(tmp_path, "a.py", "a\n", NOW - HOUR)
    (v,) = _out_of_sync(tmp_path, ignore_paths=("vendor/*",))
    assert "11:00:00 UTC, after" in v.message


def test_deleting_code_counts_as_a_change(tmp_path):
    _commit(tmp_path, "a.py", "a\n", NOW - 2 * HOUR)
    _commit(tmp_path, "README.md", "# Doc\n", NOW - HOUR)
    _git(tmp_path, "rm", "a.py")
    _git(tmp_path, "commit", "-m", "drop")
    assert len(_out_of_sync(tmp_path)) == 1


@pytest.mark.parametrize("edited_in_merge", [False, True])
def test_merge_counts_only_when_it_changes_code_itself(tmp_path, edited_in_merge):
    _commit(tmp_path, "a.py", "a\n", NOW - 5 * HOUR)
    _git(tmp_path, "checkout", "-b", "topic")
    _commit(tmp_path, "b.py", "b\n", NOW - 4 * HOUR)
    _git(tmp_path, "checkout", "-")
    _commit(tmp_path, "README.md", "# Doc\n", NOW - 3 * HOUR)
    _git(tmp_path, "merge", "--no-ff", "--no-commit", "topic")
    if edited_in_merge:
        _write(tmp_path, "b.py", "resolved\n")
        _git(tmp_path, "add", "b.py")
    _git(tmp_path, "commit", "-m", "merge")
    assert bool(_out_of_sync(tmp_path)) is edited_in_merge


def test_sync_when_repo_is_a_subdirectory(tmp_path):
    _commit(tmp_path, "pkg/README.md", "# Doc\n", NOW - 3 * HOUR)
    _commit(tmp_path, "pkg/docs/a.md", "# A\n", NOW - 2 * HOUR)
    _commit(tmp_path, "other/a.py", "a\n", NOW - HOUR)
    assert _out_of_sync(tmp_path / "pkg") == []
    _commit(tmp_path, "pkg/a.py", "a\n", NOW)
    assert len(_out_of_sync(tmp_path / "pkg")) == 1


def test_sync_in_a_subdirectory_reads_merge_paths_relative_to_it(tmp_path):
    _commit(tmp_path, "pkg/README.md", "# Doc\n", NOW - 5 * HOUR)
    _git(tmp_path, "checkout", "-b", "topic")
    _commit(tmp_path, "pkg/docs/a.md", "# A\n", NOW - 4 * HOUR)
    _commit(tmp_path, "pkg/vendor/a.py", "a\n", NOW - 4 * HOUR)
    _git(tmp_path, "checkout", "-")
    _commit(tmp_path, "pkg/docs/b.md", "# B\n", NOW - 3 * HOUR)
    _git(tmp_path, "merge", "--no-ff", "--no-commit", "topic")
    _write(tmp_path, "pkg/docs/a.md", "# Resolved\n")
    _write(tmp_path, "pkg/vendor/a.py", "resolved\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "merge")
    assert _out_of_sync(tmp_path / "pkg", ignore_paths=("vendor/*",)) == []
    assert len(_out_of_sync(tmp_path / "pkg")) == 1


def test_later_commit_with_an_earlier_date_does_not_hide_newer_code(tmp_path):
    _commit(tmp_path, "README.md", "# Doc\n", NOW - 2 * HOUR)
    _commit(tmp_path, "a.py", "a\n", NOW - HOUR)
    _commit(tmp_path, "b.py", "b\n", NOW - 3 * HOUR)  # clock skew
    (v,) = _out_of_sync(tmp_path)
    assert "11:00:00 UTC, after" in v.message


def test_sync_is_quiet_when_readme_has_no_git_date(tmp_path):
    _commit(tmp_path, "a.py", "a\n", NOW)
    assert _out_of_sync(tmp_path) == []  # no README
    _write(tmp_path, "README.md", "# Doc\n")
    assert _out_of_sync(tmp_path) == []  # untracked README


@pytest.mark.parametrize("failing", ["--format=%ct", "--format=%H %ct", "--name-only"], ids=["readme", "dates", "paths"])
def test_failed_history_query_is_an_error_not_a_pass(tmp_path, monkeypatch, failing):
    _commit(tmp_path, "README.md", "# Doc\n", NOW - HOUR)
    _commit(tmp_path, "a.py", "a\n", NOW)
    real = freshness._git
    monkeypatch.setattr(
        freshness, "_git", lambda repo, *a, **k: None if failing in a else real(repo, *a, **k)
    )
    with pytest.raises(check.CheckError, match="git history"):
        _out_of_sync(tmp_path)


def test_sync_is_an_error_when_a_git_repo_cannot_be_read(tmp_path, monkeypatch):
    _commit(tmp_path, "README.md", "# Doc\n", NOW - HOUR)
    _commit(tmp_path, "a.py", "a\n", NOW)
    monkeypatch.setenv("PATH", "")
    with pytest.raises(check.CheckError, match="git history"):
        _out_of_sync(tmp_path)


def test_sync_is_an_error_when_head_cannot_be_read(tmp_path):
    _commit(tmp_path, "README.md", "# Doc\n", NOW - HOUR)
    _commit(tmp_path, "a.py", "a\n", NOW)
    tree = subprocess.run(
        ["git", "-C", str(tmp_path), "rev-parse", "HEAD^{tree}"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()
    obj = tmp_path / ".git" / "objects" / tree[:2] / tree[2:]
    obj.chmod(0o644)
    obj.unlink()
    with pytest.raises(check.CheckError, match="git history"):
        _out_of_sync(tmp_path)
    assert resolve(tmp_path, tmp_path / "README.md") == UNKNOWN


def test_sync_is_an_error_when_the_current_branch_is_broken(tmp_path):
    _commit(tmp_path, "README.md", "# Doc\n", NOW - HOUR)
    _git(tmp_path, "checkout", "-b", "topic")
    (tmp_path / ".git" / "refs" / "heads" / "topic").write_text("garbage\n")
    with pytest.raises(check.CheckError, match="git history"):
        _out_of_sync(tmp_path)


def test_sync_is_quiet_before_the_first_commit(tmp_path):
    _git(tmp_path, "init")
    _write(tmp_path, "README.md", "# Doc\n")
    assert _out_of_sync(tmp_path) == []


def test_sync_is_quiet_outside_a_git_repo(tmp_path):
    _write(tmp_path, "README.md", "# Doc\n")
    assert _out_of_sync(tmp_path) == []


def test_cli_exits_2_when_git_cannot_list_changed_paths(tmp_path, capsys):
    _commit(tmp_path, "README.md", "# Doc\n", NOW - HOUR)
    _commit(tmp_path, "a.py", "a\n", NOW)
    _git(tmp_path, "config", "diff.orderFile", str(tmp_path / "missing"))
    _write(tmp_path, "forerunner.config.yaml", STALENESS_YAML)
    assert main(["--repo", str(tmp_path), "check"]) == 2
    assert "git history" in capsys.readouterr().err


def test_sync_is_opt_in_and_respects_enabled_rules(tmp_path):
    _commit(tmp_path, "README.md", "# Doc\n", NOW - HOUR)
    _commit(tmp_path, "a.py", "a\n", NOW)
    assert check.run(tmp_path, CheckConfig(), now=NOW) == []
    assert _out_of_sync(tmp_path, enabled_rules=("RS1-stale-doc",)) == []
    assert len(_out_of_sync(tmp_path, enabled_rules=("RS2-readme-out-of-sync",))) == 1


def test_cli_shallow_clone_with_only_the_sync_rule_exits_2(tmp_path, capsys):
    clone = _shallow_clone(tmp_path)
    body = STALENESS_YAML + "    enabled_rules: [RS2-readme-out-of-sync]\n"
    _write(clone, "forerunner.config.yaml", body)
    assert main(["--repo", str(clone), "check"]) == 2
    assert "fetch-depth: 0" in capsys.readouterr().err


# ── RS2 watch globs ───────────────────────────────────────────────────────────

ROUTES = {"docs/api.md": ("src/**/routes/**",)}


@pytest.mark.parametrize(
    "rel,flagged",
    [
        ("src/routes/a.py", True),
        ("src/app/v1/routes/x/a.py", True),
        ("src/build.py", False),
        ("docs/other.md", False),
    ],
)
def test_watched_doc_is_compared_against_its_own_globs_only(tmp_path, rel, flagged):
    _commit(tmp_path, "src/routes/first.py", "a\n", NOW - 3 * HOUR)
    doc = _commit(tmp_path, "docs/api.md", "# API\n", NOW - 2 * HOUR)
    _commit(tmp_path, rel, "x\n", NOW - HOUR)
    vs = _out_of_sync(tmp_path, ROUTES)
    assert [v.path for v in vs] == ([doc] if flagged else [])
    if flagged:
        assert vs[0].severity == "MEDIUM"
        assert "11:00:00 UTC, after docs/api.md was last committed 2026-06-30 10:00:00" in vs[0].message


def test_watched_doc_updated_after_its_code_is_in_sync(tmp_path):
    _commit(tmp_path, "src/routes/a.py", "a\n", NOW - HOUR)
    _commit(tmp_path, "docs/api.md", "# API\n", NOW)
    assert _out_of_sync(tmp_path, ROUTES) == []


def test_any_of_several_globs_can_flag_a_watched_doc(tmp_path):
    _commit(tmp_path, "src/config.py", "a\n", NOW - 3 * HOUR)
    _commit(tmp_path, "docs/stack.md", "# Stack\n", NOW - 2 * HOUR)
    _commit(tmp_path, "pyproject.toml", "x\n", NOW)
    assert len(_out_of_sync(tmp_path, {"docs/stack.md": ("src/**/config*", "pyproject.toml")})) == 1


def test_deleting_watched_code_flags_the_doc(tmp_path):
    _commit(tmp_path, "src/routes/a.py", "a\n", NOW - 3 * HOUR)
    _commit(tmp_path, "src/routes/b.py", "b\n", NOW - 3 * HOUR)
    doc = _commit(tmp_path, "docs/api.md", "# API\n", NOW - HOUR)
    _git(tmp_path, "rm", "src/routes/b.py")
    _git(tmp_path, "commit", "-m", "drop")
    assert [v.path for v in _out_of_sync(tmp_path, ROUTES)] == [doc]


def test_doc_without_a_watch_entry_is_not_checked_for_sync(tmp_path):
    old = _commit(tmp_path, "docs/guide.md", "# Guide\n", NOW - timedelta(days=90))
    _commit(tmp_path, "docs/api.md", "# API\n", NOW - timedelta(days=90))
    _commit(tmp_path, "src/routes/a.py", "a\n", NOW)
    assert [v.path.name for v in _out_of_sync(tmp_path, ROUTES)] == ["api.md"]
    assert old in [v.path for v in _stale(tmp_path)]  # the age rule still applies


def test_readme_keeps_its_default_unless_watch_overrides_it(tmp_path):
    _commit(tmp_path, "src/routes/a.py", "a\n", NOW - 3 * HOUR)
    readme = _commit(tmp_path, "README.md", "# Doc\n", NOW - 2 * HOUR)
    _commit(tmp_path, "docs/api.md", "# API\n", NOW - HOUR)
    _commit(tmp_path, "src/build.py", "b\n", NOW - HOUR)
    assert [v.path for v in _out_of_sync(tmp_path, ROUTES)] == [readme]
    override = {"README.md": ("src/routes/*",)}
    assert _out_of_sync(tmp_path, override) == []
    _commit(tmp_path, "src/routes/b.py", "b\n", NOW)
    (v,) = _out_of_sync(tmp_path, override)
    assert (v.path, "watched code" in v.message) == (readme, True)


@pytest.mark.parametrize("untracked", [False, True])
def test_glob_matching_no_tracked_file_is_reported(tmp_path, untracked):
    _commit(tmp_path, "src/routes/a.py", "a\n", NOW - HOUR)
    _commit(tmp_path, "docs/api.md", "# API\n", NOW)
    if untracked:
        _write(tmp_path, "src/handler/a.py", "a\n")
    watch = {"docs/api.md": ("src/routes/**", "src/handler/**")}
    (v,) = _out_of_sync(tmp_path, watch)
    assert (v.path.name, v.severity) == ("forerunner.config.yaml", "MEDIUM")
    assert "'src/handler/**' for docs/api.md matches no tracked files" in v.message


def test_unmatched_glob_does_not_hide_drift_in_the_others(tmp_path):
    _commit(tmp_path, "docs/api.md", "# API\n", NOW - HOUR)
    _commit(tmp_path, "src/routes/a.py", "a\n", NOW)
    vs = _out_of_sync(tmp_path, {"docs/api.md": ("nope/**", "src/routes/**")})
    assert [v.path.name for v in vs] == ["forerunner.config.yaml", "api.md"]


def test_unmatched_glob_is_reported_for_an_uncommitted_doc(tmp_path):
    _commit(tmp_path, "a.py", "a\n", NOW)
    _write(tmp_path, "docs/api.md", "# API\n")
    assert len(_out_of_sync(tmp_path, ROUTES)) == 1


def test_unmatched_glob_is_reported_before_the_first_commit(tmp_path):
    _git(tmp_path, "init")
    _write(tmp_path, "docs/api.md", "# API\n")
    _write(tmp_path, "src/routes/a.py", "a\n")
    (v,) = _out_of_sync(tmp_path, ROUTES)
    assert "matches no tracked files" in v.message
    _git(tmp_path, "add", ".")
    assert _out_of_sync(tmp_path, ROUTES) == []


def test_watch_outside_a_git_repo_is_an_error_not_a_pass(tmp_path):
    _write(tmp_path, "README.md", "# Doc\n")
    _write(tmp_path, "docs/api.md", "# API\n")
    with pytest.raises(check.CheckError, match="docs/api.md.*not a git repository"):
        _out_of_sync(tmp_path, {"docs/api.md": ("src/typo/**",)})
    assert _out_of_sync(tmp_path) == []  # the README default stays quiet
    assert _out_of_sync(tmp_path, ROUTES, ignore_paths=("docs/*",)) == []


@pytest.mark.parametrize("mode", ["LITERAL", "GLOB", "NOGLOB", "ICASE"])
def test_sync_ignores_inherited_pathspec_settings(tmp_path, monkeypatch, mode):
    _commit(tmp_path, "README.md", "# Doc\n", NOW - HOUR)
    _commit(tmp_path, "docs/api.md", "# API\n", NOW - HOUR)
    _commit(tmp_path, "src/routes/a.py", "a\n", NOW)
    monkeypatch.setenv(f"GIT_{mode}_PATHSPECS", "1")
    assert [v.path.name for v in _out_of_sync(tmp_path, ROUTES)] == ["README.md", "api.md"]
    (v,) = _out_of_sync(tmp_path, {"README.md": ("SRC/**",)})
    assert "matches no tracked files" in v.message


def test_watch_glob_can_escape_special_characters(tmp_path):
    _commit(tmp_path, "docs/api.md", "# API\n", NOW - HOUR)
    _commit(tmp_path, "[id]/a.py", "a\n", NOW)
    watch = _parse_watch({"docs/api.md": [r"\[id\]/**"]})
    assert [v.path.name for v in _out_of_sync(tmp_path, watch)] == ["api.md"]


def test_ignore_paths_skips_a_watched_doc_but_not_its_globs(tmp_path):
    _commit(tmp_path, "docs/testing.md", "# Tests\n", NOW - HOUR)
    _commit(tmp_path, "tests/a.py", "a\n", NOW)
    watch = {"docs/testing.md": ("tests/**",)}
    assert len(_out_of_sync(tmp_path, watch, ignore_paths=("tests/*",))) == 1
    assert _out_of_sync(tmp_path, watch, ignore_paths=("docs/*",)) == []


def test_watch_globs_are_relative_to_a_subdirectory_repo(tmp_path):
    _commit(tmp_path, "pkg/src/routes/a.py", "a\n", NOW - 3 * HOUR)
    _commit(tmp_path, "pkg/docs/api.md", "# API\n", NOW - 2 * HOUR)
    _commit(tmp_path, "src/routes/a.py", "a\n", NOW - HOUR)
    assert _out_of_sync(tmp_path / "pkg", ROUTES) == []
    _commit(tmp_path, "pkg/src/routes/b.py", "b\n", NOW)
    assert len(_out_of_sync(tmp_path / "pkg", ROUTES)) == 1


# ── CLI ───────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "body,expected_rc",
    [(STALENESS_YAML, 1), ("tasks:\n  check:\n    ignore_paths: []\n", 0)],
    ids=["configured", "absent"],
)
def test_cli_runs_rule_only_when_configured(tmp_path, capsys, body, expected_rc):
    _write(tmp_path, "README.md", _stamp("2020-01-01T00:00:00Z"))
    _write(tmp_path, "forerunner.config.yaml", body)
    assert main(["--repo", str(tmp_path), "check"]) == expected_rc
    assert ("[BLOCK MEDIUM] RS1-stale-doc" in capsys.readouterr().err) is (expected_rc == 1)


@pytest.mark.parametrize("has_git", [True, False], ids=["git", "no-git"])
def test_cli_shallow_clone_with_staleness_exits_2(tmp_path, capsys, monkeypatch, has_git):
    clone = _shallow_clone(tmp_path)
    if not has_git:
        monkeypatch.setenv("PATH", "")
    _write(clone, "forerunner.config.yaml", STALENESS_YAML)
    assert main(["--repo", str(clone), "check"]) == 2
    assert "fetch-depth: 0" in capsys.readouterr().err


@pytest.mark.parametrize(
    "body",
    ["ignore_patterns: []\n", STALENESS_YAML + "    enabled_rules: [R1-no-cli]\n"],
    ids=["absent", "not-in-enabled-rules"],
)
def test_cli_shallow_clone_without_staleness_is_unaffected(tmp_path, capsys, body):
    clone = _shallow_clone(tmp_path)
    _write(clone, "forerunner.config.yaml", body)
    assert main(["--repo", str(clone), "check"]) == 0
    assert capsys.readouterr().err == ""


# ── Config ────────────────────────────────────────────────────────────────────


def test_config_staleness_is_opt_in():
    assert config.parse({}).check.staleness is None
    assert config.parse({"tasks": {"check": {"staleness": None}}}).check.staleness is None


def test_config_parses_stale_after_days():
    cfg = config.parse({"tasks": {"check": {"staleness": {"stale_after_days": 45}}}})
    assert cfg.check.staleness == StalenessConfig(stale_after_days=45)


@pytest.mark.parametrize(
    "staleness",
    [
        {},
        {"stale_after_day": 30},
        {"stale_after_days": "soon"},
        {"stale_after_days": 0},
        {"stale_after_days": True},
        {"stale_after_days": 3.8},
        {"stale_after_days": float("inf")},
    ],
    ids=["empty", "misspelled", "not-an-int", "zero", "bool", "fraction", "infinity"],
)
def test_config_rejects_bad_staleness(staleness):
    with pytest.raises(config.ConfigError, match=r"tasks\.check\.staleness\.stale_after_days"):
        config.parse({"tasks": {"check": {"staleness": staleness}}})


def _parse_watch(watch):
    staleness = {"stale_after_days": 45, "watch": watch}
    return config.parse({"tasks": {"check": {"staleness": staleness}}}).check.staleness.watch


def test_config_parses_watch():
    assert _parse_watch(None) == {}
    assert _parse_watch({"./README.md": ["src/**"], "docs/a.md": ["a", "b/*"]}) == {
        "README.md": ("src/**",),
        "docs/a.md": ("a", "b/*"),
    }


@pytest.mark.parametrize(
    "watch",
    [
        ["docs/a.md"],
        {1: ["src/**"]},
        {"docs/a.md": "src/**"},
        {"docs/a.md": [1]},
        {"docs/a.md": []},
        {"docs/a.md": None},
        {"docs/a.md": [""]},
        {"docs/a.md": ["/src/**"]},
        {"docs/a.md": ["../src/**"]},
        {"/docs/a.md": ["src/**"]},
        {"../a.md": ["src/**"]},
        {"C:/other/README.md": ["src/**"]},
        {"C:README.md": ["src/**"]},
        {"..\\README.md": ["src/**"]},
        {".\\README.md": ["src/**"]},
        {"docs\\api.md": ["src/**"]},
        {"./D:/docs/api.md": ["src/**"]},
        {".": ["src/**"]},
        {"docs/a\0.md": ["src/**"]},
        {"docs/a.md": ["src/\0**"]},
        {"docs/a.md": ["src/\ud800**"]},
        {"README.md": ["a"], "./README.md": ["b"]},
    ],
    ids=[
        "not-a-mapping",
        "key-not-a-string",
        "globs-not-a-list",
        "glob-not-a-string",
        "no-globs",
        "null-globs",
        "empty-glob",
        "absolute-glob",
        "glob-outside-repo",
        "absolute-doc",
        "doc-outside-repo",
        "windows-absolute-doc",
        "windows-drive-relative-doc",
        "windows-doc-outside-repo",
        "backslash-alias-of-readme",
        "backslash-separator",
        "drive-hidden-by-dot-segment",
        "repo-root-as-doc",
        "null-byte-in-doc",
        "null-byte-in-glob",
        "surrogate-in-glob",
        "duplicate-doc",
    ],
)
def test_config_rejects_bad_watch(watch):
    with pytest.raises(config.ConfigError, match=r"tasks\.check\.staleness\.watch"):
        _parse_watch(watch)


WATCH_YAML = STALENESS_YAML + "      watch:\n        docs/api.md: ['src/**']\n"


def test_config_load_rejects_a_watch_key_naming_a_missing_doc(tmp_path, capsys):
    _write(tmp_path, "forerunner.config.yaml", WATCH_YAML)
    with pytest.raises(config.ConfigError, match="no such doc: 'docs/api.md'"):
        config.load_from_repo(tmp_path)
    assert main(["--repo", str(tmp_path), "check"]) == 2
    assert "docs/api.md" in capsys.readouterr().err
    _write(tmp_path, "docs/api.md", "# API\n")
    assert config.load_from_repo(tmp_path).check.staleness.watch == {"docs/api.md": ("src/**",)}


def test_cli_blocks_on_a_watched_doc_that_is_out_of_sync(tmp_path, capsys):
    now = datetime.now(timezone.utc)
    _commit(tmp_path, "docs/api.md", "# API\n", now - HOUR)
    _commit(tmp_path, "src/a.py", "a\n", now)
    _write(tmp_path, "forerunner.config.yaml", WATCH_YAML)
    assert main(["--repo", str(tmp_path), "check"]) == 1
    assert "docs/api.md:1: [BLOCK MEDIUM] RS2-readme-out-of-sync" in capsys.readouterr().err


# ── `forerunner check --json`, the check task's source of dates ───────────────


def _json_report(repo: Path, capsys, expected_rc: int) -> dict:
    """Run the check with --json; stdout must be one JSON object and stderr empty."""
    assert main(["--repo", str(repo), "check", "--json"]) == expected_rc
    captured = capsys.readouterr()
    assert captured.err == ""
    return json.loads(captured.out)


def _statuses(rows: list[dict]) -> dict[str, str]:
    return {row["path"]: row["status"] for row in rows}


def test_json_reports_age_and_sync_findings_as_stale(tmp_path, capsys):
    _commit(tmp_path, "README.md", "# R\n", NOW - timedelta(days=400))
    _commit(tmp_path, "src/a.py", "x = 1\n", NOW - timedelta(days=300))
    _write(tmp_path, "forerunner.config.yaml", STALENESS_YAML)
    report = _json_report(tmp_path, capsys, 1)
    assert {(f["path"], f["rule_id"], f["status"]) for f in report["findings"]} == {
        ("README.md", "RS1-stale-doc", "STALE"),
        ("README.md", "RS2-readme-out-of-sync", "STALE"),
    }
    assert report["error"] is None and report["unresolved"] == []


def test_json_reports_unknown_freshness_as_unverifiable_not_stale(tmp_path, capsys):
    _commit(tmp_path, "README.md", "# R\n", datetime.now(timezone.utc))
    _write(tmp_path, "docs/new.md", "# New\n")
    _write(tmp_path, "docs/stamped.md", _stamp(f"{datetime.now(timezone.utc):%Y-%m-%d}"))
    _write(tmp_path, "forerunner.config.yaml", STALENESS_YAML)
    report = _json_report(tmp_path, capsys, 0)
    assert report["findings"] == []
    assert _statuses(report["unresolved"]) == {"docs/new.md": "UNVERIFIABLE"}


@pytest.mark.parametrize(
    "extra,expected",
    [
        ("", {"README.md", "docs/a.md", "AGENTS.md"}),
        ("    ignore_paths: ['docs/*']\n", {"README.md", "AGENTS.md"}),
        ("    enabled_rules: [RS1-stale-doc]\n", {"README.md", "docs/a.md"}),
        ("    enabled_rules: [RS2-readme-out-of-sync]\n", {"README.md", "AGENTS.md"}),
        ("    enabled_rules: [R1-no-cli]\n", set()),
    ],
    ids=["all", "ignored", "age-only", "sync-only", "neither"],
)
def test_json_unresolved_covers_only_docs_the_enabled_rules_date(
    tmp_path, capsys, extra, expected
):
    _commit(tmp_path, "src/a.py", "x = 1\n", NOW)
    for rel in ("README.md", "docs/a.md", "AGENTS.md"):
        _write(tmp_path, rel, "# D\n")
    watch = "      watch:\n        AGENTS.md: ['src/*.py']\n"
    _write(tmp_path, "forerunner.config.yaml", STALENESS_YAML + watch + extra)
    assert set(_statuses(_json_report(tmp_path, capsys, 0)["unresolved"])) == expected


def test_json_never_reports_a_doc_of_unknown_freshness_as_stale(tmp_path, capsys):
    _commit(tmp_path, "pyproject.toml", 'version = "1.0.0"\n', NOW)
    for rel in ("README.md", "docs/version-audit.md"):
        _write(tmp_path, rel, "codeforerunner==0.0.1\n")
    _write(tmp_path, "forerunner.config.yaml", STALENESS_YAML)
    report = _json_report(tmp_path, capsys, 1)
    expected = {"README.md": "UNVERIFIABLE", "docs/version-audit.md": "UNVERIFIABLE"}
    assert _statuses(report["findings"]) == expected
    assert _statuses(report["unresolved"]) == expected

    # Without the staleness rules, only the version audit's age is in question.
    _write(tmp_path, "forerunner.config.yaml", "tasks: {}\n")
    report = _json_report(tmp_path, capsys, 1)
    assert _statuses(report["findings"]) == {**expected, "README.md": "STALE"}


@pytest.mark.parametrize("rules", ["", "    enabled_rules: [RS2-readme-out-of-sync]\n"])
def test_json_a_stamp_does_not_resolve_the_out_of_sync_rule(tmp_path, capsys, rules):
    _commit(tmp_path, "src/a.py", "x = 1\n", NOW)
    _write(tmp_path, "README.md", _stamp(f"{datetime.now(timezone.utc):%Y-%m-%d}"))
    _write(tmp_path, "forerunner.config.yaml", STALENESS_YAML + rules)
    report = _json_report(tmp_path, capsys, 0)
    assert _statuses(report["unresolved"]) == {"README.md": "UNVERIFIABLE"}
    assert "could not be compared" in report["unresolved"][0]["message"]


def test_json_a_date_finding_keeps_an_uncommitted_doc_stale(tmp_path, capsys):
    _commit(tmp_path, "src/a.py", "x = 1\n", NOW)
    for rel in ("README.md", "docs/version-audit.md"):
        _write(tmp_path, rel, _stamp("2020-01-01"))
    watch = "      watch:\n        docs/version-audit.md: ['src/**']\n"
    _write(tmp_path, "forerunner.config.yaml", STALENESS_YAML + watch)
    report = _json_report(tmp_path, capsys, 1)
    assert _statuses(report["findings"]) == {"README.md": "STALE", "docs/version-audit.md": "STALE"}
    assert report["unresolved"] == []

    # With the doc-age rule off, the audit's own window still settles its freshness.
    rules = "    enabled_rules: [RS2-readme-out-of-sync]\n"
    _write(tmp_path, "forerunner.config.yaml", STALENESS_YAML + watch + rules)
    report = _json_report(tmp_path, capsys, 0)
    assert report["version_audit"]["status"] == "STALE"
    assert _statuses(report["unresolved"]) == {"README.md": "UNVERIFIABLE"}


def test_json_does_not_offer_the_config_file_for_an_unmatched_glob(tmp_path, capsys):
    _commit(tmp_path, "README.md", "# R\n", datetime.now(timezone.utc))
    watch = "      watch:\n        README.md: ['nope/**']\n"
    _write(tmp_path, "forerunner.config.yaml", STALENESS_YAML + watch)
    report = _json_report(tmp_path, capsys, 1)
    assert _statuses(report["findings"]) == {"forerunner.config.yaml": "UNVERIFIABLE"}


def test_json_on_a_shallow_clone_resolves_nothing(tmp_path, capsys):
    clone = _shallow_clone(tmp_path)
    _write(clone, "forerunner.config.yaml", STALENESS_YAML)
    _write(clone, "docs/version-audit.md", "# V\n")
    _git(clone, "add", ".")
    _git(clone, "commit", "-m", "audit")
    report = _json_report(clone, capsys, 2)
    assert "fetch-depth: 0" in report["error"]
    assert report["findings"] == []
    assert _statuses(report["unresolved"]) == {
        "README.md": "UNVERIFIABLE",
        "docs/version-audit.md": "UNVERIFIABLE",
    }
    assert report["version_audit"]["status"] == "UNVERIFIABLE"
    assert report["staleness_window_days"] == 30


def test_json_with_an_invalid_config_knows_no_windows(tmp_path, capsys):
    _write(tmp_path, "README.md", "# R\n")
    _write(tmp_path, "docs/version-audit.md", _stamp("2020-01-01"))
    _write(tmp_path, "forerunner.config.yaml", "tasks: nope\n")
    report = _json_report(tmp_path, capsys, 2)
    assert report["configured"] is True and "invalid config" in report["error"]
    assert report["staleness_window_days"] is None
    assert report["version_audit_window_days"] is None
    assert report["version_audit"]["status"] == "UNVERIFIABLE"
    assert "README.md" in _statuses(report["unresolved"])


def test_json_without_a_config_runs_no_rules_but_uses_the_default_audit_window(tmp_path, capsys):
    _write(tmp_path, "README.md", "# R\n")
    report = _json_report(tmp_path, capsys, 0)
    assert report["configured"] is False
    assert report["findings"] == [] and report["unresolved"] == []
    assert report["staleness_window_days"] is None
    assert report["version_audit_window_days"] == 30
    assert report["version_audit"]["status"] == "MISSING"


@pytest.mark.parametrize(
    "window,expected", [(59, "STALE"), (60, "CURRENT")], ids=["past", "at-window"]
)
def test_version_audit_age_uses_the_configured_window(tmp_path, window, expected):
    _write(tmp_path, "docs/version-audit.md", _stamp("2026-05-01T08:30:00Z"))
    cfg = config.parse({"tasks": {"version_audit": {"stale_after_days": window}}})
    report = check.report(tmp_path, cfg, [], now=NOW)
    assert report["version_audit_window_days"] == window
    assert report["version_audit"]["status"] == expected
    assert f"stale_after_days is {window}" in report["version_audit"]["message"]


def test_version_audit_of_unknown_age_is_unverifiable(tmp_path):
    _write(tmp_path, "docs/version-audit.md", "# V\n")
    report = check.report(tmp_path, None, [], now=NOW)
    assert report["version_audit"]["status"] == "UNVERIFIABLE"


def test_version_audit_age_never_affects_the_exit_code(tmp_path, capsys):
    _write(tmp_path, "docs/version-audit.md", _stamp("2020-01-01"))
    _write(tmp_path, "forerunner.config.yaml", "tasks: {}\n")
    report = _json_report(tmp_path, capsys, 0)
    assert report["version_audit"]["status"] == "STALE"
    assert main(["--repo", str(tmp_path), "check"]) == 0
    assert capsys.readouterr() == ("", "")


def test_disabled_version_audit_has_no_row(tmp_path):
    cfg = config.parse({"tasks": {"version_audit": {"enabled": False}}})
    assert check.report(tmp_path, cfg, [], now=NOW)["version_audit"] is None
    _write(tmp_path, "docs/version-audit.md", _stamp("2020-01-01T00:00:00Z"))
    assert check.report(tmp_path, cfg, [], now=NOW)["version_audit"] is None


def test_json_keeps_findings_made_before_a_later_rule_failed(tmp_path, capsys):
    _write(tmp_path, "docs/api.md", _stamp("2020-01-01T00:00:00Z"))
    _write(tmp_path, "docs/new.md", "# New\n")
    _write(tmp_path, "forerunner.config.yaml", WATCH_YAML)  # RS2 fails: not a git repository
    report = _json_report(tmp_path, capsys, 2)
    assert "not a git repository" in report["error"]
    assert [(f["path"], f["rule_id"], f["status"]) for f in report["findings"]] == [
        ("docs/api.md", "RS1-stale-doc", "STALE")
    ]
    assert [u["path"] for u in report["unresolved"]] == ["docs/new.md"]


def test_missing_audit_is_unverifiable_when_the_config_cannot_be_read(tmp_path, capsys):
    _write(tmp_path, "forerunner.config.yaml", "tasks: [bad]\n")
    report = _json_report(tmp_path, capsys, 2)
    assert report["version_audit"]["status"] == "UNVERIFIABLE"  # it may be turned off
