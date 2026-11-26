"""Generate public, deterministic, fictitious OHLCV input for the research CLI."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import random
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

SEED = 608112
SYMBOLS = ("DEMOA", "DEMOB", "DEMOC", "DEMOD", "DEMOE", "DEMOG", "DEMOMKT")
START = date(2020, 10, 1)
END = date(2024, 12, 31)


def generate(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    daily = output / "synthetic-daily.csv"
    minute = output / "synthetic-15min.csv"
    manifest = output / "synthetic-provenance.json"
    calendar = output / "synthetic-calendar.csv"
    if any(path.exists() for path in (daily, minute, manifest, calendar)):
        raise FileExistsError("Use a new output directory to preserve the existing example.")
    rng = random.Random(SEED)
    closes = {name: 24.0 + 22 * i for i, name in enumerate(SYMBOLS)}
    days = [START + timedelta(days=offset) for offset in range((END - START).days + 1)]
    sessions = [day for day in days if day.weekday() < 5]
    fields = ["symbol", "date", "open", "high", "low", "close", "volume"]
    with daily.open("w", newline="", encoding="utf-8") as daily_out, \
         minute.open("w", newline="", encoding="utf-8") as minute_out, \
         calendar.open("w", newline="", encoding="utf-8") as calendar_out:
        daily_writer = csv.DictWriter(daily_out, fieldnames=fields, lineterminator="\n")
        minute_writer = csv.DictWriter(minute_out, fieldnames=fields + ["timestamp"], lineterminator="\n")
        calendar_writer = csv.writer(calendar_out, lineterminator="\n")
        daily_writer.writeheader()
        minute_writer.writeheader()
        calendar_writer.writerow(("date", "open_et", "close_et"))
        for index, day in enumerate(sessions):
            calendar_writer.writerow((day, "09:30", "16:00"))
            regime = (index // 100) % 4
            trend = (0.0015, -0.002, 0.0005, -0.0003)[regime]
            common = rng.gauss(trend, (0.011, 0.021, 0.007, 0.014)[regime])
            for i, symbol in enumerate(SYMBOLS):
                previous = closes[symbol]
                opening = previous * math.exp(rng.gauss(common * 0.35, 0.005 + i * 0.0002))
                closing = previous * math.exp(common + rng.gauss(0, 0.009 + (i % 3) * 0.005))
                if index % (15 + i) == 7:
                    closing *= 0.975
                high = max(opening, closing) * (1 + abs(rng.gauss(0.007 + i * 0.002, 0.006)))
                low = min(opening, closing) / (1 + abs(rng.gauss(0.007 + i * 0.002, 0.006)))
                volume = (160_000 if i == 4 else 2_000_000 + i * 475_000) + rng.randrange(50_000)
                closes[symbol] = closing
                daily_writer.writerow(_row(symbol, day, opening, high, low, closing, volume))
                if day >= date(2024, 12, 2):
                    # December is standard time. Every regular-session interval is present.
                    instant = datetime.combine(day, time(14, 30), timezone.utc)
                    turning_points = (opening, low, high, closing) if (index + i) % 2 else (opening, high, low, closing)
                    points = _interpolate(turning_points)
                    for j, (left, right) in enumerate(zip(points, points[1:])):
                        quote = _row(symbol, day, left, max(left, right), min(left, right), right,
                                     volume // 26 + (j < volume % 26))
                        quote["timestamp"] = (instant + timedelta(minutes=15 * j)).isoformat()
                        minute_writer.writerow(quote)
    manifest.write_text(json.dumps({
        "synthetic": True, "seed": SEED, "symbols": SYMBOLS, "start": START.isoformat(),
        "end": END.isoformat(), "sessions": len(sessions),
        "note": "Fictitious tickers and weekday sessions. Intraday is a deterministic interpolation for tests.",
        "files_sha256": {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                         for path in (daily, minute, calendar)},
    }, indent=2) + "\n", encoding="utf-8")


def _row(symbol, day, opening, high, low, closing, volume):
    return {"symbol": symbol, "date": day, "open": f"{opening:.8f}", "high": f"{high:.8f}",
            "low": f"{low:.8f}", "close": f"{closing:.8f}", "volume": volume}


def _interpolate(values):
    segment_lengths = (9, 9, 8)
    points = [values[0]]
    for start, end, steps in zip(values, values[1:], segment_lengths):
        points.extend(start + (end - start) * fraction / steps for fraction in range(1, steps + 1))
    return points


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    generate(parser.parse_args().out)
