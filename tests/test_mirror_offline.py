"""离线自测：用假柜台跑一遍跟单策略, 验证策略自身逻辑（不代表无限易的真实行为）"""

import json
import os
import sys
import tempfile
import time

PYSTRATEGY = os.environ.get(
    "PYSTRATEGY_DIR",
    os.path.expandvars(r"%APPDATA%\InfiniTrader_SimulationX64\pyStrategy"),
)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ["FM_HOME"] = ROOT
sys.path[:0] = [PYSTRATEGY, os.path.join(ROOT, "strategy")]

from pythongo import infini  # noqa: E402
from pythongo.classdef import OrderData, TickData, TradeData  # noqa: E402

MASTER, T1, T2 = "90000001816", "90000003893", "90000001296"
SIDE = {"long": "多", "short": "空"}


class FakeBroker(object):
    """假柜台：报单立即按报单价全部成交"""

    def __init__(self) -> None:
        self.positions: dict[tuple[str, str, str], dict] = {}
        self.orders: list[dict] = []
        self.strategy = None
        self.reject = False
        self.hold = False
        """挂着不成交, 等撤单"""

    def rows(self, investor: str, simple: bool = False) -> list[dict]:
        return [
            {"Exchange": "CFFEX", "InstrumentID": instrument, "Direction": SIDE[side], "HedgeFlag": "1",
             "Position": p["position"], "PositionClose": p["position"], "OpenVolume": p["opened"],
             "CloseVolume": p["closed"], "FrozenClosing": 0, "YdFrozenClosing": 0, "YdPositionClose": 0}
            for (who, instrument, side), p in self.positions.items() if who == investor and p["position"]
        ]

    def trade(self, investor: str, instrument: str, side: str, opened: int = 0, closed: int = 0) -> None:
        p = self.positions.setdefault((investor, instrument, side), {"position": 0, "opened": 0, "closed": 0})
        p["position"] += opened - closed
        p["opened"] += opened
        p["closed"] += closed
        assert p["position"] >= 0

    def cancel_order(self, order_id: int) -> int:
        order = self.orders[order_id - 1]
        self.strategy.on_order(OrderData({
            "Exchange": order["exchange"], "InstrumentID": order["instrument_id"], "OrderID": order_id,
            "Memo": order["memo"], "TotalVolume": order["volume"], "Status": "已撤销",
            "CancelVolume": order["volume"],
        }))
        return 0

    def send_order(self, **order) -> int:
        order_id = len(self.orders) + 1
        self.orders.append({**order, "order_id": order_id})
        if self.reject:
            return -1
        if self.hold:
            self.strategy.on_order(OrderData({
                "Exchange": order["exchange"], "InstrumentID": order["instrument_id"], "OrderID": order_id,
                "Memo": order["memo"], "TotalVolume": order["volume"], "Status": "未成交",
            }))
            return order_id
        buys, opens = order["direction"] == "0", order["offset"] == "0"
        side = "long" if buys == opens else "short"
        self.trade(order["investor"], order["instrument_id"], side,
                   opened=order["volume"] if opens else 0, closed=0 if opens else order["volume"])
        self.strategy.on_trade(TradeData({
            "Exchange": order["exchange"], "InstrumentID": order["instrument_id"], "TradeID": f"t{order_id}",
            "OrderID": order_id, "Direction": order["direction"], "Offset": order["offset"],
            "Price": order["price"], "Volume": order["volume"], "Memo": order["memo"],
        }))
        return order_id


broker = FakeBroker()
outputs: list[str] = []

infini.get_investor_list = lambda: [{"BrokerID": "0001", "InvestorID": i, "UserID": i} for i in (MASTER, T1, T2)]
infini.get_investor_position = broker.rows
infini.get_instrument = lambda exchange, instrument_id: {
    "Exchange": exchange, "InstrumentID": instrument_id, "UpperLimitPrice": 4400.0, "LowerLimitPrice": 3600.0,
    "PriceTick": 0.2,
} if exchange == "CFFEX" else {}
subscribed: list[str] = []


def sub_market_data(strategy_obj, exchange: str, instrument_id: str) -> None:
    """假行情：一订阅就推一笔, 买一 3999.8 / 卖一 4000.0"""
    subscribed.append(instrument_id)
    strategy_obj.on_tick(TickData({"Exchange": exchange, "InstrumentID": instrument_id,
                                   "BidPrice1": 3999.8, "AskPrice1": 4000.0}))


infini.sub_market_data = sub_market_data
infini.unsub_market_data = lambda strategy_obj, exchange, instrument_id: subscribed.remove(instrument_id)
infini.send_order = broker.send_order
infini.cancel_order = broker.cancel_order
infini.write_log = lambda msg: outputs.append(str(msg))
infini.update_state = lambda strategy_id, data: None
infini.update_param = lambda strategy_id, data: None

from FmMirror import FmMirror  # noqa: E402


def wait() -> None:
    time.sleep(0.08)


def last_orders(count: int) -> list[tuple]:
    return [(o["investor"], o["direction"], o["offset"], o["volume"], o["price"], o["memo"])
            for o in broker.orders[-count:]]


def test_mirror() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        strategy = FmMirror()
        strategy.strategy_name = "mirror_test"
        strategy.save_instance_file = lambda: None
        strategy.params_map.data_dir = tmp
        settings = os.path.join(tmp, "设置.json")
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"倍数": 2}, f, ensure_ascii=False)
        broker.strategy = strategy

        #: 启动前目标账号已有 5 手多单, 主账号已有 1 手无关持仓：都不跟、不算对账差异
        broker.trade(T1, "IF2612", "long", opened=5)
        broker.trade(MASTER, "IC2612", "long", opened=1)
        strategy.on_start()
        assert strategy.master == MASTER and strategy.targets == [T1, T2] and strategy.trading
        wait()
        assert broker.orders == []

        #: 目标 1 买开 1 手 -> 主账号卖开 2 手（排队价：卖一价）, 备注带锚定号
        broker.trade(T1, "IF2612", "long", opened=1)
        wait()
        assert last_orders(1) == [(MASTER, "1", "0", 2, 4000.0, "3893-001/O")]

        #: 目标 2 卖开 2 手 -> 主账号买开 4 手（排队价：买一价）
        broker.trade(T2, "IF2612", "short", opened=2)
        wait()
        assert last_orders(1) == [(MASTER, "0", "0", 4, 3999.8, "1296-001/O")]

        #: 运行中把倍数改成 3：新开仓按 3 倍, 旧锚定平仓仍按原来的手数
        with open(settings, "w", encoding="utf-8") as f:
            json.dump({"倍数": 2, "各目标账号单独倍数": {T1: 3}, "超价跳数": 5}, f, ensure_ascii=False)
        time.sleep(0.5)
        assert strategy._multiple_by_target == {T1: 3.0}
        assert sorted(subscribed) == ["IC2612", "IF2612"]
        #: 设置写错了：保留原来的倍数
        with open(settings, "w", encoding="utf-8") as f:
            f.write("{坏的")
        time.sleep(0.5)
        assert strategy._multiple == 2 and any("设置有误" in line for line in outputs)
        broker.trade(T1, "IF2612", "long", opened=1)
        wait()
        assert last_orders(1) == [(MASTER, "1", "0", 3, 4000.0, "3893-002/O")]

        #: 目标 1 卖平 2 手：先开先平, 001 平 2 手、002 平 3 手；主账号买平（平空）
        broker.trade(T1, "IF2612", "long", closed=2)
        wait()
        assert last_orders(2) == [(MASTER, "0", "1", 2, 3999.8, "3893-001/C1"),
                                  (MASTER, "0", "1", 3, 3999.8, "3893-002/C1")]

        #: 目标 2 买平 1 手 -> 主账号卖平 2 手（平多）
        broker.trade(T2, "IF2612", "short", closed=1)
        wait()
        assert last_orders(1) == [(MASTER, "1", "1", 2, 4000.0, "1296-001/C1")]

        #: 目标 1 平掉启动前就有的仓 -> 不下单
        count = len(broker.orders)
        broker.trade(T1, "IF2612", "long", closed=4)
        wait()
        assert len(broker.orders) == count

        #: 报单被拒 -> 标欠跟
        broker.reject = True
        broker.trade(T2, "IF2612", "long", opened=1)
        wait()
        broker.reject = False
        assert strategy.ledger.short_count == 1

        time.sleep(1.2)
        strategy.on_stop()

        ledger = strategy.ledger
        assert [(a.id, a.status, a.master_left) for a in ledger.anchors] == [
            ("3893-001", "已平", 0), ("1296-001", "持仓中", 2), ("3893-002", "已平", 0), ("1296-002", "持仓中", 0)]
        assert ledger.master_position() == {("IF2612", "long"): 2}
        assert strategy._mismatch == [] and strategy.state_map.mismatch == "一致"
        assert strategy.state_map.events == 7 and strategy.state_map.holding == 2
        assert strategy.state_map.multiple == 2

        with open(os.path.join(tmp, "ledger.json"), encoding="utf-8") as f:
            assert len(json.load(f)["anchors"]) == 4
        with open(os.path.join(tmp, "台账.html"), encoding="utf-8") as f:
            page = f.read()
        assert "1296-001/C1" in page and "欠跟" in page
        assert any("[目标成交]" in line for line in outputs)
        assert not any("Traceback" in line for line in outputs), [o for o in outputs if "Traceback" in o]

        #: 停机期间：目标 2 把跟着的空单平掉 1 手（主账号还剩 2 手多单）, 目标 1 又新开 1 手
        broker.trade(T2, "IF2612", "short", closed=1)
        broker.trade(T1, "IF2612", "long", opened=1)

        #: 重启：台账读回来, 停机期间的平仓补平, 停机期间的新开仓不跟, 序号接着排
        again = FmMirror()
        again.strategy_name = "mirror_test"
        again.save_instance_file = lambda: None
        again.params_map.data_dir = tmp
        broker.strategy = again
        count = len(broker.orders)
        again.on_start()
        wait()
        assert len(again.ledger.anchors) == 4 and len(broker.orders) == count + 1
        assert last_orders(1) == [(MASTER, "1", "1", 2, 4000.0, "1296-001/C2")]
        assert again.ledger.master_position() == {}
        broker.trade(T1, "IF2612", "long", opened=1)
        wait()
        assert last_orders(1)[0][5] == "3893-003/O"

        #: 平仓单没发出去（比如当时没行情）-> 每秒重发一次, 发出去为止
        broker.reject = True
        broker.trade(T1, "IF2612", "long", closed=1)
        wait()
        assert again.ledger.anchors[-1].close_legs[0].status == "欠跟"
        broker.reject = False
        time.sleep(1.3)
        leg = again.ledger.anchors[-1].close_legs[0]
        assert (leg.status, leg.retries >= 1, again.ledger.anchors[-1].status) == ("全部成交", True, "已平")

        #: 排队价挂 1 秒没成交 -> 撤单, 剩下的按对手价（卖 = 买一价 - 超价 1 跳）重下, 不算欠跟
        with open(os.path.join(tmp, "设置.json"), "w", encoding="utf-8") as f:
            json.dump({"倍数": 2, "追价等待秒数": 1, "最多追价次数": 2, "超价跳数": 1}, f, ensure_ascii=False)
        time.sleep(0.5)
        broker.hold = True
        count = len(broker.orders)
        broker.trade(T1, "IF2612", "long", opened=1)
        wait()
        assert last_orders(1) == [(MASTER, "1", "0", 2, 4000.0, "3893-004/O")]
        time.sleep(1.3)
        assert last_orders(1) == [(MASTER, "1", "0", 2, 3999.6, "3893-004/O")]
        broker.hold = False
        time.sleep(1.3)
        assert last_orders(1) == [(MASTER, "1", "0", 2, 3999.6, "3893-004/O")] and len(broker.orders) == count + 3
        leg = again.ledger.anchors[-1].open_leg
        assert (leg.status, leg.chases, leg.avg_price, again.ledger.short_count) == ("全部成交", 2, 3999.6, 1), leg
        assert any("[追价]" in line for line in outputs)
        broker.trade(T1, "IF2612", "long", closed=1)
        time.sleep(1.2)
        again.on_stop()
        assert again._mismatch == [] and subscribed == []

    print("OK", len(broker.orders), "orders")


if __name__ == "__main__":
    test_mirror()
