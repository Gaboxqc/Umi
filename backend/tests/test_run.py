"""umi-run (T6): the supervisor with fake processes and a fake /health."""
from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from umi.run import FAILED, PAUSED, RUNNING, STARTING, Child, Supervisor, children, create_app
from umi.settings import Settings
from test_turns import run


class FakeProc:
    next_pid = 100

    def __init__(self, name: str, world: "World"):
        FakeProc.next_pid += 1
        self.pid = FakeProc.next_pid
        self.name = name
        self.world = world
        self.code: int | None = None

    def poll(self):
        return self.code

    def terminate(self):
        self.code = 1
        self.world.stopped.append(self.name)

    def kill(self):
        self.code = -9

    def wait(self, timeout=None):
        return self.code


class World:
    """What runs on the fake PC: which /health answers, which starts fail."""

    def __init__(self, up_already=(), broken=(), slow=()):
        self.up = set(up_already)
        self.broken = dict(broken)          # name -> how many starts fail before one works
        self.slow = set(slow)               # never answers /health
        self.started: list[str] = []
        self.stopped: list[str] = []
        self.procs: dict[str, FakeProc] = {}
        self.unmuted = 0

    def spawn(self, child: Child) -> FakeProc:
        proc = FakeProc(child.name, self)
        self.started.append(child.name)
        self.procs[child.name] = proc
        if self.broken.get(child.name, 0) > 0:
            self.broken[child.name] -= 1
            proc.code = 3                   # exits at once
        return proc

    async def healthy(self, url: str) -> bool:
        name = "core" if ":8765" in url else "llama-server"
        if name in self.up:
            return True
        proc = self.procs.get(name)
        return proc is not None and proc.code is None and name not in self.slow

    def unmute(self):
        self.unmuted += 1


def kids():
    return children(Settings(), python="python.exe")


async def no_wait(_seconds):
    await asyncio.sleep(0)


def supervisor(world: World, **kw) -> Supervisor:
    return Supervisor(kids(), world.spawn, world.healthy, unmute=world.unmute, sleep=no_wait, **kw)


async def until(check, steps=400):
    for _ in range(steps):
        if check():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("never happened")


def test_children_commands():
    llama, core = kids()
    assert llama.command[0].endswith("llama-server.exe") and "--port" in llama.command
    assert llama.health == "http://127.0.0.1:8080/health"
    assert core.command[:3] == ["python.exe", "-m", "uvicorn"] and core.command[-1] == "8765"
    assert core.health == "http://127.0.0.1:8765/health"


def test_starts_both_in_order_and_stops_them():
    async def main():
        world = World()
        sup = supervisor(world)
        task = asyncio.create_task(sup.run())
        await until(lambda: sup.status.state == RUNNING)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return world, sup
    world, sup = run(main())
    assert world.started == ["llama-server", "core"]
    assert world.stopped == ["core", "llama-server"]        # the core first
    assert world.unmuted == 1                               # the mic is never left muted by a stopped core


def test_one_already_running_is_used_and_left_alone():
    async def main():
        world = World(up_already={"llama-server"})
        sup = supervisor(world)
        task = asyncio.create_task(sup.run())
        await until(lambda: sup.status.state == RUNNING)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return world
    world = run(main())
    assert world.started == ["core"] and world.stopped == ["core"]


def test_a_crashed_core_comes_back_and_the_mic_is_turned_on():
    async def main():
        world = World()
        sup = supervisor(world)
        task = asyncio.create_task(sup.run())
        await until(lambda: sup.status.state == RUNNING)
        world.procs["core"].code = -1073741819              # it crashed
        await until(lambda: world.started.count("core") == 2 and sup.status.state == RUNNING)
        unmuted_on_restart = world.unmuted
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return world, sup, unmuted_on_restart
    world, sup, unmuted = run(main())
    assert unmuted == 1 and sup.status.restarts == {"core": 1}


def test_three_failed_starts_and_it_says_why():
    async def main():
        world = World(broken={"core": 5})
        sup = supervisor(world)
        await sup.run()
        return world, sup
    world, sup = run(main())
    assert world.started == ["llama-server", "core", "core", "core"]
    assert sup.status.state == FAILED and "core didn't start 3 times" in sup.status.reason
    assert "exited with code 3" in sup.status.reason
    assert world.stopped == ["llama-server"]                # what did start is stopped again


def test_a_failed_start_then_a_good_one():
    async def main():
        world = World(broken={"llama-server": 2})
        sup = supervisor(world)
        task = asyncio.create_task(sup.run())
        await until(lambda: sup.status.state == RUNNING)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return world
    assert run(main()).started == ["llama-server", "llama-server", "llama-server", "core"]


def test_no_answer_in_time_counts_as_a_failed_start():
    ticks = iter(range(10_000))

    async def main():
        world = World(slow={"core"})
        sup = Supervisor(kids(), world.spawn, world.healthy, unmute=world.unmute, sleep=no_wait,
                         start_timeout_s=5, clock=lambda: next(ticks))
        await sup.run()
        return world, sup
    world, sup = run(main())
    assert sup.status.state == FAILED and "no answer from http://127.0.0.1:8765/health" in sup.status.reason
    assert world.started.count("core") == 3


def test_status_endpoint_and_origin_rule():
    world = World(broken={"core": 9})
    sup = supervisor(world)
    with TestClient(create_app(sup)) as client:
        body = client.get("/status").json()
        assert body["state"] in (STARTING, FAILED) and body["game"] is None
        assert client.get("/status", headers={"Origin": "http://tauri.localhost"}).status_code == 200
        assert client.get("/status", headers={"Origin": "https://evil.example"}).status_code == 403


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


async def ticking(clock, step=1.0):
    async def sleep(_seconds):
        clock.now += step
        await asyncio.sleep(0)
    return sleep


def test_a_game_pauses_both_and_they_come_back_after_it_closes():
    async def main():
        world, clock, game = World(), Clock(), {"name": None}
        sup = Supervisor(kids(), world.spawn, world.healthy, unmute=world.unmute, sleep=await ticking(clock),
                         clock=clock, game=lambda: game["name"], resume_after_s=10)
        task = asyncio.create_task(sup.run())
        await until(lambda: sup.status.state == RUNNING)
        game["name"] = "eldenring.exe"
        await until(lambda: sup.status.state == PAUSED)
        paused = (dict(sup.status.json()), list(world.stopped))
        game["name"] = None
        closed_at = clock.now
        await until(lambda: sup.status.state != PAUSED)
        assert sup.status.game is None                        # coming back: the game is gone
        await until(lambda: sup.status.state == RUNNING)
        back_after = clock.now - closed_at
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return world, paused, back_after
    world, (status, stopped), back_after = run(main())
    assert status == {"state": "paused", "reason": None, "game": "eldenring.exe"}
    assert stopped == ["core", "llama-server"]
    assert world.started == ["llama-server", "core", "llama-server", "core"]
    assert back_after >= 10


def test_a_game_already_running_at_start_starts_nothing():
    async def main():
        world, clock = World(), Clock()
        sup = Supervisor(kids(), world.spawn, world.healthy, sleep=await ticking(clock), clock=clock,
                         game=lambda: "VALORANT.exe")
        task = asyncio.create_task(sup.run())
        await until(lambda: sup.status.state == PAUSED)
        for _ in range(20):
            await asyncio.sleep(0)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return world, sup
    world, sup = run(main())
    assert world.started == [] and sup.status.game == "VALORANT.exe"


def test_a_paused_child_is_not_a_crash():
    async def main():
        world, clock, game = World(), Clock(), {"name": None}
        sup = Supervisor(kids(), world.spawn, world.healthy, sleep=await ticking(clock), clock=clock,
                         game=lambda: game["name"])
        task = asyncio.create_task(sup.run())
        await until(lambda: sup.status.state == RUNNING)
        game["name"] = "HaloInfinite.exe"
        await until(lambda: sup.status.state == PAUSED)
        for _ in range(30):
            await asyncio.sleep(0)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return world, sup
    world, sup = run(main())
    assert world.started == ["llama-server", "core"] and sup.status.restarts == {}


def test_a_failing_game_check_keeps_her_up():
    def broken():
        raise PermissionError("no process list")

    async def main():
        world = World()
        sup = Supervisor(kids(), world.spawn, world.healthy, sleep=no_wait, game=broken)
        task = asyncio.create_task(sup.run())
        await until(lambda: sup.status.state == RUNNING)
        for _ in range(20):
            await asyncio.sleep(0)
        state = sup.status.state
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return state
    assert run(main()) == RUNNING
