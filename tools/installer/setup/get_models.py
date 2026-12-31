"""First start on another PC: download her models and her example face, then write her settings.

Run by setup.ps1 with the new venv's Python, from the install folder. What to get, and from which revision, is in
downloads.json. A file that is already there and complete isn't downloaded again, so running it twice is safe.
Nothing is sent anywhere: these are plain downloads from Hugging Face and GitHub.

    backend\\.venv\\Scripts\\python.exe setup\\get_models.py --name Ana [--no-voice] [--no-face]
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
                raise SystemExit(f"Couldn't download {what}. Check the internet and start Umi again: "
                                 "it goes on from here.") from err
            time.sleep(5 * attempt)


def hugging_face(entry: dict) -> None:
    from huggingface_hub import snapshot_download

    print(f"  {entry['repo']} ({entry['license']})")
    dest = HOME / entry["to"]
    retry(entry["repo"], lambda: snapshot_download(entry["repo"], revision=entry["revision"], local_dir=str(dest),
                                                   allow_patterns=entry["files"], max_workers=4))
    for name in entry["files"] or []:
        if not (dest / name).is_file():
            raise SystemExit(f"{entry['repo']}: {name} is missing after the download")


def face(entry: dict) -> None:
    print("  Mao, her example face (Live2D Inc.'s sample data)")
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


def write_settings(name: str, voice: bool) -> None:
    """backend/settings.yaml, unless there is one: the tester's own changes stay."""
    path = HOME / "backend" / "settings.yaml"
    if path.exists():
        print("  backend\\settings.yaml is already there: left as it is")
        return
    lines = ["# Written by the setup. Every setting and its default: backend\\umi\\settings.py",
             f"user_name: {json.dumps(clean_name(name), ensure_ascii=False)}",
             f"voice: {'true' if voice else 'false'}",
             "tts:", "  model: models/tts",
             "stt:", "  model: models/whisper-small",
             "run:", "  start_timeout_s: 900      # a slow disk needs minutes to load her"]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def clean_name(name: str) -> str:
    """The name goes into her prompt: one short line, no braces (they mark the prompt's blanks)."""
    return " ".join(name.replace("{", "").replace("}", "").split())[:40] or "friend"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", default=os.environ.get("UMI_USER_NAME", ""), help="what she calls the user")
    ap.add_argument("--no-voice", action="store_true", help="text only: no voice and hearing models")
    ap.add_argument("--no-face", action="store_true", help="don't download the example face")
    args = ap.parse_args()
    todo = json.loads((SETUP / "downloads.json").read_text(encoding="utf-8"))
    for entry in todo["huggingface"]:
        if not (args.no_voice and entry["needs_voice"]):
            hugging_face(entry)
    if not args.no_face:
        face(todo["mao"])
    write_settings(args.name, voice=not args.no_voice)
    return 0


if __name__ == "__main__":
    sys.exit(main())
