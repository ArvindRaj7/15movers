#!/usr/bin/env python3
"""
Spike scanner for The Stock Market Game.

Ranks US stocks by % gain (or drop) over the last 15 minutes and shows how long
ago the spike hit and what the price has done since.

Setup:   pip install -U yfinance pandas
Run:     python spike_scanner.py
Losers:  python spike_scanner.py --losers
Repeat:  python spike_scanner.py --watch 120
Options: python spike_scanner.py --help
"""
import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

# SMG excluded symbols. Add new ones anywhere in here, one per line or comma separated.
EXCLUDED_RAW = """
ABVC,ADDDF,ADDDY,ADDYY,AGMA,AGPPY,AGQ,AKO.B,AKOA,AKOB,AKZOY,ALPMY,ALTA,AMJL,AMZA,APPL,APTO,ARJ,ATT
BAIRY,BDCL,BF.A,BF.B,BFA,BGZ,BIB,BIS,BNHNA,BNKD,BNKO,BNKU,BNKZ,BOIL,BRK.A,BRZU,BTMC,BYDDY,BZQ
CBS-A,CBS.A,CBSA,CCME,CDSCY,CFIGY,CGL.A,CGLA,CHAD,CHAU,CMD,CMM,CPM,CROC,CRWZY,CSRXF,CURE,CWEB,CYN PC
DAUD,DCHF,DDG,DDM,DEUR,DFEN,DFVL,DFVS,DGBP,DGICB,DGLD,DGP,DGZ,DIG,DJPY,DLBS,DNO,DNZOY,DOG,DPK,DPST
DRIP,DRN,DRV,DSXJ,DTEGY,DTO,DTUL,DTUS,DTYS,DUG,DUSL,DUST,DVYL,DWSH,DXD,DZK,DZZ
EDC,EDZ,EET,EEV,EFO,EFU,EFZ,EMTY,EPV,ERTS,ERX,ERY,EUFL,EUFX,EUM,EUO,EURL,EWV,EXIV,EZJ
FAS,FAZ,FBGX,FEUL,FFEU,FIEE,FIHD,FINU,FINZ,FIYY,FLEU,FLGE,FNGD,FNGO,FNGU,FNGZ,FO,FRC PC,FRLG,FXP
GASL,GASX,GLL,GLSI,GMXRP,GNAF,GSPA,GSPC,GUSH
HANS,HAVA,HDGE,HDLV,HEIA,HGKGY,HIBL,HIBS,HIT,HNDL,HOML,HRBN,HUB.A,HUB.B,HUBA,HUNT
INDL,ITA,ITOCY,JDST,JNUG,JPNL,JWA,KFT,KNAB,KOLD,KORU,KRS,KV.A,KV.B,KVA,KVB
LABD,LABU,LACK,LBDC,LBJ,LDSF,LGOV,LMLP,LNVGY,LRET,LSTZA,LSTZB,LTL
MEXX,MIDU,MIDZ,MLPQ,MLPZ,MORL,MRAAY,MRRL,MUTE,MVV,MWN,MYY,MZZ
NAIL,NDBKY,NEED,NRGD,NRGO,NRGU,NRGZ,NSANY,NTDOF,NUGT,OPYGY,OSIZ,OXLC P
PASS,PBR.A,PBRA,PFFL,PHNVY,PILL,PLAA,PNSWY,POAHY,PPDM,PPEM,PPLC,PPMC,PPSC,PRISIB,PSQ,PST
QID,QLD,QQQQ,RDS.B,REK,REML,REPYY,RETL,REW,RHHBY,RIMM,RMGOY,ROLA,ROM,RUSL,RUSS,RVRS,RWM,RXD,RXL,RYCEY
SAA,SAFE,SAGG,SANYY,SAYCY,SBB,SBM,SBMRY,SBRBF,SCC,SCO,SCOM,SDD,SDK,SDOW,SDP,SDS,SDYL,SEF,SFK,SH
SIJ,SJB,SJF,SJH,SJL,SKF,SKK,SMDD,SMGKY,SMHB,SMHD,SMLL,SMN,SNEJF,SNYFY,SOMLY,SOXL,SOXS,SPDN,SPUU
SPXL,SPXS,SPXU,SQQQ,SRS,SRTY,SSDIY,SSG,SSNGY,SSNHY,SSO,STBJF,STBUY,SVXY,SWCEY,SZK,SZKMY
TAPA,TAPR,TAWK,TAYC O,TBF,TBT,TBX,TECL,TECS,TMF,TMICY,TMV,TNA,TOSBF,TOSYY,TOYOF,TPOR,TQQQ
TR_912810FM5,TRRFX,TTT,TVIX,TWM,TYBS,TYD,TYO,TYP,TZA
UAC,UAUD,UBIO,UBOT,UBR,UBT,UCC,UCHF,UCLQF,UCO,UCOM,UDN,UDOW,UEUR,UGBP,UGE,UGL,UJB,UJPY,ULE,UMDD
UPRO,UPV,UPW,URE,URTY,USD,UST,UTSL,UVXY,UWM,UXI,UYG,UYM
VAC I,VIA.B,VIVDY,VLKAY,VTKHY,wen.old,WANT,WBS PE,WDRW,WEBL,WEBS,WFMI,WTID,WTIU
XCOM,XPP,YANG,YCL,YCOM,YCS,YGRN,YINN,YXI,ZBIO,ZIV,ZSL
"""


def norm(symbol):
    """SMG writes BRK.A, Yahoo writes BRK-A. Make them match."""
    return symbol.strip().upper().replace(".", "-").replace(" ", "-")


EXCLUDED = {norm(s) for s in EXCLUDED_RAW.replace("\n", ",").split(",") if s.strip()}

MIN_PRICE = 3.0             # SMG: must be $3+ the day before AND when you trade
MIN_MARKET_CAP = 25_000_000  # SMG minimum
EXCHANGES = ["NMS", "NGM", "NCM", "NYQ"]  # the 3 Nasdaq tiers + NYSE
PAGE = 250                  # Yahoo's max per request


using_backup = False  # True when Yahoo refused the full search and the shorter backup lists were used
BACKUP_LISTS = ["day_gainers", "day_losers", "small_cap_gainers", "most_actives"]


def reset_yahoo():
    """Forget Yahoo's saved cookie and token. yfinance can get stuck on a bad one (HTTP 401)."""
    try:
        from yfinance import cache
        cache.get_cookie_cache().store("curlCffi", None)
    except Exception:
        pass
    try:
        from yfinance.data import YfData
        data = YfData()
        data._crumb = data._cookie = None
        data._cookie_strategy = "basic"
        data._session.cookies.clear()
    except Exception:
        pass


def screen(query, **options):
    """yf.screen, but with a fresh Yahoo session and another try if it's refused."""
    import yfinance as yf
    for wait in (1, 3, None):
        try:
            return yf.screen(query, **options)
        except Exception:
            if wait is None:
                raise
            reset_yahoo()
            time.sleep(wait)


def backup_quotes():
    """Yahoo's ready-made lists, requested without the token that causes 401 errors."""
    from yfinance.data import YfData
    quotes, error = [], None
    for name in BACKUP_LISTS:
        try:
            r = YfData()._session.get(
                "https://query1.finance.yahoo.com/v1/finance/screener/predefined/saved",
                params={"scrIds": name, "count": 250, "formatted": "false", "lang": "en-US", "region": "US"},
                timeout=20)
            r.raise_for_status()
            quotes += r.json()["finance"]["result"][0]["quotes"]
        except Exception as e:
            error = e
    if not quotes and error:
        raise error
    return [q for q in quotes if q.get("exchange") in EXCHANGES
            and (q.get("regularMarketPrice") or 0) > MIN_PRICE and (q.get("marketCap") or 0) >= MIN_MARKET_CAP]


def all_stocks():
    """Every NYSE and Nasdaq stock big enough for the game, from Nasdaq's daily list. Loaded once a day."""
    from yfinance.data import YfData
    today = f"{pd.Timestamp.now(tz='America/New_York'):%Y-%m-%d}"
    if _stocks["day"] == today:
        return _stocks["symbols"]
    r = YfData()._session.get("https://api.nasdaq.com/api/screener/stocks",
                              params={"tableonly": "true", "limit": 10000, "offset": 0}, timeout=30)
    r.raise_for_status()

    def number(text):
        try:
            return float(str(text).replace("$", "").replace(",", ""))
        except ValueError:
            return 0

    symbols = []
    for row in r.json()["data"]["table"]["rows"]:
        sym = row["symbol"].strip().replace("/", "-")
        # 2.5, not 3: this price can be a day old. The exact check uses Yahoo's previous close
        if (sym.replace("-", "").isalpha() and norm(sym) not in EXCLUDED
                and number(row["marketCap"]) >= MIN_MARKET_CAP and number(row["lastsale"]) >= 2.5):
            symbols.append(sym)
    if len(symbols) < 500:
        raise RuntimeError("Nasdaq's stock list came back too short")
    _stocks.update(day=today, symbols=symbols)
    return symbols


_stocks = {"day": None, "symbols": []}


def spark(symbols):
    """Today's prices for up to 20 stocks in one request. Needs no Yahoo token."""
    from yfinance.data import YfData
    for attempt in range(2):
        try:
            r = YfData()._session.get("https://query1.finance.yahoo.com/v7/finance/spark",
                                      params={"symbols": ",".join(symbols), "range": "1d", "interval": "5m"},
                                      timeout=15)
            r.raise_for_status()
            return r.json()["spark"]["result"] or []
        except Exception:
            time.sleep(1)
    return None


def scan_whole_market(limit):
    """Check every eligible stock's recent move and return the biggest ones, up and down."""
    symbols = all_stocks()
    batches = [symbols[i:i + 20] for i in range(0, len(symbols), 20)]
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(spark, batches))
    failed = sum(r is None for r in results)
    if failed > len(batches) * 0.2:
        raise RuntimeError(f"Yahoo refused {failed} of {len(batches)} price requests")
    stocks = []
    for item in (item for r in results if r for item in r):
        try:
            data = item["response"][0]
            meta, times = data["meta"], data["timestamp"]
            closes = data["indicators"]["quote"][0]["close"]
            prev, price = meta["previousClose"], meta["regularMarketPrice"]
            if meta["exchangeName"] not in EXCHANGES or prev <= MIN_PRICE or price < MIN_PRICE:
                continue
            stocks.append((item["symbol"], meta, prev, price, times, closes))
        except (KeyError, IndexError, TypeError):
            continue  # hasn't traded today
    if not stocks:
        raise RuntimeError("Yahoo sent no prices")
    latest = max(times[-1] for *_, times, _ in stocks)
    moves = []
    for sym, meta, prev, price, times, closes in stocks:
        # These are 5-minute bars, so look back a bit over 15 minutes. The exact move is worked out later
        old = [c for t, c in zip(times, closes) if c and latest - 25 * 60 <= t + 300 <= latest - 10 * 60]
        old = old or [c for t, c in zip(times, closes) if c and t + 300 < latest - 25 * 60][-1:]
        if old and times[-1] >= latest - 20 * 60:
            moves.append((max(price / min(old) - 1, 0), min(price / max(old) - 1, 0), sym,
                          {"name": meta.get("shortName") or meta.get("longName") or "", "prev_close": prev}))
    up = sorted(moves, key=lambda m: -m[0])[:limit]
    down = sorted(moves, key=lambda m: m[1])[:limit]
    return {sym: info for *_, sym, info in up + down}, len(stocks)


search_blocked_until = 0  # don't keep asking for the full search when Yahoo keeps refusing it
checked = None            # how many stocks the last whole-market scan covered


def get_candidates(limit, wide):
    """Return {symbol: {name, prev_close}} for tradable stocks worth checking."""
    global using_backup, search_blocked_until, checked
    from yfinance import EquityQuery as Q

    query = Q("and", [
        Q("eq", ["region", "us"]),
        Q("is-in", ["exchange", *EXCHANGES]),
        Q("gt", ["intradayprice", MIN_PRICE]),
        Q("gte", ["intradaymarketcap", MIN_MARKET_CAP]),
    ])
    # Today's top gainers and losers, plus the most traded (catches sudden reversals)
    searches = [("percentchange", limit, False), ("percentchange", limit, True),
                ("dayvolume", limit // 2, False)]
    if wide:
        searches = [("dayvolume", 10_000, False)]

    found = {}

    def add(quotes):
        for q in quotes:
            prev = q.get("regularMarketPreviousClose")
            sym = q.get("symbol", "")
            if prev and prev > MIN_PRICE and sym and norm(sym) not in EXCLUDED:
                found[sym] = {"name": q.get("shortName") or "", "prev_close": prev}

    using_backup, checked = False, None

    def without_search():
        """Yahoo's full search is refused here, so do it ourselves, or use its short lists as a last resort."""
        global using_backup, checked
        try:
            stocks, checked = scan_whole_market(min(limit, 75))
            return stocks
        except Exception as e:
            print(f"Whole-market scan failed: {type(e).__name__}: {e}", flush=True)
            add(backup_quotes())
            using_backup = True
            return found

    if time.time() < search_blocked_until:
        return without_search()
    for sort_field, want, ascending in searches:
        for offset in range(0, want, PAGE):
            size = min(PAGE, want - offset)
            try:
                page = screen(query, offset=offset, size=size, sortField=sort_field, sortAsc=ascending)
            except Exception as refused:
                search_blocked_until = time.time() + 3600
                try:
                    return without_search()
                except Exception:
                    search_blocked_until = 0
                    raise refused
            quotes = (page or {}).get("quotes", [])
            add(quotes)
            if len(quotes) < size:
                break
    return found


def get_minute_bars(symbols):
    """Return {symbol: DataFrame of 1-minute Close/Volume}."""
    import yfinance as yf

    bars = {}
    for i in range(0, len(symbols), 200):
        chunk = symbols[i:i + 200]
        data = yf.download(chunk, period="1d", interval="1m", group_by="ticker",
                           auto_adjust=False, prepost=False, progress=False, threads=True)
        if data is None or data.empty:
            continue
        for sym in chunk:
            if sym in data.columns.get_level_values(0):
                df = data[sym][["Close", "Volume"]].dropna(subset=["Close"])
                if len(df) >= 2:
                    bars[sym] = df
    return bars


def analyze(df, now, window, losers=False):
    """Move over the window, biggest 1-minute jump (or drop) in it, and the move since."""
    start = now - pd.Timedelta(minutes=window)
    before = df[df.index <= start]
    recent = df[df.index > start]
    if before.empty or recent.empty:
        return None
    # Include the last price before the window so its first jump counts too
    closes = pd.concat([before["Close"].iloc[-1:], recent["Close"]])
    jumps = closes.pct_change().iloc[1:] * 100
    spike_at = jumps.idxmin() if losers else jumps.idxmax()
    last = closes.iloc[-1]
    mins = lambda t: max(0, int((now - t).total_seconds() // 60))
    return {
        "price": last,
        "old_price": closes.iloc[0],
        "gain": (last / closes.iloc[0] - 1) * 100,
        "spike_ago": mins(spike_at),
        "spike_size": jumps[spike_at],
        "since_spike": (last / closes[spike_at] - 1) * 100,
        "volume": int(recent["Volume"].sum()),
        "last_trade_ago": mins(recent.index[-1]),
    }


def rank(bars, info, now, window, min_volume, losers=False):
    rows = []
    for sym, df in bars.items():
        r = analyze(df, now, window, losers)
        right_way = r and (r["gain"] < 0 if losers else r["gain"] > 0)
        if right_way and min(r["price"], r["old_price"]) >= MIN_PRICE and r["volume"] >= min_volume:
            rows.append({"symbol": sym, **info[sym], **r})
    return sorted(rows, key=lambda r: r["gain"], reverse=not losers)


def show(rows, top, window):
    if not rows:
        print("Nothing matched.")
        return
    print(f"{'#':>2}  {'Ticker':<7}{f'{window}m move':>9}{'Spike was':>12}{'Spike size':>12}"
          f"{'Since spike':>13}{f'{window}m ago':>10}{'Now':>10}{'Prev close':>12}{'Volume':>12}  Company")
    print("-" * 128)
    for i, r in enumerate(rows[:top], 1):
        ago = f"{r['spike_ago']}m ago"
        flag = "  [no trades for %dm - halted?]" % r["last_trade_ago"] if r["last_trade_ago"] >= 4 else ""
        print(f"{i:>2}  {r['symbol']:<7}{r['gain']:>+8.2f}%{ago:>12}{r['spike_size']:>+11.2f}%"
              f"{r['since_spike']:>+12.2f}%{r['old_price']:>10.2f}{r['price']:>10.2f}{r['prev_close']:>12.2f}"
              f"{r['volume']:>12,}  {r['name'][:24]}{flag}")


def scan(args):
    print("Finding candidates...", flush=True)
    info = get_candidates(args.candidates, args.wide)
    if not info:
        print("Yahoo returned no stocks. Wait a minute and try again.")
        return
    print(f"Checking minute-by-minute prices on {len(info)} stocks...", flush=True)
    bars = get_minute_bars(list(info))
    if not bars:
        print("No minute data came back. Yahoo may be rate limiting you; wait a few minutes.")
        return

    now = pd.Timestamp.now(tz="America/New_York")
    newest = max(df.index[-1] for df in bars.values()).tz_convert("America/New_York")
    age = (now - newest).total_seconds() / 60
    if age > 20:
        print(f"\n*** MARKET CLOSED: replaying the end of the last session "
              f"({newest:%a %b %d, %I:%M %p} ET). Not live. ***\n")
        now = newest
    else:
        print(f"\n{now:%a %b %d, %I:%M:%S %p} ET  |  newest price bar started {age:.0f} min ago\n")
        if age > 3:
            print("*** WARNING: this data feed is lagging. Check a live quote before trading. ***\n")
    show(rank(bars, info, now, args.minutes, args.min_volume, args.losers), args.top, args.minutes)


def main():
    p = argparse.ArgumentParser(description="Rank stocks by gain or drop over the last 15 minutes.")
    p.add_argument("--minutes", type=int, default=15, help="look-back window (default 15)")
    p.add_argument("--top", type=int, default=20, help="rows to show (default 20)")
    p.add_argument("--min-volume", type=int, default=10_000,
                   help="min shares traded in the window (default 10000)")
    p.add_argument("--candidates", type=int, default=500,
                   help="how many of today's gainers, and losers, to check (default 500)")
    p.add_argument("--losers", action="store_true", help="rank the biggest drops instead")
    p.add_argument("--wide", action="store_true", help="check every eligible stock (slow)")
    p.add_argument("--watch", type=int, metavar="SECONDS", help="rescan after this many seconds")
    args = p.parse_args()

    while True:
        try:
            scan(args)
        except ImportError:
            sys.exit("Missing a package. Run: pip install -U yfinance pandas")
        except Exception as e:
            print(f"Scan failed: {type(e).__name__}: {e}")
            if not args.watch:
                sys.exit(1)
        if not args.watch:
            break
        print(f"\nNext scan in {args.watch}s (Ctrl+C to stop)\n")
        time.sleep(args.watch)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
