# Discovery Report - 2026-07-13

## Summary

The local machine has standalone Blackmagic Fusion Studio 20.3.2 installed, and Python can import Fusion's bundled `fusionscript` module when the Fusion Libraries folder is on `PYTHONPATH`.

The current blocker for live composition inspection is not the scripting bridge. The bridge connected, but Fusion returned no active composition.

## Environment

- OS: macOS 26.5.2, build 25F84
- Fusion Studio: 20.3.2
- Fusion app: `/Applications/Blackmagic Fusion 20/Fusion.app`
- Fusion scripting library: `/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries/fusionscript.so`
- Fusion script interpreter: `/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries/fuscript`
- Python: 3.14.3
- Default Python executable: `/Library/Frameworks/Python.framework/Versions/3.14/bin/python3`
- MCP SDK installed in default Python: no
- `DaVinciResolveScript` importable in default Python: no
- `fusionscript` importable without `PYTHONPATH`: no
- `fusionscript` importable with Fusion Libraries on `PYTHONPATH`: yes

## Fusion Paths

- System scripts: `/Library/Application Support/Blackmagic Design/Fusion/Scripts`
- User scripts: `/Users/bigsby/Library/Application Support/Blackmagic Design/Fusion/Scripts`
- Bundled scripts: `/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Resources/Fusion/Scripts`
- Manual PDF: `/Applications/Blackmagic Fusion 20/Developer/Fusion 8 Script Manual.pdf`
- Local extracted text reference: `docs/Fusion_8_Script_Manual.txt` ignored by git to avoid publishing vendor docs

## Verified API Surface

Verified by local scripts and the extracted manual:

- `fusion:GetCurrentComp()`
- `fusion:NewComp()`
- `composition:GetToolList(...)`
- `composition:AddTool(...)`
- `composition:Save(...)`
- `composition:Lock()`
- `composition:StartUndo(...)`
- `composition:Unlock()`

## Test Result

Command:

```bash
PYTHONPATH="/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries:src" python3 scripts/test_fusion_connection.py
```

Result:

- `fusionscript` loaded
- Fusion connection succeeded
- Active composition failed with `NO_ACTIVE_COMPOSITION`

Suggested next step: create or open a disposable composition in standalone Fusion Studio and rerun the same test.

## Risks

- Fusion's Python scripting objects may expose dict-like Lua tables with inconsistent key shapes.
- Stable persistent node IDs may not exist; first implementation returns best-available IDs from `GetToolList`.
- MCP SDK is not installed yet, so server launch is pending a project venv/dependency install.
- Write operations need live testing against a disposable comp before any production use.

## Files Created

- `README.md`
- `pyproject.toml`
- `requirements.txt`
- `.env.example`
- `.gitignore`
- `CHANGELOG.md`
- `ROADMAP.md`
- `FUSION_API_NOTES.md`
- `TESTING.md`
- `admin/prompts/FusionMCP_Kickoff.rtf`
- `admin/prompts/FusionMCP_Kickoff.summary.md`
- `scripts/test_fusion_connection.py`
- `src/fusion_mcp/*`
- `tests/test_errors.py`

