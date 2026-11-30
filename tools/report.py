"""把跟单流水和台账打印成人能看的摘要: python tools/report.py [起始时间 HH:MM:SS]"""
import ast
import glob
import json
import sys

since = sys.argv[1] if len(sys.argv) > 1 else ""
for path in sorted(glob.glob("data/mirror_*.jsonl"))[-1:]:
    for line in open(path, encoding="utf-8"):
        e = json.loads(line)
        clock, d = e["ts"][11:23], e["data"]
        if clock < since:
            continue
        if e["tag"] == "target":
            ev = d["event"]
            acts = "; ".join(f"{a['direction']} {a['offset']} {a['volume']} [{a['memo']}]" if "memo" in a else f"cancel {a}" for a in d["actions"]) or "不下单"
            print(clock, f"目标 {ev['investor']} {ev['instrument']} {ev['side']} {ev['kind']} {ev['volume']} 手  x{d['multiple']:g} -> {acts}  ({d['cost_ms']} ms)")
        elif e["tag"] == "fill":
            t = ast.literal_eval(d)
            print(clock, f"  主账号成交 {t['memo']} {t['volume']} 手 @ {t['price']}")
        elif e["tag"] in ("settings", "mismatch", "error", "poll_error", "cancel", "skipped_open", "start"):
            print(clock, e["tag"], str(d)[:200])
        elif e["tag"] == "sent" and (d["order_id"] is None or d["order_id"] < 0):
            print(clock, "  报单失败", d)

ledger = json.load(open("data/ledger.json", encoding="utf-8"))
print("\n锚定号      目标账号     合约    目标方向 目标开/剩  倍数  主账号各腿(成交/应成@均价)")
for a in ledger["anchors"]:
    legs = "  ".join(f"{l['memo'].split('/')[1]}:{l['filled']}/{l['want']}@{(l['amount'] / l['filled'] if l['filled'] else 0):.1f}" + ("!" if l["failed"] or any(int(k) not in l.get("chase_ids", []) for k in l["cancels"]) else "") for l in a["legs"])
    print(f"{a['id']:<11} {a['target']}  {a['instrument']:<7} {a['target_side']:<6}  {a['target_open']}/{a['target_left']}      {a['multiple']:g}    {legs}")
print("未锚定平仓:", [(u["investor"], u["instrument"], u["side"], u["volume"]) for u in ledger["unanchored"]])
