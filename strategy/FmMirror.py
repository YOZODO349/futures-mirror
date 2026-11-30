"""
FmMirror —— 期货反向跟单（MVP）

做什么：盯着目标账号的持仓, 一发现开仓或平仓, 立刻用主账号按 N 倍手数反方向下单,
并把「主账号这笔单跟的是哪个目标账号的哪一笔」记进锚定台账。

怎么知道目标账号成交了：无限易不会把别的账号的成交通知给策略（探针实测）,
所以每隔 poll_ms 毫秒读一次目标账号的持仓, 比较持仓量和今开仓量的变化。

下单价（用户 11-30 定）：先挂排队价（卖 = 卖一价, 买 = 买一价）；挂「追价等待秒数」还没成交完,
撤掉剩下的, 按对手价（买 = 卖一价 + 超价跳数, 卖 = 买一价 - 超价跳数）重下, 最多追「最多追价次数」次。
不超过涨跌停价。不直接用涨跌停价, 因为模拟盘实测：手数超过盘口挂单量时, 多出来的部分会按涨跌停价成交。

倍数 N、下单价、追价：写在台账目录的「设置.json」里, 运行中随时改, 存盘后 1 秒内生效
（无限易不允许运行中改界面参数）。
"""

import importlib
import json
import os
import queue
import sys
import threading
import time
import traceback
from datetime import datetime
from typing import Any

FM_HOME = os.environ.get("FM_HOME", r"C:\Users\16564\dsh-workspace\futures-mirror")
if FM_HOME not in sys.path:
    sys.path.insert(0, FM_HOME)

import mirror.ledger  # noqa: E402
import mirror.view  # noqa: E402
import mirror.watcher  # noqa: E402

#: 无限易「重载」只重新加载策略文件本身, 这里把台账模块也一起重新加载
for _module in (mirror.watcher, mirror.ledger, mirror.view):
    importlib.reload(_module)

from mirror.ledger import CancelAction, Ledger, OrderAction  # noqa: E402
from mirror.view import render  # noqa: E402
from mirror.watcher import PositionWatcher, TargetEvent  # noqa: E402
from pythongo import infini  # noqa: E402
from pythongo.base import BaseParams, BaseState, BaseStrategy, Field  # noqa: E402
from pythongo.classdef import CancelOrderData, OrderData, TickData, TradeData  # noqa: E402

EXCHANGES = ("CFFEX", "SHFE", "DCE", "CZCE", "INE", "GFEX")
SIDE_TEXT = {"long": "多", "short": "空"}
KIND_TEXT = {"open": "开仓", "close": "平仓"}
DIRECTION_TEXT = {"buy": "买", "sell": "卖"}


class Params(BaseParams):
    """参数映射模型"""
    exchange: str = Field(default="", title="交易所代码(不用填)")
    instrument_id: str = Field(default="", title="合约代码(不用填)")
    master: str = Field(default="", title="主账号(空=第一个登录的账号)")
    targets: str = Field(default="", title="目标账号(逗号分隔, 空=其余全部)")
    poll_ms: float = Field(default=2.0, title="读持仓间隔(毫秒)", ge=1)
    data_dir: str = Field(default=os.path.join(FM_HOME, "data"), title="台账目录")


class State(BaseState):
    """状态映射模型"""
    master: str = Field(default="", title="主账号")
    targets: str = Field(default="", title="目标账号")
    multiple: float = Field(default=1.0, title="倍数 N")
    holding: int = Field(default=0, title="持仓中的锚定")
    short: int = Field(default=0, title="欠跟")
    events: int = Field(default=0, title="目标成交次数")
    latency_ms: float = Field(default=0.0, title="发现到报单(毫秒)")
    mismatch: str = Field(default="", title="对账")


class FmMirror(BaseStrategy):
    """期货反向跟单"""

    def __init__(self) -> None:
        super().__init__()
        self.params_map = Params()
        self.state_map = State()

        self.master = ""
        self.targets: list[str] = []
        self.ledger = Ledger()
        self.watcher = PositionWatcher()

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._threads: list[threading.Thread] = []
        self._journal: queue.SimpleQueue = queue.SimpleQueue()
        self._dirty = False
        self._exchange_cache: dict[str, str] = {}
        self._offset: dict[tuple[str, str], int] = {}
        self._mismatch: list[str] = []
        self._mismatch_rounds = 0
        self._multiple = 1.0
        self._multiple_by_target: dict[str, float] = {}
        self._settings_stamp = 0.0
        self._watch_saved = ""
        self._slip_ticks = 0
        self._first_price = "排队价"
        self._chase_wait = 3.0
        self._chase_limit = 5
        self._presubscribe: list[str] = []
        self._quotes: dict[str, tuple[float, float]] = {}
        self._restored: set[str] = set()
        self._subscribed: dict[str, str] = {}

    # ---------- 生命周期 ----------

    def on_start(self) -> None:
        investors = [i["InvestorID"] for i in infini.get_investor_list() or []]
        self.master = self.params_map.master.strip() or (investors[0] if investors else "")
        wanted = [t.strip() for t in self.params_map.targets.replace("，", ",").split(",") if t.strip()]
        self.targets = wanted or [i for i in investors if i != self.master]

        problem = ""
        if self.master not in investors:
            problem = f"主账号 {self.master!r} 没有登录"
        elif not self.targets:
            problem = "没有目标账号"
        elif self.master in self.targets:
            problem = "主账号不能同时是目标账号"
        elif missing := [t for t in self.targets if t not in investors]:
            problem = f"目标账号没有登录: {missing}"
        if problem:
            self.output(f"无法启动: {problem}。已登录账号: {investors}")
            return

        os.makedirs(self.params_map.data_dir, exist_ok=True)
        self._settings_stamp = 0.0
        self._load_settings()
        self.ledger = Ledger(os.path.join(self.params_map.data_dir, "ledger.json"))
        self.watcher = PositionWatcher()
        self.trading = True

        #: 记底数：目标账号此刻已有的持仓不跟；主账号此刻多出来的持仓不算对账差异
        booked = self.ledger.master_position()
        actual = self._master_actual()
        self._offset = {
            key: actual.get(key, 0) - booked.get(key, 0)
            for key in set(actual) | set(booked) if actual.get(key, 0) != booked.get(key, 0)
        }

        #: 先订阅用得上的合约行情, 下单时才有对手价可用
        for row in [r for i in [self.master, *self.targets] for r in self._positions(i)]:
            self._subscribe(row.get("Exchange", ""), row.get("InstrumentID", ""))
        for anchor in self.ledger.open_anchors:
            self._subscribe(anchor.exchange, anchor.instrument)
        for name in self._presubscribe:
            self._subscribe(*name.split(".", 1))

        #: 上次停机时记下的持仓当底数, 这样停机期间目标平掉的仓能在第一轮读持仓时补平。
        #: 补平放在读持仓的线程里做：本函数返回之前无限易不会推送行情, 在这里下单定不了价
        saved = self._load_watch()
        self._restored = set()
        for target in self.targets:
            if target in saved:
                self.watcher.restore(target, saved[target])
                self._restored.add(target)
            else:
                self.watcher.feed(target, self._positions(target))

        self._stop_event.clear()
        self._threads = [
            threading.Thread(target=self._poll_loop, name="FmMirrorPoll", daemon=True),
            threading.Thread(target=self._house_loop, name="FmMirrorHouse", daemon=True),
        ]
        for thread in self._threads:
            thread.start()

        self.state_map.master = self.master
        self.state_map.targets = ",".join(self.targets)
        self._dirty = True
        self._note("start", {"master": self.master, "targets": self.targets,
                             "multiple": self._multiple, "offset": str(self._offset)})
        self.output(f"反向跟单启动: 主账号 {self.master}, 目标账号 {self.targets}, 倍数 {self._multiple:g}")
        if self._offset:
            self.output(f"主账号有台账以外的持仓（不参与跟单）: {self._offset}")

    def on_stop(self) -> None:
        self.trading = False
        self._stop_event.set()
        for thread in self._threads:
            thread.join(timeout=2)
        self._threads = []
        for instrument, exchange in self._subscribed.items():
            infini.unsub_market_data(strategy_obj=self, exchange=exchange, instrument_id=instrument)
        self._subscribed = {}
        self._flush()
        if self.targets:
            self._save_watch()
        self.save_instance_file()
        self.update_status_bar()
        self.output("反向跟单停止（主账号已有的持仓不会自动平掉）")

    # ---------- 读持仓 ----------

    def _positions(self, investor: str) -> list[dict]:
        return infini.get_investor_position(investor, simple=True) or []

    def _master_actual(self) -> dict[tuple[str, str], int]:
        actual: dict[tuple[str, str], int] = {}
        for row in self._positions(self.master):
            side = mirror.watcher.SIDE.get(row.get("Direction"))
            if side and row.get("Position"):
                key = (row.get("InstrumentID", ""), side)
                actual[key] = actual.get(key, 0) + int(row["Position"])
        return actual

    def _poll_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                for target in self.targets:
                    events = self.watcher.feed(target, self._positions(target))
                    catching_up = target in self._restored
                    self._restored.discard(target)
                    found = time.perf_counter_ns()
                    for event in events:
                        if catching_up and event.kind == "open":
                            self._note("skipped_open", event.__dict__)
                            self.output(f"[未跟] 停机期间目标 {target} 新开 {event.instrument} {event.volume} 手, 不跟")
                            continue
                        if catching_up:
                            self.output(f"[补平] 停机期间目标 {target} 平了 {event.instrument} {event.volume} 手")
                        self._on_target_event(event, found)
            except Exception:
                self._note("poll_error", traceback.format_exc())
                self.output(traceback.format_exc())
                time.sleep(0.5)

            time.sleep(self.params_map.poll_ms / 1000)

    # ---------- 跟单 ----------

    def _on_target_event(self, event: TargetEvent, found: int) -> None:
        multiple = self._multiple_by_target.get(event.investor, self._multiple)
        with self._lock:
            actions = self.ledger.on_target_event(event, multiple)
        self._execute(actions)

        cost = (time.perf_counter_ns() - found) / 1e6
        self.state_map.events += 1
        self.state_map.latency_ms = round(cost, 3)
        self._dirty = True
        self._note("target", {"event": event.__dict__, "multiple": multiple,
                              "actions": [a.__dict__ for a in actions], "cost_ms": round(cost, 3)})
        self.output(
            f"[目标成交] {event.investor} {event.instrument} {SIDE_TEXT[event.side]}头"
            f"{KIND_TEXT[event.kind]} {event.volume} 手 -> 主账号 "
            + ("; ".join(
                f"{DIRECTION_TEXT[a.direction]}{KIND_TEXT[a.offset]} {a.volume} 手 [{a.memo}]"
                for a in actions if isinstance(a, OrderAction)
            ) or "不下单")
            + f"（{cost:.2f} 毫秒）"
        )

    def _exchange(self, action: OrderAction) -> str:
        if action.exchange:
            return action.exchange
        if action.instrument not in self._exchange_cache:
            for exchange in EXCHANGES:
                if self.get_instrument_data(exchange, action.instrument).instrument_id:
                    self._exchange_cache[action.instrument] = exchange
                    break
        return self._exchange_cache.get(action.instrument, "")

    def on_tick(self, tick: TickData) -> None:
        self._quotes[tick.instrument_id] = (tick.bid_price1, tick.ask_price1)

    def _subscribe(self, exchange: str, instrument: str) -> None:
        if exchange and instrument and instrument not in self._subscribed:
            self._subscribed[instrument] = exchange
            infini.sub_market_data(strategy_obj=self, exchange=exchange, instrument_id=instrument)

    def _price(self, exchange: str, instrument: str, direction: str, chase: bool = False) -> float:
        """排队价, 或对手价让几跳（追价时）, 不超过涨跌停价。没有行情时返回 0"""
        if instrument not in self._quotes:
            #: 第一次遇到的合约：现订阅, 最多等 1 秒行情
            self._subscribe(exchange, instrument)
            deadline = time.perf_counter() + 1.0
            while instrument not in self._quotes and time.perf_counter() < deadline:
                time.sleep(0.001)
        if instrument not in self._quotes:
            return 0.0

        bid, ask = self._quotes[instrument]
        data = self.get_instrument_data(exchange, instrument)
        step, upper, lower = data.price_tick, data.upper_limit_price, data.lower_limit_price
        if not step:
            return 0.0

        queue = bid if direction == "buy" else ask
        if not chase and self._first_price == "排队价" and 0 < queue < 1e12:
            return queue

        counter = ask if direction == "buy" else bid
        if not 0 < counter < 1e12:
            #: 对手盘是空的（涨跌停板）, 只能挂在涨跌停价上等
            return upper if direction == "buy" else lower

        price = counter + self._slip_ticks * step * (1 if direction == "buy" else -1)
        price = round(round(price / step) * step, 8)
        if upper and lower:
            price = min(max(price, lower), upper)
        return price

    def _execute(self, actions: list[OrderAction | CancelAction]) -> None:
        for action in actions:
            if isinstance(action, CancelAction):
                self.cancel_order(action.order_id)
                continue

            exchange = self._exchange(action)
            price = self._price(exchange, action.instrument, action.direction, action.chase) if exchange else 0.0

            order_id, note = None, ""
            if not price:
                note = "拿不到合约行情, 没法定价"
            else:
                send = self.send_order if action.offset == "open" else self.auto_close_position
                order_id = send(
                    exchange=exchange, instrument_id=action.instrument, volume=action.volume, price=price,
                    order_direction=action.direction, investor=self.master, hedgeflag=action.hedgeflag,
                    memo=action.memo
                )

            with self._lock:
                self.ledger.on_sent(action.memo, order_id, price or 0.0, note, time.time())
                self._dirty = True
            self._note("sent", {"memo": action.memo, "order_id": order_id, "price": price, "note": note,
                                "chase": action.chase})
            if action.chase:
                self.output(f"[追价] {action.memo} 剩 {action.volume} 手按对手价 {price} 重下")
            if order_id is None or order_id < 0:
                self.output(f"[欠跟] {action.memo} 报单没发出去 {note}")

    # ---------- 主账号回报 ----------

    def on_trade(self, trade: TradeData, log: bool = False) -> None:
        with self._lock:
            known = self.ledger.find(trade.memo, trade.order_id) is not None
            actions = self.ledger.on_fill(trade.memo, trade.volume, trade.price, trade.trade_id, trade.order_id)
        self._note("fill", repr(trade))
        if not known:
            return
        self._dirty = True
        self.output(f"[主账号成交] {trade.memo} {trade.instrument_id} {trade.volume} 手 @ {trade.price}")
        if actions:
            self._execute(actions)

    def _on_cancelled(self, order: OrderData | CancelOrderData, finished: bool) -> None:
        if order.cancel_volume <= 0:
            return
        with self._lock:
            short, actions = self.ledger.on_cancel(order.memo, order.order_id, order.cancel_volume, finished)
        if short or actions:
            self._dirty = True
            self._note("cancel", repr(order))
        if short:
            self.output(f"[欠跟] {order.memo} 被撤 {order.cancel_volume} 手")
        self._execute(actions)

    def on_order(self, order: OrderData) -> None:
        #: 只认「彻底结束」：状态是终态, 或撤掉的加成交的已经等于报单手数。
        #: 模拟盘实测撤单回报可能是「部分撤单还在队列中」, 这时原单还没结束, 不能急着重下
        finished = order.status in ("全部成交", "已撤销", "部成部撤") or (
            order.total_volume > 0 and order.cancel_volume + order.traded_volume >= order.total_volume)
        with self._lock:
            tracked = self.ledger.find(order.memo, order.order_id) is not None
            actions = self.ledger.on_order(order.memo, order.order_id, finished, time.time())
        if tracked:
            self._note("order", {"memo": order.memo, "order_id": order.order_id, "status": order.status,
                                 "total": order.total_volume, "traded": order.traded_volume,
                                 "cancel": order.cancel_volume})
        self._execute(actions)
        self._on_cancelled(order, finished)

    def on_cancel(self, order: CancelOrderData) -> None:
        #: 撤单推送里没有报单状态, 只记撤单手数；原单结束与否以 on_order 为准
        self._on_cancelled(order, finished=False)

    def on_error(self, error: dict[str, str]) -> None:
        #: 不调用父类：父类一出错就停止报单, 跟单会因此漏掉后面的平仓。这里只记欠跟, 不自动重发
        self._note("error", error)
        self.output(f"[报单错误] {error}")
        order_id = error.get("orderID")
        if order_id not in (None, ""):
            with self._lock:
                actions = self.ledger.on_fail(order_id=int(order_id),
                                              note=f"{error.get('errCode')} {error.get('errMsg')}")
            self._dirty = True
            self._execute(actions)

    # ---------- 设置、存盘、台账网页、对账 ----------

    def _load_settings(self) -> None:
        """读「设置.json」。文件不存在就按 1 倍新建; 写错了就保留原值并提示"""
        path = os.path.join(self.params_map.data_dir, "设置.json")
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"倍数": 1, "各目标账号单独倍数": {}, "首次下单价": "排队价", "追价等待秒数": 3,
                           "最多追价次数": 5, "超价跳数": 0, "预先订阅合约": []},
                          f, ensure_ascii=False, indent=1)
        stamp = os.path.getmtime(path)
        if stamp == self._settings_stamp:
            return
        self._settings_stamp = stamp
        try:
            with open(path, encoding="utf-8-sig") as f:
                data = json.load(f)
            multiple = float(data["倍数"])
            by_target = {str(k): float(v) for k, v in (data.get("各目标账号单独倍数") or {}).items()}
            slip = int(data.get("超价跳数", 0))
            first = str(data.get("首次下单价", "排队价"))
            wait = float(data.get("追价等待秒数", 3))
            limit = int(data.get("最多追价次数", 5))
            presubscribe = [str(name) for name in data.get("预先订阅合约") or []]
            if multiple <= 0 or any(v <= 0 for v in by_target.values()):
                raise ValueError("倍数必须大于 0")
            if first not in ("排队价", "对手价"):
                raise ValueError("首次下单价只能写 排队价 或 对手价")
            if slip < 0 or wait < 0 or limit < 0:
                raise ValueError("超价跳数、追价等待秒数、最多追价次数不能为负")
            if any("." not in name for name in presubscribe):
                raise ValueError("预先订阅合约要写成 交易所.合约, 如 CFFEX.IF2612")
        except Exception as e:
            self.output(f"[设置有误, 仍用原来的设置] {e}")
            return
        values = (multiple, by_target, slip, first, wait, limit)
        if values != (self._multiple, self._multiple_by_target, self._slip_ticks, self._first_price,
                      self._chase_wait, self._chase_limit):
            (self._multiple, self._multiple_by_target, self._slip_ticks, self._first_price,
             self._chase_wait, self._chase_limit) = values
            self._dirty = True
            self._note("settings", data)
            chase = f"挂 {wait:g} 秒没成交按对手价追, 最多 {limit} 次" if wait and limit else "不追价"
            self.output(f"[设置] 倍数 {multiple:g}, 先挂{first}, {chase}, 对手价超 {slip} 跳"
                        + (f", 单独倍数: {by_target}" if by_target else ""))
        self._presubscribe = presubscribe
        if self.trading:
            for name in presubscribe:
                self._subscribe(*name.split(".", 1))

    def _load_watch(self) -> dict[str, dict]:
        path = os.path.join(self.params_map.data_dir, "watch.json")
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _save_watch(self) -> None:
        text = json.dumps({target: self.watcher.dump(target) for target in self.targets}, ensure_ascii=False)
        if text == self._watch_saved:
            return
        path = os.path.join(self.params_map.data_dir, "watch.json")
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(path + ".tmp", path)
        self._watch_saved = text

    def _note(self, tag: str, data: Any) -> None:
        self._journal.put({"ts": datetime.now().isoformat(timespec="microseconds"), "tag": tag, "data": data})

    def _reconcile(self) -> None:
        with self._lock:
            booked = self.ledger.master_position()
        actual = self._master_actual()
        diff = [
            f"{instrument} {SIDE_TEXT[side]}头 台账 {booked.get((instrument, side), 0)} 手, "
            f"柜台 {actual.get((instrument, side), 0) - self._offset.get((instrument, side), 0)} 手"
            for instrument, side in sorted(set(booked) | set(actual))
            if booked.get((instrument, side), 0) != actual.get((instrument, side), 0) - self._offset.get((instrument, side), 0)
        ]
        #: 报单在途时会短暂不一致, 连续 3 秒不一致才报
        self._mismatch_rounds = self._mismatch_rounds + 1 if diff else 0
        mismatch = diff if self._mismatch_rounds >= 3 else []
        if mismatch != self._mismatch:
            self._mismatch = mismatch
            self._dirty = True
            if mismatch:
                self._note("mismatch", mismatch)
                self.output(f"[对账不一致] {mismatch}")

    def _flush(self) -> None:
        lines = []
        while not self._journal.empty():
            lines.append(json.dumps(self._journal.get(), ensure_ascii=False, default=str))
        if lines:
            path = os.path.join(self.params_map.data_dir, f"mirror_{datetime.now():%Y%m%d}.jsonl")
            with open(path, "a", encoding="utf-8") as f:
                f.write("\n".join(lines) + "\n")

        if not self._dirty:
            return
        self._dirty = False
        with self._lock:
            self.ledger.save()
            page = render(self.ledger, self.master, self._multiple, self._mismatch)
            self.state_map.holding = len(self.ledger.open_anchors)
            self.state_map.short = self.ledger.short_count
        self.state_map.mismatch = "不一致" if self._mismatch else "一致"
        self.state_map.multiple = self._multiple

        path = os.path.join(self.params_map.data_dir, "台账.html")
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            f.write(page)
        os.replace(path + ".tmp", path)
        self.update_status_bar()

    def _house_loop(self) -> None:
        rounds = 0
        while not self._stop_event.wait(0.2):
            try:
                rounds += 1
                self._load_settings()
                with self._lock:
                    cancels = self.ledger.chase_due(time.time(), self._chase_wait, self._chase_limit)
                if cancels:
                    self._dirty = True
                    self._note("chase", [action.order_id for action in cancels])
                    self._execute(cancels)
                if rounds % 5 == 0:
                    with self._lock:
                        retries = self.ledger.retry_unsent()
                    if retries:
                        self.output(f"[重发] {[action.memo for action in retries]}")
                        self._execute(retries)
                        self._dirty = True
                    self._reconcile()
                self._flush()
                self._save_watch()
            except Exception:
                self.output(traceback.format_exc())
