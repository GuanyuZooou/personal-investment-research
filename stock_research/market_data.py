"""USD market data from read-only Alpaca endpoints, local CSV, or synthetic demo data."""

from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import random
import re
import tempfile
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from http.client import HTTPException
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .engine import Bar


DEFAULT_SYMBOLS = ("NVDA", "GOOGL", "AMD", "TSM", "AMZN", "MSFT", "SBUX", "QQQ")
ALPACA_HISTORY_SOURCE = "Alpaca SIP 日线（美元，拆股复权）"
ALPACA_QUOTE_SOURCE = "Alpaca IEX 单交易所买卖报价（美元）"
DEMO_SOURCE = "合成演示数据（虚构）"

_UTC = timezone.utc
_DAY = timedelta(days=1)
_TICKER = re.compile(r"[A-Z][A-Z0-9.\-]{0,11}")
_DEMO_ANCHOR_DATE = date(2016, 1, 4)
_DEMO_PRICES = {
    "NVDA": 50.0, "GOOGL": 82.0, "AMD": 34.0, "TSM": 63.0,
    "AMZN": 70.0, "MSFT": 111.0, "SBUX": 95.0, "QQQ": 155.0,
}

try:
    _NY_ZONE = ZoneInfo("America/New_York")
except ZoneInfoNotFoundError:
    # The IANA database is often absent on standard Windows Python installs.
    _NY_ZONE = None


class DataError(RuntimeError):
    """Data unavailable or invalid for the requested analysis."""


@dataclass(frozen=True)
class Quote:
    symbol: str
    timestamp: datetime
    bid: float
    ask: float
    source: str

    @property
    def price(self) -> float:
        return self.bid + (self.ask - self.bid) / 2


def new_york_time(value: datetime) -> datetime:
    """Convert an aware timestamp to New York time, including on Windows."""
    if value.utcoffset() is None:
        raise ValueError("需要带时区的时间戳。")
    if _NY_ZONE is not None:
        return value.astimezone(_NY_ZONE)
    utc = value.astimezone(_UTC)
    # US Eastern rules in effect since 2007, covering the Alpaca data range.
    if utc.year < 2007:
        raise ValueError("2007 年之前的纽约时区转换需要安装 IANA 时区数据库。")
    march_first = date(utc.year, 3, 1)
    november_first = date(utc.year, 11, 1)
    march_second_sunday = 8 + (6 - march_first.weekday()) % 7
    november_first_sunday = 1 + (6 - november_first.weekday()) % 7
    dst_start = datetime(utc.year, 3, march_second_sunday, 7, tzinfo=_UTC)
    dst_end = datetime(utc.year, 11, november_first_sunday, 6, tzinfo=_UTC)
    if dst_start <= utc < dst_end:
        return utc.astimezone(timezone(timedelta(hours=-4), "EDT"))
    return utc.astimezone(timezone(timedelta(hours=-5), "EST"))


def _symbols(symbols: Iterable[str]) -> tuple[str, ...]:
    names = tuple(dict.fromkeys(symbol.strip().upper() for symbol in symbols))
    if not names or any(not _TICKER.fullmatch(symbol) for symbol in names):
        raise DataError("观察池包含无效股票代码，或观察池为空。")
    return names


def _completed_day() -> date:
    return new_york_time(datetime.now(_UTC)).date() - _DAY


def _parse_day(raw: str) -> date:
    day = date.fromisoformat(raw)
    if day.isoformat() != raw:
        raise ValueError("日期格式须为 YYYY-MM-DD。")
    return day


def _parse_timestamp(raw: str) -> datetime:
    if not isinstance(raw, str):
        raise ValueError("行情时间须为带时区的字符串。")
    value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    if value.utcoffset() is None:
        raise ValueError("行情时间缺少时区。")
    return value.astimezone(_UTC)


def _bar(day: date, prices: Sequence[float | str], volume: int | str | None) -> Bar:
    opening, high, low, close = (float(value) for value in prices)
    if not all(math.isfinite(value) and value > 0 for value in (opening, high, low, close)):
        raise ValueError("OHLC 必须为有限正数。")
    if low > min(opening, close) or high < max(opening, close):
        raise ValueError("OHLC 的最低价或最高价不一致。")
    if volume not in (None, ""):
        volume = int(str(volume))
        if volume < 0:
            raise ValueError("成交量不得为负。")
    else:
        volume = None
    return Bar(day, opening, high, low, close, volume)


def _ordered(series: dict[str, list[Bar]]) -> dict[str, list[Bar]]:
    if not any(series.values()):
        raise DataError("所选股票与日期范围没有可用日线。")
    for symbol, bars in series.items():
        bars.sort(key=lambda bar: bar.date)
        if any(first.date == second.date for first, second in zip(bars, bars[1:])):
            raise DataError(f"{symbol} 存在重复的交易日期。")
    return series


def read_daily_csv(
    path: Path | str, symbols: Iterable[str], start: date | None = None, end: date | None = None,
) -> dict[str, list[Bar]]:
    """Load long-form USD daily OHLC, requiring dates, symbols and price integrity."""
    series: dict[str, list[Bar]] = {symbol: [] for symbol in _symbols(symbols)}
    last_day = min(end or date.max, _completed_day())
    first_day = start or date.min
    if first_day > last_day:
        raise DataError("日线起始日期晚于最后可用日期。")
    needed = {"symbol", "date", "open", "high", "low", "close"}
    try:
        with Path(path).open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            fields = [field.strip().lower() for field in reader.fieldnames or ()]
            if not needed.issubset(fields) or len(fields) != len(set(fields)):
                raise DataError("CSV 表头须包含且不重复 symbol,date,open,high,low,close。")
            reader.fieldnames = fields
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise DataError(f"CSV 第 {reader.line_num} 行的列数与表头不一致。")
                symbol = row["symbol"].strip().upper()
                if not _TICKER.fullmatch(symbol):
                    raise DataError(f"CSV 第 {reader.line_num} 行的股票代码无效。")
                if symbol not in series:
                    continue
                try:
                    day = _parse_day(row["date"].strip())
                    if first_day <= day <= last_day:
                        prices = [row[field].strip() for field in ("open", "high", "low", "close")]
                        series[symbol].append(_bar(day, prices, row.get("volume", "").strip()))
                except (ValueError, OverflowError) as exc:
                    raise DataError(f"CSV 第 {reader.line_num} 行有无效的日期、OHLC 或成交量。") from exc
    except (OSError, UnicodeError, csv.Error) as exc:
        raise DataError("无法读取 CSV，请检查路径、UTF-8 编码和文件格式。") from exc
    return _ordered(series)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward credentials to a redirect target.
        return None


class AlpacaMarketData:
    """Read-only market data client. It connects to a fixed market data host."""

    def __init__(self, key_id: str, secret_key: str, cache_dir: Path | str):
        if not key_id or not secret_key:
            raise DataError("Alpaca 行情模式需要本机配置 Paper API Key 与 Secret。")
        if any(not re.fullmatch(r"[!-~]+", value) for value in (key_id, secret_key)):
            raise DataError("Alpaca 密钥包含无效字符，请检查本机配置。")
        self._headers = {
            "APCA-API-KEY-ID": key_id,
            "APCA-API-SECRET-KEY": secret_key,
            "Accept": "application/json",
            "User-Agent": "LocalStockResearch/1.0",
        }
        self._cache_dir = Path(cache_dir)
        self._opener = build_opener(_NoRedirect())

    @classmethod
    def from_env(
        cls, cache_dir: Path | str, env: Mapping[str, str] | None = None,
    ) -> AlpacaMarketData:
        config = os.environ if env is None else env
        return cls(
            config.get("APCA_API_KEY_ID", "").strip(),
            config.get("APCA_API_SECRET_KEY", "").strip(),
            cache_dir,
        )

    def _get(self, endpoint: str, params: dict[str, str]) -> dict:
        url = f"https://data.alpaca.markets/v2/stocks/{endpoint}?{urlencode(params)}"
        request = Request(url, headers=self._headers, method="GET")
        try:
            with self._opener.open(request, timeout=12) as response:
                result = json.load(response)
        except HTTPError as exc:
            if exc.code in (401, 403):
                message = "验证失败或行情权限不足，请检查本机 Alpaca Paper 密钥和数据权限。"
            elif exc.code == 429:
                message = "行情请求过快，请稍后重试。"
            else:
                message = "行情请求失败，请稍后重试。"
            raise DataError(f"Alpaca HTTP {exc.code}。{message}") from None
        except (OSError, HTTPException, ValueError) as exc:
            raise DataError("无法连接 Alpaca 行情服务或解析其响应。") from exc
        if not isinstance(result, dict):
            raise DataError("Alpaca 返回了意外的行情格式。")
        return result

    def history(
        self, symbols: Iterable[str], start: date, end: date, *, refresh: bool = False,
    ) -> dict[str, list[Bar]]:
        """Fetch inclusive, split-adjusted SIP daily bars through the prior NY day."""
        names = _symbols(symbols)
        last_day = min(end, _completed_day())
        if start > last_day:
            raise DataError("日线起始日期晚于最后可用日期。")
        cache_key = f"v1-sip-split:{','.join(sorted(names))}:{start}:{last_day}"
        digest = hashlib.sha256(cache_key.encode()).hexdigest()[:24]
        cache_path = self._cache_dir / f"alpaca-{digest}.json"
        if not refresh:
            cached = self._read_cache(cache_path, names, start, last_day)
            if cached is not None:
                return cached

        params = {
            "symbols": ",".join(sorted(names)),
            "start": f"{start.isoformat()}T00:00:00Z",
            "end": f"{last_day.isoformat()}T23:59:59Z",
            "timeframe": "1Day",
            "feed": "sip",
            "adjustment": "split",
            "currency": "USD",
            "limit": "10000",
        }
        series: dict[str, list[Bar]] = {symbol: [] for symbol in names}
        seen_tokens = set()
        while True:
            result = self._get("bars", params)
            page = result.get("bars")
            if not isinstance(page, dict):
                raise DataError("Alpaca 日线响应缺少有效的日线数据。")
            try:
                for symbol, bars in series.items():
                    for row in page.get(symbol, ()):
                        day = new_york_time(_parse_timestamp(row["t"])).date()
                        if start <= day <= last_day:
                            bars.append(_bar(day, [row[key] for key in ("o", "h", "l", "c")], row["v"]))
            except (KeyError, TypeError, ValueError, OverflowError) as exc:
                raise DataError("Alpaca 日线存在无效时间戳、OHLC 或成交量。") from exc
            token = result.get("next_page_token")
            if not token:
                break
            if not isinstance(token, str) or token in seen_tokens:
                raise DataError("Alpaca 日线返回了无效或重复的分页标记。")
            seen_tokens.add(token)
            params["page_token"] = token

        _ordered(series)
        if all(series.values()):
            self._write_cache(cache_path, series)
        return series

    def quotes(self, symbols: Iterable[str]) -> dict[str, Quote]:
        """Fetch the latest two-sided IEX quotes, retaining each source timestamp."""
        names = _symbols(symbols)
        result = self._get("quotes/latest", {"symbols": ",".join(names), "feed": "iex", "currency": "USD"})
        raw = result.get("quotes")
        if not isinstance(raw, dict):
            raise DataError("Alpaca 报价响应缺少有效的盘中行情。")
        quotes = {}
        for symbol in names:
            try:
                row = raw[symbol]
                bid, ask = float(row["bp"]), float(row["ap"])
                timestamp = _parse_timestamp(row["t"])
            except (KeyError, TypeError, ValueError, OverflowError):
                continue
            if math.isfinite(bid) and math.isfinite(ask) and 0 < bid <= ask:
                quotes[symbol] = Quote(symbol, timestamp, bid, ask, ALPACA_QUOTE_SOURCE)
        return quotes

    @staticmethod
    def _read_cache(
        path: Path, names: tuple[str, ...], start: date, end: date,
    ) -> dict[str, list[Bar]] | None:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            series = {}
            for symbol in names:
                bars = [_bar(_parse_day(day), [o, h, low, c], v) for day, o, h, low, c, v in raw[symbol]]
                if not bars or any(not start <= bar.date <= end for bar in bars):
                    return None
                series[symbol] = bars
            return _ordered(series)
        except (OSError, KeyError, TypeError, ValueError, DataError, OverflowError):
            return None

    @staticmethod
    def _write_cache(path: Path, series: dict[str, list[Bar]]) -> None:
        payload = {
            symbol: [[bar.date.isoformat(), bar.open, bar.high, bar.low, bar.close, bar.volume] for bar in bars]
            for symbol, bars in series.items()
        }
        temp_path = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as stream:
                temp_path = Path(stream.name)
                json.dump(payload, stream, separators=(",", ":"), allow_nan=False)
            temp_path.replace(path)
        except OSError:
            # A read-only cache directory cannot invalidate data received from Alpaca.
            pass
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink(missing_ok=True)
                except OSError:
                    pass


def demo_history(symbols: Iterable[str], start: date, end: date) -> dict[str, list[Bar]]:
    """Generate deterministic, synthetic OHLC bars for demonstration only."""
    series: dict[str, list[Bar]] = {symbol: [] for symbol in _symbols(symbols)}
    last_day = min(end, _completed_day())
    first_day = max(start, _DEMO_ANCHOR_DATE)
    if first_day > last_day:
        raise DataError("演示日线没有可用日期。")
    for symbol, bars in series.items():
        rng = random.Random(f"local-stock-research-demo-v1:{symbol}")
        anchor = _DEMO_PRICES.get(symbol, 100.0)
        volatility = {"NVDA": 0.032, "AMD": 0.029, "QQQ": 0.011}.get(symbol, 0.018)
        prior = anchor
        day = _DEMO_ANCHOR_DATE
        while day <= last_day:
            if day.weekday() < 5:
                opening = round(prior * math.exp(rng.gauss(0, volatility / 2)), 4)
                drift = 0.00025 + 0.006 * math.log(anchor / opening)
                close = round(opening * math.exp(rng.gauss(drift, volatility)), 4)
                high = round(max(opening, close) * (1 + abs(rng.gauss(0, volatility / 2))), 4)
                low = round(min(opening, close) / (1 + abs(rng.gauss(0, volatility / 2))), 4)
                volume = rng.randint(100_000, 8_000_000)
                if day >= first_day:
                    bars.append(Bar(day, opening, high, low, close, volume))
                prior = close
            day += _DAY
    return _ordered(series)


def demo_quotes(
    history: Mapping[str, Sequence[Bar]], now: datetime | None = None,
) -> dict[str, Quote]:
    """Generate a synthetic two-sided quote around the latest demo close."""
    timestamp = now or datetime.now(_UTC)
    eastern = new_york_time(timestamp)
    minute = eastern.hour * 60 + eastern.minute
    quotes = {}
    for symbol, bars in history.items():
        if bars:
            rng = random.Random(f"local-demo-quotes-v1:{symbol}:{eastern.date()}")
            drift = rng.uniform(-0.05, 0.025)
            variation = rng.uniform(0.003, 0.014) * math.sin(minute / 12 + rng.random() * math.tau)
            midpoint = bars[-1].close * (1 + drift + variation)
            quotes[symbol] = Quote(
                symbol, timestamp.astimezone(_UTC), midpoint * 0.9997, midpoint * 1.0003, DEMO_SOURCE,
            )
    return quotes
