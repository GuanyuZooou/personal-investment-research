# 个人投资研究平台

[English](README.md) | 简体中文

这是一个在本地运行的 Python 项目，用英镑投资计划检验组合策略。命令行先用有版本记录的策略目录筛选计划。计划符合已实现的 60/40 股债规则时，再把该规则与持有现金、宽基股票买入持有和分批定投比较。

## 快速开始

使用 Python 3.10 或更新版本，在仓库根目录运行以下命令。示例使用 Python 标准库，可离线运行。

```console
python -B -m stock_research.platform validate-catalog
python -B -m stock_research.platform compare-plan stock_research/docs/platform/examples/quarterly-balanced.json
python -B -m stock_research.platform compare-plan stock_research/docs/platform/examples/quarterly-short.json
python -B -m stock_research.platform screen-plan stock_research/docs/platform/examples/annual-narrow.json
python -B -m unittest discover -s stock_research/tests -p "test_platform_*.py" -v
```

复制一份示例计划，修改初始资金、入金、研究期限和风险上限。通过条件筛选的策略进入研究候选列表。给比较命令加上 `--json`，即可查看完整账户账本、现金流、模拟成本和回撤。

## 证据与局限

60/40 比较使用可复现的合成价格路径、模拟成交和估算成本。收益和回撤只反映这一示例。真实行情和前瞻验证仍待开展。

独立的美股折价入场研究采用历史价格收益。在 14 个完整测试季度中，固定规则有 2 季盈利，并在 14 季中均落后于按训练期资金占用配置的持有基准。研究说明记录了历史候选池、成交假设和替代规则。 [历史研究与可复现示例](stock_research/research_v2/README.md)

## 项目文档

- [计划字段、比较方法和开发里程碑](stock_research/docs/platform/README.md)
- [策略调研与证据](stock_research/docs/platform/strategy-discovery.zh-CN.md)
- [旧版 Windows 模拟交易工作台](stock_research/README.md)
- [开发记录与 AI 贡献说明](stock_research/docs/platform/development-record.md)

[发布清单](RELEASE_MANIFEST.json)记录归档文件及其 SHA-256 校验值。账户资料、凭证和供应商行情数据保留在本地。项目软件及文档使用 [MIT 许可证](LICENSE)。引用的第三方材料遵循各自来源条款。
