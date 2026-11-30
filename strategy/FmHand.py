"""
FmHand —— 测试用的「代下单手」, 只在模拟盘用

用途：联调时代替人在目标账号上手动开仓、平仓。往 data\\hand_cmd.txt 里写一行命令,
它就替指定账号下一张单（买用涨停价、卖用跌停价, 立即成交）：

    账号 交易所 合约 动作 手数
    90000003893 CFFEX IF2612 buy_open 1

动作: buy_open 买开, sell_open 卖开, sell_close 卖平(平多), buy_close 买平(平空)
"""

import json
import os
import threading
import traceback
from datetime import datetime

from pythongo.base import BaseParams, BaseState, BaseStrategy, Field
from pythongo.classdef import OrderData, TradeData

FM_HOME = os.environ.get("FM_HOME", r"C:\Users\16564\dsh-workspace\futures-mirror")


class Params(BaseParams):
    """参数映射模型"""
    exchange: str = Field(default="", title="交易所代码(不用填)")
    instrument_id: str = Field(default="", title="合约代码(不用填)")
    data_dir: str = Field(default=os.path.join(FM_HOME, "data"), title="命令文件目录")


class State(BaseState):
    """状态映射模型"""
    done: int = Field(default=0, title="已执行命令数")


class FmHand(BaseStrategy):
    """测试用代下单手 - 仅模拟盘"""

    def __init__(self) -> None:
        super().__init__()
        self.params_map = Params()
        self.state_map = State()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def _log(self, tag: str, data) -> None:
        path = os.path.join(self.params_map.data_dir, "hand_out.jsonl")
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": datetime.now().isoformat(timespec="microseconds"), "tag": tag, "data": data},
                               ensure_ascii=False, default=str) + "\n")

    def on_start(self) -> None:
        os.makedirs(self.params_map.data_dir, exist_ok=True)
        self.trading = True
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name="FmHand", daemon=True)
        self._thread.start()
        self.update_status_bar()
        self.output("代下单手启动, 等待 hand_cmd.txt 里的命令")

    def on_stop(self) -> None:
        self.trading = False
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=2)
        self.save_instance_file()
        self.update_status_bar()
        self.output("代下单手停止")

    def _run(self, line: str) -> None:
        investor, exchange, instrument, action, volume = line.split()
        direction, offset = action.split("_")
        data = self.get_instrument_data(exchange, instrument)
        price = data.upper_limit_price if direction == "buy" else data.lower_limit_price

        send = self.send_order if offset == "open" else self.auto_close_position
        order_id = send(
            exchange=exchange, instrument_id=instrument, volume=int(volume), price=price,
            order_direction=direction, investor=investor, memo=f"HAND/{action}"
        )
        self.state_map.done += 1
        self._log("sent", {"line": line, "price": price, "order_id": order_id})
        self.output(f"[代下单] {line} @ {price} -> 报单编号 {order_id}")
        self.update_status_bar()

    def _loop(self) -> None:
        path = os.path.join(self.params_map.data_dir, "hand_cmd.txt")
        while not self._stop_event.wait(0.1):
            try:
                if not os.path.exists(path) or os.path.getsize(path) == 0:
                    continue
                with open(path, "r+", encoding="utf-8") as f:
                    lines = [line.strip() for line in f if line.strip() and not line.startswith("#")]
                    f.seek(0)
                    f.truncate()
                for line in lines:
                    self._run(line)
            except Exception:
                self._log("error", traceback.format_exc())
                self.output(traceback.format_exc())

    def on_order(self, order: OrderData) -> None:
        self._log("on_order", repr(order))

    def on_trade(self, trade: TradeData, log: bool = False) -> None:
        self._log("on_trade", repr(trade))
        self.output(f"[代下单成交] {trade.memo} {trade.instrument_id} {trade.volume} 手 @ {trade.price}")

    def on_error(self, error: dict[str, str]) -> None:
        self._log("on_error", error)
        self.output(f"[代下单错误] {error}")
