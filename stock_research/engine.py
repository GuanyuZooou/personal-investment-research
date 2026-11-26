"""Deterministic, long-only daily-bar research with a locked holdout."""

from dataclasses import asdict, dataclass
from datetime import date, datetime
from itertools import product
from math import isfinite


@dataclass(frozen=True)
class Bar:
    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int | None = None


@dataclass(frozen=True)
class Costs:
    """Basis points. Spread is full width and other rates are per side."""

    fx_bps: float = 15.0
    spread_bps: float = 4.0
    slippage_bps: float = 5.0
    limit_buffer_bps: float = 5.0

    def __post_init__(self):
        if any(not isfinite(rate) or not 0 <= rate < 10_000 for rate in asdict(self).values()):
            raise ValueError("Cost assumptions must be finite and in [0, 10000) basis points.")
        if self.execution_rate + self.buffer_rate >= 1:
            raise ValueError("Execution friction and limit buffer must sum to less than 100%.")

    @property
    def execution_rate(self):
        return (self.spread_bps / 2 + self.slippage_bps) / 10_000

    @property
    def buffer_rate(self):
        return self.limit_buffer_bps / 10_000

    @property
    def fx_rate(self):
        return self.fx_bps / 10_000


@dataclass(frozen=True)
class Params:
    """Discount, target and stop are in percentage points."""

    discount_pct: float
    take_profit_pct: float
    stop_loss_pct: float
    max_hold_sessions: int

    def __post_init__(self):
        if not 0 < self.discount_pct < 100 or not 0 < self.stop_loss_pct < 100:
            raise ValueError("Discount and stop percentages must be between 0 and 100.")
        if not isfinite(self.take_profit_pct) or self.take_profit_pct <= 0:
            raise ValueError("Take-profit percentage must be finite and positive.")
        if type(self.max_hold_sessions) is not int or self.max_hold_sessions < 1:
            raise ValueError("Holding sessions must be a positive integer.")


PARAMETER_GRID = tuple(
    Params(*values)
    for values in product((1, 2, 3, 4, 5), (2, 3, 4, 5), (2, 3, 4, 5), (2, 3, 5, 10))
)


def order_levels(previous_close, params):
    """Return next-session entry limit, profit limit, and stop trigger."""
    buy_limit = previous_close * (1 - params.discount_pct / 100)
    target_limit = buy_limit * (1 + params.take_profit_pct / 100)
    stop_trigger = buy_limit * (1 - params.stop_loss_pct / 100)
    return buy_limit, target_limit, stop_trigger


def buy_limit_fill(reference_price, limit, costs):
    """Model a complete buy fill once the price clears the limit and buffer."""
    friction_price = reference_price * (1 + costs.execution_rate)
    return limit if friction_price <= limit * (1 - costs.buffer_rate) else None


def sell_limit_fill(reference_price, limit, costs):
    """Model a complete sell fill once the price clears the limit and buffer."""
    friction_price = reference_price * (1 - costs.execution_rate)
    return limit if friction_price >= limit * (1 + costs.buffer_rate) else None


def market_sell_price(reference_price, costs):
    return reference_price * (1 - costs.execution_rate)


def position_quantity(trade_budget, buy_price, costs):
    return trade_budget / (buy_price * (1 + costs.fx_rate))


def net_sale_proceeds(quantity, sell_price, costs):
    return quantity * sell_price * (1 - costs.fx_rate)


@dataclass(frozen=True)
class _Position:
    entry_index: int
    entry_date: date
    entry_price: float
    target_limit: float
    stop_trigger: float
    quantity: float
    at_open: bool


def _validate_bars(bars):
    bars = tuple(bars)
    for index, bar in enumerate(bars):
        if not isinstance(bar.date, date) or isinstance(bar.date, datetime):
            raise ValueError("Each bar must carry a calendar date.")
        if index and bars[index - 1].date >= bar.date:
            raise ValueError("Bars must have unique dates and be sorted oldest first.")
        if any(not isfinite(price) or price <= 0 for price in (bar.open, bar.high, bar.low, bar.close)):
            raise ValueError(f"Invalid price on {bar.date}.")
        if not bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high:
            raise ValueError(f"Inconsistent OHLC prices on {bar.date}.")
        if bar.volume is not None and (type(bar.volume) is not int or bar.volume < 0):
            raise ValueError(f"Invalid volume on {bar.date}.")
    return bars


def _validate_budget(trade_budget):
    if not isfinite(trade_budget) or trade_budget <= 0:
        raise ValueError("Trade budget must be finite and positive.")


def _exit_for_bar(position, bar, index, params, costs, final_session):
    """Return reason and reference price for a deterministic daily-bar exit."""
    entry_session = index == position.entry_index
    if (not entry_session or position.at_open) and bar.open <= position.stop_trigger:
        return "stop_gap", bar.open
    if not entry_session and sell_limit_fill(bar.open, position.target_limit, costs) is not None:
        return "target", position.target_limit
    if bar.low <= position.stop_trigger:
        return "stop", position.stop_trigger
    if not entry_session or position.at_open:
        if sell_limit_fill(bar.high, position.target_limit, costs) is not None:
            return "target", position.target_limit
    if index - position.entry_index + 1 >= params.max_hold_sessions:
        return "time", bar.close
    if final_session:
        return "period_end", bar.close
    return None


def _simulate(bars, params, costs, trade_budget, details):
    position = None
    orders = opened = closed = wins = 0
    realized_net_pnl = realized_gross_pnl = 0.0
    marked_net_pnl = marked_gross_pnl = 0.0
    peak_equity = trade_budget
    maximum_drawdown = 0.0
    exit_counts = dict.fromkeys(("target", "stop", "stop_gap", "time", "period_end"), 0)
    timeline = {}
    trades = []
    benchmark_quantity = 0.0
    benchmark_pnl = 0.0
    benchmark_entry_date = None

    for index, bar in enumerate(bars):
        final_session = index == len(bars) - 1
        tradable = bar.volume != 0
        if details and not benchmark_quantity and tradable:
            market_buy_price = bar.open * (1 + costs.execution_rate)
            benchmark_quantity = position_quantity(trade_budget, market_buy_price, costs)
            benchmark_entry_date = bar.date.isoformat()

        if position is None and index and not final_session:
            orders += 1
            buy_limit, target, stop = order_levels(bars[index - 1].close, params)
            if tradable and buy_limit_fill(bar.low, buy_limit, costs) is not None:
                at_open = buy_limit_fill(bar.open, buy_limit, costs) is not None
                quantity = position_quantity(trade_budget, buy_limit, costs)
                position = _Position(index, bar.date, buy_limit, target, stop, quantity, at_open)
                opened += 1

        if position is not None and tradable:
            exit_order = _exit_for_bar(position, bar, index, params, costs, final_session)
            if exit_order is not None:
                reason, reference_price = exit_order
                sell_price = reference_price if reason == "target" else market_sell_price(reference_price, costs)
                net_pnl = net_sale_proceeds(position.quantity, sell_price, costs) - trade_budget
                gross_pnl = position.quantity * (reference_price - position.entry_price)
                closed += 1
                wins += net_pnl > 0
                exit_counts[reason] += 1
                realized_net_pnl += net_pnl
                realized_gross_pnl += gross_pnl
                if details:
                    trades.append({
                        "entry_date": position.entry_date.isoformat(),
                        "exit_date": bar.date.isoformat(),
                        "entry_price": position.entry_price,
                        "exit_price": sell_price,
                        "exit_reference_price": reference_price,
                        "target_limit": position.target_limit,
                        "stop_trigger": position.stop_trigger,
                        "quantity": position.quantity,
                        "entry_at_open": position.at_open,
                        "holding_sessions": index - position.entry_index + 1,
                        "exit_reason": reason,
                        "net_pnl": net_pnl,
                        "gross_pnl": gross_pnl,
                        "net_return_pct": 100 * net_pnl / trade_budget,
                    })
                position = None

        marked_net_pnl = marked_gross_pnl = 0.0
        if position is not None:
            sell_mark = market_sell_price(bar.close, costs)
            marked_net_pnl = net_sale_proceeds(position.quantity, sell_mark, costs) - trade_budget
            marked_gross_pnl = position.quantity * (bar.close - position.entry_price)
        equity = trade_budget + realized_net_pnl + marked_net_pnl
        peak_equity = max(peak_equity, equity)
        maximum_drawdown = max(maximum_drawdown, (peak_equity - equity) / peak_equity)
        if details:
            if benchmark_quantity:
                benchmark_pnl = net_sale_proceeds(
                    benchmark_quantity, market_sell_price(bar.close, costs), costs
                ) - trade_budget
            timeline[bar.date.isoformat()] = {"equity": equity, "benchmark_equity": trade_budget + benchmark_pnl}

    net_pnl = realized_net_pnl + marked_net_pnl
    metrics = {
        "orders": orders,
        "unfilled_orders": orders - opened,
        "fill_rate_pct": 100 * opened / orders if orders else None,
        "trades_opened": opened,
        "trades_closed": closed,
        "win_rate_pct": 100 * wins / closed if closed else None,
        "net_pnl": net_pnl,
        "gross_pnl": realized_gross_pnl + marked_gross_pnl,
        "net_return_pct": 100 * net_pnl / trade_budget,
        "max_drawdown_pct": 100 * maximum_drawdown,
        "mean_trade_return_pct": 100 * realized_net_pnl / (trade_budget * closed) if closed else None,
        "realized_net_pnl": realized_net_pnl,
        "exit_counts": exit_counts,
    }
    if details:
        metrics.update({
            "start_date": bars[0].date.isoformat() if bars else None,
            "end_date": bars[-1].date.isoformat() if bars else None,
            "sessions": len(bars),
            "benchmark": {
                "entry_date": benchmark_entry_date,
                "net_pnl": benchmark_pnl if benchmark_quantity else None,
                "net_return_pct": 100 * benchmark_pnl / trade_budget if benchmark_quantity else None,
            },
            "timeline": timeline,
            "trades": trades,
            "open_position": {
                "entry_date": position.entry_date.isoformat(),
                "entry_price": position.entry_price,
                "target_limit": position.target_limit,
                "stop_trigger": position.stop_trigger,
                "quantity": position.quantity,
                "marked_net_pnl": marked_net_pnl,
            } if position else None,
        })
    return metrics


def simulate(bars, params, costs=Costs(), *, trade_budget=30.0):
    """Simulate one fixed strategy using an isolated, non-compounding budget."""
    _validate_budget(trade_budget)
    return _simulate(_validate_bars(bars), params, costs, trade_budget, details=True)


def analyze_symbol(
    symbol, bars, costs=Costs(), *, train_fraction=0.70, trade_budget=30.0, minimum_train_trades=8
):
    """Select on training net P&L, then evaluate exactly one strategy on the later holdout."""
    _validate_budget(trade_budget)
    if not 0 < train_fraction < 1:
        raise ValueError("Training fraction must be between 0 and 1.")
    if type(minimum_train_trades) is not int or minimum_train_trades < 1:
        raise ValueError("Minimum training trades must be a positive integer.")
    bars = _validate_bars(bars)
    cut = int(len(bars) * train_fraction)
    train, test = bars[:cut], bars[cut:]
    result = {
        "symbol": symbol,
        "status": "insufficient_data",
        "params": None,
        "costs": asdict(costs),
        "trade_budget": trade_budget,
        "minimum_train_trades": minimum_train_trades,
        "split": {
            "train_sessions": len(train),
            "test_sessions": len(test),
            "train_first": train[0].date.isoformat() if train else None,
            "train_last": train[-1].date.isoformat() if train else None,
            "test_first": test[0].date.isoformat() if test else None,
            "test_last": test[-1].date.isoformat() if test else None,
        },
        "grid_size": 0,
        "eligible_grid_size": 0,
        "grid_trials": [],
        "training": None,
        "out_of_sample": None,
    }
    if len(train) < 3 or len(test) < 3:
        return result

    trials = []
    eligible = []
    for params in PARAMETER_GRID:
        metrics = _simulate(train, params, costs, trade_budget, details=False)
        enough_trades = metrics["trades_closed"] >= minimum_train_trades
        trials.append({
            "params": asdict(params),
            "eligible": enough_trades,
            "trades_closed": metrics["trades_closed"],
            "fill_rate_pct": metrics["fill_rate_pct"],
            "net_pnl": metrics["net_pnl"],
            "max_drawdown_pct": metrics["max_drawdown_pct"],
        })
        if enough_trades:
            score = metrics["net_pnl"], -metrics["max_drawdown_pct"], metrics["trades_closed"]
            eligible.append((score, params))
    result.update({"grid_size": len(trials), "eligible_grid_size": len(eligible), "grid_trials": trials})
    if not eligible:
        result["status"] = "insufficient_train_trades"
        return result

    _, best = max(eligible, key=lambda candidate: candidate[0])
    result.update({
        "status": "ok",
        "params": asdict(best),
        "training": _simulate(train, best, costs, trade_budget, details=True),
        "out_of_sample": _simulate(test, best, costs, trade_budget, details=True),
    })
    return result
