#!/usr/bin/env bash
# G3 reactive driver: wait for the title screen, then advance with CROSS only.
#
# Why not a wall-clock schedule: the black stretch before the title varies with
# machine load (891 frames once, 5000+ another time), so a fixed schedule lands
# every press inside the movie. This watches the presented frame's nonblack
# count and presses only once the title is actually up.
#
# Why CROSS only, after one START: PAD_AUTOPRESS pulses CROSS *and* START, which
# opened and cancelled the "return to title?" dialog forever. One START to leave
# the title, then CROSS repeatedly, walks 新規作成 -> name entry -> confirm.
set -u
cd "$(dirname "$0")/.."
OUT=work/outs/frames_drive
LOG=work/run_drive.log
PAD=work/pad.txt
rm -rf "$OUT"; mkdir -p "$OUT"; rm -f "$PAD"

cat > /tmp/drv.bat <<'EOF'
@echo off
cd /d D:\GitHub\InitialD
set PS3_VFS_ROOT=D:\GitHub\InitialD\work\game
set GCM_CTX_PUTGET=1
set ID_LIVE_DRAW=1
set PAD_FILE=D:\GitHub\InitialD\work\pad.txt
set LD_FRAME_DUMP=D:\GitHub\InitialD\work\outs\frames_drive
set LD_FRAME_DUMP_EVERY=300
start /b "" port\build_rel\InitialD.exe work\eboot\EBOOT.elf > work\run_drive.log 2>&1
EOF
cmd //c "C:\Users\River\AppData\Local\Temp\drv.bat"

newest_nb() {
  python - "$OUT" <<'PY'
import glob, os, sys
from PIL import Image
fs = sorted(glob.glob(os.path.join(sys.argv[1], 'frame_*.ppm')))
if not fs: print(-1); raise SystemExit
try:
    im = Image.open(fs[-1]).convert('RGB')
    cols = im.getcolors(maxcolors=1<<24) or []
    print(sum(c for c,(r,g,b) in cols if (r,g,b)!=(0,0,0)))
except Exception:
    print(-1)
PY
}

started=0
for i in $(seq 1 70); do
  sleep 6
  nb=$(newest_nb)
  echo "[drive] t=$((i*6))s nonblack=$nb" >&2
  if [ "$started" = 0 ] && [ "$nb" -gt 600000 ]; then
    echo 0x0008 > "$PAD"; started=1
    echo "[drive] title up -> START" >&2
    sleep 10
    continue
  fi
  if [ "$started" = 1 ]; then
    echo 0x4000 > "$PAD"
    echo "[drive] CROSS" >&2
  fi
done
taskkill //IM InitialD.exe //F >/dev/null 2>&1 || true
echo "[drive] done"
