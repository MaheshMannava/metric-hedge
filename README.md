![Metric Hedge — two sides of one trade. A little pixel cat balances a coin and a short under the moon.](art/cover.png)

https://maheshmannava16--lp.us-east.modal.run/

# Can a pool earn money if Bitcoin goes nowhere?

I’m Mahesh. I put **$1,000 of paper money** into a 24-hour experiment. I want to see how much a liquidity provider keeps after paying to stay out of the business of guessing Bitcoin’s price.

A pool on [Metric](https://app.metric.xyz/pools) gives people somewhere to swap tokens. In return, the pool can earn a little on each trade. The catch is that a trade also changes what the pool owns. Some minutes I end up holding more Bitcoin. Other minutes I end up holding less.

So I paired the pool with a simulated **short** on [Lighter](https://lighter.xyz). A short gains when Bitcoin falls and loses when it rises. When both sides hold the same number of coins, their price changes should roughly cancel out. The question is how much it costs to keep them matched.

[Performance](#three-hour-checkpoints) · [First observations](#the-first-21-minutes) · [How it works](#one-swap-at-a-time) · [Run it locally](#run-it-locally) · [What could go wrong](#where-the-model-can-break)

<!-- performance:start -->
## Three-hour checkpoints

Cumulative results for the $1,000 paper account. The clock started at 02:59 IST on December 30. Each row uses the last mark at or before that checkpoint.

| Hour | Mark (IST) | LP | Short | Funding | Costs | Net P&L | Rebalances |
|---:|:---|---:|---:|---:|---:|---:|---:|
| 3h | 05:58:14 | +1.0457 | -1.2616 | +0.0129 | -0.5732 | **-0.7762** | 75 |
| 6h | 08:59:00 | +2.7967 | -3.2715 | +0.0238 | -1.0333 | **-1.4843** | 147 |
| 9h | 11:58:46 | +4.5736 | -6.1532 | +0.0380 | -1.7950 | **-3.3366** | 253 |
| 12h | 14:58:31 | +4.1809 | -5.9707 | +0.0519 | -2.2491 | **-3.9870** | 326 |
| 15h | 17:58:31 | +3.8277 | -5.5030 | +0.0650 | -2.5659 | **-4.1762** | 373 |
| 18h | 20:58:31 | +5.1716 | -6.6352 | +0.0751 | -3.0873 | **-4.4758** | 433 |
| 21h | 23:58:17 | +2.8736 | -4.3792 | +0.0852 | -3.6135 | **-5.0339** | 504 |
| 24h | 02:59:02 | +4.3287 | -5.5762 | +0.0923 | -4.0551 | **-5.2103** | 561 |

**Account value at 24h — $994.7897** (-0.5210%). All amounts are in USD. Costs include modeled slippage.

Margin transfers for larger hedges — 4 ($61.63). Emergency top-ups — 0 ($0.00).

1,390 observations · 10 gaps over 90 seconds.
<!-- performance:end -->

## The first 21 minutes

The opening scan ranked four eligible pools from 50 candidates. A **cbBTC/USDC** pool on Base came first. Its annualized score looked good at **28.01%**. Then the pool’s inventory changed fast enough to trigger **nine** hedge adjustments in 22 observations.

```text
  dec 30   03:19:45 IST                  PAPER  /  00h 20m 39s

  pool inventory return                           +$0.073359
  short price movement                            −$0.161757
  funding                                          $0.000000
  hedge costs & withdrawal slippage                −$0.171004
  ──────────────────────────────────────────────────────────
  net change                                      −$0.259402
  account value                                  $999.740598

  09 rebalances    01 margin deposit    00 emergency top-ups
```

That’s an early snapshot from December 30, 2026. The full day was still running when I wrote it. Roughly ten cents of the cost came from opening the hedge. The one **$31.27** transfer moved money from the pool into margin, so it doesn’t count as a loss.

The interesting number here is **nine**. My ranking formula budgets for one round trip over a week. If the bot keeps adjusting this often, that assumption deserves another look. A short sample can expose a modeling problem even when it tells us very little about long-term returns.

## One swap at a time

Imagine the pool owns 0.010 BTC and the bot is short exactly that much. Someone buys a little BTC from the pool. Now the pool owns 0.009 BTC. The short is too large, so the bot buys back the difference.

![Illustrated example of a swap creating an 11.1% mismatch and a buyback restoring a zero gap.](art/check.png)

The bot compares **coin counts** every 60 seconds. A price move alone won't trigger a hedge adjustment if inventory is unchanged. It can still put the short under pressure.

| Step | Rule in the simulator |
| --- | --- |
| Find a pool | Scan five pages by TVL. Keep healthy, unpaused pools with supported token addresses, open deposits and a matching active perpetual. |
| Rank | Add seven-day LP markout APR at a five-minute horizon to annualized short funding from the previous 24 hours. Subtract estimated hedge costs. Weight funding and costs by the volatile share of the LP. |
| Open | Split the budget between a proportional slice of funded bins, short collateral and entry costs. At 2× leverage, a $100 short needs $50 of initial margin. |
| Observe | Read bin balances and share supplies at one onchain block. Check the sum against pool totals. Multiply each bin’s balances by the simulated ownership fraction. |
| Rebalance | Trade only when the absolute gap divided by the current LP token count exceeds 3%. Close a remaining short if inventory reaches zero. |
| Manage margin | A larger hedge can require more collateral. Separately, when an estimated 10% upward move could liquidate the short, sell part of the LP to replenish margin. Stop on a maintenance breach. |
| Finish | Mark the account at the last observation before the cutoff. Report the ending value, four P&L components, transfers and gaps over 90 seconds. No assumed exit fill. |

**Markout** estimates how a swap looks to the pool a few minutes later. **Funding** is a periodic payment between the two sides of a perpetual contract. Either one can be negative. The bot uses historical markout to choose a pool. It never adds projected APR to the account balance.

## A tiny second experiment · $10

How small can this trade get? At the time of the first run, [Lighter’s market data](https://mainnet.zklighter.elliot.ai/api/v1/orderBookDetails) listed a $10 minimum order value for BTC and ETH.

Even if the pool held only the volatile token, every dollar of it would require another 50 cents of margin. That gives us **$10 ÷ 1.5 ≈ $6.67** of matched exposure before costs. A pool holding stablecoins leaves even less.

The $10 page therefore holds cash. It checks live minimum quantities, order values and lot sizes, and flags changes for review. It never submits an order. The original monitor started after the main experiment and shares its cutoff.

## Run it locally

Use macOS or Linux with Python 3.10+ and internet access. The local experiment uses the standard library. No wallet, trading key or funded account is needed.

```sh
git clone https://github.com/MaheshMannava/metric-hedge.git
cd metric-hedge
python3 -m unittest -v
python3 run24.py
```

Once the opening scan finishes, open a second terminal in the same folder.

```sh
python3 dashboard.py
```

This starts a dashboard for your own run. It reads observations from disk. Closing the tab leaves the runner alone.

- **Scan only** with `python3 bot.py --scan --capital 1000`. The standalone CLI defaults to $10, which may return no eligible pool.
- **Pause and resume** with Ctrl+C and `python3 run24.py`. The 24-hour clock keeps running. Missed observations stay missing.
- **Read the ledger** in `paper.json.jsonl`. The latest position lives in `paper.json`, with rankings in `scan.json` and the running summary in `report.md`. Start a new experiment in a fresh folder.

<details>
<summary><b>Optional · run on Modal</b></summary>

Use a dedicated Modal workspace or choose a unique app name in `cloud.py`. The worker and read-only dashboard use a named Modal Dict to share a compressed checkpoint. Cloud compute may incur charges.

```sh
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install modal==1.7.0
python3 -m modal setup
python3 -m modal deploy cloud.py
python3 -m modal run cloud.py
```

The local entry point scans once and starts the deployed worker. The dashboard shares live paper performance and the latest 12 checks publicly. Only the private link printed in the terminal grants access to full history and downloads. Keep it out of screenshots, issues and commits. The worker stops at the cutoff. The deployed web function remains available until you stop the app.

</details>

## Where the model can break

- **Fills are approximate.** The simulation uses mark prices, reported taker fees and two basis points of assumed slippage per fill. Later adjustments can be smaller than exchange minimums. It doesn't walk the order book.
- **Transfers take time.** The model moves collateral instantly. Gas, bridge delays and withdrawal restrictions could matter most during a fast rally.
- **The two prices can diverge.** The model treats wrapped assets as equivalent to BTC or ETH and stablecoins as one dollar. It can miss a liquidation between checks.
- **The sample is narrow.** Supported pairs use WETH or cbBTC against USDC or USDT on Ethereum, or USDC on Base. The runner holds its initial selection. One day in one pool can't establish a durable return.

The experiment gives points and possible incentives a value of zero. The simplest check is whether **LP return + short P&L + funding − costs** equals the change in account value. The report checks that on every update.

---

Built with Python, [Metric pool data](https://api.metric.xyz/public/v1/stats/pools), public Ethereum and Base RPCs, and [Lighter market data](https://mainnet.zklighter.elliot.ai/api/v1/orderBookDetails).
