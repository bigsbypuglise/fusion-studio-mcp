# Install Fusion Studio MCP - Claude Desktop (macOS)

This connects Claude to Fusion Studio, so you can ask Claude to look at your comp, list nodes, and
build node trees for you.

**Two copy-pastes, one restart. About two minutes.** After that you never touch Terminal again unless
you want to update it.

Repository: <https://github.com/bigsbypuglise/fusion-studio-mcp>

## Before You Start

- **Fusion Studio** installed. Fusion Studio 21 is recommended; Fusion Studio 20 may work.
- Fusion **Studio**, not DaVinci Resolve. They are different apps, and this currently talks to
  standalone Fusion Studio.
- **Claude Desktop** installed and signed in.
- An internet connection.

## 1. Open Fusion and a Comp

Open Fusion Studio and open or create a composition. Leave it running.

The MCP talks to whatever comp is open. If nothing is open, there is nothing to talk to.

## 2. Install It - Paste #1

Open Spotlight with Command-Space, type Terminal, and press Return.

Paste this whole block:

```bash
cd ~ && rm -rf fusion-studio-mcp-main && curl -fsSL -o fusion-mcp.zip https://github.com/bigsbypuglise/fusion-studio-mcp/archive/refs/heads/main.zip && unzip -oq fusion-mcp.zip && rm -f fusion-mcp.zip && rm -rf ~/fusion-studio-mcp && mv ~/fusion-studio-mcp-main ~/fusion-studio-mcp && cd ~/fusion-studio-mcp && python3 -m venv .venv && ./.venv/bin/python -m pip install -q --upgrade pip && ./.venv/bin/python -m pip install -q -e . && echo "INSTALLED"
```

Wait for:

```text
INSTALLED
```

If macOS asks to install command-line developer tools, install them and run the block again.

This default install tracks the latest public `main` branch. Re-running paste #1 safely replaces the
old `~/fusion-studio-mcp` folder with the latest public version.

If you prefer a pinned stable release, replace the ZIP URL with a tag URL such as:

```text
https://github.com/bigsbypuglise/fusion-studio-mcp/archive/refs/tags/v0.1.1.zip
```

For a tagged ZIP, the extracted folder name changes. For `v0.1.1`, replace
`fusion-studio-mcp-main` in paste #1 with `fusion-studio-mcp-0.1.1`.

## 3. Connect It to Claude - Paste #2

Paste this whole block:

```bash
~/fusion-studio-mcp/.venv/bin/python - <<'EOF'
import json
import pathlib
import sys

home = pathlib.Path.home()
repo = home / "fusion-studio-mcp"
config_path = home / "Library/Application Support/Claude/claude_desktop_config.json"
fusion_lib = pathlib.Path("/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries")

config_path.parent.mkdir(parents=True, exist_ok=True)

if config_path.exists():
    raw = config_path.read_text()
    try:
        cfg = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError as exc:
        print(f"Claude config is not valid JSON: {config_path}", file=sys.stderr)
        print(f"Fix or move that file, then run this paste again. Nothing was changed. {exc}", file=sys.stderr)
        raise SystemExit(1)
else:
    cfg = {}

if not isinstance(cfg, dict):
    print(f"Claude config root must be a JSON object: {config_path}", file=sys.stderr)
    raise SystemExit(1)

servers = cfg.setdefault("mcpServers", {})
if not isinstance(servers, dict):
    print('Claude config field "mcpServers" must be a JSON object. Nothing was changed.', file=sys.stderr)
    raise SystemExit(1)

servers["fusion-studio"] = {
    "command": str(repo / ".venv/bin/python"),
    "args": ["-m", "fusion_mcp.server"],
    "env": {
        "PYTHONPATH": f"{fusion_lib}:{repo / 'src'}"
    },
}

tmp_path = config_path.with_suffix(".json.tmp")
tmp_path.write_text(json.dumps(cfg, indent=2) + "\n")
json.loads(tmp_path.read_text())
tmp_path.replace(config_path)

print("CONNECTED ->", config_path)
EOF
```

Wait for:

```text
CONNECTED
```

Then close Terminal.

This script merges the `fusion-studio` entry into Claude Desktop's existing `mcpServers` object. It
preserves other Claude settings and other MCP servers. If your existing Claude config is invalid
JSON, it stops without changing the file.

## 4. Restart Claude Desktop

Quit Claude Desktop completely using Command-Q, then reopen it.

This matters. Closing the window is not enough.

## 5. Try It

With Fusion Studio running and a comp open, ask Claude:

```text
Check the Fusion Studio connection and tell me the name of the active composition.
```

Then:

```text
List all the nodes in the active Fusion composition. Don't change anything.
```

Then:

```text
Create a Background connected to a Transform and a Blur. Lay the nodes out neatly and don't touch anything else.
```

The first tool call may ask for permission. Allow it if you want Claude Desktop to use the Fusion
Studio MCP server.

## Every Time After This

1. Open Fusion Studio.
2. Open a comp.
3. Open Claude Desktop.

## Troubleshooting

| Problem | What To Try |
| --- | --- |
| Claude has no Fusion tools | Quit Claude Desktop with Command-Q and reopen it. Make sure paste #2 printed `CONNECTED`. |
| No composition open | Open or create a Fusion Studio comp. The MCP needs an active comp. |
| Fusion connection failure | Make sure standalone Fusion Studio is open, not DaVinci Resolve, and the comp is active. |
| Install block errors | If macOS asks for command-line developer tools, install them and run paste #1 again. |
| macOS permission prompts | Allow Terminal, Claude Desktop, and Fusion Studio to communicate locally if macOS asks. |
| Python or virtual-environment failure | Run `python3 --version`. Python 3.11 or newer is recommended. |
| Invalid existing Claude configuration | Paste #2 stops without changing invalid JSON. Fix or move `~/Library/Application Support/Claude/claude_desktop_config.json`, then run paste #2 again. |
| Claude Desktop was not fully restarted | Use Command-Q, then reopen Claude Desktop. |
| Resolve vs Fusion Studio confusion | This currently targets standalone Fusion Studio. DaVinci Resolve uses different app integration paths. |

## Updating Later

Run paste #1 again. It replaces `~/fusion-studio-mcp` with the latest public `main` version, then
reinstalls the local Python package.

If you want to stay on a stable tagged release instead, use a tag ZIP URL as described in step 2.
