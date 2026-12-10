"""Privacy / isolation verification. Prints a report; writes it to private_db/logs/.

Checks
 1. OS layer alone (no in-process guard) blocks outbound TCP and DNS from a sandboxed Python.
 2. Private server starts under the same sandbox; its self-test reports egress blocked.
 3. Listener is bound to 127.0.0.1 only (lsof / netstat) and unreachable via the machine's LAN IP.
 4. HTTP responses carry CSP default-src 'self'; static UI files reference no external URLs.
 5. Host-header (DNS rebinding) and CSRF guards reject foreign requests.
 6. The public research sandbox cannot read private_data / private_db.
"""
from __future__ import annotations

import json
import os
import platform
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from aic import paths  # noqa: E402
from aic.security import sandbox  # noqa: E402

R: list[tuple[str, bool | None, str]] = []


def check(name, ok, detail=""):
    R.append((name, ok, detail))
    print(f"[{'PASS' if ok else ('N/A ' if ok is None else 'FAIL')}] {name} {detail}", flush=True)


def lan_ip():
    try:
        out = subprocess.run(["ipconfig", "getifaddr", "en0"], capture_output=True, text=True, timeout=5).stdout.strip() if platform.system() == "Darwin" else ""
        return out or None
    except Exception:
        return None


def main():
    # 1. OS layer only
    probe = "import socket\ntry:\n socket.create_connection(('1.1.1.1',443),timeout=4); print('OPEN')\nexcept Exception as e: print('BLOCKED',e)\ntry:\n socket.getaddrinfo('example.com',443); print('DNSOK')\nexcept Exception as e: print('DNSBLOCKED',e)\n"
    cmd, label = sandbox.wrap_command([sys.executable, "-c", probe], sandbox.private_profile())
    if label == "none":
        check("OS-level egress block (private process)", None, "no OS sandbox on this platform — in-process guard only")
    else:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout
        check("OS-level egress block: TCP", "BLOCKED" in out and "OPEN" not in out, out.splitlines()[0] if out else "")
        check("OS-level egress block: DNS", "DNSBLOCKED" in out, (out.splitlines() or [""])[-1])
    # 2-5. start server in a temporary private DB
    tmp = tempfile.mkdtemp()
    env = {**os.environ, "AIC_PRIVATE_DB": tmp, "AIC_PRIVATE_DATA": tmp, "AIC_MODE": "verification", "AIC_OS_ISOLATION": label}
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    scmd, _ = sandbox.wrap_command([sys.executable, "-B", "-m", "aic.server.app", "--port", str(port)], sandbox.private_profile())
    proc = subprocess.Popen(scmd, cwd=str(ROOT), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        st = None
        for _ in range(80):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=1) as r:
                    st = json.loads(r.read())
                    hdr = dict(r.headers)
                break
            except Exception:
                time.sleep(0.2)
        if not st:
            check("server start", False, proc.stdout.read() if proc.poll() is not None else "timeout")
            return finish()
        t = st["privacy"]["selftest"]
        check("in-process guard installed", st["privacy"]["in_process_guard"])
        check("server self-test: outbound blocked", t.get("outbound_blocked") is True, json.dumps(t))
        check("server self-test: DNS blocked", t.get("dns_blocked") is True)
        csp = hdr.get("Content-Security-Policy", "")
        check("CSP default-src 'self'", "default-src 'self'" in csp, csp[:80])
        ext = []
        for f in paths.STATIC_DIR.glob("*"):
            for m in re.findall(r"(?:https?:)?//[a-zA-Z0-9.-]+\.[a-z]{2,}", f.read_text(encoding="utf-8", errors="ignore")):
                if "w3.org" not in m:  # SVG XML namespace identifier, never fetched
                    ext.append(f"{f.name}:{m}")
        check("static UI has no external URLs", not ext, ", ".join(ext[:5]))
        # listener binding
        if platform.system() != "Windows":
            ls = subprocess.run(["lsof", "-nP", f"-iTCP:{port}", "-sTCP:LISTEN"], capture_output=True, text=True).stdout
            check("listener bound to 127.0.0.1 only", "127.0.0.1:" in ls and "*:" not in ls, " ".join(ls.split())[:160])
        ip = lan_ip()
        if ip:
            try:
                socket.create_connection((ip, port), timeout=2).close()
                check(f"unreachable via LAN IP {ip}", False)
            except OSError as e:
                check("unreachable via LAN IP", True, str(e)[:60])
        else:
            check("unreachable via LAN IP", None, "no LAN IP found")
        # DNS rebinding / CSRF
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/status", headers={"Host": "evil.example"})
        try:
            urllib.request.urlopen(req, timeout=3)
            check("foreign Host header rejected", False)
        except urllib.error.HTTPError as e:
            check("foreign Host header rejected", e.code == 421, str(e.code))
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/backup", data=b"{}", method="POST", headers={"Origin": "https://evil.example", "Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=3)
            check("cross-site POST rejected", False)
        except urllib.error.HTTPError as e:
            check("cross-site POST rejected", e.code == 403, str(e.code))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
    # 6. research sandbox cannot read private data
    sys.path.insert(0, str(ROOT / "launch"))
    from research_launch import denied_paths
    target = paths.PRIVATE_DB_DIR
    rp = f"import os\ntry:\n os.listdir({str(target)!r}); print('READABLE')\nexcept PermissionError: print('DENIED')\nexcept FileNotFoundError: print('ABSENT')\n"
    cmd, label2 = sandbox.wrap_command([sys.executable, "-c", rp], sandbox.research_profile(denied_paths()))
    if label2 == "none":
        check("research process denied private folders", None, "no OS sandbox on this platform")
    else:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20).stdout.strip()
        check("research process denied private folders", out in ("DENIED", "ABSENT"), out)
    return finish()


def finish():
    fails = [r for r in R if r[1] is False]
    rep = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "platform": platform.platform(), "python": sys.version.split()[0],
           "results": [{"check": n, "result": ("PASS" if o else "N/A" if o is None else "FAIL"), "detail": d} for n, o, d in R]}
    paths.LOG_DIR.mkdir(parents=True, exist_ok=True)
    f = paths.LOG_DIR / f"privacy_verification_{time.strftime('%Y%m%d_%H%M%S')}.json"
    f.write_text(json.dumps(rep, indent=1))
    print(f"\n{len(R) - len(fails)}/{len(R)} checks passed or not applicable; report: {f}")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
