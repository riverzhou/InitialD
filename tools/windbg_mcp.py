"""Minimal MCP stdio client for WinDbg's DbgX.Mcp.Proxy."""
import json, subprocess, sys, os, time

PROXY = r"C:\Users\River\AppData\Local\Microsoft\WindowsApps\DbgX.Mcp.Proxy.exe"

class MCP:
    def __init__(self):
        self.p = subprocess.Popen([PROXY], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, bufsize=1)
        self.id = 0
        self._rpc("initialize", {"protocolVersion": "2024-11-05", "capabilities": {},
                                 "clientInfo": {"name": "dsh", "version": "1"}})
        self._notify("notifications/initialized", {})

    def _send(self, obj):
        self.p.stdin.write(json.dumps(obj) + "\n")
        self.p.stdin.flush()

    def _notify(self, method, params):
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _rpc(self, method, params, timeout=30):
        self.id += 1
        self._send({"jsonrpc": "2.0", "id": self.id, "method": method, "params": params})
        t0 = time.time()
        while time.time() - t0 < timeout:
            line = self.p.stdout.readline()
            if not line:
                break
            try:
                msg = json.loads(line)
            except Exception:
                continue
            if msg.get("id") == self.id:
                return msg
        return None

    def tools(self):
        return self._rpc("tools/list", {})

    def call(self, name, args, timeout=60):
        return self._rpc("tools/call", {"name": name, "arguments": args}, timeout)

if __name__ == "__main__":
    m = MCP()
    print(json.dumps(m.tools())[:1500])
    print(json.dumps(m.call("list_sessions", {}))[:800])
