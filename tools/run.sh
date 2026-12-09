#!/usr/bin/env bash
# run.sh -- one measured run of the port.  Usage:
#     tools/run.sh <seconds> <logname> [VAR=value ...]
# Example:
#     tools/run.sh 75 jp_base ID_WATCHDOG=5 PS3_FSTRACE=1
#
# Everything is a normal environment variable, so the exe inherits it from bash.
# The process is always killed at the end: a leftover InitialD.exe holds a
# 60 fps D3D12 window and makes the next measurement meaningless.
set -u
cd "$(dirname "$0")/.."

SECS=${1:?usage: run.sh <seconds> <logname> [VAR=value ...]}
NAME=${2:?usage: run.sh <seconds> <logname> [VAR=value ...]}
shift 2

# EXE / ELF / GAME_DIR can be overridden to run the ASIA (BLAS50053) A/B build.
EXE=${EXE:-./port/build_rel/InitialD.exe}
ELF=${ELF:-work/eboot_jp/EBOOT.elf}
export PS3_VFS_ROOT="${GAME_DIR:-D:\GitHub\InitialD\work\game_jp}"
export GCM_CTX_PUTGET=1
export ID_LIVE_DRAW=1
for kv in "$@"; do export "$kv"; done

LOG="work/run_${NAME}.log"
taskkill //IM InitialD.exe //F >/dev/null 2>&1
sleep 1
rm -f "$LOG"
"$EXE" "$ELF" > "$LOG" 2>&1 &
PID=$!
sleep "$SECS"
taskkill //IM InitialD.exe //F >/dev/null 2>&1
wait $PID 2>/dev/null
echo "---- $(date +%H:%M:%S) ${NAME}: ${SECS}s -> ${LOG} ($(wc -l < "$LOG") lines)"
