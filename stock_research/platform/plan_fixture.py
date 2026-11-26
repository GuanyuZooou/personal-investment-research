"""Deterministic, fictional GBP equity and bond prices for the offline plan loop."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Context, Decimal, ROUND_HALF_EVEN, localcontext

from .baselines import BASIS_POINTS, ONE, ZERO, CashFlow, DecimalInput, GBPBar, _decimal


FIXTURE_VERSION = "synthetic_gbp_paired_weekday_v1"
START_YEAR = 2020
MAX_HORIZON_MONTHS = 360
DCA_PLANNED_SLOTS = 6
_PRICE_QUANTUM = Decimal("0.000001")

# Fictional per-session stock and bond moves, in basis points, before noise.
# Each pair lasts a calendar quarter. The first four quarters deliberately
# exercise divergent returns, simultaneous declines, and a recovery.
_QUARTER_MOVES = ((37, -4), (-51, 8), (-20, -13), (34, 5), (7, 2), (-4, 12), (27, 3), (-28, 7))
_EQUITY_GAPS = (0, -13, 8, -5, 19, 1, -7, 4)
_EQUITY_NOISE = (-28, 17, 9, -15, 28, -5, 12, -18, 1)
_BOND_GAPS = (0, 4, -6, 2, 1, -2, -1)
_BOND_NOISE = (-6, -1, 4, -3, 3, 5, -2)


@dataclass(frozen=True, slots=True)
class PlanFixture:
    equity_bars: tuple[GBPBar, ...]
    bond_bars: tuple[GBPBar, ...]
    quarter_end_sessions: tuple[date, ...]
    contributions: tuple[CashFlow, ...]
    dca_sessions: tuple[date, ...]
    dca_planned_slots: int = DCA_PLANNED_SLOTS
    evidence_label: str = FIXTURE_VERSION


def _month_sessions(month_index: int) -> tuple[date, ...]:
    year_offset, zero_based_month = divmod(month_index, 12)
    year, month = START_YEAR + year_offset, zero_based_month + 1
    first = date(year, month, 1)
    calendar_days = (first + timedelta(days=offset) for offset in range(monthrange(year, month)[1]))
    return tuple(day for day in calendar_days if day.weekday() < 5)


def _price_bar(day: date, previous_close: Decimal, gap_bps: int, move_bps: int) -> GBPBar:
    opening = (previous_close * (ONE + gap_bps / BASIS_POINTS)).quantize(_PRICE_QUANTUM)
    closing = (opening * (ONE + move_bps / BASIS_POINTS)).quantize(_PRICE_QUANTUM)
    return GBPBar(day, opening, closing)


def build_plan_fixture(horizon_months: int, monthly_contribution_gbp: DecimalInput) -> PlanFixture:
    """Build 1–360 complete calendar months from January 2020.

    Each Monday–Friday is an eligible synthetic session, including real-market
    holidays. Bars, quarter dates, contributions, and DCA dates are horizon-stable
    prefixes. Monthly contributions arrive at the first observed open. DCA has
    six planned monthly openings, even if some follow the observation horizon.
    The final quarter-end close can be recorded without a subsequent open.
    """
    if type(horizon_months) is not int or not 1 <= horizon_months <= MAX_HORIZON_MONTHS:
        raise ValueError(f"Synthetic plan horizon must be 1–{MAX_HORIZON_MONTHS} whole months.")
    contribution = _decimal(monthly_contribution_gbp, "monthly_contribution_gbp")
    if contribution < ZERO:
        raise ValueError("Monthly contribution must be nonnegative.")

    equity_bars, bond_bars, quarters, contributions, dca = [], [], [], [], []
    equity_close, bond_close = Decimal("100"), Decimal("100")
    with localcontext(Context(prec=40, rounding=ROUND_HALF_EVEN)):
        for month_index in range(horizon_months):
            days = _month_sessions(month_index)
            if contribution:
                contributions.append(CashFlow(days[0], contribution))
            if month_index < DCA_PLANNED_SLOTS:
                dca.append(days[0])
            if (month_index + 1) % 3 == 0:
                quarters.append(days[-1])

            equity_drift, bond_drift = _QUARTER_MOVES[(month_index // 3) % len(_QUARTER_MOVES)]
            for day in days:
                index = len(equity_bars)
                equity = _price_bar(day, equity_close, _EQUITY_GAPS[index % len(_EQUITY_GAPS)],
                                    equity_drift + _EQUITY_NOISE[index % len(_EQUITY_NOISE)])
                bond = _price_bar(day, bond_close, _BOND_GAPS[index % len(_BOND_GAPS)],
                                  bond_drift + _BOND_NOISE[index % len(_BOND_NOISE)])
                equity_bars.append(equity)
                bond_bars.append(bond)
                equity_close, bond_close = equity.close_gbp, bond.close_gbp

    return PlanFixture(tuple(equity_bars), tuple(bond_bars), tuple(quarters), tuple(contributions), tuple(dca))
