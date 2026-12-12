#!/usr/bin/env python3
"""SilentTrader Outlook: data job.

Computes (1) currency strength from swing-structure trends on D1 and W1,
(2) a walk-forward backtest of that ranking, (3) Gold COT index (CFTC),
(4) Gold monthly seasonality vs baseline. Writes docs/data.json.

  python build.py            # real data (Yahoo Finance + CFTC)
  python build.py --demo     # synthetic data, for testing the pipeline offline
"""
import argparse, io, json, sys, time, zipfile, datetime as dt
import numpy as np
import pandas as pd

CCY = ["USD", "EUR", "GBP", "JPY", "AUD", "CAD", "NZD", "CHF"]
PAIRS = ("EURUSD GBPUSD AUDUSD NZDUSD USDJPY USDCAD USDCHF "
         "EURGBP EURJPY EURAUD EURCAD EURNZD EURCHF "
         "GBPJPY GBPAUD GBPCAD GBPNZD GBPCHF "
         "AUDJPY AUDCAD AUDNZD AUDCHF NZDJPY NZDCAD NZDCHF "
         "CADJPY CADCHF CHFJPY").split()
GOLD_TICKER = "GC=F"
GOLD_CFTC_CODE = "088691"
SWING_K = 3          # bars each side of a pivot
HORIZONS = (5, 10)   # backtest holding periods in days
OUT = "docs/data.json"


# ---------------------------------------------------------------- data fetch
def fetch_yahoo(ticker, retries=3, start="2003-01-01"):
    import requests
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}"
    p1 = int(pd.Timestamp(start).timestamp())
    p2 = int(time.time()) + 86400
    last = None
    for n in range(retries):
        try:
            # explicit period1/period2: range=max makes Yahoo return monthly bars
            r = requests.get(url, params={"period1": p1, "period2": p2, "interval": "1d"},
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
            r.raise_for_status()
            res = r.json()["chart"]["result"][0]
            q = res["indicators"]["quote"][0]
            idx = pd.to_datetime(res["timestamp"], unit="s").normalize()
            df = pd.DataFrame({"high": q["high"], "low": q["low"], "close": q["close"]}, index=idx)
            df = df[~df.index.duplicated(keep="last")].dropna()
            gran = res.get("meta", {}).get("dataGranularity")
            if len(df) < 1500 or (gran and gran != "1d"):
                raise ValueError(f"only {len(df)} rows, granularity {gran}")
            time.sleep(0.4)
            return df
        except Exception as e:  # noqa
            last = e
            time.sleep(2 * (n + 1))
    raise RuntimeError(f"Yahoo fetch failed for {ticker}: {last}")


def fetch_cot(years=4):
    import requests
    frames = []
    this = dt.date.today().year
    for y in range(this - years + 1, this + 1):
        url = f"https://www.cftc.gov/files/dea/history/fut_disagg_txt_{y}.zip"
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=60)
        if r.status_code != 200:
            print(f"  COT {y}: HTTP {r.status_code}, skipped")
            continue
        z = zipfile.ZipFile(io.BytesIO(r.content))
        df = pd.read_csv(z.open(z.namelist()[0]), dtype={"CFTC_Contract_Market_Code": str},
                         low_memory=False)
        frames.append(df)
    if not frames:
        raise RuntimeError("no COT files downloaded")
    df = pd.concat(frames)
    df["CFTC_Contract_Market_Code"] = df["CFTC_Contract_Market_Code"].str.strip()
    g = df[df["CFTC_Contract_Market_Code"] == GOLD_CFTC_CODE].copy()
    if g.empty:
        raise RuntimeError("Gold contract code not found in COT files")
    g["date"] = pd.to_datetime(g["Report_Date_as_YYYY-MM-DD"])
    g = g.sort_values("date").drop_duplicates("date").set_index("date")
    return pd.DataFrame({
        "mm_net": g["M_Money_Positions_Long_All"] - g["M_Money_Positions_Short_All"],
        "pm_net": g["Prod_Merc_Positions_Long_All"] - g["Prod_Merc_Positions_Short_All"],
        "oi": g["Open_Interest_All"]})


# --------------------------------------------------------------- demo data
def demo_prices(seed=7):
    rng = np.random.default_rng(seed)
    idx = pd.bdate_range("2004-01-01", dt.date.today())
    n = len(idx)
    # latent currency strength: slow trending random walks, so ranking has structure
    lat = {}
    for c in CCY:
        steps = rng.normal(0, 0.0045, n)
        trend = np.sign(np.sin(np.arange(n) / rng.uniform(120, 400) + rng.uniform(0, 6)))
        lat[c] = np.cumsum(steps + 0.0006 * trend)
    def mk(logp):
        close = 1.1 * np.exp(logp)
        rg = np.abs(rng.normal(0, 0.003, n)) * close
        return pd.DataFrame({"high": close + rg, "low": close - rg, "close": close}, index=idx)
    fx = {p: mk(lat[p[:3]] - lat[p[3:]] + np.cumsum(rng.normal(0, 0.0015, n))) for p in PAIRS}
    month = idx.month.values
    seas = np.where(np.isin(month, [1, 2, 8, 9]), 0.0006, np.where(np.isin(month, [3, 6]), -0.0003, 0.0))
    g = np.cumsum(rng.normal(0.0002, 0.009, n) + seas)
    gold = mk(g)
    gold[["high", "low", "close"]] *= 400
    return fx, gold


def demo_cot(seed=3):
    rng = np.random.default_rng(seed)
    idx = pd.date_range(end=dt.date.today(), periods=260, freq="W-TUE")
    mm = np.cumsum(rng.normal(0, 9000, len(idx))) + 150000
    return pd.DataFrame({"mm_net": mm, "pm_net": -mm * 0.8 + rng.normal(0, 6000, len(idx)),
                         "oi": 500000 + rng.normal(0, 8000, len(idx))}, index=idx)


# ------------------------------------------------------------ trend engine
def trend_series(h, l, c, k=SWING_K):
    """+1 / 0 / -1 per bar, using only information known at that bar.

    A swing high/low needs k bars on each side, so it is confirmed k bars late.
    Up = higher high and higher low; down = lower high and lower low; else 0.
    A close beyond the protected swing sets the trend back to 0 (live break).
    """
    n = len(c)
    out = np.zeros(n, dtype=np.int8)
    ph, pl = [], []
    for t in range(n):
        i = t - k
        if i >= k:
            if h[i] >= h[i - k:i + k + 1].max():
                ph.append(h[i])
            if l[i] <= l[i - k:i + k + 1].min():
                pl.append(l[i])
        if len(ph) >= 2 and len(pl) >= 2:
            if ph[-1] > ph[-2] and pl[-1] > pl[-2]:
                tr = 1
            elif ph[-1] < ph[-2] and pl[-1] < pl[-2]:
                tr = -1
            else:
                tr = 0
            if tr == 1 and c[t] < pl[-1]:
                tr = 0
            elif tr == -1 and c[t] > ph[-1]:
                tr = 0
            out[t] = tr
    return out


def trend_df(df):
    return pd.Series(trend_series(df["high"].values, df["low"].values, df["close"].values), index=df.index)


def weekly(df):
    w = df.resample("W-FRI").agg({"high": "max", "low": "min", "close": "last"}).dropna()
    return w


def strength_frames(fx):
    """Return (d1_scores, w1_scores, closes) DataFrames on a shared daily index."""
    closes = pd.concat({p: d["close"] for p, d in fx.items()}, axis=1).sort_index().ffill()
    closes = closes.dropna(thresh=int(len(PAIRS) * 0.8))
    idx = closes.index
    d1 = pd.DataFrame(0.0, index=idx, columns=CCY)
    w1 = pd.DataFrame(0.0, index=idx, columns=CCY)
    for p, df in fx.items():
        b, q = p[:3], p[3:]
        td = trend_df(df).reindex(idx).ffill().fillna(0)
        tw = trend_df(weekly(df)).reindex(idx, method="ffill").fillna(0)
        d1[b] += td; d1[q] -= td
        w1[b] += tw; w1[q] -= tw
    return d1, w1, closes


# ---------------------------------------------------------------- backtest
def backtest(score, closes):
    """Walk-forward: each day pick strongest vs weakest currency, trade that pair.

    score: DataFrame (date x CCY). Signal uses only data up to that day's close;
    entry = that close, exit = close after h days. Overlapping trades are counted
    as they occur, so effective sample size is about n/h (used for z).
    """
    idx = score.index
    n = len(idx)
    rows = []
    pos = {p: i for i, p in enumerate(closes.columns)}
    cv = closes.values
    sv = score.values
    order = {c: i for i, c in enumerate(CCY)}
    for t in range(n - max(HORIZONS)):
        s = sv[t]
        top, bot = int(np.argmax(s)), int(np.argmin(s))
        a, b = CCY[top], CCY[bot]
        if a + b in pos: p, d = a + b, 1
        elif b + a in pos: p, d = b + a, -1
        else: continue
        gap = s[top] - s[bot]
        for h in HORIZONS:
            r = d * (cv[t + h, pos[p]] / cv[t, pos[p]] - 1) * 100
            rows.append((idx[t], h, gap, r))
    df = pd.DataFrame(rows, columns=["date", "h", "gap", "ret"])
    if df.empty:
        return {}
    split = df["date"].iloc[int(len(df) * 0.6)]
    out = []
    for thr, label in ((0, "Every day"), (10, "Gap 10 or more"), (16, "Gap 16 or more")):
        for h in HORIZONS:
            for part, sub in (("Earlier 60%", df[df.date < split]), ("Later 40%", df[df.date >= split])):
                x = sub[(sub.h == h) & (sub.gap >= thr)]["ret"]
                n_ = len(x)
                if n_ < 30:
                    out.append(dict(rule=label, days=h, part=part, n=n_, hit=None, avg=None, z=None))
                    continue
                hit = float((x > 0).mean())
                n_eff = max(n_ / h, 1)
                z = (hit - 0.5) / np.sqrt(0.25 / n_eff)
                out.append(dict(rule=label, days=h, part=part, n=int(n_), hit=round(hit * 100, 1),
                                avg=round(float(x.mean()), 3), z=round(float(z), 2)))
    return out


# ------------------------------------------------------------------- gold
def seasonality(gold):
    m = gold["close"].resample("ME").last().dropna()
    r = m.pct_change().dropna() * 100
    base_up = float((r > 0).mean() * 100)
    mean_all = float(r.mean())
    rows = []
    for mo in range(1, 13):
        x = r[r.index.month == mo]
        up = float((x > 0).mean() * 100)
        rows.append(dict(month=mo, years=int(len(x)), up=round(up, 1),
                         edge=round(up - base_up, 1),
                         median=round(float(x.median()), 2),
                         excess=round(float((x - mean_all).mean()), 2)))
    return dict(baseline_up=round(base_up, 1), first=str(r.index[0].date()),
                last=str(r.index[-1].date()), months=rows)


def cot_block(cot):
    if cot is None or len(cot) < 10:
        return dict(report_date="unavailable", mm_net=0, mm_index_3y=None, mm_index_1y=None,
                    pm_index_3y=None, weeks=0, series=[])
    def idx(s, w):
        t = s.tail(w)
        lo, hi = t.min(), t.max()
        return None if hi == lo else round(float((s.iloc[-1] - lo) / (hi - lo) * 100), 1)
    tail = cot.tail(26)
    mm3 = cot["mm_net"].tail(156)
    series = []
    for d, v in tail["mm_net"].items():
        lo, hi = mm3.min(), mm3.max()
        series.append(dict(d=str(d.date()), v=int(v),
                           i=None if hi == lo else round(float((v - lo) / (hi - lo) * 100), 1)))
    return dict(report_date=str(cot.index[-1].date()), mm_net=int(cot["mm_net"].iloc[-1]),
                mm_index_3y=idx(cot["mm_net"], 156), mm_index_1y=idx(cot["mm_net"], 52),
                pm_index_3y=idx(cot["pm_net"], 156), weeks=int(len(cot)), series=series)


# ------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()

    if a.demo:
        fx, gold = demo_prices(); cot = demo_cot()
    else:
        fx, failed = {}, []
        for p in PAIRS:
            print("fetch", p)
            try:
                fx[p] = fetch_yahoo(p + "=X")
            except Exception as e:  # skip one bad pair instead of failing the whole run
                print("  SKIPPED", p, "->", e)
                failed.append(p)
        if len(fx) < 21:
            raise RuntimeError(f"only {len(fx)} of 28 pairs downloaded; failed: {failed}")
        print("fetch gold"); gold = fetch_yahoo(GOLD_TICKER)
        print("fetch COT")
        try:
            cot = fetch_cot()
        except Exception as e:  # dashboard still works without COT
            print("  COT UNAVAILABLE ->", e)
            cot = None

    d1, w1, closes = strength_frames(fx)
    comb = d1 + w1
    last = comb.index[-1]
    ccy_rows = [dict(ccy=c, d1=int(d1.loc[last, c]), w1=int(w1.loc[last, c]),
                     total=int(comb.loc[last, c])) for c in CCY]
    ccy_rows.sort(key=lambda r: -r["total"])
    top, bot = ccy_rows[0], ccy_rows[-1]
    if top["ccy"] + bot["ccy"] in closes.columns: pair, side = top["ccy"] + bot["ccy"], "buy"
    elif bot["ccy"] + top["ccy"] in closes.columns: pair, side = bot["ccy"] + top["ccy"], "sell"
    else: pair, side = None, None

    gd = trend_df(gold).iloc[-1]
    gw = trend_df(weekly(gold)).iloc[-1]
    prev = comb.iloc[-6] if len(comb) > 6 else comb.iloc[0]
    out = dict(
        updated=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        demo=bool(a.demo),
        skipped_pairs=[] if a.demo else failed,
        price_date=str(last.date()),
        strength=dict(max=14, rows=ccy_rows,
                      best=dict(pair=pair, side=side, strong=top["ccy"], weak=bot["ccy"],
                                gap=top["total"] - bot["total"]),
                      change_5d={c: int(comb.loc[last, c] - prev[c]) for c in CCY}),
        gold=dict(price=round(float(gold["close"].iloc[-1]), 2), trend_d1=int(gd), trend_w1=int(gw),
                  usd_total=int(comb.loc[last, "USD"]), cot=cot_block(cot),
                  seasonal=seasonality(gold)),
        backtest=backtest(comb, closes),
    )
    import os
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(out, f, indent=1)
    print("wrote", a.out, "| best:", pair, side, "| gold d1/w1:", int(gd), int(gw))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print("BUILD FAILED:", e, file=sys.stderr)
        sys.exit(1)
