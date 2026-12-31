"""First start on another PC: download her models and her example face, then write her settings.

Run by setup.ps1 with the new venv's Python, from the install folder. What to get, and from which revision, is in
downloads.json. A file that is already there and complete isn't downloaded again, so running it twice is safe.
Nothing is sent anywhere: these are plain downloads from Hugging Face and GitHub.

    backend\\.venv\\Scripts\\python.exe setup\\get_models.py --name Ana --card 12|8 [--no-face]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
import urllib.request
from pathlib import Path

import window

SETUP = Path(__file__).resolve().parent
HOME = SETUP.parent
os.environ.setdefault("HF_HOME", str(HOME / "models" / "hf"))
os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
TRIES = 5


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def retry(what: str, job) -> None:
    for attempt in range(1, TRIES + 1):
        try:
            return job()
        except Exception as err:  # noqa: BLE001 - a dropped connection: the next try goes on where it stopped
            print(f"    {what}: {type(err).__name__}: {err}")
            if attempt == TRIES:
                raise window.fail(f"Couldn't download {what}. Check the internet and try again: "
                                  "it goes on from here.") from err
            time.sleep(5 * attempt)


def hugging_face(entry: dict, bars: type | None = None) -> None:
    from huggingface_hub import snapshot_download

    print(f"  {entry['repo']} ({entry['license']})")
    dest = HOME / entry["to"]
    retry(entry["repo"], lambda: snapshot_download(entry["repo"], revision=entry["revision"], local_dir=str(dest),
                                                   allow_patterns=entry["files"], max_workers=4, tqdm_class=bars))
    for name in entry["files"] or []:
        if not (dest / name).is_file():
            raise window.fail(f"{entry['repo']}: {name} is missing after the download")


def sizes(entry: dict) -> dict[str, int]:
    """Bytes of each file of an entry, asked from Hugging Face."""
    from huggingface_hub import snapshot_download

    found: dict[str, int] = {}

    def ask() -> None:
        for f in snapshot_download(entry["repo"], revision=entry["revision"], local_dir=str(HOME / entry["to"]),
                                   allow_patterns=entry["files"], dry_run=True):
            found[f.filename] = f.file_size or 0

    retry(entry["repo"], ask)
    return found


def bars_for(meter: window.Meter, before: int, dest: Path, files: dict[str, int]) -> type:
    """A stand-in for Hugging Face's progress bars that tells the setup window. ``before``: the bytes of the entries
    already done. Its byte bars count only the files that still have to come, so the ones on disk are added."""
    from huggingface_hub.utils import tqdm

    class Bars(tqdm):
        def __init__(self, *args, **kwargs) -> None:
            self.counts = kwargs.get("unit") == "B"
            self.got = kwargs.get("initial") or 0
            self.start = before + sum(size for name, size in files.items()
                                      if (dest / name).is_file() and (dest / name).stat().st_size == size)
            super().__init__(*args, **kwargs)

        def update(self, n=1):
            self.got += n or 0
            if self.counts:
                meter.show(self.start + self.got)
            return super().update(n)

        def display(self, *args, **kwargs) -> None:      # drawn by the window, not here
            pass

    return Bars


def models(entries: list[dict]) -> None:
    if not window.ON:
        for entry in entries:
            hugging_face(entry)
        return
    window.tell("busy", text="Asking for the list of files")
    files = [sizes(entry) for entry in entries]
    meter, before = window.Meter(sum(sum(f.values()) for f in files)), 0
    for entry, its_files in zip(entries, files, strict=True):
        meter.show(before, entry.get("what", entry["repo"]))
        hugging_face(entry, bars_for(meter, before, HOME / entry["to"], its_files))
        before += sum(its_files.values())
        meter.show(before)


def face(entry: dict) -> None:
    print("  Mao, her example face (Live2D Inc.'s sample data)")
    window.tell("busy", text="Mao, her example face")
    dest = HOME / entry["to"]
    for rel, (size, digest) in entry["files"].items():
        path = dest / rel
        if path.is_file() and path.stat().st_size == size and sha256(path) == digest:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + ".part")

        def get(url: str = entry["base"] + rel, part: Path = part, rel: str = rel, digest: str = digest) -> None:
            with urllib.request.urlopen(url, timeout=60) as reply, part.open("wb") as out:
                shutil.copyfileobj(reply, out)
            if sha256(part) != digest:
                raise OSError(f"{rel} arrived damaged")

        retry(rel, get)
        part.replace(path)
    shutil.copyfile(SETUP / "mao_banks.json", dest / "umi_banks.json")


def first_settings(name: str, voice: bool) -> str:
    """What the first test installer wrote (0.1.0), so an update can tell it from a file the user changed."""
    return "\n".join(["# Written by the setup. Every setting and its default: backend\\umi\\settings.py",
                      f"user_name: {json.dumps(clean_name(name), ensure_ascii=False)}",
                      f"voice: {'true' if voice else 'false'}",
                      "tts:", "  model: models/tts",
                      "stt:", "  model: models/whisper-small",
                      "run:", "  start_timeout_s: 900      # a slow disk needs minutes to load her"]) + "\n"


def write_settings(name: str, card: str) -> None:
    """backend/settings.yaml, unless there is one: the user's own changes stay. An 8 GB card gets backend/presets/8gb.yaml
    with the installed paths added, also when 0.1.0 had made her text only there."""
    import yaml

    path = HOME / "backend" / "settings.yaml"
    if path.exists() and not (card == "8" and path.read_text(encoding="utf-8") == first_settings(name, voice=False)):
        print("  backend\\settings.yaml is already there: left as it is")
        return
    preset = HOME / "backend" / "presets" / "8gb.yaml"
    settings = yaml.safe_load(preset.read_text(encoding="utf-8")) if card == "8" else {}
    ours = {"tts": {"model": "models/tts"}, "stt": {"model": "models/whisper-small"},
            "run": {"start_timeout_s": 900}}            # a slow disk needs minutes to load her
    settings = {"user_name": clean_name(name), "voice": True, **settings}
    for section, values in ours.items():
        settings[section] = {**settings.get(section, {}), **values}
    head = f"# Written by the setup for a card with {card} GB. Every setting and its default: backend\\umi\\settings.py\n"
    path.write_text(head + yaml.safe_dump(settings, sort_keys=False, allow_unicode=True), encoding="utf-8")


def clean_name(name: str) -> str:
    """The name goes into her prompt: one short line, no braces (they mark the prompt's blanks)."""
    return " ".join(name.replace("{", "").replace("}", "").split())[:40] or "friend"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", default=os.environ.get("UMI_USER_NAME", ""), help="what she calls the user")
    ap.add_argument("--card", choices=("12", "8"), default="12", help="GB of the graphics card: 8 gets the smaller brain")
    ap.add_argument("--no-face", action="store_true", help="don't download the example face")
    args = ap.parse_args()
    todo = json.loads((SETUP / "downloads.json").read_text(encoding="utf-8"))
    models([entry for entry in todo["huggingface"] if entry.get("card", args.card) == args.card])
    if not args.no_face:
        face(todo["mao"])
    write_settings(args.name, args.card)
    return 0


if __name__ == "__main__":
    sys.exit(main())
