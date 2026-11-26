"""Deterministic OHLC execution and cash accounting for US equity research."""

from dataclasses import dataclass
from datetime import date, datetime
from math import isfinite
from typing import Iterable, Mapping, Sequence


@dataclass(frozen=True, slots=True)
class PriceBar:
    """A regular-session daily or intraday bar. Intraday timestamps label bar start."""

    session: date
    open: float
    high: float
    low: float
    close: float
    volume: int | None = None
    timestamp: datetime | None = None

    def __post_init__(self):
        if not isinstance(self.session, date) or isinstance(self.session, datetime):
            raise ValueError("A bar must have a regular-session calendar date.")
        if not all(isfinite(price) and price > 0 for price in (self.open, self.high, self.low, self.close)):
            raise ValueError(f"Invalid price on {self.session}.")
        if not self.low <= min(self.open, self.close) <= max(self.open, self.close) <= self.high:
            raise ValueError(f"Inconsistent OHLC bounds on {self.session}.")
        if self.volume is not None and (type(self.volume) is not int or self.volume < 0):
            raise ValueError(f"Invalid volume on {self.session}.")
        if self.timestamp is not None and (not isinstance(self.timestamp, datetime)
                                           or self.timestamp.utcoffset() is None):
            raise ValueError("An intraday bar must have an aware start timestamp.")


@dataclass(frozen=True, slots=True)
class Params:
    """Percentages use percentage points. Holding periods include the entry session."""

    discount_pct: float
    take_profit_pct: float
    stop_loss_pct: float
    max_hold_sessions: int

    def __post_init__(self):
        if not 0 < self.discount_pct < 100 or not 0 < self.stop_loss_pct < 100:
            raise ValueError("Discount and stop must be between zero and 100 percent.")
        if not isfinite(self.take_profit_pct) or self.take_profit_pct <= 0:
            raise ValueError("Take-profit must be positive.")
        if type(self.max_hold_sessions) is not int or self.max_hold_sessions < 1:
            raise ValueError("Holding sessions must be a positive integer.")


@dataclass(frozen=True, slots=True)
class Costs:
    """Spread is full width. FX, slippage and fixed USD commission are per side."""

    fx_bps: float = 15
    spread_bps: float = 4
    slippage_bps: float = 5
    limit_buffer_bps: float = 5
    commission_usd: float = 0

    def __post_init__(self):
        rates = (self.fx_bps, self.spread_bps, self.slippage_bps, self.limit_buffer_bps)
        if not all(isfinite(rate) and 0 <= rate < 10_000 for rate in rates):
            raise ValueError("Cost assumptions must be finite and below 10000 basis points.")
        if self.execution_rate + self.buffer_rate >= 1:
            raise ValueError("Execution friction and limit buffer must sum to less than 100 percent.")
        if not isfinite(self.commission_usd) or self.commission_usd < 0:
            raise ValueError("Commission must be finite and nonnegative.")

    @property
    def execution_rate(self):
        return (self.spread_bps / 2 + self.slippage_bps) / 10_000

    @property
    def buffer_rate(self):
        return self.limit_buffer_bps / 10_000

    @property
    def fx_rate(self):
        return self.fx_bps / 10_000


class BarTape:
    """Read-only time index shared across repeated fits and parameter diagnostics."""

    def __init__(self, bars_by_symbol: Mapping[str, Sequence[PriceBar]]):
        self.symbols = tuple(sorted(bars_by_symbol))
        self.events = {}
        intraday = None
        for symbol, bars in bars_by_symbol.items():
            prior_key = None
            for bar in bars:
                key = (bar.session, bar.timestamp)
                bar_is_intraday = bar.timestamp is not None
                if intraday is None:
                    intraday = bar_is_intraday
                elif intraday != bar_is_intraday:
                    raise ValueError("Daily and intraday bars must use separate simulations.")
                if prior_key is not None and key <= prior_key:
                    raise ValueError(f"Duplicate or unordered bars for {symbol} on {bar.session}.")
                self.events.setdefault(bar.session, {}).setdefault(bar.timestamp, {})[symbol] = bar
                prior_key = key
        self.intraday = bool(intraday)
        self.timestamps = {session: tuple(sorted(groups)) for session, groups in self.events.items()}
        self.sessions = tuple(sorted(self.events))


@dataclass(slots=True)
class _Order:
    limit: float
    target: float
    stop: float
    max_hold: int
    saw_tradable_bar: bool = False
    cash_blocked: bool = False


@dataclass(frozen=True, slots=True)
class _Position:
    quantity: float
    budget: float
    entry_outlay: float
    entry_price: float
    entry_index: int
    entry_session: date
    entry_timestamp: datetime | None
    entry_at_open: bool
    costs: Costs
    order: _Order | None


def _sold_value(position: _Position, price: float) -> float:
    return position.quantity * price * (1 - position.costs.fx_rate) - position.costs.commission_usd


def _market_sell(reference: float, costs: Costs) -> float:
    return reference * (1 - costs.execution_rate)


def _can_buy(reference: float, order: _Order, costs: Costs) -> bool:
    return reference * (1 + costs.execution_rate) < order.limit * (1 - costs.buffer_rate)


def _can_sell(reference: float, target: float, costs: Costs) -> bool:
    return reference * (1 - costs.execution_rate) > target * (1 + costs.buffer_rate)


def _tradable(bar: PriceBar | None) -> bool:
    return bar is not None and bar.volume != 0


def _session_order(previous: PriceBar, params: Params) -> _Order:
    limit = previous.close * (1 - params.discount_pct / 100)
    return _Order(limit, limit * (1 + params.take_profit_pct / 100),
                  limit * (1 - params.stop_loss_pct / 100), params.max_hold_sessions)


class _Account:
    def __init__(self, starting_cash, details):
        self.starting_cash = starting_cash
        self.cash = starting_cash
        self.positions = {}
        self.committed = 0.0
        self.reserved_fees = 0.0
        self.realized = 0.0
        self.peak = starting_cash
        self.maximum_drawdown = 0.0
        self.closed = 0
        self.wins = 0
        self.trades = [] if details else None
        self.max_committed = 0.0
        self.close_committed = 0.0
        self.stale_mark_sessions = 0
        self.exit_counts = dict.fromkeys(("target", "stop", "stop_gap", "time", "time_overdue", "period_end"), 0)

    @property
    def free_cash(self):
        return self.cash - self.reserved_fees

    def buy(self, symbol, bar, index, price, budget, costs, order=None, at_open=True):
        reserve = costs.commission_usd
        required = price * (1 + costs.fx_rate)
        quantity = (budget - 2 * reserve) / required
        if quantity <= 0 or self.free_cash + 1e-10 < budget:
            return None
        entry_outlay = budget - reserve
        position = _Position(quantity, budget, entry_outlay, price, index, bar.session, bar.timestamp,
                             at_open, costs, order)
        self.positions[symbol] = position
        self.cash -= entry_outlay
        self.reserved_fees += reserve
        self.committed += budget
        self.max_committed = max(self.committed, self.max_committed)
        return position

    def sell(self, symbol, bar, index, price, reference, reason):
        position = self.positions.pop(symbol)
        proceeds = _sold_value(position, price)
        pnl = proceeds - position.entry_outlay
        self.cash += proceeds
        self.reserved_fees -= position.costs.commission_usd
        self.committed -= position.budget
        self.realized += pnl
        self.closed += 1
        self.wins += pnl > 0
        self.exit_counts[reason] += 1
        if self.trades is not None:
            self.trades.append({
                "symbol": symbol, "entry_date": position.entry_session.isoformat(),
                "exit_date": bar.session.isoformat(),
                "entry_timestamp": position.entry_timestamp.isoformat() if position.entry_timestamp else None,
                "exit_timestamp": bar.timestamp.isoformat() if bar.timestamp else None,
                "entry_price": position.entry_price, "exit_price": price, "exit_reference_price": reference,
                "entry_at_open": position.entry_at_open, "order_limit": position.order.limit if position.order else None,
                "target": position.order.target if position.order else None,
                "stop": position.order.stop if position.order else None,
                "quantity": position.quantity, "entry_outlay": position.entry_outlay,
                "exit_proceeds": proceeds, "committed_budget": position.budget,
                "net_pnl": pnl, "holding_sessions": index - position.entry_index + 1, "reason": reason,
            })

    def value(self, marks):
        return self.cash + sum(
            _sold_value(position, _market_sell(marks[symbol].close, position.costs))
            for symbol, position in self.positions.items()
        )

    def observe_close(self, marks, close_bars):
        value = self.value(marks)
        self.peak = max(self.peak, value)
        self.maximum_drawdown = max(self.maximum_drawdown, (self.peak - value) / self.peak)
        self.stale_mark_sessions += sum(not _tradable(close_bars.get(symbol)) for symbol in self.positions)
        return value

    def metrics(self, marks, session_count):
        value = self.value(marks)
        pnl = value - self.starting_cash
        return {
            "initial_equity": self.starting_cash, "final_equity": value, "final_cash": self.cash,
            "net_pnl": pnl, "realized_pnl": self.realized, "unrealized_pnl": pnl - self.realized,
            "net_return_pct": 100 * pnl / self.starting_cash,
            "max_drawdown_pct": 100 * self.maximum_drawdown,
            "average_capital_utilization_pct": 100 * self.close_committed / self.starting_cash / session_count,
            "max_capital_utilization_pct": 100 * self.max_committed / self.starting_cash,
            "trades_closed": self.closed, "trades_per_252_sessions": 252 * self.closed / session_count,
            "win_rate_pct": 100 * self.wins / self.closed if self.closed else None,
            "unliquidated_positions": len(self.positions), "unliquidated_symbols": sorted(self.positions),
            "stale_mark_position_sessions": self.stale_mark_sessions, "exit_counts": self.exit_counts,
        }


def _risk_exit(position, bar, index, *, at_entry, closing):
    order = position.order
    costs = position.costs
    held = index - position.entry_index + 1
    target_reached = _can_sell(bar.high, order.target, costs)
    reason = reference = None
    ambiguous = suppressed = False
    if (not at_entry or position.entry_at_open) and bar.open <= order.stop:
        reason, reference = "stop_gap", bar.open
    elif held > order.max_hold:
        reason, reference = "time_overdue", bar.open
    elif not at_entry and _can_sell(bar.open, order.target, costs):
        reason, reference = "target", order.target
    elif bar.low <= order.stop:
        reason, reference = "stop", order.stop
        ambiguous = target_reached
    elif target_reached and (not at_entry or position.entry_at_open):
        reason, reference = "target", order.target
    else:
        suppressed = target_reached
        if closing and held >= order.max_hold:
            reason, reference = "time", bar.close
    price = reference if reason == "target" else (_market_sell(reference, costs) if reason else None)
    return reason, reference, price, ambiguous, suppressed


def _sell_risk(account, symbol, position, bar, index, at_entry, closing):
    reason, reference, price, ambiguous, suppressed = _risk_exit(
        position, bar, index, at_entry=at_entry, closing=closing,
    )
    if reason is not None:
        account.sell(symbol, bar, index, price, reference, reason)
    return ambiguous, suppressed


def _settle_close(account, close_bars, index, terminal):
    committed = account.committed
    account.close_committed += committed
    if terminal:
        for symbol, position in list(account.positions.items()):
            bar = close_bars.get(symbol)
            if _tradable(bar):
                price = _market_sell(bar.close, position.costs)
                account.sell(symbol, bar, index, price, bar.close, "period_end")
    return committed


def _session_times(tape, session, expected_bar_times):
    if expected_bar_times is None:
        return tape.timestamps.get(session, ((None,) if not tape.intraday else ()))
    if session not in expected_bar_times:
        raise ValueError(f"Missing expected bar clock for {session}.")
    times = expected_bar_times[session]
    if not times or any(not isinstance(instant, datetime) or instant.utcoffset() is None for instant in times):
        raise ValueError(f"Expected bar clock for {session} must contain aware timestamps.")
    if any(left >= right for left, right in zip(times, times[1:])):
        raise ValueError(f"Expected bar clock for {session} must be strictly increasing.")
    if set(tape.timestamps.get(session, ())) - set(times):
        raise ValueError(f"Unexpected off-clock bar on {session}.")
    return times


def _prior_closes(tape, previous_session, expected_bar_times):
    if previous_session is None:
        return {}
    times = _session_times(tape, previous_session, expected_bar_times)
    return tape.events.get(previous_session, {}).get(times[-1], {}) if times else {}


def _period_sessions(sessions):
    days = tuple(sessions)
    if not days or any(not isinstance(day, date) or isinstance(day, datetime) for day in days):
        raise ValueError("Supply nonempty regular-session calendar dates.")
    if any(left >= right for left, right in zip(days, days[1:])):
        raise ValueError("Session dates must be unique and strictly increasing.")
    return days


def simulate(
    bars_by_symbol: Mapping[str, Sequence[PriceBar]] | BarTape,
    params: Params | Mapping[str, Params],
    *,
    sessions: Sequence[date],
    universe: Iterable[str] | None = None,
    costs: Costs | Mapping[str, Costs] = Costs(),
    initial_cash: float = 300.0,
    trade_budget: float = 30.0,
    details: bool = True,
    force_flatten: bool = True,
    previous_session: date | None = None,
    expected_bar_times: Mapping[date, Sequence[datetime]] | None = None,
    entry_delay_bars: int = 0,
    require_open_entry: bool = False,
    benchmarks: bool = True,
    benchmark_exposure_fraction: float | None = None,
):
    """Evaluate a preselected strategy and optional same-universe benchmarks.

    All accounts start flat. Signals use the immediately preceding session's
    completed close only. Resting daily entries expire at the session close.
    With force_flatten, the final session accepts exits only, and positions
    without a tradable scheduled closing bar retain their last mark.
    require_open_entry is a timing stress that ignores intrabar-only crossings.
    A supplied exposure benchmark fraction is a pre-period capital allocation.
    """
    days = _period_sessions(sessions)
    tape = bars_by_symbol if isinstance(bars_by_symbol, BarTape) else BarTape(bars_by_symbol)
    symbols = tuple(sorted(set(universe))) if universe is not None else tape.symbols
    rules = {symbol: params if isinstance(params, Params) else params[symbol] for symbol in symbols}
    by_cost = {symbol: costs if isinstance(costs, Costs) else costs[symbol] for symbol in symbols}
    if not all(isfinite(value) and value > 0 for value in (initial_cash, trade_budget)):
        raise ValueError("Initial cash and trade budget must be positive and finite.")
    if benchmark_exposure_fraction is not None and (
        not isfinite(benchmark_exposure_fraction) or not 0 <= benchmark_exposure_fraction <= 1
    ):
        raise ValueError("Benchmark exposure must be a finite fraction between zero and one.")
    if type(entry_delay_bars) is not int or entry_delay_bars < 0:
        raise ValueError("Entry delay must be a nonnegative number of bars.")
    if entry_delay_bars and not tape.intraday and expected_bar_times is None:
        raise ValueError("Delayed entry requires intraday bars.")
    if expected_bar_times is not None and any(stamp is None for stamps in tape.timestamps.values() for stamp in stamps):
        raise ValueError("An expected intraday clock requires intraday rather than daily bars.")
    if previous_session is None:
        previous_session = next((day for day in reversed(tape.sessions) if day < days[0]), None)
    if previous_session is not None and previous_session >= days[0]:
        raise ValueError("The warm-up session must precede the first test session.")

    account = _Account(initial_cash, details)
    benchmark_accounts = {}
    allocations = {}
    if benchmarks:
        equal_weight = initial_cash / len(symbols) if symbols else 0
        allocations = {"budget_matched": min(trade_budget, equal_weight), "full_investment": equal_weight}
        if benchmark_exposure_fraction is not None:
            allocations["train_exposure_matched"] = equal_weight * benchmark_exposure_fraction
        benchmark_accounts = {name: _Account(initial_cash, False) for name in allocations}
    marks = {}
    trace = []
    stats = dict.fromkeys((
        "orders", "orders_filled", "orders_cash_blocked", "no_tradable_order_observations",
        "missing_prior_close_order_opportunities", "missing_symbol_sessions", "missing_symbol_bars",
        "zero_volume_bars", "ambiguous_stop_target_bars", "same_bar_target_suppressed",
    ), 0)
    prior = _prior_closes(tape, previous_session, expected_bar_times)

    for index, session in enumerate(days):
        terminal = force_flatten and index == len(days) - 1
        orders = {}
        if not terminal:
            for symbol in symbols:
                if symbol in account.positions:
                    continue
                previous = prior.get(symbol)
                if _tradable(previous):
                    orders[symbol] = _session_order(previous, rules[symbol])
                else:
                    stats["missing_prior_close_order_opportunities"] += 1
            stats["orders"] += len(orders)
        session_events = tape.events.get(session, {})
        event_times = _session_times(tape, session, expected_bar_times)
        seen_symbols = set()
        close_bars = {}
        for bar_index, stamp in enumerate(event_times):
            bars = session_events.get(stamp, {})
            closing = bar_index == len(event_times) - 1
            seen_symbols.update(bars)
            if closing:
                close_bars = bars
            stats["missing_symbol_bars"] += sum(symbol not in bars for symbol in symbols)
            # Income from exits in this bar may finance orders only from the next bar.
            entry_cash = account.free_cash
            for symbol in symbols:
                bar = bars.get(symbol)
                if not _tradable(bar):
                    stats["zero_volume_bars"] += bar is not None
                    continue
                marks[symbol] = bar
                position = account.positions.get(symbol)
                if position is not None:
                    ambiguous, suppressed = _sell_risk(account, symbol, position, bar, index, False, closing)
                    stats["ambiguous_stop_target_bars"] += ambiguous
                    stats["same_bar_target_suppressed"] += suppressed
                order = orders.get(symbol)
                if order is None or bar_index < entry_delay_bars:
                    continue
                order.saw_tradable_bar = True
                symbol_costs = by_cost[symbol]
                entry_observation = bar.open if require_open_entry else bar.low
                if not _can_buy(entry_observation, order, symbol_costs):
                    continue
                if entry_cash + 1e-10 < trade_budget:
                    order.cash_blocked = True
                    continue
                at_open = _can_buy(bar.open, order, symbol_costs)
                position = account.buy(symbol, bar, index, order.limit, trade_budget, symbol_costs, order, at_open)
                if position is None:
                    order.cash_blocked = True
                    continue
                entry_cash -= trade_budget
                stats["orders_filled"] += 1
                del orders[symbol]
                ambiguous, suppressed = _sell_risk(account, symbol, position, bar, index, True, closing)
                stats["ambiguous_stop_target_bars"] += ambiguous
                stats["same_bar_target_suppressed"] += suppressed
            if index == 0 and bar_index == 0:
                for symbol in symbols:
                    bar = bars.get(symbol)
                    if _tradable(bar):
                        symbol_costs = by_cost[symbol]
                        opening_price = bar.open * (1 + symbol_costs.execution_rate)
                        for name, benchmark in benchmark_accounts.items():
                            benchmark.buy(symbol, bar, index, opening_price, allocations[name], symbol_costs)
        stats["missing_symbol_sessions"] += sum(symbol not in seen_symbols for symbol in symbols)
        stats["orders_cash_blocked"] += sum(order.cash_blocked for order in orders.values())
        stats["no_tradable_order_observations"] += sum(not order.saw_tradable_bar for order in orders.values())
        # Final-session exposure is recorded before the mandated test-window close.
        committed = _settle_close(account, close_bars, index, terminal)
        values = {}
        for name, benchmark in benchmark_accounts.items():
            _settle_close(benchmark, close_bars, index, terminal)
            values[name] = benchmark.observe_close(marks, close_bars)
        equity = account.observe_close(marks, close_bars)
        if details:
            point = {
                "date": session.isoformat(), "equity": equity, "cash": account.cash,
                "capital_deployed": committed, "utilization_pct": 100 * committed / initial_cash,
                "benchmark_budget_matched": values.get("budget_matched"),
                "benchmark_full_investment": values.get("full_investment"),
            }
            if "train_exposure_matched" in values:
                point["benchmark_train_exposure_matched"] = values["train_exposure_matched"]
            trace.append(point)
        prior = close_bars

    result = account.metrics(marks, len(days)) | stats | {
        "orders_unfilled": stats["orders"] - stats["orders_filled"],
        "fill_rate_pct": 100 * stats["orders_filled"] / stats["orders"] if stats["orders"] else None,
        "sessions": len(days), "first_session": days[0].isoformat(), "last_session": days[-1].isoformat(),
        "benchmarks": {
            name: benchmark.metrics(marks, len(days)) | {
                "budget_per_symbol": allocations[name], "requested_symbols": len(symbols),
                "entered_symbols": benchmark.closed + len(benchmark.positions),
            }
            for name, benchmark in benchmark_accounts.items()
        },
    }
    if details:
        open_positions = []
        for symbol, position in account.positions.items():
            mark = marks[symbol]
            sale_price = _market_sell(mark.close, position.costs)
            estimated_proceeds = _sold_value(position, sale_price)
            open_positions.append({
                "symbol": symbol, "entry_date": position.entry_session.isoformat(),
                "last_mark_session": mark.session.isoformat(),
                "last_mark_timestamp": mark.timestamp.isoformat() if mark.timestamp else None,
                "estimated_sale_price": sale_price, "unrealized_pnl": estimated_proceeds - position.entry_outlay,
            })
        result.update(equity=trace, trades=account.trades, open_positions=open_positions)
    return result
