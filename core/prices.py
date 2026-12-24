"""Historical daily close analysis. No predictions or trading actions."""
from datetime import date, datetime, timedelta, timezone
from math import isfinite
import re
from zoneinfo import ZoneInfo

import httpx


def parse(argument):
    fields = argument.split()
    if len(fields) != 3 or not re.fullmatch(r"[A-Z0-9^][A-Z0-9.-]{0,19}", fields[0]):
        raise ValueError("Use an exchange-qualified ticker and two ISO dates.")
    start, end = map(date.fromisoformat, fields[1:])
    end = min(end, date.today())
    if start >= end or (end - start).days > 3660:
        raise ValueError("Choose a historical period of two days to ten years.")
    return fields[0], start, end


def observations(data, symbol, start, end):
    try:
        result = data["chart"]["result"][0]
        meta = result["meta"]
        if meta["symbol"].upper() != symbol:
            raise ValueError("Price provider returned a different ticker.")
        zone = ZoneInfo(meta["exchangeTimezoneName"])
        today = datetime.now(zone).date()
        times = result["timestamp"]
        prices = result["indicators"]["quote"][0]["close"]
        if len(times) != len(prices):
            raise ValueError("Mismatched dates and prices.")
        rows = {}
        for stamp, value in zip(times, prices):
            day = datetime.fromtimestamp(stamp, zone).date()
            if start <= day <= end and day < today and type(value) in (float, int) and isfinite(value) and value > 0:
                rows[day] = value
        if len(rows) < 2:
            raise ValueError("Fewer than two completed sessions found. Check ticker and dates.")
        return meta["currency"], sorted(rows.items())
    except (KeyError, IndexError, TypeError, OverflowError) as exc:
        raise ValueError("No usable price series. Check the exchange and symbol.") from exc


def summarize(rows, currency):
    first, last = rows[0], rows[-1]
    peak = first
    worst = (0, first, first)
    up = down = 0
    months = {}
    for i, row in enumerate(rows):
        day, price = row
        months[day.strftime("%Y-%m")] = price
        if price > peak[1]:
            peak = row
        loss = price / peak[1] - 1
        if loss < worst[0]:
            worst = loss, peak, row
        if i:
            up += price > rows[i-1][1]
            down += price < rows[i-1][1]
    def point(row):
        return f"{row[0]} ({currency} {row[1]:,.2f})"
    notes = [
        f"{len(rows)} observed closes from {point(first)} to {point(last)}. Change {last[1]/first[1]-1:+.2%}.",
        f"Lowest close {point(min(rows, key=lambda r: r[1]))}. Highest close {point(max(rows, key=lambda r: r[1]))}.",
        f"{up} increases, {down} decreases and {len(rows)-1-up-down} unchanged between observations.",
        f"Largest peak-to-trough decline {worst[0]:.2%} from {point(worst[1])} to {point(worst[2])}." if worst[0] else "No decline between observations.",
    ]
    previous = first[1]
    for month, price in months.items():
        notes.append(f"{month} · {currency} {price:,.2f} · {price/previous-1:+.2%}")
        previous = price
    return notes


def history(argument):
    symbol, start, end = parse(argument)
    def epoch(day):
        return int(datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc).timestamp())
    params = {"interval": "1d", "period1": epoch(start - timedelta(days=1)),
              "period2": epoch(end + timedelta(days=2))}
    for host in ("query1", "query2"):
        try:
            response = httpx.get(f"https://{host}.finance.yahoo.com/v8/finance/chart/{symbol}",
                                 params=params, timeout=10, headers={"User-Agent": "Athena/1.0"})
            response.raise_for_status()
            data = response.json()
            break
        except ImportError as exc:
            raise ValueError("Yahoo Finance connection requires proxy support. Restart with updated dependencies.") from exc
        except (httpx.HTTPError, ValueError) as exc:
            error = f"HTTP {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else "connection or response error"
    else:
        raise ValueError(f"Yahoo Finance unavailable for {symbol} ({error}). No prices estimated.")
    currency, rows = observations(data, symbol, start, end)
    url = f"https://finance.yahoo.com/quote/{symbol}/history/"
    notes = summarize(rows, currency)
    return {"symbol": symbol, "notes": notes, "sources": [url],
            "warning": "Daily closes only. Excludes today's session. First month starts at first observed close, then changes use prior month’s last observed close. Partial months possible.",
            "evidence": {str(i): {"quote": f"{symbol} · {note}", "link": url} for i, note in enumerate(notes)}}
