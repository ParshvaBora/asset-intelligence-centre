"""Isolated PUBLIC knowledge acquisition process.

Runs separately from the private analytics server and (on macOS) inside a
Seatbelt profile that denies reading/writing private_data/, private_db/ and
common document folders. It must never import aic.db or open private files.

Rules enforced in code
  * only URLs listed in config/public_sources.json (no arbitrary fetch, no
    queries derived from company data); https only; host must be on the allowlist
  * every hop (incl. redirects, max 3) re-validated; DNS answers that are
    private/loopback/link-local/reserved are refused (SSRF)
  * robots.txt honoured; >= 3 s between requests to the same host
  * size cap, timeout, MIME allowlist; nothing downloaded is executed;
    PDFs are stored but not parsed in this build
  * downloaded text is untrusted DATA: extracted terms go to a quarantine
    table with status 'candidate' and are never auto-promoted
"""
from __future__ import annotations

import argparse
import hashlib
import html.parser
import ipaddress
import json
import os
import re
import socket
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REF = ROOT / "reference"
DB = REF / "public_reference.sqlite"
QUAR = REF / "quarantine"
CFG = ROOT / "config" / "public_sources.json"
UA = "PublicEquipmentCatalogueReader/1.0"
MAX_BYTES = 5 * 1024 * 1024
TIMEOUT = 20
ALLOWED_MIME = ("text/html", "application/xhtml+xml", "application/pdf", "text/plain")

SCHEMA = """
CREATE TABLE IF NOT EXISTS research_run (id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT, finished_at TEXT,
  sources_attempted INTEGER, fetched INTEGER, failed INTEGER, notes TEXT);
CREATE TABLE IF NOT EXISTS evidence (id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, source_name TEXT, url TEXT,
  final_url TEXT, retrieved_at TEXT, sha256 TEXT, mime TEXT, bytes INTEGER, status TEXT, error TEXT,
  stored_file TEXT, extracted_terms TEXT, licence_note TEXT);
CREATE TABLE IF NOT EXISTS candidate_term (id INTEGER PRIMARY KEY AUTOINCREMENT, evidence_id INTEGER, brand TEXT,
  model TEXT, context TEXT, status TEXT DEFAULT 'candidate', reviewer TEXT, reviewed_at TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


class Blocked(Exception):
    pass


def load_cfg() -> dict:
    return json.loads(CFG.read_text(encoding="utf-8"))


def check_url(url: str, allow_hosts: set[str]) -> str:
    u = urllib.parse.urlsplit(url)
    if u.scheme != "https":
        raise Blocked(f"scheme {u.scheme!r} not allowed")
    host = (u.hostname or "").lower()
    if not any(host == h or host.endswith("." + h) for h in allow_hosts):
        raise Blocked(f"host {host!r} not on allowlist")
    if u.username or u.password or (u.port not in (None, 443)):
        raise Blocked("credentials/non-standard port in URL")
    for fam, _, _, _, addr in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP):
        ip = ipaddress.ip_address(addr[0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            raise Blocked(f"{host} resolves to non-public address {ip}")
    return host


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler())
_last: dict[str, float] = {}


def fetch(url: str, allow: set[str]) -> tuple[bytes, str, str]:
    for _ in range(4):
        host = check_url(url, allow)
        wait = 3 - (time.time() - _last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/pdf;q=0.8"})
        try:
            resp = _opener.open(req, timeout=TIMEOUT)
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = urllib.parse.urljoin(url, e.headers["Location"])
                continue
            raise
        finally:
            _last[host] = time.time()
        mime = (resp.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if mime not in ALLOWED_MIME:
            raise Blocked(f"MIME {mime!r} not allowed")
        data = resp.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise Blocked("response exceeds size cap")
        return data, mime, url
    raise Blocked("too many redirects")


def robots_ok(url: str, allow: set[str]) -> bool:
    u = urllib.parse.urlsplit(url)
    rurl = f"https://{u.hostname}/robots.txt"
    rp = urllib.robotparser.RobotFileParser()
    try:
        data, _, _ = fetch(rurl, allow)
        rp.parse(data.decode("utf-8", "ignore").splitlines())
    except Exception:
        return True  # no robots.txt -> allowed by convention
    return rp.can_fetch(UA, url)


class _Text(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.skip = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "template", "iframe"):
            self.skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "template", "iframe") and self.skip:
            self.skip -= 1

    def handle_data(self, d):
        if not self.skip and d.strip():
            self.parts.append(d.strip())


def extract_terms(text: str, brands: list[str]) -> list[dict]:
    """Brand followed by a model-like token in the *same* text fragment. Candidates only."""
    out, seen = [], set()
    for b in brands:
        for m in re.finditer(rf"(?<![A-Za-z]){re.escape(b)}\s+([A-Z]{{0,4}}\s?-?\d{{2,5}}[A-Za-z0-9\-]{{0,6}})", text, re.I):
            key = (b.upper(), m.group(1).upper())
            if key not in seen:
                seen.add(key)
                out.append({"brand": b, "model": m.group(1), "context": text[max(0, m.start() - 60): m.end() + 60]})
    return out[:300]


def privacy_preflight() -> dict:
    """Prove this process cannot read private locations (when OS sandbox is active)."""
    res = {}
    for p in (ROOT / "private_db", ROOT / "private_data"):
        try:
            os.listdir(p)
            res[str(p.name)] = "READABLE"
        except PermissionError:
            res[str(p.name)] = "denied"
        except FileNotFoundError:
            res[str(p.name)] = "absent"
    return res


def run(only: str | None = None, allow_unenforced: bool = False) -> dict:
    pre = privacy_preflight()
    if "READABLE" in pre.values() and not allow_unenforced:
        sys.exit(f"Refusing to run: private folders are readable from this process {pre}. Start via launch/update_public_knowledge so the OS sandbox applies, or pass --allow-unenforced (Windows) after reviewing docs/SECURITY.md.")
    cfg = load_cfg()
    allow = set(cfg["allowed_hosts"])
    brands = cfg.get("brands_for_extraction", [])
    REF.mkdir(exist_ok=True)
    QUAR.mkdir(exist_ok=True)
    con = sqlite3.connect(DB)
    con.executescript(SCHEMA)
    cur = con.execute("INSERT INTO research_run(started_at, notes) VALUES (?,?)", (time.strftime("%Y-%m-%d %H:%M:%S"), json.dumps({"preflight": pre})))
    run_id = cur.lastrowid
    ok = fail = n = 0
    for src in cfg["sources"]:
        if only and only.lower() not in src["name"].lower():
            continue
        n += 1
        url = src["url"]
        rec = {"run_id": run_id, "source_name": src["name"], "url": url, "retrieved_at": time.strftime("%Y-%m-%d %H:%M:%S"), "licence_note": src.get("note", "")}
        try:
            if not robots_ok(url, allow):
                raise Blocked("disallowed by robots.txt")
            data, mime, final = fetch(url, allow)
            sha = hashlib.sha256(data).hexdigest()
            ext = ".pdf" if mime == "application/pdf" else ".html"
            f = QUAR / f"{sha}{ext}"
            if not f.exists():
                f.write_bytes(data)
            terms = []
            if ext == ".html":
                p = _Text()
                p.feed(data.decode("utf-8", "ignore"))
                terms = extract_terms(" | ".join(p.parts), brands)
            rec.update(final_url=final, sha256=sha, mime=mime, bytes=len(data), status="stored_quarantine" if ext == ".html" else "stored_unparsed_pdf",
                       stored_file=f.name, extracted_terms=str(len(terms)))
            ok += 1
        except Exception as e:
            terms = []
            rec.update(status="failed", error=f"{type(e).__name__}: {e}"[:300])
            fail += 1
        cols = list(rec)
        c2 = con.execute(f"INSERT INTO evidence({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", [rec[c] for c in cols])
        for t in terms:
            con.execute("INSERT INTO candidate_term(evidence_id, brand, model, context) VALUES (?,?,?,?)", (c2.lastrowid, t["brand"], t["model"], t["context"]))
        con.commit()
        print(f"[{rec['status']}] {src['name']}: {rec.get('error') or rec.get('extracted_terms', '') + ' candidate terms'}", flush=True)
    con.execute("UPDATE research_run SET finished_at=?, sources_attempted=?, fetched=?, failed=? WHERE id=?", (time.strftime("%Y-%m-%d %H:%M:%S"), n, ok, fail, run_id))
    con.execute("INSERT OR REPLACE INTO meta VALUES ('last_run', ?)", (time.strftime("%Y-%m-%d %H:%M:%S"),))
    con.commit()
    con.close()
    return {"run_id": run_id, "attempted": n, "fetched": ok, "failed": fail, "preflight": pre}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="run only sources whose name contains this text")
    ap.add_argument("--allow-unenforced", action="store_true")
    a = ap.parse_args()
    print(run(a.only, a.allow_unenforced))
