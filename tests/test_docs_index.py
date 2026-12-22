"""The README Docs Index: readme writes it, check judges it, refresh builds it last."""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from codeforerunner import tasks

REPO = Path(__file__).resolve().parents[1]
PROMPTS = REPO / "src/codeforerunner/prompts/tasks"
SKILLS = REPO / "skills"

README_SURFACES = [PROMPTS / "readme.md", SKILLS / "forerunner-readme/SKILL.md"]
CHECK_SURFACES = [PROMPTS / "check.md", SKILLS / "forerunner-check/SKILL.md"]


def _id(path: Path) -> str:
    return path.relative_to(REPO).as_posix()


def _text(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


@pytest.mark.parametrize("path", README_SURFACES, ids=_id)
def test_readme_indexes_docs_instead_of_linking_only_diagrams(path):
    text = _text(path)
    section = re.search(r"Documentation:? \(?if any top-level `docs/\*\.md` exists", text)
    assert section
    # Scoped: the README title also has a "one-line description".
    assert "one-line description" in text[section.end():]
    assert "`ignore_patterns`" in text
    assert re.search(r"[Nn]ever link(ing)? `\.forerunner/` files", text)
    assert not re.search(r"Architecture\W+link to", text)


def test_readme_omits_the_index_when_there_are_no_docs():
    assert "Omit the section when `docs/` is absent" in _text(PROMPTS / "readme.md")


@pytest.mark.parametrize("path", CHECK_SURFACES, ids=_id)
def test_check_flags_unlinked_docs_and_dead_links(path):
    rule = _text(path).split("Docs Index accuracy", 1)[1][:400]
    assert "README" in rule and "STALE" in rule
    assert "unlinked" in rule
    assert re.search(r"no longer exists|missing file", rule)
    assert "`ignore_patterns`" in rule


@pytest.mark.parametrize("path", CHECK_SURFACES, ids=_id)
def test_check_collects_the_ignore_patterns_the_index_rule_uses(path):
    inputs = re.split(r"^## (?:Input|Collect this context)$", path.read_text(encoding="utf-8"), flags=re.M)[1]
    assert "`ignore_patterns` from `forerunner.config.yaml`" in inputs.split("\n## ", 1)[0]


def test_refresh_prompt_order_matches_the_registry_and_ends_with_readme():
    line = next(l for l in (PROMPTS / "refresh.md").read_text(encoding="utf-8").splitlines() if "→" in l)
    order = re.findall(r"`([a-z-]+)`", line)
    assert order[-1] == "readme"
    assert order == [t.name for t in tasks.refresh_tasks() if t.name not in ("scan", "check")]
