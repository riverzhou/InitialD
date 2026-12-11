"""Minimal GDB Remote Serial Protocol client for RPCS3's GDB server.

Usage examples (RPCS3 must be running with the game booted):
  python tools/rpcs3_gdb.py read 0x4B19EC
  python tools/rpcs3_gdb.py bp 0x4B19EC
"""
import socket, struct, sys, time

HOST, PORT = '127.0.0.1', 2345

class RSP:
    def __init__(self, timeout=10):
        self.s = socket.create_connection((HOST, PORT), timeout=timeout)
        self.s.settimeout(timeout)
        self.buf = b''

    def _recv_packet(self):
        while True:
            c = self.s.recv(1)
            if not c:
                raise EOFError('closed')
            if c == b'$':
                data = b''
                while True:
                    ch = self.s.recv(1)
                    if ch == b'#':
                        break
                    data += ch
                self.s.recv(2)          # checksum
                self.s.sendall(b'+')
                return data.decode('latin1')

    def cmd(self, payload):
        body = payload.encode()
        chk = sum(body) & 0xff
        self.s.sendall(b'$' + body + b'#' + f'{chk:02x}'.encode())
        return self._recv_packet()

    def read_mem(self, addr, n):
        out = b''
        while n > 0:
            r = self.cmd(f'm{addr:x},{n:x}')
            if r.startswith('E'):
                raise RuntimeError(r)
            out += bytes.fromhex(r)
            addr += len(out); n -= len(out)
        return out

    def regs(self):
        r = self.cmd('g')
        return bytes.fromhex(r)

if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'read'
    addr = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0
    g = RSP()
    if mode == 'read':
        n = int(sys.argv[3]) if len(sys.argv) > 3 else 16
        print(g.read_mem(addr, n).hex())
    elif mode == 'regs':
        print(g.regs().hex())
    elif mode == 'bp':
        print(g.cmd(f'Z0,{addr:x},4'))
