"""锚定台账：记录主账号每一手仓位跟的是哪个目标账号的哪一笔。纯 Python, 不依赖无限易

名词：
- 锚定（Anchor）：目标账号的一笔开仓, 以及主账号为它做的全部反向单
- 腿（Leg）：主账号为某个锚定发出的一批单, 一条开仓腿 + 若干条平仓腿
- 备注（memo）：写在主账号报单上的标记, 形如 3893-001/O（开仓）、3893-001/C1（第 1 次平仓）
"""

import json
import os
from dataclasses import asdict, dataclass, field
from decimal import ROUND_HALF_UP, Decimal

from .watcher import TargetEvent

OPPOSITE = {"long": "short", "short": "long"}


def scale(value: float) -> int:
    """四舍五入取整手"""
    return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


@dataclass
class OrderAction:
    """要主账号发的一张单"""
    memo: str
    exchange: str
    instrument: str
    hedgeflag: str
    direction: str
    """buy 买, sell 卖"""
    offset: str
    """open 开仓, close 平仓"""
    volume: int


@dataclass
class CancelAction:
    """要主账号撤的一张单"""
    order_id: int


@dataclass
class Leg:
    memo: str
    kind: str
    direction: str
    want: int
    """应成交手数"""
    target_volume: int
    """对应目标账号的手数"""
    target_time: str
    filled: int = 0
    amount: float = 0.0
    failed: bool = False
    note: str = ""
    price: float = 0.0
    retries: int = 0
    order_ids: list[int] = field(default_factory=list)
    trade_ids: list[str] = field(default_factory=list)
    cancels: dict[str, int] = field(default_factory=dict)

    @property
    def cancelled(self) -> int:
        return sum(self.cancels.values())

    @property
    def pending(self) -> int:
        """还在等成交的手数"""
        return 0 if self.failed else max(self.want - self.filled - self.cancelled, 0)

    @property
    def avg_price(self) -> float:
        return self.amount / self.filled if self.filled else 0.0

    @property
    def status(self) -> str:
        if self.want == 0:
            return "未跟"
        if self.filled >= self.want:
            return "全部成交"
        if self.failed or self.cancelled:
            return "欠跟"
        if self.filled:
            return "部分成交"
        return "已报" if self.order_ids else "待报"


@dataclass
class Anchor:
    id: str
    target: str
    exchange: str
    instrument: str
    hedgeflag: str
    target_side: str
    multiple: float
    opened_at: str
    target_open: int
    target_left: int
    legs: list[Leg] = field(default_factory=list)

    @property
    def master_side(self) -> str:
        return OPPOSITE[self.target_side]

    @property
    def open_leg(self) -> Leg:
        return self.legs[0]

    @property
    def close_legs(self) -> list[Leg]:
        return self.legs[1:]

    @property
    def master_opened(self) -> int:
        return self.open_leg.filled

    @property
    def master_closed(self) -> int:
        return sum(leg.filled for leg in self.close_legs)

    @property
    def master_left(self) -> int:
        """主账号在这个锚定下实际还持有的手数"""
        return self.master_opened - self.master_closed

    @property
    def master_free(self) -> int:
        """还没安排平仓的手数"""
        return self.master_left - sum(leg.pending for leg in self.close_legs)

    @property
    def short_legs(self) -> list[Leg]:
        return [leg for leg in self.legs if leg.status == "欠跟"]

    @property
    def status(self) -> str:
        if self.target_left == 0 and self.master_left == 0 and not self.open_leg.pending:
            return "已平"
        return "持仓中"


class Ledger(object):
    def __init__(self, path: str = "") -> None:
        self.path = path
        self.anchors: list[Anchor] = []
        self.sequence: dict[str, int] = {}
        self.unanchored: list[dict] = []
        """目标账号平了不在台账里的仓（程序启动前就有、或停机期间开的）"""
        self._legs: dict[str, tuple[Anchor, Leg]] = {}
        self._orders: dict[int, str] = {}

        if path and os.path.exists(path):
            self.load()

    # ---------- 目标账号事件 ----------

    def on_target_event(self, event: TargetEvent, multiple: float) -> list[OrderAction | CancelAction]:
        if event.kind == "open":
            return self._on_target_open(event, multiple)
        return self._on_target_close(event)

    def _add_leg(self, anchor: Anchor, kind: str, want: int, event_volume: int, event_time: str) -> Leg:
        #: 目标多头 -> 主账号空头：开仓卖、平仓买；目标空头反之
        sells = (anchor.master_side == "short") == (kind == "open")
        suffix = "O" if kind == "open" else f"C{len(anchor.legs)}"
        leg = Leg(
            memo=f"{anchor.id}/{suffix}", kind=kind, direction="sell" if sells else "buy",
            want=want, target_volume=event_volume, target_time=event_time
        )
        anchor.legs.append(leg)
        self._legs[leg.memo] = (anchor, leg)
        return leg

    def _order(self, anchor: Anchor, leg: Leg) -> OrderAction:
        return OrderAction(
            memo=leg.memo, exchange=anchor.exchange, instrument=anchor.instrument, hedgeflag=anchor.hedgeflag,
            direction=leg.direction, offset=leg.kind, volume=leg.want
        )

    def _on_target_open(self, event: TargetEvent, multiple: float) -> list[OrderAction]:
        number = self.sequence.get(event.investor, 0) + 1
        self.sequence[event.investor] = number

        anchor = Anchor(
            id=f"{event.investor[-4:]}-{number:03d}", target=event.investor, exchange=event.exchange,
            instrument=event.instrument, hedgeflag=event.hedgeflag, target_side=event.side, multiple=multiple,
            opened_at=event.time, target_open=event.volume, target_left=event.volume
        )
        self.anchors.append(anchor)

        leg = self._add_leg(anchor, "open", scale(event.volume * multiple), event.volume, event.time)
        if leg.want == 0:
            leg.note = "按倍数算出来不足 1 手"
            return []
        return [self._order(anchor, leg)]

    def _on_target_close(self, event: TargetEvent) -> list[OrderAction | CancelAction]:
        actions: list[OrderAction | CancelAction] = []
        remaining = event.volume

        for anchor in self.anchors:
            if remaining == 0:
                break
            same = (anchor.target, anchor.instrument, anchor.target_side, anchor.hedgeflag) == (
                event.investor, event.instrument, event.side, event.hedgeflag
            )
            if not same or anchor.target_left == 0:
                continue

            take = min(remaining, anchor.target_left)
            remaining -= take

            #: 先开先平；按「这个锚定里主账号还剩的手数」等比例平, 不按当前倍数重算
            free = anchor.master_free
            want = free if take == anchor.target_left else min(free, scale(free * take / anchor.target_left))
            anchor.target_left -= take

            if anchor.target_left == 0 and anchor.open_leg.pending:
                #: 目标已全平, 主账号开仓单还没成交完, 撤掉剩下的
                actions += [CancelAction(order_id) for order_id in anchor.open_leg.order_ids]

            leg = self._add_leg(anchor, "close", want, take, event.time)
            if want == 0:
                leg.note = "主账号这笔没有可平的仓"
                continue
            actions.append(self._order(anchor, leg))

        if remaining:
            self.unanchored.append({**asdict(event), "volume": remaining})

        return actions

    # ---------- 主账号回报 ----------

    def find(self, memo: str = "", order_id: int | None = None) -> tuple[Anchor, Leg] | None:
        if not memo and order_id is not None:
            memo = self._orders.get(order_id, "")
        return self._legs.get(str(memo))

    def on_sent(self, memo: str, order_id: int | None, price: float = 0.0, note: str = "") -> None:
        found = self.find(memo)
        if not found:
            return
        leg = found[1]
        leg.price = price
        if order_id is None or order_id < 0:
            leg.failed = True
            leg.note = note or "报单没发出去"
            return
        leg.order_ids.append(order_id)
        self._orders[order_id] = memo

    def on_fill(self, memo: str, volume: int, price: float, trade_id: str = "",
                order_id: int | None = None) -> list[OrderAction]:
        found = self.find(memo, order_id)
        if not found:
            return []
        anchor, leg = found
        if trade_id:
            if trade_id in leg.trade_ids:
                return []
            leg.trade_ids.append(trade_id)
        leg.filled += volume
        leg.amount += volume * price
        return self._sweep(anchor) if leg.kind == "open" else []

    def on_cancel(self, memo: str, order_id: int, cancel_volume: int) -> bool:
        """报单被撤。不自动重发, 只标成欠跟, 免得被拒的单反复重发。返回是否是新记录"""
        found = self.find(memo, order_id)
        if not found or cancel_volume <= 0 or found[1].cancels.get(str(order_id)) == cancel_volume:
            return False
        leg = found[1]
        leg.cancels[str(order_id)] = cancel_volume
        leg.note = leg.note or "报单被撤"
        return True

    def on_fail(self, memo: str = "", order_id: int | None = None, note: str = "") -> None:
        found = self.find(memo, order_id)
        if not found:
            return
        leg = found[1]
        if leg.filled < leg.want:
            leg.failed = True
            leg.note = note or leg.note

    def retry_unsent(self, limit: int = 30) -> list[OrderAction]:
        """平仓单根本没发出去的（比如当时没有行情）再发一次。已经到过柜台又被拒的不重发"""
        actions = []
        for anchor in self.anchors:
            for leg in anchor.close_legs:
                if leg.failed and not leg.order_ids and leg.filled < leg.want and leg.retries < limit:
                    leg.retries += 1
                    leg.failed = False
                    leg.note = f"第 {leg.retries} 次重发"
                    actions.append(self._order(anchor, leg))
        return actions

    def _sweep(self, anchor: Anchor) -> list[OrderAction]:
        """主账号开仓单成交得比目标平仓还晚：目标已全平, 把刚成交的这部分补平"""
        if anchor.target_left or anchor.master_free <= 0:
            return []
        leg = self._add_leg(anchor, "close", anchor.master_free, 0, anchor.legs[-1].target_time)
        leg.note = "目标已全平, 补平主账号剩余"
        return [self._order(anchor, leg)]

    # ---------- 汇总与存盘 ----------

    @property
    def open_anchors(self) -> list[Anchor]:
        return [anchor for anchor in self.anchors if anchor.status == "持仓中"]

    @property
    def short_count(self) -> int:
        return sum(len(anchor.short_legs) for anchor in self.anchors)

    def master_position(self) -> dict[tuple[str, str], int]:
        """台账里主账号各合约各方向应有的持仓, 用来和柜台实际持仓对账"""
        total: dict[tuple[str, str], int] = {}
        for anchor in self.anchors:
            if anchor.master_left:
                key = (anchor.instrument, anchor.master_side)
                total[key] = total.get(key, 0) + anchor.master_left
        return total

    def save(self) -> None:
        if not self.path:
            return
        data = {
            "sequence": self.sequence,
            "unanchored": self.unanchored,
            "anchors": [asdict(anchor) for anchor in self.anchors],
        }
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        temp = self.path + ".tmp"
        with open(temp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(temp, self.path)

    def load(self) -> None:
        with open(self.path, encoding="utf-8") as f:
            data = json.load(f)
        self.sequence = data.get("sequence", {})
        self.unanchored = data.get("unanchored", [])
        self.anchors = []
        for raw in data.get("anchors", []):
            legs = [Leg(**leg) for leg in raw.pop("legs")]
            anchor = Anchor(**raw, legs=legs)
            self.anchors.append(anchor)
            for leg in legs:
                self._legs[leg.memo] = (anchor, leg)
                for order_id in leg.order_ids:
                    self._orders[order_id] = leg.memo
