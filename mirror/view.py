"""把锚定台账画成一页网页, 浏览器打开后每 2 秒自动刷新"""

from datetime import datetime
from html import escape

from .ledger import Anchor, Ledger, Leg

SIDE_TEXT = {"long": "多", "short": "空"}
DIRECTION_TEXT = {"buy": "买", "sell": "卖"}
KIND_TEXT = {"open": "开仓", "close": "平仓"}

STYLE = """
body{font:14px/1.5 "Microsoft YaHei",sans-serif;background:#12151c;color:#d8dde6;margin:20px}
h1{font-size:20px;margin:0 0 4px} h2{font-size:16px;margin:26px 0 8px}
.sub{color:#8791a3;margin-bottom:14px}
table{border-collapse:collapse;width:100%} th,td{border:1px solid #2a3140;padding:5px 9px;text-align:left}
th{background:#1c2230;font-weight:600} tr.anchor td{background:#171c27} tr.leg td{color:#aab3c2}
.id{font-weight:700;color:#7fb4ff} .long{color:#ff6b6b} .short{color:#3ecf8e}
.bad{color:#ffb020;font-weight:700} .ok{color:#3ecf8e} .dim{color:#6b7587}
"""


def _clock(text: str) -> str:
    return text[11:23] if len(text) > 11 else text


def _side(side: str) -> str:
    return f'<span class="{side}">{SIDE_TEXT[side]}</span>'


def _status(text: str) -> str:
    kind = "bad" if text in ("欠跟", "未跟") else "ok" if text in ("全部成交", "已平") else ""
    return f'<span class="{kind}">{escape(text)}</span>'


def _leg_row(leg: Leg) -> str:
    price = f"{leg.avg_price:.2f}" if leg.filled else "-"
    target = f"目标{KIND_TEXT[leg.kind]} {leg.target_volume} 手" if leg.target_volume else "-"
    return (
        '<tr class="leg">'
        f"<td>{escape(leg.memo)}</td>"
        f"<td>{_clock(leg.target_time)} {target}</td>"
        f"<td>主账号 {DIRECTION_TEXT[leg.direction]}{KIND_TEXT[leg.kind]}</td>"
        f"<td>{leg.filled} / {leg.want}</td>"
        f"<td>{price}</td>"
        f"<td>{_status(leg.status)}</td>"
        f"<td>{escape(leg.note)}</td>"
        "</tr>"
    )


def _anchor_rows(anchor: Anchor) -> str:
    head = (
        '<tr class="anchor">'
        f'<td class="id">{escape(anchor.id)}</td>'
        f"<td>目标 {escape(anchor.target)}　{escape(anchor.instrument)} {_side(anchor.target_side)}"
        f"　开 {anchor.target_open} 手 / 剩 {anchor.target_left} 手</td>"
        f"<td>主账号 {_side(anchor.master_side)}　{anchor.multiple:g} 倍</td>"
        f"<td>持有 {anchor.master_left} 手</td>"
        "<td></td>"
        f"<td>{_status(anchor.status)}</td>"
        f"<td>{'<span class=bad>有欠跟</span>' if anchor.short_legs else ''}</td>"
        "</tr>"
    )
    return head + "".join(_leg_row(leg) for leg in anchor.legs)


def _table(anchors: list[Anchor]) -> str:
    if not anchors:
        return '<p class="dim">（无）</p>'
    header = "<tr><th>锚定号 / 报单备注</th><th>目标账号</th><th>主账号</th><th>成交 / 应成</th><th>成交均价</th><th>状态</th><th>说明</th></tr>"
    return f"<table>{header}{''.join(_anchor_rows(anchor) for anchor in reversed(anchors))}</table>"


def render(ledger: Ledger, master: str, multiple: float, mismatch: list[str] | None = None) -> str:
    holding = ledger.open_anchors
    closed = [anchor for anchor in ledger.anchors if anchor.status == "已平"]

    warnings = [f"对账不一致：{escape(text)}" for text in mismatch or []]
    warnings += [
        f"目标 {escape(item['investor'])} 平了 {escape(item['instrument'])} {SIDE_TEXT[item['side']]}头 "
        f"{item['volume']} 手, 这部分不在台账里（程序启动前就有、或停机期间开的仓）, 主账号没有动作"
        for item in ledger.unanchored[-5:]
    ]

    return f"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="2"><title>反向跟单台账</title><style>{STYLE}</style></head><body>
<h1>反向跟单台账</h1>
<div class="sub">主账号 {escape(master)}　当前倍数 {multiple:g}　持仓中的锚定 {len(holding)} 笔　欠跟 {ledger.short_count} 处
　更新于 {datetime.now():%H:%M:%S}</div>
{''.join(f'<p class="bad">{text}</p>' for text in warnings)}
<h2>持仓中</h2>{_table(holding)}
<h2>已平</h2>{_table(closed)}
</body></html>"""
