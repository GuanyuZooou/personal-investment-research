"""Quarterly walk-forward validation with a prior-only screen and locked policies."""

from __future__ import annotations

from bisect import bisect_left
from dataclasses import asdict, dataclass, field, replace
from datetime import date, timedelta
from itertools import product
from math import isfinite, log, sqrt
from statistics import mean, median, stdev
from typing import Iterable, Mapping, Sequence

from .simulator import BarTape, Costs, Params, PriceBar, simulate


PRIMARY = Params(2.0, 3.0, 3.0, 5)
GRID = tuple(Params(*values) for values in product((1.5, 3.0), (2.0, 4.0), (2.0, 4.0), (3, 7)))
DIAGNOSTIC_GRID = (("fixed", PRIMARY), *((f"g{index:02d}", params) for index, params in enumerate(GRID, 1)))
POLICIES = ("fixed_primary", "adaptive_train_selected", "fixed_cost_stress", "fixed_time_stress")
PARAM_FIELDS = ("discount_pct", "take_profit_pct", "stop_loss_pct", "max_hold_sessions")
METRICS = (
    "initial_equity", "final_equity", "net_pnl", "realized_pnl", "unrealized_pnl", "net_return_pct",
    "max_drawdown_pct", "average_capital_utilization_pct", "max_capital_utilization_pct", "orders",
    "orders_filled", "orders_unfilled", "orders_cash_blocked", "trades_closed", "trades_per_252_sessions",
    "win_rate_pct", "fill_rate_pct", "stale_mark_position_sessions", "missing_symbol_sessions",
    "no_tradable_order_observations", "missing_prior_close_order_opportunities", "missing_symbol_bars",
    "zero_volume_bars", "ambiguous_stop_target_bars", "same_bar_target_suppressed",
)


@dataclass(frozen=True)
class ValidationConfig:
    train_months: int = 12
    test_months: int = 3
    screening_sessions: int = 60
    min_coverage: float = 0.90
    min_dollar_volume: float = 25_000_000
    min_volatility_pct: float = 15.0
    max_volatility_pct: float = 90.0
    max_round_trip_cost_bps: float = 75.0
    max_universe_size: int = 10
    min_training_trades: int = 12
    initial_cash: float = 300.0
    trade_budget: float = 30.0
    market_symbol: str = "SPY"
    regime_direction_pct: float = 5.0
    regime_volatility_pct: float = 25.0

    def __post_init__(self):
        if (self.test_months < 1 or 12 % self.test_months or self.train_months < self.test_months
                or self.train_months % self.test_months):
            raise ValueError("test months must divide 12 and training must contain whole test-size blocks")
        if not 3 <= self.screening_sessions <= 252 or not 0 < self.min_coverage <= 1:
            raise ValueError("invalid trailing lookback or minimum data coverage")
        if not 0 <= self.min_volatility_pct < self.max_volatility_pct:
            raise ValueError("invalid volatility range")
        if self.min_dollar_volume <= 0 or self.max_round_trip_cost_bps <= 0:
            raise ValueError("liquidity and cost gates must be positive")
        if self.max_universe_size < 1 or self.min_training_trades < 1:
            raise ValueError("universe size and minimum training trades must be positive")
        if not 0 < self.trade_budget <= self.initial_cash < float("inf"):
            raise ValueError("the trade budget must be positive and cannot exceed starting cash")
        if not self.market_symbol or self.regime_direction_pct < 0 or self.regime_volatility_pct <= 0:
            raise ValueError("invalid market-regime thresholds or market symbol")


@dataclass
class ValidationResult:
    protocol: dict
    folds: list[dict] = field(default_factory=list)
    universe: list[dict] = field(default_factory=list)
    training: list[dict] = field(default_factory=list)
    training_subperiods: list[dict] = field(default_factory=list)
    diagnostics: list[dict] = field(default_factory=list)
    oos: list[dict] = field(default_factory=list)
    equity: list[dict] = field(default_factory=list)
    trades: list[dict] = field(default_factory=list)
    summary: list[dict] = field(default_factory=list)
    regimes: list[dict] = field(default_factory=list)


@dataclass(frozen=True)
class _SessionData:
    open: float
    close: float
    turnover: float | None


@dataclass(frozen=True)
class _Period:
    start: date
    stop: date
    dates: tuple[date, ...]
    previous_session: date | None


def _add_months(value: date, months: int) -> date:
    year, month = divmod(value.year * 12 + value.month - 1 + months, 12)
    return date(year, month + 1, 1)


def _period(calendar: tuple[date, ...], start: date, stop: date) -> _Period:
    first = bisect_left(calendar, start)
    last = bisect_left(calendar, stop)
    return _Period(start, stop, calendar[first:last], calendar[first - 1] if first else None)


def _param_fields(params: Params | None, param_id: str) -> dict:
    return {"param_id": param_id, **(asdict(params) if params else dict.fromkeys(PARAM_FIELDS))}


def _window_fields(period: _Period, prefix: str) -> dict:
    return {
        f"{prefix}_start": period.start.isoformat(),
        f"{prefix}_end": (period.stop - timedelta(days=1)).isoformat(),
        f"{prefix}_first_session": period.dates[0].isoformat() if period.dates else None,
        f"{prefix}_last_session": period.dates[-1].isoformat() if period.dates else None,
        f"{prefix}_sessions": len(period.dates),
    }


def _annualized_volatility(days: Sequence[date], symbol_data: Mapping[date, _SessionData]) -> tuple[float | None, int]:
    returns = [
        log(symbol_data[following].close) - log(symbol_data[prior].close)
        for prior, following in zip(days, days[1:]) if prior in symbol_data and following in symbol_data
    ]
    volatility = 100 * sqrt(252) * stdev(returns) if len(returns) >= 2 else None
    return volatility, len(returns)


def _execution_cost(base: Costs, turnover: float) -> Costs:
    if turnover >= 250_000_000:
        spread, slippage = 6, 5
    elif turnover >= 100_000_000:
        spread, slippage = 10, 8
    else:
        spread, slippage = 16, 12
    return replace(base, spread_bps=max(spread, base.spread_bps), slippage_bps=max(slippage, base.slippage_bps))


def _screen(
    cutoff: date, calendar: tuple[date, ...], symbols: tuple[str, ...], candidates: frozenset[str],
    daily: dict, base_costs: Costs, config: ValidationConfig,
) -> tuple[tuple[str, ...], dict[str, Costs], list[dict]]:
    end = bisect_left(calendar, cutoff)
    lookback = calendar[max(0, end - config.screening_sessions):end]
    rows = []
    costs = {}
    for symbol in symbols:
        data = daily.get(symbol, {})
        turnover_values = [data[day].turnover for day in lookback if day in data and data[day].turnover is not None]
        turnover = median(turnover_values) if turnover_values else None
        coverage = len(turnover_values) / len(lookback) if lookback else 0.0
        volatility, return_count = _annualized_volatility(lookback, data)
        reason = []
        if len(lookback) < config.screening_sessions:
            reason.append("insufficient_calendar_history")
        if coverage < config.min_coverage:
            reason.append("insufficient_turnover_coverage")
        if not lookback or not any(day in data for day in lookback[-3:]):
            reason.append("no_recent_completed_bar")
        if turnover is None or turnover < config.min_dollar_volume:
            reason.append("low_or_unavailable_liquidity")
        if volatility is None or return_count / max(1, len(lookback) - 1) < config.min_coverage:
            reason.append("insufficient_consecutive_returns")
        elif not config.min_volatility_pct <= volatility <= config.max_volatility_pct:
            reason.append("volatility_outside_band")
        proxy_round_trip = None
        symbol_cost = None
        if turnover is not None:
            symbol_cost = _execution_cost(base_costs, turnover)
            proxy_round_trip = (2 * symbol_cost.fx_bps + symbol_cost.spread_bps + 2 * symbol_cost.slippage_bps
                                + 20_000 * symbol_cost.commission_usd / config.trade_budget)
            if proxy_round_trip > config.max_round_trip_cost_bps:
                reason.append("execution_cost_above_cap")
            costs[symbol] = symbol_cost
        rows.append({
            "as_of_exclusive": cutoff.isoformat(), "symbol": symbol, "primary_cohort": symbol in candidates,
            "lookback_first_session": lookback[0].isoformat() if lookback else None,
            "lookback_last_session": lookback[-1].isoformat() if lookback else None,
            "lookback_sessions": len(lookback), "turnover_sessions": len(turnover_values),
            "turnover_coverage_pct": 100 * coverage, "median_dollar_volume": turnover,
            "annualized_volatility_pct": volatility, "consecutive_returns": return_count,
            "modeled_round_trip_cost_bps": proxy_round_trip,
            "actual_costs_observed": False,
            "spread_bps": symbol_cost.spread_bps if symbol_cost else None,
            "slippage_bps": symbol_cost.slippage_bps if symbol_cost else None,
            "criteria_eligible": not reason, "selected": False, "rank": None,
            "status": ";".join(reason) if reason else "eligible",
        })
    eligible = [row for row in rows if row["criteria_eligible"] and row["primary_cohort"]]
    eligible.sort(key=lambda row: (row["modeled_round_trip_cost_bps"], -row["median_dollar_volume"], row["symbol"]))
    for index, row in enumerate(eligible, 1):
        row.update(rank=index, selected=index <= config.max_universe_size,
                   status="selected" if index <= config.max_universe_size else "rank_below_capacity")
    for row in rows:
        if row["criteria_eligible"] and not row["primary_cohort"]:
            row["status"] = "outside_ex_ante_cohort"
    return tuple(row["symbol"] for row in eligible if row["selected"]), costs, rows


def _market_regime(period: _Period, daily: dict, config: ValidationConfig) -> dict:
    prices = daily.get(config.market_symbol, {})
    volatility, count = _annualized_volatility(period.dates, prices)
    has_endpoints = period.dates and period.dates[0] in prices and period.dates[-1] in prices
    if not has_endpoints or count < 12 or count / (len(period.dates) - 1) < config.min_coverage:
        return {"market_symbol": config.market_symbol, "market_return_pct": None, "market_volatility_pct": None,
                "market_direction": "unavailable", "market_volatility": "unavailable", "regime": "unavailable"}
    period_return = 100 * (prices[period.dates[-1]].close / prices[period.dates[0]].open - 1)
    direction = "sideways"
    if period_return >= config.regime_direction_pct:
        direction = "up"
    elif period_return <= -config.regime_direction_pct:
        direction = "down"
    volatility_class = "high_volatility" if volatility >= config.regime_volatility_pct else "ordinary_volatility"
    return {"market_symbol": config.market_symbol, "market_return_pct": period_return,
            "market_volatility_pct": volatility, "market_direction": direction,
            "market_volatility": volatility_class, "regime": f"{direction}_{volatility_class}"}


def _organize_prices(history, turnover, expected_times):
    daily = {}
    for symbol, bars in history.items():
        grouped = {}
        for bar in bars:
            grouped.setdefault(bar.session, []).append(bar)
        daily[symbol] = {}
        for day, rows in grouped.items():
            rows.sort(key=lambda bar: bar.timestamp)
            if expected_times is not None:
                timestamps = tuple(bar.timestamp for bar in rows)
                expected = expected_times.get(day)
                if expected is None or set(timestamps) - set(expected):
                    raise ValueError(f"{symbol} {day}: timestamp outside the regular-session bar grid")
                if timestamps != tuple(expected):
                    # A missing interval cannot silently stand in for the open, close, or whole-session turnover.
                    continue
            if len(rows) == 1 and rows[0].volume == 0:
                continue
            dollars = turnover.get(symbol, {}).get(day) if turnover is not None else None
            if turnover is None and all(bar.volume is not None for bar in rows):
                dollars = sum(bar.close * bar.volume for bar in rows)
            if dollars is not None and (not isfinite(dollars) or dollars < 0):
                raise ValueError(f"{symbol} {day}: invalid dollar turnover")
            daily[symbol][day] = _SessionData(rows[0].open, rows[-1].close, dollars)
    return daily


def _terminal_count(value) -> int:
    if isinstance(value, int):
        return value
    return len(value) if value else 0


def _measure(simulation: dict) -> dict:
    values = {key: simulation.get(key) for key in METRICS}
    values["unliquidated_position_count"] = _terminal_count(simulation.get("unliquidated_positions"))
    values["unliquidated_symbols"] = simulation.get("unliquidated_symbols") or []
    reference_types = {"budget_matched": "budget", "full_investment": "full", "train_exposure_matched": "train_exposure"}
    for metric, name in reference_types.items():
        benchmark = simulation.get("benchmarks", {}).get(metric) or {}
        terminal = _terminal_count(benchmark.get("unliquidated_positions"))
        benchmark_return = benchmark.get("net_return_pct") if not terminal else None
        values[f"{name}_benchmark_unliquidated_position_count"] = terminal if benchmark else None
        values[f"{name}_benchmark_return_pct"] = benchmark_return
        sleeve = benchmark.get("budget_per_symbol")
        entered = benchmark.get("entered_symbols")
        requested = benchmark.get("requested_symbols")
        values[f"{name}_benchmark_sleeve_usd"] = sleeve
        values[f"{name}_benchmark_entered_symbols"] = entered
        values[f"{name}_benchmark_requested_symbols"] = requested
        values[f"{name}_benchmark_opening_complete"] = (sleeve == 0 or entered == requested) if benchmark else None
    separate_sleeves = values["budget_benchmark_sleeve_usd"], values["full_benchmark_sleeve_usd"]
    values["benchmark_allocations_identical"] = (
        abs(separate_sleeves[0] - separate_sleeves[1]) <= 1e-12 if None not in separate_sleeves else None
    )
    if values["unliquidated_position_count"]:
        values["marked_net_return_pct"] = values["net_return_pct"]
        values["marked_net_pnl"] = values["net_pnl"]
        cash = simulation.get("final_cash")
        initial = values["initial_equity"]
        values["zero_recovery_net_return_pct"] = 100 * (cash / initial - 1) if cash is not None and initial else None
        values.update(net_return_pct=None, net_pnl=None, final_equity=None)
    else:
        values.update(marked_net_return_pct=None, marked_net_pnl=None, zero_recovery_net_return_pct=None)
    for name in reference_types.values():
        reference = values[f"{name}_benchmark_return_pct"]
        net = values["net_return_pct"]
        comparable = values[f"{name}_benchmark_opening_complete"] and reference is not None and net is not None
        values[f"excess_vs_{name}_pct"] = net - reference if comparable else None
    return values


def _status(values: dict, universe_size: int, absent: str | None = None) -> str:
    if values["unliquidated_position_count"]:
        return "unresolved_terminal"
    if not universe_size:
        return "no_eligible_universe"
    if absent:
        return absent
    if not values["orders_filled"]:
        return "no_fill"
    return "evaluated"


def _summary(rows: list[dict], *, group: tuple) -> dict:
    returns = [row["net_return_pct"] for row in rows if row.get("net_return_pct") is not None]
    complete = [row for row in rows if row["status"] not in ("partial_test_excluded", "insufficient_test_coverage")]
    paired = [row["excess_vs_budget_pct"] for row in rows if row.get("excess_vs_budget_pct") is not None]
    paired_exposure = [row["excess_vs_train_exposure_pct"] for row in rows
                       if row.get("excess_vs_train_exposure_pct") is not None]
    p_and_l = [row["net_pnl"] for row in rows if row.get("net_pnl") is not None]
    activity = [row for row in rows if row.get("net_return_pct") is not None]
    positives = sum(value > 1e-12 for value in returns)
    utilization = [row["average_capital_utilization_pct"] for row in activity
                   if row.get("average_capital_utilization_pct") is not None]
    zero_recovery = [row["zero_recovery_net_return_pct"] for row in rows
                     if row.get("zero_recovery_net_return_pct") is not None]
    return {
        "policy": group[0], **({"regime": group[1]} if len(group) == 2 else {}),
        "planned_folds": len(rows), "complete_folds": len(complete), "resolved_folds": len(returns),
        "positive_folds": positives, "zero_return_folds": sum(abs(value) <= 1e-12 for value in returns),
        "negative_folds": sum(value < -1e-12 for value in returns),
        "unresolved_folds": sum(row["status"] == "unresolved_terminal" for row in rows),
        "no_fill_folds": sum(row["status"] == "no_fill" for row in rows),
        "no_training_candidate_folds": sum(row["status"] == "no_training_candidate" for row in rows),
        "no_universe_folds": sum(row["status"] == "no_eligible_universe" for row in rows),
        "median_net_return_pct": median(returns) if returns else None,
        "mean_net_return_pct": mean(returns) if returns else None,
        "worst_net_return_pct": min(returns) if returns else None,
        "best_net_return_pct": max(returns) if returns else None,
        "sum_fold_net_pnl_usd": sum(p_and_l) if p_and_l else None,
        "positive_fraction": positives / len(returns) if returns else None,
        "confirmed_positive_fraction_all_complete_folds": positives / len(complete) if complete else None,
        "mean_return_with_zero_recovery_stress_pct": mean(returns + zero_recovery) if zero_recovery else None,
        "paired_budget_benchmark_folds": len(paired),
        "beat_budget_benchmark_folds": sum(value > 1e-12 for value in paired),
        "median_excess_vs_budget_pct": median(paired) if paired else None,
        "paired_train_exposure_benchmark_folds": len(paired_exposure),
        "beat_train_exposure_benchmark_folds": sum(value > 1e-12 for value in paired_exposure),
        "median_excess_vs_train_exposure_pct": median(paired_exposure) if paired_exposure else None,
        "trades_closed": sum(row["trades_closed"] or 0 for row in activity),
        "average_capital_utilization_pct": mean(utilization) if utilization else None,
        "worst_fold_max_drawdown_pct": max((row["max_drawdown_pct"] for row in activity), default=None),
    }


def _fully_observed(period: _Period, calendar: tuple[date, ...], last_observed: date) -> bool:
    last_weekday = period.stop - timedelta(days=1)
    while last_weekday.weekday() >= 5:
        last_weekday -= timedelta(days=1)
    if calendar[-1] < last_weekday:
        return False
    index = bisect_left(calendar, period.stop)
    return bool(index and last_observed >= calendar[index - 1])


def _cash_result(base: dict, initial_cash: float) -> dict:
    """Impose the prespecified no-fit cash policy with independent unchanged benchmarks."""
    result = dict.fromkeys(METRICS, 0)
    result.update(initial_equity=initial_cash, final_equity=initial_cash, win_rate_pct=None, fill_rate_pct=None,
                  benchmarks=base["benchmarks"], trades=[], unliquidated_positions=0)
    result["equity"] = [
        point | {"equity": initial_cash, "cash": initial_cash, "capital_deployed": 0.0, "utilization_pct": 0.0}
        for point in base["equity"]
    ]
    return result


def _training_score(subperiods: list[dict], enough_windows: int, config: ValidationConfig) -> dict:
    returns = [row["net_return_pct"] for row in subperiods if row.get("net_return_pct") is not None]
    drawdowns = [row["max_drawdown_pct"] for row in subperiods if row.get("net_return_pct") is not None]
    trades = sum(row["trades_closed"] or 0 for row in subperiods)
    enough_windows_resolved = enough_windows == len(returns)
    enough_trades = trades >= config.min_training_trades
    status = "eligible" if enough_windows_resolved and enough_trades else (
        "insufficient_resolved_training_subperiods" if not enough_windows_resolved else "insufficient_training_trades"
    )
    return {
        "status": status, "training_subperiods": len(subperiods), "resolved_subperiods": len(returns),
        "positive_subperiods": sum(value > 1e-12 for value in returns), "training_trades_closed": trades,
        "median_net_return_pct": median(returns) if returns else None,
        "median_max_drawdown_pct": median(drawdowns) if drawdowns else None,
    }


def run_validation(
    bars_by_symbol: Mapping[str, Sequence[PriceBar]], sessions: Sequence[date], *,
    primary_candidates: Iterable[str] | None = None,
    raw_turnover: Mapping[str, Mapping[date, float]] | None = None,
    costs: Costs = Costs(), config: ValidationConfig = ValidationConfig(),
    expected_bar_times: Mapping[date, Sequence] | None = None,
) -> ValidationResult:
    """Fit only on completed training blocks and retain every declared out-of-sample outcome."""
    calendar = tuple(sessions)
    if not calendar or any(left >= right for left, right in zip(calendar, calendar[1:])):
        raise ValueError("an independent ordered, unique session calendar is required")
    tape = BarTape(bars_by_symbol)
    if not tape.sessions:
        raise ValueError("at least one valid price bar is required")
    without_calendar = set(tape.sessions) - set(calendar)
    if without_calendar:
        raise ValueError(f"price date missing from calendar: {min(without_calendar)}")
    if tape.intraday != (expected_bar_times is not None):
        raise ValueError("intraday validation requires an explicit regular-session bar clock")
    candidates = frozenset(tape.symbols if primary_candidates is None else primary_candidates)
    symbols = tuple(sorted(set(tape.symbols) | candidates))
    daily = _organize_prices(bars_by_symbol, raw_turnover, expected_bar_times)
    first_observed, last_observed = tape.sessions[0], tape.sessions[-1]
    observed_start = bisect_left(calendar, first_observed)
    observed_stop = bisect_left(calendar, last_observed + timedelta(days=1))
    available_calendar = calendar[observed_start:observed_stop]
    start = date(first_observed.year, 1 + (first_observed.month - 1) // config.test_months * config.test_months, 1)
    while bisect_left(available_calendar, start) < config.screening_sessions:
        start = _add_months(start, config.test_months)
        if start > last_observed:
            break
    timing = "skip_first_intraday_bar" if tape.intraday else "daily_open_through_only"
    protocol = {
        "design_version": "quarterly-walk-forward-v1", "config": asdict(config), "base_costs": asdict(costs),
        "first_available_session": first_observed.isoformat(), "last_available_session": last_observed.isoformat(),
        "independent_calendar_sessions": len(available_calendar), "frequency": "intraday" if tape.intraday else "daily",
        "history_span_calendar_years": (last_observed - first_observed).days / 365.2425,
        "primary_policy": "fixed_primary", "fixed_params": asdict(PRIMARY),
        "adaptive_grid": [_param_fields(params, f"g{index:02d}") for index, params in enumerate(GRID, 1)],
        "diagnostic_grid": [_param_fields(params, param_id) for param_id, params in DIAGNOSTIC_GRID],
        "adaptive_selection": "Minimum training trades and all train subperiods resolved, then max median net return, min median drawdown, fixed grid order.",
        "cohort_basis": "supplied original-date cohort" if primary_candidates is not None else "supplied symbols, cohort dates unverified",
        "candidate_symbols": len(candidates), "diagnostic_symbols": len(symbols),
        "timing_stress": timing, "cost_stress": "2× spread, slippage and limit buffer, with unchanged FX and commission",
        "terminal_policy": "Start flat and exit where tradable on last expected close. Unresolved positions have a marked indicative return and a separate zero-recovery cash scenario before any unknown disposal cost. Both remain outside the main resolved-return distribution.",
        "benchmark_allocation": "One ready-open position per selected symbol. Matched sleeve=min(order budget, equal-weight sleeve); full sleeve=initial cash / universe size; pre-test exposure sleeve uses the fixed primary's session-weighted training close utilization across the same rolling screen process. Excess-return aggregates require complete benchmark opening allocations and observed terminal exits.",
        "aggregate_policy": "Cash resets at every test window. Mean/median fold returns summarize separate experiments. Dollar sums are descriptive, uncompounded.",
        "diagnostic_policy": "Every fixed grid combination per candidate and test fold. A one-symbol account uses the same initial cash and ticket budget as the portfolio, with at most one open position. No diagnostic result feeds either policy.",
        "market_regimes": "Benchmark period prices are realized labels only. Regimes do not select parameters or candidates.",
        "prior_results_context": "Original eight symbols and the v1 2026 holdout were examined previously. The algorithm is chronological, but this is not untouched prospective evidence.",
    }
    outcome = ValidationResult(protocol)
    screen_cache = {}
    train_cache = {}
    exposure_cache = {}

    def screen(cutoff: date):
        if cutoff not in screen_cache:
            screen_cache[cutoff] = _screen(cutoff, available_calendar, symbols, candidates, daily, costs, config)
        return screen_cache[cutoff]

    def assess(period, params, names, period_costs, *, details=False, benchmarks=False,
               delay=0, open_only=False, exposure=None):
        return simulate(
            tape, params, sessions=period.dates, previous_session=period.previous_session, universe=names,
            costs={symbol: period_costs[symbol] for symbol in names},
            initial_cash=config.initial_cash,
            trade_budget=config.trade_budget, details=details, benchmarks=benchmarks,
            expected_bar_times=expected_bar_times, entry_delay_bars=delay, require_open_entry=open_only,
            benchmark_exposure_fraction=exposure,
        )

    fold_number = 0
    while True:
        test_start = _add_months(start, config.train_months)
        if test_start > last_observed and fold_number:
            break
        fold_number += 1
        fold_id = f"f{fold_number:02d}"
        train = _period(available_calendar, start, test_start)
        test = _period(available_calendar, test_start, _add_months(test_start, config.test_months))
        period_fields = _window_fields(train, "train") | _window_fields(test, "test")
        fold_complete = bool(test.dates and _fully_observed(test, calendar, last_observed))
        if not fold_complete:
            status = "partial_test_excluded" if test.dates else "insufficient_test_coverage"
            outcome.folds.append({"fold_id": fold_id, **period_fields, "status": status})
            for policy in POLICIES:
                outcome.oos.append({"fold_id": fold_id, "policy": policy, **period_fields, "status": status,
                                    "net_return_pct": None, "net_pnl": None})
            for symbol in symbols:
                for param_id, params in DIAGNOSTIC_GRID:
                    outcome.diagnostics.append({"fold_id": fold_id, "symbol": symbol, **period_fields,
                                                **_param_fields(params, param_id), "status": status,
                                                "net_return_pct": None, "net_pnl": None})
            break

        regime = _market_regime(test, daily, config)
        test_names, test_costs, screen_rows = screen(test.start)
        outcome.universe.extend({"fold_id": fold_id, "phase": "test", **row} for row in screen_rows)
        train_periods = [_period(available_calendar, _add_months(train.start, month),
                                 _add_months(train.start, month + config.test_months))
                         for month in range(0, config.train_months, config.test_months)]
        train_occupied_sessions = 0.0
        train_sessions = 0
        has_screened_training_universe = False
        for period in train_periods:
            names, period_costs, _ = screen(period.start)
            if period.start not in exposure_cache:
                metrics = assess(period, PRIMARY, names, period_costs)
                exposure_cache[period.start] = metrics["average_capital_utilization_pct"] / 100
            train_occupied_sessions += exposure_cache[period.start] * len(period.dates)
            train_sessions += len(period.dates)
            has_screened_training_universe |= bool(names)
        train_fraction = (min(1.0, max(0.0, train_occupied_sessions / train_sessions))
                          if train_sessions and has_screened_training_universe else None)
        selections = []
        for index, params in enumerate(GRID, 1):
            param_id = f"g{index:02d}"
            subperiods = []
            for period in train_periods:
                names, period_costs, rows = screen(period.start)
                if index == 1:
                    outcome.universe.extend({"fold_id": fold_id, "phase": "train", **row} for row in rows)
                key = (period.start, param_id)
                if key not in train_cache:
                    measurements = _measure(assess(period, params, names, period_costs))
                    train_cache[key] = {**measurements, "status": _status(measurements, len(names)),
                                        "universe_size": len(names)}
                subperiod = {
                    "fold_id": fold_id, **_param_fields(params, param_id), **_window_fields(period, "subperiod"),
                    **train_cache[key],
                }
                subperiods.append(subperiod)
                outcome.training_subperiods.append(subperiod)
            score = _training_score(subperiods, len(train_periods), config)
            row = {"fold_id": fold_id, **_param_fields(params, param_id), **score, "selected": False}
            outcome.training.append(row)
            if score["status"] == "eligible":
                selections.append((row, params))
        selected_params, selected_id = None, "cash"
        if selections:
            best, selected_params = min(selections, key=lambda pair: (
                -pair[0]["median_net_return_pct"], pair[0]["median_max_drawdown_pct"], pair[0]["param_id"],
            ))
            best["selected"] = True
            selected_id = best["param_id"]

        outcome.folds.append({
            "fold_id": fold_id, **period_fields, **regime, "status": "complete", "universe_size": len(test_names),
            "test_universe": list(test_names), "adaptive_param_id": selected_id,
            "train_exposure_benchmark_fraction": train_fraction,
        })
        stress_cost = {symbol: replace(item, spread_bps=2 * item.spread_bps, slippage_bps=2 * item.slippage_bps,
                                       limit_buffer_bps=2 * item.limit_buffer_bps) for symbol, item in test_costs.items()}
        fixed = assess(test, PRIMARY, test_names, test_costs, details=True, benchmarks=True, exposure=train_fraction)
        adaptive = (assess(test, selected_params, test_names, test_costs, details=True, benchmarks=True,
                           exposure=train_fraction)
                    if selected_params else _cash_result(fixed, config.initial_cash))
        stress = assess(test, PRIMARY, test_names, stress_cost, details=True, benchmarks=True, exposure=train_fraction)
        timed = assess(test, PRIMARY, test_names, test_costs, details=True, benchmarks=True,
                       delay=int(tape.intraday), open_only=not tape.intraday, exposure=train_fraction)
        for policy, params, param_id, result in zip(
            POLICIES, (PRIMARY, selected_params, PRIMARY, PRIMARY), ("fixed", selected_id, "fixed", "fixed"),
            (fixed, adaptive, stress, timed),
        ):
            measurements = _measure(result)
            absent = "no_training_candidate" if policy == "adaptive_train_selected" and not selected_params else None
            identity = {"fold_id": fold_id, "policy": policy, **period_fields}
            outcome.oos.append({
                **identity, **_param_fields(params, param_id), **measurements, **regime,
                "universe_size": len(test_names), "status": _status(measurements, len(test_names), absent),
                "train_exposure_benchmark_fraction": train_fraction,
            })
            outcome.equity.extend({"fold_id": fold_id, "policy": policy, **row} for row in result["equity"])
            outcome.trades.extend({"fold_id": fold_id, "policy": policy, **row} for row in result["trades"])

        for row in screen_rows:
            symbol = row["symbol"]
            for param_id, params in DIAGNOSTIC_GRID:
                identity = {"fold_id": fold_id, "symbol": symbol, **period_fields,
                            **_param_fields(params, param_id), "primary_cohort": row["primary_cohort"],
                            "portfolio_selected": row["selected"], "screen_status": row["status"]}
                if row["criteria_eligible"]:
                    metrics = _measure(assess(test, params, (symbol,), test_costs))
                    outcome.diagnostics.append(identity | metrics | {"status": _status(metrics, 1)})
                else:
                    outcome.diagnostics.append(identity | {"status": "ineligible_at_cutoff", "net_return_pct": None,
                                                           "net_pnl": None})
        start = _add_months(start, config.test_months)

    for policy in POLICIES:
        rows = [row for row in outcome.oos if row["policy"] == policy]
        outcome.summary.append(_summary(rows, group=(policy,)))
        regimes = sorted({row["regime"] for row in rows if "regime" in row})
        for regime in regimes:
            outcome.regimes.append(_summary([row for row in rows if row.get("regime") == regime], group=(policy, regime)))
    return outcome
