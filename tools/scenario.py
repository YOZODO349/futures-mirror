"""模拟盘联调脚本：改倍数、让代下单手在目标账号上开平仓, 每步之间留出时间"""
import json
import sys
import time

DATA = "data"
with open(f"{DATA}/accounts.json", encoding="utf-8") as _f:
    T1, T2 = json.load(_f)["targets"][:2]


def settings(multiple, by_target=None):
    with open(f"{DATA}/设置.json", "w", encoding="utf-8") as f:
        json.dump({"倍数": multiple, "各目标账号单独倍数": by_target or {}}, f, ensure_ascii=False, indent=1)
    time.sleep(1.0)


def hand(investor, action, volume, instrument="IF2612", exchange="CFFEX"):
    with open(f"{DATA}/hand_cmd.txt", "w", encoding="utf-8") as f:
        f.write(f"{investor} {exchange} {instrument} {action} {volume}\n")
    print("->", investor, instrument, action, volume)
    time.sleep(float(sys.argv[1]) if len(sys.argv) > 1 else 2.5)


if __name__ == "__main__":
    settings(2)
    hand(T2, "buy_open", 1)
    hand(T2, "sell_close", 2)
    hand(T1, "buy_close", 1)
    settings(2, {T1: 3})
    hand(T1, "sell_open", 1)
    hand(T1, "buy_close", 2)
