# AI-assisted Personal Investment Research Platform

This project provides a local, reproducible workflow for comparing investment research ideas against a reader's own constraints. It includes a versioned strategy catalog, an offline plan screen, and a GBP experiment that compares 60/40 rebalancing with three controls on a shared fictional market path. The catalog records published evidence and local experiment status separately.

## Run the first increment

Use Python 3.10+ from the directory containing `stock_research`.

```console
python -B -m stock_research.platform catalog
python -B -m stock_research.platform catalog --id balanced_rebalance
python -B -m stock_research.platform validate-catalog
python -B -m stock_research.platform demo-baselines
python -B -m unittest discover -s stock_research/tests -p "test_platform_*.py" -v
```

The small fixture uses invented GBP prices and explicitly modeled proportional costs. It illustrates reproducible cash-flow and account accounting. It is separate from market evidence and has no real instrument mapping. The historical discount-entry experiment remains available in the independent offline research package. [Existing validation README](../../research_v2/README.md)

## Reuse with a different plan

Run the same screen with two fictitious profiles. The quarterly example matches the 60/40 research draft on its stated structure. The annual example matches none of the current drafts. Each response includes the plan, per-strategy dispositions, reasons, evidence scope and the catalog digest. Copy either JSON file to your own local folder and change the fields to try your plan.

```console
python -B -m stock_research.platform screen-plan stock_research/docs/platform/examples/quarterly-balanced.json
python -B -m stock_research.platform screen-plan stock_research/docs/platform/examples/annual-narrow.json
```

| Field | Meaning |
| --- | --- |
| `schema_version`, `currency` | Use `1` and `GBP` with this prototype. |
| `initial_gbp`, `monthly_contribution_gbp` | Separate nonnegative start and monthly amounts. At least one must be positive. Decimal strings such as `"50.00"` preserve exact amounts. |
| `horizon_months` | Positive integer. The comparison uses 1–360 complete synthetic months. |
| `minimum_review_interval_months` | Shortest acceptable interval between scheduled strategy reviews. Use `1`, `3` or `12`. A value of `3` permits quarterly and less frequent rules. |
| `maximum_target_equity_pct` | Maximum strategy target equity weight between 0 and 100. Holdings may drift away from the target between reviews. |
| `allowed_asset_classes` | Use one or more of `global_equity`, `us_equity`, `ex_us_equity`, `developed_quality_equity` and `gbp_hedged_bond`. GBP cash is implicit. Each draft must be able to use all of its required classes. |
| `maximum_drawdown_pct` | Optional research tolerance between 0 and 100. The screen records it and reports that drawdown remains unevaluated. |

The screen evaluates review frequency, asset requirements and target equity weight. Broker funding limits, execution, evidence and real-market fit remain pending. A match adds the design to a research shortlist. Both empty and nonempty shortlists return the recommendation state `unavailable`. The CLI runs without a brokerage account, market feed or language-model service.

The same functions are callable from Python:

```python
from pathlib import Path
from stock_research.platform.catalog import load_catalog
from stock_research.platform.plan_screen import load_plan, screen_plan

catalog, digest = load_catalog()
plan = load_plan(Path("stock_research/docs/platform/examples/quarterly-balanced.json"))
report = screen_plan(plan, catalog, digest)
```

## Compare a plan with three controls

From the repository root, run the same experiment with a 60-month plan and a 24-month plan.

```console
python -B -m stock_research.platform compare-plan stock_research/docs/platform/examples/quarterly-balanced.json
python -B -m stock_research.platform compare-plan stock_research/docs/platform/examples/quarterly-short.json
```

| Example | Opening balance | Monthly contribution | Simulated horizon | Total available funds |
| --- | ---: | ---: | ---: | ---: |
| [Quarterly balanced](examples/quarterly-balanced.json) | £300 | £50 | 60 months | £3,300 |
| [Quarterly short](examples/quarterly-short.json) | £300 | £80 | 24 months | £2,220 |

The starting balance, contribution and horizon directly drive the experiment. Every account sees the same market path and first-of-month opening deposits, including the first month. Shortening a horizon truncates the same price path and leaves past orders unchanged. Both arms use the same synthetic weekday calendar. A plan that excludes the implemented strategy returns the screening reasons with an empty comparison.

| Policy | Simulation rule |
| --- | --- |
| 60/40 | Hold the stock and bond sleeves across quarters. Use opening deposits to repair underweights. At a scheduled quarter close, a drift of at least five percentage points triggers a review for the next common open. A terminal signal without an observed next open stays pending. |
| Cash | Keep all funded amounts as GBP cash with zero modeled interest. |
| Buy and hold | Buy the synthetic stock sleeve at the first open and invest later contributions when they arrive. |
| Staged DCA | Invest starting cash in six equal monthly installments while buying all new contributions when they arrive. Any installments beyond the horizon remain in cash. |

Quarterly is the review cadence for the 60/40 drift rule. Contribution purchases can occur monthly. Trades use synchronized opening prices, instantaneous model settlement and fractional sleeves. Positions can drift from their target weights. These are purposeful simulation assumptions. The example plan's drawdown threshold is shown beside the fixture's observed 60/40 drawdown. That check describes the invented path only.

The table shows funded capital, net terminal wealth, P&L, time-weighted return, close-to-close maximum drawdown, modeled trade costs and the separately estimated terminal exit cost. Net equity already reflects the exit estimate. Every policy uses the same cost assumption, defaulting to 10 basis points on each purchase or sale. The price path, cost parameters and results are synthetic, and market validation of this strategy remains open. Use `--json` for the complete ledgers, `--entry-cost-bps` and `--exit-cost-bps` to change friction, and the paired price generator to reproduce the input path.

```console
python -B -m stock_research.platform compare-plan stock_research/docs/platform/examples/quarterly-balanced.json --entry-cost-bps 20 --exit-cost-bps 20 --json
```

## Current and planned architecture

```mermaid
flowchart LR
  C[Catalog and evidence] --> CLI[Offline research CLI]
  A[User plan JSON] --> M[Structural strategy screen]
  C --> M
  M --> CLI
  S[Deterministic synthetic prices] --> B[60/40, cash, hold and staged DCA]
  M --> B
  B --> CLI
  H[Existing historical data pipeline] -.-> N[Audited total-return and execution inputs]
  N -.-> L[Continuous GBP portfolio simulator]
  C -.-> L
  L -.-> R[Exploratory reports and independent accounting checks]
  N -.-> F[Frozen prospective protocol]
  F -.-> P[Scheduled paper runs and append-only event log]
  R -.-> U[Read-only local web interface]
  P -.-> U
```

Solid arrows describe the implemented offline capabilities. Dashed arrows describe milestones. The portfolio ledger, instrument data, prospective protocol, and user interface each have a separate acceptance check.

## Research and development records

- [Strategy discovery and external evidence](strategy-discovery.zh-CN.md)
- [Product requirements and acceptance criteria](product-requirements.zh-CN.md)
- [Implementation order and architecture decisions](implementation-plan.zh-CN.md)
- [Prospective paper protocol draft](prospective-protocol.zh-CN.md)
- [Development history and AI attribution](development-record.md)

This research preview includes automated tests, source attribution and a file inventory. Screenshots are planned for the local interface milestone. The original project code is released under the MIT License. Market data remains subject to its provider's terms. The package includes synthetic examples and excludes vendor datasets and account information.

Build a local copy of the GitHub preview from the explicit source allowlist. The archive includes English and Simplified Chinese repository READMEs, the MIT license, and a manifest with the SHA-256 digest of each other file.

```console
python -B -m stock_research.platform.release_preview --out stock-research-preview.zip
```
