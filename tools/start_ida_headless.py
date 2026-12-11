"""Headless (idat.exe -A -S) launcher for the IDA MCP plugin.

The plugin runs its HTTP server in a daemon thread; a plain -S script returns
and the batch process exits, killing the server.  Wait for auto-analysis,
start the plugin, then keep the main thread alive so the process (and the
server) persist.  Usage:
  idat.exe -A -S"tools\start_ida_headless.py" work\eboot_jp\EBOOT.elf
"""
import time
import idaapi

print("[INITIALD] headless: waiting for auto-analysis")
idaapi.auto_wait()
print("[INITIALD] headless: starting MCP plugin")
idaapi.load_and_run_plugin("mcp-plugin", 0)
print("[INITIALD] headless: MCP plugin loaded, staying alive on 127.0.0.1:13337")
while True:
    time.sleep(1)
