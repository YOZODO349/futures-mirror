#!/usr/bin/env bash
# 模拟盘联调用：在无限易界面上 暂停 mirror1 -> 重载 FmMirror -> 重新创建实例 -> 运行
# 前提：PythonGO 窗口开着（923x660, 11-30 实测坐标）, 实例表里 mirror1 在第一行且只勾了它
# 打开 PythonGO：主窗口「量化」菜单在 (493,48), 弹出菜单要用 SendInput 直接点屏幕坐标,
# 不能先切焦点（gui.py 的 focus 会按 Alt, 菜单会关掉）
set -euo pipefail
cd "$(dirname "$0")/.."
G="python -X utf8 tools/gui.py"; P="PythonGO x64"; W="策略管理"; C="创建实例"
$G click 315 85 "$P"; sleep 2.5
$G click 43 85 "$P"; sleep 2
$G click 615 53 "$W"; $G key ctrl+a; $G type FmMirror; $G key enter; sleep 1
$G click 50 118 "$W"; sleep 0.4
$G click 147 53 "$W"; sleep 1.5
$G click 347 167 "提示"; sleep 3
$G dclick 50 118 "$W"; sleep 1.5
$G click 220 129 "$C"; $G type mirror1; sleep 0.3
$G click 226 167 "$C"; sleep 1.5
$G click 778 16 "$W"; sleep 1
$G click 282 85 "$P"; sleep 3
