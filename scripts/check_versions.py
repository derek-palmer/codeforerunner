#!/usr/bin/env python3
"""Assert every version-bearing surface in the Release Surface Manifest agrees."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Some publish workflows run this script without installing the package first.
sys.path.insert(0, str(ROOT / "src"))
from codeforerunner import release_surfaces  # noqa: E402


def main() -> int:
    rows = [
        (f"{s.name} ({s.version_source['file']})", release_surfaces.read_surface_version(s, ROOT))
        for s in release_surfaces.version_bearing_surfaces()
    ]

    col = max(len(r[0]) for r in rows)
    print(f"{'Source':<{col}}  Version")
    print("-" * (col + 12))
    for source, version in rows:
        print(f"{source:<{col}}  {version}")

    versions = {v for _, v in rows}
    if len(versions) == 1:
        print("\nAll versions match.")
        return 0

    print(f"\nERROR: version mismatch — found {', '.join(sorted(versions))}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
