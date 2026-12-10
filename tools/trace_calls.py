#!/usr/bin/env python3
"""trace_calls.py -- 追"谁在问输入"：按目标地址过滤的 guest 间接调用追踪。

背景：输入管理器 vtable 槽 9（code 0x000D6FEC）就是"取当前按键 mask"的方法，
而管理器自己缓存的 +0x130..+0x140 全无读者（见 work/ida/a1/FINDINGS 与
docs/FINDINGS.md 第 182 轮）。所以"比赛/确认框里方向无效"只可能是：

  A. 那两个界面根本没调 0x0D6FEC（没人问）；
  B. 调了，但按 mask 做的动作映射被门挡住。

这个探针把 0x0D6FEC 的每一次间接调用连同返回地址与 guest 调用者打出来：
  - lr=0x000D5108 的行是管理器自己的每帧 poll（正常，可忽略）；
  - 其余行就是真正的消费者，from= 给出它的函数地址。

用法：
    python tools/trace_calls.py menu            # 到菜单界面，按住左 8 秒
    python tools/trace_calls.py race            # 一路开到比赛，按住左 8 秒
    python tools/trace_calls.py menu 0xD6FEC    # 换目标地址

输出：work/trace_<screen>.log（原始日志）+ 终端里的按调用者汇总。
"""
import glob
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g

ROOT = g.ROOT
LOGNAME = 'trace_%s.log'


def start(screen, target, after):
    log = os.path.join(ROOT, 'work', LOGNAME % screen)
    bat = os.path.join(os.environ.get('TEMP', '.'), 'tracecall.bat')
    exe = os.path.join(ROOT, 'port', 'build_rel', 'InitialD.exe')
    lines = [
        '@echo off',
        'cd /d ' + ROOT,
        'set PS3_VFS_ROOT=' + os.path.join(ROOT, 'work', 'game_jp'),
        'set GO_JP=1',
        'set ID_LIVE_DRAW=1',
        'set GCM_CTX_PUTGET=1',
        'set ID_SKIP_OPENING=1',
        'set PAD_FILE=' + g.PAD,
        'set ID_KB_TYPE=ID',
        'set PS3_OSK_SEED=ID',
        'set OSK_AUTO_CONFIRM_MS=2500',
        'set PAD_RATE=2',
        'set PS3_HLE_TOP=10',
        'set PS3_CALLTRACE=400000',
        'set PS3_CALLTRACE_TO=' + target,
        'set PS3_CALLTRACE_AFTER=' + str(after),
        'start /b "" "' + exe + '" work' + os.sep + 'eboot_jp' + os.sep + 'EBOOT.elf'
        ' > "' + log + '" 2>&1',
    ]
    with open(bat, 'w') as f:
        f.write('\n'.join(lines) + '\n')
    try:
        os.remove(log)
    except OSError:
        pass
    subprocess.run(['cmd', '/c', bat], check=False)
    return log


def reach(screen, budget):
    """把游戏开到 menu / race，返回 True。逻辑抄 g3_drive.main 的最小版。"""
    t0 = time.time()
    raced = False
    base_course = 0
    last = None
    while time.time() - t0 < budget:
        time.sleep(1.0)
        if not raced:
            try:
                with open(g.LOG, 'r', errors='replace') as lf:
                    cnt = lf.read().count('COURSE_DATA.ini')
                if time.time() - t0 < 20:
                    base_course = cnt
                elif cnt > base_course:
                    raced = True
                    print('[trace] race load seen in log', flush=True)
            except Exception:
                pass
        f = g.snapshot('tc')
        kind = 'other'
        if f:
            try:
                kind, _, _ = g.classify(f)
            except Exception:
                pass
            if kind != last:
                print('[trace] t=%3ds %s' % (time.time() - t0, kind), flush=True)
                last = kind
            if kind == 'race':
                raced = True
        if screen == 'menu':
            if kind in ('menu', 'loadlist', 'nameentry', 'confirm'):
                print('[trace] reached %s at t=%ds' % (kind, time.time() - t0), flush=True)
                return True
            if kind == 'title':
                g.press(g.START)
            elif kind in ('disclaimer', 'other'):
                g.press(g.CIRCLE)
        else:
            if raced:
                print('[trace] in race at t=%ds' % (time.time() - t0), flush=True)
                return True
            if kind == 'title':
                g.press(g.START)
            elif kind in ('menu', 'loadlist', 'confirm', 'nameentry', 'results', 'disclaimer', 'other'):
                g.press(g.CIRCLE)
    return False


def summarize(screen, target):
    path = os.path.join(ROOT, 'work', LOGNAME % screen)
    pat = re.compile(r'\[CALL\] -> 0x([0-9A-F]+) r3=0x([0-9A-F]+) r4=0x([0-9A-F]+) '
                     r'r5=(-?\d+) lr=0x([0-9A-F]+) from=(\S+) tid=(\d+)')
    groups = {}
    total = 0
    for line in open(path, encoding='utf-8', errors='replace'):
        m = pat.search(line)
        if not m:
            continue
        total += 1
        if int(m.group(1), 16) != int(target, 16):
            continue
        key = (m.group(5), m.group(6))
        groups[key] = groups.get(key, 0) + 1
    print('== %s: %d [CALL] lines, %d distinct (lr, caller) for target %s =='
          % (screen, total, len(groups), target), flush=True)
    for (lr, frm), n in sorted(groups.items(), key=lambda kv: -kv[1]):
        tag = '  <- manager poll' if lr.upper() == '000D5108' else '  <== CONSUMER'
        print('  lr=0x%s %-24s x%-6d%s' % (lr, frm, n, tag), flush=True)
    cons = [(k, v) for k, v in groups.items() if k[0].upper() != '000D5108']
    print('  consumers (non-poll): %d' % len(cons), flush=True)


def main():
    screen = (sys.argv[1] if len(sys.argv) > 1 else 'menu').lower()
    target = sys.argv[2] if len(sys.argv) > 2 else '0xD6FEC'
    # 开机分析不要被抓，等进了目标界面再让 after 生效：先给一个很大的 after，
    # 到达之后再改不了，所以按"开机预计秒数"给：菜单约 30 s，比赛约 150 s。
    after = 0
    budget = 200 if screen == 'menu' else 420
    log = start(screen, target, after)
    print('[trace] logging to %s' % log, flush=True)
    ok = False
    try:
        ok = reach(screen, budget)
        if ok:
            # 按住左（十字键 + 左摇杆一起给），让消费者有机会被调用
            g.pad(g.LEFT, 400, (0, 128), settle=0.0, release=False)
            print('[trace] holding LEFT for 8 s', flush=True)
            time.sleep(8.0)
            g.pad(0, 40, (128, 128))
            time.sleep(0.5)
    finally:
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'],
                       capture_output=True, check=False)
        time.sleep(1.0)
    if ok:
        summarize(screen, target)
    else:
        print('[trace] never reached %s; log kept at %s' % (screen, log), flush=True)


if __name__ == '__main__':
    main()
