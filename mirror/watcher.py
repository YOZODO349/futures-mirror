"""目标账号持仓监视：比较前后两次持仓, 算出「开了几手、平了几手」

无限易不会把别的账号的成交通知给策略（2026-11-30 探针实测）, 所以只能读持仓。
只看成交才会变的三个数：持仓量 Position、今开仓量 OpenVolume；挂单造成的冻结量不看。
"""

from dataclasses import dataclass
from datetime import datetime

SIDE = {"多": "long", "空": "short"}


@dataclass
class TargetEvent:
    """目标账号的一次开仓或平仓"""
    investor: str
    exchange: str
    instrument: str
    side: str
    """持仓方向: long 多头, short 空头"""
    hedgeflag: str
    kind: str
    """open 开仓, close 平仓"""
    volume: int
    time: str


class PositionWatcher(object):
    def __init__(self) -> None:
        self._last: dict[str, dict[tuple, dict]] = {}

    def dump(self, investor: str) -> dict[str, dict]:
        """导出某账号最近一次的持仓底数（存盘用）"""
        return {"|".join(key): value for key, value in self._last.get(investor, {}).items()}

    def restore(self, investor: str, saved: dict[str, dict]) -> None:
        """用存盘的持仓当底数"""
        self._last[investor] = {tuple(key.split("|")): value for key, value in saved.items()}

    def feed(self, investor: str, rows: list[dict], now: str = "") -> list[TargetEvent]:
        """喂入某账号的最新持仓, 返回新发生的开平仓事件。第一次喂入只记底数, 不产生事件"""
        current: dict[tuple, dict] = {}
        for row in rows or []:
            side = SIDE.get(row.get("Direction"))
            if side is None:
                continue
            key = (row.get("InstrumentID", ""), side, str(row.get("HedgeFlag", "1")))
            current[key] = {
                "exchange": row.get("Exchange", ""),
                "position": int(row.get("Position", 0) or 0),
                "opened": row.get("OpenVolume"),
            }

        previous = self._last.get(investor)
        if previous is None:
            self._last[investor] = current
            return []

        for key, old in previous.items():
            if key not in current:
                #: 持仓行消失 = 平光了, 今开仓量读不到, 记为未知
                current[key] = {"exchange": old["exchange"], "position": 0, "opened": None}

        events: list[TargetEvent] = []
        now = now or datetime.now().isoformat(timespec="milliseconds")

        for key, new in current.items():
            old = previous.get(key) or {"position": 0, "opened": None}
            delta = new["position"] - old["position"]

            opened = closed = -1
            if new["opened"] is not None and old["opened"] is not None and new["opened"] >= old["opened"]:
                opened = new["opened"] - old["opened"]
                closed = opened - delta
            if closed < 0:
                #: 今开仓量不可用（刚出现的持仓行、换交易日清零）, 只按持仓量增减判断
                opened, closed = max(delta, 0), max(-delta, 0)

            instrument, side, hedgeflag = key
            #: 同一次比较里既有平又有开时先报平仓, 免得平仓吃掉刚建立的新锚定
            for kind, volume in (("close", closed), ("open", opened)):
                if volume > 0:
                    events.append(TargetEvent(
                        investor=investor, exchange=new["exchange"], instrument=instrument, side=side,
                        hedgeflag=hedgeflag, kind=kind, volume=volume, time=now
                    ))

        self._last[investor] = current
        return events
