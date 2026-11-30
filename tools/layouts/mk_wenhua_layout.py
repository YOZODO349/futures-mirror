"""生成无限易的「文华风格」版面（照文华 wh6 的下单大窗口结构排）

  图表（线图 / 报价 两个标签）         | 盘口（五档下单）
  -----------------------------------| 明细（行情明细）
  下单板 | 持仓 委托 成交 资金 条件单   |
  四键   | 挂单（未成交, 常驻）         |

用法: python mk_wenhua_layout.py <无限易 dat 目录>   需要目录里已有「文华风格.layout」或「原版面1130.layout」提供各窗口的设置
"""
import json
import os
import re
import sys

dat = sys.argv[1]
src = ""
for name in ("文华风格.layout", "原版面1130.layout"):
    path = os.path.join(dat, name)
    if os.path.exists(path):
        src += open(path, "rb").read().decode("gbk")


def info(wid: str) -> dict:
    m = re.search(r'id="%s"[^>]*?SetInfo="([^"]*)"' % wid, src)
    return json.loads(m.group(1).replace("&quot;", '"')) if m else {}


def orders(tab: int, *shown: str) -> dict:
    """实时回报：只留 shown 这几个子标签, 默认停在 tab（0 全部, 1 未成交, 3 成交明细；以界面保存出来的值为准）"""
    data = info("2104")
    data["OrderTab"] = tab
    data["tabManager"] = {key: key in shown for key in data.get("tabManager", {})}
    return data


WINDOWS = {
    "线图": ("3001", info("3001")), "报价": ("2102", info("2102")),
    "盘口": ("2002", info("2002")), "明细": ("2103", info("2103")),
    "下单": ("2011", info("2011")), "持仓": ("2105", info("2105")), "资金": ("2101", info("2101")),
    "条件单": ("2107", info("2107")),
    "委托": ("2104", orders(0, "optallorder", "optfilledorder", "optcancelorder")),
    "成交": ("2104", orders(3, "opttrade", "opttradesummary")),
    "挂单": ("2104", orders(1, "optremainorder")),
}

pages = []


def emit(node, pos, parent, child, last):
    """node: ('h'|'v', 分割位置, 前半, 后半) 或 窗口名列表"""
    x0, y0, x1, y1 = pos
    container = isinstance(node, tuple)
    horizontal = container and node[0] == "h"
    splitter = -1 if last else (1 if parent[1] == "h" else 2)
    head = ('        <Page DockPos="%d,%d,%d,%d" DockParentPos="%s" DockHorizontal="%d" DockContainer="%d" '
            'DockChildNo="%d" DockSplitterType="%d" DockCurrentTab="0"') % (
        x0, y0, x1, y1, parent[0], horizontal, container, child, splitter)
    if not container:
        body = ""
        for name in node:
            wid, data = WINDOWS[name]
            text = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace('"', "&quot;")
            body += '            <DockWindow id="%s"%s/>\r\n' % (wid, ' SetInfo="%s"' % text if data else "")
        pages.append(head + ">\r\n" + body + "        </Page>\r\n")
        return
    pages.append(head + "/>\r\n")
    kind, at, first, second = node
    me = ("%d,%d,%d,%d" % pos, kind)
    a, b = ((x0, y0, at, y1), (at, y0, x1, y1)) if kind == "h" else ((x0, y0, x1, at), (x0, at, x1, y1))
    emit(first, a, me, 0, False)
    emit(second, b, me, 1, True)


W, H = 2560, 1305
tree = ("h", 2110,
        ("v", 730,
         ["线图", "报价"],
         ("h", 370, ["下单"],
          ("v", 1050, ["持仓", "委托", "成交", "资金", "条件单"], ["挂单"]))),
        ("v", 560, ["盘口"], ["明细"]))
emit(tree, (0, 0, W, H), ("0,0,0,0", "h"), -1, True)

xml = ('<?xml version="1.0" encoding="GB2312"?>\r\n<!--User Layout File-->\r\n<Layout>\r\n'
       '    <PageContainer Width="3840" Height="1958" WindowLink="true">\r\n' + "".join(pages) +
       '    </PageContainer>\r\n    <NormalWindowContainer/>\r\n    <UsedPageCintainerList/>\r\n</Layout>\r\n')
out = os.path.join(dat, "文华风格.layout")
open(out, "wb").write(xml.encode("gbk"))
print(out, len(pages), "pages")
