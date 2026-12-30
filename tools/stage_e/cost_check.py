"""Stage E S8 check: what she costs on the desktop and how fast she answers (requirements R1-R3).

    python tools\\stage_e\\cost_check.py --minutes 5

Run it with the app open (npm run tauri dev or the installed app) and umi-run running. For the first minutes leave
her alone (idle CPU), then talk to her a few times by voice before it ends. Every 2 s it reads the GPU's used memory
(nvidia-smi), the RAM and CPU of the app (umi.exe and its WebView2 processes), the core and umi-run (pythonw) and
llama-server. At the end it prints peaks and averages, and the voice-to-voice times ("words→first audio") the core
logged in data\\logs\\core.log while it ran. Frame rate: read the fps the dev build shows under her face while she
speaks (D5). Changes nothing.

Pass: VRAM peak within about 11 GB (R2), voice-to-voice median 2.5 s or less (R1), fps 30 or more while she speaks (R3,
by eye). Idle CPU is logged, not gated.
"""
from __future__ import annotations

import argparse
import re
import statistics
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import psutil

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))

from umi.settings import Settings  # noqa: E402

GROUPS = ("app", "core+umi-run", "llama-server")


def vram_mb() -> int | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10, check=True)
        return int(out.stdout.split()[0])
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def group_of(p: psutil.Process) -> str | None:
    name = (p.name() or "").lower()
    if name == "umi.exe":
        return "app"
    if name == "msedgewebview2.exe":
        for parent in p.parents():
            if (parent.name() or "").lower() == "umi.exe":
                return "app"
        return None
    if name.startswith("llama-server"):
        return "llama-server"
    if name in ("pythonw.exe", "python.exe"):
        line = " ".join(p.cmdline()).lower()
        if "umi.run" in line or "umi.app" in line:
            return "core+umi-run"
    return None


def voice_times(since: datetime) -> list[float]:
    log = REPO / Settings.load().run.logs_dir / "core.log"
    if not log.is_file():
        return []
    times = []
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d).*words→first audio (\d+\.\d+) s", line)
        if m and datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S") >= since:
            times.append(float(m.group(2)))
    return times


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--minutes", type=float, default=5)
    args = ap.parse_args()
    since = datetime.now().replace(microsecond=0)
    procs: dict[int, tuple[psutil.Process, str]] = {}
    ram: dict[str, list[float]] = {g: [] for g in GROUPS}
    cpu: dict[str, list[float]] = {g: [] for g in GROUPS}
    vram: list[int] = []
    end = time.monotonic() + args.minutes * 60
    print(f"Watching for {args.minutes:g} min from {since:%H:%M:%S}. Leave her alone first, then talk to her.")
    while time.monotonic() < end:
        for p in psutil.process_iter():
            if p.pid in procs:
                continue
            try:
                group = group_of(p)
            except (psutil.Error, OSError):
                continue
            if group:
                p.cpu_percent(None)               # starts its CPU count
                procs[p.pid] = (p, group)
        time.sleep(2)
        sums = {g: [0.0, 0.0] for g in GROUPS}
        for pid, (p, group) in list(procs.items()):
            try:
                sums[group][0] += p.memory_info().rss / 2**20
                sums[group][1] += p.cpu_percent(None) / psutil.cpu_count()
            except psutil.Error:
                del procs[pid]
        for g in GROUPS:
            ram[g].append(sums[g][0])
            cpu[g].append(sums[g][1])
        used = vram_mb()
        if used is not None:
            vram.append(used)
    ok = []
    print()
    for g in GROUPS:
        if not any(ram[g]):
            print(f"{g:14} not seen")
            continue
        print(f"{g:14} RAM peak {max(ram[g]):6.0f} MB · CPU mean {statistics.mean(cpu[g]):4.1f}% "
              f"(of the whole PC), first minute {statistics.mean(cpu[g][:30]):4.1f}%")
    if vram:
        ok.append(max(vram) <= 11 * 1024)
        print(f"VRAM (whole GPU) peak {max(vram)} MB, mean {statistics.mean(vram):.0f} MB "
              f"({'PASS' if ok[-1] else 'FAIL'}: about 11 GB or less, R2)")
    else:
        print("VRAM: nvidia-smi gave nothing")
    times = voice_times(since)
    if times:
        ok.append(statistics.median(times) <= 2.5)
        print(f"Voice-to-voice over {len(times)} turns: median {statistics.median(times):.2f} s, worst {max(times):.2f} s "
              f"({'PASS' if ok[-1] else 'FAIL'}: median 2.5 s or less, R1)")
    else:
        print("Voice-to-voice: no spoken turns in core.log while this ran")
    print("Frame rate: read it under her face while she speaks (30 fps or more, R3).")
    return 0 if ok and all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())
