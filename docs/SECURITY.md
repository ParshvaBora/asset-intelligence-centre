# Security & privacy model

**Goal:** confidential business data (PO, DO, asset registers, anything typed into the app) never leaves this computer, and the only internet access is a separate, controlled public-research process that cannot read company data.

## Two processes

| | Private analytics app | Public research process |
|---|---|---|
| Reads company data | yes | **no** (OS-denied) |
| Network | **loopback 127.0.0.1 only** | HTTPS to an allowlist of public equipment/company sites (`config/public_sources.json`) |
| Started by | `start_*` | `update_public_knowledge_*` |
| Output | private SQLite DB | quarantined public pages + *candidate* terms; never auto-promoted |

## Layers in the private app
1. **OS sandbox (macOS):** the server runs under `sandbox-exec` with a profile that denies all outbound network except localhost and denies the mDNSResponder socket (so DNS fails too). The header pill shows *OS sandbox + guard* when active.
   **Windows:** run `windows_firewall_block.ps1` once (admin) – blocks all outbound traffic for the venv's `python.exe`. Run public research with a different interpreter (e.g. `py -3 launch\research_launch.py`) so it is not blocked. Linux: OS layer not provided – use a firewall/network namespace.
2. **In-process guard:** a CPython audit hook refuses any non-loopback `connect`, DNS lookup or non-loopback `bind`. Self-test at start-up (visible in the header tooltip).
3. **Listener:** bound to `127.0.0.1` only (never `0.0.0.0`); `Host` header must be `127.0.0.1`/`localhost` (DNS-rebinding defence → 421).
4. **Browser:** Content-Security-Policy `default-src 'self'` – no CDN, font, map tile, analytics or script from anywhere else; no external URLs in the UI code (tested).
5. **CSRF:** every state change is a POST with `X-AIC: 1` and same-origin `Origin` (else 403).
6. **Files:** private folders are created `0700`, DB `0600`; original workbooks are copied read-only and hashed (SHA-256). Warning shown if data folders are inside a cloud-synced folder.
7. **Workbooks:** macro code (`vbaProject`) is refused; ActiveX form controls are ignored; formulas, external links and data connections are never executed or refreshed – cached values only; zip-bomb and size limits.
8. **Exports:** cells that start with `= + - @` are written as text (formula-injection safe).
9. **Logs:** local only, query strings redacted, 30-day retention.

## Autocomplete / standardisation
All suggestions (makes, models, vendors, sites, types) are computed locally from the shipped public reference seed, the internal vocabulary and your own data. No remote AI or web call is involved.

## Development note
This code was developed with a cloud AI assistant using **synthetic data only**. Real workbooks were processed only by local scripts; the assistant saw redacted structural summaries (counts, canonical field names, error codes), never cell contents, sheet names or column names.

## Verify
`verify_privacy_mac.command` (or `python launch/verify_privacy.py`) runs 12 checks: OS TCP block, OS DNS block, guard installed, server self-test, CSP, no external URLs, loopback-only listener, LAN refusal, Host check, CSRF check, research process denied private folders. A JSON report is written to `private_db/logs/`.

## TLS for public research behind a corporate proxy
If research fetches fail with `CERTIFICATE_VERIFY_FAILED`, your network inspects TLS. Install your organisation's root certificate for Python (`Install Certificates.command` from python.org, or set `SSL_CERT_FILE` to the corporate CA bundle). Verification is never disabled by the app.
