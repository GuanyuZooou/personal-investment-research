# 策略调研与首批复现范围

日期 2026-11-25。目标是降低个人研究的维护成本，并检验低频规则在小额资金和实际交易摩擦下是否值得继续观察。优先级按数据与执行可行性、证据适用范围和复现负担排列。历史收益不参与排序。

## 来源与证据分级

| 等级 | 含义 |
| --- | --- |
| E1 | 可查同行评审论文或可核对数据的跨市场原始研究。支持研究机制，适用范围以原研究为限。 |
| E2 | 有可追溯方法的作者研究或机构研究。移植到具体账户、产品和执行条件需要单独验证。 |
| E3 | 只有示例、二次摘要或有限证据。适合产生研究问题。 |

机构使用的 60/40 再平衡主要控制权重漂移。Faber 的 10 月均线研究以总收益序列和短期国债现金代理进行历史分析。AQR 的时序动量证据来自跨股票指数、债券、货币和商品的多空期货或远期研究。将其改为两只 UCITS 基金或单只 ETF 加现金会改变风险敞口和交易摩擦，需要作为独立假设评估。 [Vanguard 再平衡研究](https://corporate.vanguard.com/content/dam/corp/research/pdf/the_rebalancing_edge_optimizing_target_date_fund_rebalancing_through_threshold_based_strategies.pdf) · [Faber 作者原文](https://ssrn.com/abstract=962461) · [Moskowitz、Ooi 与 Pedersen 原文](https://pages.stern.nyu.edu/~lpederse/papers/TimeSeriesMomentum.pdf) · [AQR 原始研究数据](https://www.aqr.com/Insights/Datasets/Time-Series-momentum-Original-Paper-Data)

Quantpedia 用于发现资产类别动量规则，QuantConnect Strategy Library 用于对照日历和算法实现，原论文控制证据解释。同一规则出现在各平台只计为一组想法。LEAN 可作为独立验证参考，仓库为 Apache-2.0。QSTrader 的定期投资组合示例及 MIT 许可也适合核对。当前方案按公开规则自行实现，研究链接、代码许可和数据再分发权分别记录。 [Quantpedia 资产轮动](https://quantpedia.com/strategies/asset-class-momentum-rotational-system) · [QuantConnect 策略库](https://www.quantconnect.com/docs/v2/writing-algorithms/strategy-library) · [LEAN 许可](https://github.com/QuantConnect/Lean/blob/master/LICENSE) · [QSTrader 示例](https://github.com/mhallsmoore/qstrader/tree/master/examples) · [QSTrader 许可](https://github.com/mhallsmoore/qstrader/blob/master/LICENSE)

## 候选规则

以下参数是用于复现的草案，待逐项固化。资金采用 £300 虚拟样例，比例、金额、适用账户和风险预算由前瞻协议确认。`E1/E2` 表示机制证据，项目初始状态见策略目录。

| 优先级 | 候选 | 拟复现规则 | 证据、成本与失效风险 |
| --- | --- | --- | --- |
| P1 | 60/40 股债再平衡 | 全球股票及 GBP 对冲全球投资级债券。按 60/40 初始化。新资金先补低配。季度最后共同交易日收盘检查，任一袖套偏离目标至少 5 个百分点时，下个共同交易日模拟回目标权重。 | E2。用两只标的，预计低数据及维护负担。股票和债券可能同跌，卖出再平衡有价差、税费和最小金额摩擦。与同股债组合只靠新增资金修复漂移的政策配对比较。 [原始研究](https://corporate.vanguard.com/content/dam/corp/research/pdf/the_rebalancing_edge_optimizing_target_date_fund_rebalancing_through_threshold_based_strategies.pdf) |
| P2 | 全球股票 10 月均线 | 使用月末已公布的总收益观察值，含当月共 10 个。高于均线时持全球股票，等于或低于时留 GBP 现金。下一共同交易日模拟换仓，供数缺口时不生成换仓。 | E2，单袖套改编。单基金与现金，观察频率为月度。反复穿越会增加成本，遇到急跌后反弹可能滞后，现金收益假设会改变结果。 [作者研究](https://ssrn.com/abstract=962461) · [QuantConnect 实现参考](https://www.quantconnect.com/docs/v2/writing-algorithms/strategy-library) |
| P3 | 双动量的 GBP 长仓改编 | 固定美国股票及美国以外股票两袖套。以 13 个已完成月末观察值算 12 月 GBP 总收益。先比较美国股票和预先锁定的同期现金参考，若美国股票严格胜出，再持两只股票袖套中总收益较高者，平手持美国袖套。否则留现金。 | E2。原研究与本地改编的资产、现金参照不同。每月检查，单袖套可形成集中敞口。英国可用的美国以外基金及长跨度总收益待核对。 [Antonacci 原始研究](https://doi.org/10.2139/ssrn.2042750) |
| P4 | 全球股票加质量 ETF | 80% 全球宽基、20% 发达市场质量 ETF，年度观察和目标权重再平衡。与同资金、同现金流的全球宽基比较，并单列质量 ETF 与对应母指数的偏离。 | E1 仅限质量因子原研究。长期只做多、指数筛选和 UCITS 实际跟踪不同。最小金额、重叠持仓、费用差和长期落后风险待量化。 [QMJ 论文](https://doi.org/10.1007/s11142-018-9470-2) · [AQR 研究说明](https://www.aqr.com/Insights/Research/Working-paper/Quality-minus-Junk) · [MSCI 指数方法入口](https://www.msci.com/indexes/group/quality-indexes) |

首批实施顺序为股债再平衡、月末均线、双动量。质量 ETF 作为第四种候选，有产品总收益与母指数数据后再接入。双动量与均线都可能承担趋势敞口，比较时保留两者相关性并将主比较固定在一种规则上。横截面轮动、期货型时序动量、个股价值／低波因子目前留作研究储备。个股因子还需要时点财务报表、证券主表和退市资料。 [Jegadeesh 与 Titman 的多空相对强弱研究](https://doi.org/10.1111/j.1540-6261.1993.tb04702.x) · [Kenneth French 因子时间定义](https://mba.tuck.dartmouth.edu/pages/faculty/Ken.French/Data_Library/det_mom_factor.html) · [动量崩溃风险](https://www.nber.org/papers/w20439)

原版折价入场继续保留为负结果案例。固定策略在 14 个完整历史测试季度里仅 2 季盈利，并且 14 季均落后于按训练期资金占用配置的持有基准。完整中文报告保存在本地 `.runtime/walk-forward-v2/findings.zh-CN.md`。 [滚动回测的结果、局限与复现说明](../../research_v2/README.md#historical-findings)

## 现金与 Trading 212 落地核查

三项主对照是闲置现金、同一全球宽基买入持有、同一宽基定投。现金 0% 是零息基准场景。付息账户可做单独情景，SONIA 可用于带日期的研究参考。买入持有和定投接收相同日期、金额的外部现金流。对于首日已可用的一笔资金，另设按六期逐步投入的对照。该问题与以后每月工资到账就买入不同。 [英国央行 SONIA](https://www.bankofengland.co.uk/markets/sonia-benchmark/) · [Vanguard 定投原始研究](https://corporate.vanguard.com/content/dam/corp/research/pdf/cost_averaging_invest_now_or_temporarily_hold_your_cash.pdf)

| 项目 | 本轮查到的事实与仍需核对的项 |
| --- | --- |
| 研究代理 | 示例全球股基 VWRP，ISIN IE00BK5BQT80，LSE GBP 交易线。示例债基 VAGS，ISIN IE00BG47K971，LSE GBP 对冲累积份额。发行方提供历史 NAV 和交易价入口。VWRP 的 USD NAV 与 GBP 交易价需分开标注。两者是研究数据映射示例。 [VWRP 发行方](https://www.vanguard.co.uk/professional/product/etf/equity/9679/IE00BK5BQT80) · [VAGS 发行方](https://www.vanguard.co.uk/professional/product/etf/bond/9685/global-aggregate-bond-ucits-etf-hedged-accumulating) |
| 手动可执行性 | Trading 212 UK 文档说明多数 Invest 和 ISA 产品支持碎股。逐项核对账户可见性、ISIN、交易所、报价单位、订单类型、金额及最小股数。公开目录只证明公开展示。GBX 转 GBP 除以 100，GBP 报价与基金底层是否对冲独立。 [碎股说明](https://helpcentre.trading212.com/hc/en-us/articles/9511997937437-Can-I-trade-with-fractional-shares) · [VWRP 公开目录](https://www.trading212.com/trading-instruments/invest/VWRP.GB) · [VAGS 公开目录](https://www.trading212.com/trading-instruments/invest/VAGS.GB) |
| 币种与费用 | 官方页面列示实际换汇时收 0.15%。Invest 的币种选择、ISA 的主币种及 Pies 的规则各自核对。模型仅对实发生换汇扣费，另外计算点差、滑点和适用的税费。基金总收益序列中已反映的运作费不重复扣除。 [换汇费](https://helpcentre.trading212.com/hc/en-us/articles/360018909758-What-is-the-FX-fee-Invest-Stocks-ISA) · [Invest 币种](https://helpcentre.trading212.com/hc/en-us/articles/34159237080861-Can-I-choose-the-currency-in-which-to-buy-sell-assets-for-Invest-accounts) |
| 定投可行性 | Pies 和单产品定投适用条件分别核对。Pie 最低投入与最小分配比例有关，定投基准不假定每个模拟金额都能原样下单。监管披露处于 CCI 过渡期，账户实际可买性需要验证。 [Pies／AutoInvest](https://helpcentre.trading212.com/hc/en-us/articles/30661163244317-Pies-AutoInvest-Introduction) · [FCA 过渡规则](https://www.fca.org.uk/publications/policy-statements/ps25-20-supporting-informed-decision-making-final-rules-consumer-composite-investments) |

现有 Dolt 美国日线为拆股调整价格序列，用于旧策略复现和软件验证。股债、质量 ETF、现金和英镑风险比较需要相应的总收益、原始成交价、分派、FX 和日历资料。历史指数可作情景或机制对照，上市前指数段须标明。发行方的公开下载入口不等于已完成数据覆盖验证，也不自动授予再分发权限。 [现有数据审计](../../repro_data/DATA_SOURCES.md)

**首个数据核查。** 2026-11-25 的两个 Vanguard 公开价格页显示历史价格下载数量分别为 1,894 和 1,919 条。VWRP 公开表含 USD 净值和 GBP 市场收盘价，VAGS 含 GBP 净值和 GBP 市场收盘价。已核对近期日度收盘记录，完整下载文件的首末日期、空值和共同覆盖仍待核验。可见表格缺少开盘成交价、买卖报价、精确可见时间和完整分派账本。这些字段需要独立取证才可按协议启动组合回测。 [VWRP 价格页](https://www.vanguard.co.uk/professional/product/etf/equity/9679/IE00BK5BQT80) · [VAGS 价格页](https://www.vanguard.co.uk/professional/product/etf/bond/9685/global-aggregate-bond-ucits-etf-hedged-accumulating)
