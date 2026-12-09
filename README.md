# Personal Investment Research

English · [简体中文](README.zh-CN.md)

**Can I test an investment idea before putting real money behind it?**

I wanted to know whether a simple buy-the-dip rule was worth automating for a small account. I tested it on historical US stock and ETF prices, allowed for trading costs and compared it with buying and holding.

**The result changed the project.** The fixed rule made money in 2 of 14 test quarters and trailed the hold benchmark in all 14. I put that rule aside and built a way to compare alternatives for one investment plan.

Today you can compare 60/40 stocks and bonds, cash, buying and holding stocks, and investing in stages. The example uses synthetic data. The current workflow still needs market-data and forward validation.

[**Download the 31-second demo** (MP4, 1 MB)](stock_research/docs/platform/media/plan-comparison-demo.mp4?raw=true) · [Read the evidence](#what-i-tested) · [Run one comparison](#try-it-locally)

![Four simulated plan outcomes with the 60/40 drawdown flagged at 24.45% against a 15% limit](stock_research/docs/platform/media/plan-comparison.png)

*The recording view shows results from the local Python program. The video has English and Chinese captions.*

## What changes when I shorten the plan?

The demo starts with £300 and adds £50 each month. Shortening the plan from 60 to 24 months takes total funding from £3,300 to £1,500. All four options receive the same amounts on the same dates within each run. In both synthetic runs 60/40 fell 24.45% from its peak after accounting for deposits and crossed the example’s 15% limit. That is the kind of trade-off I wanted to see before making a decision.

## What I tested

The original rule put in a buy order below the previous close, then used a profit target, a stop and a time limit. I evaluated it on 14 complete test quarters from 2023 Q2 to 2026 Q3. Each test followed an earlier training window. Fills were simulated, with assumptions for spreads, slippage and currency conversion.

| Historical result | Fixed rule |
| --- | ---: |
| Profitable test quarters | 2 of 14 |
| Median net return per quarter | −7.80% |
| Quarters ahead of the hold benchmark | 0 of 14 |

The hold benchmark invested a share of its starting cash based on the rule’s capital use in training. The median gap was −8.85 percentage points. This price-only study covers a limited set of instruments and includes some history examined during earlier work. Its results were enough for me to set aside automating this rule under the tested assumptions. [Historical findings and method](stock_research/research_v2/README.md#historical-findings) · [Data sources and coverage](stock_research/repro_data/DATA_SOURCES.md)

<details>
<summary>See the original research chart</summary>

![Historical test-quarter results, including net profit and loss, drawdown, capital use, trading frequency and a comparison with holding](stock_research/docs/platform/media/historical-walk-forward.png)

In the lower-left panel, the solid blue line is the fixed rule and the dotted green line is the hold benchmark sized by training-period capital use. This chart uses historical daily prices and simulated fills. [Chart source and attribution](stock_research/research_v2/README.md#historical-chart-provenance)

</details>

## Try it locally

From the repository root with Python 3.10 or newer, run the following command. The example works offline with the standard library.

```sh
python -B -m stock_research.platform compare-plan stock_research/docs/platform/examples/quarterly-balanced.json
```

To replay the video’s change, copy the [example plan](stock_research/docs/platform/examples/quarterly-balanced.json), change only `horizon_months` from `60` to `24`, and run the command on the copy. Add `--json` to inspect the full ledger. The plan screen checks which rules fit your inputs and produces a shortlist for research. [Plan fields and more examples](stock_research/docs/platform/README.md#reuse-with-a-different-plan)

## What the evidence can tell me

| Evidence | What it covers |
| --- | --- |
| Historical backtest | The original US buy-the-dip rule and its benchmarks, using historical prices and modeled fills and costs. [Methods and limits](stock_research/research_v2/README.md#historical-findings) |
| Synthetic demonstration | A fictional GBP plan and generated prices show how four options respond to the same cash flows. [Comparison method](stock_research/docs/platform/README.md#compare-a-plan-with-three-controls) |
| Software verification | Tests check the comparison, order timing, costs and ledger arithmetic. The historical export also has an independent ledger verifier. [Verification record](stock_research/docs/platform/development-record.md) |
| Research still to do | Verify historical GBP fund inputs and execution costs, then run a frozen forward simulation on new observations. [Draft protocol](stock_research/docs/platform/prospective-protocol.zh-CN.md) |

## My role and the AI contribution

I chose the investing question, set the research-only scope, asked for costs and fair benchmarks, and decided to keep the negative result and change direction. I used ChatGPT and Codex to help review sources, design checks, write the software and documentation, and verify results. [Development record](stock_research/docs/platform/development-record.md)

[Strategy research notes](stock_research/docs/platform/strategy-discovery.zh-CN.md) · [Reproduce the historical research workflow with synthetic inputs](stock_research/research_v2/README.md#reproduce-the-public-example) · [Release manifest](RELEASE_MANIFEST.json)

Personal account records, credentials and downloaded market-data files stay local. The repository includes generated examples. Project code and documentation use the [MIT License](LICENSE). The historical chart has its own [source attribution and license](stock_research/research_v2/README.md#historical-chart-provenance).
