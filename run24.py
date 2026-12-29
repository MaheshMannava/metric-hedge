"""Resume the existing paper ledger, stopping 24h after its opening mark."""

import fcntl
import json
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path

import bot

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "paper.json"
LOG = ROOT / "paper.json.jsonl"
REPORT = ROOT / "report.md"


def write(path, text):
    tmp = path.with_suffix(path.suffix + ".new")
    tmp.write_text(text)
    tmp.replace(path)


def stamp(t):
    return datetime.fromtimestamp(t, timezone(timedelta(hours=5, minutes=30))).strftime(
        "%Y-%m-%d %H:%M:%S IST"
    )


def summary(rows):
    first, last = rows[0], rows[-1]
    short = lp = moved = rescue = 0.0
    adjustments = rescues = hedges = 0
    gaps = []
    for a, b in zip(rows, rows[1:]):
        dt = b["timestamp"] - a["timestamp"]
        if dt <= 0 or b["pool"] != first["pool"]:
            raise ValueError("inconsistent paper history")
        if dt > 90:
            gaps.append(dt)
        pnl = a["short"] * (a["price"] - b["price"])
        short += pnl
        # Gross LP proceeds equal collateral received plus sale slippage.
        withdrawn = (
            b["margin"]
            - a["margin"]
            - pnl
            - (b["funding"] - a["funding"])
            + b["fees"]
            - a["fees"]
        )
        lp += (
            b["tokens"] * b["price"]
            + b["stable"]
            - a["tokens"] * a["price"]
            - a["stable"]
            + withdrawn
        )
        events = b["event"].split()
        hedges += int("HEDGE" in events)
        if "TOP_UP" in events:
            rescues += 1
            rescue += withdrawn * (1 - bot.SLIP)
        elif "MARGIN" in events:
            adjustments += 1
            moved += withdrawn * (1 - bot.SLIP)
        elif abs(withdrawn) > 1e-7:
            raise ValueError("unclassified margin movement")
    net = last["nav"] - first["capital"]
    if abs(lp + short + last["funding"] - last["fees"] - net) > 1e-6:
        raise ValueError("NAV mismatch")
    return f"""# Metric × Lighter · 24-hour paper account

{last["status"].upper()} · {last["pool"]["symbol"]} · chain {last["pool"]["chain"]} · {last["pool"]["address"]}

Opened {stamp(first["timestamp"])}  
Cutoff {stamp(first["timestamp"] + 86400)}  
Latest mark {stamp(last["timestamp"])}

| Component | USD |
|---|---:|
| LP return including inventory price changes | {lp:+.6f} |
| Short price P&L | {short:+.6f} |
| Funding | {last["funding"]:+.6f} |
| Hedge costs including LP sale slippage | {-last["fees"]:+.6f} |
| **Net P&L** | **{net:+.6f}** |
| Starting capital | {first["capital"]:.6f} |
| Marked NAV | {last["nav"]:.6f} |

Return {net / first["capital"]:+.4%}. The components reconcile to marked NAV. No assumed exit trade.

- {hedges} hedge rebalances excluding entry
- {adjustments + rescues} LP-to-margin transfers totaling ${moved + rescue:.4f} after slippage
- {adjustments} transfers for larger hedges totaling ${moved:.4f}
- {rescues} near-liquidation top-ups totaling ${rescue:.4f}
- {len(rows)} observations, {len(gaps)} gaps over 90 seconds, longest such gap {max(gaps, default=0):.0f} seconds

LP returns exclude transfers between the two legs. Costs are modeled. All positions and balances are simulated.
"""


def main():

    lock = (ROOT / ".run24.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if not STATE.exists():
        if LOG.exists() or "--report" in sys.argv:
            raise SystemExit("Missing state. Use a fresh directory for a new run.")
        ranked = bot.scan(5, 1000)
        state = bot.open_position(ranked[0], 1000)
        state["nav"] = (
            state["tokens"] * state["price"] + state["stable"] + state["margin"]
        )
        write(ROOT / "scan.json", json.dumps(ranked, allow_nan=False))
        write(STATE, json.dumps(state, allow_nan=False))
    LOG.touch(exist_ok=True)
    rows = [json.loads(line) for line in LOG.read_text().splitlines()]
    s = json.loads(STATE.read_text())
    if not rows or s["timestamp"] > rows[-1]["timestamp"]:
        row = {k: v for k, v in s.items() if k != "shares"}
        with LOG.open("a") as f:
            print(json.dumps(row), file=f)
        rows.append(row)
    if s["timestamp"] != rows[-1]["timestamp"]:
        raise ValueError("state behind log")
    end = rows[0]["timestamp"] + 86400
    rows[-1]["status"] = s["status"]
    write(REPORT, summary(rows))
    if "--report" in sys.argv:
        print(REPORT.read_text())
        return
    due = min(s["timestamp"] + 57, end - 6)
    while s["status"] == "active":
        time.sleep(max(0, min(due, end) - time.time()))
        now = time.time()
        if now >= end:
            s["status"] = "completed" if end - s["timestamp"] <= 90 else "incomplete"
            write(STATE, json.dumps(s, indent=2))
            rows[-1]["status"] = s["status"]
            write(REPORT, summary(rows))
            return
        try:
            import small

            check = small.observe()
            with (ROOT / "budget.jsonl").open("a") as f:
                print(json.dumps(check), file=f)
        except Exception as e:
            print("Order check failed", repr(e), flush=True)
        candidate = s.copy()
        try:
            bot.tick(candidate)
        except Exception as e:
            print(stamp(now), repr(e), flush=True)
            due = min(now + 15, end)
            continue
        if candidate["timestamp"] > end:
            due = end
            continue
        s = candidate
        s["nav"] = s["tokens"] * s["price"] + s["stable"] + s["margin"]
        row = {k: v for k, v in s.items() if k != "shares"}
        rows.append(row)
        report = summary(rows)
        write(STATE, json.dumps(s, indent=2, allow_nan=False))
        with LOG.open("a") as f:
            print(json.dumps(row), file=f)
        write(REPORT, report)
        print(stamp(s["timestamp"]), s["event"], s["nav"], flush=True)
        due = now + 60
        if due > end - 6:
            due = end - 6 if end - s["timestamp"] > 20 else end


if __name__ == "__main__":
    main()
