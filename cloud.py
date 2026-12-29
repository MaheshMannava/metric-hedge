"""Metric paper run, resumed from a single persisted checkpoint."""

import json
import time
import zlib
import modal

NAME = "metric-hedge-paper"
app = modal.App(NAME)
store = modal.Dict.from_name(NAME, create_if_missing=True)
image = (
    modal.Image.debian_slim(python_version="3.13")
    .pip_install("fastapi[standard]")
    .add_local_file("account10.html", "/root/index.html")
    .add_local_file("reference.html", "/root/reference.html")
    .add_local_python_source("bot", "run24", "dashboard", "small")
)


def encode(checkpoint):
    return zlib.compress(json.dumps(checkpoint, allow_nan=False).encode())


def read():
    return json.loads(zlib.decompress(store["checkpoint"]))


@app.function(image=image, timeout=90, region="eu")
def probe(pool):
    import bot

    q, c, _, block = bot.inventory(pool)
    m = bot.markets()[pool["symbol"]]
    return time.time(), block, m["mark_price"], bot.funding(m, time.time() - 3600)


@app.function(
    image=image,
    timeout=86400,
    region="eu",
    max_containers=1,
    cpu=0.125,
    memory=256,
    retries=modal.Retries(max_retries=8, initial_delay=2.0),
)
def run():
    import bot, run24, small

    s, rows = read()
    end = rows[0]["timestamp"] + 86400
    due = min(s["timestamp"] + 57, end - 6)
    while True:
        time.sleep(max(0, min(end, due) - time.time()))
        now = time.time()
        if now >= end:
            if s["status"] == "active":
                s["status"] = (
                    "completed" if end - s["timestamp"] <= 90 else "incomplete"
                )
            rows[-1]["status"] = s["status"]
            store["checkpoint"] = encode([s, rows])
            return s["status"]
        try:
            checks = json.loads(zlib.decompress(store["budget10"]))
            if now - checks[-1]["timestamp"] >= 48:
                checks.append(small.observe())
                store["budget10"] = encode(checks)
        except Exception as exc:
            print("Budget check failed", repr(exc), flush=True)
        if s["status"] != "active":
            due = now + 60
            continue
        candidate = s.copy()
        try:
            bot.tick(candidate)
        except Exception as e:
            print("Retrying", repr(e), flush=True)
            store["last_error"] = [time.time(), str(e)[:240]]
            due = now + 15
            continue
        if candidate["timestamp"] > end:
            due = end
            continue
        s = candidate
        s["nav"] = s["tokens"] * s["price"] + s["stable"] + s["margin"]
        rows.append({k: v for k, v in s.items() if k != "shares"})
        run24.summary(rows)
        store["checkpoint"] = encode([s, rows])
        print(len(rows), s["block"], s["event"], flush=True)
        due = now + 60
        if due > end - 6:
            due = end - 6 if end - s["timestamp"] > 20 else end


@app.function(image=image, scaledown_window=30)
@modal.asgi_app()
def web():
    return build_site()


def build_site():
    import hmac
    from pathlib import Path
    from fastapi import FastAPI, Request, Response
    from fastapi.middleware.gzip import GZipMiddleware
    from fastapi.responses import HTMLResponse, JSONResponse
    from dashboard import present
    from run24 import summary

    api = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    api.add_middleware(GZipMiddleware, minimum_size=1000)
    headers = {
        "Cache-Control": "no-store",
        "Referrer-Policy": "no-referrer",
        "X-Frame-Options": "DENY",
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; object-src 'none'; frame-ancestors 'none'",
    }

    @api.get("/")
    def home(reference: int = 1):
        return HTMLResponse(
            Path("/root/reference.html" if reference else "/root/index.html")
            .read_text()
            .replace(
                "<script>",
                """<script>
const access=location.hash.slice(1)
if(/^[A-Za-z0-9_-]{43}$/.test(access)){sessionStorage.setItem('read',access);history.replaceState(null,'','/'+location.search)}
function downloads(allowed){
 document.querySelectorAll('[download]').forEach(a=>a.hidden=!allowed)
}
downloads(false)
async function secure(path,opts={}){
 const response=await fetch(path+location.search,{...opts,headers:{Authorization:'Bearer '+(sessionStorage.getItem('read')||'')}})
 downloads(response.headers.get('X-Viewer')==='owner')
 return response
}
document.querySelectorAll('[download]').forEach(a=>a.onclick=async e=>{
 e.preventDefault()
 const res=await secure(a.pathname)
 if(!res.ok){alert('Open your original private link to download.');return}
 const link=document.createElement('a')
 link.href=URL.createObjectURL(await res.blob());link.download=a.pathname.slice(1)
 link.click();setTimeout(()=>URL.revokeObjectURL(link.href),5000)
})
</script><script>""",
            )
            .replace("await fetch('/data',", "await secure('/data',")
            .replace(
                "if(!res.ok)throw Error()",
                """if(res.status===401){
 document.querySelector('#error').textContent='Viewer access expired. Refresh to reconnect.'
 throw Error('private')
}
if(!res.ok)throw Error()""",
            ),
            headers=headers,
        )

    @api.get("/{resource}")
    def data(resource: str, request: Request):
        key = store.get("access")
        owner = bool(key) and hmac.compare_digest(
            request.headers.get("authorization", "").encode(),
            ("Bearer " + key).encode(),
        )
        if resource != "data" and not owner:
            return Response(status_code=401, headers=headers)
        view_headers = dict(headers, **{"X-Viewer": "owner" if owner else "guest"})
        if resource not in ("data", "report.md", "ledger.jsonl"):
            return Response(status_code=404)
        state, rows = read()
        if request.query_params.get("reference", "1") == "0":
            from small import export

            data, mime = export(
                json.loads(zlib.decompress(store["budget10"])),
                rows[0]["timestamp"] + 86400,
                resource,
            )
            return Response(data, media_type=mime, headers=view_headers)
        if resource == "data":
            data = present(rows, state)
            data["ranking"] = store.get("ranking", [])
            if not owner:
                data = public_view(data)
            return JSONResponse(data, headers=view_headers)
        if resource == "report.md":
            return Response(summary(rows), media_type="text/plain", headers=headers)
        if resource == "ledger.jsonl":
            return Response(
                "".join(json.dumps(r) + "\n" for r in rows),
                media_type="application/x-ndjson",
                headers=headers,
            )
        return Response(status_code=404)

    return api


@app.local_entrypoint()
def start():
    # Use a deployed function so closing the CLI does not end the timed run.
    import secrets
    import bot, small

    worker = modal.Function.from_name(NAME, "run")
    url = modal.Function.from_name(NAME, "web").get_web_url()
    if "checkpoint" in store:
        raise SystemExit("Existing run found. No second worker started.")
    ranked = bot.scan(5, 1000)
    s = bot.open_position(ranked[0], 1000)
    s["nav"] = s["margin"] + s["tokens"] * s["price"] + s["stable"]
    history = [{k: v for k, v in s.items() if k != "shares"}]
    check = small.observe()
    if not store.put("checkpoint", encode([s, history]), skip_if_exists=True):
        raise SystemExit("Already initialized.")
    store["ranking"] = ranked
    store["budget10"] = encode([check])
    store["access"] = secrets.token_urlsafe(32)
    store["call"] = worker.spawn().object_id
    print("Private read link (keep secret)", url.rstrip("/") + "/#" + store["access"])


def public_view(data):
    # Guests see a P&L series and a short activity window, never the raw ledger.
    rows = data["rows"]
    totals = {}
    for kind in ("HEDGE", "MARGIN", "TOP_UP"):
        hits = [r for r in rows if kind in r["event"].split()]
        totals[kind] = [len(hits), sum(r["transfer"] for r in hits)]
    chart = [{"timestamp": r["timestamp"], "net": round(r["net"], 4)} for r in rows]
    chart[0]["capital"] = rows[0]["capital"]
    chart[0]["pool"] = {
        k: rows[0]["pool"][k]
        for k in (
            "address",
            "apr",
            "funding_apr",
            "cost_apr",
            "score",
            "symbol",
            "chain",
            "pair",
        )
        if k in rows[0]["pool"]
    }
    for i in range(max(0, len(rows) - 12), len(rows)):
        r = rows[i]
        for k in (
            "price",
            "tokens",
            "short",
            "event",
            "transfer",
            "nav",
            "margin",
            "block",
        ):
            chart[i][k] = r[k]
        chart[i]["previous"] = rows[max(0, i - 1)]["short"]
    for k in ("fees", "funding", "lpPnl", "shortPnl", "stable", "net"):
        chart[-1][k] = rows[-1][k]
    return dict(data, rows=chart, counts=totals)
