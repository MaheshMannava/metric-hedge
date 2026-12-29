"""Update only the marked section from completed, cumulative paper snapshots."""

import datetime as dt
import json
import math
import re
from pathlib import Path
import urllib.request

URL = "https://maheshmannava16--lp-checkpoints.us-east.modal.run/"
START = "<!-- performance:start -->"
END = "<!-- performance:end -->"


def table(data):
    start = data["start"]
    if int(start) != 1798579747:
        raise ValueError("Unexpected paper run")
    lines = [
        "## Three-hour checkpoints",
        "",
        "Cumulative results for the $1,000 paper account. The clock started at 02:59 IST on December 30. Each row uses the last mark at or before that checkpoint.",
        "",
    ]
    points = data["checkpoints"]
    if not points:
        return "\n".join(lines + ["The first checkpoint is at **05:59 IST**."])
    lines += [
        "| Hour | Mark (IST) | LP | Short | Funding | Costs | Net P&L | Rebalances |",
        "|---:|:---|---:|---:|---:|---:|---:|---:|",
    ]
    for index, point in enumerate(points, 1):
        hour = point["hour"]
        last = point["last"]
        if hour != index * 3 or hour > 24 or not start <= last <= start + hour * 3600:
            raise ValueError("Invalid checkpoint")
        text = point["report"]
        values = [
            float(v)
            for v in re.findall(r"^\| [^|]+ \| \**([+\-0-9.]+)\** \|$", text, re.M)
        ]
        lp, short, funding, cost, net, capital, nav = values
        if (
            capital != 1000
            or not all(map(math.isfinite, values))
            or abs(net + capital - nav) > 1e-5
            or abs(lp + short + funding + cost - net) > 1e-5
        ):
            raise ValueError("Inconsistent account totals")
        rebalances = int(re.search(r"(\d+) hedge rebalances", text)[1])
        moves = re.findall(
            r"(\d+) (?:transfers for larger hedges|near-liquidation top-ups) totaling \$([0-9.]+)",
            text,
        )
        (adds, deposited), (rescues, rescued) = moves
        checks, gaps = re.search(r"(\d+) observations, (\d+) gaps", text).groups()
        mark = dt.datetime.fromtimestamp(
            last, dt.timezone(dt.timedelta(hours=5, minutes=30))
        ).strftime("%H:%M:%S")
        flag = " †" if start + hour * 3600 - last > 90 else ""
        cells = [f"{v:+.4f}" if v else "0.0000" for v in values[:5]]
        cells[-1] = "**" + cells[-1] + "**"
        lines.append(
            f"| {hour}h | {mark}{flag} | " + " | ".join(cells) + f" | {rebalances} |"
        )
    lines += [
        "",
        f"**Account value at {hour}h — ${nav:,.4f}** ({net / capital:+.4%}). All amounts are in USD. Costs include modeled slippage.",
        "",
        f"Margin transfers for larger hedges — {int(adds)} (${float(deposited):,.2f}). Emergency top-ups — {int(rescues)} (${float(rescued):,.2f}).",
        "",
        f"{int(checks):,} observations · {int(gaps)} gaps over 90 seconds.",
    ]
    if any("†" in line for line in lines):
        lines.append(
            "† The last available mark was more than 90 seconds before this checkpoint."
        )
    return "\n".join(lines)


def main():
    path = Path("README.md")
    body = path.read_text()
    if body.count(START) != 1 or body.count(END) != 1:
        raise ValueError("README markers missing or duplicated")
    before, section = body.split(START)
    old, after = section.split(END)
    with urllib.request.urlopen(URL, timeout=60) as response:
        data = json.load(response)
    new = table(data)
    if old.count("h | ") > new.count("h | "):
        raise ValueError("Refusing to remove checkpoints")
    path.write_text(before + START + "\n" + new + "\n" + END + after)
    print("Checkpoints published:", len(data["checkpoints"]))


if __name__ == "__main__":
    main()
