#!/usr/bin/env python3
"""trace_calls.py -- 追"谁在问输入"：按目标地址过滤的 guest 间接调用追踪。

背景（docs/FINDINGS.md 第 182 轮）：输入管理器 vtable 槽 9（code 0x000D6FEC）是
唯一"取当前按键 mask"的入口，而管理器缓存的 +0x130..+0x140 **没有任何读者**。
所以"比赛/确认框里方向无效"只可能是：

  A. 那两个界面根本没调 0x0D6FEC（没人问）；
  B. 调了，但按 mask 做的动作映射被门挡住（sub_D642C 的 this+0x191 / [0xED48F4]）。

这个探针把 0x0D6FEC 的每一次间接调用连同返回地址与 guest 调用者打出来：
  - lr=0x000D5108 的行是管理器自己的每帧 poll（正常，可忽略）；
  - 其余行就是真正的消费者，from= 给出它的函数地址。

用法：
    python tools/trace_calls.py menu            # 到菜单，按住左 8 秒
    python tools/trace_calls.py race            # 一路开到比赛，按住左 8 秒
    python tools/trace_calls.py menu 0xD6FEC    # 换目标地址

输出：work/trace_<screen>.log + 终端里的按调用者汇总。
"""
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import g3_drive as g

ROOT = g.ROOT


def reach(screen, budget):
    """把游戏开到 menu / race。逻辑与 flicker3/g3_drive 同一套判据。"""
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
            elif kind in ('menu', 'loadlist', 'confirm', 'nameentry',
                          'results', 'disclaimer', 'other'):
                g.press(g.CIRCLE)
    return False


def summarize(screen, target):
    path = os.path.join(ROOT, 'work', 'trace_%s.log' % screen)
    pat = re.compile(r'\[CALL\] -> 0x([0-9A-F]+) .*?lr=0x([0-9A-F]+) from=(\S+) tid=(\d+)')
    groups = {}
    total = 0
    try:
        lines = open(path, encoding='utf-8', errors='replace')
    except OSError:
        print('[trace] no log at %s' % path, flush=True)
        return
    for line in lines:
        m = pat.search(line)
        if not m:
            continue
        total += 1
        if int(m.group(1), 16) != int(target, 16):
            continue
        key = (m.group(2), m.group(3))
        groups[key] = groups.get(key, 0) + 1
    print('== %s: %d [CALL] lines, %d distinct (lr, caller) for target %s =='
          % (screen, total, len(groups), target), flush=True)
    for (lr, frm), n in sorted(groups.items(), key=lambda kv: -kv[1]):
        tag = '  <- manager poll (ignore)' if lr.upper() == '000D5108' else '  <== CONSUMER'
        print('  lr=0x%s %-26s x%-6d%s' % (lr, frm, n, tag), flush=True)
    cons = [(k, v) for k, v in groups.items() if k[0].upper() != '000D5108']
    print('  consumers (non-poll): %d' % len(cons), flush=True)


def main():
    screen = (sys.argv[1] if len(sys.argv) > 1 else 'menu').lower()
    target = sys.argv[2] if len(sys.argv) > 2 else '0xD6FEC'
    os.environ['PS3_CALLTRACE'] = '400000'
    os.environ['PS3_CALLTRACE_TO'] = target
    os.environ['PS3_CALLTRACE_AFTER'] = '0'
    os.environ.setdefault('ID_SKIP_OPENING', '1')

    # g3_drive.start_game() 把日志写到 work/run_drive.log，先清掉旧的
    try:
        os.remove(g.LOG)
    except OSError:
        pass
    os.makedirs(g.OUT, exist_ok=True)
    os.makedirs(g.SHOTS, exist_ok=True)
    open(g.GATE, 'w').close()
    g.start_game()
    ok = False
    try:
        budget = 200 if screen == 'menu' else 420
        ok = reach(screen, budget)
        if ok:
            g.pad(g.LEFT, 400, (0, 128), settle=0.0, release=False)
            print('[trace] holding LEFT for 8 s', flush=True)
            time.sleep(8.0)
            g.pad(0, 40, (128, 128))
            time.sleep(0.5)
    finally:
        subprocess.run(['taskkill', '/IM', 'InitialD.exe', '/F'],
                       capture_output=True, check=False)
        time.sleep(1.0)
        try:
            os.remove(g.GATE)
        except OSError:
            pass
    if ok:
        os.replace(g.LOG, os.path.join(ROOT, 'work', 'trace_%s.log' % screen))
        summarize(screen, target)
    else:
        print('[trace] never reached %s (log left at %s)' % (screen, g.LOG), flush=True)


if __name__ == '__main__':
    main()
