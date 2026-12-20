"""Severity gating: block_on / warn_on decide forerunner check's exit code."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from codeforerunner import check, config
from codeforerunner.check import Violation, format_violations, is_blocking
from codeforerunner.cli import main


def _v(severity: str, rule_id: str = "RX") -> Violation:
    return Violation(path=Path("README.md"), line=1, rule_id=rule_id, message="m", severity=severity)


def _write_config(repo: Path, body: str = "") -> None:
    (repo / "forerunner.config.yaml").write_text(body or "ignore_patterns: []\n", encoding="utf-8")


def test_every_rule_declares_high_severity():
    assert check._RULES
    for rule in check._RULES:
        assert rule.severity == "HIGH", rule.id
    assert check._VERSION_DRIFT_SEVERITY == "HIGH"


def test_rule_violations_carry_rule_severity(tmp_path):
    (tmp_path / "README.md").write_text("no installer\n", encoding="utf-8")
    (tmp_path / "src" / "codeforerunner").mkdir(parents=True)
    (tmp_path / "src" / "codeforerunner" / "installer.py").write_text("", encoding="utf-8")
    vs = check.run(tmp_path)
    assert vs and all(v.severity == "HIGH" for v in vs)


def test_version_drift_violation_is_high(tmp_path):
    (tmp_path / "pyproject.toml").write_text('version = "1.2.3"\n', encoding="utf-8")
    (tmp_path / "README.md").write_text("pip install codeforerunner==1.0.0\n", encoding="utf-8")
    vs = [v for v in check.run(tmp_path) if v.rule_id == "RV1-version-drift"]
    assert vs and vs[0].severity == "HIGH"


def test_default_config_blocks_high_and_medium_warns_low():
    cfg = config.CheckConfig()
    assert is_blocking(_v("HIGH"), cfg)
    assert is_blocking(_v("MEDIUM"), cfg)
    assert not is_blocking(_v("LOW"), cfg)


def test_format_distinguishes_block_and_warn():
    out = format_violations([_v("HIGH", "RA"), _v("LOW", "RB")], config.CheckConfig())
    lines = out.splitlines()
    assert "[BLOCK HIGH]" in lines[0] and "RA" in lines[0]
    assert "[WARN LOW]" in lines[1] and "RB" in lines[1]


@pytest.mark.parametrize(
    "severities,expected_rc",
    [
        ([], 0),  # none
        (["HIGH", "MEDIUM"], 1),  # block-only
        (["LOW", "LOW"], 0),  # warn-only
        (["LOW", "HIGH"], 1),  # mixed
    ],
    ids=["none", "block-only", "warn-only", "mixed"],
)
def test_check_exit_code_per_combination(tmp_path, capsys, severities, expected_rc):
    _write_config(tmp_path)
    with patch.object(check, "run", return_value=[_v(s) for s in severities]):
        rc = main(["--repo", str(tmp_path), "check"])
    cap = capsys.readouterr()
    assert rc == expected_rc
    if "LOW" in severities:
        assert "[WARN LOW]" in cap.err
    if "HIGH" in severities:
        assert "[BLOCK HIGH]" in cap.err
    if not severities:
        assert cap.err == ""


def _seed_r1(repo: Path) -> None:
    (repo / "README.md").write_text("no CLI exists\n", encoding="utf-8")
    (repo / "src" / "codeforerunner").mkdir(parents=True)
    (repo / "src" / "codeforerunner" / "cli.py").write_text("# cli\n", encoding="utf-8")


def test_real_rule_blocks_under_default_config(tmp_path, capsys):
    _seed_r1(tmp_path)
    _write_config(tmp_path, "tasks:\n  check:\n    enabled_rules: [R1-no-cli]\n")
    rc = main(["--repo", str(tmp_path), "check"])
    assert rc == 1
    assert "[BLOCK HIGH] R1-no-cli" in capsys.readouterr().err


def test_real_rule_warns_when_high_moved_to_warn_on(tmp_path, capsys):
    _seed_r1(tmp_path)
    _write_config(
        tmp_path,
        "tasks:\n  check:\n    enabled_rules: [R1-no-cli]\n"
        "    block_on: [MEDIUM]\n    warn_on: [HIGH, LOW]\n",
    )
    rc = main(["--repo", str(tmp_path), "check"])
    assert rc == 0
    assert "[WARN HIGH] R1-no-cli" in capsys.readouterr().err


def test_ungated_severity_rejected_at_config_load(tmp_path):
    _write_config(tmp_path, "tasks:\n  check:\n    block_on: [HIGH]\n    warn_on: [LOW]\n")
    with pytest.raises(config.ConfigError, match="'MEDIUM' is in neither block_on nor warn_on"):
        config.load_from_repo(tmp_path)


def test_ungated_severity_makes_check_fail_to_run(tmp_path, capsys):
    _write_config(tmp_path, "tasks:\n  check:\n    block_on: [HIGH]\n    warn_on: []\n")
    rc = main(["--repo", str(tmp_path), "check"])
    cap = capsys.readouterr()
    assert rc == 2
    assert "neither block_on nor warn_on" in cap.err
