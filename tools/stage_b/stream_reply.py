"""Stage B check (task B1): stream one real reply from llama-server through ReplyParser.

Uses the production pieces end to end: settings, system prompt, language hint, grammar, the LLM
engine and the streaming parser. Prints each segment the moment it is parsed, with its time.

Usage (PowerShell, from the repo root, venv active, llama-server running):
    python tools\\stage_b\\stream_reply.py "Hola Umi, ¿cómo estás?"
    python tools\\stage_b\\stream_reply.py "Hey, what are you up to?" --server http://127.0.0.1:8080
    python tools\\stage_b\\stream_reply.py "Tell me a long story" --cancel-after 1   # cancel test

Without a model:
    python tools\\stage_a\\mock_llama_server.py --port 8099
    python tools\\stage_b\\stream_reply.py "Hey Umi" --server http://127.0.0.1:8099
"""
from __future__ import annotations

import argparse
import asyncio
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))

from umi.engines.llm import LLMError, LlamaServerLLM  # noqa: E402
from umi.language import LanguageTracker  # noqa: E402
from umi.prompt import load_grammar, system_prompt  # noqa: E402
from umi.reply_parser import ReplyParser  # noqa: E402
from umi.settings import Settings  # noqa: E402
from umi.turns import build_request  # noqa: E402


async def main_async(args) -> int:
    settings = Settings.load(args.settings)
    if args.server:
        settings.llm.url = args.server
    prompt = system_prompt(settings.card, settings.user_name)
    lang = LanguageTracker().resolve(args.text)
    messages = build_request(prompt, [], args.text, lang)
    grammar = None if args.no_grammar else load_grammar()
    print(f"Server {settings.llm.url} · language hint: {lang or 'none'} · "
          f"grammar {'on' if grammar else 'off'}")

    parser, cancel, segments = ReplyParser(), asyncio.Event(), 0
    t0 = time.perf_counter()
    first_text = None
    async with LlamaServerLLM(settings.llm) as llm:
        if not await llm.health():
            print(f"llama-server at {settings.llm.url} isn't ready (/health). Start it first.",
                  file=sys.stderr)
            return 1
        try:
            async for piece in llm.stream_chat(messages, grammar=grammar,
                                               max_tokens=settings.llm.max_tokens, cancel=cancel):
                if first_text is None:
                    first_text = time.perf_counter() - t0
                for seg in parser.feed(piece):
                    segments += 1
                    print(f"  {time.perf_counter() - t0:5.2f} s  #{seg.seq} [{seg.emotion}] {seg.text}")
                    if args.cancel_after and segments >= args.cancel_after:
                        cancel.set()
        except LLMError as err:
            print(f"Failed: {err}", file=sys.stderr)
            return 1
    if cancel.is_set():
        print(f"Cancelled after {segments} segment(s), {time.perf_counter() - t0:.2f} s.")
        return 0
    end = parser.close()
    for seg in end.segments:
        print(f"  {time.perf_counter() - t0:5.2f} s  #{seg.seq} [{seg.emotion}] {seg.text}  (at end of stream)")
    for fact in end.remember:
        print(f"  #remember: {fact}")
    for issue in end.issues:
        print(f"  issue: {issue.code} {issue.detail}")
    total = time.perf_counter() - t0
    print(f"First text {first_text or 0:.2f} s · total {total:.2f} s · "
          f"{len(end.all_segments)} segment(s) · format {'valid' if end.valid else 'INVALID'}")
    return 0 if end.all_segments else 2


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("text", help="what you say to Umi")
    ap.add_argument("--server", default=None, help="llama-server URL (default: from settings)")
    ap.add_argument("--settings", default=None, help="settings YAML (default: backend/settings.yaml)")
    ap.add_argument("--no-grammar", action="store_true")
    ap.add_argument("--cancel-after", type=int, default=0, help="cancel after this many segments")
    return asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
