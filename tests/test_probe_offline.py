"""离线自测：用假的无限易接口跑一遍探针, 只验证探针自身逻辑（不代表无限易的真实行为）"""

import glob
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
sys.path[:0] = [PYSTRATEGY, os.path.join(ROOT, "probe")]

from pythongo import infini  # noqa: E402
from pythongo.classdef import OrderData, TradeData  # noqa: E402

positions = {"T01": [], "M01": []}
outputs = []

infini.get_investor_list = lambda: [
    {"BrokerID": "0001", "InvestorID": "T01", "UserID": "T01"},
    {"BrokerID": "0002", "InvestorID": "M01", "UserID": "M01"},
]
infini.get_investor_position = lambda investor, simple=False: [dict(r) for r in positions[investor]]
infini.write_log = lambda msg: outputs.append(str(msg))
infini.update_state = lambda strategy_id, data: None
infini.update_param = lambda strategy_id, data: None

from FmProbe import FmProbe  # noqa: E402


def row(direction: str, position: int, opened: int, closed: int) -> dict:
    return {
        "Exchange": "SHFE", "InstrumentID": "rb2605", "Direction": direction, "HedgeFlag": "1",
        "Position": position, "OpenVolume": opened, "CloseVolume": closed, "PositionCost": 1.5,
    }


def test_probe() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        probe = FmProbe()
        probe.strategy_name = "probe_test"
        probe.params_map.log_dir = tmp
        probe.params_map.poll_ms = 5
        probe.save_instance_file = lambda: None

        probe.on_start()
        assert probe.trading is False
        time.sleep(0.05)

        positions["T01"] = [row("0", 2, 2, 0)]
        time.sleep(0.05)
        positions["T01"] = [row("0", 1, 2, 1)]
        time.sleep(0.05)

        raw = {"Exchange": "SHFE", "InstrumentID": "rb2605", "TradeID": " 123", "Volume": 2, "Extra": "x"}
        probe.on_trade(TradeData(raw))
        probe.on_order(OrderData({"OrderID": 7, "Status": "全部成交"}))

        probe.on_stop()
        TradeData({"TradeID": "after-stop"})

        files = glob.glob(os.path.join(tmp, "probe_*.jsonl"))
        assert len(files) == 1
        with open(files[0], encoding="utf-8") as f:
            events = [json.loads(line) for line in f]

    tags = [e["tag"] for e in events]
    assert tags[0] == "investors"
    assert tags.count("pos_first") == 2
    assert tags.count("pos_change") == 2, tags
    assert tags.count("raw_trade") == 1 and tags.count("raw_order") == 1, tags
    assert tags.count("on_trade") == 1 and tags.count("on_order") == 1
    assert tags[-1] == "stop"

    changes = [e["data"] for e in events if e["tag"] == "pos_change"]
    assert changes[0]["investor"] == "T01"
    assert changes[0]["changes"]["rb2605|0|1"]["before"] is None
    assert changes[0]["changes"]["rb2605|0|1"]["after"] == {"Position": 2, "OpenVolume": 2, "CloseVolume": 0}
    assert changes[1]["changes"]["rb2605|0|1"]["after"]["CloseVolume"] == 1

    raw_trade = next(e["data"] for e in events if e["tag"] == "raw_trade")
    assert raw_trade["raw"]["Extra"] == "x"
    assert probe.state_map.callbacks == 2 and probe.state_map.pos_changes == 2
    assert any("持仓变化" in line for line in outputs)
    print("OK", len(events), "events")


if __name__ == "__main__":
    test_probe()
