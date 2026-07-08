# MCP servers — optional, not required

This bare-metal Mach-O workflow needs **no MCP server**. The built-in `Bash`/`Read`/`Write`/`Edit`
tools plus `codesign`/`otool`/`lldb`/`nm`/`dyld_info` already do everything, so `.mcp.json` ships
with an empty `mcpServers` (nothing to start, nothing to break).

If you later want one, copy a block below into `.mcp.json` under `mcpServers`. These require Node
(`npx`) to be installed; Claude Code launches them on start, so only add what you'll use.

## Fetch — pull docs (e.g. the ARM ARM, Mach-O headers) into context
```json
{
  "mcpServers": {
    "fetch": { "command": "npx", "args": ["-y", "@modelcontextprotocol/server-fetch"] }
  }
}
```

## Filesystem — expose a specific extra directory (the project is already reachable)
```json
{
  "mcpServers": {
    "fs-refs": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/path/to/reference/headers"]
    }
  }
}
```

## Manage servers without editing JSON
- `claude mcp add <name> -- <command> [args…]`  (add a server)
- `claude mcp list` / `claude mcp remove <name>`
- In-session: `/mcp` shows status and lets you authenticate.

Tip: a small local MCP server wrapping `otool`/`codesign`/`inspect_sig.py` as tools could be handy,
but it duplicates what Bash already does here — skip it unless you want structured JSON output.
