"""FII-Buy-Tracker: stock-wise aggressive FII buying from NSE bulk + block deals (EOD).
NSE does not label FIIs in bulk/block data, so FIIs are matched by client-name keywords
(edit FII_KEYS / NOT_FII below). Alerts go to Telegram, grouped stock-wise.
"""
import os, io, re, json, datetime as dt
import requests
import pandas as pd

URLS = {"BULK": "https://nsearchives.nseindia.com/content/equities/bulk.csv",
        "BLOCK": "https://nsearchives.nseindia.com/content/equities/block.csv"}
MIN_CR = 100.0      # alert if FII NET buy in a stock >= Rs 100 cr that day
STRONG_CR = 250.0   # tag STRONG at >= Rs 250 cr, or 2+ FII buyers, or 2+ day streak
STATE = "fii_state.json"
HDR = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)", "Accept": "*/*",
       "Referer": "https://www.nseindia.com/"}

# client-name keywords that usually mean a foreign investor (edit freely)
FII_KEYS = [r"FPI", r"FII", r"MAURITIUS", r"SINGAPORE", r"LUXEMBOURG", r"IRELAND", r"CAYMAN",
            r"GOLDMAN SACHS", r"MORGAN STANLEY", r"J\.?P\.? ?MORGAN", r"CITIGROUP", r"NOMURA",
            r"SOCIETE GENERALE", r"BNP PARIBAS", r"UBS", r"BARCLAYS", r"MERRILL", r"BOFA",
            r"VANGUARD", r"BLACKROCK", r"ABU DHABI", r"GIC", r"NORGES", r"FIDELITY",
            r"CAPITAL GROUP", r"AMUNDI", r"ALLIANZ", r"INVESCO", r"SCHRODER", r"OVERSEAS",
            r"OFFSHORE", r"EMERGING", r"ASIA", r"GLOBAL", r"INTERNATIONAL", r"\bLLC\b", r"\bPLC\b",
            r"\bLTD\.? ?\(?(?:MAURITIUS|SINGAPORE)"]
# names that look foreign but are Indian (excluded)
NOT_FII = [r"MUTUAL FUND", r"\bMF\b", r"HDFC", r"\bSBI\b", r"ICICI", r"AXIS", r"KOTAK",
           r"NIPPON", r"ADITYA BIRLA", r"LIC OF INDIA", r"LIFE INSURANCE"]


def is_fii(name):
    n = str(name).upper()
    if any(re.search(p, n) for p in NOT_FII):
        return False
    return any(re.search(p, n) for p in FII_KEYS)


def _col(cols, *keys):
    for c in cols:
        if all(k in c for k in keys):
            return c
    raise KeyError(keys)


def normalize(raw, kind):
    df = raw.copy()
    df.columns = [str(c).strip().lower() for c in df.columns]
    c = df.columns
    out = pd.DataFrame({
        "date": pd.to_datetime(df[_col(c, "date")].astype(str).str.strip(), format="%d-%b-%Y", errors="coerce"),
        "symbol": df[_col(c, "symbol")].astype(str).str.strip(),
        "client": df[_col(c, "client")].astype(str).str.strip(),
        "side": df[_col(c, "buy")].astype(str).str.strip().str.upper().str[:1],  # B / S
        "qty": pd.to_numeric(df[_col(c, "quantity")].astype(str).str.replace(",", ""), errors="coerce"),
        "price": pd.to_numeric(df[_col(c, "price")].astype(str).str.replace(",", ""), errors="coerce"),
    })
    out["kind"] = kind
    out = out.dropna(subset=["date", "qty", "price"])
    out["cr"] = out["qty"] * out["price"] / 1e7
    return out


def fetch_all():
    frames = []
    for kind, url in URLS.items():
        try:
            r = requests.get(url, headers=HDR, timeout=60)
            if r.status_code == 200 and len(r.text) > 50:
                frames.append(normalize(pd.read_csv(io.StringIO(r.text)), kind))
            else:
                print(kind, "HTTP", r.status_code)
        except Exception as e:
            print(kind, "error", e)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def analyze(deals, history):
    """deals: normalized rows of ONE day. Returns list of per-stock dicts (net buy >= 0)."""
    d = deals[deals["client"].map(is_fii)]
    day = deals["date"].iloc[0].date().isoformat()
    res = []
    for sym, g in d.groupby("symbol"):
        buys, sells = g[g["side"] == "B"], g[g["side"] == "S"]
        net = buys["cr"].sum() - sells["cr"].sum()
        if net <= 0:
            continue
        # streak of consecutive earlier saved days with net FII buying in this stock
        streak = 1
        for dd in sorted((x for x in history if x < day), reverse=True):
            if history[dd].get(sym, 0) > 0:
                streak += 1
            else:
                break
        by_client = buys.groupby(["client", "kind"])["cr"].sum().sort_values(ascending=False)
        avg = (buys["cr"].sum() * 1e7 / buys["qty"].sum()) if buys["qty"].sum() else 0
        res.append(dict(symbol=sym, net=net, buy=buys["cr"].sum(), sell=sells["cr"].sum(),
                        avg=avg, buyers=by_client, streak=streak, day=day))
    return res


def block(r):
    strong = r["net"] >= STRONG_CR or len(r["buyers"].index.get_level_values(0).unique()) >= 2 or r["streak"] >= 2
    tag = "STRONG" if strong else "BUY"
    lines = [f"{r['symbol']} | FII net buy Rs {r['net']:.1f} cr [{tag}]",
             f"  Buy Rs {r['buy']:.1f} cr | Sell Rs {r['sell']:.1f} cr | Avg buy price {r['avg']:.2f}"]
    for (cl, kind), cr in list(r["buyers"].items())[:4]:
        lines.append(f"  {cl[:38]} ({kind}) Rs {cr:.1f} cr")
    if r["streak"] >= 2:
        lines.append(f"  Streak: {r['streak']} din lagatar FII buying")
    return "\n".join(lines)


def tg(text):
    tok, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        print(text); return
    requests.post(f"https://api.telegram.org/bot{tok}/sendMessage",
                  data={"chat_id": chat, "text": text}, timeout=30)


def tg_blocks(head, blocks, limit=3800):
    msg = head
    for b in blocks:
        if len(msg) + len(b) + 2 > limit:
            tg(msg); msg = ""
        msg = (msg + "\n\n" + b) if msg else b
    if msg:
        tg(msg)


def main():
    deals = fetch_all()
    if deals.empty:
        print("No deals data"); return
    state = json.load(open(STATE)) if os.path.exists(STATE) else {"history": {}, "sent": {}}
    hist, sent = state["history"], state["sent"]
    day_ts = deals["date"].max()
    day = day_ts.date().isoformat()
    res = analyze(deals[deals["date"] == day_ts], hist)
    hist[day] = {r["symbol"]: round(r["net"], 2) for r in res}      # all net-buy stocks, for streaks
    todo = [r for r in res if r["net"] >= MIN_CR and r["symbol"] not in sent.get(day, [])]
    todo.sort(key=lambda r: -r["net"])
    sent.setdefault(day, []).extend(r["symbol"] for r in todo)
    if sent.get(day) is not None and len(sent) > 10:
        for k in sorted(sent)[:-10]: sent.pop(k)
    for k in sorted(hist)[:-15]: hist.pop(k)
    head = f"FII Buy Tracker | {day} | {len(todo)} stocks with FII net buy >= Rs {MIN_CR:.0f} cr"
    if todo:
        tg_blocks(head, [block(r) for r in todo])
    else:
        tg(head + "\nAaj koi aggressive FII buying nahi mili.")
    json.dump(state, open(STATE, "w"))


if __name__ == "__main__":
    main()
