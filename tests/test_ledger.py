"""锚定台账和持仓监视的离线测试（不需要无限易）"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mirror.ledger import CancelAction, Ledger, OrderAction, scale  # noqa: E402
from mirror.view import render  # noqa: E402
from mirror.watcher import PositionWatcher, TargetEvent  # noqa: E402

T1, T2 = "90000003893", "90000001296"


def row(instrument: str, direction: str, position: int, opened: int, **extra) -> dict:
    return {"Exchange": "CFFEX", "InstrumentID": instrument, "Direction": direction, "HedgeFlag": "1",
            "Position": position, "OpenVolume": opened, **extra}


def event(investor: str, kind: str, volume: int, side: str = "long", instrument: str = "IF2612") -> TargetEvent:
    return TargetEvent(investor, "CFFEX", instrument, side, "1", kind, volume, "2026-11-30T09:31:05.123")


def fill_all(ledger: Ledger, actions: list, price: float = 4000.0) -> None:
    for number, action in enumerate(actions):
        if isinstance(action, OrderAction):
            order_id = 1000 + len(ledger._orders)
            ledger.on_sent(action.memo, order_id, price)
            ledger.on_fill(action.memo, action.volume, price, trade_id=f"{action.memo}-{number}", order_id=order_id)


def test_watcher() -> None:
    watcher = PositionWatcher()
    #: 第一次只记底数：启动前已有的 5 手不跟
    assert watcher.feed(T1, [row("IF2612", "多", 5, 0)]) == []
    #: 只是挂单冻结, 不算成交
    assert watcher.feed(T1, [row("IF2612", "多", 5, 0, FrozenClosing=1, CloseAvailable=4)]) == []

    events = watcher.feed(T1, [row("IF2612", "多", 7, 2)])
    assert [(e.kind, e.side, e.volume, e.exchange) for e in events] == [("open", "long", 2, "CFFEX")]

    #: 两次读取之间既开 1 手又平 3 手：7 + 1 - 3 = 5, 先报平再报开
    events = watcher.feed(T1, [row("IF2612", "多", 5, 3)])
    assert [(e.kind, e.volume) for e in events] == [("close", 3), ("open", 1)]

    #: 新出现的空头持仓行
    events = watcher.feed(T1, [row("IF2612", "多", 5, 3), row("IF2612", "空", 4, 9)])
    assert [(e.kind, e.side, e.volume) for e in events] == [("open", "short", 4)]

    #: 持仓行消失 = 全平
    events = watcher.feed(T1, [row("IF2612", "多", 5, 3)])
    assert [(e.kind, e.side, e.volume) for e in events] == [("close", "short", 4)]

    #: 换交易日今开仓量清零, 持仓不变, 不应有事件
    assert watcher.feed(T1, [row("IF2612", "多", 5, 0)]) == []
    #: 另一个账号互不影响
    assert watcher.feed(T2, []) == []
    events = watcher.feed(T2, [row("rb2605", "空", 1, 1)])
    assert [(e.investor, e.kind, e.side) for e in events] == [(T2, "open", "short")]


def test_direction_and_multiple() -> None:
    ledger = Ledger()
    #: 目标买开 2 手（多头）-> 主账号卖开 6 手
    actions = ledger.on_target_event(event(T1, "open", 2), multiple=3)
    assert [(a.memo, a.direction, a.offset, a.volume) for a in actions] == [("3893-001/O", "sell", "open", 6)]
    fill_all(ledger, actions)

    #: 目标卖开 1 手（空头）-> 主账号买开 3 手, 另起一个锚定
    actions = ledger.on_target_event(event(T1, "open", 1, side="short"), multiple=3)
    assert [(a.memo, a.direction, a.offset, a.volume) for a in actions] == [("3893-002/O", "buy", "open", 3)]
    fill_all(ledger, actions)

    #: 目标平多 1 手（卖平）-> 主账号买平 3 手, 落在 001 上
    actions = ledger.on_target_event(event(T1, "close", 1), multiple=3)
    assert [(a.memo, a.direction, a.offset, a.volume) for a in actions] == [("3893-001/C1", "buy", "close", 3)]
    fill_all(ledger, actions)

    #: 目标平空 1 手（买平）-> 主账号卖平 3 手, 落在 002 上
    actions = ledger.on_target_event(event(T1, "close", 1, side="short"), multiple=3)
    assert [(a.memo, a.direction, a.offset, a.volume) for a in actions] == [("3893-002/C1", "sell", "close", 3)]
    fill_all(ledger, actions)

    first, second = ledger.anchors
    assert (first.target_left, first.master_left, first.status) == (1, 3, "持仓中")
    assert (second.target_left, second.master_left, second.status) == (0, 0, "已平")
    assert ledger.master_position() == {("IF2612", "short"): 3}


def test_multiple_change_and_fifo() -> None:
    ledger = Ledger()
    fill_all(ledger, ledger.on_target_event(event(T1, "open", 2), multiple=3))   # 001: 主 6 手
    fill_all(ledger, ledger.on_target_event(event(T1, "open", 2), multiple=1))   # 002: 倍数改成 1, 主 2 手
    fill_all(ledger, ledger.on_target_event(event(T2, "open", 1), multiple=2))   # 另一个目标账号

    #: 目标一次平 3 手：先开先平, 001 全平（6 手）, 002 平一半（1 手）；倍数已改也按开仓时的手数平
    actions = ledger.on_target_event(event(T1, "close", 3), multiple=1)
    assert [(a.memo, a.volume) for a in actions] == [("3893-001/C1", 6), ("3893-002/C1", 1)]
    fill_all(ledger, actions)
    assert [anchor.status for anchor in ledger.anchors] == ["已平", "持仓中", "持仓中"]
    assert ledger.anchors[2].id == "1296-001" and ledger.anchors[2].master_left == 2

    #: 平掉没有锚定的仓：多出来的 4 手记为未锚定, 不下单
    actions = ledger.on_target_event(event(T1, "close", 5), multiple=1)
    assert [(a.memo, a.volume) for a in actions] == [("3893-002/C2", 1)]
    assert ledger.unanchored[0]["volume"] == 4


def test_rounding_and_ratio() -> None:
    assert [scale(x) for x in (0.4, 0.5, 1.5, 2.5, 2.4)] == [0, 1, 2, 3, 2]
    ledger = Ledger()
    #: 0.3 倍 1 手 -> 不足 1 手, 不下单, 标「未跟」
    assert ledger.on_target_event(event(T1, "open", 1), multiple=0.3) == []
    assert ledger.anchors[0].open_leg.status == "未跟"

    #: 目标 3 手、1.5 倍 -> 主 5 手；目标分 3 次各平 1 手 -> 主 2、2、1, 正好平完
    fill_all(ledger, ledger.on_target_event(event(T2, "open", 3), multiple=1.5))
    volumes = []
    for _ in range(3):
        actions = ledger.on_target_event(event(T2, "close", 1), multiple=1.5)
        volumes += [a.volume for a in actions]
        fill_all(ledger, actions)
    assert volumes == [2, 2, 1] and ledger.anchors[1].status == "已平"


def test_failures() -> None:
    ledger = Ledger()
    #: 报单没发出去
    actions = ledger.on_target_event(event(T1, "open", 1), multiple=2)
    ledger.on_sent(actions[0].memo, -1)
    assert ledger.anchors[0].open_leg.status == "欠跟" and ledger.short_count == 1
    #: 目标平仓时主账号没仓可平, 不下单
    assert ledger.on_target_event(event(T1, "close", 1), multiple=2) == []

    #: 部分成交后被撤：成交 1 手, 撤 3 手
    actions = ledger.on_target_event(event(T2, "open", 2), multiple=2)
    ledger.on_sent(actions[0].memo, 77, 4000)
    ledger.on_fill("", 1, 4000, trade_id="t1", order_id=77)
    ledger.on_fill("", 1, 4000, trade_id="t1", order_id=77)   # 重复的成交回报不重复记
    ledger.on_cancel("", 77, 3)
    ledger.on_cancel("", 77, 3)
    anchor = ledger.anchors[1]
    assert (anchor.open_leg.filled, anchor.open_leg.pending, anchor.open_leg.status) == (1, 0, "欠跟")
    #: 目标全平 -> 主账号只平实际持有的 1 手
    actions = ledger.on_target_event(event(T2, "close", 2), multiple=2)
    assert [(a.memo, a.volume) for a in actions] == [("1296-001/C1", 1)]
    #: 平仓单被拒：标欠跟, 不自动重发
    ledger.on_sent(actions[0].memo, 78, 4000)
    ledger.on_fail(order_id=78, note="测试拒单")
    assert anchor.close_legs[0].status == "欠跟" and anchor.master_left == 1


def test_close_before_open_filled() -> None:
    ledger = Ledger()
    actions = ledger.on_target_event(event(T1, "open", 1), multiple=2)
    ledger.on_sent(actions[0].memo, 5, 4000)
    #: 主账号开仓单还没成交, 目标就全平了 -> 撤开仓单
    actions = ledger.on_target_event(event(T1, "close", 1), multiple=2)
    assert actions == [CancelAction(5)]
    #: 撤单没赶上, 开仓单又成交了 1 手 -> 立刻补平这 1 手
    actions = ledger.on_fill("", 1, 4000, trade_id="x", order_id=5)
    assert [(a.offset, a.direction, a.volume) for a in actions] == [("close", "buy", 1)]
    fill_all(ledger, actions)
    ledger.on_cancel("", 5, 1)
    assert ledger.anchors[0].status == "已平"


def test_chase() -> None:
    ledger = Ledger()
    actions = ledger.on_target_event(event(T1, "open", 2), multiple=2)
    ledger.on_sent(actions[0].memo, 1, 4000, now=100.0)
    leg = ledger.anchors[0].open_leg
    #: 没到等待时间不追；到了撤单, 撤单回报前不重下
    assert ledger.chase_due(102.9, wait=3, limit=2) == []
    assert ledger.chase_due(103.0, wait=3, limit=2) == [CancelAction(1)]
    assert ledger.chase_due(110.0, wait=3, limit=2) == []
    #: 撤单前成交了 1 手, 撤掉 3 手 -> 剩下 3 手按对手价重下, 不算欠跟
    ledger.on_fill("", 1, 4000, trade_id="a", order_id=1)
    assert ledger.on_order("", 1, finished=False) == []
    #: 撤单回报说「部分撤单还在队列中」：原单没结束, 先不重下
    assert ledger.on_cancel("", 1, 3, finished=False) == (False, [])
    done, actions = ledger.on_cancel("", 1, 3)
    assert not done and [(a.memo, a.volume, a.chase) for a in actions] == [("3893-001/O", 3, True)]
    assert (leg.pending, leg.status, ledger.short_count) == (3, "部分成交", 0)
    #: 追到次数上限就挂着等
    ledger.on_sent(actions[0].memo, 2, 3999, now=200.0)
    assert ledger.chase_due(203.0, wait=3, limit=2) == [CancelAction(2)]
    _, actions = ledger.on_cancel("", 2, 3)
    ledger.on_sent(actions[0].memo, 3, 3998, now=300.0)
    assert ledger.chase_due(400.0, wait=3, limit=2) == [] and "挂着等" in leg.note
    #: 上期所拆单：没登记过的报单编号由报单回报补登记
    ledger.on_order(leg.memo, 4, finished=False, now=300.0)
    assert leg.live.keys() == {"3", "4"}

    #: 追价撤单途中目标全平了：撤单回来后开仓腿不再重下, 已成交的 1 手平掉
    ledger = Ledger()
    actions = ledger.on_target_event(event(T1, "open", 1), multiple=2)
    ledger.on_sent(actions[0].memo, 7, 4000, now=0.0)
    ledger.on_fill("", 1, 4000, trade_id="b", order_id=7)
    assert ledger.chase_due(5.0, wait=3, limit=5) == [CancelAction(7)]
    actions = ledger.on_target_event(event(T1, "close", 1), multiple=2)
    assert [(a.offset, a.volume) for a in actions] == [("close", 1)]
    assert ledger.on_cancel("", 7, 1) == (False, [])
    #: 追价撤单失败（刚好成交完）也不算欠跟
    ledger = Ledger()
    actions = ledger.on_target_event(event(T1, "open", 1), multiple=1)
    ledger.on_sent(actions[0].memo, 9, 4000, now=0.0)
    ledger.chase_due(5.0, wait=3, limit=5)
    assert ledger.on_fail(order_id=9, note="撤单失败") == []
    leg = ledger.anchors[0].open_leg
    assert not leg.failed and not leg.chasing and leg.live.keys() == {"9"}

    #: 追价重下的平仓单没发出去（撤单后冻结仓位还没释放）-> 每秒重发剩下的手数
    ledger = Ledger()
    actions = ledger.on_target_event(event(T1, "open", 1), multiple=2)
    fill_all(ledger, actions)
    actions = ledger.on_target_event(event(T1, "close", 1), multiple=2)
    ledger.on_sent(actions[0].memo, 11, 4000, now=0.0)
    ledger.on_fill("", 1, 4000, trade_id="c1", order_id=11)
    assert ledger.chase_due(5.0, wait=3, limit=5) == [CancelAction(11)]
    _, actions = ledger.on_cancel("", 11, 1)
    assert [(a.volume, a.chase) for a in actions] == [(1, True)]
    ledger.on_sent(actions[0].memo, None, 4001)
    actions = ledger.retry_unsent()
    assert [(a.memo, a.offset, a.volume) for a in actions] == [("3893-001/C1", "close", 1)]
    fill_all(ledger, actions)
    assert ledger.anchors[0].status == "已平" and ledger.short_count == 0


def test_save_load_and_view() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "ledger.json")
        ledger = Ledger(path)
        fill_all(ledger, ledger.on_target_event(event(T1, "open", 2), multiple=3))
        fill_all(ledger, ledger.on_target_event(event(T1, "close", 1), multiple=3))
        ledger.on_target_event(event(T1, "close", 9), multiple=3)
        ledger.save()

        again = Ledger(path)
        assert [anchor.id for anchor in again.anchors] == ["3893-001"]
        assert again.anchors[0].master_closed == 3 and again.sequence == {T1: 1}
        assert again.find(order_id=1000)[1].memo == "3893-001/O"
        #: 重启后序号接着排
        again.on_target_event(event(T1, "open", 1), multiple=1)
        assert again.anchors[-1].id == "3893-002"

        page = render(again, master="90000001816", multiple=3, mismatch=["测试"])
        assert "3893-001/C1" in page and "不在台账里" in page and "对账不一致" in page


if __name__ == "__main__":
    for name, func in list(globals().items()):
        if name.startswith("test_"):
            func()
            print("OK", name)
