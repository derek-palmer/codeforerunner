"""`forerunner.config.yaml` schema + loader."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path, PurePath, PurePosixPath, PureWindowsPath
from typing import Any

import yaml

CONFIG_FILENAME = "forerunner.config.yaml"

SEVERITIES: tuple[str, ...] = ("HIGH", "MEDIUM", "LOW")
_KNOWN_SEVERITIES = set(SEVERITIES)

# YAML escapes can produce these, but no path or git argument can carry them.
_UNUSABLE_IN_PATH_RE = re.compile(r"[\0\ud800-\udfff]")


class ConfigError(Exception):
    """Schema violation in forerunner.config.yaml."""


@dataclass(frozen=True)
class StalenessConfig:
    """Opt-in for the doc-age and out-of-sync rules.

    The day window applies to age only. `watch` applies to out-of-sync only: it maps a
    repo-relative doc path to the git globs of the code that doc covers.
    """

    stale_after_days: int
    watch: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class CheckConfig:
    """Drift-check task configuration: severity gates and path filters."""

    block_on: tuple[str, ...] = ("HIGH", "MEDIUM")
    warn_on: tuple[str, ...] = ("LOW",)
    enabled_rules: tuple[str, ...] | None = None  # None = all rules enabled
    ignore_paths: tuple[str, ...] = ()
    staleness: StalenessConfig | None = None  # None = staleness rules do not run


@dataclass(frozen=True)
class VersionAuditConfig:
    """Version-audit task configuration: staleness window and live EOL data toggle."""

    enabled: bool = True
    stale_after_days: int = 30
    fetch_live_eol_data: bool = False


@dataclass(frozen=True)
class ForerunnerConfig:
    """Top-level forerunner.config.yaml configuration."""

    approaching_eol_threshold_months: int = 6
    ignore_patterns: tuple[str, ...] = ()
    check: CheckConfig = field(default_factory=CheckConfig)
    version_audit: VersionAuditConfig = field(default_factory=VersionAuditConfig)


def _require_type(value: Any, expected: type, field_name: str) -> Any:
    """Raise ConfigError if value is not an instance of expected."""
    if not isinstance(value, expected):
        raise ConfigError(
            f"{field_name}: expected {expected.__name__}, got {type(value).__name__}"
        )
    return value


def _coerce_str_tuple(value: Any, field_name: str) -> tuple[str, ...]:
    """Coerce a list of strings to a tuple, raising ConfigError on bad input."""
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ConfigError(f"{field_name}: expected list, got {type(value).__name__}")
    out: list[str] = []
    for i, item in enumerate(value):
        if not isinstance(item, str):
            raise ConfigError(f"{field_name}[{i}]: expected string, got {type(item).__name__}")
        out.append(item)
    return tuple(out)


def _require_repo_relative(value: str, field_name: str, flavour: type[PurePath]) -> None:
    """Raise ConfigError unless value is a non-empty path or glob that stays inside the repo.

    `flavour` decides which separators and roots count.
    """
    path = flavour(value)
    if (
        not value.strip()
        or path.anchor
        or ".." in path.parts
        or _UNUSABLE_IN_PATH_RE.search(value)
    ):
        raise ConfigError(f"{field_name}: expected a path relative to the repo root, got {value!r}")


def _parse_watch(raw: Any) -> dict[str, tuple[str, ...]]:
    """Parse tasks.check.staleness.watch: doc paths, normalized, to their code globs."""
    name = "tasks.check.staleness.watch"
    if raw is None:
        return {}
    _require_type(raw, dict, name)
    watch: dict[str, tuple[str, ...]] = {}
    for key, value in raw.items():
        _require_type(key, str, f"{name} key {key!r}")
        # On Windows a backslash would give one doc two spellings that never compare equal.
        if "\\" in key:
            raise ConfigError(f"{name} key: use forward slashes, got {key!r}")
        doc = PurePosixPath(key).as_posix()
        # Windows rules cover POSIX ones too, so a key is safe to join to the repo anywhere.
        # Check the normalized form as well: dropping `./` from `./D:/a.md` exposes a drive.
        for form in (key, doc):
            _require_repo_relative(form, f"{name} key", PureWindowsPath)
        if doc == ".":
            raise ConfigError(f"{name} key: expected a file path, got {key!r}")
        if doc in watch:
            raise ConfigError(f"{name}: {doc!r} is listed more than once")
        globs = _coerce_str_tuple(value, f"{name}[{doc!r}]")
        if not globs:
            raise ConfigError(f"{name}[{doc!r}]: must list at least one glob")
        for i, glob in enumerate(globs):
            # Only git reads globs, and there a backslash escapes: `src/\[id\]/**`.
            _require_repo_relative(glob, f"{name}[{doc!r}][{i}]", PurePosixPath)
        watch[doc] = globs
    return watch


def _require_watched_docs_exist(config: ForerunnerConfig, repo: Path) -> None:
    """Raise ConfigError if a `watch` key names a doc that is not a file in repo."""
    staleness = config.check.staleness
    missing = [doc for doc in staleness.watch if not (repo / doc).is_file()] if staleness else []
    if missing:
        raise ConfigError(
            "tasks.check.staleness.watch: no such doc: "
            + ", ".join(repr(doc) for doc in missing)
            + " (keys are file paths relative to the repo root)"
        )


def _parse_staleness(raw: Any) -> StalenessConfig | None:
    """Parse the opt-in tasks.check.staleness mapping; None when absent."""
    if raw is None:
        return None
    _require_type(raw, dict, "tasks.check.staleness")
    name = "tasks.check.staleness.stale_after_days"
    # Required, so a misspelled key cannot silently leave the rule off.
    if "stale_after_days" not in raw:
        raise ConfigError(f"{name}: required when tasks.check.staleness is set")
    days = raw["stale_after_days"]
    # Not _to_int: it would read `true` as 1 day and truncate 3.8 to 3. bool is an int subclass.
    if type(days) is not int or days <= 0:
        raise ConfigError(f"{name}: must be a positive integer, got {days!r}")
    return StalenessConfig(stale_after_days=days, watch=_parse_watch(raw.get("watch")))


def _parse_check(raw: Any) -> CheckConfig:
    """Parse the tasks.check mapping into a CheckConfig."""
    if raw is None:
        return CheckConfig()
    _require_type(raw, dict, "tasks.check")
    block_on = _coerce_str_tuple(raw.get("block_on", ["HIGH", "MEDIUM"]), "tasks.check.block_on")
    warn_on = _coerce_str_tuple(raw.get("warn_on", ["LOW"]), "tasks.check.warn_on")
    for sev in (*block_on, *warn_on):
        if sev not in _KNOWN_SEVERITIES:
            raise ConfigError(
                f"tasks.check: unknown severity '{sev}' (expected one of {sorted(_KNOWN_SEVERITIES)})"
            )
    ungated = [sev for sev in SEVERITIES if sev not in block_on and sev not in warn_on]
    if ungated:
        raise ConfigError(
            "tasks.check: severity "
            + ", ".join(repr(s) for s in ungated)
            + " is in neither block_on nor warn_on; add each to one of the lists "
            "(e.g. block_on: [HIGH, MEDIUM], warn_on: [LOW]) so violations at that "
            "severity either fail the check or print as warnings"
        )
    enabled_rules_raw = raw.get("enabled_rules")
    enabled_rules = (
        _coerce_str_tuple(enabled_rules_raw, "tasks.check.enabled_rules")
        if enabled_rules_raw is not None
        else None
    )
    ignore_paths = _coerce_str_tuple(raw.get("ignore_paths", []), "tasks.check.ignore_paths")
    return CheckConfig(
        block_on=block_on,
        warn_on=warn_on,
        enabled_rules=enabled_rules,
        ignore_paths=ignore_paths,
        staleness=_parse_staleness(raw.get("staleness")),
    )


def _to_int(value: Any, field_name: str) -> int:
    """Convert value to int, raising ConfigError on failure."""
    try:
        return int(value)
    except (TypeError, ValueError) as e:
        raise ConfigError(f"{field_name}: expected integer, got {value!r}") from e


def _parse_version_audit(raw: Any) -> VersionAuditConfig:
    """Parse the tasks.version_audit mapping into a VersionAuditConfig."""
    if raw is None:
        return VersionAuditConfig()
    _require_type(raw, dict, "tasks.version_audit")
    return VersionAuditConfig(
        enabled=bool(raw.get("enabled", True)),
        stale_after_days=_to_int(raw.get("stale_after_days", 30), "tasks.version_audit.stale_after_days"),
        fetch_live_eol_data=bool(raw.get("fetch_live_eol_data", False)),
    )


def parse(raw: dict[str, Any] | None) -> ForerunnerConfig:
    """Validate a parsed YAML mapping into a ForerunnerConfig."""
    if raw is None:
        return ForerunnerConfig()
    _require_type(raw, dict, "<root>")

    tasks_raw = raw.get("tasks")
    tasks = tasks_raw if tasks_raw is not None else {}
    _require_type(tasks, dict, "tasks")

    eol_months = _to_int(
        raw.get("approaching_eol_threshold_months", 6), "approaching_eol_threshold_months"
    )
    if eol_months <= 0:
        raise ConfigError(
            f"approaching_eol_threshold_months: must be a positive integer, got {eol_months}"
        )

    return ForerunnerConfig(
        approaching_eol_threshold_months=eol_months,
        ignore_patterns=_coerce_str_tuple(raw.get("ignore_patterns", []), "ignore_patterns"),
        check=_parse_check(tasks.get("check")),
        version_audit=_parse_version_audit(tasks.get("version_audit")),
    )


def load(path: Path) -> ForerunnerConfig:
    """Load and validate a config file at the repo root. Empty file = all defaults."""
    text = path.read_text(encoding="utf-8")
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as e:
        raise ConfigError(f"{path}: invalid YAML: {e}") from e
    config = parse(raw)
    _require_watched_docs_exist(config, path.parent)
    return config


def load_from_repo(repo: Path) -> ForerunnerConfig | None:
    """Return parsed config when `forerunner.config.yaml` is present, else None."""
    p = repo / CONFIG_FILENAME
    if not p.is_file():
        return None
    return load(p)
