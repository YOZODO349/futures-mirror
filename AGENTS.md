# 期货反向跟单（futures-mirror）项目规则

长期迭代项目。任何 Agent 接手都按这里来。

## 资料位置（按需读，开场不主动读、不复述）

1. 进度与交接：`.claude\HANDOFF.md`（桌面 `期货反向跟单-交接文档.md` 是它的副本）。
2. 需求和已定规则在 `docs\需求与决策.md`；无限易的调研结论在 `docs\无限易调研.md`。用到时再读，不要重新调研。

## 收尾（每次开发或修改完都做，用户 2026-11-30 要求）

1. 覆盖更新 `.claude\HANDOFF.md`，只写六项：目标 / 已完成产物（全路径）/ 关键决策与原因 / 踩过的坑 / 下一步 / 待确认。
2. 运行 `bash tools/sync_handoff.sh`，把它复制到桌面 `期货反向跟单-交接文档.md`。
3. 全局指针 `C:\Users\16564\dsh-workspace\.handoff\CURRENT.md` 里本项目那一行改成最新状态。
4. `git add -A && git commit`（只在本地，不推送）。

## 沟通

- 用户懂期货、不懂编程：大白话，术语第一次出现要解释。
- 涉及真钱的动作（实盘登录、实盘下单、改实盘参数）先说明再做；模拟盘随便跑。
- 账号、密码不写进仓库、不写进交接文档。

## 目录

| 路径 | 内容 |
|---|---|
| `mirror\` | 核心，纯 Python：`watcher.py` 持仓比较，`ledger.py` 锚定台账，`view.py` 台账网页 |
| `strategy\FmMirror.py` | 跟单策略（在无限易里跑） |
| `strategy\FmHand.py` | 测试用代下单手，只在模拟盘用 |
| `probe\FmProbe.py` | 只读探针 |
| `tests\` | 离线自测 |
| `tools\` | 部署、界面操作、联调脚本、同步交接 |
| `docs\` | 需求与决策、调研 |
| `data\` | 运行数据：台账、设置、流水、账号（不进 git） |
| `.py312\` | 给无限易用的 Python 3.12（不进 git） |
| `_research\`、`_downloads\`、`_shots\`、`logs\` | 文档快照、安装包、截图、探针日志 |

## 命令

- 离线自测（三个都要过）：
  `.venv/Scripts/python.exe -X utf8 tests/test_ledger.py`
  `.venv/Scripts/python.exe -X utf8 tests/test_mirror_offline.py`
  `.venv/Scripts/python.exe -X utf8 tests/test_probe_offline.py`
- 部署策略到无限易模拟版：`bash tools/deploy.sh`
- 在无限易界面上重载并重启 mirror1：`bash tools/reload_mirror.sh`（会接管鼠标键盘几秒）
- 模拟盘联调（需要 hand1 实例在运行）：`python -X utf8 tools/scenario.py`
- 看跟单流水和台账摘要：`python -X utf8 tools/report.py [HH:MM:SS]`
- 界面操作：`python -X utf8 tools/gui.py wins|shot|click|dclick|type|key|wheel`；截图太大时用 `tools/crop.py` 裁剪后再看
- 开发环境：`uv venv --python 3.12 .venv`，再 `uv pip install --python .venv/Scripts/python.exe -r requirements-pythongo.txt`

## 技术备忘

- 策略文件名必须和里面的类名一致；无限易要求 Python 3.12 及以上。
- 无限易安装目录：`%APPDATA%\InfiniTrader_SimulationX64\`，自己的策略放 `pyStrategy\self_strategy\`；启动程序是 `C:\Program Files\InfiniTrader_SimulationX64utoupdate.exe`。
- 无限易是自绘界面，无障碍接口读不到控件，只能用 `tools/gui.py` 按坐标点。各窗口的坐标见 `tools/reload_mirror.sh`。
- 策略只收得到自己下的单的回报；别的账号的成交只能靠读持仓发现。
- 运行中不能改界面参数；重载策略会删除实例；`on_start` 返回前收不到行情。
- 改了 `mirror\` 里的代码也要在无限易里「重载」FmMirror 才生效（策略文件开头会重新加载这几个模块）。
- 下载无限易安装包要带 `Referer: https://infinitrader.quantdo.com.cn/...` 并且不走代理（`curl --noproxy '*'`），否则 403。
- 本机 Git Bash 没有 `rg`、`strings`；用 `grep` 和 Python。
- 单条 shell 命令超过约 9 KB 会被截断，长文件用写文件工具，不要用 heredoc。
- 截图和读图不能放在同一批并行调用里，图还没存好就会读失败。
- 测试和代码里不写真实账号（模拟账号就是手机号），真实账号只放 `dataccounts.json`。
- 版面：无限易「版面布局 → 保存 / 加载版面」存成 `%APPDATA%\<安装名>\dat\<名字>.layout`（GB2312 XML，二叉切分树：容器 `DockHorizontal=1` 左右分、`0` 上下分；`DockSplitterType` 左子 1、上子 2、最后一个 -1；同一 Page 里多个 DockWindow = 标签页）。可以直接写文件再「加载版面」，不用重启。窗口 id：2001 快捷下单、2002 五档下单、2003 无限下单、2011 四键下单、2016 传统下单、2101 实时资金、2102 实时行情、2103 行情明细、2104 实时回报、2105 实时持仓、2107 算法列表、3001 行情线图；内置预设在 InfiniTrader.exe 里（搜 `<PageContainer`）。用户用的是「文华风格」版面（`tools\layouts\`，对照说明 `docs\文华对照.md`）。
- PythonGO 窗口会开在副屏（1384x990），`reload_mirror.sh` 的坐标只对主窗口所在屏上的 923x660 有效：先 `SetWindowPos` 挪到 (-2000,400)，并且实例表里只勾 mirror1。
- 文华对照环境：文华 wh6 模拟版 6.8.964 装在 `C:\wh6模拟版`（安装包 `_downloads\mytrader_whmn_6.8.964.exe`，官网 `wh6.wenhua.com.cn`，版本号从 `/api/DownloadApi/GetAppUpdateList` 拿）。安装包和主程序默认要管理员权限，普通权限点不动它的窗口；用 `__COMPAT_LAYER=RunAsInvoker cmd //c start "" mytrader_wh.exe` 启动就能操作。文华要求本机是北京时区，否则不让进（12-01 已按用户要求 `tzutil /s "China Standard Time"`，原来是 Mountain Standard Time）。行情不用登录，下单大窗口要文华模拟账号（官网用手机号注册会员）。参考截图在 `_shots\wh6\`。
- 版面生成脚本 `tools\layouts\mk_wenhua_layout.py <dat 目录>`（树状描述，改比例或换窗口改 `tree`）。实时回报 2104 的 `OrderTab` 是绝对序号（0 全部、1 未成交、3 成交明细），`tabManager` 可以隐藏子标签，所以同一个窗口能开三份分别当委托 / 成交 / 挂单。加载版面会关掉浮动窗口（PythonGO 窗口也关），策略照常运行。
- 表格列：存在 `%APPDATA%\<安装名>\<登录账号>\dat\GridEx.xml`（表名 gridposition 持仓、gridorder 委托 / 挂单共用、gridtrade 成交、gridfuture 报价）。一张表要先在界面上右键「栏位设置」随便勾一次才会写进文件；之后用 `tools\layouts\grid_cols.py` 改文件里的顺序和显隐，再「加载版面」就生效，不用重启。改前备份 `tools\layouts\GridEx-改前.xml`。加载版面后第一下点击只是给窗口焦点，要点第二下才切标签。
- 文华模拟账号是用户的会员号（尾号 3893，和无限易目标账号同一个手机号），密码不落盘；账户权益是 0（没兑换虚拟资金），只能看界面不能下单。
