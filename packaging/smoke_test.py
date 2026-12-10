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


def dump_logs(home):
    for f in sorted(Path(home).rglob("*.log")) + sorted(Path(home).rglob("*.html")):
        print(f"----- {f.relative_to(home)} -----")
        print(f.read_text(encoding="utf-8", errors="replace")[-4000:])


def main(exe):
    home = tempfile.mkdtemp(prefix="aic_smoke_")
    try:
        run(exe, home)
    except BaseException:
        dump_logs(home)
        raise


def run(exe, home):
    env = {**os.environ, "AIC_DATA_HOME": home}
    t0 = time.time()
    launcher = subprocess.Popen([exe, "--no-browser", "--port", str(PORT)], env=env)
    st = None
    while time.time() - t0 < 300:
        try:
            st = call("/api/status")
            break
        except Exception:
            time.sleep(1)
    if st is None:
        sys.exit(f"FAIL: app did not start (launcher exit code {launcher.poll()})")
    print(f"started in {time.time() - t0:.0f}s; isolation:", st["privacy"]["os_isolation"], "selftest:", st["privacy"]["selftest"])
    launcher.wait(timeout=60)   # the launcher returns once the server is up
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
    dump_logs(home)


if __name__ == "__main__":
    main(sys.argv[1])
