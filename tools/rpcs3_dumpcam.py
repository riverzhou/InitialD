"""Read-only dump of the camera object region from RPCS3's GDB server.

Connects once (the server is one-shot), reads guest memory around the camera
object (default 0x100D2640, 0x140 bytes) and the look-at buffers, prints the
floats.  No breakpoints -> minimal risk of disturbing the emulator.

Usage: python tools/rpcs3_dumpcam.py [base]
"""
import sys, struct
sys.path.insert(0, r'D:\GitHub\InitialD\tools')
from rpcs3_gdb import RSP

base = int(sys.argv[1], 16) if len(sys.argv) > 1 else 0x100D2640
g = RSP(timeout=20)
data = g.read_mem(base, 0x140)
fl = struct.unpack('>%df' % (len(data)//4), data)
for off in range(0, 0x140, 0x10):
    print('+%03X: %s' % (off, ' '.join('%.4f' % fl[i//4] for i in range(off, off+16, 4))))
print('VEC a2(0x100D26B8):', struct.unpack('>3f', g.read_mem(0x100D26B8, 12)))
print('VEC a3(0x100D26C4):', struct.unpack('>3f', g.read_mem(0x100D26C4, 12)))
