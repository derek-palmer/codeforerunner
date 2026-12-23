"""Tests for scripts/check_versions.py drift detection and bump-version.sh shim updates."""

from __future__ import annotations

import dataclasses
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from codeforerunner import release_surfaces as rs

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
BUMP_SCRIPT = SCRIPTS / "bump-version.sh"


@pytest.fixture(autouse=True)
def _check_versions_module(monkeypatch):
    """Import check_versions without polluting sys.path permanently."""
    # The script prepends src/ to sys.path; give it a copy that is dropped after the test.
    monkeypatch.setattr(sys, "path", sys.path.copy())
    if "check_versions" not in sys.modules:
        spec = importlib.util.spec_from_file_location("check_versions", SCRIPTS / "check_versions.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sys.modules["check_versions"] = mod
    yield


def _cv():
    return sys.modules["check_versions"]


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """Copy of every manifest-declared version file, with check_versions pointed at it."""
    cv = _cv()
    for surface in rs.version_bearing_surfaces():
        rel = surface.version_source["file"]
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(cv.ROOT / rel, tmp_path / rel)
    monkeypatch.setattr(cv, "ROOT", tmp_path)
    assert cv.main() == 0
    return tmp_path


def test_check_versions_passes_when_all_match():
    # -S hides site-packages: publish workflows run the script before any install.
    result = subprocess.run(
        [sys.executable, "-S", str(SCRIPTS / "check_versions.py")],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "All versions match." in result.stdout
    for surface in rs.version_bearing_surfaces():
        assert f"{surface.name} ({surface.version_source['file']})" in result.stdout


@pytest.mark.parametrize("shim", ["install.sh", "install.ps1"])
def test_check_versions_fails_on_stale_shim_pin(checkout, capsys, shim):
    path = checkout / shim
    path.write_text(re.sub(r'codeforerunner@[^"]+"', 'codeforerunner@0.0.1"', path.read_text()))
    assert _cv().main() == 1
    assert "0.0.1" in capsys.readouterr().err


@pytest.mark.parametrize("path", [("marketplace",), ("plugins", 0)])
def test_check_versions_fails_on_single_marketplace_field_mismatch(checkout, capsys, path):
    manifest = checkout / "plugins" / "codex" / "marketplace.json"
    data = json.loads(manifest.read_text())
    node = data
    for key in path:
        node = node[key]
    node["version"] = "0.0.1"
    manifest.write_text(json.dumps(data))
    assert _cv().main() == 1
    assert "0.0.1" in capsys.readouterr().err


def test_check_versions_covers_surfaces_added_to_the_manifest(checkout, monkeypatch):
    (checkout / "new.json").write_text('{"version": "0.0.1"}')
    added = dataclasses.replace(
        rs.get("npmjs"),
        name="new-surface",
        version_source={"file": "new.json", "kind": "json_path", "selector": ["version"]},
    )
    monkeypatch.setattr(rs, "_SURFACES", [*rs.all_surfaces(), added])
    assert _cv().main() == 1


def _seed_bump_fixture(tmp_path: Path, version: str) -> None:
    """Populate tmp_path with a minimal repo structure at *version* for bump testing."""
    root = _cv().ROOT
    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    shutil.copy(BUMP_SCRIPT, scripts_dir / "bump-version.sh")

    text = (root / "pyproject.toml").read_text()
    text = re.sub(r'^(version\s*=\s*")[^"]+(")', rf'\g<1>{version}\g<2>', text, flags=re.MULTILINE)
    (tmp_path / "pyproject.toml").write_text(text)

    pkg = json.loads((root / "package.json").read_text())
    pkg["version"] = version
    (tmp_path / "package.json").write_text(json.dumps(pkg, indent=2, ensure_ascii=False) + "\n")

    shutil.copytree(root / "plugins", tmp_path / "plugins")
    mp_path = tmp_path / "plugins" / "codex" / "marketplace.json"
    mp = json.loads(mp_path.read_text())
    mp["marketplace"]["version"] = version
    mp["plugins"][0]["version"] = version
    mp_path.write_text(json.dumps(mp, indent=2, ensure_ascii=False) + "\n")

    gemini = json.loads((root / "gemini-extension.json").read_text())
    gemini["version"] = version
    (tmp_path / "gemini-extension.json").write_text(json.dumps(gemini, indent=2, ensure_ascii=False) + "\n")

    sh = (root / "install.sh").read_text()
    sh = re.sub(r'(NPM_PKG="codeforerunner@)[^"]+(")', rf'\g<1>{version}\g<2>', sh)
    sh = re.sub(r'(REPO_TAG="v)[^"]+(")', rf'\g<1>{version}\g<2>', sh)
    (tmp_path / "install.sh").write_text(sh)

    ps1 = (root / "install.ps1").read_text()
    ps1 = re.sub(r'(\$NpmPkg\s*=\s*"codeforerunner@)[^"]+(")', rf'\g<1>{version}\g<2>', ps1)
    ps1 = re.sub(r'(\$RepoTag\s*=\s*"v)[^"]+(")', rf'\g<1>{version}\g<2>', ps1)
    (tmp_path / "install.ps1").write_text(ps1)

    shutil.copy(root / "README.md", tmp_path / "README.md")


def test_bump_version_updates_shim_pins(tmp_path):
    """bump-version.sh must update install.sh and install.ps1 pin versions."""
    _seed_bump_fixture(tmp_path, "1.0.0")

    result = subprocess.run(
        ["bash", str(tmp_path / "scripts" / "bump-version.sh"), "1.1.0"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    sh_text = (tmp_path / "install.sh").read_text()
    ps1_text = (tmp_path / "install.ps1").read_text()
    assert "codeforerunner@1.1.0" in sh_text
    assert "v1.1.0" in sh_text
    assert "codeforerunner@1.1.0" in ps1_text
    assert "v1.1.0" in ps1_text


def test_bump_version_updates_every_manifest_surface(checkout):
    """A surface the bump script misses would fail check_versions at release time."""
    (checkout / "scripts").mkdir()
    shutil.copy(BUMP_SCRIPT, checkout / "scripts" / "bump-version.sh")

    result = subprocess.run(
        ["bash", str(checkout / "scripts" / "bump-version.sh"), "99.0.0"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    versions = {s.name: rs.read_surface_version(s, checkout) for s in rs.version_bearing_surfaces()}
    assert set(versions.values()) == {"99.0.0"}, versions
