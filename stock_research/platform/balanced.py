"""Continuous, synthetic GBP replay of the quarterly 60/40 research rule."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal, DecimalException, localcontext

from .baselines import (
    BASIS_POINTS, HUNDRED, ONE, ZERO, CashFlow, DecimalInput, GBPBar,
    _basis_points, _decimal, _json_values, _require_ordered, time_weighted_factor,
)


_WEIGHTS = {"equity": Decimal("0.6"), "bond": Decimal("0.4")}
_DRIFT = Decimal("0.05")
_ROUNDING_TOLERANCE = Decimal("1e-34")


class _Holdings:
    def __init__(self, initial, entry_rate, exit_rate):
        self.cash = initial
        self.shares = dict.fromkeys(_WEIGHTS, ZERO)
        self.entry_rate = entry_rate
        self.exit_rate = exit_rate
        self.trades = []

    def values(self, prices):
        return {asset: shares * prices[asset] for asset, shares in self.shares.items()}

    def mark(self, prices):
        gross_assets = sum(self.values(prices).values(), ZERO)
        exit_cost = gross_assets * self.exit_rate
        return gross_assets, exit_cost, self.cash + (gross_assets - exit_cost)

    def buy(self, asset, budget, price, session, reason, signal_session):
        if budget <= ZERO:
            return
        notional = budget / (ONE + self.entry_rate)
        shares = notional / price
        self.cash -= budget
        self.shares[asset] += shares
        self.trades.append({
            "session": session, "asset": asset, "side": "buy", "price_gbp": price, "shares": shares,
            "notional_gbp": notional, "entry_cost_gbp": budget - notional, "exit_cost_gbp": ZERO,
            "cash_debit_gbp": budget, "cash_credit_gbp": ZERO, "reason": reason,
            "signal_session": signal_session,
        })

    def sell(self, asset, amount, price, session, signal_session):
        shares = min(self.shares[asset], amount / price)
        if shares <= ZERO:
            return
        notional = shares * price
        fee = notional * self.exit_rate
        self.cash += notional - fee
        self.shares[asset] -= shares
        self.trades.append({
            "session": session, "asset": asset, "side": "sell", "price_gbp": price, "shares": shares,
            "notional_gbp": notional, "entry_cost_gbp": ZERO, "exit_cost_gbp": fee,
            "cash_debit_gbp": ZERO, "cash_credit_gbp": notional - fee,
            "reason": "quarterly_rebalance", "signal_session": signal_session,
        })


def _allocate(holdings, prices, session, reason, signal_session=None):
    values = holdings.values(prices)
    buy_multiplier = ONE + holdings.entry_rate
    sell_multiplier = ONE - holdings.exit_rate
    buy_notional = holdings.cash / buy_multiplier
    total = sum(values.values(), ZERO)
    equity_buy = _WEIGHTS["equity"] * (total + buy_notional) - values["equity"]
    if signal_session is None or ZERO <= equity_buy <= buy_notional:
        equity_budget = min(holdings.cash, max(ZERO, equity_buy * buy_multiplier))
    elif not holdings.cash and abs(equity_buy) <= total * _ROUNDING_TOLERANCE:
        return
    else:
        sell_asset, buy_asset = ("equity", "bond") if equity_buy < ZERO else ("bond", "equity")
        # The post-cost asset value satisfies cash + net sale proceeds = all-in buy debit.
        post_cost_value = (
            holdings.cash + values[sell_asset] * sell_multiplier + values[buy_asset] * buy_multiplier
        ) / (_WEIGHTS[sell_asset] * sell_multiplier + _WEIGHTS[buy_asset] * buy_multiplier)
        sale_notional = values[sell_asset] - _WEIGHTS[sell_asset] * post_cost_value
        holdings.sell(sell_asset, sale_notional, prices[sell_asset], session, signal_session)
        equity_budget = holdings.cash if buy_asset == "equity" else ZERO
    holdings.buy("equity", equity_budget, prices["equity"], session, reason, signal_session)
    holdings.buy("bond", holdings.cash, prices["bond"], session, reason, signal_session)


def _audit_quarter(session: str, closing_values: dict) -> dict:
    total = sum(closing_values.values(), ZERO)
    equity_weight = closing_values["equity"] / total
    triggered = abs(equity_weight - _WEIGHTS["equity"]) >= _DRIFT
    return {
        "signal_session": session, "status": "pending_next_open" if triggered else "within_band",
        "observed_equity_weight_pct": HUNDRED * equity_weight,
        "observed_bond_weight_pct": HUNDRED * (ONE - equity_weight), "execution_session": None,
        "equity_drift_pct_points": HUNDRED * (equity_weight - _WEIGHTS["equity"]),
        "trades_at_next_open": None,
    }


def _run(equities, bonds, initial, deposits, quarter_ends, entry_bps, exit_bps):
    holdings = _Holdings(initial, entry_bps / BASIS_POINTS, exit_bps / BASIS_POINTS)
    previous_equity = initial
    twr = peak_twr = ONE
    max_drawdown = total_utilization = ZERO
    trace, decisions = [], []
    pending = None
    for index, (equity_bar, bond_bar) in enumerate(zip(equities, bonds)):
        day = equity_bar.session
        session = day.isoformat()
        opening = {"equity": equity_bar.open_gbp, "bond": bond_bar.open_gbp}
        closing = {"equity": equity_bar.close_gbp, "bond": bond_bar.close_gbp}
        flow = deposits.get(day, ZERO)
        _, _, prior_flow_mark = holdings.mark(opening)
        holdings.cash += flow
        if pending is not None:
            before = len(holdings.trades)
            _allocate(holdings, opening, session, "quarterly_rebalance", pending["signal_session"])
            trades = len(holdings.trades) - before
            pending.update(status="executed" if trades else "at_target_on_next_open",
                           execution_session=session, trades_at_next_open=trades)
            pending = None
        elif holdings.cash:
            reason = "initial_allocation" if index == 0 else "contribution_allocation"
            _allocate(holdings, opening, session, reason)

        gross, estimated_exit, net_wealth = holdings.mark(closing)
        closing_values = holdings.values(closing)
        twr *= time_weighted_factor(previous_equity, prior_flow_mark, flow, net_wealth)
        peak_twr = max(peak_twr, twr)
        drawdown = ONE - twr / peak_twr
        max_drawdown = max(max_drawdown, drawdown)
        utilization = (gross - estimated_exit) / net_wealth
        total_utilization += utilization
        if day in quarter_ends:
            decision = _audit_quarter(session, closing_values)
            decisions.append(decision)
            if decision["status"] == "pending_next_open":
                pending = decision
        trace.append({
            "session": session, "external_cash_flow_gbp": flow, "opening_net_equity_pre_flow_gbp": prior_flow_mark,
            "cash_gbp": holdings.cash, "shares": holdings.shares.copy(), "gross_risk_value_gbp": gross,
            "gross_equity_value_gbp": closing_values["equity"], "gross_bond_value_gbp": closing_values["bond"],
            "equity_weight_pct": HUNDRED * closing_values["equity"] / gross,
            "net_liquidation_equity_gbp": net_wealth, "estimated_exit_cost_gbp": estimated_exit,
            "twr_index": twr, "drawdown_pct": HUNDRED * drawdown,
            "capital_utilization_pct": HUNDRED * utilization,
            "pending_signal_session": pending["signal_session"] if pending else None,
        })
        previous_equity = net_wealth
    costs_entry = sum((trade["entry_cost_gbp"] for trade in holdings.trades), ZERO)
    costs_exit = sum((trade["exit_cost_gbp"] for trade in holdings.trades), ZERO)
    turnover = sum((trade["notional_gbp"] for trade in holdings.trades), ZERO)
    external_capital = initial + sum(deposits.values(), ZERO)
    final = trace[-1]
    return {
        "terminal_net_wealth_gbp": final["net_liquidation_equity_gbp"], "terminal_cash_gbp": holdings.cash,
        "terminal_shares": holdings.shares, "terminal_exit_cost_gbp": final["estimated_exit_cost_gbp"],
        "total_external_capital_gbp": external_capital, "net_pnl_gbp": previous_equity - external_capital,
        "twr_pct": HUNDRED * (twr - ONE), "max_drawdown_pct": HUNDRED * max_drawdown,
        "average_capital_utilization_pct": HUNDRED * total_utilization / len(trace),
        "terminal_capital_utilization_pct": final["capital_utilization_pct"],
        "trade_count": len(holdings.trades), "turnover_notional_gbp": turnover,
        "turnover_pct_deposited_capital": HUNDRED * turnover / external_capital,
        "total_entry_cost_gbp": costs_entry, "total_exit_trade_cost_gbp": costs_exit,
        "total_trade_cost_gbp": costs_entry + costs_exit,
        "trades": holdings.trades, "daily_trace": trace, "decisions": decisions, "pending_rebalance": pending,
        "currency": "GBP", "evidence": {"kind": "synthetic", "market_observations": False},
        "assumptions": {
            "target_equity_pct": HUNDRED * _WEIGHTS["equity"], "target_bond_pct": HUNDRED * _WEIGHTS["bond"],
            "drift_threshold_pct_points": HUNDRED * _DRIFT, "entry_cost_bps": entry_bps, "exit_cost_bps": exit_bps,
            "contribution_allocation": "fill the underweight from current opening marks using purchases only",
            "signal_allocation_basis": "observed closing market values of the two invested sleeves",
            "execution_timing": "next observed common open after a scheduled closing signal",
            "turnover_basis": "gross buy and sell notional divided by starting capital plus contributions",
            "risk_valuation": "closing market value less estimated sell cost with positions carried through the final mark",
        },
    }


def simulate_balanced(
    equity_bars: Sequence[GBPBar],
    bond_bars: Sequence[GBPBar],
    *,
    initial_gbp: DecimalInput,
    quarter_end_sessions: Sequence[date],
    contributions: Sequence[CashFlow] = (),
    entry_cost_bps: DecimalInput = 0,
    exit_cost_bps: DecimalInput = 0,
) -> dict:
    """Replay the fixed 60/40 threshold rule on paired synthetic price paths."""
    equity = tuple(equity_bars)
    bond = tuple(bond_bars)
    flows = tuple(contributions)
    quarter_ends = tuple(quarter_end_sessions)
    if not equity or not bond or any(not isinstance(bar, GBPBar) for bar in equity + bond):
        raise ValueError("Supply synthetic GBP bars for both sleeves.")
    days = tuple(bar.session for bar in equity)
    _require_ordered(days, "Equity bar sessions")
    if days != tuple(bar.session for bar in bond):
        raise ValueError("Both sleeves must share the same ordered sessions.")
    if any(not isinstance(flow, CashFlow) for flow in flows):
        raise ValueError("Supply contributions as CashFlow records.")
    _require_ordered(tuple(flow.session for flow in flows), "Contribution sessions")
    _require_ordered(quarter_ends, "Quarter-end sessions")
    observed_days = set(days)
    if not set(quarter_ends).issubset(observed_days):
        raise ValueError("Each quarter-end check requires an observed common session.")
    if any(flow.session not in observed_days for flow in flows):
        raise ValueError("Every contribution requires an observed common session.")
    deposits = {flow.session: flow.amount_gbp for flow in flows}
    initial = _decimal(initial_gbp, "initial_gbp")
    if initial < ZERO or (not initial and days[0] not in deposits):
        raise ValueError("Supply positive starting capital or a first-session contribution with zero starting capital.")
    entry_bps = _basis_points(entry_cost_bps, "entry_cost_bps")
    exit_bps = _basis_points(exit_cost_bps, "exit_cost_bps")
    try:
        with localcontext() as context:
            context.prec = 40
            return _json_values(_run(equity, bond, initial, deposits, set(quarter_ends), entry_bps, exit_bps))
    except DecimalException as error:
        raise ValueError("Balanced replay arithmetic exceeds the supported decimal range.") from error
