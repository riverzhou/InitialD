"""Break at the look-at (guest 0x4B19EC) in RPCS3's GDB server and dump the
guest arguments (r3..r6) plus the vectors they point to, for the first N hits.

Usage: python tools/rpcs3_lookat.py [addr] [hits]
"""
import sys, time
sys.path.insert(0, r'D:\GitHub\InitialD\tools')
from rpcs3_gdb import RSP

ADDR = int(sys.argv[1], 16) if len(sys.argv) > 1 else 0x4B19EC
HITS = int(sys.argv[2]) if len(sys.argv) > 2 else 5

def regs(g):
    h = g.cmd('g')
    vals = []
    for i in range(71):
        if i in (65, 69, 70):
            vals.append(None)   # 'x' placeholders
        else:
            vals.append(h[i*16:(i+1)*16])
    return vals

def u64(v):
    if not v: return 0
    try: return int(v, 16)
    except Exception: return 0

def mem_floats(g, addr, n=3):
    try:
        b = g.read_mem(addr, 4*n)
        import struct
        return struct.unpack('>%df' % n, b)
    except Exception as e:
        return None

def main():
    g = RSP(timeout=20)
    print('bp:', g.cmd(f'Z0,{ADDR:x},4'))
    for hit in range(HITS):
        g.s.settimeout(30)
        body = b'c'; g.s.sendall(b'$' + body + b'#' + f'{sum(body)&0xff:02x}'.encode())
        try:
            sr = g._recv_packet()
        except Exception as e:
            print('hit', hit, 'no stop:', e); break
        r = regs(g)
        pc = u64(r[64]); a1 = u64(r[3]); a2 = u64(r[4]); a3 = u64(r[5]); a4 = u64(r[6])
        print('hit %d pc=0x%08X a1=0x%08X a2=0x%08X a3=0x%08X a4=0x%08X' % (hit, pc, a1, a2, a3, a4))
        for name, p in (('a2', a2), ('a3', a3), ('a4', a4)):
            if 0x800000 <= p < 0x14000000:
                v = mem_floats(g, p)
                if v: print('   %s @0x%08X = (%.4f, %.4f, %.4f)' % (name, p, *v))
        sys.stdout.flush()
    try: g.cmd(f'z0,{ADDR:x},4')
    except Exception: pass
    try: g.cmd('D')
    except Exception: pass

main()
