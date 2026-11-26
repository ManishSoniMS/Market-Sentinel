#!/usr/bin/env python3
"""
Builds the scan universes.

India : official NIFTY 500 constituents CSV from NSE Indices archives.
US    : S&P 500 constituents (Wikipedia) + curated ETFs / crypto-exposed
        names, approximating what Groww's US offering covers.

Run once at setup, then monthly (the weekly cron refreshes it every Sunday).
Falls back to previously saved files if a source is unreachable.
"""
import io
import os
import sys

import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
os.makedirs(DATA, exist_ok=True)

HEADERS = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) market-sentinel/1.0"}

NIFTY500_URL = "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv"
SP500_WIKI = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"

# Popular ETFs + crypto-exposed names widely available on Indian US-investing
# platforms. The report still tells you to confirm availability on Groww
# before ordering any US name.
US_EXTRAS = [
    "QQQ", "SPY", "VOO", "VTI", "SCHD", "ARKK", "SMH", "IBIT",
    "COIN", "MSTR", "PLTR", "SOFI", "HOOD", "RIOT", "MARA",
]

# NSE-listed commodity ETFs — the practical way to trade gold/silver on
# Groww without F&O/leverage. Scanned like any other name.
INDIA_ETF_EXTRAS = [
    ("GOLDBEES.NS", "Nippon India Gold BeES"),
    ("SILVERBEES.NS", "Nippon India Silver BeES"),
    ("HDFCGOLD.NS", "HDFC Gold ETF"),
    ("SILVERIETF.NS", "ICICI Pru Silver ETF"),
    ("GOLDIETF.NS", "ICICI Pru Gold ETF"),
]


def build_india() -> None:
    path = os.path.join(DATA, "universe_india.csv")
    try:
        r = requests.get(NIFTY500_URL, headers=HEADERS, timeout=30)
        r.raise_for_status()
        df = pd.read_csv(io.StringIO(r.text))
        symcol = "Symbol" if "Symbol" in df.columns else df.columns[2]
        namecol = "Company Name" if "Company Name" in df.columns else df.columns[0]
        out = pd.DataFrame(
            {
                "ticker": df[symcol].astype(str).str.strip() + ".NS",
                "name": df[namecol].astype(str).str.strip(),
            }
        )
        etfs = pd.DataFrame(INDIA_ETF_EXTRAS, columns=["ticker", "name"])
        out = (
            pd.concat([out, etfs])
            .drop_duplicates(subset="ticker")
            .reset_index(drop=True)
        )
        out.to_csv(path, index=False)
        print(f"[universe] India: {len(out)} names -> {path}")
    except Exception as e:  # noqa: BLE001
        if os.path.exists(path):
            print(f"[universe] India fetch failed ({e}); keeping existing file.")
        else:
            print(f"[universe] India fetch failed and no cache exists: {e}")
            sys.exit(1)


def build_us() -> None:
    path = os.path.join(DATA, "universe_us.csv")
    try:
        r = requests.get(SP500_WIKI, headers=HEADERS, timeout=30)
        r.raise_for_status()
        tables = pd.read_html(io.StringIO(r.text))
        sp = tables[0]
        tickers = (
            sp["Symbol"].astype(str).str.replace(".", "-", regex=False).str.strip()
        )
        names = sp["Security"].astype(str).str.strip()
        out = pd.DataFrame({"ticker": tickers, "name": names})
        extras = pd.DataFrame({"ticker": US_EXTRAS, "name": US_EXTRAS})
        out = (
            pd.concat([out, extras])
            .drop_duplicates(subset="ticker")
            .reset_index(drop=True)
        )
        out.to_csv(path, index=False)
        print(f"[universe] US: {len(out)} names -> {path}")
    except Exception as e:  # noqa: BLE001
        if os.path.exists(path):
            print(f"[universe] US fetch failed ({e}); keeping existing file.")
        else:
            print(f"[universe] US fetch failed and no cache exists: {e}")
            sys.exit(1)


if __name__ == "__main__":
    build_india()
    build_us()
