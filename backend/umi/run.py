"""umi-run (T6): one start for her, with no terminal window.

    cd backend
    .venv\\Scripts\\pythonw.exe -m umi.run

It starts llama-server and the core hidden (their output goes to ``data/logs/``), waits until each answers
``/health``, and starts again whichever one exits. After ``run.restarts`` failed starts in a row it stops
trying, and ``GET /status`` says why. When umi-run stops, both stop: it ends them by the PIDs it started,
never by name, and on Windows a job object ends them even if umi-run itself is killed.

If one of them is already running (llama-server in a terminal, for example), umi-run uses it as it is and
leaves it alone. When the core comes back after a crash, or umi-run stops it, umi-run turns the mic back on
if she had muted it: a mute (T5) must never outlive the core that would have ended it. A mute the user made in
Windows stays.

T7: while a game from Steam, Epic, Riot or the Xbox app runs (``umi/games.py``), umi-run stops both to free
the GPU ("paused"), and starts them again once no game has run for 10 s.

``GET /status`` (127.0.0.1, port ``run.status_port``):
``{"state": "starting" | "running" | "paused" | "failed", "reason": str | null, "game": str | null}``.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Protocol

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from umi.settings import REPO_DIR, Settings

log = logging.getLogger("umi.run")

STARTING, RUNNING, PAUSED, FAILED = "starting", "running", "paused", "failed"


class Proc(Protocol):
    pid: int

    def poll(self) -> int | None: ...
    def terminate(self) -> None: ...
    def kill(self) -> None: ...
    def wait(self, timeout: float | None = None) -> int: ...


@dataclass
class Child:
    name: str                               # "llama-server" | "core"
    command: list[str]
    health: str                             # URL that answers 200 once it is ready
    proc: Proc | None = None                # None: not started by us (already running, or not yet)
    external: bool = False                  # it was already running: we watch it, never stop it
    failures: int = 0                       # failed starts in a row


@dataclass
class Status:
    state: str = STARTING
    reason: str | None = None
    game: str | None = None                 # PAUSED: the game's program name
    restarts: dict[str, int] = field(default_factory=dict)

    def json(self) -> dict:
        return {"state": self.state, "reason": self.reason, "game": self.game}


Spawn = Callable[[Child], Proc]
Healthy = Callable[[str], Awaitable[bool]]


class Supervisor:
    def __init__(self, children: list[Child], spawn: Spawn, healthy: Healthy, *, restarts: int = 3,
                 start_timeout_s: float = 240.0, check_every_s: float = 2.0,
                 unmute: Callable[[], Any] | None = None, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 clock: Callable[[], float] = time.monotonic, game: Callable[[], str | None] | None = None,
                 resume_after_s: float = 10.0):
        self.children = children
        self.status = Status()
        self._spawn = spawn
        self._healthy = healthy
        self.restarts = restarts
        self.start_timeout_s = start_timeout_s
        self.check_every_s = check_every_s
        self._unmute = unmute
        self._sleep = sleep
        self._clock = clock
        self._game = game                   # T7: the running game's name, or None (GameWatch on the PC)
        self.resume_after_s = resume_after_s
        self._game_seen = float("-inf")

    async def run(self) -> None:
        """Bring both up in order (llama-server, then the core), then keep them up until cancelled."""
        try:
            for child in self.children:
                if await self._healthy(child.health):
                    child.external = True
                    log.info("run: %s is already running (%s): using it as it is", child.name, child.health)
            game = await self._game_now()
            if game is not None:
                self._pause(game)
            elif not await self._bring_all():
                return
            await self._watch()
        finally:
            await asyncio.to_thread(self.stop)

    async def _bring_all(self) -> bool:
        """Start every child that isn't running yet (at the start, and to come back from a pause)."""
        self.status.state, self.status.game = STARTING, None
        for child in self.children:
            if child.external or (child.proc is not None and child.proc.poll() is None):
                continue
            if not await self._bring_up(child):
                return False
        self.status.state, self.status.reason, self.status.game = RUNNING, None, None
        log.info("run: running")
        return True

    async def _game_now(self) -> str | None:
        if self._game is None:
            return None
        try:
            found = await asyncio.to_thread(self._game)
        except Exception:  # noqa: BLE001 - a failed look is "no game": she stays up
            log.exception("run: looking for a game failed")
            return None
        if found is not None:
            self._game_seen = self._clock()
        return found

    def _pause(self, game: str) -> None:
        """G2: free the GPU while a game runs. Only what umi-run started can be stopped."""
        ours = [c.name for c in self.children if not c.external]
        log.info("run: %s is running: pausing (stopping %s)", game, " and ".join(ours) or "nothing of ours")
        self.status.state, self.status.reason, self.status.game = PAUSED, None, game
        self.stop()
        kept = [c.name for c in self.children if c.external]
        if kept:
            log.warning("run: %s wasn't started by umi-run, so it keeps its VRAM during the game", ", ".join(kept))

    async def _bring_up(self, child: Child, after_crash: bool = False) -> bool:
        """Start ``child`` until it answers /health, at most ``restarts`` times in a row."""
        while child.failures < self.restarts:
            if after_crash and child.name == "core" and self._unmute is not None:
                await asyncio.to_thread(self._unmute)
            why = await self._start(child)
            if why is None:
                child.failures = 0
                return True
            child.failures += 1
            log.warning("run: %s didn't start (%d of %d): %s", child.name, child.failures, self.restarts, why)
            self.status.reason = f"{child.name}: {why}"
        self.status.state = FAILED
        self.status.reason = f"{child.name} didn't start {self.restarts} times; last: {self.status.reason}"
        log.error("run: %s", self.status.reason)
        return False

    async def _start(self, child: Child) -> str | None:
        """Start it and wait for /health. None when it is up, or why it isn't."""
        try:
            child.proc = await asyncio.to_thread(self._spawn, child)
        except OSError as err:
            return f"couldn't start it ({err})"
        log.info("run: started %s (pid %d)", child.name, child.proc.pid)
        deadline = self._clock() + self.start_timeout_s
        while self._clock() < deadline:
            code = child.proc.poll()
            if code is not None:
                return f"it exited with code {code} (see data/logs/{child.name}.log)"
            if await self._healthy(child.health):
                log.info("run: %s is up", child.name)
                return None
            await self._sleep(1.0)
        await asyncio.to_thread(_end, child.proc)
        return f"no answer from {child.health} in {self.start_timeout_s:.0f} s"

    async def _watch(self) -> None:
        while True:
            await self._sleep(self.check_every_s)
            game = await self._game_now()
            if self.status.state == PAUSED:
                if game is not None:
                    self.status.game = game
                elif self._clock() - self._game_seen >= self.resume_after_s:
                    log.info("run: no game for %.0f s: resuming", self.resume_after_s)
                    if not await self._bring_all():
                        return
                continue
            if game is not None:
                self._pause(game)
                continue
            for child in self.children:
                if child.external or child.proc is None:
                    continue
                code = child.proc.poll()
                if code is None:
                    continue
                log.warning("run: %s exited (code %s): starting it again", child.name, code)
                self.status.restarts[child.name] = self.status.restarts.get(child.name, 0) + 1
                self.status.state, self.status.reason = STARTING, f"{child.name} exited (code {code})"
                if not await self._bring_up(child, after_crash=True):
                    return
                self.status.state, self.status.reason = RUNNING, None

    def stop(self) -> None:
        """End what we started, the core first. Her conversation is already on disk (saved after every turn,
        C5). A core ended this way can't end a mute (T5), so a mute of hers is undone after it."""
        for child in reversed(self.children):
            if child.proc is not None and not child.external and child.proc.poll() is None:
                log.info("run: stopping %s (pid %d)", child.name, child.proc.pid)
                _end(child.proc)
                if child.name == "core" and self._unmute is not None:
                    self._unmute()
            child.proc = None


def _end(proc: Proc, wait_s: float = 10.0) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=wait_s)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=wait_s)


# --------------------------------------------------------------------------- the real thing


def children(settings: Settings, python: str = sys.executable) -> list[Child]:
    run = settings.run
    llama = list(run.llama_command)
    llama[0] = str((REPO_DIR / llama[0]).resolve()) if not Path(llama[0]).is_absolute() else llama[0]
    core = [python, "-m", "uvicorn", "umi.app:app", "--app-dir", "backend", "--host", "127.0.0.1",
            "--port", str(run.core_port)]
    return [Child("llama-server", llama, settings.llm.url.rstrip("/") + "/health"),
            Child("core", core, f"http://127.0.0.1:{run.core_port}/health")]


class Spawner:
    """Hidden processes, output to ``data/logs/<name>.log``, tied to umi-run by a Windows job object."""

    def __init__(self, logs_dir: Path):
        self.logs_dir = logs_dir
        self._job = _kill_on_close_job()

    def __call__(self, child: Child) -> Proc:
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        out = open(self.logs_dir / f"{child.name}.log", "ab")     # noqa: SIM115 - the child keeps writing it
        out.write(f"\n--- umi-run started {child.name} at {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n".encode())
        out.flush()
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        try:
            proc = subprocess.Popen(child.command, cwd=REPO_DIR, stdout=out, stderr=subprocess.STDOUT,
                                    stdin=subprocess.DEVNULL, env=env,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        finally:
            out.close()                                          # the child has its own handle
        if self._job is not None:
            self._job.add(proc)
        return proc


class _Job:
    def __init__(self, kernel32: Any, handle: int):
        self._kernel32, self._handle = kernel32, handle

    def add(self, proc: subprocess.Popen) -> None:
        handle = getattr(proc, "_handle", None)
        if handle is None or not self._kernel32.AssignProcessToJobObject(self._handle, int(handle)):
            log.warning("run: couldn't tie pid %d to umi-run: it may outlive a hard kill", proc.pid)


def _kill_on_close_job() -> _Job | None:
    """A job object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE: when umi-run's process ends, however it ends,
    Windows ends the children too. None off Windows."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in ("ReadOps", "WriteOps", "OtherOps", "ReadBytes",
                                                          "WriteBytes", "OtherBytes")]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("Io", IoCounters), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]

    handle = kernel32.CreateJobObjectW(None, None)
    if not handle:
        log.warning("run: no job object (error %d): children may outlive a hard kill", ctypes.get_last_error())
        return None
    info = Extended()
    info.Basic.LimitFlags = 0x2000                         # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not kernel32.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)):  # 9 = Extended
        log.warning("run: job object setup failed (error %d)", ctypes.get_last_error())
        return None
    return _Job(kernel32, handle)


async def http_healthy(url: str) -> bool:
    import httpx

    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            return (await client.get(url)).status_code == 200
    except httpx.HTTPError:
        return False


def _unmute_mic() -> None:
    from umi.audio import load_audio

    try:
        audio = load_audio()
        undone = audio.undo_her_mute() if audio is not None else None
        if undone is not None:
            log.info("run: turning the mic back on (the core stopped while she had it muted) → %s",
                     "ok" if undone else "failed")
    except Exception:  # noqa: BLE001 - pycaw missing: nothing was muted by her either
        log.exception("run: couldn't turn the mic back on")


def create_app(supervisor: Supervisor):
    """The /status endpoint, with the core's Origin rule (design: Auth, contract section 3)."""
    from fastapi.middleware.cors import CORSMiddleware

    from umi.app import APP_ORIGINS

    @contextlib.asynccontextmanager
    async def lifespan(app):
        task = asyncio.create_task(supervisor.run(), name="umi-run")
        yield
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    app = FastAPI(title="umi-run", lifespan=lifespan)
    app.add_middleware(CORSMiddleware, allow_origins=list(APP_ORIGINS), allow_methods=["GET"], allow_headers=["*"])

    @app.get("/status")
    async def status(request: Request):
        origin = request.headers.get("origin")
        if origin is not None and origin not in APP_ORIGINS:
            return JSONResponse({"detail": "origin not allowed"}, status_code=403)
        return supervisor.status.json()

    return app


def main() -> None:
    settings = Settings.load()
    logs = REPO_DIR / settings.run.logs_dir
    logs.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=logs / "umi-run.log", level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    python = sys.executable
    if python.lower().endswith("pythonw.exe"):              # the core logs to a file: python.exe, hidden, is fine
        python = python[: -len("pythonw.exe")] + "python.exe"
    from umi.games import GameWatch

    game = GameWatch(settings.run.game_folders) if settings.run.pause_for_games else None
    supervisor = Supervisor(children(settings, python), Spawner(logs), http_healthy,
                            restarts=settings.run.restarts, start_timeout_s=settings.run.start_timeout_s,
                            check_every_s=settings.run.check_every_s, unmute=_unmute_mic, game=game,
                            resume_after_s=settings.run.resume_after_s)
    import uvicorn

    log.info("run: umi-run starting; /status on 127.0.0.1:%d", settings.run.status_port)
    uvicorn.run(create_app(supervisor), host="127.0.0.1", port=settings.run.status_port, log_config=None)


if __name__ == "__main__":
    main()
