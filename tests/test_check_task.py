"""The check task and its skills consume the rule engine's report and stay in parity."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from codeforerunner import check
from codeforerunner.cli import build_parser

REPO = Path(__file__).resolve().parents[1]
PROMPTS = REPO / "src/codeforerunner/prompts/tasks"
SKILLS = REPO / "skills"
PLUGIN_SKILLS = REPO / "plugins/codeforerunner/skills"

CHECK_SURFACES = [PROMPTS / "check.md", SKILLS / "forerunner-check/SKILL.md"]
AUDIT_SURFACES = [PROMPTS / "version-audit.md", SKILLS / "forerunner-version-audit/SKILL.md"]
REFRESH_SURFACES = [PROMPTS / "refresh.md", SKILLS / "forerunner-refresh/SKILL.md"]


def _id(path: Path) -> str:
    return path.relative_to(REPO).as_posix()


@pytest.mark.parametrize("path", CHECK_SURFACES + REFRESH_SURFACES, ids=_id)
def test_surface_reads_the_rule_engine_report(path):
    text = path.read_text(encoding="utf-8")
    assert "forerunner check --json" in text
    assert "UNVERIFIABLE" in text


@pytest.mark.parametrize("path", CHECK_SURFACES, ids=_id)
def test_check_rows_name_their_source(path):
    text = path.read_text(encoding="utf-8")
    assert "rule engine (<rule_id>)" in text
    assert "`rule engine` for `unresolved` and `version_audit` rows" in text  # no rule_id there
    assert "agent judgment" in text


@pytest.mark.parametrize("path", REFRESH_SURFACES, ids=_id)
def test_refresh_never_rebuilds_an_unverifiable_readme(path):
    text = path.read_text(encoding="utf-8")
    assert "its Docs Index may be out of date" in text
    assert "Skip `readme` only when" not in text


@pytest.mark.parametrize("path", CHECK_SURFACES + AUDIT_SURFACES, ids=_id)
def test_no_hardcoded_staleness_window(path):
    assert not re.search(r"\b\d+[ -]days?\b", path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", AUDIT_SURFACES, ids=_id)
def test_version_audit_names_the_configured_window(path):
    assert "tasks.version_audit.stale_after_days" in path.read_text(encoding="utf-8")


def test_check_prompt_documents_every_report_field(tmp_path):
    text = (PROMPTS / "check.md").read_text(encoding="utf-8")
    for field in check.report(tmp_path, None, []):
        assert re.search(rf"^\| `{field}(\[\])?`", text, re.MULTILINE), field


@pytest.mark.parametrize("skill", sorted(p.name for p in SKILLS.glob("forerunner-*")))
def test_task_skill_copies_are_identical(skill):
    text = (SKILLS / skill / "SKILL.md").read_bytes()
    assert (PLUGIN_SKILLS / skill / "SKILL.md").read_bytes() == text
    agents_copy = REPO / ".agents/skills" / skill / "SKILL.md"
    if agents_copy.is_file():
        assert agents_copy.read_bytes() == text


@pytest.mark.parametrize("path", sorted(SKILLS.glob("*/SKILL.md")), ids=_id)
def test_skill_uses_only_commands_that_exist(path):
    for command in re.findall(r"`forerunner ([a-z][^`]*)`", path.read_text(encoding="utf-8")):
        args = build_parser().parse_args(command.replace("<task>", "scan").split())
        if args.cmd == "doc":
            assert (PROMPTS / f"{args.task}.md").is_file(), command


@pytest.mark.parametrize("skill", [
    "forerunner-changelog", "forerunner-check", "forerunner-refresh", "forerunner-review",
    "forerunner-scan", "forerunner-version-audit",
])
def test_skill_saves_the_scan_that_the_scan_first_gate_needs(skill):
    assert ".forerunner/scan.md" in (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("path", CHECK_SURFACES, ids=_id)
def test_unverifiable_audit_row_overrides_agent_judgment(path):
    text = " ".join(path.read_text(encoding="utf-8").split())
    assert re.search(r"`version_audit` (row|status) is UNVERIFIABLE", text)


@pytest.mark.parametrize("path", CHECK_SURFACES, ids=_id)
def test_disabled_version_audit_is_not_offered(path):
    text = path.read_text(encoding="utf-8")
    assert "`tasks.version_audit.enabled`" in text


@pytest.mark.parametrize("path", REFRESH_SURFACES, ids=_id)
def test_refresh_points_onboarding_docs_to_their_own_task(path):
    text = path.read_text(encoding="utf-8")
    assert "init-agent-onboarding" in text
    assert "(it is hand-written)" not in text
