"""OS-level isolation profiles (layer 2).

macOS: Seatbelt profiles applied with /usr/bin/sandbox-exec.
  * private analytics: deny all outbound network except loopback.
  * public research:   deny reading/writing private_data, private_db and the
                       private DB file; outbound network allowed (domain
                       allowlisting is then enforced in-process).
Windows: there is no unprivileged per-process egress sandbox. The launcher
  can add a Windows Defender Firewall outbound-block rule for the venv's
  python.exe (needs one-time admin consent) — see docs/SECURITY.md. When that
  rule cannot be verified the UI shows 'OS-level isolation NOT verified'.
Linux: not a supported target; only the in-process guard applies.
"""
from __future__ import annotations

import os
import platform
import shutil
from pathlib import Path

SANDBOX_EXEC = "/usr/bin/sandbox-exec"


def _q(p: Path) -> str:
    return str(p).replace("\\", "\\\\").replace('"', '\\"')


def private_profile() -> str:
    return (
        "(version 1)\n(allow default)\n"
        "(deny network-outbound)\n"
        '(allow network-outbound (remote ip "localhost:*"))\n'
        # no unix-socket allowance: macOS resolves DNS through the mDNSResponder socket,
        # so denying it blocks DNS lookups (which could leak private hostnames/terms).
    )


def research_profile(private_paths: list[Path]) -> str:
    lines = ["(version 1)", "(allow default)"]
    for p in private_paths:
        lines.append(f'(deny file-read* file-write* (subpath "{_q(p)}"))')
    return "\n".join(lines) + "\n"


def wrap_command(cmd: list[str], profile: str) -> tuple[list[str], str]:
    """Return (command, isolation_label)."""
    system = platform.system()
    if system == "Darwin" and Path(SANDBOX_EXEC).exists():
        return [SANDBOX_EXEC, "-p", profile] + cmd, "macos-seatbelt"
    # Linux: a private network namespace would also hide the loopback listener
    # from the user's browser, so no automatic OS layer is applied (documented).
    return cmd, "none"


def current_isolation() -> str:
    return os.environ.get("AIC_OS_ISOLATION", "none")
