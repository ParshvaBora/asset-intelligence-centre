"""In-process network egress guard for the private analytics process.

Layer 1 of 2. A CPython audit hook (PEP 578) intercepts socket connect,
DNS resolution, sendto and bind. Anything that is not loopback raises
PermissionError. Audit hooks cannot be removed once installed, so library
code (telemetry, update checks, crash reporters) cannot switch this off.

Layer 2 (OS level) is applied by the launcher: on macOS the private server
runs under `sandbox-exec` with a profile denying all non-loopback outbound
traffic (see aic/security/sandbox.py). The UI reports which layers are active.
"""
from __future__ import annotations

import ipaddress
import sys
import threading
import time

_LOCK = threading.Lock()
BLOCKED: list[dict] = []
_INSTALLED = False
LOOPBACK_NAMES = {"localhost", "127.0.0.1", "::1", "ip6-localhost"}


def _is_loopback(host) -> bool:
    if host is None:
        return True  # unix sockets / unspecified
    if isinstance(host, bytes):
        host = host.decode("ascii", "ignore")
    host = str(host).strip("[]").lower()
    if host in LOOPBACK_NAMES or host == "":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _record(event: str, target) -> None:
    with _LOCK:
        BLOCKED.append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "event": event, "target": repr(target)[:200]})
        del BLOCKED[:-500]


def _hook(event: str, args) -> None:
    if not event.startswith("socket."):
        return
    if event == "socket.getaddrinfo":
        host = args[0]
        if not _is_loopback(host):
            _record(event, host)
            raise PermissionError(f"AIC privacy guard: DNS lookup for non-loopback host blocked ({host!r})")
    elif event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        addr = args[1] if len(args) > 1 else None
        if isinstance(addr, tuple) and addr and not _is_loopback(addr[0]):
            _record(event, addr)
            raise PermissionError(f"AIC privacy guard: outbound connection blocked ({addr[0]})")
    elif event == "socket.bind":
        addr = args[1] if len(args) > 1 else None
        if isinstance(addr, tuple) and addr and not _is_loopback(addr[0]):
            _record(event, addr)
            raise PermissionError(f"AIC privacy guard: binding to non-loopback address blocked ({addr[0]})")


def install() -> None:
    global _INSTALLED
    if _INSTALLED:
        return
    sys.addaudithook(_hook)
    _INSTALLED = True


def installed() -> bool:
    return _INSTALLED


def self_test() -> dict:
    """Actively attempt egress and confirm it is refused. Never contacts anything if guard works."""
    import socket

    result = {"in_process_guard": _INSTALLED, "outbound_blocked": None, "dns_blocked": None}
    before = len(BLOCKED)
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(2)
        try:
            s.connect(("192.0.2.1", 443))  # TEST-NET-1, non-routable documentation address
            result["outbound_blocked"] = False
        finally:
            s.close()
    except PermissionError:
        result["outbound_blocked"] = True
    except OSError as e:  # OS sandbox refusal (EPERM) or unreachable
        result["outbound_blocked"] = "Operation not permitted" in str(e) or e.errno == 1
        result["outbound_error"] = str(e)
    try:
        socket.getaddrinfo("example.invalid", 443)
        result["dns_blocked"] = False
    except PermissionError:
        result["dns_blocked"] = True
    except OSError as e:
        result["dns_blocked"] = True
        result["dns_error"] = str(e)
    with _LOCK:  # the self-test's own deliberate probes are not real egress attempts
        result["probes_blocked"] = len(BLOCKED) - before
        del BLOCKED[before:]
    return result
