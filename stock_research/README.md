# 小额波段研究助手

后续投资研究平台的策略目录、产品需求及可复现示例见 [平台入口](docs/platform/README.md)。

在 Windows 本机回测美股小额波段策略、监控盘中候选价并记录虚拟成交。观察池为 **NVDA、GOOGL、AMD、TSM、AMZN、MSFT、SBUX、QQQ**。所有委托、持仓、资金和损益均在本地模拟。程序的数据接口仅读取 Alpaca 行情，不接入 Trading 212 账户或下单接口。

## 一键启动

1. 安装 Python 3.10 或以上。无需安装 Python 扩展包。
2. 双击 [start.cmd](start.cmd)，浏览器会打开 [本地工作台](http://127.0.0.1:8765)。首次启动会自动回测。默认用虚构日线和加速的报价场景，等待约半分钟可看到模拟信号或成交。
3. 关掉网页后，程序继续监控。电脑保持开机且不休眠即可。双击 [stop.cmd](stop.cmd) 停止后台。启动失败时查看 `.runtime/server-error.log`。

也可以从 `stock_research` 的上一级目录运行以下命令。用 `Ctrl+C` 停止前台服务。

```powershell
python -B -X utf8 -m stock_research
```

## 切换数据来源

从 `stock_research` 目录复制 `config.example.json` 为 `config.json`。改好后停止再启动。配置中省略的字段采用示例默认值。

| `mode` | 历史日线 | 盘中行情 |
| --- | --- | --- |
| `sample` | 合成数据 | 每 15 秒推进一次虚构报价场景，无需账户或网络 |
| `market` | Alpaca SIP 合并日线，美元、拆股复权、价格收益 | Alpaca IEX 最新买卖报价和事件时间，默认每 60 秒轮询 |
| `csv` | 本地导入的美元日线 | 仅历史回测 |

**Alpaca 行情。** 申请免费的 Alpaca Paper Trading 账户，在本机复制 `.env.example` 为 `.env`，填入 `APCA_API_KEY_ID` 和 `APCA_API_SECRET_KEY`，再把 `mode` 改为 `market`。Basic 档 $0/月。IEX 是单交易所的实时源，覆盖范围小于 SIP，轮询及报价更新速度会影响实际时效。历史 SIP 请求使用纽约前一日及更早的日线，避开 Basic 对最近 15 分钟的限制。盘中以最近一个常规交易日的 SIP 日线收盘字段为参考，用新鲜的 IEX 买卖报价中点触发模拟规则。页面会保留最近报价时间。行情断开、报价过期或重复时不会补造模拟成交。盘中交易日历覆盖 2026–2028 年及已公布的提前收盘日。 [Alpaca 行情套餐](https://docs.alpaca.markets/us/v1.1/docs/about-market-data-api) · [SIP 与 IEX](https://docs.alpaca.markets/us/docs/market-data-faq) · [Paper 账户](https://docs.alpaca.markets/us/docs/paper-trading) · [NYSE 日历](https://www.nyse.com/trade/hours-calendars)

**CSV。** 将 `mode` 改为 `csv`，`csv_path` 设为相对于本目录的路径或绝对路径。使用 UTF-8，列名为 `symbol,date,open,high,low,close`，可附上整数 `volume`。日期格式为 `YYYY-MM-DD`。每个标的每个交易日应有一行，四个价格统一为美元且用一致的拆股复权口径。用 `history_start` 和 `history_end` 显式指定分析区间，或者用 `lookback_years` 从结束日向前取默认五年。正式比较会将观察池对齐至共同日期窗口，有日期缺口的标的会列明并排除。每次回测只读取配置的单一数据源。

在上一级目录也可用 `python -B -X utf8 -m stock_research --csv "你的文件.csv"` 临时用指定的 CSV 开网页。加上 `--backtest-only` 可直接运行、保存和打印摘要。

**本机凭证。** 当前项目位于 Dropbox 目录。可把凭证文件放在同步目录之外，然后在 Windows 用户环境变量 `STOCK_RESEARCH_ENV_FILE` 填入该文件的绝对路径。也可直接设置相关 Windows 用户环境变量。Git 默认忽略 `.env`、个人配置与运行目录。Alpaca Paper 和 Pushover 用各自的凭证。

## 手机通知

在手机安装 Pushover，从个人账户复制 User Key，注册一个应用取得 API Token，在本机 `.env` 填 `PUSHOVER_USER_KEY` 和 `PUSHOVER_APP_TOKEN`。在 `market` 模式下设置 `notifications_enabled: true` 后重启。每个标的每个交易日的首笔模拟买入会尝试通知一次，消息包含参考报价、候选买价、止盈和止损触发价。应用报价受网络和轮询影响，通知失败可在页面查看。Pushover 个人手机端有 30 天试用，之后每平台一次性 $4.99。 [Pushover 价格](https://pushover.net/pricing) · [通知接口](https://pushover.net/api)

配置完成后，若要主动给自己发一条测试消息，可在项目上一级目录运行下列命令。

```powershell
python -B -X utf8 -m stock_research --test-notification
```

## 怎样读回测和模拟收益

- **搜索与样本外。** 每只标的搜索 320 组参数，上一交易日收盘折价 1–5%，止盈 2–5%，止损 2–5%，最长持仓 2、3、5 或 10 个交易日。按时间顺序默认前 70% 选参，要求训练期至少 8 笔平仓，再按训练期净收益等指标选出一组。后 30% 从空仓独立运行，按样本外净收益排名。样本外交割笔数少或跨度短时，收益排序更不稳定。用这些结果改变策略后，应另留一段新数据验证。
- **历史成交。** 报价穿过限价和费用、缓冲门槛后，模型才按限价记一笔全额模拟成交。当天不能成交的买单取消，触碰价位本身不足以判定成交。跳空止损按更差的开盘价并扣执行摩擦，日线无法判断先后时优先记录止损。盘中买入当日的最高价可早于成交，在此情况下不用于判定当日止盈。研究期结束按可用收盘价清仓，遇到末日不可成交则标记未平仓并估值。历史 OHLC 不含订单簿、排队、部分成交或逐笔事件。
- **费用。** 默认每次换汇 `fx_bps: 15`，完整买卖价差 `spread_bps: 4`、每边滑点 `slippage_bps: 5`、限价成交缓冲 `limit_buffer_bps: 5`，1 bp 等于 0.01%。限价成交把价差与滑点计入穿价门槛，市价退出把它们计入执行价。佣金按 £0 模型处理。Trading 212 英区官方说明列出的 0.15% 适用于发生换汇的 Invest/Stocks ISA 交易。若用 Invest 美元余额买卖美元资产，可将边际换汇成本设为 0 来比较，美元余额最初兑换仍有独立成本。程序以美元等值计算，不建模 GBP/USD 浮动、股息、税费及交易所小额征费。 [Trading 212 费用](https://helpcentre.trading212.com/hc/en-us/articles/11471996799517-What-are-the-fees-in-the-Invest-ISAs-and-SIPP) · [换汇费](https://helpcentre.trading212.com/hc/en-us/articles/360018909758-What-is-the-FX-fee-Invest-Stocks-ISA) · [Invest 交易币种](https://helpcentre.trading212.com/hc/en-us/articles/34159237080861-Can-I-choose-the-currency-in-which-to-buy-sell-assets-for-Invest-accounts)
- **两种收益口径。** 历史每只标的每笔默认使用固定 $30，净损益相加，不做复利。历史收益及曲线以 $30 为基数，并给出同窗口扣费的价格持有基准。盘中本地账本起始 $300，按现金和每笔 $30 约束模拟买入，每个标的最多一笔持仓及每日一次入场。持仓用最近一次可用报价估算退出价值，长时间无新数据时估值会滞后。
- **盘中规则。** 只在美东常规交易时段处理新报价。报价已跌到候选止损价或临近收盘时跳过新入场，达到持仓期限时按可观察报价尝试退出。IEX 单交易所报价、60 秒采样、实测价差及断网休眠都会造成模拟账本与日线回测差异。程序复查现有持仓的入场参考日线。如果日线缺失或复权价变动超过 1%，暂停该持仓的估值及模拟成交。股票拆并股需单独核对，程序没有自动调股功能。

已完成的全量网格、逐笔历史回测、每日权益及页面摘要可在 `.runtime/backtest-<mode>.json` 查看。模拟账本在 `.runtime/paper-<mode>.json`，同时保留每个标的最近 120 个有效盘中报价。切换模式时演示与行情账本互不影响。

## 首轮真实行情验证

使用 DoltHub `post-no-preference/stocks` 的 `njs8j85h7atjqje4ldfu4c4lillpka3t` 版本，共 5,816 根美元日线。每只标的有相同的 727 个交易日，已校验日期覆盖，并对 2024 年 NVDA 的 1 股拆 10 股事件统一复权。训练期为 2024-01-02 至 2026-01-09，后续 219 个交易日（2026-01-12 至 2026-11-23）用于样本外回测。旧版下载及复权记录留在本地 `.runtime/actual-history.provenance.json`。 [源数据集](https://www.dolthub.com/repositories/post-no-preference/stocks) · [后续数据获取与审计](repro_data/DATA_SOURCES.md)

| 标的 | 样本外净损益 | 样本外净收益／$30 | 同期持有基准 | 平仓笔数 | 模拟买单成交率 |
| --- | ---: | ---: | ---: | ---: | ---: |
| SBUX | +$7.51 | +25.04% | +19.79% | 9 | 5.33% |
| QQQ | −$1.81 | −6.05% | +4.16% | 5 | 2.66% |
| MSFT | −$5.24 | −17.48% | +2.87% | 6 | 3.17% |
| NVDA | −$6.14 | −20.47% | −10.31% | 18 | 11.32% |
| TSM | −$8.47 | −28.22% | +12.39% | 40 | 24.69% |
| AMD | −$10.46 | −34.86% | +124.41% | 37 | 21.26% |
| AMZN | −$12.20 | −40.68% | +3.06% | 33 | 28.95% |
| GOOGL | −$13.95 | −46.50% | −13.79% | 31 | 48.44% |

这段样本外区间只有 SBUX 的净损益为正，来自 9 笔模拟平仓，训练期净收益为 −5.27%。训练选中的参数为折价 3%、止盈 5%、止损 5%、最长 10 个交易日。在这里，成交率最高的是 GOOGL，样本外模型回撤也最大（48.35%）。这些是单一窗口里每只标的各自策略的结果。

已有本地旧版 CSV 时，可从上一级目录复现并保存结果。去掉 `--backtest-only` 可在本地网页打开这份历史数据。公开检出后可直接用上文的一键启动运行合成数据，或按独立的滚动研究说明生成输入并重跑验证。 [滚动研究复现说明](research_v2/README.md)

```powershell
python -B -X utf8 -m stock_research --csv stock_research/.runtime/actual-history.csv --backtest-only
```
