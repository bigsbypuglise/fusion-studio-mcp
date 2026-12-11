"""Detect modal Fusion dialogs that block the scripting bridge.

While a modal dialog is open (seen live: a window titled ``CameraTracker1``
after Solve with no tracks, ``PlanarTracker1`` with the Hybrid tracker type, and
an untitled "save changes?" prompt after ``comp.Close()`` on a modified comp),
scripting calls can block until a person closes it. Checking for one *before*
touching the bridge lets long-running tools report ``BLOCKED_BY_DIALOG`` instead
of hanging.

The reliable signal (live-confirmed on Fusion Studio 21.2, Windows): while a
modal is open, Qt disables Fusion's main window. Dialog titles are often blank,
so titles alone are not enough.

Only Windows is supported. Elsewhere ``fusion_modal_state`` returns
``{"supported": False}`` so callers can say detection was unavailable instead of
claiming there is no dialog.
"""

from __future__ import annotations

import subprocess
import sys
from typing import Any


FUSION_IMAGE = "Fusion.exe"
RESOLVE_IMAGE = "Resolve.exe"


def target_image() -> str:
    """Resolve.exe while fusion_* tools target a Resolve comp, else Fusion.exe."""

    from fusion_mcp.resolve_bridge import get_target

    return RESOLVE_IMAGE if get_target() is not None else FUSION_IMAGE


def _fusion_pids(image: str | None = None) -> set[int]:
    image = image or target_image()
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {image}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            check=False,
            timeout=10,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    pids: set[int] = set()
    for line in out.splitlines():
        parts = [part.strip('"') for part in line.split('","')]
        if len(parts) > 1 and parts[1].isdigit():
            pids.add(int(parts[1]))
    return pids


def fusion_windows(image: str | None = None) -> list[dict[str, Any]] | None:
    """Visible top-level windows of Fusion (or of Resolve while a Resolve comp is the
    target, or of ``image``), or None when not on Windows."""

    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    pids = _fusion_pids(image)
    if not pids:
        return []
    user32 = ctypes.windll.user32  # type: ignore[attr-defined]
    windows: list[dict[str, Any]] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _callback(hwnd: int, _lparam: int) -> bool:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, title, 512)
            rect = wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            windows.append(
                {
                    "title": title.value,
                    "owned": bool(user32.GetWindow(hwnd, 4)),  # GW_OWNER
                    "enabled": bool(user32.IsWindowEnabled(hwnd)),
                    "size": [rect.right - rect.left, rect.bottom - rect.top],
                }
            )
        return True

    user32.EnumWindows(_callback, 0)
    return windows


def modal_state_from_windows(windows: list[dict[str, Any]] | None) -> dict[str, Any]:
    if windows is None:
        return {"supported": False, "fusion_running": None, "modal_open": None, "dialogs": []}
    main = [window for window in windows if not window["owned"]]
    if not main:
        return {"supported": True, "fusion_running": bool(windows), "modal_open": False, "dialogs": []}
    modal_open = not any(window["enabled"] for window in main)
    dialogs = [
        {"title": window["title"].strip() or "(untitled)", "size": window["size"]}
        for window in windows
        if window["owned"] and window["enabled"]
    ]
    return {
        "supported": True,
        "fusion_running": True,
        "modal_open": modal_open,
        "dialogs": dialogs if modal_open else [],
    }


def fusion_modal_state() -> dict[str, Any]:
    """Whether Fusion currently shows a modal dialog.

    Returns ``supported``, ``fusion_running``, ``modal_open`` and ``dialogs``
    (the enabled owned windows, i.e. the dialog a person has to answer).
    """

    return modal_state_from_windows(fusion_windows())


def resolve_modal_state() -> dict[str, Any]:
    """Whether DaVinci Resolve shows a modal dialog. Unlike Fusion Studio's render-result
    box, any Resolve modal (even "Render completed!") blocks Resolve's scripting API: its
    calls return None until the box is closed (live, Resolve Studio 21.2.1)."""

    return modal_state_from_windows(fusion_windows(RESOLVE_IMAGE))


_UIA_SCRIPT = r"""
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$A = [System.Windows.Automation.AutomationElement]
$scope = [System.Windows.Automation.TreeScope]
foreach ($p in Get-Process @@PROCESS@@ -ErrorAction SilentlyContinue) {
  $cond = New-Object System.Windows.Automation.PropertyCondition($A::ProcessIdProperty, $p.Id)
  foreach ($top in $A::RootElement.FindAll($scope::Children, $cond)) {
    foreach ($win in $top.FindAll($scope::Children, [System.Windows.Automation.Condition]::TrueCondition)) {
      if ($win.Current.ControlType.ProgrammaticName -ne 'ControlType.Window') { continue }
      $parts = @()
      foreach ($el in $win.FindAll($scope::Descendants, [System.Windows.Automation.Condition]::TrueCondition)) {
        $kind = $el.Current.ControlType.ProgrammaticName
        if ($el.Current.Name -and ($kind -eq 'ControlType.Text' -or $kind -eq 'ControlType.Button')) {
          $parts += ($kind.Replace('ControlType.', '') + ': ' + $el.Current.Name.Trim())
        }
      }
      '@@DIALOG@@' + $win.Current.Name + '@@' + ($parts -join ' || ')
    }
  }
}
"""


def dialog_contents(timeout_s: float = 20.0, image: str | None = None) -> list[dict[str, Any]]:
    """Text and buttons of Fusion's (or Resolve's) open dialogs, read through Windows UI Automation.

    Slow (one PowerShell process), so only call it once a modal is known to be open.
    Returns an empty list when unavailable.
    """

    if sys.platform != "win32":
        return []
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             _UIA_SCRIPT.replace("@@PROCESS@@", (image or target_image()).removesuffix(".exe"))],
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout_s,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    contents = []
    for line in out.splitlines():
        if line.startswith("@@DIALOG@@"):
            title, _, body = line[len("@@DIALOG@@") :].partition("@@")
            texts = [part.split(": ", 1)[1] for part in body.split(" || ") if part.startswith("Text: ")]
            buttons = [part.split(": ", 1)[1] for part in body.split(" || ") if part.startswith("Button: ")]
            contents.append({"title": title or "(untitled)", "text": texts, "buttons": buttons})
    return contents


INFORMATIONAL_PREFIXES = ("Render completed", "WARNING! Render did not complete")


def is_informational(contents: list[dict[str, Any]]) -> bool:
    """True when every open dialog is a render result message.

    Live 21.2: with a "Render completed!" or "Render did not complete!" message box
    open, scripting calls (AddTool, ConnectTo, GetInput) kept working, so these do
    not block the bridge; they only need a person to click OK eventually.
    """

    return bool(contents) and all(
        any(text.startswith(INFORMATIONAL_PREFIXES) for text in dialog["text"]) for dialog in contents
    )


# Progress windows Fusion shows while it works. Live 21.2: Camera Tracker Solve opens a
# modal titled "Solving frames: <tool>" that closes itself when the solve ends; it is not
# a prompt for a person, so a job seeing it keeps waiting instead of reporting a block.
PROGRESS_TITLE_PREFIXES = ("Solving frames",)


def is_progress(state: dict[str, Any]) -> bool:
    """True when every open dialog is a self-closing progress window."""

    dialogs = state.get("dialogs") or []
    return bool(dialogs) and all(str(dialog.get("title", "")).startswith(PROGRESS_TITLE_PREFIXES) for dialog in dialogs)


def check_dialogs(operation: str) -> tuple[dict[str, Any] | None, list[str]]:
    """Return (failure, warnings): a failure when a blocking modal is open."""

    state = fusion_modal_state()
    if not state.get("modal_open"):
        return None, []
    contents = dialog_contents()
    if is_informational(contents):
        texts = "; ".join(" ".join(dialog["text"]) for dialog in contents)
        return None, [f"Fusion shows a message box ({texts}); click OK in Fusion when convenient."]
    return blocked_by_dialog_failure(operation, state, contents), []


def blocked_by_dialog_failure(
    operation: str, state: dict[str, Any], contents: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    from fusion_mcp.errors import failure

    contents = dialog_contents() if contents is None else contents
    titles = [dialog["title"] for dialog in state.get("dialogs", [])]
    informational = is_informational(contents)
    return failure(
        operation=operation,
        error_code="BLOCKED_BY_DIALOG",
        error_message=f"Fusion is showing a modal dialog {titles}; scripting calls may hang until it is closed.",
        likely_cause=(
            "A render result message box is open."
            if informational
            else "A tool button or prompt opened a dialog that needs a person (e.g. a tracker warning)."
        ),
        suggested_fix=(
            "Click OK on the message in Fusion, then retry."
            if informational
            else "Read and answer the dialog in Fusion, then retry."
        ),
    ) | {"dialogs": state.get("dialogs", []), "dialog_contents": contents}
