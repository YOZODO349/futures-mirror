#!/usr/bin/env bash
# 模拟盘联调用：在无限易界面上 暂停 mirror1 -> 重载 FmMirror -> 重新创建实例 -> 运行
# 前提：PythonGO 窗口开着, 实例表里 mirror1 在第一行且只勾了它
set -euo pipefail
cd "$(dirname "$0")/.."
G="python -X utf8 tools/gui.py"; P="PythonGO x64"; W="策略管理"; C="创建实例"
$G click 474 128 "$P"; sleep 2.5
$G click 65 128 "$P"; sleep 1.5
$G click 926 80 "$W"; $G key ctrl+a; $G type Fm; $G key enter; sleep 1
$G click 70 219 "$W"; sleep 0.4
$G click 221 80 "$W"; sleep 1.5
$G click 521 251 "提示"; sleep 3
$G dclick 70 219 "$W"; sleep 1.5
$G click 325 194 "$C"; $G type mirror1; sleep 0.3
$G click 329 251 "$C"; sleep 1.5
$G click 1174 23 "$W"; sleep 1
$G click 422 128 "$P"; sleep 3
