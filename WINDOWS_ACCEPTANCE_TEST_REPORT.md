# fusion-studio-mcp — Windows Clean-Machine Acceptance Test Report

**Date:** 2026-07-14
**Repository:** https://github.com/bigsbypuglise/fusion-studio-mcp
**Commit verified:** `1b1d757b5fa2ba4901eaf06d2ab67afb5d38cb74` (tag `v0.1.1`)
**Result: PASS.** All 11 acceptance steps completed. Fusion connects, a live Background → Transform → Blur → Saver graph builds and renders, and output files are confirmed on disk. Two real, non-blocking bugs were found and are documented below.

---

## 1. Repository verification

Cloned fresh (not manually reconstructed) into `C:\Users\andre\Documents\Claude_Cowork\Fusion_MCP_Windows_Install`.

```
git status          → HEAD detached at v0.1.1 / nothing to commit, working tree clean
git remote -v       → origin  https://github.com/bigsbypuglise/fusion-studio-mcp.git
git rev-parse HEAD  → 1b1d757b5fa2ba4901eaf06d2ab67afb5d38cb74  (matches expected v0.1.1)
```

`.git` and `scripts/setup_local.ps1` both present. Confirmed a real, verifiable clone before any setup work began.

## 2. Environment setup

- Initial venv created per README with `uv`-managed Python 3.11.15 via `scripts/setup_local.ps1 -Python <path>`.
- `pip install -e ".[dev]"` succeeded with no manual fixes.
- **Later rebuilt** with Python 3.12.11 — see §4, this was required to fix the live-connection hang, not a setup-step problem itself.

## 3. Test suite

```
.\.venv\Scripts\python.exe -m pytest -q
→ 56 passed, 5 skipped, 1 failed

.\.venv\Scripts\python.exe -m ruff check src tests scripts
→ All checks passed!
```

**1 known, benign failure:** `tests/test_batch_composition.py::test_composition_range_frame_and_save` asserts an exact string match against a hardcoded POSIX path (`/tmp/mock.comp`). On Windows, `pathlib` normalizes this to backslashes, so the string comparison fails even though the underlying save logic is correct. This is a pre-existing cross-platform test bug, not a functional defect — and is exactly what the README's "not yet live-validated on Windows" caveat anticipated.

**5 skips** are the opt-in live test files, correctly skipped without `RUN_FUSION_LIVE_TESTS=1`.

## 4. Fusion connection — root-cause chain (the real work)

The connection test (`scripts/test_fusion_connection.py`) failed three different ways before succeeding. Each was a genuine Windows-specific gap in the codebase/README, not user error:

**a) `No module named 'fusionscript'`**
The default `PYTHONPATH` guess (`C:\Program Files\Blackmagic Design\Fusion 21`) was correct, but `find_fusion_library_path()` in `fusion_connection.py` only has macOS paths in `DEFAULT_FUSION_LIBRARY_PATHS` and only checks for a `.so` file. On Windows this function always returns `None`; PYTHONPATH must be set manually (README does document this, but the helper function doesn't support Windows auto-discovery — worth a follow-up fix).

**b) `DLL load failed... The specified module could not be found` (fusionscript itself)**
Fusion ships the module as `fusionscript.dll`, but Python's import system on Windows only loads `.pyd` extension modules — a `.dll` on `PYTHONPATH` is silently ignored. **Fix:** copy `fusionscript.dll` → `fusionscript.pyd` in the same folder (required admin rights to write into `Program Files`).

**c) `DLL load failed... The specified module could not be found` (a *dependency* of fusionscript)**
After (b), the `.pyd` loaded from a separate folder failed because Python 3.8+'s Windows DLL search only checks system paths, the directory containing the `.pyd` itself, and directories added via `os.add_dll_directory()` — never `PATH`. Fusion's sibling runtime DLLs live only in the original `Program Files` folder. **Fix:** place the `.pyd` copy directly inside the original Fusion install directory instead of a separate folder, so the dependency DLLs are found automatically.

**d) Silent indefinite hang, no error, no crash**
With (b) and (c) fixed, `import fusionscript` succeeded but the actual connection call to Fusion blocked forever. Diagnosed by running the identical code through Fusion's own bundled `fuscript.exe` interpreter, which connected instantly and reported `python_version: 3.12.10`. Our venv was Python 3.11.15. **Root cause:** `fusionscript.pyd` is built against Fusion's embedded Python 3.12 ABI; loading it into a 3.11 interpreter doesn't raise a clean import error, it hangs. **Fix:** rebuilt the venv on Python 3.12.11 (via `uv python install 3.12`). Connection succeeded immediately afterward.

This whole chain (b–d) is a legitimate gap in both the codebase (Mac-only path logic, no Windows auto `.pyd`/DLL-directory handling) and the README (doesn't mention the `.dll`→`.pyd` requirement, the DLL-search-path restriction, or the Python-version-must-match-Fusion's-bundled-interpreter requirement). The code's own error message did correctly hint at the eventual fix ("Try Fusion's bundled fuscript interpreter or another Python version"), which is what led to the diagnosis.

## 5. MCP client configuration

Wrote `%APPDATA%\Claude\claude_desktop_config.json` (did not previously exist) with:

```json
{
  "mcpServers": {
    "fusion-studio": {
      "command": "C:\\Users\\andre\\Documents\\Claude_Cowork\\Fusion_MCP_Windows_Install\\.venv\\Scripts\\python.exe",
      "args": ["-m", "fusion_mcp.server"],
      "env": {
        "PYTHONPATH": "C:\\Program Files\\Blackmagic Design\\Fusion 21;C:\\Users\\andre\\Documents\\Claude_Cowork\\Fusion_MCP_Windows_Install\\src"
      }
    }
  }
}
```

Matches the README's documented Windows template exactly, once real paths are substituted.

## 6. Live acceptance test (Background → Transform → Blur → Saver, render 1–3)

Built via `fusion_create_graph`, rendered via `fusion_render(1, 3, saver, confirm=True)`, all through the venv's Python 3.12 + `fusionscript`. Full result: every `success` field `true`, zero `error_code`s.

```
generated_outputs:
  C:\Users\andre\AppData\Local\Temp\fusionmcp_accept_1784087207\render0001.exr
  C:\Users\andre\AppData\Local\Temp\fusionmcp_accept_1784087207\render0002.exr
  C:\Users\andre\AppData\Local\Temp\fusionmcp_accept_1784087207\render0003.exr
files_exist: [true, true, true]
```

**Bug found (non-blocking):** during graph creation, the console printed `UnicodeDecodeError: 'utf-8' codec can't decode byte 0xa9 in position 28: invalid start byte` exactly 4 times (once per node created: Background, Transform, Blur, Saver). The script completed successfully despite this — something in the tool-creation/inspection path is catching and printing (not raising) a decode error, likely while reading a Fusion registry field containing a `©` character encoded as Latin-1/cp1252 instead of UTF-8. Worth a follow-up fix in the library, though it did not block or corrupt the acceptance test.

## 7. Full list of errors hit and fixes applied

| # | Error | Fix |
|---|---|---|
| 1 | Manually-reconstructed folder was not a real git clone | Real `git clone` + `git checkout v0.1.1`, verified by commit hash |
| 2 | Could not type into PowerShell via computer-use (hard platform restriction on Terminal apps) | Hybrid workflow: exact commands provided, user ran them and pasted output |
| 3 | `Set-ExecutionPolicy -Scope Process` didn't persist across new PowerShell windows | Re-run the policy command in the same window before each script invocation |
| 4 | `tests/test_batch_composition.py` POSIX-path assertion fails on Windows | Documented as known, benign, pre-existing cross-platform test bug |
| 5 | `No module named 'fusionscript'` | Set `PYTHONPATH` to Fusion's install directory manually |
| 6 | `DLL load failed` importing fusionscript | Copy `fusionscript.dll` → `fusionscript.pyd` |
| 7 | `DLL load failed` on a dependency after moving the `.pyd` to a separate folder | Keep the `.pyd` copy in the original Fusion install directory (admin rights required) |
| 8 | Connection call hung indefinitely, no error | Rebuilt venv on Python 3.12 (matching Fusion's bundled `fuscript.exe` ABI) instead of 3.11 |
| 9 | Pasting a JSON config block directly into PowerShell caused parser errors | Used a PowerShell here-string (`@'...'@`) to write the file safely |
| 10 | `UnicodeDecodeError` printed during live node creation | Non-blocking; documented as a follow-up bug, script completed successfully |

## 8. Was the README sufficient?

Mostly, with three concrete Windows gaps worth fixing upstream:

1. No mention that `fusionscript.dll` must be copied/renamed to `.pyd`, or that it must stay co-located with its dependency DLLs (Windows DLL search-path behavior since Python 3.8).
2. No mention that the external Python interpreter's version must match Fusion's bundled Python ABI (3.12 for Fusion 21) — using a different Python minor version causes a silent hang rather than a clear error.
3. `find_fusion_library_path()` in `fusion_connection.py` only implements macOS default paths; Windows always falls through to requiring a manually-set `PYTHONPATH`, which the README does cover, but the code gives no Windows auto-discovery fallback.

Everything else — venv creation, dependency install, pytest, ruff, MCP client config format — matched the README exactly with no deviation required.
