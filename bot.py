"""Read-only Metric / Lighter paper portfolio. Python 3.10+."""

import argparse
import json
import math
import time
import urllib.request
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

METRIC = "https://api.metric.xyz/public/v1/"
LIGHTER = "https://mainnet.zklighter.elliot.ai/api/v1/"
RPC = {1: "https://ethereum-rpc.publicnode.com", 8453: "https://mainnet.base.org"}
TOKENS = {
    1: {
        "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2": "ETH",
        "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48": "USD",
        "0xdac17f958d2ee523a2206206994597c13d831ec7": "USD",
    },
    8453: {
        "0x4200000000000000000000000000000000000006": "ETH",
        "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913": "USD",
    },
}
for tokens in TOKENS.values():
    tokens["0xcbb7c0000ab88b473b1f5afd9ef808440eed33bf"] = "BTC"

SLIP = 0.0002
DAYS = 7
BINS = range(-128, 128)
MASK = 2**104 - 1


def get(url, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(
        url, data, {"User-Agent": "MetricPaper/1.0", "Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.load(r)


def rpc(chain, method, params):
    assert method in ("eth_call", "eth_getBlockByNumber", "eth_chainId")
    r = get(RPC[chain], dict(jsonrpc="2.0", method=method, params=params, id=1))
    if "error" in r:
        raise ValueError(r["error"])
    return r["result"]


def inventory(pool, holdings=None):
    chain = pool["chain"]
    if int(rpc(chain, "eth_chainId", []), 16) != chain:
        raise ValueError("wrong chain")
    block = rpc(chain, "eth_getBlockByNumber", ["latest", False])
    if not -30 <= time.time() - int(block["timestamp"], 16) <= 120:
        raise ValueError("stale block")

    def call(selector, args=()):
        data = "0x" + selector + pool["address"][2:].zfill(64)
        data += "".join(f"{i % 2**256:064x}" for i in args)
        out = rpc(
            chain, "eth_call", [{"to": pool["provider"], "data": data}, block["number"]]
        )
        return [int(out[i : i + 64], 16) for i in range(2, len(out), 64)]

    # Metric v1 data provider. Dynamic arrays start with offset and length.
    args = [64, len(BINS), *BINS]
    states = call("87ca2bfe", args)  # binStates(address,int16[])
    shares = call("1ff7499d", args)  # binTotalShares(address,int16[])
    for arr in (states, shares):
        if arr[:2] != [32, len(BINS)] or len(arr) != len(BINS) + 2:
            raise ValueError("unexpected bin encoding")
    balances = [(x & MASK, (x >> 104) & MASK) for x in states[2:]]
    if list(map(sum, zip(*balances))) != call("343a0911"):  # slot1(address)
        raise ValueError("incomplete bin coverage")
    totals = [0.0, 0.0]
    weights = {}
    for i, pair, supply in zip(BINS, balances, shares[2:]):
        k = str(i)
        if not supply:
            if any(pair) or (holdings and k in holdings):
                raise ValueError("missing bin supply")
            continue
        units = supply if holdings is None else holdings.get(k, 0)
        if units:
            weights[k] = units
            for j in range(2):
                totals[j] += pair[j] * (units / supply) / 1e18
    side = pool["side"]
    return totals[side], totals[1 - side], weights, int(block["number"], 16)


def markets():
    rows = get(LIGHTER + "orderBookDetails")["order_book_details"]
    return {
        m["symbol"]: m
        for m in rows
        if m["market_type"] == "perp"
        and m["status"] == "active"
        and not m.get("is_frozen")
        and float(m["multiplier"]) == 1
        and m["min_initial_margin_fraction"] <= 5000
        and float(m["mark_price"]) > 0
    }


def funding(m, since=None):
    now = int(time.time())
    start = since if since is not None else now - 86400
    if now - start > 7 * 86400:
        raise ValueError("over seven days offline, start a new paper state")
    url = (
        f"fundings?market_id={m['market_id']}&resolution=1h"
        f"&start_timestamp={int(start)}&end_timestamp={now}&count_back={max(24, int((now - start) / 3600) + 2)}"
    )
    rows = get(LIGHTER + url)["fundings"]
    values = {
        int(x["timestamp"]): {"long": 1, "short": -1}[x["direction"]]
        * abs(float(x["value"]))
        for x in rows
    }
    hours = range((int(start) // 3600 + 1) * 3600, now + 1, 3600)
    return sum(values[t] for t in hours)


def cost(m):
    return SLIP + float(m["taker_fee"]) / 100


def scan(pages, capital):
    ms = markets()
    providers = {
        c["chainId"]: c["contracts"]["pools"]["v1"]["dataProviderAddress"]
        for c in get(METRIC + "runtime-config")["chains"]
        if c["chainId"] in RPC
    }
    pools = {}
    for page in range(1, pages + 1):
        data = get(
            METRIC
            + f"stats/pools?period=7d&horizon=5m&sortBy=tvl&sortOrder=desc&page={page}"
        )
        if abs(time.time() - data["asOfTs"]) > 600:
            raise ValueError("stale Metric stats")
        for r in data["rows"]:
            chain = r["chainId"]
            if (
                chain not in providers
                or r["pauseLevel"]
                or r["depositWhitelistingEnabled"]
                or r["priceProviderStatus"] != "healthy"
                or not r.get("markout")
                or r["markout"].get("aprBps") is None
            ):
                continue
            pair = [
                TOKENS[chain].get(r[f"token{i}"]["address"].lower()) for i in range(2)
            ]
            if pair.count("USD") != 1:
                continue
            side = 1 - pair.index("USD")
            sym = pair[side]
            if sym in ms:
                pools[chain, r["poolAddress"]] = dict(
                    chain=chain,
                    address=r["poolAddress"],
                    provider=providers[chain],
                    side=side,
                    symbol=sym,
                    pair="/".join(r[f"token{i}"]["symbol"] for i in (side, 1 - side)),
                    apr=r["markout"]["aprBps"] / 10000,
                    tvl=r["tvlFiat"],
                )
        if page * data["pageSize"] >= data["total"]:
            break
    daily = {s: funding(ms[s]) for s in {p["symbol"] for p in pools.values()}}

    def evaluate(p):
        try:
            q, cash, _, _ = inventory(p)
            m = ms[p["symbol"]]
            price = float(m["mark_price"])
            value = q * price + cash
            if not 0.8 * p["tvl"] <= value <= 1.2 * p["tvl"] or value <= 0:
                raise ValueError("check scaling or TVL")
            scale = capital / (value + q * price * (0.5 + cost(m)))
            if q * scale < max(
                float(m["min_base_amount"]), float(m["min_quote_amount"]) / price
            ):
                return
            carry = daily[p["symbol"]] * q * 365 / value
            drag = 2 * cost(m) * price * q / value * 365 / DAYS
            return dict(
                p, funding_apr=carry, cost_apr=drag, score=p["apr"] + carry - drag
            )
        except Exception as e:
            print("Skipped", p["address"], e, flush=True)

    with ThreadPoolExecutor(3) as workers:
        ranked = sorted(
            filter(None, workers.map(evaluate, pools.values())),
            key=lambda x: -x["score"],
        )
    print(
        "Scanned",
        min(page * data["pageSize"], data["total"]),
        "rows, ranked",
        len(ranked),
    )
    for p in ranked:
        print(
            f"{p['chain']} {p['symbol']} {p['address']} markout {p['apr']:.2%} "
            f"funding {p['funding_apr']:+.2%} cost {p['cost_apr']:.2%} net {p['score']:.2%}"
        )
    if not ranked:
        raise ValueError("no eligible pool with verified data")
    return ranked


def open_position(p, capital):
    q, cash, weights, block = inventory(p)
    m = markets()[p["symbol"]]
    price = float(m["mark_price"])
    fraction = capital / (cash + q * price * (1.5 + cost(m)))
    short = q * fraction
    if short < max(float(m["min_base_amount"]), float(m["min_quote_amount"]) / price):
        raise ValueError("below Lighter minimum")
    return dict(
        pool=p,
        shares={k: v * fraction for k, v in weights.items()},
        short=short,
        margin=short * price / 2,
        price=price,
        capital=capital,
        fees=short * price * cost(m),
        funding=0.0,
        timestamp=time.time(),
        block=block,
        tokens=short,
        stable=cash * fraction,
        event="OPEN",
        status="active",
    )


def step(s, q, cash, price, maintenance, fee, payment):
    # Mark the short to market, settling its P&L into isolated equity.
    old = s["short"]
    equity = s["margin"] + old * (s["price"] - price) + payment
    value = cash + q * price
    events = []
    if old and equity <= old * price * maintenance:
        s["status"] = "liquidated"
        events.append("LIQUIDATED")
        old = 0
    elif old and equity <= old * price * (maintenance + 0.10 * (1 + maintenance)):
        # Sell enough LP to restore 50% equity against the pre-trim short.
        if value <= 0:
            raise ValueError("no LP available for margin")
        sold = min(value, (0.5 * old * price - equity) / (1 - SLIP))
        keep = 1 - sold / value
        equity += sold * (1 - SLIP)
        s["fees"] += sold * SLIP
        q, cash = q * keep, cash * keep
        s["shares"] = {k: v * keep for k, v in s["shares"].items() if keep}
        events.append(f"TOP_UP {sold * (1 - SLIP):.2f}")
    if s["status"] == "active" and abs(q - old) > 0.03 * q + 1e-12:
        # If increasing the hedge requires more collateral, fund it from LP.
        required = 0.5 * q * price + abs(q - old) * price * fee
        if q > old and required > equity:
            sold = min(value, (required - equity) / (1 - SLIP))
            keep = 1 - sold / value
            equity += sold * (1 - SLIP)
            s["fees"] += sold * SLIP
            q, cash = q * keep, cash * keep
            s["shares"] = {k: v * keep for k, v in s["shares"].items() if keep}
            events.append(f"MARGIN {sold * (1 - SLIP):.2f}")
        if abs(q - old) > 0.03 * q + 1e-12:
            charge = abs(q - old) * price * fee
            equity -= charge
            s["fees"] += charge
            old = q
            events.append("HEDGE")
    if not q and not cash and s["status"] == "active":
        s["status"] = "closed"
    s.update(
        tokens=q,
        stable=cash,
        margin=equity,
        short=old,
        price=price,
        funding=s["funding"] + payment,
        event=" ".join(events) or "HOLD",
    )


def tick(s):
    p = s["pool"]
    q, cash, _, block = inventory(p, s["shares"])
    if block <= s["block"]:
        raise ValueError("waiting for a newer block")
    m = markets()[p["symbol"]]
    now = time.time()
    payment = (
        funding(m, s["timestamp"]) * s["short"]
        if now // 3600 > s["timestamp"] // 3600
        else 0
    )
    step(
        s,
        q,
        cash,
        float(m["mark_price"]),
        m["maintenance_margin_fraction"] / 10000,
        cost(m),
        payment,
    )
    s.update(block=block, timestamp=now)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--state", type=Path, default=Path("paper-10.json"))
    ap.add_argument("--capital", type=float, default=10)
    ap.add_argument("--pages", type=int, default=5)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--scan", action="store_true")
    a = ap.parse_args()
    if not math.isfinite(a.capital) or a.capital <= 0 or a.pages < 1:
        ap.error("positive capital and pages required")
    if a.scan:
        scan(a.pages, a.capital)
        return
    path = a.state
    while True:
        start = time.monotonic()
        try:
            if path.exists():
                s = json.loads(path.read_text())
                if s["status"] != "active":
                    print("Paper account stopped:", s["status"])
                    return
                tick(s)
            else:
                s = open_position(scan(a.pages, a.capital)[0], a.capital)
            lp = s["tokens"] * s["price"] + s["stable"]
            s["nav"] = lp + s["margin"]
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(json.dumps(s, indent=2, allow_nan=False))
            tmp.replace(path)
            report = {k: v for k, v in s.items() if k != "shares"}
            with open(str(path) + ".jsonl", "a") as log:
                print(json.dumps(report), file=log)
            print(
                datetime.now(timezone.utc).isoformat(),
                "PAPER",
                s["event"],
                s["pool"]["symbol"],
                f"block {s['block']} mark {s['price']} LP {lp:.2f} tokens {s['tokens']:.8f} "
                f"short {s['short']:.8f} margin {s['margin']:.2f} NAV {s['nav']:.2f}",
                flush=True,
            )
            if a.once or s["status"] != "active":
                return
        except Exception as e:
            if a.once:
                raise
            print("Paper cycle failed:", repr(e), flush=True)
        time.sleep(max(1, 60 - (time.monotonic() - start)))


if __name__ == "__main__":
    main()
