"""Stage C check (task C0): compare embedding models for her memory.

``#remember`` facts are written in English, and Gabox talks in Spanish or English, so a Spanish
message must find an English fact. For each candidate model this script reports:

- recall: for ~30 messages (Spanish and English) about something she was told, is the right fact
  the top hit (top-1) or in the top 3?
- separation: the similarity of the right fact vs. the best hit for messages about things never said,
  which sets the similarity floor;
- near-duplicates: the similarity of pairs that say the same fact two ways vs. pairs of different
  facts, which sets the "update instead of add" threshold;
- speed: one message embedded on the GPU (what each turn pays), median of 50;
- VRAM and RAM the model adds (torch's own count, nvidia-smi, process RSS).

Only torch, transformers and huggingface_hub (already in the voice venv) are used. Models download
once into models\\embed\\ (gitignored). Results go to tools\\stage_c\\results\\ (gitignored).

Usage (PowerShell, venv active; start llama-server first so the VRAM numbers are real):
    python tools\\stage_c\\embed_check.py                       # all three models
    python tools\\stage_c\\embed_check.py --models e5-small minilm
    python tools\\stage_c\\embed_check.py --device cpu          # only with Gabox's OK (hard rule 2)
"""
from __future__ import annotations

import argparse
import gc
import json
import statistics
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]

MODELS = {
    # name: (Hugging Face repo, pooling, query prefix, passage prefix)
    "e5-small": ("intfloat/multilingual-e5-small", "mean", "query: ", "passage: "),
    "minilm": ("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", "mean", "", ""),
    "bge-m3": ("BAAI/bge-m3", "cls", "", ""),
}

# What she might have noted with #remember (English, as the model writes them). Invented facts.
FACTS = [
    "User has a dog named Toby.",                              # 0
    "User's favorite food is pupusas.",                        # 1
    "User is learning to play the guitar.",                    # 2
    "User works as a software developer.",                     # 3
    "User's sister is called Ana.",                            # 4
    "User is allergic to peanuts.",                            # 5
    "User plays Elden Ring most evenings.",                    # 6
    "User has an exam on Friday.",                             # 7
    "User drinks coffee without sugar.",                       # 8
    "User's birthday is on March 14.",                         # 9
    "User doesn't like horror movies.",                        # 10
    "User goes to the gym on Mondays and Thursdays.",          # 11
    "User's best friend is named Carlos.",                     # 12
    "User is building an AI companion app.",                   # 13
    "User broke their phone screen last week.",                # 14
    "User wants to visit Japan next year.",                    # 15
    "User's mom makes tamales at Christmas.",                  # 16
    "User has had trouble sleeping lately.",                   # 17
    "User has a cat called Luna.",                             # 18
    "User studies at university in the evenings.",             # 19
    "User likes rainy days.",                                  # 20
    "User supports FC Barcelona.",                             # 21
    "User started a new job in October.",                      # 22
    "User drives a red Toyota.",                               # 23
    "User is vegetarian.",                                     # 24
    "User listens to lo-fi music while working.",              # 25
    "User's grandmother lives with the family.",               # 26
    "User hates waking up early.",                             # 27
    "User is saving money for a new graphics card.",           # 28
    "User reads manga before bed.",                            # 29
]

# (language, message, index of the fact it should find)
QUERIES = [
    ("es", "¿Cómo está Toby?", 0),
    ("es", "Mi perro no quiso comer hoy", 0),
    ("es", "¿Qué me gusta comer?", 1),
    ("es", "Hoy practiqué con la guitarra", 2),
    ("es", "Mi hermana vino a visitarme", 4),
    ("es", "¿Puedo comer este chocolate con maní?", 5),
    ("es", "Estoy nervioso por el examen", 7),
    ("es", "Ya me tomé mi café", 8),
    ("es", "¿Te acuerdas cuándo es mi cumpleaños?", 9),
    ("es", "¿Vemos una película de miedo?", 10),
    ("es", "Hoy fui al gimnasio", 11),
    ("es", "Carlos me llamó hoy", 12),
    ("es", "Anoche no pude dormir otra vez", 17),
    ("es", "Luna tiró un vaso de la mesa", 18),
    ("es", "Está lloviendo muchísimo", 20),
    ("es", "¿Viste el partido del Barça?", 21),
    ("es", "Mi abuela está enferma", 26),
    ("es", "Ya casi junto para la tarjeta de video", 28),
    ("en", "How's Toby doing?", 0),
    ("en", "I'm planning my trip, any ideas?", 15),
    ("en", "My phone is still broken", 14),
    ("en", "Work was crazy at the new place today", 22),
    ("en", "I washed my car this morning", 23),
    ("en", "What music should I put on while I code?", 25),
    ("en", "I had to get up at 6 today", 27),
    ("en", "I finished another volume last night", 29),
    ("en", "Class ran late tonight", 19),
    ("en", "Should I order a burger?", 24),
    ("en", "How's my companion project going, do you think?", 13),
    ("en", "Christmas is almost here", 16),
    ("en", "I beat another boss last night", 6),
]

# Things never said: the best hit should stay under the floor.
NEVER_SAID = [
    ("es", "¿Qué opinas del clima en Marte?"),
    ("es", "¿Cuál es mi color favorito?"),
    ("es", "Hoy compré zapatos nuevos"),
    ("es", "¿Sabes tocar el piano?"),
    ("es", "¿Cómo se llama mi profesor de matemáticas?"),
    ("en", "What's the capital of France?"),
    ("en", "I painted my room blue"),
    ("en", "Have I told you about my boat?"),
    ("en", "What's my favorite band?"),
    ("en", "Tell me a joke"),
]

# Same fact said two ways: should merge (update the old fact).
SAME = [
    ("User has a dog named Toby.", "The user's dog is called Toby."),
    ("User is allergic to peanuts.", "User has a peanut allergy."),
    ("User's sister is called Ana.", "User has a sister named Ana."),
    ("User works as a software developer.", "User is a software developer."),
    ("User likes rainy days.", "User enjoys it when it rains."),
    ("User is learning to play the guitar.", "User is learning guitar."),
    ("User hates waking up early.", "User doesn't like getting up early."),
    ("User reads manga before bed.", "User reads manga at night before sleeping."),
]

# Different facts, some close in topic: must stay separate.
DIFFERENT = [
    ("User has a dog named Toby.", "User has a cat called Luna."),
    ("User has a dog named Toby.", "User has a dog named Max."),
    ("User's sister is called Ana.", "User's best friend is named Carlos."),
    ("User likes rainy days.", "User doesn't like horror movies."),
    ("User goes to the gym on Mondays and Thursdays.", "User studies at university in the evenings."),
    ("User's favorite food is pupusas.", "User is vegetarian."),
    ("User's mom makes tamales at Christmas.", "User's grandmother lives with the family."),
    ("User has an exam on Friday.", "User's birthday is on March 14."),
    ("User works as a software developer.", "User started a new job in October."),
    ("User drinks coffee without sugar.", "User is allergic to peanuts."),
]


# Everyday messages with no particular topic: their mean embedding is the "query centre" used to
# center similarities (cosine between centered vectors), which spreads out squashed scores.
ANCHORS = [
    "Hola", "¿Qué haces?", "Buenos días", "Estoy aburrido", "¿Cómo estás?", "Ya volví",
    "Hoy fue un día normal", "¿Me cuentas algo?", "Tengo hambre", "Buenas noches",
    "Hi", "What are you up to?", "Good morning", "I'm back", "How was your day?",
    "Nothing much today", "Tell me something", "I'm tired", "Let's talk", "Good night",
]


def best_threshold(pos: list[float], neg: list[float]) -> tuple[float, int, int]:
    """The floor that gets the most right: right facts at or above it, never-said best hits below.
    Returns (floor, positives kept, negatives rejected)."""
    best = (0.0, 0, -1, -1)
    for t in sorted(set(pos) | set(neg)) + [max(pos + neg) + 1e-6]:
        kept, rejected = sum(p >= t for p in pos), sum(n < t for n in neg)
        if kept + rejected > best[1] + best[2] or (kept + rejected == best[1] + best[2] and kept > best[1]):
            best = (t, kept, rejected, 0)
    return round(best[0], 3), best[1], best[2]


def scoring(fact_vecs: np.ndarray, query_vecs: np.ndarray, never_vecs: np.ndarray, wants: list[int],
            anchor_vecs: np.ndarray) -> dict:
    """Recall and floor separation for three ways to score a message against the stored facts."""
    def norm(x):
        return x / np.linalg.norm(x, axis=-1, keepdims=True)
    fc = norm(fact_vecs - fact_vecs.mean(0))
    qmean = anchor_vecs.mean(0)
    ways = {
        "raw": (query_vecs @ fact_vecs.T, never_vecs @ fact_vecs.T),
        "centered": (norm(query_vecs - qmean) @ fc.T, norm(never_vecs - qmean) @ fc.T),
    }
    raw_q, raw_n = ways["raw"]
    def z(m):
        return (m - m.mean(1, keepdims=True)) / m.std(1, keepdims=True)
    ways["z"] = (z(raw_q), z(raw_n))
    out = {}
    for name, (qs, ns) in ways.items():
        pos = [float(qs[i, w]) for i, w in enumerate(wants)]
        neg = [float(r.max()) for r in ns]
        top1 = sum(int(qs[i].argmax()) == w for i, w in enumerate(wants))
        t, kept, rejected = best_threshold(pos, neg)
        out[name] = {"top1": f"{top1}/{len(wants)}", "floor": t,
                     "floor_keeps": f"{kept}/{len(pos)}", "floor_rejects": f"{rejected}/{len(neg)}",
                     "right_min": round(min(pos), 3), "right_median": round(statistics.median(pos), 3),
                     "never_max": round(max(neg), 3), "never_median": round(statistics.median(neg), 3)}
    return out


def nvidia_used_mb() -> int | None:
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=10).stdout
        return int(out.split()[0])
    except Exception:
        return None


def rss_mb() -> float | None:
    try:
        import psutil
        return psutil.Process().memory_info().rss / 2**20
    except Exception:
        return None


def download(repo: str, dest: Path) -> Path:
    from huggingface_hub import HfApi, snapshot_download
    if (dest / "config.json").exists():
        return dest
    files = HfApi().list_repo_files(repo)
    weights = ["model.safetensors"] if "model.safetensors" in files else ["pytorch_model.bin"]
    allow = ["config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json",
             "sentencepiece.bpe.model", *weights]
    print(f"  downloading {repo} → {dest}")
    snapshot_download(repo, local_dir=str(dest), allow_patterns=allow)
    return dest


class Embedder:
    def __init__(self, path: Path, pooling: str, device: str):
        import torch
        from transformers import AutoModel, AutoTokenizer
        self.torch = torch
        self.device = device
        self.pooling = pooling
        self.tok = AutoTokenizer.from_pretrained(str(path))
        dtype = torch.float16 if device == "cuda" else torch.float32
        self.model = AutoModel.from_pretrained(str(path), dtype=dtype).to(device).eval()

    def embed(self, texts: list[str]) -> np.ndarray:
        torch = self.torch
        with torch.inference_mode():
            batch = self.tok(texts, padding=True, truncation=True, max_length=128, return_tensors="pt")
            batch = {k: v.to(self.device) for k, v in batch.items()}
            hidden = self.model(**batch).last_hidden_state
            if self.pooling == "cls":
                vec = hidden[:, 0]
            else:
                mask = batch["attention_mask"].unsqueeze(-1).to(hidden.dtype)
                vec = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1)
            vec = torch.nn.functional.normalize(vec.float(), dim=-1)
        return vec.cpu().numpy()


def check(name: str, device: str, models_dir: Path) -> dict:
    import torch
    repo, pooling, qp, pp = MODELS[name]
    path = download(repo, models_dir / name)
    gc.collect()
    if device == "cuda":
        torch.cuda.init()
        a = torch.ones(256, 256, device="cuda", dtype=torch.float16)
        _ = (a @ a).sum().item()               # load cuBLAS first: the core already has it loaded
        del a, _
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    smi0, rss0, alloc0 = nvidia_used_mb(), rss_mb(), torch.cuda.memory_allocated() if device == "cuda" else 0
    t0 = time.perf_counter()
    emb = Embedder(path, pooling, device)
    emb.embed([qp + "warm up"])
    load_s = time.perf_counter() - t0
    if device == "cuda":
        torch.cuda.synchronize()
    weights_mb = (torch.cuda.memory_allocated() - alloc0) / 2**20 if device == "cuda" else None

    facts = emb.embed([pp + f for f in FACTS])
    hits, ranks, right_sims, by_lang = [], [], [], {"es": [0, 0, 0], "en": [0, 0, 0]}
    for lang, text, want in QUERIES:
        sims = facts @ emb.embed([qp + text])[0]
        order = list(np.argsort(-sims))
        rank = order.index(want) + 1
        ranks.append(rank)
        right_sims.append(float(sims[want]))
        by_lang[lang][0] += 1
        by_lang[lang][1] += rank == 1
        by_lang[lang][2] += rank <= 3
        if rank > 1:
            hits.append({"message": text, "want": FACTS[want], "got": FACTS[order[0]], "rank": rank,
                         "sim_want": round(float(sims[want]), 3), "sim_got": round(float(sims[order[0]]), 3)})
    never = []
    for _lang, text in NEVER_SAID:
        sims = facts @ emb.embed([qp + text])[0]
        never.append((float(sims.max()), text, FACTS[int(sims.argmax())]))

    query_vecs = np.stack([emb.embed([qp + t])[0] for _, t, _ in QUERIES])
    never_vecs = np.stack([emb.embed([qp + t])[0] for _, t in NEVER_SAID])
    anchor_vecs = emb.embed([qp + t for t in ANCHORS])
    scores = scoring(facts, query_vecs, never_vecs, [w for _, _, w in QUERIES], anchor_vecs)

    def pair_sims(pairs):
        out = []
        for a, b in pairs:
            va, vb = emb.embed([pp + a, pp + b])  # noqa: F821  (check() deletes emb only later)
            out.append(round(float(va @ vb), 3))
        return out
    same, diff = pair_sims(SAME), pair_sims(DIFFERENT)

    times = []
    for _ in range(50):
        if device == "cuda":
            torch.cuda.synchronize()
        t = time.perf_counter()
        v = emb.embed([qp + "¿Cómo está Toby? Hoy no quiso salir a caminar."])
        _ = facts @ v[0]
        times.append((time.perf_counter() - t) * 1000)
    big = np.random.default_rng(0).standard_normal((5000, facts.shape[1])).astype(np.float32)
    t = time.perf_counter()
    for _ in range(20):
        _ = np.argpartition(-(big @ v[0]), 5)[:5]
    search_5000_ms = (time.perf_counter() - t) * 1000 / 20

    if device == "cuda":
        torch.cuda.synchronize()
    peak_mb = (torch.cuda.max_memory_allocated() - alloc0) / 2**20 if device == "cuda" else None
    smi1, rss1 = nvidia_used_mb(), rss_mb()
    n = len(QUERIES)
    floor_neg = max(s for s, _, _ in never)
    result = {
        "model": name, "repo": repo, "device": device, "dim": int(facts.shape[1]),
        "params_m": round(sum(p.numel() for p in emb.model.parameters()) / 1e6, 1),
        "load_s": round(load_s, 2),
        "vram_weights_mb": round(weights_mb) if weights_mb is not None else None,
        "vram_peak_mb": round(peak_mb) if peak_mb is not None else None,
        "nvidia_smi_added_mb": (smi1 - smi0) if smi0 is not None and smi1 is not None else None,
        "rss_added_mb": round(rss1 - rss0) if rss0 is not None and rss1 is not None else None,
        "top1": f"{sum(r == 1 for r in ranks)}/{n}", "top3": f"{sum(r <= 3 for r in ranks)}/{n}",
        "top1_es": f"{by_lang['es'][1]}/{by_lang['es'][0]}", "top1_en": f"{by_lang['en'][1]}/{by_lang['en'][0]}",
        "top3_es": f"{by_lang['es'][2]}/{by_lang['es'][0]}", "top3_en": f"{by_lang['en'][2]}/{by_lang['en'][0]}",
        "right_fact_sim": {"min": round(min(right_sims), 3), "median": round(statistics.median(right_sims), 3)},
        "never_said_best_sim": {"max": round(floor_neg, 3),
                                "median": round(statistics.median(s for s, _, _ in never), 3)},
        "right_above_never_max": f"{sum(s > floor_neg for s in right_sims)}/{n}",
        "same_pairs": {"min": min(same), "values": same},
        "different_pairs": {"max": max(diff), "values": diff},
        "query_ms": {"median": round(statistics.median(times), 1), "p90": round(sorted(times)[44], 1)},
        "search_5000_facts_ms": round(search_5000_ms, 2),
        "scoring": scores,
        "misses": hits,
        "never_said": [{"message": t, "best": f, "sim": round(s, 3)} for s, t, f in sorted(never, reverse=True)],
    }
    del emb
    gc.collect()
    if device == "cuda":
        torch.cuda.empty_cache()
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--models", nargs="+", default=list(MODELS), choices=list(MODELS))
    ap.add_argument("--device", default="cuda", choices=["cuda", "cpu"])
    ap.add_argument("--models-dir", default=str(REPO / "models" / "embed"))
    ap.add_argument("--out", default=str(REPO / "tools" / "stage_c" / "results"))
    args = ap.parse_args()
    import torch
    if args.device == "cuda" and not torch.cuda.is_available():
        print("CUDA isn't available: install the cu128 torch (CLAUDE.md) or pass --device cpu with Gabox's OK")
        return 1
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    results = []
    for name in args.models:
        print(f"\n== {name}")
        r = check(name, args.device, Path(args.models_dir))
        results.append(r)
        print(f"  {r['params_m']} M params, dim {r['dim']}, load {r['load_s']} s")
        print(f"  VRAM: weights {r['vram_weights_mb']} MB, peak {r['vram_peak_mb']} MB, "
              f"nvidia-smi +{r['nvidia_smi_added_mb']} MB · RAM +{r['rss_added_mb']} MB")
        print(f"  recall top-1 {r['top1']} (es {r['top1_es']}, en {r['top1_en']}), "
              f"top-3 {r['top3']} (es {r['top3_es']}, en {r['top3_en']})")
        print(f"  right fact sim: {r['right_fact_sim']} · never-said best sim: {r['never_said_best_sim']} · "
              f"right above never-said max: {r['right_above_never_max']}")
        print(f"  same-fact pairs min {r['same_pairs']['min']} · different pairs max {r['different_pairs']['max']}")
        print(f"  per message: {r['query_ms']['median']} ms median (p90 {r['query_ms']['p90']}) · "
              f"search 5000 facts {r['search_5000_facts_ms']} ms")
        for way, v in r["scoring"].items():
            print(f"  {way:>8}: top-1 {v['top1']} · best floor {v['floor']} keeps {v['floor_keeps']} right facts, "
                  f"rejects {v['floor_rejects']} never-said (right min {v['right_min']}, median "
                  f"{v['right_median']} · never-said max {v['never_max']}, median {v['never_median']})")
        for m in r["misses"]:
            print(f"    miss: {m['message']!r} → {m['got']!r} (wanted rank {m['rank']})")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    path = out / f"embed_check_{args.device}_{stamp}.json"
    path.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nResults: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
