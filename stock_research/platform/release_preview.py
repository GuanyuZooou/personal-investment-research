"""Build an offline GitHub preview from an explicit source-file allowlist."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo


PACKAGE = Path(__file__).resolve().parents[1]
COMPARISON_SCREENSHOT = "docs/platform/media/plan-comparison.png"
COMPARISON_VIDEO = "docs/platform/media/plan-comparison-demo.mp4"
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

QUICKSTART = """```console
python -B -m stock_research.platform validate-catalog
python -B -m stock_research.platform compare-plan stock_research/docs/platform/examples/quarterly-balanced.json
python -B -m stock_research.platform compare-plan stock_research/docs/platform/examples/quarterly-short.json
python -B -m stock_research.platform screen-plan stock_research/docs/platform/examples/annual-narrow.json
python -B -m unittest discover -s stock_research/tests -p "test_platform_*.py" -v
```"""

ROOT_README = f"""# Personal Investment Research Platform

English | [简体中文](README.zh-CN.md)

![Live CLI results in the recording view using synthetic GBP data](stock_research/{COMPARISON_SCREENSHOT})

[Watch the demo (about 30 seconds)](stock_research/{COMPARISON_VIDEO})

The recording view displays results from the local CLI. The demo has English and Simplified Chinese captions.

A local Python project for testing portfolio ideas against a GBP plan. The CLI screens a plan against a versioned strategy catalog. If the plan fits the implemented 60/40 equity-and-bond rule, it compares that rule with cash, broad-equity buy and hold, and staged dollar-cost averaging.

## Project origin

The project began by testing whether a US equity discount-entry rule was worth automating for small accounts. In the historical price-return backtest, the fixed rule was profitable in 2 of 14 complete test quarters and trailed a buy-and-hold benchmark sized to the strategy's training-period capital use in all 14. The project shifted to a plan-first workflow that compares explicit portfolio rules under the same cash flows and cost assumptions. [Historical study and reproducible example](stock_research/research_v2/README.md)

## Quickstart

Run these commands from the repository root with Python 3.10 or later. The examples use the standard library and run offline.

{QUICKSTART}

Copy an example plan and edit its starting budget, contributions, horizon, and risk limits. A structural match puts a strategy on a research shortlist. Add `--json` to a comparison command to inspect the full account ledgers, cash flows, modeled costs, and drawdown.

## Evidence and limitations

The 60/40 comparison uses a deterministic synthetic price path and modeled fills and costs. Its returns and drawdown describe that fixture. Market-data and prospective validation are pending.

## Project documentation

- [Plan fields, methods, and platform milestones](stock_research/docs/platform/README.md)
- [Strategy discovery and evidence](stock_research/docs/platform/strategy-discovery.zh-CN.md)
- [Legacy Windows paper dashboard](stock_research/README.md)
- [Development record and AI attribution](stock_research/docs/platform/development-record.md)

The [release manifest](RELEASE_MANIFEST.json) records the files and SHA-256 checksums. Private account records, credentials, and vendor datasets remain local. The project software and documentation are available under the [MIT License](LICENSE). Referenced third-party materials follow their source terms.
"""

ROOT_README_ZH = f"""# 个人投资研究平台

[English](README.md) | 简体中文

![录制视图展示命令行程序用合成英镑数据运行的结果](stock_research/{COMPARISON_SCREENSHOT})

[观看演示（约 30 秒）](stock_research/{COMPARISON_VIDEO})

录制视图展示本地命令行程序的运行结果，演示配有中英文字幕。

这是一个在本地运行的 Python 项目，用英镑投资计划检验组合策略。命令行先用有版本记录的策略目录筛选计划。计划符合已实现的 60/40 股债规则时，再把该规则与持有现金、宽基股票买入持有和分批定投比较。

## 项目缘起

项目起初研究小额账户的美股折价入场规则是否值得自动化。在历史价格收益回测的 14 个完整测试季度中，固定规则仅 2 季盈利，且每季都落后于按训练期资金占用配置的买入持有基准。项目由此改为先从投资计划出发，在相同现金流和费用假设下，比较规则明确的组合与基准。 [历史研究与可复现示例](stock_research/research_v2/README.md)

## 快速开始

使用 Python 3.10 或更新版本，在仓库根目录运行以下命令。示例使用 Python 标准库，可离线运行。

{QUICKSTART}

复制一份示例计划，修改初始资金、入金、研究期限和风险上限。通过条件筛选的策略进入研究候选列表。给比较命令加上 `--json`，即可查看完整账户账本、现金流、模拟成本和回撤。

## 证据与局限

60/40 比较使用可复现的合成价格路径、模拟成交和估算成本。收益和回撤只反映这一示例。真实行情和前瞻验证仍待开展。

## 项目文档

- [计划字段、比较方法和开发里程碑](stock_research/docs/platform/README.md)
- [策略调研与证据](stock_research/docs/platform/strategy-discovery.zh-CN.md)
- [旧版 Windows 模拟交易工作台](stock_research/README.md)
- [开发记录与 AI 贡献说明](stock_research/docs/platform/development-record.md)

[发布清单](RELEASE_MANIFEST.json)记录归档文件及其 SHA-256 校验值。账户资料、凭证和供应商行情数据保留在本地。项目软件及文档使用 [MIT 许可证](LICENSE)。引用的第三方材料遵循各自来源条款。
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
