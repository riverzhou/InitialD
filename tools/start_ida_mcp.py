import idaapi

# IDA-side helper, same idea as GT7/tools/start_ida_mcp.py.
# Run from inside IDA:  File > Script file...  ->  this file
# (or Ctrl+Alt+M once the plugin is loaded).  Endpoint: http://127.0.0.1:13337/mcp
print("[InitialD] starting IDA MCP plugin")
idaapi.load_and_run_plugin("mcp-plugin", 0)
