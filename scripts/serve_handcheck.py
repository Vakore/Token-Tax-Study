#!/usr/bin/env python3
"""Serve the hand-check review page on localhost so it can be used from a Windows browser
while WSL is isolated (no drive automount, no interop).

The original HTML is not modified on disk. At serve time two things are patched:
  * every verdict/note change is also POSTed to /state  -> results-handcheck/review_state.json
    (progress survives browser restarts and is visible from WSL);
  * "Export CSV" POSTs the CSV to /export              -> results-handcheck/manual_check_rosetta_verified.csv
    instead of triggering a browser download.

Usage:  python3 scripts/serve_handcheck.py [--port 8765] [--dir results-handcheck]
Binds to 127.0.0.1 only. Open http://localhost:<port>/ in the browser.
"""
import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PAGE = "manual_check_rosetta_review.html"
STATE = "review_state.json"
EXPORT = "manual_check_rosetta_verified.csv"
MAX_BODY = 5 * 1024 * 1024

ORIG_STATE_INIT = 'let state = {};\ntry { state = JSON.parse(localStorage.getItem(KEY) || "{}"); } catch (e) { state = {}; }'
ORIG_SAVE = 'const save = () => { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {} };'
ORIG_DOWNLOAD = ('const a = document.createElement("a");\n'
                 '  a.href = URL.createObjectURL(blob); a.download = "manual_check_rosetta_verified.csv"; a.click();')

NEW_SAVE = ('const save = () => { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {}\n'
            '  fetch("/state", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(state)})\n'
            '    .then(r => { if (!r.ok) throw new Error(r.status); document.title = "Equivalence Hand Check (saved)"; })\n'
            '    .catch(() => { document.title = "Equivalence Hand Check (NOT SAVED - is the server running?)"; }); };')
NEW_DOWNLOAD = ('blob.text().then(t => fetch("/export", {method: "POST", headers: {"Content-Type": "text/csv"}, body: t}))\n'
                '    .then(r => r.ok ? r.text() : Promise.reject(r.status))\n'
                '    .then(p => alert("Exported to WSL: " + p))\n'
                '    .catch(e => alert("Export FAILED (" + e + "). Is the server still running?"));')


def build_page(d: Path) -> bytes:
    html = (d / PAGE).read_text(encoding="utf-8")
    state_file = d / STATE
    saved = state_file.read_text(encoding="utf-8") if state_file.exists() else "{}"
    json.loads(saved)  # refuse to serve a corrupt state file rather than silently dropping progress
    new_init = ("let state = " + saved + ";\n"
                "if (!Object.keys(state).length) { try { state = JSON.parse(localStorage.getItem(KEY) || \"{}\"); } catch (e) { state = {}; } }")
    for old, new in [(ORIG_STATE_INIT, new_init), (ORIG_SAVE, NEW_SAVE), (ORIG_DOWNLOAD, NEW_DOWNLOAD)]:
        if html.count(old) != 1:
            raise SystemExit(f"review page changed; could not find exactly one copy of:\n{old}")
        html = html.replace(old, new)
    return html.encode("utf-8")


def make_handler(d: Path):
    class H(BaseHTTPRequestHandler):
        def _send(self, code, body: bytes, ctype="text/plain; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/", "/" + PAGE):
                self._send(200, build_page(d), "text/html; charset=utf-8")
            else:
                self._send(404, b"not found")

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                return self._send(413, b"too large")
            body = self.rfile.read(n)
            if self.path == "/state":
                try:
                    json.loads(body)
                except ValueError:
                    return self._send(400, b"bad json")
                target = d / STATE
            elif self.path == "/export":
                target = d / EXPORT
            else:
                return self._send(404, b"not found")
            tmp = target.with_suffix(target.suffix + ".tmp")
            tmp.write_bytes(body)
            os.replace(tmp, target)  # atomic: a crash never leaves a half-written file
            self._send(200, str(target).encode())

        def log_message(self, fmt, *args):
            if self.command == "POST" and self.path == "/export":
                print("exported", d / EXPORT, flush=True)

    return H


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--dir", default=str(Path(__file__).resolve().parent.parent / "results-handcheck"))
    a = ap.parse_args()
    d = Path(a.dir).resolve()
    build_page(d)  # fail fast if the page cannot be patched
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(d))
    print(f"serving {d / PAGE} at http://localhost:{a.port}/  (Ctrl+C to stop)", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
