"""Stage B experiment (task B3): can Qwen3-TTS give Umi one voice with audible emotions?

What the Qwen3-TTS release offers (README, 2026): only the 1.7B models follow an `instruct`
(VoiceDesign: a voice from a text description; CustomVoice: preset speakers). The 0.6B models are
Base (3-second voice clone) and CustomVoice (presets), without instruction control. So the plan from
contract section 1 ("voice instruction" per emotion on the 0.6B) can't work as written. This
script tests the replacement:

  1. design: the 1.7B VoiceDesign model makes one short reference clip per emotion and language,
     from the card's `voice.design_prompt_en` plus the emotion's voice instruction. Run it alone on
     the GPU (stop llama-server first): it is a one-off.
  2. speak: the 0.6B Base model clones Umi's voice from the reference clip of each sentence's
     emotion, so the emotion comes from the clip's delivery. Run it with llama-server and Whisper
     loaded, to get real VRAM and speed numbers. `--single-ref neutral` clones every sentence from
     the neutral clip instead, as the no-emotion baseline to compare by ear.

Setup (PowerShell, venv active; downloads are models and libraries):
    pip install torch --index-url https://download.pytorch.org/whl/cu128
    pip install -U qwen-tts soundfile

Usage:
    python tools\\stage_b\\tts_check.py design --out voice\\refs
    python tools\\stage_b\\tts_check.py speak --refs voice\\refs --out $env:TEMP\\umi_tts
    python tools\\stage_b\\tts_check.py speak --refs voice\\refs --out $env:TEMP\\umi_tts_flat --single-ref neutral

Listen to the files in --out and rate: does it sound like one person, and can you hear the emotion?

Fast engine (round 2): upstream qwen-tts ran at 0.5x real time on the RTX 3060. `speak-fast` uses
faster-qwen3-tts (MIT; CUDA-graph decoding, streaming), which replaces qwen-tts in the venv:
    pip uninstall -y qwen-tts
    pip install faster-qwen3-tts
    python tools\\stage_b\\tts_check.py speak-fast --refs voice\\refs --out $env:TEMP\\umi_tts_fast --with-stt large-v3-turbo
`--with-stt` also loads Whisper on the GPU in the same process, so VRAM covers all three models.

One voice per language (round 3): remake a language's clips from one clip Gabox picked, with the
1.7B Base model (offline, llama-server stopped). The old clips go to voice\\refs\\backup_<lang>_<time>\\:
    python tools\\stage_b\\tts_check.py reclone --lang es --source voice\\samples\\transcript\\06_es_worried.wav --source-text "¿Ya comiste algo hoy?"
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))

from umi.prompt import card_path, load_card  # noqa: E402
from umi.reply_parser import EMOTIONS  # noqa: E402

DESIGN_MODEL = "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign"
CLONE_MODEL = "Qwen/Qwen3-TTS-12Hz-0.6B-Base"
LANG_NAMES = {"es": "Spanish", "en": "English"}

# Contract section 1, "Voice instruction (Qwen3-TTS)" column.
VOICE_INSTRUCTIONS = {
    "neutral": "natural, relaxed", "happy": "bright and cheerful",
    "excited": "excited, fast, high energy", "teasing": "playful, teasing, sing-song",
    "affectionate": "soft, warm, caring", "flustered": "flustered, a little quick and shy",
    "surprised": "surprised, rising tone", "sad": "soft, slower, a little sad",
    "worried": "gentle, concerned", "annoyed": "short, mock-grumpy",
}

# Reference lines: one per emotion and language, worded so the delivery fits the emotion.
REF_LINES = {
    "es": {
        "neutral": "Hoy terminé de ordenar los archivos de tu escritorio.",
        "happy": "¡Qué bueno que volviste, te estaba esperando!",
        "excited": "¡No puede ser, hoy salió el episodio nuevo!",
        "teasing": "¿Otra vez te quedaste dormido frente a la pantalla, eh?",
        "affectionate": "Estoy aquí contigo, no tienes que hacerlo todo solo.",
        "flustered": "¿Eh? ¿Yo, linda? N-no digas esas cosas tan de repente.",
        "surprised": "¿En serio? ¡No me lo esperaba para nada!",
        "sad": "Ay, lo siento mucho, eso debió doler bastante.",
        "worried": "¿Seguro que estás bien? Te noto muy cansado.",
        "annoyed": "Hmph, otra vez me dejaste hablando sola.",
    },
    "en": {
        "neutral": "I finished tidying up the files on your desktop today.",
        "happy": "I'm so glad you're back, I was waiting for you!",
        "excited": "No way, the new episode came out today!",
        "teasing": "Fell asleep in front of the screen again, huh?",
        "affectionate": "I'm right here with you, you don't have to do it all alone.",
        "flustered": "Huh? Me, cute? D-don't just say that out of nowhere.",
        "surprised": "Really? I didn't see that coming at all!",
        "sad": "Oh, I'm so sorry, that must have hurt a lot.",
        "worried": "Are you sure you're okay? You seem really tired.",
        "annoyed": "Hmph, you left me talking to myself again.",
    },
}

# Test sentences, in the style of Stage A replies (not the reference lines).
TEST_LINES = [
    ("es", "happy", "¡Por fin volviste! Te extrañé un montón."),
    ("es", "teasing", "¿Me trajiste algo de comer o vienes con las manos vacías?"),
    ("es", "sad", "Lo siento mucho, Gabox, eso suena muy difícil."),
    ("es", "worried", "¿Has comido algo hoy? No quiero que te enfermes."),
    ("es", "excited", "¡Vamos a jugar ahora mismo, ya tengo todo listo!"),
    ("es", "flustered", "N-no te rías, ¡solo me equivoqué un poquito!"),
    ("en", "happy", "Finally, you're back! I missed you a ton."),
    ("en", "teasing", "Did you bring me a snack, or did you come empty-handed?"),
    ("en", "sad", "I'm really sorry, Gabox, that sounds so hard."),
    ("en", "worried", "Have you eaten anything today? I don't want you getting sick."),
    ("en", "excited", "Let's play right now, I've got everything ready!"),
    ("en", "annoyed", "Hmph, you promised you'd sleep early tonight."),
]


def vram_used_mib() -> int | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
        return int(out.strip().splitlines()[0])
    except Exception:
        return None


def load(model_id: str, attn: str):
    import torch
    from qwen_tts import Qwen3TTSModel

    before = vram_used_mib()
    t0 = time.perf_counter()
    model = Qwen3TTSModel.from_pretrained(model_id, device_map="cuda:0", dtype=torch.bfloat16,
                                          attn_implementation=attn)
    after = vram_used_mib()
    print(f"{model_id}: loaded in {time.perf_counter() - t0:.1f} s · VRAM {before} → {after} MiB"
          + (f" (+{after - before} MiB)" if before is not None and after is not None else ""))
    return model, before


def report_peak(before: int | None) -> None:
    import torch
    peak_torch = torch.cuda.max_memory_allocated() / 2**20
    used = vram_used_mib()
    print(f"\ntorch peak allocated: {peak_torch:.0f} MiB · nvidia-smi now: {used} MiB"
          + (f" (+{used - before} MiB over the start)" if before is not None and used is not None else ""))


def design(args) -> int:
    import soundfile as sf

    card = load_card(card_path("umi"))
    base = card["voice"]["design_prompt_en"].rstrip(". ")
    model, before = load(DESIGN_MODEL, args.attn)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    manifest: dict = {"design_prompt_en": base, "model": DESIGN_MODEL, "clips": {}}
    for lang in args.langs.split(","):
        for emotion in EMOTIONS:
            text = REF_LINES[lang][emotion]
            instruct = f"{base}. Speaking {VOICE_INSTRUCTIONS[emotion]}."
            t0 = time.perf_counter()
            wavs, sr = model.generate_voice_design(text=text, language=LANG_NAMES[lang], instruct=instruct)
            took = time.perf_counter() - t0
            path = out / f"{lang}_{emotion}.wav"
            sf.write(str(path), wavs[0], sr)
            seconds = len(wavs[0]) / sr
            manifest["clips"][f"{lang}_{emotion}"] = {"wav": path.name, "text": text, "instruct": instruct}
            print(f"  {path.name}: {seconds:.1f} s of audio in {took:.1f} s")
    (out / "refs.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    report_peak(before)
    print(f"\nReference clips and refs.json in {out}. Listen: same girl in every clip?")
    return 0


def speak(args) -> int:
    import soundfile as sf

    refs_dir = Path(args.refs)
    manifest = json.loads((refs_dir / "refs.json").read_text(encoding="utf-8"))["clips"]
    model, before = load(CLONE_MODEL, args.attn)

    prompts: dict[str, object] = {}

    def prompt_for(lang: str, emotion: str):
        key = f"{lang}_{args.single_ref or emotion}"
        if key not in manifest:
            key = f"{lang}_neutral"
        if key not in prompts:
            clip = manifest[key]
            t0 = time.perf_counter()
            prompts[key] = model.create_voice_clone_prompt(ref_audio=str(refs_dir / clip["wav"]),
                                                           ref_text=clip["text"], x_vector_only_mode=False)
            print(f"  voice prompt {key}: {time.perf_counter() - t0:.2f} s")
        return prompts[key]

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    # Warm-up, so the first measured sentence isn't paying for CUDA setup.
    model.generate_voice_clone(text="Hola.", language="Spanish", voice_clone_prompt=prompt_for("es", "neutral"))

    rows = []
    for i, (lang, emotion, text) in enumerate(TEST_LINES):
        prompt = prompt_for(lang, emotion)
        t0 = time.perf_counter()
        wavs, sr = model.generate_voice_clone(text=text, language=LANG_NAMES[lang], voice_clone_prompt=prompt)
        took = time.perf_counter() - t0
        seconds = len(wavs[0]) / sr
        name = f"{i:02d}_{lang}_{emotion}.wav"
        sf.write(str(out / name), wavs[0], sr)
        rows.append((lang, took, seconds))
        print(f"  {name}: {seconds:.1f} s of audio in {took:.2f} s ({seconds / took:.1f}x real time)")

    for lang in ("es", "en"):
        times = sorted(t for lg, t, _ in rows if lg == lang)
        if times:
            print(f"{lang}: synthesis per sentence median {times[len(times) // 2]:.2f} s, max {times[-1]:.2f} s")
    report_peak(before)
    print(f"\nListen to {out}: one voice? emotions audible? natural Spanish and English?")
    return 0


def to_numpy(chunk):
    import numpy as np
    if hasattr(chunk, "detach"):
        chunk = chunk.detach().float().cpu().numpy()
    return np.asarray(chunk, dtype="float32").reshape(-1)


def rss_mib() -> float | None:
    try:
        import psutil
        return psutil.Process().memory_info().rss / 2**20
    except Exception:
        return None


def speak_fast(args) -> int:
    import numpy as np
    import soundfile as sf

    refs_dir = Path(args.refs)
    manifest = json.loads((refs_dir / "refs.json").read_text(encoding="utf-8"))["clips"]
    start = vram_used_mib()
    if args.with_stt:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from stt_check import add_cuda_dlls
        add_cuda_dlls()
        from faster_whisper import WhisperModel
        stt = WhisperModel(args.with_stt, device="cuda", compute_type="int8_float16")  # keep loaded
        print(f"Whisper {args.with_stt} loaded · VRAM {start} → {vram_used_mib()} MiB ({stt.model.device})")

    from faster_qwen3_tts import FasterQwen3TTS

    before = vram_used_mib()
    t0 = time.perf_counter()
    model = FasterQwen3TTS.from_pretrained(CLONE_MODEL)
    print(f"{CLONE_MODEL} (faster-qwen3-tts): loaded in {time.perf_counter() - t0:.1f} s · "
          f"VRAM {before} → {vram_used_mib()} MiB")
    t0 = time.perf_counter()
    model.warmup(prefill_len=100)
    print(f"warmup (CUDA graph capture): {time.perf_counter() - t0:.1f} s · VRAM {vram_used_mib()} MiB")

    def ref(lang, emotion):
        key = f"{lang}_{args.single_ref or emotion}"
        clip = manifest.get(key) or manifest[f"{lang}_neutral"]
        return str(refs_dir / clip["wav"]), clip["text"]

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    # One untimed sentence per language, so first-call costs don't land on a measured line.
    for lang in ("es", "en"):
        ra, rt = ref(lang, "neutral")
        for _ in model.generate_voice_clone_streaming(text="Hola." if lang == "es" else "Hi.",
                                                      language=LANG_NAMES[lang], ref_audio=ra,
                                                      ref_text=rt, chunk_size=args.chunk):
            pass

    rows = []
    for i, (lang, emotion, text) in enumerate(TEST_LINES):
        ra, rt = ref(lang, emotion)
        t0 = time.perf_counter()
        first, parts, sr = None, [], 24000
        for chunk, sr, _timing in model.generate_voice_clone_streaming(  # noqa: B007  (sr is used after the loop)
                text=text, language=LANG_NAMES[lang], ref_audio=ra, ref_text=rt, chunk_size=args.chunk):
            if first is None:
                first = time.perf_counter() - t0
            parts.append(to_numpy(chunk))
        took = time.perf_counter() - t0
        audio = np.concatenate(parts) if parts else np.zeros(1, dtype="float32")
        seconds = len(audio) / sr
        name = f"{i:02d}_{lang}_{emotion}.wav"
        sf.write(str(out / name), audio, sr)
        rows.append((lang, first or took, took, seconds))
        print(f"  {name}: first audio {first or 0:.2f} s · {seconds:.1f} s of audio in {took:.2f} s "
              f"({seconds / took:.1f}x real time)")

    for lang in ("es", "en"):
        firsts = sorted(f for lg, f, _, _ in rows if lg == lang)
        rtf = sorted(sec / t for lg, _, t, sec in rows if lg == lang)
        if firsts:
            print(f"{lang}: first audio median {firsts[len(firsts) // 2]:.2f} s (max {firsts[-1]:.2f} s) · "
                  f"speed median {rtf[len(rtf) // 2]:.1f}x real time")
    used = vram_used_mib()
    print(f"\nVRAM now {used} MiB" + (f" (+{used - start} MiB over the start)" if start and used else "")
          + (f" · this process RAM {rss_mib():.0f} MiB" if rss_mib() else ""))
    print(f"Listen to {out}.")
    return 0


def reclone(args) -> int:
    """Remake one language's reference clips in the voice of a single source clip (Gabox's pick),
    so every emotion has the same timbre. Each emotion's line comes from REF_LINES, so its wording
    still carries the emotion. The old clips are moved to a backup folder first."""
    import shutil

    import numpy as np
    import soundfile as sf
    import torch
    from faster_qwen3_tts import FasterQwen3TTS
    from umi.engines.tts import max_new_tokens_for

    refs_dir = Path(args.refs)
    manifest_path = refs_dir / "refs.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    source = Path(args.source)
    if not source.exists():
        print(f"No source clip {source}", file=sys.stderr)
        return 1
    lang = args.lang
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = refs_dir / f"backup_{lang}_{stamp}"
    backup.mkdir(parents=True)
    for key, clip in manifest["clips"].items():
        if key.startswith(f"{lang}_") and (refs_dir / clip["wav"]).exists():
            shutil.copy2(refs_dir / clip["wav"], backup / clip["wav"])
    shutil.copy2(manifest_path, backup / "refs.json")
    keep_source = refs_dir / f"{lang}_source.wav"
    shutil.copy2(source, keep_source)
    print(f"Backed up the old {lang} clips to {backup}; source kept as {keep_source.name}")

    before = vram_used_mib()
    t0 = time.perf_counter()
    model = FasterQwen3TTS.from_pretrained(args.model)
    print(f"{args.model}: loaded in {time.perf_counter() - t0:.1f} s · VRAM {before} → {vram_used_mib()} MiB")

    for i, emotion in enumerate(EMOTIONS):
        text = REF_LINES[lang][emotion]
        expected = len(text) / 14.0  # seconds at a normal pace
        for attempt in range(1, 4):
            torch.manual_seed(args.seed + 100 * i + attempt)
            t0 = time.perf_counter()
            wavs, sr = model.generate_voice_clone(text=text, language=LANG_NAMES[lang],
                                                  ref_audio=str(keep_source), ref_text=args.source_text,
                                                  max_new_tokens=max_new_tokens_for(text))
            audio = np.asarray(wavs[0], dtype="float32").reshape(-1)
            seconds = len(audio) / sr
            ok = 0.4 * expected <= seconds <= 2.5 * expected + 1.0
            print(f"  {lang}_{emotion}.wav: {seconds:.1f} s in {time.perf_counter() - t0:.1f} s"
                  f"{'' if ok else f' (expected ~{expected:.1f} s, retrying)'}")
            if ok:
                break
        name = f"{lang}_{emotion}.wav"
        sf.write(str(refs_dir / name), audio, sr)
        manifest["clips"][f"{lang}_{emotion}"] = {
            "wav": name, "text": text, "cloned_from": keep_source.name, "source_text": args.source_text,
            "model": args.model}
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nUpdated {manifest_path}. To undo: copy the files in {backup} back.")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("design", help="make reference clips with the 1.7B VoiceDesign model")
    d.add_argument("--out", default=str(REPO / "voice" / "refs"))
    d.add_argument("--langs", default="es,en")
    s = sub.add_parser("speak", help="speak test lines with the 0.6B Base model, cloning from the clips")
    s.add_argument("--refs", default=str(REPO / "voice" / "refs"))
    s.add_argument("--out", required=True)
    s.add_argument("--single-ref", default=None, help="clone every sentence from this emotion's clip")
    for p in (d, s):
        p.add_argument("--attn", default="sdpa", help="attention: sdpa (default) or flash_attention_2")
    f = sub.add_parser("speak-fast", help="same as speak, with faster-qwen3-tts and streaming")
    f.add_argument("--refs", default=str(REPO / "voice" / "refs"))
    f.add_argument("--out", required=True)
    f.add_argument("--single-ref", default=None)
    f.add_argument("--chunk", type=int, default=8, help="codec steps per streamed chunk (8 ≈ 0.67 s)")
    f.add_argument("--with-stt", default=None, help="also load this Whisper model on the GPU")
    r = sub.add_parser("reclone", help="remake one language's clips in the voice of one source clip")
    r.add_argument("--source", required=True, help="the clip whose voice to keep")
    r.add_argument("--source-text", required=True, help="exactly what the source clip says")
    r.add_argument("--lang", default="es", choices=sorted(LANG_NAMES))
    r.add_argument("--refs", default=str(REPO / "voice" / "refs"))
    r.add_argument("--model", default="Qwen/Qwen3-TTS-12Hz-1.7B-Base",
                   help="clone model; the 1.7B Base is used offline, alone on the GPU")
    r.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()
    return {"design": design, "speak": speak, "speak-fast": speak_fast, "reclone": reclone}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
