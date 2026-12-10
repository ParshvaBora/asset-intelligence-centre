"""Start the public research process inside an OS sandbox that cannot read private data.

    python launch/research_launch.py [--only NAME]
"""
from __future__ import annotations

import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def denied_paths() -> list[Path]:
    from aic import paths
    deny = [paths.PRIVATE_DATA, paths.PRIVATE_DB_DIR, ROOT / "private_data", ROOT / "private_db"]
    home = Path.home()
    for d in ("Downloads", "Desktop", "Documents", "Library/Mobile Documents", "Library/CloudStorage"):
        p = (home / d).resolve()
        if p.exists() and p not in ROOT.resolve().parents:  # never deny the folder the code itself lives in
            deny.append(p)
    return sorted({p.resolve() for p in deny})


def main():
    from aic.security import sandbox
    cmd = [sys.executable, "-B", str(ROOT / "public_research" / "research.py"), *sys.argv[1:]]
    wrapped, label = sandbox.wrap_command(cmd, sandbox.research_profile(denied_paths()))
    if label == "none":
        print("WARNING: no OS sandbox on this platform; private folders may be readable by the research process.")
        if platform.system() == "Windows":
            print("On Windows, run this from a separate Windows user account without access to the private folders (see docs/SECURITY.md),")
            print("then pass --allow-unenforced.")
    print(f"Public research isolation: {label}")
    sys.exit(subprocess.call(wrapped, cwd=str(ROOT), env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}))


if __name__ == "__main__":
    main()
