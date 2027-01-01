"""The PC's sound: the main volume and the mic's mute (T5, design D4, contract section 8).

    audio = Audio(WindowsEndpoints())
    audio.volume("up")                      # Level(40, 30): now 40 %, was 30 %
    audio.volume("30")                      # Level(30, 40)
    audio.mute_mic(True)                    # True: every default mic is muted in Windows

Windows calls live in ``WindowsEndpoints`` (pycaw, Gabox approved it 2026-12-18); tests use a fake.
The volume is the default output device's master volume, as the Windows volume mixer shows it (0-100).
The mic is the default capture device for both roles (multimedia and communications: Discord can use the
second), muted in Windows itself, so no app hears the room while Gabox steps away.
"""
from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from umi.settings import REPO_DIR

log = logging.getLogger("umi.audio")

STEP = 10                   # "sube el volumen": +10, like a few presses of the volume key
MUTED_BY_HER = REPO_DIR / "data" / "mic_muted"
MAX_MUTE_S = 4 * 3600       # a mute longer than this is cut to 4 hours: the mic never stays off for a day


class Endpoints(Protocol):
    def get_volume(self) -> float: ...                 # 0-100
    def set_volume(self, percent: float) -> None: ...
    def set_mic_mute(self, muted: bool) -> int: ...    # how many mic devices it changed


@dataclass(frozen=True)
class Level:
    now: int
    before: int


class Audio:
    """``marker``: a file that exists while she keeps the mic muted, so umi-run knows whether a core that stopped
    left a mute of hers behind. Without it umi-run also undid a mute the user made in Windows (2026-12-31)."""

    def __init__(self, endpoints: Endpoints, marker: Path | None = None):
        self.endpoints = endpoints
        self.marker = marker

    def volume(self, how: str) -> Level | None:
        """``up``, ``down`` or a level ``0``-``100``. None when Windows refused (logged)."""
        try:
            before = round(self.endpoints.get_volume())
            if how == "up":
                target = before + STEP
            elif how == "down":
                target = before - STEP
            else:
                target = int(how)
            target = max(0, min(100, target))
            if target != before:
                self.endpoints.set_volume(target)
            return Level(target, before)
        except Exception:  # noqa: BLE001 - she says it didn't work
            log.exception("audio: setting the volume (%s) failed", how)
            return None

    def mute_mic(self, muted: bool) -> bool:
        try:
            if muted:
                self._mark(True)                    # first: a crash right after muting must not leave it muted
            ok = self.endpoints.set_mic_mute(muted) > 0
            if ok != muted:                         # unmuted, or there was nothing to mute
                self._mark(False)
            return ok
        except Exception:  # noqa: BLE001
            log.exception("audio: %s the mic failed", "muting" if muted else "unmuting")
            return False

    def _mark(self, muted: bool) -> None:
        if self.marker is None:
            return
        if muted:
            self.marker.parent.mkdir(parents=True, exist_ok=True)
            self.marker.touch()
        else:
            self.marker.unlink(missing_ok=True)

    def undo_her_mute(self) -> bool | None:
        """Turn the mic back on only if she muted it; None when she didn't (umi-run, after the core stopped)."""
        if self.marker is None or not self.marker.exists():
            return None
        return self.mute_mic(False)


class WindowsEndpoints:
    """The real thing, through Windows Core Audio (pycaw). Each call runs in a worker thread
    (``asyncio.to_thread``), so it first sets up COM for that thread (once per thread; never torn down, since
    COM objects may still be released later by the garbage collector)."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise OSError("WindowsEndpoints needs Windows")
        import comtypes
        from pycaw.pycaw import AudioUtilities

        self._comtypes: Any = comtypes
        self._utils: Any = AudioUtilities

    def _speakers(self) -> Any:
        self._comtypes.CoInitialize()
        return self._utils.GetSpeakers().EndpointVolume

    def get_volume(self) -> float:
        return float(self._speakers().GetMasterVolumeLevelScalar()) * 100

    def set_volume(self, percent: float) -> None:
        self._speakers().SetMasterVolumeLevelScalar(max(0.0, min(100.0, percent)) / 100, None)

    def set_mic_mute(self, muted: bool) -> int:
        from pycaw.constants import CLSID_MMDeviceEnumerator, EDataFlow, ERole
        from pycaw.pycaw import IMMDeviceEnumerator

        com = self._comtypes
        com.CoInitialize()
        devices = com.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, com.CLSCTX_INPROC_SERVER)
        seen: set[str] = set()
        changed = 0
        for role in (ERole.eMultimedia.value, ERole.eCommunications.value):
            try:
                device = devices.GetDefaultAudioEndpoint(EDataFlow.eCapture.value, role)
            except Exception:  # noqa: BLE001 - COMError: no mic for this role
                continue
            found = self._utils.CreateDevice(device)
            if found is None or found.id in seen:
                continue
            seen.add(found.id)
            found.EndpointVolume.SetMute(1 if muted else 0, None)
            changed += 1
        return changed


def load_audio() -> Audio | None:
    """The PC's sound, or None off Windows (tests, CI)."""
    if sys.platform != "win32":
        return None
    return Audio(WindowsEndpoints(), MUTED_BY_HER)
