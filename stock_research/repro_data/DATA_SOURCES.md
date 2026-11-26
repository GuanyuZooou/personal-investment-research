# Market data sources and coverage

## Daily research data

The historical daily analysis uses the public DoltHub `post-no-preference/stocks` database pinned to commit `njs8j85h7atjqje4ldfu4c4lillpka3t`. The source database identifies its data license as CC BY-SA 4.0. Exported CSVs and request caches remain local. The repository's shareable example uses generated data. [DoltHub dataset](https://www.dolthub.com/repositories/post-no-preference/stocks) · [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/)

```powershell
python -B -m stock_research.repro_data.dolthub_daily --workers 8
```

This produces `daily.csv`, `sessions.csv`, `universe.csv`, `missing_daily.csv`, `splits.csv`, `price_move_audit.csv`, and `daily.provenance.json` under `stock_research/.runtime/research_data`. Monthly queries use the read-only v2 endpoint and an explicit SQL `AS OF` pin. The compatibility endpoint uses the same pin. Successful responses are cached by exact SQL hash. To download another supported date window, pass `--start` and `--end`. [DoltHub read-only API](https://www.dolthub.com/docs/products/dolthub/api/v2/database/)

- The 2022-01-03–2026-11-23 export contains **41,738 bars**, **34 instrument identifiers**, and **1,228 exchange sessions**. The 14 missing symbol-session keys were re-queried individually at the pinned revision. All occur in 2022, including two SPY rows and two rows at the FB–META transition. Missing bars are represented by absence and listed explicitly.
- The expanded export reconciles all five OHLCV fields against all 5,816 rows from the original eight-symbol export. Session counts by year are 251, 250, 252, 250 and 225 through 2026-11-23. File hashes and the observed-plus-missing coverage identity were verified.
- The 32-name cohort uses only provider-reported close and volume from 2021-12-27 through 2021-12-31. Dollar turnover is the mean of raw close × raw volume across those five sessions, requiring raw price ≥ $5 and positive volume in every session. SPY is the first-ranked historical cohort member. TSM and SBUX were added as explicitly marked legacy names. The roster includes equities, ADRs and listed funds. It provides a fixed historical cohort with vendor and selection limitations. It does not capture post-anchor entrants, marketwide identity histories or delisting proceeds.
- Provider data retained bars for the subsequently delisted `TWTR` on October 26–27, 2022 and `ATVI` on October 11–12, 2023. Neither name was in the cohort. These examples demonstrate retention of some delisted series. They leave broader survivorship uncertainty and delisting return assumptions unresolved. [NYSE suspension notice for Twitter](https://www.sec.gov/Archives/edgar/data/876661/000087666122000890/ruleprovisionnotice.htm) · [Activision Blizzard 8-K](https://www.sec.gov/Archives/edgar/data/718877/000110465923108985/tm2328253d1_8k.htm)
- `source_symbol` records the provider ticker. The dated FB-to-META link refers to the same Class A common stock effective June 9, 2022. Two missing transition sessions remain as gaps. [Nasdaq corporate actions notice](https://www.nasdaqtrader.com/TraderNews.aspx?id=ECA2022-125)
- The provider reports duplicate split records for AMZN and both Alphabet share classes. SEC filings confirm the dates for split-adjusted trading. The three unused vendor records remain in `splits.csv`. Eight trading-effective records were applied. OHLC is split-adjusted and `raw_close × raw_volume` remains available for the liquidity screen. The export is price-return data and excludes dividends and delisting cashflows. [Amazon 8-K](https://www.sec.gov/Archives/edgar/data/1018724/000110465922065872/tm2215904d1_8k.htm) · [Alphabet 8-K](https://www.sec.gov/Archives/edgar/data/1652044/000119312522167375/d294315d8k.htm)
- The close-to-close audit retains all split dates and all adjusted absolute moves above the 35% flag threshold. The largest flagged move is Moderna's **+176.97%** on August 19, 2026, from $62.96 to $174.38. Independent historical prices and an SEC filing corroborate the move. No extreme bar was excluded for its return. [Historical prices](https://nz.finance.yahoo.com/quote/MRNA/history/) · [SEC filing](https://www.sec.gov/Archives/edgar/data/1527753/000119312526471000/d126024d425.htm)

## Intraday sources

| Source | Cost and depth | Use and limitations |
| --- | --- | --- |
| [Alpaca Basic and historical stock data](https://docs.alpaca.markets/us/docs/about-market-data-api) · [Feed FAQ](https://docs.alpaca.markets/us/docs/market-data-faq) | $0 per month. U.S. equity history since 2016. Historical SIP requests must exclude the most recent 15 minutes on Basic. | Supports 5- and 15-minute trade OHLCV with local API credentials. A multi-year authenticated download was not run. |
| [Massive pricing](https://massive.com/pricing?product=stocks) · [SIP minute files](https://massive.com/docs/flat-files/stocks/minute-aggregates) | Basic $0 per month with two years published history. Starter $29 per month with five years published history and SIP minute flat files. | Paid option for a longer consolidated minute-bar study. Neither plan was downloaded here. |
| [FirstRate Data public samples](https://firstratedata.com/free-intraday-data) · [License](https://firstratedata.com/about/license) | $0 for a rotating public sample, without an account. | Nine instruments × ten complete regular sessions from November 9–20, 2026. The vendor catalog displayed older dates. Actual ZIP timestamps determined coverage. Keep normalized copies private. |

Run from the parent of `stock_research` after setting local Alpaca Paper data credentials.

```powershell
python -B -m stock_research.repro_data.alpaca_intraday --start 2022-01-03 --end 2026-11-23 --minutes 5 --symbols AAPL AMD AMZN NVDA QQQ SPY
```

This only requests historical bars at `data.alpaca.markets`. Output includes per-session coverage, a calendar, and file hashes. Use a separate output directory for each date request whose calendar differs. Dates and API data terms still apply. [Alpaca historical bars](https://docs.alpaca.markets/us/reference/stockbars)

For the FirstRate audit, archive ZIP sizes and hashes, coverage, and exact timestamp convention are in the local manifest. The same 1-minute input produces 5-minute bars, 15-minute bars, and a regular-session daily comparator. The pipeline requires all component minutes per symbol-session, with no forward fill of absent trades. The sample supports a resolution check. It provides no inference about multi-year intraday performance or executable fills.

Across the 90 overlapping symbol-sessions, the median absolute FirstRate RTH close difference from the DoltHub daily close is 1.86 basis points and the median absolute volume difference is 37.45%. The resolution comparison uses the same FirstRate minutes for all three bar widths to control for vendor and session definitions.

```powershell
python -B -m stock_research.repro_data.firstrate_sample --start 2026-11-09 --end 2026-11-20
```

This command is reproducible with the locally cached ZIPs in `.runtime/research_data/intraday-sample`. A fresh download may contain a different sample window.

## Source preparation tests

```powershell
python -B -m unittest stock_research.repro_data.test_preparation -v
```

The test fixtures cover duplicate split records, date-scoped ticker identity, exceptional closures, early closes, Eastern-to-UTC offsets, and pagination of historical SIP responses without a network request.
