"""Network data sources (yfinance, NSE F&O bhavcopy) with on-disk caching.

This is the only module in ``qbt`` that talks to the network. Third-party
libraries are imported lazily so that the rest of the package (and the test
suite) works without them installed.

Politeness rules (see ``.claude/skills/nse-data-handling``):

* every download is cached; a cache hit never touches the network,
* NSE requests are spaced by ``polite_delay`` seconds,
* failures are retried with exponential backoff, then surfaced (never faked).
"""

from __future__ import annotations

import logging
import shutil
import tempfile
import time
from collections.abc import Callable, Iterable, Sequence
from datetime import date
from pathlib import Path
from typing import Any, TypeVar

import pandas as pd

from qbt.data.futures import FO_COLUMNS, parse_fo_bhavcopy_legacy, parse_fo_bhavcopy_udiff

log = logging.getLogger(__name__)

T = TypeVar("T")

#: NSE switched F&O bhavcopy to the UDiFF format in July 2024. Before this date
#: we use the legacy ``foDDMMMYYYYbhav.csv`` archive (via jugaad-data), on/after
#: it the UDiFF file (via nselib).
UDIFF_CUTOVER = date(2024, 7, 8)


def retry(
    fn: Callable[[], T],
    *,
    attempts: int = 4,
    base_delay: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
    what: str = "request",
) -> T:
    """Call ``fn`` with exponential backoff. Re-raises the last error."""
    last: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except Exception as exc:  # network libs raise a zoo of exception types
            last = exc
            wait = base_delay * (2**i)
            log.warning(
                "retrying",
                extra={"what": what, "attempt": i + 1, "error": repr(exc)[:200], "wait_s": wait},
            )
            if i < attempts - 1:
                sleep(wait)
    assert last is not None
    raise last


# --------------------------------------------------------------------------- yfinance


def _normalise_yf_frame(raw: pd.DataFrame) -> pd.DataFrame:
    cols = {c: str(c).lower().replace(" ", "_") for c in raw.columns}
    df = raw.rename(columns=cols)
    keep = ["open", "high", "low", "close", "volume"]
    missing = [c for c in keep if c not in df.columns]
    if missing:
        raise ValueError(f"yfinance frame missing columns {missing}")
    df = df[keep].astype("float64")
    df.index = pd.DatetimeIndex(pd.to_datetime(df.index)).tz_localize(None).normalize()
    df.index.name = "date"
    return df.dropna(how="all")


class YFinanceSource:
    """Daily OHLCV from Yahoo Finance (``RELIANCE.NS``, ``^NSEI``, ``^NSEBANK``...).

    Prices are split- and dividend-adjusted (``auto_adjust=True``): OHLC are all
    scaled by the same adjustment factor so intra-bar relationships hold.
    """

    def __init__(
        self,
        cache_dir: Path,
        *,
        downloader: Callable[..., pd.DataFrame] | None = None,
        polite_delay: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cache_dir = Path(cache_dir) / "yfinance"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._downloader = downloader
        self.polite_delay = polite_delay
        self._sleep = sleep

    def _download(self, symbol: str, start: str, end: str) -> pd.DataFrame:
        if self._downloader is not None:
            return self._downloader(symbol, start=start, end=end)
        import yfinance as yf

        out: pd.DataFrame = yf.download(
            symbol,
            start=start,
            end=end,
            auto_adjust=True,
            progress=False,
            multi_level_index=False,
            threads=False,
        )
        return out

    def cache_path(self, symbol: str, start: str, end: str) -> Path:
        safe = symbol.replace("^", "IDX_").replace("/", "_")
        return self.cache_dir / f"{safe}__{start}__{end}.parquet"

    def fetch(self, symbol: str, start: str, end: str) -> pd.DataFrame:
        path = self.cache_path(symbol, start, end)
        if path.exists():
            return pd.read_parquet(path)
        raw = retry(
            lambda: self._download(symbol, start, end), what=f"yfinance:{symbol}", sleep=self._sleep
        )
        if raw is None or len(raw) == 0:
            raise ValueError(f"no data returned for {symbol} {start}..{end}")
        df = _normalise_yf_frame(raw)
        df.to_parquet(path)
        self._sleep(self.polite_delay)
        return df

    def fetch_many(self, symbols: Iterable[str], start: str, end: str) -> dict[str, pd.DataFrame]:
        out: dict[str, pd.DataFrame] = {}
        for s in symbols:
            out[s] = self.fetch(s, start, end)
        return out


# --------------------------------------------------------------------------- FRED


#: India 3-month interbank rate, monthly, percent per year (OECD Financial Market data,
#: series IR3TIB, published on FRED). See docs/STATISTICS.md -> "Risk-free rate".
FRED_INDIA_3M = "INDIR3TIB01STM"
FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={series}"


def _default_http_get(url: str) -> bytes:
    import urllib.request

    req = urllib.request.Request(url, headers={"User-Agent": "qbt-research/0.1 (backtester)"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data: bytes = resp.read()
    return data


def parse_fred_csv(text: str) -> pd.Series:
    """FRED ``fredgraph.csv`` (``observation_date,<ID>``) -> float series by date."""
    import io

    df = pd.read_csv(io.StringIO(text))
    date_col = df.columns[0]
    s = pd.to_numeric(df[df.columns[1]], errors="coerce")
    s.index = pd.DatetimeIndex(pd.to_datetime(df[date_col]))
    s.name = str(df.columns[1])
    return s.dropna()


class FredSource:
    """Monthly series from FRED's public CSV endpoint (no API key), cached on disk."""

    def __init__(
        self,
        cache_dir: Path,
        *,
        http_get: Callable[[str], bytes] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cache_dir = Path(cache_dir) / "fred"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._get = http_get or _default_http_get
        self._sleep = sleep

    def fetch(self, series: str, *, refresh: bool = False) -> pd.Series:
        path = self.cache_dir / f"{series}.csv"
        if refresh or not path.exists():
            raw = retry(
                lambda: self._get(FRED_CSV_URL.format(series=series)),
                what=f"fred:{series}",
                sleep=self._sleep,
            )
            path.write_bytes(raw)
        return parse_fred_csv(path.read_text("utf-8"))


# --------------------------------------------------------------------------- NSE F&O


def _default_legacy_downloader(day: date, dest: Path) -> Path:
    from jugaad_data.nse import bhavcopy_fo_save

    return Path(bhavcopy_fo_save(day, str(dest)))


def _default_udiff_downloader(day: date) -> pd.DataFrame:
    from nselib import derivatives

    out: pd.DataFrame = derivatives.fno_bhav_copy(day.strftime("%d-%m-%Y"))
    return out


class NSEFOBhavcopySource:
    """End-of-day NSE F&O bhavcopy, filtered to index futures and cached per day.

    Only the rows we need (``FUTIDX`` for ``symbols``) are kept on disk; a day
    with no file (holiday) is cached as an empty frame so we never re-request it.
    """

    def __init__(
        self,
        cache_dir: Path,
        *,
        symbols: Sequence[str] = ("NIFTY", "BANKNIFTY"),
        polite_delay: float = 1.0,
        legacy_downloader: Callable[[date, Path], Path] | None = None,
        udiff_downloader: Callable[[date], pd.DataFrame] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.cache_dir = Path(cache_dir) / "nse_fo"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.symbols = tuple(symbols)
        self.polite_delay = polite_delay
        self._legacy = legacy_downloader or _default_legacy_downloader
        self._udiff = udiff_downloader or _default_udiff_downloader
        self._sleep = sleep

    def cache_path(self, day: date) -> Path:
        return self.cache_dir / f"{day.isoformat()}.parquet"

    def _fetch_raw(self, day: date) -> pd.DataFrame:
        if day < UDIFF_CUTOVER:
            tmp = Path(tempfile.mkdtemp(prefix="qbt_bhav_"))
            try:
                path = self._legacy(day, tmp)
                raw = pd.read_csv(path)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            return parse_fo_bhavcopy_legacy(raw, self.symbols)
        raw = self._udiff(day)
        if raw is None or len(raw) == 0:
            return pd.DataFrame(columns=FO_COLUMNS)
        return parse_fo_bhavcopy_udiff(raw, self.symbols)

    def fetch_day(self, day: date) -> pd.DataFrame:
        path = self.cache_path(day)
        if path.exists():
            return pd.read_parquet(path)
        df = retry(lambda: self._fetch_raw(day), what=f"nse_fo:{day}", sleep=self._sleep)
        df.to_parquet(path, index=False)
        self._sleep(self.polite_delay)
        return df

    def fetch_range(
        self,
        days: Iterable[date],
        *,
        on_error: Callable[[date, Exception], Any] | None = None,
    ) -> pd.DataFrame:
        frames = []
        for d in days:
            try:
                frames.append(self.fetch_day(d))
            except Exception as exc:
                if on_error is None:
                    raise
                on_error(d, exc)
        frames = [f for f in frames if len(f)]
        if not frames:
            return pd.DataFrame(columns=FO_COLUMNS)
        return pd.concat(frames, ignore_index=True)
