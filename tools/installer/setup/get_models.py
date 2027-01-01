"""First start on another PC: download her models and her example face, then write her settings.

Run by setup.ps1 with the new venv's Python, from the install folder. What to get, and from which revision, is in
downloads.json. A file that is already there and complete isn't downloaded again, and a half one goes on where it
stopped, so running it twice is safe.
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
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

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


class File(NamedTuple):
    url: str
    path: Path
    size: int
    digest: str                                         # "sha256:..." for the big ones, "git:..." for the small ones


def files_of(entry: dict) -> list[File]:
    """An entry's files as Hugging Face describes them at the pinned revision."""
    from huggingface_hub import HfApi, hf_hub_url

    repo, revision, names = entry["repo"], entry["revision"], entry["files"]
    infos: list = []
    retry(repo, lambda: infos.extend(HfApi().get_paths_info(repo, names, revision=revision)))
    if missing := set(names) - {info.path for info in infos}:
        raise window.fail(f"{repo} has no {', '.join(sorted(missing))}")
    return [File(hf_hub_url(repo, info.path, revision=revision), HOME / entry["to"] / info.path, info.size,
                 f"sha256:{info.lfs.sha256}" if info.lfs else f"git:{info.blob_id}") for info in infos]


def digest(path: Path, kind: str) -> str:
    if kind == "sha256":
        return f"sha256:{sha256(path)}"
    data = path.read_bytes()                            # git's name for a small file
    return "git:" + hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def on_disk(file: File, checked: dict[str, str]) -> bool:
    """Is it there and complete? Its digest is taken once and kept, since the brain takes a while to read."""
    if not file.path.is_file() or file.path.stat().st_size != file.size:
        return False
    key = file.path.relative_to(HOME).as_posix()
    if key not in checked:
        checked[key] = digest(file.path, file.digest.split(":")[0])
    return checked[key] == file.digest


def half(file: File) -> int:
    """Bytes of it that came before."""
    part = file.path.with_name(file.path.name + ".part")
    return min(part.stat().st_size, file.size) if part.is_file() else 0


def fetch(file: File, arrived: Callable[[int], None]) -> None:
    """Downloads a file, going on from its .part: Hugging Face's own downloader starts a file again from zero, and the
    brain is one file of several GB. Gives up after TRIES tries in a row that got no further than before."""
    import httpx

    part = file.path.with_name(file.path.name + ".part")
    part.parent.mkdir(parents=True, exist_ok=True)
    # "identity": Hugging Face compresses small text files otherwise, and those bytes aren't the file's.
    plain = {"Accept-Encoding": "identity"}
    failed, furthest = 0, half(file)
    while True:
        have = part.stat().st_size if part.exists() else 0
        try:
            if have > file.size:
                raise OSError("too long")
            if have < file.size:
                with httpx.stream("GET", file.url, headers=plain | ({"Range": f"bytes={have}-"} if have else {}),
                                  follow_redirects=True, timeout=60) as reply:
                    reply.raise_for_status()
                    if reply.headers.get("Content-Encoding", "identity") != "identity":
                        raise OSError("it came compressed")
                    if reply.status_code != 206:        # the whole file, from the start
                        have = 0
                    with part.open("ab" if have else "wb") as out:
                        for block in reply.iter_raw():      # as it comes: a fixed size would lose a cut block
                            out.write(block)
                            have += len(block)
                            arrived(have)
            if have != file.size or digest(part, file.digest.split(":")[0]) != file.digest:
                if have >= file.size:
                    part.unlink()                       # complete but wrong: it can't be continued
                raise OSError("it arrived damaged" if have >= file.size else "the connection was cut")
            part.replace(file.path)
            return
        except (OSError, httpx.HTTPError) as err:
            if part.exists() and part.stat().st_size > file.size:
                part.unlink()
            failed = 0 if furthest < have < file.size else failed + 1
            furthest = max(furthest, have)
            print(f"    {file.path.name}: {type(err).__name__}: {err}")
            if failed >= TRIES:
                raise window.fail(f"Couldn't download {file.path.name}. Check the internet and try again: "
                                  "it goes on from here.") from err
            time.sleep(5 * max(failed, 1))


def models(entries: list[dict]) -> None:
    window.tell("busy", text="Looking at what is already here")
    record = HOME / "models" / "checked.json"           # digests of the finished files, by path
    checked: dict[str, str] = json.loads(record.read_text(encoding="utf-8")) if record.exists() else {}
    todo = [(entry, file) for entry in entries for file in files_of(entry)]
    missing = [(entry, file) for entry, file in todo if not on_disk(file, checked)]
    total = sum(file.size for _, file in todo)
    # What is already here is counted before the first byte comes, so it never looks like a very fast download.
    done = total - sum(file.size - half(file) for _, file in missing)
    meter = window.Meter(total)
    for entry, file in missing:
        print(f"  {entry['repo']} ({entry['license']}): {file.path.name}")
        start = done - half(file)
        meter.show(done, entry.get("what", entry["repo"]))
        fetch(file, lambda have, start=start: meter.show(start + have))
        done = start + file.size
        meter.show(done)
        checked[file.path.relative_to(HOME).as_posix()] = file.digest
        record.write_text(json.dumps(checked, indent=1), encoding="utf-8")
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(checked, indent=1), encoding="utf-8")
    for entry in entries:
        # What Hugging Face's downloader left there in the first test installers: notes, and halves of files.
        shutil.rmtree(HOME / entry["to"] / ".cache", ignore_errors=True)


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
