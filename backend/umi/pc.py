"""What she does on the PC (design D4, contract section 8). T2: open an app, or switch to it if it's running.
T3: close an app, switch to it, minimize all windows, close all windows (never her own, A8).

    pc = PC(AppIndex(load_start_apps), WindowsDesktop())
    result = pc.open("steam")                   # Result("opened", "Steam")

Windows calls live in ``WindowsDesktop`` (ctypes, no extra package); tests use a fake ``Desktop``.
No user text ever reaches a shell: apps start by their Start menu AppID, as one argument to explorer.exe.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import PureWindowsPath
from typing import Callable, Protocol

from umi.apps import App, AppIndex, find, guess, words

log = logging.getLogger("umi.pc")

OPENED, SWITCHED, SEVERAL, NOT_FOUND, FAILED = "opened", "switched", "several", "not_found", "failed"
CLOSED, MINIMIZED, NOT_RUNNING, ASK_FIRST = "closed", "minimized", "not_running", "ask_first"

# A4: closing these needs a yes first. Until T4 brings that, she leaves them open and says so.
ASK_BEFORE_CLOSING = ("Steam", "Epic Games Launcher")
# Never minimized or closed by "all" (A8): the desktop and taskbar, her own app, and, until umi-run (T6) runs
# her core and llama-server without a console, every terminal (closing one would stop her).
_SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"}
_KEEP_EXES = {"umi", "windowsterminal", "openconsole", "conhost", "cmd", "powershell", "pwsh", "llama-server"}


@dataclass(frozen=True)
class Window:
    handle: int
    title: str
    exe: str                            # full path of the process that owns it
    pid: int = 0
    cls: str = ""                       # window class ("Progman" is the desktop)


@dataclass(frozen=True)
class Result:
    status: str                         # OPENED | SWITCHED | CLOSED | MINIMIZED | SEVERAL | NOT_FOUND | NOT_RUNNING
                                        # | ASK_FIRST | FAILED
    app: str = ""                       # the app's Start menu name
    choices: list[str] = field(default_factory=list)   # SEVERAL: the names that fit
    why: str = ""                       # FAILED: what went wrong
    count: int = 0                      # CLOSED / MINIMIZED: how many windows


class Desktop(Protocol):
    def windows(self) -> list[Window]: ...
    def launch(self, app_id: str) -> None: ...
    def focus(self, window: Window) -> bool: ...
    def close(self, window: Window) -> bool: ...
    def minimize(self, window: Window) -> bool: ...
    def own_pids(self) -> set[int]: ...
    def shutdown(self, seconds: int) -> None: ...
    def abort_shutdown(self) -> None: ...


def _compact(text: str) -> str:
    return "".join(words(text))


def windows_of(app: App, windows: list[Window]) -> list[Window]:
    """The visible windows that belong to ``app``: their program's file name or their title carries the
    app's name ("Steam" -> steamwebhelper.exe titled "Steam"; "Brave" -> "... - Brave")."""
    name = _compact(app.name)
    if not name:
        return []
    found = []
    for win in windows:
        exe = PureWindowsPath(win.exe).stem
        title = _compact(win.title)
        if name in _compact(exe) or title == name or title.endswith(name):
            found.append(win)
    return found


def window_of(app: App, windows: list[Window]) -> Window | None:
    found = windows_of(app, windows)
    return found[0] if found else None


def is_hers(window: Window, own_pids: set[int]) -> bool:
    """Her own app, or a process she runs in: never closed or minimized (A8)."""
    return window.pid in own_pids or PureWindowsPath(window.exe).stem.lower() == "umi"


def kept_by_all(window: Window, own_pids: set[int]) -> bool:
    """Left alone by "minimize all" and "close all": hers, the desktop and taskbar, terminals (A8)."""
    return (is_hers(window, own_pids) or window.cls in _SHELL_CLASSES
            or PureWindowsPath(window.exe).stem.lower() in _KEEP_EXES)


class PC:
    def __init__(self, index: AppIndex, desktop: Desktop, wait_s: float = 10.0,
                 sleep: Callable[[float], None] = time.sleep):
        self.index = index
        self.desktop = desktop
        self.wait_s = wait_s            # how long to watch for the app's window after launching it
        self._sleep = sleep

    def _find(self, said: str) -> App | Result:
        """The one app the user named, or the Result that says why not."""
        try:
            found = self.index.find(said)
        except Exception as err:  # noqa: BLE001 - the Start menu couldn't be read: she says it didn't work
            log.exception("pc: reading the Start menu failed")
            return Result(FAILED, why=str(err))
        if found.kind == "none":
            return Result(NOT_FOUND)
        if found.kind == "several":
            return Result(SEVERAL, choices=[app.name for app in found.apps])
        return found.apps[0]

    def known(self, name: str) -> bool:
        """Is ``name`` an app in the Start menu? (the cached list, never reloaded: commands.read asks often)"""
        try:
            return find(name, self.index.apps()).kind != "none"
        except Exception:  # noqa: BLE001 - no list: no command; she still answers
            return False

    def open(self, said: str, watch: bool = True) -> Result:
        """Open the app the user named, or bring it to the front if it is already running (A6, A7). With
        ``watch=False`` it returns right after launching; call ``watch`` afterwards (the core reads commands
        before she answers, and she shouldn't wait 10 s for a window)."""
        app = self._find(said)
        if isinstance(app, Result):
            return app
        try:
            running = window_of(app, self.desktop.windows())
            if running is not None and self.desktop.focus(running):
                return Result(SWITCHED, app.name)
            self.desktop.launch(app.app_id)
        except Exception as err:  # noqa: BLE001 - Windows said no: she says so, the conversation goes on
            log.exception("pc: opening %r failed", app.name)
            return Result(FAILED, app.name, why=str(err))
        if watch:
            return self.watch(app.name)
        return Result(OPENED, app.name)

    def watch(self, name: str) -> Result:
        """After a launch: wait for the app's window, launch once more if none shows up (T2 PC check: once,
        Brave never started and nothing said why)."""
        app = self._find(name)
        if isinstance(app, Result) or self.wait_s <= 0:
            return Result(OPENED, name)
        try:
            if not self._shows_up(app):
                log.warning("pc: %r showed no window in %.0f s, launching it again", app.name, self.wait_s)
                self.desktop.launch(app.app_id)
                if not self._shows_up(app):
                    return Result(OPENED, app.name, why="no window yet after two launches")
        except Exception as err:  # noqa: BLE001
            log.exception("pc: watching %r failed", app.name)
            return Result(FAILED, app.name, why=str(err))
        return Result(OPENED, app.name)

    def _shows_up(self, app: App) -> bool:
        waited = 0.0
        while waited < self.wait_s:
            self._sleep(0.5)
            waited += 0.5
            if window_of(app, self.desktop.windows()):
                return True
        return False

    # T3: "switch to Brave" is "open Brave": its window comes to the front, or it opens if it isn't running.
    switch = open

    def close(self, said: str, confirmed: bool = False) -> Result:
        """Close the app the user named: WM_CLOSE to its windows, like clicking X (D4). Steam and Epic Games
        Launcher only once the user said yes (``confirmed``, T4)."""
        app = self._find(said)
        if isinstance(app, Result):
            meant = self._misheard(said) if app.status == NOT_FOUND and not confirmed else None
            return Result(ASK_FIRST, meant.name) if meant else app
        if not confirmed and words(app.name) in [words(name) for name in ASK_BEFORE_CLOSING]:
            return Result(ASK_FIRST, app.name)
        try:
            own = self.desktop.own_pids()
            targets = [w for w in windows_of(app, self.desktop.windows()) if not is_hers(w, own)]
            if not targets:
                return Result(NOT_RUNNING, app.name)
            closed = sum(1 for w in targets if self.desktop.close(w))
        except Exception as err:  # noqa: BLE001
            log.exception("pc: closing %r failed", app.name)
            return Result(FAILED, app.name, why=str(err))
        if not closed:
            return Result(FAILED, app.name, why="Windows refused every close")
        return Result(CLOSED, app.name, count=closed)

    def _misheard(self, said: str) -> App | None:
        """An app with a window open now whose name is close to what was heard ("Ezel" with Excel open): she asks
        before closing it."""
        try:
            own = self.desktop.own_pids()
            windows = [w for w in self.desktop.windows() if not is_hers(w, own)]
            return guess(said, [app for app in self.index.apps() if windows_of(app, windows)])
        except Exception:  # noqa: BLE001 - no guess: "not in the Start menu", as before
            log.exception("pc: guessing %r failed", said)
            return None

    def shutdown(self, seconds: int) -> bool:
        """T4: Windows' own countdown (``shutdown /s /t 30``); only after the user's yes."""
        try:
            self.desktop.shutdown(seconds)
            return True
        except Exception:  # noqa: BLE001
            log.exception("pc: shutdown failed")
            return False

    def abort_shutdown(self) -> bool:
        try:
            self.desktop.abort_shutdown()
            return True
        except Exception:  # noqa: BLE001
            log.exception("pc: cancelling the shutdown failed")
            return False

    def minimize_all(self) -> Result:
        return self._all(MINIMIZED, self.desktop.minimize)

    def close_all(self) -> Result:
        """Every app window, without asking (Gabox's choice), but never hers (A8)."""
        return self._all(CLOSED, self.desktop.close)

    def _all(self, status: str, act: Callable[[Window], bool]) -> Result:
        try:
            own = self.desktop.own_pids()
            targets = [w for w in self.desktop.windows() if not kept_by_all(w, own)]
            done = sum(1 for w in targets if act(w))
        except Exception as err:  # noqa: BLE001
            log.exception("pc: %s all failed", status)
            return Result(FAILED, why=str(err))
        if targets and not done:
            return Result(FAILED, why="Windows refused every window")
        return Result(status, count=done)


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
        self._dwmapi = ctypes.WinDLL("dwmapi")
        self._kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
        self._enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def windows(self) -> list[Window]:
        ctypes, wt, user32 = self._ctypes, self._wt, self._user32
        found: list[Window] = []

        def visit(hwnd, _lparam):
            # The windows Alt+Tab shows: visible, not owned (popups), not tool windows, not cloaked, with a title.
            if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4):   # 4 = GW_OWNER
                return True
            if user32.GetWindowLongW(hwnd, -20) & 0x80:                       # GWL_EXSTYLE, WS_EX_TOOLWINDOW
                return True
            cloaked = wt.DWORD()
            if not self._dwmapi.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4) and cloaked.value:
                return True                                                   # 14 = DWMWA_CLOAKED
            length = user32.GetWindowTextLengthW(hwnd)
            if length == 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            cls = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, cls, 256)
            pid = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            found.append(Window(int(hwnd), buf.value, self._exe(pid.value), pid.value, cls.value))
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

    def close(self, window: Window) -> bool:
        return bool(self._user32.PostMessageW(window.handle, 0x0010, 0, 0))       # WM_CLOSE, like clicking X

    def minimize(self, window: Window) -> bool:
        return bool(self._user32.ShowWindowAsync(window.handle, 6))             # SW_MINIMIZE; never blocks

    def shutdown(self, seconds: int) -> None:
        # Fixed arguments, no shell (AGENTS.md); check=True: a refusal raises and she says it didn't work.
        subprocess.run(["shutdown.exe", "/s", "/t", str(int(seconds))], check=True, capture_output=True,
                       timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def abort_shutdown(self) -> None:
        subprocess.run(["shutdown.exe", "/a"], check=True, capture_output=True, timeout=10,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def own_pids(self) -> set[int]:
        """This process and llama-server, and the ones that started them (a terminal such as Warp, PyCharm,
        later umi-run): A8."""
        import ctypes

        wt, kernel32 = self._wt, self._kernel32

        class Entry(ctypes.Structure):
            _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD),
                        ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                        ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                        ("szExeFile", ctypes.c_wchar * 260)]

        parents: dict[int, int] = {}
        names: dict[int, str] = {}
        snap = kernel32.CreateToolhelp32Snapshot(0x2, 0)                        # TH32CS_SNAPPROCESS
        if snap and snap != ctypes.c_void_p(-1).value:
            try:
                entry = Entry()
                entry.dwSize = ctypes.sizeof(Entry)
                ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
                while ok:
                    parents[entry.th32ProcessID] = entry.th32ParentProcessID
                    names[entry.th32ProcessID] = entry.szExeFile
                    ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
            finally:
                kernel32.CloseHandle(snap)
        return hers(os.getpid(), parents, names)


def ancestors(pid: int, parents: dict[int, int]) -> set[int]:
    """``pid`` and its parent, grandparent... (stops at a loop or a missing parent; at most 16)."""
    chain = {pid}
    while len(chain) < 16:
        pid = parents.get(pid, 0)
        if not pid or pid in chain:
            break
        chain.add(pid)
    return chain


def hers(own_pid: int, parents: dict[int, int], names: dict[int, str]) -> set[int]:
    """Her process, every llama-server, and the processes that started them (T3 PC check: llama-server ran in
    PowerShell inside Warp, which "close all" would have closed)."""
    pids = ancestors(own_pid, parents)
    for pid, name in names.items():
        if name.lower() == "llama-server.exe":
            pids |= ancestors(pid, parents)
    return pids


def load_pc() -> PC | None:
    """Her hands on this PC, or None off Windows (tests, CI)."""
    if sys.platform != "win32":
        return None
    from umi.apps import load_start_apps

    return PC(AppIndex(load_start_apps), WindowsDesktop())
