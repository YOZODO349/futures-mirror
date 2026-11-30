"""把无限易表格的列顺序 / 显隐改成文华的顺序
用法: python grid_cols.py <账号 dat 目录>\GridEx.xml <表名> 列名[:宽] ...   （没列出的列排到后面并隐藏）
表名和列名先在界面上随便改一次栏位, 无限易就会把这张表写进 GridEx.xml
"""
import re
import sys

path, grid, wanted = sys.argv[1], sys.argv[2], sys.argv[3:]
text = open(path, "rb").read().decode("gbk")
m = re.search(r'(<Grid Name="%s">)(.*?)(</Grid>)' % grid, text, flags=re.S)
cols = dict((name, width) for name, width in re.findall(r'ColName="([^"]+)" ColWidth="(\d+)"', m.group(2)))
out, used = [], []
for item in wanted:
    name, _, width = item.partition(":")
    name = "COLNAME_" + name
    assert name in cols, name
    out.append('<Colum ColName="%s" ColWidth="%s" Visible="true"/>' % (name, width or cols[name]))
    used.append(name)
out += ['<Colum ColName="%s" ColWidth="%s" Visible="false"/>' % (n, w) for n, w in cols.items() if n not in used]
text = text[:m.start(2)] + "".join(out) + text[m.end(2):]
open(path, "wb").write(text.encode("gbk"))
print(grid, len(used), "shown,", len(cols) - len(used), "hidden")
