"""Build an offline GitHub preview from an explicit source-file allowlist."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo


PACKAGE = Path(__file__).resolve().parents[1]
COMPARISON_SCREENSHOT = "docs/platform/media/plan-comparison.png"
COMPARISON_VIDEO = "docs/platform/media/plan-comparison-demo.mp4"
HISTORICAL_CHART = "docs/platform/media/historical-walk-forward.png"
PUBLIC_FILES = (
    ".env.example",
    ".gitignore",
    "README.md",
    "__init__.py",
    "__main__.py",
    "config.example.json",
    "docs/platform/README.md",
    "docs/platform/development-record.md",
    "docs/platform/examples/annual-narrow.json",
    "docs/platform/examples/quarterly-balanced.json",
    "docs/platform/examples/quarterly-short.json",
    "docs/platform/implementation-plan.zh-CN.md",
    HISTORICAL_CHART,
    COMPARISON_VIDEO,
    COMPARISON_SCREENSHOT,
    "docs/platform/product-requirements.zh-CN.md",
    "docs/platform/prospective-protocol.zh-CN.md",
    "docs/platform/strategy-discovery.zh-CN.md",
    "engine.py",
    "launch.ps1",
    "market_data.py",
    "paper.py",
    "platform/__init__.py",
    "platform/__main__.py",
    "platform/balanced.py",
    "platform/baselines.py",
    "platform/catalog.py",
    "platform/compare_plan.py",
    "platform/plan_fixture.py",
    "platform/plan_screen.py",
    "platform/release_preview.py",
    "platform/strategies.json",
    "repro_data/DATA_SOURCES.md",
    "repro_data/__init__.py",
    "repro_data/alpaca_intraday.py",
    "repro_data/dolthub_daily.py",
    "repro_data/firstrate_sample.py",
    "repro_data/sessions.py",
    "repro_data/test_preparation.py",
    "research.py",
    "research_v2/README.md",
    "research_v2/__init__.py",
    "research_v2/__main__.py",
    "research_v2/artifacts.py",
    "research_v2/example_data.py",
    "research_v2/input.py",
    "research_v2/intraday_check.py",
    "research_v2/requirements-plots.txt",
    "research_v2/simulator.py",
    "research_v2/test_simulator.py",
    "research_v2/validation.py",
    "research_v2/verify_run.py",
    "settings.py",
    "start.cmd",
    "stop.cmd",
    "tests/test_engine.py",
    "tests/test_paper.py",
    "tests/test_platform_balanced.py",
    "tests/test_platform_baselines.py",
    "tests/test_platform_catalog.py",
    "tests/test_platform_compare_plan.py",
    "tests/test_platform_plan_fixture.py",
    "tests/test_platform_plan_screen.py",
    "tests/test_platform_release_preview.py",
    "tests/test_validation_v2.py",
    "web/app.js",
    "web/index.html",
    "web/style.css",
)

QUICKSTART = """```sh
python -B -m stock_research.platform compare-plan stock_research/docs/platform/examples/quarterly-balanced.json
```"""

ROOT_README = f"""# Personal Investment Research

English · [简体中文](README.zh-CN.md)

**Can I test an investment idea before putting real money behind it?**

I wanted to know whether a simple buy-the-dip rule was worth automating for a small account. I tested it on historical US stock and ETF prices, allowed for trading costs and compared it with buying and holding.

**The result changed the project.** The fixed rule made money in 2 of 14 test quarters and trailed the hold benchmark in all 14. I put that rule aside and built a way to compare alternatives for one investment plan.

Today you can compare 60/40 stocks and bonds, cash, buying and holding stocks, and investing in stages. The example uses synthetic data. The current workflow still needs market-data and forward validation.

[**Download the 31-second demo** (MP4, 1 MB)](stock_research/{COMPARISON_VIDEO}?raw=true) · [Read the evidence](#what-i-tested) · [Run one comparison](#try-it-locally)

![Four simulated plan outcomes with the 60/40 drawdown flagged at 24.45% against a 15% limit](stock_research/{COMPARISON_SCREENSHOT})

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

![Historical test-quarter results, including net profit and loss, drawdown, capital use, trading frequency and a comparison with holding](stock_research/{HISTORICAL_CHART})

In the lower-left panel, the solid blue line is the fixed rule and the dotted green line is the hold benchmark sized by training-period capital use. This chart uses historical daily prices and simulated fills. [Chart source and attribution](stock_research/research_v2/README.md#historical-chart-provenance)

</details>

## Try it locally

From the repository root with Python 3.10 or newer, run the following command. The example works offline with the standard library.

{QUICKSTART}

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
"""

ROOT_README_ZH = f"""# 个人投资研究

[English](README.md) · 简体中文

**投入真金白银之前，我能先检验一下这个投资想法吗？**

我想知道，对小额账户来说，一条简单的「逢低买入」规则值不值得自动化。我用美股和 ETF 的历史价格做了回测，估算交易成本，并和买入持有比较。

**结果改变了项目方向。** 固定规则在 14 个测试季度中只盈利 2 季，每季都落后于持有基准。我把这条规则先放下，转而做一个工具，用同一份投资计划比较几种做法。

现在可以比较 60/40 股债组合、持有现金、买入并持有股票，以及分批投入。合成示例已经可以运行，当前流程还有待真实行情和前瞻验证。

[**下载 31 秒演示**（MP4，1 MB）](stock_research/{COMPARISON_VIDEO}?raw=true) · [查看历史研究](#我实际检验了什么) · [在本地跑一次比较](#在本地试一试)

![四种方案的模拟结果，60/40 组合的回撤为 24.45%，超过示例设定的 15% 上限](stock_research/{COMPARISON_SCREENSHOT})

*画面展示本地 Python 程序的实际输出。视频配有中英文字幕。*

## 把计划缩短会怎样？

演示从 £300 起步，每月投入 £50。把期限从 60 个月改为 24 个月，总投入就从 £3,300 降到 £1,500。每次比较中，四种方案都在相同日期收到相同金额。把入金的影响扣除后，两次合成模拟里的 60/40 组合都曾从峰值下跌 24.45%，超过示例设定的 15% 上限。这就是我想在做决定前看清的取舍。

## 我实际检验了什么

原规则在前一交易日收盘价下方挂买单，设定止盈、止损和最长持有时间。我检验了 2023 年第二季度至 2026 年第三季度的 14 个完整测试季度，每个测试窗口都在相应的训练窗口之后。成交为模拟，模型估算了买卖价差、滑点和换汇成本。

| 历史回测结果 | 固定规则 |
| --- | ---: |
| 盈利季度 | 2 / 14 |
| 季度净收益率中位数 | −7.80% |
| 超过持有基准的季度 | 0 / 14 |

持有基准按规则在训练期占用资金的比例，投入同等比例的起始资金。固定规则落后基准的差距中位数为 8.85 个百分点。这项回测使用有限范围的证券价格，不含股息，也包含早期研究已查看过的部分行情。在这些条件下，结果让我决定暂缓这条规则的自动化。 [历史结果和方法](stock_research/research_v2/README.md#historical-findings) · [数据来源与覆盖范围](stock_research/repro_data/DATA_SOURCES.md)

<details>
<summary>查看原始研究图</summary>

![历史测试季度的净盈亏、回撤、资金占用、交易频率及与持有基准的比较](stock_research/{HISTORICAL_CHART})

左下图的蓝色实线是固定规则，绿色点线是按训练期资金占用配置的持有基准。图表使用历史日线数据和模拟成交。 [图表来源与署名](stock_research/research_v2/README.md#historical-chart-provenance)

</details>

## 在本地试一试

用 Python 3.10 或以上版本，在项目根目录运行这条命令。示例只用标准库，可以离线运行。

{QUICKSTART}

要重现视频里的变化，复制[示例计划](stock_research/docs/platform/examples/quarterly-balanced.json)，只把 `horizon_months` 从 `60` 改成 `24`，再对副本运行命令。加上 `--json` 可以查看完整账本。计划筛选会核对规则与输入条件，输出供进一步研究的候选。 [计划字段和更多示例](stock_research/docs/platform/README.md#reuse-with-a-different-plan)

## 四类证据分别说明什么

| 证据 | 范围 |
| --- | --- |
| 历史回测 | 原来的美股逢低买入规则和基准，采用历史价格以及模拟成交与成本。 [方法与局限](stock_research/research_v2/README.md#historical-findings) |
| 合成演示 | 用虚构的英镑计划和生成的价格，展示四种做法如何处理相同的入金。 [比较方法](stock_research/docs/platform/README.md#compare-a-plan-with-three-controls) |
| 软件验证 | 测试覆盖比较流程、成交时序、费用和账本计算。历史回测另有独立账本校验工具。 [验证记录](stock_research/docs/platform/development-record.md) |
| 待完成研究 | 核验英镑基金历史行情与执行成本，再锁定规则，用后续新观测做前瞻模拟。 [验证协议草案](stock_research/docs/platform/prospective-protocol.zh-CN.md) |

## 我做了什么，AI 帮了什么

我选定研究问题，把范围限定在研究和模拟，要求计入成本、设立公平的对照，并决定保留负面结果、改变项目方向。ChatGPT 和 Codex 帮我查阅来源、设计核查、编写工具与文档、复算结果。 [开发记录](stock_research/docs/platform/development-record.md)

[策略研究笔记](stock_research/docs/platform/strategy-discovery.zh-CN.md) · [用合成输入复现历史研究的计算流程](stock_research/research_v2/README.md#reproduce-the-public-example) · [发布清单](RELEASE_MANIFEST.json)

个人账户记录、凭证和下载的行情文件保存在本地。仓库提供生成的示例。项目代码与文档采用 [MIT 许可证](LICENSE)。历史图表有单独的[来源署名和许可证](stock_research/research_v2/README.md#historical-chart-provenance)。
"""

MIT_LICENSE = """MIT License

Copyright (c) 2026 GuanyuZooou

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""

ROOT_IGNORE = """__pycache__/
*.py[cod]
.venv/
.env
.env.*
!.env.example
config.json
.runtime/
.research-example-*/
*.zip
"""


def build_release_preview(output: Path) -> dict:
    """Write a new reproducible ZIP and return the manifest of its other members."""
    output = Path(output)
    if output.suffix.lower() != ".zip":
        raise ValueError("The preview output must have a .zip extension.")
    files = {
        ".gitignore": ROOT_IGNORE.encode("utf-8"),
        "LICENSE": MIT_LICENSE.encode("utf-8"),
        "README.md": ROOT_README.encode("utf-8"),
        "README.zh-CN.md": ROOT_README_ZH.encode("utf-8"),
    }
    for relative in PUBLIC_FILES:
        path = PACKAGE / relative
        if path.resolve(strict=True) != path or not path.is_file():
            raise ValueError(f"Preview source must be a regular file at its allowlisted path: {relative}")
        files[f"stock_research/{relative}"] = path.read_bytes()

    manifest = {
        "schema_version": 1,
        "file_count": len(files),
        "files": [
            {"path": name, "sha256": sha256(payload).hexdigest(), "bytes": len(payload)}
            for name, payload in sorted(files.items())
        ],
    }
    files["RELEASE_MANIFEST.json"] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "x", compression=ZIP_STORED) as archive:
        for name, payload in sorted(files.items()):
            member = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            archive.writestr(member, payload)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="Path to a new .zip archive")
    arguments = parser.parse_args()
    try:
        manifest = build_release_preview(arguments.out)
    except (OSError, ValueError) as error:
        parser.exit(2, f"{parser.prog}: {error}\n")
    print(json.dumps({"archive": str(arguments.out), "hashed_files": manifest["file_count"]}))


if __name__ == "__main__":
    main()
