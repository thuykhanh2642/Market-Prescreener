"""Build on the target OS; never replace an existing release directory."""

from __future__ import annotations

import platform
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    release = root / "dist" / f"{sys.platform}-{platform.machine()}-{stamp}"
    if release.exists():
        raise SystemExit("Release directory already exists; choose a new build time.")
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            str(root / "packaging/market_screener.spec"),
            "--distpath",
            str(release),
            "--workpath",
            str(root / "build" / release.name),
        ],
        cwd=root,
        check=True,
    )
    print(f"Bundle: {release}")


if __name__ == "__main__":
    main()
