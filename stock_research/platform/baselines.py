"""Offline, synthetic GBP controls for the investment research platform."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, DecimalException, localcontext


DecimalInput = Decimal | float | int | str
ZERO = Decimal("0")
ONE = Decimal("1")
HUNDRED = Decimal("100")
BASIS_POINTS = Decimal("10000")


def _decimal(value: DecimalInput, label: str) -> Decimal:
    if type(value) not in (Decimal, float, int, str):
        raise ValueError(f"{label} must be a finite decimal number.")
    try:
        number = Decimal(str(value))
    except DecimalException as error:
        raise ValueError(f"{label} must be a finite decimal number.") from error
    if not number.is_finite():
        raise ValueError(f"{label} must be a finite decimal number.")
    return number


def _session(value: date) -> None:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise ValueError("Each session must be a calendar date.")


@dataclass(frozen=True, slots=True)
class GBPBar:
    session: date
    open_gbp: DecimalInput
    close_gbp: DecimalInput

    def __post_init__(self):
        _session(self.session)
        for field in ("open_gbp", "close_gbp"):
            price = _decimal(getattr(self, field), field)
            if price <= ZERO:
                raise ValueError(f"{field} must be positive.")
            object.__setattr__(self, field, price)


@dataclass(frozen=True, slots=True)
class CashFlow:
    session: date
    amount_gbp: DecimalInput

    def __post_init__(self):
        _session(self.session)
        amount = _decimal(self.amount_gbp, "amount_gbp")
        if amount <= ZERO:
            raise ValueError("Contributions must be positive.")
        object.__setattr__(self, "amount_gbp", amount)


def _require_ordered(sessions: Sequence[date], label: str) -> None:
    for session in sessions:
        _session(session)
    if any(first >= second for first, second in zip(sessions, sessions[1:])):
        raise ValueError(f"{label} must be unique and strictly increasing.")


def _basis_points(value: DecimalInput, label: str) -> Decimal:
    number = _decimal(value, label)
    if not ZERO <= number < BASIS_POINTS:
        raise ValueError(f"{label} must be in [0, 10000).")
    return number


def _allocate_initial(initial: Decimal, slots: tuple[date, ...], installments: int) -> dict[date, Decimal]:
    if not initial or not slots:
        return {}
    standard = initial / Decimal(installments)
    available = initial
    allocations = {}
    for installment, session in enumerate(slots, 1):
        budget = available if installment == installments else standard
        allocations[session] = budget
        available -= budget
    return allocations


def time_weighted_factor(
    previous_equity: Decimal, opening_equity: Decimal, flow: Decimal, closing_equity: Decimal
) -> Decimal:
    """Link returns around a session-open flow, starting at the first funding."""
    if previous_equity == ZERO:
        return closing_equity / flow
    if flow:
        return opening_equity / previous_equity * (closing_equity / (opening_equity + flow))
    return closing_equity / previous_equity


def _baseline(bars, initial, deposits, initial_buys, invest_deposits, entry_rate, terminal_rate):
    cash = previous_equity = initial
    shares = total_notional = total_entry_cost = utilization_sum = max_drawdown = ZERO
    twr = peak_twr = ONE
    trades, trace = [], []
    for bar in bars:
        session = bar.session
        flow = deposits.get(session, ZERO)
        opening_risk_value = shares * bar.open_gbp
        opening_equity = cash + (opening_risk_value - opening_risk_value * terminal_rate)
        deposit_buy = flow if invest_deposits else ZERO
        initial_buy = initial_buys.get(session, ZERO)
        cash += flow - deposit_buy
        budget = deposit_buy + initial_buy
        if budget:
            notional = budget / (ONE + entry_rate)
            fee = budget - notional
            quantity = notional / bar.open_gbp
            shares += quantity
            cash -= initial_buy
            total_notional += notional
            total_entry_cost += fee
            trades.append({
                "session": session.isoformat(), "side": "buy", "price_gbp": bar.open_gbp,
                "shares": quantity, "cash_debit_gbp": budget, "notional_gbp": notional,
                "entry_cost_gbp": fee, "initial_cash_used_gbp": initial_buy,
                "external_cash_used_gbp": deposit_buy,
            })
        gross_risk_value = shares * bar.close_gbp
        terminal_cost = gross_risk_value * terminal_rate
        net_risk_value = gross_risk_value - terminal_cost
        equity = cash + net_risk_value
        twr *= time_weighted_factor(previous_equity, opening_equity, flow, equity)
        peak_twr = max(peak_twr, twr)
        drawdown = ONE - twr / peak_twr
        max_drawdown = max(max_drawdown, drawdown)
        utilization = net_risk_value / equity
        utilization_sum += utilization
        trace.append({
            "session": session.isoformat(), "external_cash_flow_gbp": flow,
            "opening_net_equity_pre_flow_gbp": opening_equity, "cash_gbp": cash,
            "shares": shares, "net_liquidation_equity_gbp": equity,
            "gross_risk_value_gbp": gross_risk_value, "estimated_exit_cost_gbp": terminal_cost,
            "twr_index": twr, "drawdown_pct": HUNDRED * drawdown,
            "capital_utilization_pct": HUNDRED * utilization,
        })
        previous_equity = equity
    contributed = initial + sum(deposits.values(), ZERO)
    last = trace[-1]
    return {
        "terminal_net_wealth_gbp": last["net_liquidation_equity_gbp"], "terminal_cash_gbp": cash,
        "terminal_shares": shares, "terminal_exit_cost_gbp": last["estimated_exit_cost_gbp"],
        "total_external_capital_gbp": contributed, "net_pnl_gbp": equity - contributed,
        "twr_pct": HUNDRED * (twr - ONE), "max_drawdown_pct": HUNDRED * max_drawdown,
        "average_capital_utilization_pct": HUNDRED * utilization_sum / len(bars),
        "terminal_capital_utilization_pct": last["capital_utilization_pct"],
        "trade_count": len(trades), "turnover_notional_gbp": total_notional,
        "turnover_pct_deposited_capital": HUNDRED * total_notional / contributed,
        "total_entry_cost_gbp": total_entry_cost, "trades": trades, "daily_trace": trace,
    }


def _json_values(value):
    if isinstance(value, Decimal):
        if value.is_zero():
            return "0"
        decimal_text = format(value, "f") if -40 <= value.adjusted() <= 40 else str(value)
        if "." in decimal_text and "E" not in decimal_text.upper():
            return decimal_text.rstrip("0").rstrip(".")
        return decimal_text
    if isinstance(value, dict):
        return {key: _json_values(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_values(item) for item in value]
    return value


def compare_baselines(
    bars: Sequence[GBPBar],
    *,
    initial_gbp: DecimalInput,
    dca_sessions: Sequence[date],
    contributions: Sequence[CashFlow] = (),
    dca_initial_installments: int | None = None,
    entry_cost_bps: DecimalInput = 0,
    terminal_cost_bps: DecimalInput = 0,
    evidence_label: str = "caller_supplied_synthetic_gbp_prices",
) -> dict:
    """Run all three funded controls using one explicit synthetic GBP price path.

    External deposits arrive at session open and the two risky controls invest
    them at the same opening price. An unfunded opening balance requires a
    contribution at the first observed open. Staged DCA divides starting
    capital over a fixed number of installments, normally the number of
    supplied slots. Give an explicit installment count if the horizon ends
    before all scheduled purchases. Daily TWR links the pre-flow opening and
    post-flow closing subperiods. Every risky position is marked at net
    liquidation value. JSON uses decimal strings for measured values.
    """
    observed = tuple(bars)
    flows = tuple(contributions)
    slots = tuple(dca_sessions)
    if len(observed) < 2 or any(not isinstance(bar, GBPBar) for bar in observed):
        raise ValueError("Supply at least two synthetic GBPBar observations.")
    if any(not isinstance(flow, CashFlow) for flow in flows):
        raise ValueError("Supply contributions as CashFlow records.")
    if not isinstance(evidence_label, str) or not evidence_label.strip():
        raise ValueError("Supply a nonempty evidence label for the synthetic price path.")
    sessions = tuple(bar.session for bar in observed)
    _require_ordered(sessions, "Bar sessions")
    _require_ordered(slots, "DCA slots")
    _require_ordered(tuple(flow.session for flow in flows), "Contribution sessions")
    recorded_sessions = set(sessions)
    if not set(slots).issubset(recorded_sessions):
        raise ValueError("Every DCA slot requires a matching opening price.")
    if any(flow.session not in recorded_sessions for flow in flows):
        raise ValueError("Every contribution requires a matching opening price.")
    initial = _decimal(initial_gbp, "initial_gbp")
    deposits = {flow.session: flow.amount_gbp for flow in flows}
    if initial < ZERO or (initial == ZERO and sessions[0] not in deposits):
        raise ValueError("Use positive initial capital or fund a zero balance at the first observed open.")
    installments = len(slots)
    if dca_initial_installments is None:
        if initial and installments < 2:
            raise ValueError("Supply at least two staged DCA slots.")
    else:
        installments = dca_initial_installments
        if type(installments) is not int or installments < 2 or len(slots) > installments:
            raise ValueError("DCA installments must be an integer of at least two and cover all observed slots.")
    entry_bps = _basis_points(entry_cost_bps, "entry_cost_bps")
    terminal_bps = _basis_points(terminal_cost_bps, "terminal_cost_bps")

    try:
        with localcontext() as context:
            context.prec = 40
            entry = entry_bps / BASIS_POINTS
            terminal = terminal_bps / BASIS_POINTS
            methods = {
                "cash": ({}, False),
                "buy_and_hold": ({observed[0].session: initial}, True),
                "staged_dca": (_allocate_initial(initial, slots, installments), True),
            }
            result = {
                "currency": "GBP",
                "evidence": {"kind": "synthetic", "label": evidence_label, "market_observations": False},
                "assumptions": {
                    "cash_interest_pct": ZERO, "entry_cost_bps": entry_bps, "terminal_cost_bps": terminal_bps,
                    "cost_basis": "opening trade notional and closing liquidation value",
                    "entry_timing": "session open", "external_cash_flow_timing": "session open",
                    "risk_valuation": "closing price less modeled exit cost",
                    "return_method": "time weighted with pre-flow opening valuation",
                    "drawdown_basis": "closing time-weighted index",
                    "capital_utilization_basis": "closing net risk value divided by closing net wealth",
                    "turnover_basis": "purchase notional divided by starting capital plus contributions",
                },
                "inputs": {
                    "initial_gbp": initial,
                    "dca_sessions": [session.isoformat() for session in slots],
                    "contributions": [{"session": flow.session.isoformat(), "amount_gbp": flow.amount_gbp}
                                      for flow in flows],
                    "bars": [{"session": bar.session.isoformat(), "open_gbp": bar.open_gbp,
                              "close_gbp": bar.close_gbp} for bar in observed],
                },
                "results": {
                    label: _baseline(observed, initial, deposits, allocation, invest_deposits, entry, terminal)
                    for label, (allocation, invest_deposits) in methods.items()
                },
            }
            if dca_initial_installments is not None:
                result["inputs"]["dca_initial_installments"] = installments
            return _json_values(result)
    except DecimalException as error:
        raise ValueError("Baseline arithmetic exceeds the supported decimal range.") from error


def synthetic_example() -> dict:
    """Reproduce a four-session scenario and include its input ledger."""
    days = (date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 4), date(2024, 1, 5))
    prices = ((10, 10), (8, 8), (10, 12), (8, 8))
    bars = [GBPBar(session, opening, closing) for session, (opening, closing) in zip(days, prices)]
    return compare_baselines(
        bars, initial_gbp=300, dca_sessions=days[:3], contributions=(CashFlow(days[2], 60),),
        terminal_cost_bps=100, evidence_label="built_in_gbp_fixture_v1",
    )
