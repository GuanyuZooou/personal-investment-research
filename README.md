# Personal Investment Research Platform

English | [简体中文](README.zh-CN.md)

![Live CLI results in the recording view using synthetic GBP data](stock_research/docs/platform/media/plan-comparison.png)

[Watch the demo (about 30 seconds)](stock_research/docs/platform/media/plan-comparison-demo.mp4)

The recording view displays results from the local CLI. The demo has English and Simplified Chinese captions.

A local Python project for testing portfolio ideas against a GBP plan. The CLI screens a plan against a versioned strategy catalog. If the plan fits the implemented 60/40 equity-and-bond rule, it compares that rule with cash, broad-equity buy and hold, and staged dollar-cost averaging.

## Project origin

The project began by testing whether a US equity discount-entry rule was worth automating for small accounts. In the historical price-return backtest, the fixed rule was profitable in 2 of 14 complete test quarters and trailed a buy-and-hold benchmark sized to the strategy's training-period capital use in all 14. The project shifted to a plan-first workflow that compares explicit portfolio rules under the same cash flows and cost assumptions. [Historical study and reproducible example](stock_research/research_v2/README.md)

## Quickstart

Run these commands from the repository root with Python 3.10 or later. The examples use the standard library and run offline.

```console
python -B -m stock_research.platform validate-catalog
python -B -m stock_research.platform compare-plan stock_research/docs/platform/examples/quarterly-balanced.json
python -B -m stock_research.platform compare-plan stock_research/docs/platform/examples/quarterly-short.json
python -B -m stock_research.platform screen-plan stock_research/docs/platform/examples/annual-narrow.json
python -B -m unittest discover -s stock_research/tests -p "test_platform_*.py" -v
```

Copy an example plan and edit its starting budget, contributions, horizon, and risk limits. A structural match puts a strategy on a research shortlist. Add `--json` to a comparison command to inspect the full account ledgers, cash flows, modeled costs, and drawdown.

## Evidence and limitations

The 60/40 comparison uses a deterministic synthetic price path and modeled fills and costs. Its returns and drawdown describe that fixture. Market-data and prospective validation are pending.

## Project documentation

- [Plan fields, methods, and platform milestones](stock_research/docs/platform/README.md)
- [Strategy discovery and evidence](stock_research/docs/platform/strategy-discovery.zh-CN.md)
- [Legacy Windows paper dashboard](stock_research/README.md)
- [Development record and AI attribution](stock_research/docs/platform/development-record.md)

The [release manifest](RELEASE_MANIFEST.json) records the files and SHA-256 checksums. Private account records, credentials, and vendor datasets remain local. The project software and documentation are available under the [MIT License](LICENSE). Referenced third-party materials follow their source terms.
