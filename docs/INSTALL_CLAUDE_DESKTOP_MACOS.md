# Install Fusion Studio MCP - Claude Desktop (macOS)

This connects Claude to Fusion Studio, so you can ask Claude to look at your comp, list nodes, and
build node trees for you.

**One check, two copy-pastes, one restart. About three minutes.** After that you never touch Terminal again unless
you want to update it.

Repository: <https://github.com/bigsbypuglise/fusion-studio-mcp>

## Before You Start

- **Fusion Studio** installed. Fusion Studio 21 is recommended; Fusion Studio 20 may work.
- Fusion **Studio**, not DaVinci Resolve. They are different apps, and this currently talks to
  standalone Fusion Studio.
- **Claude Desktop** installed and signed in.
- **Python 3.11 or newer.** macOS ships with Python 3.9, which is too old. Step 2 checks this for
  you and tells you what to do if it is missing.
- An internet connection.

## 1. Open Fusion and a Comp

Open Fusion Studio and open or create a composition. Leave it running.

The MCP talks to whatever comp is open. If nothing is open, there is nothing to talk to.

## 2. Check Your Python

Fusion Studio MCP needs **Python 3.11 or newer**. The `python3` built into macOS is 3.9, which is
too old, and the install will stop with a `requires-python` error if that is all you have.

Open Spotlight with Command-Space, type Terminal, and press Return. Paste this:

```bash
P=""; for c in python3.14 python3.13 python3.12 python3.11; do command -v $c >/dev/null 2>&1 && { P=$c; break; }; done; [ -n "$P" ] && echo "FOUND $($P --version)" || echo "NOT FOUND"
```

If you see `FOUND Python 3.11.x` or newer, go to step 3.

If you see `NOT FOUND`, install Python first:

1. Go to <https://www.python.org/downloads/macos/>.
2. Download the latest **macOS 64-bit universal2 installer** and run it. Accept the defaults.
3. Run the check above again. It should now print `FOUND`.

## 3. Install It - Paste #1

Paste this whole block:

```bash
P=""; for c in python3.14 python3.13 python3.12 python3.11; do command -v $c >/dev/null 2>&1 && { P=$c; break; }; done
if [ -z "$P" ]; then echo "STOP: Python 3.11+ not found. Do step 2 first."; else
cd ~ && rm -rf fusion-studio-mcp-main && curl -fsSL -o fusion-mcp.zip https://github.com/bigsbypuglise/fusion-studio-mcp/archive/refs/heads/main.zip && unzip -oq fusion-mcp.zip && rm -f fusion-mcp.zip && rm -rf ~/fusion-studio-mcp && mv ~/fusion-studio-mcp-main ~/fusion-studio-mcp && cd ~/fusion-studio-mcp && "$P" -m venv .venv && ./.venv/bin/python -m pip install -q --upgrade pip && ./.venv/bin/python -m pip install -q -e . && ./.venv/bin/python -c "from mcp.server.fastmcp import FastMCP" && echo "INSTALLED using $P"
fi
```

Wait for:

```text
INSTALLED using python3.12
```

The exact Python version in that line will match whatever step 2 found. The block also confirms the
MCP SDK imports correctly, so a broken install fails here instead of silently failing later when
Claude first tries to use it.

If macOS asks to install command-line developer tools, install them and run the block again.

This default install tracks the latest public `main` branch. Re-running paste #1 safely replaces the
old `~/fusion-studio-mcp` folder with the latest public version.

If you prefer a pinned stable release, replace the ZIP URL in the block above with a tag URL such as:

```text
https://github.com/bigsbypuglise/fusion-studio-mcp/archive/refs/tags/v0.1.1.zip
```

For a tagged ZIP, the extracted folder name changes. For `v0.1.1`, replace
`fusion-studio-mcp-main` in paste #1 with `fusion-studio-mcp-0.1.1`.

Note: tags up to and including `v0.1.1` do not pin the MCP SDK version, so they install a broken
server (see the troubleshooting table). Until a newer tag exists, use the default `main` block above.

## 4. Connect It to Claude - Paste #2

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

## 5. Restart Claude Desktop

Quit Claude Desktop completely using Command-Q, then reopen it.

This matters. Closing the window is not enough.

## 6. Try It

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
| Python or virtual-environment failure | Python 3.11+ is **required**, not just recommended. Re-run the step 2 check. macOS's built-in `python3` is 3.9 and fails with a `requires-python` error. |
| `The MCP Python SDK is not installed` | Misleading message. The SDK is installed, but resolved to version 2.x, which removed `mcp.server.fastmcp`. Re-run paste #1 to get the pinned version, or run `~/fusion-studio-mcp/.venv/bin/python -m pip install "mcp<2"`. |
| `INSTALLED` never appears | Scroll up in Terminal for the first error. A `STOP:` line means step 2 was skipped. |
| Invalid existing Claude configuration | Paste #2 stops without changing invalid JSON. Fix or move `~/Library/Application Support/Claude/claude_desktop_config.json`, then run paste #2 again. |
| Claude Desktop was not fully restarted | Use Command-Q, then reopen Claude Desktop. |
| Resolve vs Fusion Studio confusion | This currently targets standalone Fusion Studio. DaVinci Resolve uses different app integration paths. |

## Updating Later

Run paste #1 again. It replaces `~/fusion-studio-mcp` with the latest public `main` version, then
reinstalls the local Python package.

If you want to stay on a stable tagged release instead, use a tag ZIP URL as described in step 2.
