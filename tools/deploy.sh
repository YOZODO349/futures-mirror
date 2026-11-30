#!/usr/bin/env bash
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
for app in InfiniTrader_SimulationX64; do
  dest="$APPDATA/$app/pyStrategy/self_strategy"
  [ -d "$dest" ] || { echo "跳过 $app（未安装）"; continue; }
  cp "$root"/probe/*.py "$root"/strategy/*.py "$dest"/
  echo "已部署到 $dest:"; ls "$dest"
done
