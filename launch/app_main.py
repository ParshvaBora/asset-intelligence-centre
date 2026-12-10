"""Entry point of the packaged desktop app (Windows .exe / Mac .app, built with PyInstaller).

Double-clicking the app runs the normal launcher (single instance, free port, OS isolation,
opens the dashboard in the default browser). The launcher starts the same executable again
with --serve for the loopback-only server. No console window: output goes to log files in the
per-user data folder, and a start-up failure is shown as a local page in the browser.
"""
from __future__ import annotations

import sys
import traceback


def _redirect_output(name: str) -> None:
    from aic import paths
    d = paths.DATA_HOME / "logs"
    d.mkdir(parents=True, exist_ok=True)
    f = open(d / f"{name}.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = f


def _show_failure(msg: str) -> None:
    import html
    import webbrowser
    from aic import paths
    page = paths.DATA_HOME / "logs" / "startup_error.html"
    page.write_text("<!doctype html><meta charset=utf-8><title>Asset Intelligence Centre</title>"
                    "<body style='font:15px system-ui;max-width:760px;margin:40px auto;color:#1d2939'>"
                    "<h2>Asset Intelligence Centre could not start</h2>"
                    f"<pre style='white-space:pre-wrap;background:#f2f4f7;padding:12px'>{html.escape(msg)}</pre>"
                    f"<p>Logs: {html.escape(str(page.parent))}</p></body>", encoding="utf-8")
    webbrowser.open(page.as_uri())


def main() -> None:
    argv = sys.argv[1:]
    if "--serve" in argv:
        _redirect_output("server")
        port = int(argv[argv.index("--port") + 1]) if "--port" in argv else None
        from aic.server import app
        app.serve(port)
        return
    argv = [a for a in argv if not a.startswith("-psn_")]   # macOS Finder may pass a process-serial argument
    _redirect_output("launcher")
    try:
        from launch import run
        run.main(argv)
    except SystemExit as e:
        if e.code not in (None, 0):
            _show_failure(str(e.code))
    except Exception:
        _show_failure(traceback.format_exc())


if __name__ == "__main__":
    main()
