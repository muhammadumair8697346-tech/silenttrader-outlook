#!/usr/bin/env python3
"""Compare old and new data.json and send a Telegram message when something changed.

  python alerts.py old.json docs/data.json

Set TELEGRAM_TOKEN and TELEGRAM_CHAT_ID (GitHub secrets). Without them the
messages are only printed.
"""
import json, os, sys, urllib.parse, urllib.request

GAP_MIN = 20          # best-pair gap (out of 28) needed to alert
COT_HI, COT_LO = 90, 10


def load(p):
    try:
        return json.load(open(p))
    except Exception:
        return None


def send(text):
    print(text, "\n")
    tok, chat = os.getenv("TELEGRAM_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not tok or not chat:
        return
    data = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{tok}/sendMessage", data, timeout=20)
    except Exception as e:
        print("telegram failed:", e)


def main(old_p, new_p):
    old, new = load(old_p), load(new_p)
    if not new or new.get("demo"):
        return
    msgs = []
    nb = new["strength"]["best"]
    ob = (old or {}).get("strength", {}).get("best") or {}
    if nb["pair"] and nb["gap"] >= GAP_MIN and (nb["pair"], nb["side"]) != (ob.get("pair"), ob.get("side")):
        msgs.append(f"Currency strength: {nb['side'].upper()} {nb['pair']} "
                    f"({nb['strong']} strong, {nb['weak']} weak, gap {nb['gap']}).")
    nc = new["gold"]["cot"]["mm_index_3y"]
    oc = ((old or {}).get("gold", {}).get("cot", {}) or {}).get("mm_index_3y")
    if nc is not None:
        if nc >= COT_HI and not (oc is not None and oc >= COT_HI):
            msgs.append(f"Gold COT: funds are crowded long (index {nc}).")
        if nc <= COT_LO and not (oc is not None and oc <= COT_LO):
            msgs.append(f"Gold COT: funds are crowded short (index {nc}).")
    g, og = new["gold"], (old or {}).get("gold", {})
    al = g["trend_d1"] == g["trend_w1"] != 0
    oal = og and og.get("trend_d1") == og.get("trend_w1") != 0 and og.get("trend_d1") == g["trend_d1"]
    if al and not oal:
        msgs.append("Gold trend: D1 and W1 both " + ("up." if g["trend_d1"] > 0 else "down."))
    if msgs:
        send("SilentTrader outlook\n" + "\n".join(msgs) + "\nAnalysis only, not advice.")
    else:
        print("no changes worth an alert")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
