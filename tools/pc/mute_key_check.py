"""N1 PC check: the mute key turns only Umi's mic off, with another window in front (Windows only, no model needed).

A small stand-in for the core listens on port 8799 and counts what the app sends. Build and start the app against it:

    $env:VITE_CORE_URL = "ws://127.0.0.1:8799/ws"; $env:UMI_HOME = "$PWD\\none"     # so it doesn't start umi-run
    python tools\\pc\\mute_key_check.py                    # then start the app; it waits for it
    python tools\\pc\\mute_key_check.py --key ctrl+f8      # after choosing that key in the chat

It puts a small window of its own in front, presses the key like a keyboard would, and checks: the first press turns her mic on and sound
arrives, the second turns it off and none does, two quick presses end where they began, and Windows' own mute (the one
every app shares) never changes. Don't type while it runs.
"""
from __future__ import annotations

import argparse
import asyncio
import ctypes
import subprocess
import sys

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

PORT = 8799
OTHER_WINDOW = ("import tkinter; w = tkinter.Tk(); w.title('Another window'); w.attributes('-topmost', True); "
                "w.focus_force(); w.mainloop()")
VK = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "pause": 0x13, "scrolllock": 0x91,
      **{f"f{n}": 0x6F + n for n in range(1, 25)}}


class Heard:
    def __init__(self) -> None:
        self.app = asyncio.Event()
        self.mic: list[bool] = []       # every mic.set, in order
        self.frames = 0


def press(key: str) -> None:
    codes = [VK.get(k) or ord(k.upper()) for k in key.lower().split("+")]
    for code in codes:
        ctypes.windll.user32.keybd_event(code, 0, 0, 0)
    for code in reversed(codes):
        ctypes.windll.user32.keybd_event(code, 0, 2, 0)


def windows_mic_muted() -> bool:
    from pycaw.pycaw import AudioUtilities

    return bool(AudioUtilities.CreateDevice(AudioUtilities.GetMicrophone()).EndpointVolume.GetMute())


def front_window() -> str:
    title = ctypes.create_unicode_buffer(200)
    ctypes.windll.user32.GetWindowTextW(ctypes.windll.user32.GetForegroundWindow(), title, 200)
    return title.value


async def check(heard: Heard, key: str) -> bool:
    print("Waiting for the app ...")
    await asyncio.wait_for(heard.app.wait(), 120)
    await asyncio.sleep(3)
    results: list[bool] = []

    def result(name: str, ok: bool, detail: object = "") -> None:
        results.append(ok)
        print(f"{'OK    ' if ok else 'FAILED'} {name} {detail}")

    muted = windows_mic_muted()
    other = subprocess.Popen([sys.executable, "-c", OTHER_WINDOW])
    try:
        await asyncio.sleep(2)
        print(f"In front: {front_window()!r}")
        press(key)
        await asyncio.sleep(3)
        result("first press: her mic is on", heard.mic[-1:] == [True], heard.mic)
        result("sound arrives", heard.frames > 50, f"{heard.frames} frames")
        press(key)
        await asyncio.sleep(1)
        before = heard.frames
        await asyncio.sleep(2)
        result("second press: her mic is off", heard.mic[-1:] == [False], heard.mic)
        result("no more sound", heard.frames == before, f"{heard.frames - before} frames")
        press(key)
        await asyncio.sleep(0.2)
        press(key)
        await asyncio.sleep(3)
        result("two quick presses: on, then off", heard.mic[-2:] == [True, False], heard.mic)
        result("Windows' own mute didn't change", windows_mic_muted() == muted, f"muted: {muted}")
    finally:
        other.terminate()
    return all(results)


async def run(key: str) -> int:
    heard = Heard()
    app = FastAPI()

    @app.websocket("/ws")
    async def core(ws: WebSocket) -> None:
        await ws.accept()
        try:
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes"):
                    heard.frames += 1
                elif '"hello"' in msg["text"]:
                    heard.app.set()
                elif '"mic.set"' in msg["text"]:
                    heard.mic.append('"on":true' in msg["text"])
        except WebSocketDisconnect:
            pass

    server = uvicorn.Server(uvicorn.Config(app, port=PORT, log_level="warning"))
    serving = asyncio.create_task(server.serve())
    try:
        return 0 if await check(heard, key) else 1
    except TimeoutError:
        print("FAILED: the app never connected. Was it built with VITE_CORE_URL?")
        return 1
    finally:
        server.should_exit = True
        await serving


if __name__ == "__main__":
    if sys.platform != "win32":
        sys.exit("This check runs only on Windows.")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", default="ctrl+alt+m", help="the mute key, such as ctrl+alt+m or f8")
    sys.exit(asyncio.run(run(ap.parse_args().key)))
