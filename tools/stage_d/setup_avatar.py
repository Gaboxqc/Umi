"""Stage D setup (task D0): put her placeholder Live2D model and the Live2D runtime in place.

What it installs (nothing of it goes into git, CLAUDE.md hard rules 6 and 8):

    avatar\\placeholder\\           the placeholder model (Gabox chose OpenAmika's model, local only, 2026-12-04)
    frontend\\public\\live2d\\       pixi-legacy.min.js, cubism4.min.js (MIT) and live2dcubismcore.min.js
                                   (Live2D's proprietary, redistributable Cubism Core), served by the app offline

Where the model comes from, first match wins:
    --from <folder>                any Cubism model folder (one *.model3.json)
    reference\\OpenAmika\\avatar\\models\\Amika    if OpenAmika's own setup already downloaded it
    Hugging Face MekaHime/MekaHime_Amika, live2d/Amika/ at the revision OpenAmika pins, every file checked
    against the size and SHA-256 in reference\\OpenAmika\\scripts\\MekaHime_Amika.manifest.json. Needs
    --accept-license: the model is MekaHime's, personal use only, and may not be redistributed.

Her textures are 8192 x 8192 (two of them, ~0.5 GB of VRAM once drawn). With Pillow installed they are
scaled to --texture-size (default 4096, ~128 MB) in the copy; 0 keeps them as they are. The VRAM budget
was 10.9 GB of ~11 GB before the face (docs/DECISIONS.md, C7).

Usage (PowerShell, from the repo root, backend venv active):
    python tools\\stage_d\\setup_avatar.py --accept-license
    python tools\\stage_d\\setup_avatar.py --from D:\\Live2D\\Hiyori\\runtime
    python tools\\stage_d\\setup_avatar.py --check            # only report what is installed
    python tools\\stage_d\\setup_avatar.py --banks-only       # only rewrite umi_banks.json (her expressions)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TARGET = REPO / "avatar" / "placeholder"
RUNTIME = REPO / "frontend" / "public" / "live2d"
OPENAMIKA = REPO / "reference" / "OpenAmika"
VENDOR = ("pixi-legacy.min.js", "cubism4.min.js", "live2dcubismcore.min.js")
HF_REPO, HF_PATH = "MekaHime/MekaHime_Amika", "live2d/Amika/"
LICENSE_NOTE = ("OpenAmika's Live2D model is (c) MekaHime Inc., personal use only, and may not be redistributed\n"
                f"(https://huggingface.co/{HF_REPO}). It stays in avatar\\placeholder\\, which git ignores.")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def manifest() -> tuple[str, dict[str, tuple[int, str]]]:
    """OpenAmika's pinned revision and its live2d/Amika/ files: {relative path: (size, sha256)}."""
    path = OPENAMIKA / "scripts" / "MekaHime_Amika.manifest.json"
    if not path.is_file():
        sys.exit(f"no {path}: clone OpenAmika into reference\\OpenAmika first (CLAUDE.md), or use --from")
    doc = json.loads(path.read_text(encoding="utf-8"))
    files = {k[len(HF_PATH):]: (v[0], v[1]) for k, v in doc["files"].items() if k.startswith(HF_PATH)}
    return doc["revision"], files


def install_runtime() -> bool:
    src = OPENAMIKA / "ui" / "vendor"
    RUNTIME.mkdir(parents=True, exist_ok=True)
    ok = True
    for name in VENDOR:
        if (src / name).is_file():
            shutil.copy2(src / name, RUNTIME / name)
            print(f"  ok  {name}  ({(RUNTIME / name).stat().st_size // 1024} KB)")
        elif (RUNTIME / name).is_file():
            print(f"  ok  {name}  (already there)")
        else:
            print(f"  --  {name}: not found in {src}")
            ok = False
    return ok


def copy_model(src: Path) -> None:
    if not list(src.glob("*.model3.json")):
        sys.exit(f"no *.model3.json directly in {src}")
    if TARGET.exists():
        shutil.rmtree(TARGET)
    shutil.copytree(src, TARGET)
    print(f"  ok  model copied from {src}")


def download_model() -> None:
    try:
        from huggingface_hub import hf_hub_download
    except ImportError:
        sys.exit("huggingface_hub isn't installed: pip install -r backend\\requirements-voice.txt, or use --from")
    revision, files = manifest()
    TARGET.mkdir(parents=True, exist_ok=True)
    cache = REPO / "models" / "hf-cache"
    for i, (rel, (size, digest)) in enumerate(sorted(files.items()), 1):
        dest = TARGET / rel
        if dest.is_file() and dest.stat().st_size == size and sha256(dest) == digest:
            continue
        got = Path(hf_hub_download(HF_REPO, HF_PATH + rel, revision=revision, cache_dir=cache))
        if got.stat().st_size != size or sha256(got) != digest:
            sys.exit(f"{rel}: size or SHA-256 differs from OpenAmika's manifest; nothing more was copied")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(got, dest)
        if i % 20 == 0 or i == len(files):
            print(f"  ..  {i}/{len(files)} files")
    print(f"  ok  {len(files)} files from {HF_REPO} at {revision[:10]}, all checked")


def shrink_textures(size: int) -> None:
    if size <= 0:
        return
    try:
        from PIL import Image
    except ImportError:
        print(f"  !!  Pillow isn't installed: textures kept at full size (pip install pillow, then run again)")
        return
    for png in sorted(TARGET.rglob("*.png")):
        with Image.open(png) as im:
            if max(im.size) <= size:
                continue
            old = im.size
            small = im.resize((size * im.size[0] // max(im.size), size * im.size[1] // max(im.size)),
                              Image.LANCZOS)
        small.save(png, optimize=True)
        print(f"  ok  {png.relative_to(TARGET)}: {old[0]}x{old[1]} -> {small.size[0]}x{small.size[1]}")


# Umi's own choices for the placeholder (written to avatar\placeholder\umi_banks.json, which the card names):
# one clear expression per emotion, and for the thinking and sleeping states. The model's banks.json gives only 3 of them one, and on the PC (2026-12-04)
# her face barely changed between sentences. Only names the model has are written.
UMI_EXPRESSIONS = {
    "happy": "Mouth_Happy", "excited": "StarEyes", "teasing": "Mouth_wwww", "affectionate": "Blush",
    "flustered": "Blush", "surprised": "Shocked", "sad": "Tears", "worried": "Mouth_slightsad",
    "annoyed": "MouthPuffCheek",
    "__thinking__": "Loading",          # the model's own busy_expression; she also looks up and away (D4)
    "__sleeping__": "Sleepy",           # with her sleepy* motions and heavy eyes
}


# And more motions per emotion, so she doesn't repeat the same few while she talks (Gabox, 3.5/5: "more
# body movement and more variety"). Motion name prefixes from the placeholder; only names it has are written.
UMI_MOTIONS = {
    "neutral": ("neutral", "firm"), "happy": ("happy1", "happy2", "relieved", "relived"),
    "excited": ("happy3", "proud", "awe"), "teasing": ("playful", "tsun", "pout"),
    "affectionate": ("caring", "shy1"), "flustered": ("shy", "embarrased", "embarrrased"),
    "surprised": ("surprise", "awe"), "sad": ("sad", "lonely"), "worried": ("worried", "anxiety", "fear1"),
    "annoyed": ("annoyed", "pout", "tsun", "angry1"),
}


def write_umi_banks() -> None:
    have = {p.name[: -len(".exp3.json")] for p in TARGET.rglob("*.exp3.json")}
    motions = sorted(p.name[: -len(".motion3.json")] for p in TARGET.rglob("*.motion3.json"))
    banks = {key: {"emotes": [{"name": name, "likelihood": 100}]}
             for key, name in UMI_EXPRESSIONS.items() if name in have}
    for key, prefixes in UMI_MOTIONS.items():
        moves = [m for m in motions if m.lower().startswith(prefixes)]
        if moves:
            banks.setdefault(key, {})["movements"] = [{"name": m, "likelihood": 100} for m in moves]
    path = TARGET / "umi_banks.json"
    path.write_text(json.dumps({"config": {}, "banks": banks}, indent=2), encoding="utf-8")
    print(f"  ok  umi_banks.json: {sum('emotes' in b for b in banks.values())} expressions, "
          f"{sum(len(b.get('movements', [])) for b in banks.values())} motions for her emotions and states"
          + (f" (missing in this model: {', '.join(sorted(set(UMI_EXPRESSIONS) - set(banks)))})"
             if not set(UMI_EXPRESSIONS) <= set(banks) else ""))


def check() -> int:
    models = sorted(TARGET.glob("*.model3.json")) if TARGET.is_dir() else []
    print(f"model:   {models[0].relative_to(REPO) if models else 'none in avatar/placeholder'}")
    if models:
        motions = list(TARGET.rglob("*.motion3.json"))
        exps = list(TARGET.rglob("*.exp3.json"))
        banks = TARGET / "banks.json"
        print(f"         {len(motions)} motions, {len(exps)} expressions, banks.json: {'yes' if banks.is_file() else 'no'}")
        try:
            from PIL import Image
            for png in sorted(TARGET.rglob("*.png")):
                with Image.open(png) as im:
                    print(f"         {png.relative_to(TARGET)}: {im.size[0]}x{im.size[1]}")
        except ImportError:
            pass
    for name in VENDOR:
        print(f"runtime: {name}: {'ok' if (RUNTIME / name).is_file() else 'missing'}")
    return 0 if models and all((RUNTIME / n).is_file() for n in VENDOR) else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="source", type=Path, help="a Cubism model folder to copy instead")
    ap.add_argument("--accept-license", action="store_true", help="accept the model's personal-use license")
    ap.add_argument("--texture-size", type=int, default=4096, help="largest texture side; 0 keeps them")
    ap.add_argument("--check", action="store_true", help="only report what is installed")
    ap.add_argument("--banks-only", action="store_true", help="only (re)write avatar\\placeholder\\umi_banks.json")
    args = ap.parse_args()
    os.chdir(REPO)
    if args.check:
        return check()
    if args.banks_only:
        write_umi_banks()
        return 0

    print("Live2D runtime -> frontend\\public\\live2d")
    runtime_ok = install_runtime()
    print("Placeholder model -> avatar\\placeholder")
    if args.source:
        copy_model(args.source)
    elif (OPENAMIKA / "avatar" / "models" / "Amika").is_dir():
        copy_model(OPENAMIKA / "avatar" / "models" / "Amika")
    else:
        print(LICENSE_NOTE)
        if not args.accept_license:
            print("Run again with --accept-license to download it.")
            return 1
        download_model()
    shrink_textures(args.texture_size)
    write_umi_banks()
    print()
    return check() or (0 if runtime_ok else 1)


if __name__ == "__main__":
    sys.exit(main())
