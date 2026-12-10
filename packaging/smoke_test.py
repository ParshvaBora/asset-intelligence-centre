"""Smoke test of a built desktop app: launch -> upload the three SYNTHETIC files -> analyse -> shut down.

    python packaging/smoke_test.py <path to AssetIntelligence executable>
Uses a throw-away data folder (AIC_DATA_HOME); never touches real data.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8655
U = f"http://127.0.0.1:{PORT}"


def call(path, data=None, headers=None, raw=None):
    h = {"X-AIC": "1", **(headers or {})}
    body = raw if raw is not None else (json.dumps(data).encode() if data is not None else None)
    if body is not None and raw is None:
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(U + path, data=body, headers=h, method="POST" if body is not None else "GET")
    with urllib.request.urlopen(req, timeout=300) as r:
        return json.loads(r.read())


def main(exe):
    home = tempfile.mkdtemp(prefix="aic_smoke_")
    env = {**os.environ, "AIC_DATA_HOME": home}
    subprocess.run([exe, "--no-browser", "--port", str(PORT)], env=env, timeout=180)
    for _ in range(120):
        try:
            st = call("/api/status")
            break
        except Exception:
            time.sleep(1)
    else:
        print(open(Path(home) / "logs" / "launcher.log").read() if (Path(home) / "logs" / "launcher.log").exists() else "no log")
        sys.exit("FAIL: app did not start")
    print("started; isolation:", st["privacy"]["os_isolation"], "selftest:", st["privacy"]["selftest"])
    assert st["privacy"]["bind"] == "127.0.0.1"
    items = []
    for role, f in (("po", "SYNTHETIC_PO_Released.xlsx"), ("do", "SYNTHETIC_DO_Issued.xlsx"),
                    ("asset", "SYNTHETIC_Asset_Allocation_as_on_30-11-2026.xlsx")):
        r = call("/api/sources/stage", raw=(ROOT / "sample_data" / f).read_bytes(),
                 headers={"X-Role": role, "X-Filename": f, "Content-Type": "application/octet-stream"})
        print(role, r["summary"]["validation"], r["summary"]["records"])
        items.append({"token": r["token"], "role": role, "sheets": [s["sheet"] for s in r["summary"]["sheets"] if s.get("selected")]})
    out = call("/api/sources/analyse", {"items": items})
    n = out["status"]["measures"]["register_assets"]
    print("analysed:", [r["status"] for r in out["results"]], "register assets:", n)
    assert all(r["status"] == "committed" for r in out["results"]) and n > 0
    try:
        call("/api/shutdown", {})
    except Exception:
        pass
    time.sleep(3)
    try:
        call("/api/status")
        sys.exit("FAIL: still running after shutdown")
    except SystemExit:
        raise
    except Exception:
        pass
    assert (Path(home) / "private_db" / "asset_intel.sqlite").exists()
    print("PASS")


if __name__ == "__main__":
    main(sys.argv[1])
