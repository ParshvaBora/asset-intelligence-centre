"""Launcher: environment checks, single instance, free-port selection, OS sandbox, browser open, clean shutdown.

    python launch/run.py                 # production (your real exports)
    python launch/run.py --demo          # separate, clearly-labelled SYNTHETIC demo database
    python launch/run.py --master PATH   # (first run) load the master brief's reference tables
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

FROZEN = bool(getattr(sys, "frozen", False))   # packaged Windows/Mac app (PyInstaller)
ROOT = Path(getattr(sys, "_MEIPASS", "")) if FROZEN else Path(__file__).resolve().parent.parent
if not FROZEN:
    sys.path.insert(0, str(ROOT))


def port_free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def ours(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=1.5) as r:
            return "privacy" in json.loads(r.read())
    except Exception:
        return False


def windows_rule_present(py: str) -> bool:
    try:
        out = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", "name=AIC private analytics - block outbound", "verbose"],
                             capture_output=True, text=True, timeout=10).stdout
        return py.lower() in out.lower() and "Block" in out
    except Exception:
        return False


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--master")
    ap.add_argument("--port", type=int)
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--no-sandbox", action="store_true", help="debug only: skip OS-level isolation (UI will say so)")
    a = ap.parse_args(argv)

    if sys.version_info < (3, 10):
        sys.exit("Python 3.10+ is required.")
    try:
        import openpyxl  # noqa: F401
    except ImportError:
        sys.exit("Missing dependency 'openpyxl'. Run the setup script first (launch/setup.py).")

    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    from aic import paths
    if a.demo:
        env["AIC_MODE"] = "demo"
        env["AIC_PRIVATE_DB"] = str(paths.DATA_HOME / "private_db" / "demo")
        env["AIC_PRIVATE_DATA"] = str(paths.DATA_HOME / "private_data" / "demo")
    for k in ("AIC_PRIVATE_DB", "AIC_PRIVATE_DATA"):
        if k in env:
            os.environ[k] = env[k]
    import importlib
    paths = importlib.reload(paths)  # pick up the private locations set above
    paths.ensure_private_dirs()
    warn = paths.synced_folder_warning(paths.PRIVATE_DB_DIR) or paths.synced_folder_warning(paths.PRIVATE_DATA)
    if warn:
        print("WARNING:", warn)

    if a.master:
        from aic.domain import seed_loader
        dest = seed_loader.install_master(Path(a.master))
        print("Reference seed loaded:", seed_loader.load_from_master(dest))
    if a.demo:
        _prepare_demo()

    port = a.port or int(paths.settings()["port"])
    lock = paths.PRIVATE_DB_DIR / "server.lock"
    if lock.exists():
        try:
            info = json.loads(lock.read_text())
            if ours(info["port"]):
                print(f"Already running at http://127.0.0.1:{info['port']}/ — opening it.")
                if not a.no_browser:
                    webbrowser.open(f"http://127.0.0.1:{info['port']}/")
                return
        except Exception:
            pass
        lock.unlink(missing_ok=True)
    while not port_free(port):
        if ours(port):
            print(f"Another Asset Intelligence instance is on port {port}; opening it.")
            if not a.no_browser:
                webbrowser.open(f"http://127.0.0.1:{port}/")
            return
        print(f"Port {port} is occupied by another program; trying {port + 1}.")
        port += 1

    from aic.security import sandbox
    # packaged app: the same executable re-launched in server mode (see launch/app_main.py)
    cmd = [sys.executable, "--serve", "--port", str(port)] if FROZEN else [sys.executable, "-B", "-m", "aic.server.app", "--port", str(port)]
    label = "none"
    if not a.no_sandbox:
        cmd, label = sandbox.wrap_command(cmd, sandbox.private_profile())
        if platform.system() == "Windows" and windows_rule_present(sys.executable):
            label = "windows-firewall-rule"
    env["AIC_OS_ISOLATION"] = label
    print(f"OS-level isolation: {label}" + ("" if label != "none" else "  (NOT verified — in-process guard only; see docs/SECURITY.md)"))
    kw = {}
    if FROZEN:
        # the server is an independent copy of the app: it must unpack its own files, not reuse the
        # launcher's temporary folder (deleted when the launcher exits) - PyInstaller onefile rule
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"  # packaged app: the server outlives the launcher, so opening the app again just re-opens the browser
        kw = {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    proc = subprocess.Popen(cmd, cwd=str(paths.DATA_HOME if FROZEN else ROOT), env=env, **kw)
    lock.write_text(json.dumps({"pid": proc.pid, "port": port, "started": time.time()}))
    url = f"http://127.0.0.1:{port}/"
    deadline = time.time() + (120 if FROZEN else 20)   # first start of the packaged app: unpacking + antivirus scan
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        if ours(port):
            break
        time.sleep(0.3)
    if proc.poll() is not None or not ours(port):
        lock.unlink(missing_ok=True)
        raise SystemExit("Server failed to start; see the server log in the logs folder.")
    if not a.no_browser:
        webbrowser.open(url)
    if FROZEN:
        print(f"Running at {url} - use 'Shut down' in the app to stop.")
        return
    print(f"Open {url} — press Ctrl+C here (or 'Shut down' in the app) to stop.")
    try:
        proc.wait()
    except KeyboardInterrupt:
        proc.send_signal(signal.SIGINT if os.name != "nt" else signal.CTRL_BREAK_EVENT)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
    finally:
        lock.unlink(missing_ok=True)


def _prepare_demo():
    from aic import db, paths
    from aic.ingestion import importer
    from aic.reconciliation import build
    con = db.connect()
    master = ROOT / "private_data" / "master_prompt.md"
    if master.exists() and con.execute("SELECT COUNT(*) FROM internal_type_term").fetchone()[0] == 0:
        from aic.domain import seed_loader
        seed_loader.load_from_master(master, con)
    if con.execute("SELECT COUNT(*) FROM import_batch").fetchone()[0]:
        return
    sample = ROOT / "sample_data"
    if not any(sample.glob("SYNTHETIC_*.xlsx")):
        from tests import make_synthetic
        make_synthetic.main(str(sample))
    for f, role, sheets in [("SYNTHETIC_Asset_Allocation_as_on_31-10-2026.xlsx", "asset", ["Asset Register"]),
                            ("SYNTHETIC_Asset_Allocation_as_on_30-11-2026.xlsx", "asset", ["Asset Register"]),
                            ("SYNTHETIC_Asset_Allocation_as_on_30-11-2026.xlsx", "site_master", ["Sites"]),
                            ("SYNTHETIC_PO_Released.xlsx", "po", None), ("SYNTHETIC_DO_Issued.xlsx", "do", None)]:
        importer.commit_import(con, sample / f, role, sheets, as_of="2026-11-30" if role in ("po", "do") else None)
    print("Demo data imported:", build.rebuild(con))


if __name__ == "__main__":
    main()
