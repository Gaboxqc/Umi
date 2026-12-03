"""Stage C check (task C1): her memory stores facts and finds them again after a restart.

Two runs, each a fresh process, so the second one only has what the first left on disk:

    python tools\\stage_c\\memory_check.py save     # stores the 30 test facts (+ rephrasings: these update)
    python tools\\stage_c\\memory_check.py find     # reopens the file, searches in Spanish and English
    python tools\\stage_c\\memory_check.py clean    # deletes the check's file

It uses the real embedder (settings ``memory``, GPU) and its own file, ``data/memory_check.db``, never
her real memory. ``find`` reports, with the production scoring (centered cosine, ``top_k``, ``floor``):
how many messages got the right fact into the block (and as the top hit), how many never-said
messages got an empty block, and the time per lookup (embedding + search; goal under ~50 ms).
"""
from __future__ import annotations

import argparse
import statistics
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from embed_check import DIFFERENT, FACTS, NEVER_SAID, QUERIES, SAME  # noqa: E402
from umi.engines.embed import HFEmbedder  # noqa: E402
from umi.memory import MemoryStore  # noqa: E402
from umi.settings import Settings  # noqa: E402

DB = REPO / "data" / "memory_check.db"


def open_store(args) -> MemoryStore:
    settings = Settings.load().memory
    if args.floor is not None:
        settings.floor = args.floor
    t = time.perf_counter()
    embedder = HFEmbedder(settings)
    embedder.load()
    store = MemoryStore(settings, embedder, path=args.db).open()
    print(f"embedder {settings.embed_model} on {settings.device}, store {args.db} "
          f"({len(store)} facts), ready in {time.perf_counter() - t:.1f} s")
    return store


def save(args) -> int:
    store = open_store(args)
    if len(store):
        print("The check's file already has facts: run 'clean' first")
        return 1
    for i, fact in enumerate(FACTS):
        store.add(fact, f"check-{i}")
    print(f"saved {len(FACTS)} facts → {len(store)} stored")
    # Rephrasings of stored facts should rewrite them, different facts should be added.
    # A rephrasing keeps the turn id of the fact it rephrases, so 'find' can still match it.
    extra_same = [(b, f"check-{FACTS.index(a)}") for a, b in SAME if a in FACTS]
    extra_diff = [b for a, b in DIFFERENT if b not in FACTS]
    updated = sum(store.add(f, turn).updated for f, turn in extra_same)
    added = sum(not store.add(f, "check-diff").updated for f in extra_diff)
    print(f"rephrasings that updated the old fact: {updated}/{len(extra_same)} · "
          f"new different facts added: {added}/{len(extra_diff)} · now {len(store)} stored")
    store.close()
    print("Now run: python tools\\stage_c\\memory_check.py find")
    return 0


def find(args) -> int:
    store = open_store(args)
    if not len(store):
        print("Nothing stored: run 'save' first")
        return 1
    by_turn = {f.turn_id: f for f in store.list()}
    in_block = top1 = 0
    times = []
    for lang, text, want in QUERIES:
        t = time.perf_counter()
        hits = store.search(text, touch=False)
        times.append((time.perf_counter() - t) * 1000)
        # Matched by the turn id 'save' gave it: a rephrasing may have rewritten its text. A fact
        # merged into by a different fact (a wrong update) has lost its turn id, so it counts as missing.
        want_id = by_turn[f"check-{want}"].id if f"check-{want}" in by_turn else None
        ids = [h.fact.id for h in hits]
        ok = want_id in ids
        in_block += ok
        top1 += bool(ids) and ids[0] == want_id
        mark = "ok " if ok else "-- "
        got = "; ".join(f"{h.fact.text} ({h.score:.2f})" for h in hits) or "(empty block)"
        print(f"  {mark}[{lang}] {text} → {got}")
    empty = 0
    for lang, text in NEVER_SAID:
        hits = store.search(text, touch=False)
        empty += not hits
        got = "; ".join(f"{h.fact.text} ({h.score:.2f})" for h in hits) or "(empty block)"
        print(f"  {'ok ' if not hits else '-- '}[{lang}] never said: {text} → {got}")
    n = len(QUERIES)
    print(f"\nright fact in the block: {in_block}/{n} (top hit {top1}/{n}) · "
          f"never-said with an empty block: {empty}/{len(NEVER_SAID)} · floor {store.settings.floor}, "
          f"top_k {store.settings.top_k}")
    print(f"lookup (embedding + search): median {statistics.median(times):.1f} ms, max {max(times):.1f} ms")
    store.close()
    return 0


def clean(args) -> int:
    for p in (Path(args.db), Path(str(args.db) + "-journal")):
        if p.exists():
            p.unlink()
            print(f"deleted {p}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=["save", "find", "clean"])
    ap.add_argument("--db", default=str(DB))
    ap.add_argument("--floor", type=float, default=None, help="override memory.floor for this run")
    args = ap.parse_args()
    return {"save": save, "find": find, "clean": clean}[args.step](args)


if __name__ == "__main__":
    sys.exit(main())
