# fusion-studio-mcp — Windows Install Guide

This guide walks through installing and validating `fusion-studio-mcp` on Windows, including fixes for a few Windows-specific issues not yet covered in the main README.

## Prerequisites

- **Blackmagic Fusion Studio** installed and able to run standalone.
- **Git** for Windows.
- **Python 3.12**, matching Fusion Studio's bundled Python version. This matters more than it sounds — see the troubleshooting note in Step 5. If you use [`uv`](https://docs.astral.sh/uv/) for Python management, you can get a compatible interpreter with:
  ```powershell
  uv python install 3.12
  uv python find 3.12
  ```
  Otherwise, install CPython 3.12 (64-bit) from python.org and note its path.
- A PowerShell window with permission to run local scripts (see Step 2).
- Administrator access for one step (Step 4) — copying a file into `C:\Program Files`.

## Step 1 — Clone the repository

```powershell
cd C:\Path\To\Your\Projects
git clone https://github.com/bigsbypuglise/fusion-studio-mcp.git
cd fusion-studio-mcp
git checkout v0.1.1
```

Verify you got a real, correct clone before continuing:

```powershell
git status
git remote -v
git rev-parse HEAD
```

## Step 2 — Run the setup script

PowerShell blocks local scripts by default. Allow it for the current session, then run setup:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
.\scripts\setup_local.ps1 -Python "C:\Path\To\python3.12\python.exe"
```

This creates a `.venv` and installs the package with dev dependencies (`pytest`, `ruff`).

**Note:** `Set-ExecutionPolicy -Scope Process` only applies to the current PowerShell window. If you open a new window later, re-run it before running any `.ps1` script.

## Step 3 — Run the test suite

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check src tests scripts
```

You should see all tests pass except possibly one pre-existing, harmless failure: a test that hardcodes a POSIX-style path (`/tmp/...`) and fails a string-equality check on Windows because `pathlib` normalizes separators to backslashes. The underlying logic being tested is unaffected — this is a test bug, not a functional one.

## Step 4 — Fix Fusion's scripting module for Windows

This is the step most likely to trip you up, and it isn't yet documented in the main README. Find your Fusion install folder (commonly `C:\Program Files\Blackmagic Design\Fusion 21`, adjust for your version) and check what's inside:

```powershell
Get-ChildItem "C:\Program Files\Blackmagic Design\Fusion 21" -Filter "fusionscript*"
```

You'll find `fusionscript.dll`. Python on Windows only loads `.pyd` files as importable extension modules — a `.dll` on `PYTHONPATH` is silently ignored. Open PowerShell **as Administrator** (needed to write into `Program Files`) and copy it, keeping the copy in the *same* folder as the original:

```powershell
Copy-Item "C:\Program Files\Blackmagic Design\Fusion 21\fusionscript.dll" "C:\Program Files\Blackmagic Design\Fusion 21\fusionscript.pyd" -Force
```

Keeping the `.pyd` in the original folder (rather than copying it elsewhere) matters: Windows only resolves a native module's DLL dependencies from its own folder, system folders, or folders explicitly added via `os.add_dll_directory()` — not from `PATH`. Fusion's other runtime DLLs live only in that original install folder, so the `.pyd` copy needs to stay next to them.

## Step 5 — Set PYTHONPATH and test the connection

Open Fusion Studio and make sure a composition is open (even a blank new one), then in your regular (non-admin) PowerShell window:

```powershell
cd C:\Path\To\Your\Projects\fusion-studio-mcp
$env:PYTHONPATH = "C:\Program Files\Blackmagic Design\Fusion 21;C:\Path\To\Your\Projects\fusion-studio-mcp\src"
.\.venv\Scripts\python.exe .\scripts\test_fusion_connection.py
```

You're looking for `"success": true` in the printed JSON.

**If this hangs indefinitely with no error or output:** this means the module imported, but the connection call is blocking. The most likely cause is a Python version mismatch — `fusionscript.pyd` is built against Fusion's *own* embedded Python version (3.12 for Fusion 21), and loading it into a different Python minor version (e.g. 3.11) doesn't raise a clean error, it just hangs. To confirm, test with Fusion's own bundled interpreter, which ships in the same folder:

```powershell
& "C:\Program Files\Blackmagic Design\Fusion 21\fuscript.exe" -x "print('fuscript works')"
```

If that responds instantly but your venv hangs, rebuild the venv on Python 3.12 (repeat Step 2 with a 3.12 interpreter) and retest.

## Step 6 — Configure your MCP client

For Claude Desktop, edit (or create) `%APPDATA%\Claude\claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "fusion-studio": {
      "command": "C:\\Path\\To\\Your\\Projects\\fusion-studio-mcp\\.venv\\Scripts\\python.exe",
      "args": ["-m", "fusion_mcp.server"],
      "env": {
        "PYTHONPATH": "C:\\Program Files\\Blackmagic Design\\Fusion 21;C:\\Path\\To\\Your\\Projects\\fusion-studio-mcp\\src"
      }
    }
  }
}
```

If the file already has other `mcpServers` entries, merge this in rather than overwriting the file. If you're pasting JSON like this into PowerShell for any reason (e.g. to generate the file via `Set-Content`), wrap it in a here-string (`@' ... '@`) — pasting raw JSON directly at the PowerShell prompt will fail with parser errors, since PowerShell tries to interpret `{`, `:`, and `[` as its own syntax.

Fully quit and relaunch Claude Desktop afterward so it picks up the new server. Fusion Studio needs to be running with an active composition whenever you use the tools.

## Troubleshooting summary

| Symptom | Cause | Fix |
|---|---|---|
| `No module named 'fusionscript'` | `PYTHONPATH` doesn't include Fusion's install folder | Set `PYTHONPATH` as shown in Step 5 |
| `DLL load failed... could not be found` (fusionscript) | Module ships as `.dll`, Python needs `.pyd` | Copy/rename to `.pyd` (Step 4) |
| Same DLL error after moving the `.pyd` elsewhere | Windows can't find fusionscript's dependency DLLs outside its original folder | Keep the `.pyd` copy in Fusion's own install folder |
| Script hangs forever, no error | Python version doesn't match Fusion's bundled Python ABI | Use Python 3.12 (or whatever version `fuscript.exe` reports) for the venv |
| PowerShell throws parser errors pasting JSON | PowerShell tries to execute `{ }` and `:` as code | Wrap JSON in a `@' ... '@` here-string before writing to a file |
| Desktop shows `Server disconnected`; `%LOCALAPPDATA%\Claude\Logs\mcp-server-fusion-studio.log` shows `PermissionError ... 'logs'` | Server built before the log-dir fix writes to a relative `logs/` folder, and Claude Desktop launches from an unwritable folder | Update to a build with the per-user log default, or add `"FUSION_MCP_LOG_DIR": "C:\Path\To\fusion-studio-mcp\logs"` to the server's `env` |
| `running scripts is disabled on this system` | Execution policy resets per PowerShell window | Re-run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` in each new window |
