# Walk-forward research for a US equity discount-entry strategy

This offline Python project tests whether a long-only discount-entry rule has repeatable out-of-sample profitability after simulated trading costs. It consumes historical OHLCV files and writes research artifacts. All fills are simulated.

## Reproduce the public example

Run from the checkout directory containing `stock_research/`. Use Python 3.10 or later. This offline example generates inputs, runs the walk-forward study and verifies the resulting tables with the standard library.

```bash
python -m stock_research.research_v2.example_data --out .research-example-data
python -m stock_research.research_v2 --synthetic --bars .research-example-data/synthetic-daily.csv --calendar .research-example-data/synthetic-calendar.csv --market-symbol DEMOMKT --provenance .research-example-data/synthetic-provenance.json --out .research-example-results --no-charts
python -m stock_research.research_v2.verify_run .research-example-results
```

The generator records the seed, artificial sessions, and file digests. The synthetic fixture exercises the software. Use a new or empty result directory for each run. To generate figures, run `python -m pip install -r stock_research/research_v2/requirements-plots.txt`, then omit `--no-charts`. Install `tzdata` for the intraday example if your OS lacks the IANA time zone database. The intraday generator creates deterministic paths between the synthetic daily extrema.

```bash
python -m stock_research.research_v2.intraday_check --synthetic --interval 15 --bars .research-example-data/synthetic-15min.csv --calendar .research-example-data/synthetic-calendar.csv --out .research-example-intraday
```

## Architecture

```mermaid
flowchart LR
    A[Historical OHLCV and exchange calendar] --> B[Strict CSV validation and coverage audit]
    U[Historical cohort and as-traded turnover] --> C[Trailing universe screen]
    B --> C
    B --> D[Chronological training and test windows]
    C --> D
    D --> E[Training-only parameter selection]
    D --> F[Fixed primary policy and stress cases]
    E --> G[Cash-constrained execution and hold benchmarks]
    F --> G
    G --> H[Fold returns, coverage, trades and equity]
    G --> I[All symbol-by-parameter diagnostics]
    H --> J[CSV, run manifest and static figures]
    I --> J
```

## Data contract and sources

- Daily CSV columns are `symbol,date,open,high,low,close,volume`. Optional paired columns `raw_close,raw_volume` preserve as-traded USD turnover for the screen. Keep the OHLC and volume adjustment basis consistent. An intraday file adds `timestamp` as an offset-aware bar **start**. Declare `--interval 5` or `--interval 15` explicitly. Use regular-session bars on the same grid as the supplied calendar.
- The calendar lists ascending `date,open_et,close_et` rows with holiday closures and early closes handled before simulation. The universe CSV has `symbol,anchor_rank`. A positive pre-window rank identifies the primary historical cohort. For actual-market research supply an explicit historical cohort and source manifest.
- The dated public daily acquisition script queries the pinned DoltHub snapshot, ranks the late-2021 cohort, maps the documented FB-to-META rename, handles known splits, and writes missing dates and input hashes. The point-in-time filter uses historical information at each cutoff. The vendor snapshot can contain revisions and has no comprehensive security master, inactive listings history, merger consideration, or delisting cash flows. A fixed launch cohort also omits later IPOs. Documented survivorship limitations remain part of the inference. [DoltHub source](https://www.dolthub.com/repositories/post-no-preference/stocks) · [Acquisition and source audit](../repro_data/DATA_SOURCES.md)
- **Alpaca Basic** documents free account-authenticated US stock/ETF history since 2016 and allows historical SIP requests ending outside the newest 15 minutes. The bars endpoint supports both 5-minute and 15-minute aggregations. Historical feed coverage and split/identifier treatment must be reconciled after download. [Basic plan and limits](https://docs.alpaca.markets/us/v1.1/docs/about-market-data-api) · [Historical SIP access](https://docs.alpaca.markets/us/docs/market-data-faq) · [Bars schema](https://docs.alpaca.markets/us/reference/stockbars)
- **HF Data Library** documents free research-only, account-authenticated 1-minute IEX histories from March 2022. The source covers one venue, has ticker-level gaps and is subject to attribution, venue terms and academic-use restrictions. Treat a 5- or 15-minute aggregation as a venue-limited sensitivity dataset. [Dataset and timing](https://doi.org/10.5281/zenodo.19501604) · [HF Data Library terms](https://hfdatalibrary.com/pages/terms)
- **Databento** provides usage-priced historical aggregates and a documented request cost estimate. One-minute aggregates can be rolled up onto the exchange calendar. Confirm venue coverage and the exact cost for the selected dates and symbols. [Pricing](https://databento.com/pricing) · [Historical API](https://databento.com/docs/api-historical)
- **FirstRate Data** provides a small public intraday sample, suitable for validating parsing and bar-resolution sensitivity on matching dates. It does not establish multi-year intraday profitability. Public examples use generated data so they can be reproduced without vendor data redistribution. [Current sample catalog](https://firstratedata.com/free-intraday-data)

For the pinned daily study from the checkout root:

```bash
python -m stock_research.repro_data.dolthub_daily --output stock_research/.runtime/research_data
python -m stock_research.research_v2 --bars stock_research/.runtime/research_data/daily.csv --calendar stock_research/.runtime/research_data/sessions.csv --universe stock_research/.runtime/research_data/universe.csv --provenance stock_research/.runtime/research_data/daily.provenance.json --out stock_research/.runtime/walk-forward-v2 --no-charts
```

The optional `stock_research.repro_data.alpaca_intraday` downloader reads historical market data only. It takes data credentials from environment variables. Its generated CSV includes the regular-session clock and an interval-level coverage report. Treat an authenticated download and verification of the broad-universe venue coverage as a separate data acquisition step. [Downloader usage](../repro_data/DATA_SOURCES.md)

## Historical findings

The pinned daily study used 41,738 split-adjusted US stock and ETF bars across 34 symbols from January 2022 through November 2026. The 14 complete quarterly test folds ran from 2023 Q2 through 2026 Q3. The fixed rule finished below the hold benchmark in all 14 folds. The benchmark allocated capital using the strategy's utilization measured during training. The median net return difference was −8.85 percentage points. The results apply to the tested cohort and modeled fills. [Data provenance and coverage](../repro_data/DATA_SOURCES.md)

| Policy | Profitable quarters | Median quarterly net return |
| --- | ---: | ---: |
| Fixed rule | 2/14 | −7.80% |
| Training-selected parameters | 3/14 | −4.13% |
| Fixed rule with doubled spread, slippage and limit buffer | 1/14 | −9.34% |
| Fixed rule with opening-print entries only | 0/14 | −3.74% |

Each fold starts with $300 in simulated cash and uses price returns. The historical cohort is subject to survivorship and vendor revision risk. Fourteen missing symbol-sessions remain unfilled, and daily OHLC limits the ability to infer fill order. Part of the historical sample had already been inspected before this study. Treat these figures as historical evidence about this model. The full local report is in `.runtime/walk-forward-v2/findings.zh-CN.md` under `stock_research/`.

## Historical chart provenance

[Walk-forward results chart](../docs/platform/media/historical-walk-forward.png) is the project’s original aggregate figure from the pinned daily study. It charts the simulated portfolio-level results of the 14 completed test quarters. The tick for the incomplete 2026 Q4 test has no data points.

Personal Investment Research generated the figure with `research_v2.artifacts.plot_tables` from the verified local `oos.csv` export. Inputs are split-adjusted daily observations from the [DoltHub `post-no-preference/stocks` database](https://www.dolthub.com/repositories/post-no-preference/stocks) at `njs8j85h7atjqje4ldfu4c4lillpka3t`. The chart shows modeled quarterly results aggregated from those inputs. The database and this chart are shared under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). [Data processing and source audit](../repro_data/DATA_SOURCES.md)

The published PNG matches the local research figure byte for byte. Its SHA-256 is `c6325e3a8614bd12464bf7a4afa3499546d30771b2a6ed2abae4c49fc0abdefb`. The source export `oos.csv` has SHA-256 `94a30107f9a2c74c1b947c91176e5a72d76121669c0ff15ddb42d3efa1862a92`.

## Frozen research protocol

- **Eligibility.** At each quarterly cutoff use the preceding 60 scheduled sessions only, with at least 90% turnover and adjacent-return coverage. Require at least $25 million median daily dollar volume, annualized close-to-close volatility from 15% to 90%, and a round-trip cost proxy no more than 75 bps. Rank qualifying historical cohort members by modeled costs, then liquidity and symbol. Keep at most ten for the portfolio. Cost tiers use trailing turnover and are hypotheses about execution, with no historical quotes inferred from daily OHLC.
- **Validation.** Use the preceding 12 months as training and the subsequent 3 months as test, rolling quarterly with disjoint test folds. Start each subperiod and test flat. Restrict training selection to training observations. Preserve an incomplete terminal quarter and failed eligibility in the tables with status and unavailable returns. As-of screen metrics and selection decisions are exportable. SPY return and volatility label realized regimes for reporting only. The predecessor study previously exposed part of 2026 for eight original symbols. Chronological separation in this study supplies a historical test and should not be counted as a prospective experiment on untouched market data.
- **Policies.** Evaluate a fixed primary rule with a 2% entry discount, 3% target, 3% stop and five-session holding cap. Compare it with a training-selected policy from 16 fixed combinations using discounts 1.5% or 3%, targets and stops 2% or 4%, and holds of three or seven sessions. Eligible candidates need all training quarters resolved and at least 12 training closes. Selection maximizes median quarterly net return, breaks ties by median drawdown and fixed grid order, and holds cash if all candidates fail the gate. The fixed rule also runs with doubled spread, slippage and limit buffer, and with a timing stress requiring a through-limit opening print on daily bars or skipping the initial bar with intraday bars. The complete symbol-by-parameter fold table and descriptive heatmap are retained for inspection after evaluation.
- **Costs.** The base account scenario charges 15 bps FX per side where conversion is modeled. Full spread and each side's slippage are turnover-tier proxies of 6 and 5, 10 and 8, or 16 and 12 bps. Limit-buffer assumptions change the probability proxy for a fill. Marketable exits pay modeled execution friction and sale FX. Historical FX spot P&L, dividends, tax and many brokerage or venue details are outside this price-only simulation. [Trading 212 FX help](https://helpcentre.trading212.com/hc/en-us/articles/360018909758-What-is-the-FX-fee-Invest-Stocks-ISA)
- **Execution.** A session entry uses the prior scheduled session's completed close. A missing previous close blocks the signal. The day limit expires by the session end. A print must go through the modeled limit including friction and buffer for a full fill at that limit. There is no fill at mere touch. If stop and target can both occur inside an unresolved bar, the adverse path applies. A target inside an uncertain entry bar is suppressed. Stop gaps use the observable opening price less market friction. Money raised by exits in a bar cannot finance other entries within the same bar. Unobserved terminal exits are flagged and excluded from performance aggregates. OHLC cannot establish queue priority, fractional execution, partial fills, a venue's executable depth or within-bar event ordering.
- **Accounting.** Each strategy, benchmark and standalone single-symbol diagnostic starts at $300 USD-equivalent cash per test fold. Each strategy ticket commits $30, with one position per symbol. Cash, realized P&L and net liquidation equity are reconciled. Net return is `(ending net liquidation equity - starting cash) / starting cash`. Peak-to-trough drawdown uses close equity and the initial cash peak. Utilization is close committed entry budget divided by starting cash. A 252-session trade frequency is a rate based on completed trades and observed fold sessions. Folds reset to the same cash and are summarized across disjoint test windows with overlapping training histories.
- **Benchmarks.** All hold baselines use the same eligible universe, dates, $300 starting cash and market entry/exit frictions. The fixed-budget hold allocates the smaller of $30 and equal-weight cash per eligible symbol. The full-investment hold uses equal-weight cash. They coincide when the per-symbol cap does not bind. The training-occupancy hold commits a fraction fixed before the test by the primary strategy's session-weighted mean occupancy in eligible, resolved training subperiods, then equal-weights the invested portion. It matches an ex-ante allocation estimate. Realized time in market, ticker selection, intraday exposure and path risk still differ.

## Outputs

| File | Grain and use |
| --- | --- |
| `folds.csv`, `universe.csv` | Date boundaries, realized market tags and lagged eligibility with failed reasons |
| `training.csv`, `training_subperiods.csv` | Every training candidate, scores and quarter results |
| `oos.csv`, `equity.csv`, `trades.csv` | Portfolio policy × test fold returns, account marks and simulated closes |
| `diagnostics.csv`, `heatmap_values.csv` | Symbol × parameter × fold outcomes and descriptive median returns with denominators |
| `summary.csv`, `regimes.csv` | Across-fold performance and regime breakdown, including evaluable and failed counts |
| `parameter_heatmaps.*`, `walk_forward_metrics.*` | Static figures from the exported tables, in PNG and PDF |
| `run_manifest.json` | Input file digests, frozen protocol, table counts and figure names |

Zero is a measured outcome in an evaluable fold with no simulated fills. Missing values indicate unavailable evaluations. Heatmap coverage is shown separately. Folds are not independent statistical replications, and diagnostics across many parameter combinations are susceptible to selection bias. Use the fixed rule, fold consistency, cost stress and comparable holds as the evidence for repeatability. [Backtest overfitting research](https://escholarship.org/uc/item/4hn4t174)

## Tests and publication scope

```bash
python -m unittest stock_research.research_v2.test_simulator -v
python -m unittest stock_research.repro_data.test_preparation -v
python -m unittest discover -s stock_research/tests -p 'test_*v2.py' -v
```

Regression tests use fabricated prices to isolate leakage, screening dates, drawdown and ledger arithmetic, intrabar ambiguity, cash constraints and calendar gaps. The export verifier independently reconstructs returns, drawdown, capital utilization, trade frequency and benchmark denominators from the saved ledger and trades. Use the synthetic walkthrough as an end-to-end smoke test before sharing changes.

The public checkout includes the research code, data acquisition tools, tests, a generated example and the attributed historical chart. `.runtime/`, vendor samples, caches, local settings, account files and credential files stay local. Review vendor terms before copying market data into a public repository.
