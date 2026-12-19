"""What she does on the PC (design D4, contract section 8). T2: open an app, or switch to it if it's running.

    pc = PC(AppIndex(load_start_apps), WindowsDesktop())
    result = pc.open("steam")                   # Result("opened", "Steam")

Windows calls live in ``WindowsDesktop`` (ctypes, no extra package); tests use a fake ``Desktop``.
No user text ever reaches a shell: apps start by their Start menu AppID, as one argument to explorer.exe.
"""
from __future__ import annotations

import logging
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import PureWindowsPath
from typing import Protocol

from umi.apps import App, AppIndex, words

log = logging.getLogger("umi.pc")

OPENED, SWITCHED, SEVERAL, NOT_FOUND, FAILED = "opened", "switched", "several", "not_found", "failed"


@dataclass(frozen=True)
class Window:
    handle: int
    title: str
    exe: str                            # full path of the process that owns it


@dataclass(frozen=True)
class Result:
    status: str                         # OPENED | SWITCHED | SEVERAL | NOT_FOUND | FAILED
    app: str = ""                       # the app's Start menu name
    choices: list[str] = field(default_factory=list)   # SEVERAL: the names that fit
    why: str = ""                       # FAILED: what went wrong


class Desktop(Protocol):
    def windows(self) -> list[Window]: ...
    def launch(self, app_id: str) -> None: ...
    def focus(self, window: Window) -> bool: ...


def _compact(text: str) -> str:
    return "".join(words(text))


def window_of(app: App, windows: list[Window]) -> Window | None:
    """A visible window that belongs to ``app``: its program's file name or its title carries the app's
    name ("Steam" -> steamwebhelper.exe titled "Steam"; "Brave" -> "... - Brave")."""
    name = _compact(app.name)
    if not name:
        return None
    for win in windows:
        exe = PureWindowsPath(win.exe).stem
        title = _compact(win.title)
        if name in _compact(exe) or title == name or title.endswith(name):
            return win
    return None


class PC:
    def __init__(self, index: AppIndex, desktop: Desktop):
        self.index = index
        self.desktop = desktop

    def open(self, said: str) -> Result:
        """Open the app the user named, or bring it to the front if it is already running (A6, A7)."""
        try:
            found = self.index.find(said)
        except Exception as err:  # noqa: BLE001 - the Start menu couldn't be read: she says it didn't work
            log.exception("pc: reading the Start menu failed")
            return Result(FAILED, why=str(err))
        if found.kind == "none":
            return Result(NOT_FOUND)
        if found.kind == "several":
            return Result(SEVERAL, choices=[app.name for app in found.apps])
        app = found.apps[0]
        try:
            running = window_of(app, self.desktop.windows())
            if running is not None and self.desktop.focus(running):
                return Result(SWITCHED, app.name)
            self.desktop.launch(app.app_id)
        except Exception as err:  # noqa: BLE001 - Windows said no: she says so, the conversation goes on
            log.exception("pc: opening %r failed", app.name)
            return Result(FAILED, app.name, why=str(err))
        return Result(OPENED, app.name)


class WindowsDesktop:
    """The real thing, through user32 / kernel32 (Windows only)."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("WindowsDesktop needs Windows")
        import ctypes
        from ctypes import wintypes

        self._ctypes, self._wt = ctypes, wintypes
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def windows(self) -> list[Window]:
        ctypes, wt, user32 = self._ctypes, self._wt, self._user32
        found: list[Window] = []

        def visit(hwnd, _lparam):
            if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):   # 4 = GW_OWNER: skip owned popups
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length == 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            pid = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            found.append(Window(int(hwnd), buf.value, self._exe(pid.value)))
            return True

        user32.EnumWindows(self._enum_proc(visit), 0)
        return found

    def _exe(self, pid: int) -> str:
        ctypes, wt, kernel32 = self._ctypes, self._wt, self._kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)       # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ""
        try:
            size = wt.DWORD(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                return buf.value
            return ""
        finally:
            kernel32.CloseHandle(handle)

    def launch(self, app_id: str) -> None:
        # One argument, no shell: the AppID comes from the Start menu list, never from the user's words.
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"], creationflags=flags)

    def focus(self, window: Window) -> bool:
        user32 = self._user32
        if user32.IsIconic(window.handle):
            user32.ShowWindow(window.handle, 9)                 # SW_RESTORE
        # Windows only lets the foreground process change focus; a tap of Alt lifts that lock.
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        return bool(user32.SetForegroundWindow(window.handle))


def load_pc() -> PC | None:
    """Her hands on this PC, or None off Windows (tests, CI)."""
    if sys.platform != "win32":
        return None
    from umi.apps import load_start_apps

    return PC(AppIndex(load_start_apps), WindowsDesktop())
