"""Read-only local dashboard, independent of the paper runner."""

import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
import small
from run24 import LOG, STATE, ROOT, REPORT, summary, bot


def snapshot():
    lines = LOG.read_bytes().split(b"\n")[:-1]
    rows = list(map(json.loads, lines))
    state = json.loads(STATE.read_text())
    data = present(rows, state)
    if (ROOT / "scan.json").exists():
        data["ranking"] = json.loads((ROOT / "scan.json").read_text())
    return data


def present(rows, state):
    summary(rows)  # require the same reconciliation as the end-of-day report
    first = rows[0]
    short = 0
    for i, r in enumerate(rows):
        if i:
            r.pop("pool", None)
        r["transfer"] = 0
        if i:
            a = rows[i - 1]
            delta = a["short"] * (a["price"] - r["price"])
            short += delta
            gross = (
                r["margin"]
                - a["margin"]
                - delta
                - (r["funding"] - a["funding"])
                + r["fees"]
                - a["fees"]
            )
            r["transfer"] = max(0, gross * (1 - bot.SLIP))
        r["net"] = r["nav"] - first["capital"]
        r["shortPnl"] = short
        r["lpPnl"] = r["net"] - short - r["funding"] + r["fees"]
    return dict(rows=rows, status=state["status"], now=time.time())


class Dashboard(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("Host", "").split(":")[0] not in ("localhost", "127.0.0.1"):
            return self.send_error(403)
        path = urlsplit(self.path).path
        try:
            budget = parse_qs(urlsplit(self.path).query).get("reference") == ["0"]
            if path == "/":
                page = "account10.html" if budget else "reference.html"
                body = (
                    (ROOT / page)
                    .read_text()
                    .replace("fetch('/data',", "fetch('/data'+location.search,")
                    .replace(
                        'href="/report.md"',
                        'href="/report.md' + ("?reference=0" if budget else "") + '"',
                    )
                    .replace(
                        'href="/ledger.jsonl"',
                        'href="/ledger.jsonl'
                        + ("?reference=0" if budget else "")
                        + '"',
                    )
                    .encode()
                )
                mime = "text/html"
            elif budget and path in ("/data", "/report.md", "/ledger.jsonl"):
                checks = ROOT / "budget.jsonl"
                history = (
                    list(map(json.loads, checks.read_text().splitlines()))
                    if checks.exists()
                    else [small.observe()]
                )
                end = json.loads(LOG.read_text().splitlines()[0])["timestamp"] + 86400
                text, mime = small.export(history, end, path[1:])
                body = text.encode()
            elif path == "/data":
                body, mime = (
                    json.dumps(snapshot(), allow_nan=False).encode(),
                    "application/json",
                )
            elif path == "/report.md":
                body, mime = REPORT.read_bytes(), "text/plain"
            elif path == "/ledger.jsonl":
                body, mime = LOG.read_bytes(), "application/x-ndjson"
            else:
                return self.send_error(404)
        except (OSError, ValueError, IndexError, KeyError):
            return self.send_error(503)
        self.send_response(200)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; object-src 'none'",
        )
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 8787), Dashboard).serve_forever()
