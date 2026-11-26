"use strict";

const byId = (id) => document.getElementById(id);
const dash = "—";
const currency = new Intl.NumberFormat("zh-CN", { style: "currency", currency: "USD" });
const quantities = new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 8 });
const clock = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "medium" });
const modeLabels = { sample: "合成样例", market: "行情数据", csv: "本地历史数据" };
const opportunityLabels = {
  near_entry: "接近买入价",
  candidate: "候选价格",
  wait: "观察中",
  holding: "模拟持仓",
  stale: "报价过期",
  pending: "等待行情",
  unavailable: "行情不可用",
};
const sideLabels = { buy: "买入", sell: "卖出" };
const state = { results: [], selected: "", resultSignature: null, chartPoints: [], chartPlot: null };
let statusLoading = false;
let backtestLoading = false;
let backtestSubmitting = false;
let backtestRunning = false;
let previousBacktestRequest = 0;

function element(tag, label, className) {
  const item = document.createElement(tag);
  if (label !== undefined) item.textContent = label;
  if (className) item.className = className;
  return item;
}

function setText(id, label) {
  const item = byId(id);
  if (item.textContent !== label) item.textContent = label;
  return item;
}

function soundNumber(value) {
  return typeof value === "number" && Number.isFinite(value);
}

function usd(value) {
  return soundNumber(value) ? currency.format(value) : dash;
}

function signedUsd(value) {
  return soundNumber(value) && value > 0 ? `+${usd(value)}` : usd(value);
}

function percent(value, signed = false) {
  if (!soundNumber(value)) return dash;
  const prefix = signed && value > 0 ? "+" : "";
  return `${prefix}${value.toFixed(2)}%`;
}

function count(value) {
  return soundNumber(value) ? quantities.format(value) : dash;
}

function bps(value) {
  return soundNumber(value) ? `${count(value)} 基点（${percent(value / 100)}）` : dash;
}

function dateTime(value) {
  if (!value) return dash;
  const date = new Date(value);
  return Number.isFinite(date.valueOf()) ? clock.format(date) : dash;
}

function briefDate(value) {
  return typeof value === "string" && /^\d{4}-\d{2}-\d{2}/.test(value) ? value.slice(0, 10) : dash;
}

function dateRange(start, end) {
  return start && end ? `${briefDate(start)} 至 ${briefDate(end)}` : dash;
}

function signClass(value) {
  if (!soundNumber(value) || value === 0) return "";
  return value > 0 ? "positive" : "negative";
}

function setSigned(id, text, value) {
  const item = setText(id, text);
  item.classList.toggle("positive", signClass(value) === "positive");
  item.classList.toggle("negative", signClass(value) === "negative");
}

function formatInfo(value) {
  if (!value) return "";
  if (typeof value === "string" || typeof value === "number") return String(value);
  if (Array.isArray(value)) return value.map(formatInfo).filter(Boolean).join("；");
  const descriptive = value.message || value.detail || [value.name, value.delay, value.cost].filter(Boolean).join(" · ");
  if (descriptive) return descriptive;
  return Object.entries(value).map(([key, item]) => `${key} ${formatInfo(item)}`).join("；");
}

function statusBanner(mode, message, tone = mode) {
  setText("mode", modeLabels[mode] || (tone === "error" ? "连接中断" : "本地模拟")).dataset.tone = tone;
  byId("data-banner").dataset.tone = tone;
  setText("data-message", message);
}

function renderStatus(data) {
  const source = data.source || {};
  const monitoring = data.monitoring || {};
  if (data.mode === "sample") {
    statusBanner("sample", "当前使用合成样例。价格、回测表现和模拟成交均为演示数据。");
  } else if (data.mode === "csv") {
    statusBanner("csv", `当前使用本地历史数据。${formatInfo(source.intraday) || "盘中报价取决于配置。"}`);
  } else {
    const delay = formatInfo(source.delay);
    const updated = data.updated_at ? ` · 状态更新 ${dateTime(data.updated_at)}` : "";
    const marketError = formatInfo(monitoring.error);
    const detail = marketError ? ` · ${marketError}` : delay ? ` · 延迟 ${delay}` : "";
    statusBanner("market", `行情来源 ${formatInfo(source.name) || dash}${detail}${updated}`, marketError ? "error" : "market");
  }
  setText("source-name", formatInfo(source.name) || dash);
  setText("source-history", formatInfo(source.history) || dash);
  setText("source-intraday", formatInfo(source.intraday) || dash);
  setText("source-delay", formatInfo(source.delay) || dash);
  setText("source-price", formatInfo(source.cost) || dash);

  const costs = data.costs || {};
  setText("cost-fx", bps(costs.fx_bps));
  setText("cost-spread", bps(costs.spread_bps));
  setText("cost-slippage", bps(costs.slippage_bps));
  setText("cost-limit", bps(costs.limit_buffer_bps));
  setText("cost-note", formatInfo(costs.note) || "回测根据价格与设定缓冲估计限价成交。策略收益随成本假设和成交模型变化。");

  const monitorLabel = monitoring.active ? "运行中" : "已关闭";
  setText("monitor-status", monitoring.error ? "检查异常" : monitorLabel);
  setText("monitor-updated", monitoring.last_check ? `最近检查 ${dateTime(monitoring.last_check)}` : "等待首次检查");
  setText("monitor-frequency", soundNumber(monitoring.interval_seconds) ? `每 ${count(monitoring.interval_seconds)} 秒` : dash);
  setText("monitor-last", dateTime(monitoring.last_check));
  setText("monitor-next", dateTime(monitoring.next_check));
  const notifyChannel = formatInfo(monitoring.notification_channel);
  setText("monitor-notify", monitoring.notifications_enabled ? (notifyChannel || "已开启") : "未开启");
  const note = data.mode === "sample"
    ? "使用合成价格演示监控与账本。样例时钟和报价时间可与本机时间不同。"
    : "监控运行时会按配置读取行情并更新模拟账本。";
  setText("monitor-note", note);
  const problems = [monitoring.error, monitoring.last_notification_error].map(formatInfo).filter(Boolean);
  setText("monitor-error", problems.join("；")).hidden = problems.length === 0;
  renderOpportunities(data.opportunities || []);
  renderPaper(data.paper || {});
}

function addCells(row, cells) {
  for (const cell of cells) {
    row.append(cell instanceof HTMLElement ? cell : element("td", cell));
  }
}

function setTable(id, rows, columns, emptyMessage) {
  if (!rows.length) {
    const row = element("tr");
    const cell = element("td", emptyMessage, "empty");
    cell.colSpan = columns;
    row.append(cell);
    rows = [row];
  }
  byId(id).replaceChildren(...rows);
}

function renderPaper(paper) {
  const positions = paper.positions || [];
  const trades = paper.trades || [];
  setText("paper-equity", usd(paper.equity));
  setText("paper-start", soundNumber(paper.starting_cash) ? `初始资金 ${usd(paper.starting_cash)}` : "以美元计价");
  setSigned("paper-pnl", signedUsd(paper.pnl), paper.pnl);
  setText("paper-return", `收益率 ${percent(paper.return_pct, true)}`);
  setText("paper-cash", usd(paper.cash));
  setText("paper-count", `持仓 ${positions.length} 个标的`);
  const realized = soundNumber(paper.realized_pnl) ? ` 已实现模拟盈亏 ${signedUsd(paper.realized_pnl)}。` : "";
  setText("paper-description", `以美元计价的虚拟资金、持仓和成交记录。${realized}`);

  const positionRows = positions.map((position) => {
    const row = element("tr");
    addCells(row, [position.symbol, count(position.quantity), usd(position.entry), usd(position.price), element("td", signedUsd(position.pnl), signClass(position.pnl))]);
    return row;
  });
  setTable("position-table", positionRows, 5, "当前没有模拟持仓。");

  const sortedTrades = [...trades].sort((left, right) => (right.at || "").localeCompare(left.at || ""));
  const tradeRows = sortedTrades.map((trade) => {
    const row = element("tr");
    addCells(row, [dateTime(trade.at), trade.symbol, sideLabels[trade.side] || trade.side || dash, count(trade.quantity), usd(trade.price), formatInfo(trade.reason) || dash]);
    return row;
  });
  setTable("trade-table", tradeRows, 6, "暂无模拟成交。");
}

function renderOpportunities(opportunities) {
  setText("opportunity-count", `${opportunities.length} 个标的`);
  const cards = opportunities.map((opportunity) => {
    const card = element("article", undefined, "panel opportunity");
    const header = element("div", undefined, "panel-heading");
    const badge = element("span", opportunityLabels[opportunity.status] || "待检查", "opportunity-status");
    badge.dataset.status = opportunity.status || "pending";
    header.append(element("h3", opportunity.symbol), badge);

    const prices = element("dl", undefined, "details");
    const priceFields = [["最近有效报价", opportunity.price], ["候选买入价", opportunity.entry], ["目标止盈价", opportunity.target], ["风险退出价", opportunity.stop]];
    for (const [label, value] of priceFields) {
      const item = element("div");
      item.append(element("dt", label), element("dd", usd(value)));
      prices.append(item);
    }
    card.append(header, prices);
    if (opportunity.reason) card.append(element("p", formatInfo(opportunity.reason), "inline-note"));
    card.append(element("small", opportunity.quote_at ? `报价时间 ${dateTime(opportunity.quote_at)}` : "暂无报价时间", "quote-time"));
    return card;
  });
  byId("opportunity-grid").replaceChildren(...(cards.length ? cards : [element("p", "暂无观察池数据。", "empty")]));
}

function chooseSymbol(symbol) {
  state.selected = symbol;
  byId("curve-symbol").value = symbol;
  for (const row of byId("rank-table").rows) {
    row.dataset.selected = String(row.dataset.symbol === symbol);
    const button = row.querySelector("button");
    if (button) button.setAttribute("aria-pressed", row.dataset.selected);
  }
  renderCurve();
}

function setRankTable(results) {
  setText("rank-count", `${results.length} 个标的`);
  const rows = results.map((result) => {
    const row = element("tr");
    row.dataset.symbol = result.symbol;
    const cell = element("td");
    const symbol = element("button", result.symbol, "symbol-link");
    symbol.type = "button";
    symbol.setAttribute("aria-label", `查看 ${result.symbol} 的验证期净值`);
    symbol.addEventListener("click", () => chooseSymbol(result.symbol));
    cell.append(symbol);
    addCells(row, [
      cell,
      element("td", percent(result.return_pct, true), signClass(result.return_pct)),
      element("td", signedUsd(result.net_pnl), signClass(result.net_pnl)),
      percent(result.benchmark_pct, true),
      percent(result.max_drawdown_pct),
      count(result.trades),
      percent(result.win_rate_pct),
      percent(result.fill_rate_pct),
      count(result.missed_orders),
      percent(result.average_trade_pct, true),
      percent(result.train_return_pct, true),
    ]);
    return row;
  });
  setTable("rank-table", rows, 11, "暂无样本外结果。");
}

function setChartSelect(results) {
  const select = byId("curve-symbol");
  if (!results.length) {
    select.replaceChildren(element("option", dash));
    select.options[0].value = "";
    select.disabled = true;
    return;
  }
  const options = results.map(({ symbol }) => {
    const option = element("option", symbol);
    option.value = symbol;
    return option;
  });
  select.replaceChildren(...options);
  select.disabled = false;
}

function renderBacktest(data) {
  const sourceLabel = data.sample ? modeLabels.sample : formatInfo(data.source && data.source.name);
  const periods = [];
  if (sourceLabel) periods.push(sourceLabel);
  if (data.train_start && data.train_end) periods.push(`训练期 ${dateRange(data.train_start, data.train_end)}`);
  if (data.test_start && data.test_end) periods.push(`验证期 ${dateRange(data.test_start, data.test_end)}`);
  setText("backtest-periods", periods.join(" · ") || "按时间划分训练期与验证期。");
  const results = (data.results || []).filter((result) => result && result.symbol);
  results.sort((left, right) => (right.return_pct ?? -Infinity) - (left.return_pct ?? -Infinity) || left.symbol.localeCompare(right.symbol));
  const signature = JSON.stringify(results);
  if (signature !== state.resultSignature) {
    state.resultSignature = signature;
    state.results = results;
    setRankTable(results);
    setChartSelect(results);
    const symbol = results.some((result) => result.symbol === state.selected) ? state.selected : results[0]?.symbol || "";
    chooseSymbol(symbol);
  }

  backtestRunning = Boolean(data.running);
  setRunButton();
  const errors = formatInfo(data.errors);
  if (backtestRunning) {
    feedback(results.length ? "回测正在运行。表格显示上一次完成的结果。" : "回测正在运行，等待结果。", "neutral");
  } else if (errors) {
    feedback(errors, "error");
  } else if (data.updated_at) {
    feedback(`回测完成于 ${dateTime(data.updated_at)}`, "neutral");
  } else {
    feedback("", "neutral");
  }
}

function renderCurve() {
  const result = state.results.find((item) => item.symbol === state.selected);
  let note = "等待回测数据";
  if (result) {
    note = `${result.symbol} · 净收益 ${percent(result.return_pct, true)} · 持有基准 ${percent(result.benchmark_pct, true)}`;
    if (soundNumber(result.trade_budget)) note += ` · 固定单笔 ${usd(result.trade_budget)}`;
  }
  setText("chart-summary", note);

  const params = result && result.params;
  const chips = byId("chart-params");
  if (params) {
    const values = [
      ["买入折价", percent(params.discount_pct)],
      ["止盈", percent(params.take_profit_pct)],
      ["止损", percent(params.stop_loss_pct)],
      ["最长持仓", soundNumber(params.max_hold_sessions) ? `${count(params.max_hold_sessions)} 个交易日` : dash],
    ];
    chips.replaceChildren(...values.map(([name, value]) => element("span", `${name} ${value}`)));
  } else {
    chips.replaceChildren();
  }
  chips.hidden = !params;

  state.chartPoints = (result?.equity || [])
    .map(({ date, value, benchmark }) => ({ date: briefDate(date), time: Date.parse(date), value, benchmark }))
    .filter((point) => Number.isFinite(point.time) && soundNumber(point.value))
    .sort((left, right) => left.time - right.time);
  const canvas = byId("equity-curve");
  canvas.hidden = state.chartPoints.length === 0;
  byId("chart-empty").hidden = !canvas.hidden;
  byId("chart-legend").hidden = canvas.hidden;
  byId("legend-benchmark").hidden = !state.chartPoints.some((point) => soundNumber(point.benchmark));
  byId("chart-tooltip").hidden = true;
  if (state.chartPoints.length) {
    const first = state.chartPoints[0];
    const last = state.chartPoints.at(-1);
    const baseline = soundNumber(last.benchmark) ? `，持有基准期末净值 ${usd(last.benchmark)}` : "";
    canvas.setAttribute("aria-label", `${state.selected} 样本外策略净值，${first.date} ${usd(first.value)} 至 ${last.date} ${usd(last.value)}${baseline}`);
  }
  drawCurve();
}

function drawCurve(activePoint) {
  const points = state.chartPoints;
  const canvas = byId("equity-curve");
  const context = canvas.getContext("2d");
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (!points.length || !context || !width || !height) {
    state.chartPlot = null;
    return;
  }
  const density = Math.min(window.devicePixelRatio || 1, 2);
  const pixelsWide = Math.round(width * density);
  const pixelsHigh = Math.round(height * density);
  if (canvas.width !== pixelsWide || canvas.height !== pixelsHigh) {
    canvas.width = pixelsWide;
    canvas.height = pixelsHigh;
  }
  context.setTransform(density, 0, 0, density, 0, 0);
  context.clearRect(0, 0, width, height);
  context.font = "12px 'Segoe UI', sans-serif";
  const values = points.map((point) => point.value);
  const baseline = points.filter((point) => soundNumber(point.benchmark));
  for (const point of baseline) values.push(point.benchmark);
  let min = Math.min(...values);
  let max = Math.max(...values);
  const margin = Math.max((max - min) * .16, Math.abs(max) * .001, .01);
  min -= margin;
  max += margin;
  const left = Math.ceil(Math.max(context.measureText(usd(min)).width, context.measureText(usd(max)).width)) + 11;
  const right = width - 8;
  const top = 10;
  const bottom = height - 27;
  const elapsed = points.at(-1).time - points[0].time;
  const x = (point) => elapsed ? left + (point.time - points[0].time) / elapsed * (right - left) : (left + right) / 2;
  const y = (value) => bottom - (value - min) / (max - min) * (bottom - top);
  state.chartPlot = { x };

  context.lineWidth = 1;
  context.strokeStyle = "#dce3da";
  context.fillStyle = "#51645a";
  context.textAlign = "right";
  context.textBaseline = "middle";
  for (let index = 0; index <= 4; index += 1) {
    const value = min + ((max - min) * index) / 4;
    const line = y(value);
    context.beginPath();
    context.moveTo(left, line);
    context.lineTo(right, line);
    context.stroke();
    context.fillText(usd(value), left - 7, line);
  }

  const ticks = Math.min(points.length, width > 620 ? 5 : width > 370 ? 3 : 2);
  context.textBaseline = "top";
  for (let index = 0; index < ticks; index += 1) {
    const point = points[Math.round(index * (points.length - 1) / Math.max(ticks - 1, 1))];
    context.textAlign = index === 0 ? "left" : index === ticks - 1 ? "right" : "center";
    context.fillText(point.date, x(point), bottom + 8);
  }

  if (points.length > 1) {
    const shade = context.createLinearGradient(0, top, 0, bottom);
    shade.addColorStop(0, "#14604938");
    shade.addColorStop(1, "#14604905");
    context.fillStyle = shade;
    context.beginPath();
    context.moveTo(x(points[0]), bottom);
    for (const point of points) context.lineTo(x(point), y(point.value));
    context.lineTo(x(points.at(-1)), bottom);
    context.closePath();
    context.fill();

    if (baseline.length > 1) {
      context.strokeStyle = "#806a4a";
      context.lineWidth = 1.6;
      context.setLineDash([4, 4]);
      context.beginPath();
      context.moveTo(x(baseline[0]), y(baseline[0].benchmark));
      for (const point of baseline.slice(1)) context.lineTo(x(point), y(point.benchmark));
      context.stroke();
      context.setLineDash([]);
    }

    context.strokeStyle = "#14604a";
    context.lineWidth = 2.4;
    context.beginPath();
    context.moveTo(x(points[0]), y(points[0].value));
    for (const point of points.slice(1)) context.lineTo(x(point), y(point.value));
    context.stroke();
  }
  const cursor = activePoint || points.at(-1);
  if (activePoint) {
    context.strokeStyle = "#8da79b";
    context.lineWidth = 1;
    context.beginPath();
    context.moveTo(x(cursor), top);
    context.lineTo(x(cursor), bottom);
    context.stroke();
  }
  context.fillStyle = "#14604a";
  context.beginPath();
  context.arc(x(cursor), y(cursor.value), 3.5, 0, Math.PI * 2);
  context.fill();
}

function hoverCurve(event) {
  const plot = state.chartPlot;
  if (!plot) return;
  const canvas = byId("equity-curve");
  const cursorX = event.clientX - canvas.getBoundingClientRect().left;
  const point = state.chartPoints.reduce((closest, current) => Math.abs(plot.x(current) - cursorX) < Math.abs(plot.x(closest) - cursorX) ? current : closest);
  drawCurve(point);
  const baseline = soundNumber(point.benchmark) ? ` · 持有 ${usd(point.benchmark)}` : "";
  const tooltip = setText("chart-tooltip", `${point.date} · 策略 ${usd(point.value)}${baseline}`);
  tooltip.hidden = false;
  tooltip.style.left = `${Math.max(0, Math.min(plot.x(point) - tooltip.offsetWidth / 2, canvas.clientWidth - tooltip.offsetWidth))}px`;
}

function feedback(message, tone) {
  const note = setText("backtest-feedback", message);
  note.hidden = !message;
  note.dataset.tone = tone;
}

function setRunButton() {
  const item = setText("run-backtest", backtestRunning || backtestSubmitting ? "回测运行中…" : "重新运行回测");
  item.disabled = backtestRunning || backtestSubmitting;
}

async function readJson(path, options = {}) {
  const controller = new AbortController();
  const timeout = window.setTimeout(() => controller.abort(), 12000);
  try {
    const response = await fetch(path, { ...options, cache: "no-store", signal: controller.signal });
    const data = await response.json();
    if (!response.ok) throw new Error(formatInfo(data.error || data.message) || `HTTP ${response.status}`);
    if (!data || typeof data !== "object" || Array.isArray(data)) throw new Error("响应格式异常");
    return data;
  } finally {
    window.clearTimeout(timeout);
  }
}

async function refreshStatus() {
  if (statusLoading) return;
  statusLoading = true;
  try {
    renderStatus(await readJson("/api/status"));
  } catch {
    statusBanner("", "暂时无法读取本地服务。页面上的数据可能过期。", "error");
  } finally {
    statusLoading = false;
  }
}

async function refreshBacktest() {
  if (backtestLoading || backtestSubmitting) return;
  backtestLoading = true;
  previousBacktestRequest = Date.now();
  try {
    renderBacktest(await readJson("/api/backtest"));
  } catch {
    feedback("暂时无法读取回测结果。正在等待本地服务恢复。", "error");
    setRunButton();
  } finally {
    backtestLoading = false;
  }
}

async function launchBacktest() {
  if (backtestRunning || backtestSubmitting) return;
  backtestSubmitting = true;
  setRunButton();
  try {
    await readJson("/api/backtest", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    backtestRunning = true;
    feedback("回测已启动，等待结果。", "neutral");
  } catch (error) {
    feedback(`无法启动回测。${error.message}`, "error");
  } finally {
    backtestSubmitting = false;
    setRunButton();
  }
}

byId("curve-symbol").addEventListener("change", (event) => chooseSymbol(event.target.value));
byId("equity-curve").addEventListener("pointermove", hoverCurve);
byId("equity-curve").addEventListener("pointerleave", () => {
  byId("chart-tooltip").hidden = true;
  drawCurve();
});
byId("run-backtest").addEventListener("click", launchBacktest);
new ResizeObserver(() => drawCurve()).observe(byId("chart-box"));
refreshStatus();
refreshBacktest();
window.setInterval(refreshStatus, 15000);
window.setInterval(() => {
  if (backtestRunning || Date.now() - previousBacktestRequest >= 60000) refreshBacktest();
}, 2000);
