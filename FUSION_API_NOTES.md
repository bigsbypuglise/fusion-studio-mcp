# Fusion API Notes

## Current Setup: 2026-07-13

- Standalone Fusion: `/Applications/Blackmagic Fusion 21/Fusion.app`
- Fusion version: 21.0.2.
- Fusion scripting library found at:
  `/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries/fusionscript.so`
- Fusion script interpreter found at:
  `/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries/fuscript`
- Current local manual PDF saved at:
  `assets/Fusion 20.3 Manual.pdf`
- Live connection verified against active composition `Composition1` using:
  `PYTHONPATH=/Applications/Blackmagic Fusion 21/Fusion.app/Contents/Libraries:src`

## Discovery: 2026-07-13

- OS: macOS 26.5.2, build 25F84.
- Standalone Fusion: `/Applications/Blackmagic Fusion 20/Fusion.app`
- Fusion version: 20.3.2.
- Resolve app also installed: `/Applications/DaVinci Resolve/DaVinci Resolve.app`
- Fusion scripting manual found at:
  `/Applications/Blackmagic Fusion 20/Developer/Fusion 8 Script Manual.pdf`
- Text extraction copy saved at:
  `docs/Fusion_8_Script_Manual.txt`
- Fusion bundled scripts found at:
  `/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Resources/Fusion/Scripts`
- Fusion scripting library found at:
  `/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries/fusionscript.so`
- Fusion script interpreter found at:
  `/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries/fuscript`
- User Fusion script directories found under:
  `/Users/bigsby/Library/Application Support/Blackmagic Design/Fusion/Scripts`
- System Fusion script directories found under:
  `/Library/Application Support/Blackmagic Design/Fusion/Scripts`

## Python / Module Findings

- Default `python3`: 3.14.3 at `/Library/Frameworks/Python.framework/Versions/3.14/bin/python3`.
- Default Python could not import `mcp`, `DaVinciResolveScript`, or `fusionscript` without extra paths.
- With `PYTHONPATH=/Applications/Blackmagic Fusion 20/Fusion.app/Contents/Libraries`, Python 3.14.3 successfully imports `fusionscript`.
- `fusionscript.so` is a universal binary with `x86_64` and `arm64` architectures.
- Resolve's `DaVinciResolveScript.py` exists at:
  `/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules/DaVinciResolveScript.py`

## Verified Local API References

Local Fusion Lua scripts reference:

- `fusion:GetCurrentComp()`
- `composition:GetToolList(false, "Loader")`
- `composition:GetToolList(false, "Saver")`
- `composition:Lock()`
- `composition:StartUndo(...)`
- `composition:Unlock()`
- tool attributes such as `TOOLS_Name` and `TOOLB_Selected`
- composition attributes such as `COMPN_RenderStart`, `COMPN_RenderEnd`, and `COMPN_GlobalStart`

## Verified Local Manual References

The extracted manual documents:

- `Fusion.GetCurrentComp()`
- `Fusion.NewComp([quiet][, autoclose][, hidden])`
- `Fusion.LoadComp(...)`
- `Composition.GetToolList([selected][, regid])`
- `Composition.AddTool(id[, defsettings][, xpos][, ypos])`
- `Composition.Save(filename)`

## Live Connection Status

During initial discovery, Fusion was not visible via process search. A later script probe connected to Fusion through `fusionscript.scriptapp("Fusion")`, but `fusion.GetCurrentComp()` returned `None`.

The next verification step is to open or create a disposable composition in standalone Fusion Studio and run `scripts/test_fusion_connection.py`.
