"""Collect what the installer carries besides the app, into build/installer/payload (gitignored).

    python tools\\installer\\stage.py --refs voice\\refs

Only named things go in: the core's tracked code and prompts, the pinned library list, the setup scripts, the licences
and her 20 reference clips (one per emotion and language, made by a model). Never settings.yaml, data\\ (her memory),
logs, backups, models or avatar\\placeholder. The run fails if anything unexpected shows up.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "build" / "installer" / "payload"
TRACKED = ("backend/umi", "backend/prompts", "backend/presets", "backend/requirements-lock.txt", "LICENSE", "THIRD_PARTY_NOTICES.md")
ALLOWED = re.compile(r"backend/umi/([a-z0-9_]+/)*[a-z0-9_]+\.py|backend/prompts/[\w.]+|backend/presets/\w+\.yaml"
                     r"|backend/requirements-lock\.txt|LICENSE"
                     r"|THIRD_PARTY_NOTICES\.md|setup/[\w.]+\.(ps1|py|json|txt)|voice/refs/(refs\.json|(es|en)_[a-z]+\.wav)")
PRIVATE = re.compile(rb"C:\\+Users\\+[A-Za-z]|gh[pousr]_[A-Za-z0-9]{20,}|hf_[A-Za-z0-9]{20,}|[\w.]+@gmail\.com")


def tracked(path: str) -> list[str]:
    out = subprocess.run(["git", "ls-files", "-z", "--", path], cwd=REPO, capture_output=True, check=True).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--refs", type=Path, default=REPO / "voice" / "refs", help="her reference clips (refs.json + WAVs)")
    args = ap.parse_args()
    if OUT.exists():
        shutil.rmtree(OUT)
    pairs = [(REPO / rel, rel) for top in TRACKED for rel in tracked(top)]
    pairs += [(REPO / rel, "setup/" + Path(rel).name) for rel in tracked("tools/installer/setup")]
    clips = json.loads((args.refs / "refs.json").read_text(encoding="utf-8"))
    for key, clip in clips["clips"].items():
        pairs.append((args.refs / clip["wav"], f"voice/refs/{key}.wav"))
        clip["wav"] = f"{key}.wav"
    for src, rel in pairs:
        dest = OUT / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dest)
    (OUT / "voice" / "refs" / "refs.json").write_text(json.dumps(clips, ensure_ascii=False, indent=2), encoding="utf-8")

    files = sorted(p for p in OUT.rglob("*") if p.is_file())
    wrong = [p for p in files if not ALLOWED.fullmatch(p.relative_to(OUT).as_posix())]
    private = [p for p in files if p.suffix != ".wav" and PRIVATE.search(p.read_bytes())]
    todo = [p for p in files if p.name == "downloads.json" and b"TODO" in p.read_bytes()]
    for what, found in (("unexpected file", wrong), ("private-looking text", private), ("missing pin", todo)):
        for p in found:
            print(f"!! {what}: {p.relative_to(OUT)}")
    if wrong or private or todo:
        return 1
    if len(clips["clips"]) != 20:
        print(f"!! {len(clips['clips'])} voice clips, expected 20")
        return 1
    print(f"ok  {len(files)} files, {sum(p.stat().st_size for p in files) / 1e6:.1f} MB in {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
