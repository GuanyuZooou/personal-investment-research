"""NYSE cash-equity regular sessions for the dated research window."""

from datetime import date, timedelta


CALENDAR_SOURCES = (
    "https://ir.theice.com/press/news-details/2020/NYSE-Group-Announces-2021-2022-and-2023-Holiday-and-Early-Closings-Calendar/default.aspx",
    "https://ir.theice.com/press/news-details/2021/NYSE-Group-Announces-2022-2023-and-2024-Holiday-and-Early-Closings-Calendar/default.aspx",
    "https://ir.theice.com/press/news-details/2023/NYSE-Group-Announces-2024-2025-and-2026-Holiday-and-Early-Closings-Calendar/default.aspx",
    "https://www.nyse.com/publicdocs/nyse/markets/american-options/rule-interpretations/2025/National_Day_of_Mourning_20250102.pdf",
)

_HOLIDAYS = {
    2021: "01-01 01-18 02-15 04-02 05-31 07-05 09-06 11-25 12-24",
    2022: "01-17 02-21 04-15 05-30 06-20 07-04 09-05 11-24 12-26",
    2023: "01-02 01-16 02-20 04-07 05-29 06-19 07-04 09-04 11-23 12-25",
    2024: "01-01 01-15 02-19 03-29 05-27 06-19 07-04 09-02 11-28 12-25",
    2025: "01-01 01-09 01-20 02-17 04-18 05-26 06-19 07-04 09-01 11-27 12-25",
    2026: "01-01 01-19 02-16 04-03 05-25 06-19 07-03 09-07 11-26 12-25",
}

_EARLY = {
    2021: "11-26", 2022: "11-25", 2023: "07-03 11-24",
    2024: "07-03 11-29 12-24", 2025: "07-03 11-28 12-24", 2026: "11-27 12-24",
}


def regular_sessions(start: date, end: date) -> dict[date, tuple[str, str]]:
    """Return date and Eastern wall-clock session open/close, in ascending order."""
    if start > end or start.year not in _HOLIDAYS or end.year not in _HOLIDAYS:
        raise ValueError("The explicit exchange calendar covers 2021 through 2026.")
    sessions = {}
    day = start
    while day <= end:
        month_day = day.isoformat()[5:]
        if day.weekday() < 5 and month_day not in _HOLIDAYS[day.year].split():
            close = "13:00" if month_day in _EARLY[day.year].split() else "16:00"
            sessions[day] = ("09:30", close)
        day += timedelta(days=1)
    return sessions
