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
@st.cache_data(ttl=300, show_spinner="Finding today's movers...")
def load_candidates(limit):
    info = scanner.get_candidates(limit, wide=False)
    if not info:
        raise NoData("Yahoo returned no stocks.")
    return info


@st.cache_data(ttl=90, show_spinner="Checking minute-by-minute prices...")
def load_bars(symbols):
    bars = scanner.get_minute_bars(list(symbols))
    if not bars:
        raise NoData("Yahoo returned no minute-by-minute prices.")
    return bars, pd.Timestamp.now(tz=ET)


def estimate(r, invested):
    """Whole shares bought at the 15m-ago price, and the profit if sold at the current one."""
    shares = int((invested - COMMISSION) // r["old_price"])
    if shares < MIN_SHARES:
        return None, None
    return shares, shares * (r["price"] - r["old_price"]) - 2 * COMMISSION


def status(r, shares):
    notes = []
    if shares is None:
        notes.append(f"Too pricey for {MIN_SHARES} shares")
    if r["last_trade_ago"] >= 4:
        notes.append(f"No trades for {r['last_trade_ago']}m, halted?")
    return ". ".join(notes)


def to_table(rows, invested):
    rows = [(r, *estimate(r, invested)) for r in rows]
    return pd.DataFrame([{
        "Ticker": r["symbol"],
        "15m gain": r["gain"],
        "Est. profit": profit,
        "Shares": shares,
        "Spike was": r["spike_ago"],
        "Game catches up in": max(0, WINDOW - r["spike_ago"]),
        "Spike size": r["spike_size"],
        "Since spike": r["since_spike"],
        "15m ago": r["old_price"],
        "Now": r["price"],
        "Prev close": r["prev_close"],
        "Volume": r["volume"],
        "Status": status(r, shares),
        "Company": r["name"],
    } for r, shares, profit in rows]).astype({"Est. profit": "Float64", "Shares": "Int64"})


PCT = st.column_config.NumberColumn(format="%+.2f%%")
USD = st.column_config.NumberColumn(format="$%.2f")
COLUMNS = {
    "15m gain": PCT,
    "Est. profit": st.column_config.NumberColumn(
        format="dollar", help="If you buy at the 15m-ago price and sell at the current one, after $10 in fees"),
    "Shares": st.column_config.NumberColumn(format="localized", help="Whole shares your money buys at the 15m-ago price"),
    "Spike was": st.column_config.NumberColumn(
        format="%d min ago", help="When the biggest one-minute jump happened"),
    "Game catches up in": st.column_config.NumberColumn(
        format="%d min", help="Estimate, assuming the game runs exactly 15 minutes behind"),
    "Spike size": PCT,
    "Since spike": st.column_config.NumberColumn(
        format="%+.2f%%", help="Negative means it's already fading"),
    "15m ago": st.column_config.NumberColumn(
        format="$%.2f", help="Should be close to the game's price. Check before you trade"),
    "Now": USD,
    "Prev close": USD,
    "Volume": st.column_config.NumberColumn(format="localized", help="Shares traded in the last 15 minutes"),
}

st.title("Spike Scanner")
st.caption("Biggest gains over the last 15 minutes. Excluded SMG stocks and anything under $3 are left out.")

with st.sidebar:
    invested = st.slider("Money invested per stock", 1_000, 100_000, 10_000, step=1_000, format="$%d")
    top = st.slider("Rows to show", 5, 50, 20, step=5)
    limit = st.select_slider("Top gainers to check", [100, 200, 300, 500], value=200,
                             help="More finds more, but it's slower and Yahoo is likelier to block it")
    min_volume = st.number_input("Min shares traded in 15 min", 0, value=10_000, step=5_000)
    auto = st.toggle("Refresh every 2 minutes")


@st.fragment(run_every=120 if auto else None)
def results():
    if st.button("Scan now", type="primary"):
        st.caption("Prices are reused for up to 90 seconds so Yahoo doesn't block the site.")
    try:
        info = load_candidates(limit)
        bars, scanned = load_bars(tuple(sorted(info)))
    except Exception as e:
        limited = "RateLimit" in type(e).__name__ or isinstance(e, NoData)
        st.error("Yahoo isn't sending data right now, probably a rate limit. Wait a few minutes and hit Scan now."
                 if limited else "The scan failed.")
        st.caption(f"Details: {type(e).__name__}: {e}")
        return

    newest = max(df.index[-1] for df in bars.values()).tz_convert(ET)
    lag = (scanned - newest).total_seconds() / 60
    now = scanned
    if lag > 20:
        now = newest
        st.warning(f"Market closed. Replaying the end of the last session ({newest:%a %b %d, %I:%M %p} ET). Not live.")
    else:
        st.write(f"Scanned **{scanned:%I:%M:%S %p} ET**, checked {len(bars)} stocks")
        if lag > 3:
            st.warning(f"Prices are running about {lag:.0f} minutes late. Check a live quote before trading.")
        if scanned.hour * 60 + scanned.minute < 9 * 60 + 46:
            st.info("The scanner needs 15 minutes of trading first, so results start around 9:46 AM ET.")

    rows = scanner.rank(bars, info, now, WINDOW, min_volume)[:top]
    if not rows:
        st.info("No stocks matched. Try lowering the minimum shares traded.")
        return
    st.dataframe(to_table(rows, invested), column_config=COLUMNS, hide_index=True, width="stretch",
                 height=38 + 35 * len(rows))
    st.caption(f"Est. profit assumes you put \\${invested:,} into that one stock, the game fills at the 15m-ago price, "
               "and the stock holds its current price until the game catches up. It's an estimate, not a guarantee.")


results()
