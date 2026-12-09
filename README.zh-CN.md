# 个人投资研究

[English](README.md) · 简体中文

**投入真金白银之前，我能先检验一下这个投资想法吗？**

我想知道，对小额账户来说，一条简单的「逢低买入」规则值不值得自动化。我用美股和 ETF 的历史价格做了回测，估算交易成本，并和买入持有比较。

**结果改变了项目方向。** 固定规则在 14 个测试季度中只盈利 2 季，每季都落后于持有基准。我把这条规则先放下，转而做一个工具，用同一份投资计划比较几种做法。

现在可以比较 60/40 股债组合、持有现金、买入并持有股票，以及分批投入。合成示例已经可以运行，当前流程还有待真实行情和前瞻验证。

[**下载 31 秒演示**（MP4，1 MB）](stock_research/docs/platform/media/plan-comparison-demo.mp4?raw=true) · [查看历史研究](#我实际检验了什么) · [在本地跑一次比较](#在本地试一试)

![四种方案的模拟结果，60/40 组合的回撤为 24.45%，超过示例设定的 15% 上限](stock_research/docs/platform/media/plan-comparison.png)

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

![历史测试季度的净盈亏、回撤、资金占用、交易频率及与持有基准的比较](stock_research/docs/platform/media/historical-walk-forward.png)

左下图的蓝色实线是固定规则，绿色点线是按训练期资金占用配置的持有基准。图表使用历史日线数据和模拟成交。 [图表来源与署名](stock_research/research_v2/README.md#historical-chart-provenance)

</details>

## 在本地试一试

用 Python 3.10 或以上版本，在项目根目录运行这条命令。示例只用标准库，可以离线运行。

```sh
python -B -m stock_research.platform compare-plan stock_research/docs/platform/examples/quarterly-balanced.json
```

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
