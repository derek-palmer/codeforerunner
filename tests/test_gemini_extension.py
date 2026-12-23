"""The Gemini CLI extension: `gemini extensions install <repo-url>` must find a usable extension."""

import json
import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]


def test_manifest_loads_the_context_file_and_skills():
    manifest = json.loads((REPO / "gemini-extension.json").read_text(encoding="utf-8"))
    # bin/install.js finds an existing install by this name.
    assert manifest["name"] == "codeforerunner"
    assert re.fullmatch(r"\d+\.\d+\.\d+", manifest["version"])
    assert (REPO / manifest["contextFileName"]).is_file()
    assert list((REPO / "skills").glob("*/SKILL.md"))


def test_release_never_has_a_lone_asset():
    # Gemini CLI installs a release's only asset as if it were the extension itself.
    workflow = REPO / ".github/workflows/codex-marketplace-publish.yml"
    steps = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]["validate-and-publish"]["steps"]
    files = next(s["with"]["files"] for s in steps if "action-gh-release" in s.get("uses", ""))
    assets = files.split()
    assert len(assets) >= 2
    assert all((REPO / a).is_file() for a in assets)
