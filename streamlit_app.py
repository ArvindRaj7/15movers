"""Web version of the spike scanner. Needs spike_scanner.py in the same folder."""
import pandas as pd
import streamlit as st

import spike_scanner as scanner

WINDOW = 15  # minutes the game runs behind
ET = "America/New_York"
COMMISSION = 5   # SMG charges $5 per trade, so $10 to buy and sell
MIN_SHARES = 10  # SMG minimum buy order

st.set_page_config(page_title="Spike Scanner", layout="wide")


class NoData(Exception):
    pass


# Cached results are shared by everyone using the site, so refreshing the page
# doesn't send Yahoo a new pile of requests. Errors are never cached.
@st.cache_data(ttl=85, show_spinner="Checking the market for movers...")
def load_candidates(limit):
    info = scanner.get_candidates(limit, wide=False)
    if not info:
        raise NoData("Yahoo returned no stocks.")
    return info, scanner.using_backup, scanner.checked


@st.cache_data(ttl=90, show_spinner="Checking minute-by-minute prices...")
def load_bars(symbols):
    bars = scanner.get_minute_bars(list(symbols))
    if not bars:
        raise NoData("Yahoo returned no minute-by-minute prices.")
    return bars, pd.Timestamp.now(tz=ET)


def estimate(r, invested, losers):
    """Whole shares at the 15m-ago price, and the profit if closed at the current one."""
    shares = int((invested - COMMISSION) // r["old_price"])
    if shares < MIN_SHARES:
        return None, None
    move = r["price"] - r["old_price"]
    return shares, shares * (-move if losers else move) - 2 * COMMISSION


def status(r, shares):
    notes = []
    if shares is None:
        notes.append(f"Too pricey for {MIN_SHARES} shares")
    if r["last_trade_ago"] >= 4:
        notes.append(f"No trades for {r['last_trade_ago']}m, halted?")
    return ". ".join(notes)


def to_table(rows, invested, losers):
    move, spike = ("drop", "Drop") if losers else ("gain", "Spike")
    rows = [(r, *estimate(r, invested, losers)) for r in rows]
    return pd.DataFrame([{
        "Ticker": r["symbol"],
        f"15m {move}": r["gain"],
        "Est. profit": profit,
        "Shares": shares,
        f"{spike} was": r["spike_ago"],
        "Game catches up in": max(0, WINDOW - r["spike_ago"]),
        f"{spike} size": r["spike_size"],
        f"Since {spike.lower()}": r["since_spike"],
        "15m ago": r["old_price"],
        "Now": r["price"],
        "Prev close": r["prev_close"],
        "Volume": r["volume"],
        "Status": status(r, shares),
        "Company": r["name"],
    } for r, shares, profit in rows]).astype({"Est. profit": "Float64", "Shares": "Int64"})


Num = st.column_config.NumberColumn
PCT = Num(format="%+.2f%%")
USD = Num(format="$%.2f")
COLUMNS = {
    "15m gain": PCT,
    "15m drop": PCT,
    "Est. profit": Num(format="dollar", help="Opening at the 15m-ago price and closing at the current one, after $10 in fees"),
    "Shares": Num(format="localized", help="Whole shares your money covers at the 15m-ago price"),
    "Spike was": Num(format="%d min ago", help="When the biggest one-minute jump happened"),
    "Drop was": Num(format="%d min ago", help="When the biggest one-minute drop happened"),
    "Game catches up in": Num(format="%d min", help="Estimate, assuming the game runs exactly 15 minutes behind"),
    "Spike size": PCT,
    "Drop size": PCT,
    "Since spike": Num(format="%+.2f%%", help="Negative means it's already fading"),
    "Since drop": Num(format="%+.2f%%", help="Positive means it's already bouncing back, which hurts a short"),
    "15m ago": Num(format="$%.2f", help="Should be close to the game's price. Check before you trade"),
    "Now": USD,
    "Prev close": USD,
    "Volume": Num(format="localized", help="Shares traded in the last 15 minutes"),
}

st.title("Spike Scanner")
st.caption("Biggest moves over the last 15 minutes. Excluded SMG stocks and anything under $3 are left out.")

with st.sidebar:
    invested = st.slider("Money invested per stock", 1_000, 100_000, 10_000, step=1_000, format="$%d")
    top = st.slider("Rows to show", 5, 50, 20, step=5)
    limit = st.select_slider("Gainers and losers to check", [50, 100, 150, 200, 300], value=150,
                             help="This many of each. More finds more, but it's slower and Yahoo is likelier to block it")
    min_volume = st.number_input("Min shares traded in 15 min", 0, value=10_000, step=5_000)
    auto = st.toggle("Refresh every 2 minutes")


def show_side(bars, info, now, losers):
    rows = scanner.rank(bars, info, now, WINDOW, min_volume, losers)[:top]
    if not rows:
        st.info("No stocks matched. Try lowering the minimum shares traded.")
        return
    st.dataframe(to_table(rows, invested, losers), column_config=COLUMNS, hide_index=True,
                 width="stretch", height=38 + 35 * len(rows))
    action = f"short \\${invested:,} of" if losers else f"put \\${invested:,} into"
    note = (f"Est. profit assumes you {action} that one stock, the game fills at the 15m-ago price, "
            "and you close about 15 minutes from now, when the game reaches the current price. "
            "It's an estimate, not a guarantee.")
    if losers:
        note += " If you miss that moment and the stock bounces, you can lose money, and there's no cap on how much."
    st.caption(note)


@st.fragment(run_every=120 if auto else None)
def results():
    if st.button("Scan now", type="primary"):
        st.caption("Prices are reused for up to 90 seconds so Yahoo doesn't block the site.")
    try:
        info, backup, checked = load_candidates(limit)
        bars, scanned = load_bars(tuple(sorted(info)))
    except Exception as e:
        limited = "RateLimit" in type(e).__name__ or isinstance(e, NoData) or "401" in str(e)
        st.error("Yahoo isn't sending data right now, even after a fresh try. Wait a few minutes and hit Scan now."
                 if limited else "The scan failed.")
        st.caption(f"Details: {type(e).__name__}: {e}")
        return

    if backup:
        st.warning("The whole-market scan didn't work this time, so this is a short backup list. It can miss "
                   "stocks, especially small ones. Try again in a couple of minutes.")
    newest = max(df.index[-1] for df in bars.values()).tz_convert(ET)
    lag = (scanned - newest).total_seconds() / 60
    now = scanned
    if lag > 20:
        now = newest
        st.warning(f"Market closed. Replaying the end of the last session ({newest:%a %b %d, %I:%M %p} ET). Not live.")
    else:
        st.write(f"Scanned **{scanned:%I:%M:%S %p} ET**, checked {checked or len(bars):,} stocks")
        if lag > 3:
            st.warning(f"Prices are running about {lag:.0f} minutes late. Check a live quote before trading.")
        if scanned.hour * 60 + scanned.minute < 9 * 60 + 46:
            st.info("The scanner needs 15 minutes of trading first, so results start around 9:46 AM ET.")

    gainers, losers = st.tabs(["Biggest gainers (buy)", "Biggest losers (short)"])
    with gainers:
        show_side(bars, info, now, losers=False)
    with losers:
        show_side(bars, info, now, losers=True)


results()
