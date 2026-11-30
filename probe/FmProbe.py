"""
FmProbe —— 只读探针（不下任何单）

要回答的三个问题：
1. 别的账号 / 手动下的单成交时, PythonGO 的 on_order / on_trade 会不会被调用?
2. 无限易传给 Python 的原始成交数据里, 有没有「哪个账号」这一项?
3. 轮询 get_investor_position(Simple=True) 能不能发现目标账号的开平仓, 一轮要多久?

用法：放进 pyStrategy/self_strategy, 在无限易「量化 - PythonGO」里加载并运行,
然后用另一个账号手动开仓、平仓各一次, 把 log_dir 下的 probe_*.jsonl 交回来分析。
"""

import json
import os
import threading
import time
import traceback
from datetime import datetime
from typing import Any

from pythongo import infini
from pythongo.base import BaseParams, BaseState, BaseStrategy, Field
from pythongo.classdef import CancelOrderData, OrderData, TradeData
from pythongo.classdef.order import BaseOrderData

DEFAULT_LOG_DIR = r"C:\Users\16564\dsh-workspace\futures-mirror\logs"

_raw_hooks: dict[type, Any] = {}


def _hook_raw(cls: type, tag: str, sink) -> None:
    """记录无限易构造回报对象时传入的原始字典"""
    if cls in _raw_hooks:
        return

    origin = cls.__init__

    def wrapped(self, data={}, *args, **kwargs):
        try:
            sink(tag, {"class": type(self).__name__, "raw": dict(data)})
        except Exception:
            pass
        origin(self, data, *args, **kwargs)

    cls.__init__ = wrapped
    _raw_hooks[cls] = origin


def _unhook_raw() -> None:
    for cls, origin in _raw_hooks.items():
        cls.__init__ = origin
    _raw_hooks.clear()


class Params(BaseParams):
    """参数映射模型"""
    exchange: str = Field(default="", title="交易所代码(可空)")
    instrument_id: str = Field(default="", title="合约代码(可空)")
    poll_ms: int = Field(default=50, title="持仓轮询间隔(毫秒)", ge=5)
    simple: bool = Field(default=True, title="简化持仓(实时)")
    log_dir: str = Field(default=DEFAULT_LOG_DIR, title="日志目录")


class State(BaseState):
    """状态映射模型"""
    investors: str = Field(default="", title="已登录账号")
    callbacks: int = Field(default=0, title="收到回报次数")
    pos_changes: int = Field(default=0, title="持仓变化次数")
    poll_cost_ms: float = Field(default=0.0, title="单轮轮询耗时(毫秒)")


class FmProbe(BaseStrategy):
    """只读探针 - 不报单"""

    def __init__(self) -> None:
        super().__init__()
        self.params_map = Params()
        self.state_map = State()

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._log_file = None

    # ---------- 日志 ----------

    def _open_log(self) -> None:
        log_dir = self.params_map.log_dir or os.path.dirname(os.path.abspath(__file__))
        os.makedirs(log_dir, exist_ok=True)
        name = f"probe_{datetime.now():%Y%m%d_%H%M%S}.jsonl"
        self._log_file = open(os.path.join(log_dir, name), "a", encoding="utf-8")
        self.output(f"探针日志: {self._log_file.name}")

    def _log(self, tag: str, payload: Any) -> None:
        line = json.dumps(
            {
                "ts": datetime.now().isoformat(timespec="microseconds"),
                "mono_ns": time.perf_counter_ns(),
                "thread": threading.current_thread().name,
                "tag": tag,
                "data": payload,
            },
            ensure_ascii=False,
            default=str,
        )
        with self._lock:
            if self._log_file:
                self._log_file.write(line + "\n")
                self._log_file.flush()

    # ---------- 生命周期 ----------

    def on_start(self) -> None:
        self.trading = False  # 探针永不报单

        self._open_log()

        investors = [dict(i) for i in infini.get_investor_list() or []]
        self._investors = [i.get("InvestorID", "") for i in investors]
        self._log("investors", investors)
        self.state_map.investors = ",".join(self._investors)

        for cls, tag in ((TradeData, "raw_trade"), (BaseOrderData, "raw_order")):
            _hook_raw(cls, tag, self._log)

        if self.params_map.exchange and self.params_map.instrument_id:
            self.sub_market_data()

        self._stop_event.clear()
        self._thread = threading.Thread(target=self._poll_loop, name="FmProbePoll", daemon=True)
        self._thread.start()

        self.update_status_bar()
        self.output(f"探针启动, 账号: {self._investors}")

    def on_stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=2)
        _unhook_raw()

        if self.params_map.exchange and self.params_map.instrument_id:
            self.unsub_market_data()

        self.save_instance_file()
        self.update_status_bar()
        self._log("stop", self.state_map.model_dump())

        with self._lock:
            if self._log_file:
                self._log_file.close()
                self._log_file = None

        self.output("探针停止")

    # ---------- 回报 ----------

    def _on_callback(self, tag: str, obj: Any) -> None:
        self.state_map.callbacks += 1
        self._log(tag, repr(obj))
        self.output(f"[{tag}] {obj}")
        self.update_status_bar()

    def on_order(self, order: OrderData) -> None:
        self._on_callback("on_order", order)

    def on_trade(self, trade: TradeData, log: bool = False) -> None:
        self._on_callback("on_trade", trade)

    def on_cancel(self, order: CancelOrderData) -> None:
        self._on_callback("on_cancel", order)

    def on_error(self, error: dict[str, str]) -> None:
        self._on_callback("on_error", error)

    # ---------- 持仓轮询 ----------

    @staticmethod
    def _snapshot(rows: list[dict]) -> dict[str, dict[str, int]]:
        snap: dict[str, dict[str, int]] = {}
        for row in rows or []:
            key = "|".join(str(row.get(k, "")) for k in ("InstrumentID", "Direction", "HedgeFlag"))
            snap[key] = {
                k: v for k, v in dict(row).items()
                if isinstance(v, int) and not isinstance(v, bool)
            }
        return snap

    def _poll_loop(self) -> None:
        last: dict[str, dict[str, dict[str, int]]] = {}
        rounds = 0

        while not self._stop_event.is_set():
            begin = time.perf_counter()
            try:
                for investor in self._investors:
                    rows = infini.get_investor_position(investor, simple=self.params_map.simple)
                    snap = self._snapshot(rows)
                    prev = last.get(investor)

                    if prev is None:
                        self._log("pos_first", {"investor": investor, "rows": [dict(r) for r in rows or []]})
                    elif snap != prev:
                        changes = {
                            key: {"before": prev.get(key), "after": snap.get(key)}
                            for key in sorted(set(prev) | set(snap))
                            if prev.get(key) != snap.get(key)
                        }
                        self.state_map.pos_changes += 1
                        self._log("pos_change", {"investor": investor, "changes": changes})
                        self.output(f"[持仓变化] {investor} {changes}")

                    last[investor] = snap
            except Exception:
                self._log("poll_error", traceback.format_exc())

            cost = time.perf_counter() - begin
            rounds += 1
            if rounds % 200 == 0:
                self.state_map.poll_cost_ms = round(cost * 1000, 3)
                self._log("poll_cost", {"rounds": rounds, "cost_ms": self.state_map.poll_cost_ms})
                self.update_status_bar()

            self._stop_event.wait(max(0.0, self.params_map.poll_ms / 1000 - cost))
