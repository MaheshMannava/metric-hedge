"""Budget feasibility for a fully matched spot LP and isolated 2x short."""

import json
import math
import time
import bot

CAPITAL = 10.0


def check(m, capital=CAPITAL):
    mark = float(m["mark_price"])
    quote = float(m["min_quote_amount"])
    step = 10 ** (-int(m["supported_size_decimals"]))
    base = max(float(m["min_base_amount"]), quote / mark)
    order = math.ceil(base / step - 1e-10) * step * mark
    # Even a 100% volatile LP must pay spot plus half of notional as margin.
    return dict(
        mark=mark,
        minimum=quote,
        order=order,
        ceiling=capital / 1.5,
        blocked=order * (1.5 + bot.cost(m)) > capital,
    )


def observe():
    markets = bot.markets()
    return dict(
        timestamp=time.time(), markets={k: check(markets[k]) for k in ("BTC", "ETH")}
    )


def view(history, end):
    last = history[-1]
    blocked = all(m["blocked"] for m in last["markets"].values())
    status = "completed" if time.time() >= end else "blocked" if blocked else "review"
    return dict(
        budget=CAPITAL,
        nav=CAPITAL,
        net=0,
        lp=0,
        short=0,
        funding=0,
        fees=0,
        orders=0,
        rebalances=0,
        topups=0,
        start=history[0]["timestamp"],
        end=end,
        checks=len(history),
        status=status,
        now=time.time(),
        **last,
    )


def export(history, end, resource):
    v = view(history, end)
    if resource == "data":
        return json.dumps(v), "application/json"
    if resource == "ledger.jsonl":
        return "".join(
            json.dumps(dict(r, cash=CAPITAL, orders=0, net=0)) + "\n" for r in history
        ), "application/x-ndjson"
    if resource == "report.md":
        return (
            f"# $10 paper account · {v['status']}\n\n{len(history)} order-size checks. "
            "Cash and NAV $10.00. No LP or hedge opened.\n\n"
            "LP return, short P&L, funding, hedge costs and net P&L are all $0.00. "
            "Zero rebalances and margin top-ups.\n\n"
            "Maximum matched hedge at 2× before costs is $6.67.\n"
            + "".join(
                f"\n{k} minimum quote ${m['minimum']:.2f} at mark ${m['mark']:.2f}.\n"
                for k, m in v["markets"].items()
            )
        ), "text/plain"
    raise KeyError(resource)
