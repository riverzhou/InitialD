#!/usr/bin/env python3
"""check_audio.py -- 一次短跑，回答"音频到底有没有数据"。

用法：python tools/check_audio.py [秒数] [起始秒数]
  默认 90 秒，从开机开始跑；到点前先抓几次窗口（可选），然后 taskkill。

落盘证据：
  work/run_audio_chk.log      完整日志（stdout+stderr 合流）
  work/shots/aud_*.png        若干窗口截图（有声/无声都能看画面是否正常）

判据（脚本自己打印）：
  q=2 收到的音频周期事件数   —— 修好 cellAudioSetNotifyEventQueue 后应当 ≈187/s
  环缓冲非零块数             —— AUDIO_PEAK 的 [audio-ring] 行里 '#' 的个数
  混音峰值                   —— [audio-peak] 行里 peak= 的最大值
"""
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOG = os.path.join(ROOT, 'work', 'run_audio_chk.log')


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 90
    bat = os.path.join(os.environ.get('TEMP', '.'), 'audchk.bat')
    exe = os.path.join(ROOT, 'port', 'build_rel', 'InitialD.exe')
    lines = [
        '@echo off',
        'cd /d ' + ROOT,
        'set PS3_VFS_ROOT=' + os.path.join(ROOT, 'work', 'game_jp'),
        'set ID_LIVE_DRAW=1',
        'set GCM_CTX_PUTGET=1',
        'set ID_SKIP_OPENING=1',
        'set ID_KB_TYPE=ID',
        'set PS3_OSK_SEED=ID',
        'set AUDIO_PEAK=1',
        'set AUDIO_IGNORE_DEVICE=' + os.environ.get('AUDIO_IGNORE_DEVICE', ''),
        'set AUDIO_GAIN=' + os.environ.get('AUDIO_GAIN', ''),
        'set AUDIO_LFE=' + os.environ.get('AUDIO_LFE', ''),
        'set AUDIO_WAV=' + os.path.join(ROOT, 'work', 'audio_chk.f32'),
        'set AUDIO_RAW=' + os.path.join(ROOT, 'work', 'audio_raw.f32'),
        'set AUDIO_RATE=1',
        'set PS3_EVT_RECV=all',
        'set PAD_FILE=' + os.path.join(ROOT, 'work', 'pad.txt'),
        'start /b "" "' + exe + '" work' + os.sep + 'eboot_jp' + os.sep + 'EBOOT.elf'
        ' > "' + LOG + '" 2>&1',
    ]
    with open(bat, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    try:
        os.remove(LOG)
    except OSError:
        pass
    open(os.path.join(ROOT, 'work', 'pad.txt'), 'w').write('0x0000 40 128 128\n')
    try:
        os.remove(os.path.join(ROOT, 'work', 'audio_chk.f32'))
    except OSError:
        pass
    subprocess.run(['cmd', '/c', bat], check=False)
    # 按 START 进标题、按 ○ 进菜单：标题曲和菜单曲是最稳的"应该有声"场景。
    time.sleep(min(40, secs // 2))
    pad = os.path.join(ROOT, 'work', 'pad.txt')
    for mask, gap in ((0x0008, 4.0), (0x2000, 3.0), (0x2000, 3.0)):
        with open(pad, 'w') as _p:
            _p.write('0x%04X 40 128 128' % mask + chr(10))
        time.sleep(gap)
        with open(pad, 'w') as _p:
            _p.write('0x0000 40 128 128' + chr(10))
        time.sleep(1.0)
    time.sleep(max(0, secs - min(40, secs // 2) - 12))
    subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'], capture_output=True, check=False)
    time.sleep(1.0)
    report()


def report():
    text = open(LOG, encoding='utf-8', errors='replace').read()
    q2 = len(re.findall(r'event_queue_receive\(q=2', text))
    q2ret = len(re.findall(r'q=2 receive RETURNED', text))
    q1ret = len(re.findall(r'q=1 receive RETURNED', text))
    peaks = [float(x) for x in re.findall(r'peak=([0-9.]+)', text)]
    rings = re.findall(r'ring=\[([#.]*)\]', text)
    best = max(rings, key=lambda r: r.count('#')) if rings else ''
    print('== audio check ==')
    print('  q=2 receive attempts (timeouts count too): %d' % q2)
    print('  q=2 events actually delivered             : %d   <-- 修好后应随运行时长增长' % q2ret)
    print('  q=1 events delivered (lgFF, wrong queue)  : %d   <-- 修好后应停在早期少量' % q1ret)
    print('  mix peak: n=%d max=%.4f' % (len(peaks), max(peaks) if peaks else 0.0))
    print('  best ring map: [%s]  (# = 有数据的 block)' % best)
    for line in text.splitlines():
        if 'SetNotifyEventQueue' in line or 'mixer' in line.lower():
            print('  LOG: ' + line.strip())
    wav = os.path.join(ROOT, 'work', 'audio_chk.f32')
    try:
        import struct
        raw = open(wav, 'rb').read()
        n = len(raw) // 4
        vals = struct.unpack('<%df' % n, raw)
        nz = sum(1 for v in vals if v != 0.0)
        peak = max((abs(v) for v in vals), default=0.0)
        print('  WAV: %d samples (%.1f s), non-zero %d (%.1f%%), peak %.4f'
              % (n, n / 2 / 48000.0, nz, 100.0 * nz / n if n else 0.0, peak))
    except Exception as exc:
        print('  WAV: unreadable: %s' % exc)
    print('  log: %s' % LOG)


if __name__ == '__main__':
    main()
