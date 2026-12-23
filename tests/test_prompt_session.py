from __future__ import annotations

from pathlib import Path

import pytest

import codeforerunner
from codeforerunner.prompt_session import (
    SCAN_DONE_ENV,
    CliScanSignal,
    Denial,
    McpScanSignal,
    OutcomeKind,
    PromptSession,
)

PROMPTS_ROOT = Path(codeforerunner.__file__).parent / "prompts"


class FakeScanSignal:
    def __init__(self, satisfied: bool) -> None:
        self._satisfied = satisfied

    def satisfied(self) -> bool:
        return self._satisfied


def _write_artifact(root: Path) -> None:
    (root / ".forerunner").mkdir()
    (root / ".forerunner" / "scan.md").write_text("scan: {}\n", encoding="utf-8")


@pytest.fixture
def gated_repo(tmp_path, monkeypatch) -> Path:
    """A repo with config but no scan artifact and no env override."""
    monkeypatch.delenv(SCAN_DONE_ENV, raising=False)
    (tmp_path / "forerunner.config.yaml").write_text("", encoding="utf-8")
    return tmp_path


# ── gate rule: the same for every signal adapter ──────────────────────────────


@pytest.fixture(params=["cli", "mcp", "fake"])
def make_signal(request, gated_repo):
    """Build one adapter's signal in the requested state."""

    def make(satisfied: bool):
        if request.param == "fake":
            return FakeScanSignal(satisfied)
        if satisfied:
            _write_artifact(gated_repo)
        return {"cli": CliScanSignal, "mcp": McpScanSignal}[request.param](gated_repo)

    return make


def test_non_exempt_task_denied_when_scan_not_satisfied(make_signal):
    result = PromptSession(PROMPTS_ROOT, make_signal(False)).can_run("readme")
    assert result.allowed is False
    assert result.reason is Denial.SCAN_REQUIRED


@pytest.mark.parametrize("name", ["scan", "init-agent-onboarding"])
def test_exempt_task_allowed_when_scan_not_satisfied(make_signal, name):
    result = PromptSession(PROMPTS_ROOT, make_signal(False)).can_run(name)
    assert result.allowed is True
    assert result.task.name == name


def test_non_exempt_task_allowed_when_scan_satisfied(make_signal):
    result = PromptSession(PROMPTS_ROOT, make_signal(True)).can_run("readme")
    assert result.allowed is True
    assert result.task.name == "readme"


# ── signals: intentionally different per adapter (ADR-0001) ───────────────────


def test_env_override_satisfies_cli_only(gated_repo, monkeypatch):
    monkeypatch.setenv(SCAN_DONE_ENV, "1")
    assert CliScanSignal(gated_repo).satisfied() is True
    assert McpScanSignal(gated_repo).satisfied() is False


def test_absent_config_satisfies_cli_only(gated_repo):
    (gated_repo / "forerunner.config.yaml").unlink()
    assert CliScanSignal(gated_repo).satisfied() is True
    assert McpScanSignal(gated_repo).satisfied() is False


def test_mcp_signal_reads_artifact_only_at_construction(gated_repo):
    before = McpScanSignal(gated_repo)
    _write_artifact(gated_repo)
    after = McpScanSignal(gated_repo)
    (gated_repo / ".forerunner" / "scan.md").unlink()
    assert before.satisfied() is False
    assert after.satisfied() is True


def test_mcp_mark_scan_done_unblocks_non_exempt_task(gated_repo):
    signal = McpScanSignal(gated_repo)
    session = PromptSession(PROMPTS_ROOT, signal)
    assert session.can_run("readme").allowed is False
    signal.mark_scan_done()
    assert session.can_run("readme").allowed is True


# ── session lookup and bundle resolution ──────────────────────────────────────


def test_unknown_task_denied():
    session = PromptSession(PROMPTS_ROOT, FakeScanSignal(True))
    result = session.can_run("not-a-real-task")
    assert result.allowed is False
    assert result.reason is Denial.UNKNOWN_TASK


def test_bundle_for_resolves_prompt_text():
    session = PromptSession(PROMPTS_ROOT, FakeScanSignal(True))
    text = session.bundle_for("readme")
    assert "<!-- task: readme.md -->" in text


# ── resolve(): closed Outcome for adapters to encode ──────────────────────────


def test_resolve_allowed_carries_bundle_text():
    session = PromptSession(PROMPTS_ROOT, FakeScanSignal(True))
    outcome = session.resolve("readme")
    assert outcome.kind is OutcomeKind.ALLOWED
    assert "<!-- task: readme.md -->" in outcome.text


def test_resolve_unknown_task():
    session = PromptSession(PROMPTS_ROOT, FakeScanSignal(True))
    assert session.resolve("not-a-real-task").kind is OutcomeKind.UNKNOWN_TASK


def test_resolve_scan_required():
    session = PromptSession(PROMPTS_ROOT, FakeScanSignal(False))
    assert session.resolve("readme").kind is OutcomeKind.SCAN_REQUIRED


def test_resolve_missing_bundle(monkeypatch):
    import codeforerunner.prompt_session as ps

    monkeypatch.setattr(ps, "resolve_bundle", lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("gone")))
    session = PromptSession(PROMPTS_ROOT, FakeScanSignal(True))
    outcome = session.resolve("readme")
    assert outcome.kind is OutcomeKind.MISSING
    assert "gone" in outcome.message
