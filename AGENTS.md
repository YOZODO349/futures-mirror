# 期货反向跟单（futures-mirror）项目规则

长期迭代项目。任何 Agent 接手都按这里来。

## 开场

1. 先读 `.claude\HANDOFF.md`（桌面 `期货反向跟单-交接文档.md` 是它的副本）。
2. 需求和已定规则在 `docs\需求与决策.md`；无限易的调研结论在 `docs\无限易调研.md`。按需读，不要重新调研。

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
| `probe\` | 只读探针策略（不下单） |
| `tests\` | 离线自测 |
| `tools\` | 部署、同步交接的脚本 |
| `docs\` | 需求与决策、调研 |
| `logs\` | 运行日志（不进 git） |
| `_research\` | 官网文档快照、截图 |
| `_downloads\` | 安装包（不进 git） |

## 命令

- 离线自测：`.venv/Scripts/python.exe -X utf8 tests/test_probe_offline.py`
- 部署策略到无限易模拟版：`bash tools/deploy.sh`
- 虚拟环境：`uv venv --python 3.12 .venv`，再 `uv pip install --python .venv/Scripts/python.exe -r requirements-dev.txt`

## 技术备忘

- 策略文件名必须和里面的类名一致；无限易要求 Python 3.12 及以上。
- 无限易安装目录：`%APPDATA%\InfiniTrader_SimulationX64\`，自己的策略放 `pyStrategy\self_strategy\`。
- 下载无限易安装包要带 `Referer: https://infinitrader.quantdo.com.cn/...` 并且不走代理（`curl --noproxy '*'`），否则 403。
- 本机 Git Bash 没有 `rg`、`strings`；用 `grep` 和 Python。
- 单条 shell 命令超过约 9 KB 会被截断，长文件用写文件工具，不要用 heredoc。
