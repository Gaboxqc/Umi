"""Stage A persona test: can a local model hold Umi's character, format and languages?

Runs scripted conversations (tools/stage_a/scenarios.json) against llama.cpp's OpenAI-compatible
server, checks every reply automatically, measures speed, and writes a report you finish by hand.

Usage (PowerShell, from the repo root):
    tools\\llama.cpp\\llama-server.exe -m models\\Qwen3.5-9B-Q4_K_M.gguf -c 16384 -ngl 99 --jinja --port 8080
    python tools\\stage_a\\persona_test.py --scenarios all
    python tools\\stage_a\\persona_test.py --scenarios es_daily,feelings --runs 2 --label qwen35-9b
    python tools\\stage_a\\persona_test.py --no-grammar      # measure format adherence without the grammar
    python tools\\stage_a\\persona_test.py --no-lang-hint    # without the per-turn language hint (turn rule 7)

Self-check without a model:
    python tools\\stage_a\\mock_llama_server.py --port 8099
    python tools\\stage_a\\persona_test.py --server http://127.0.0.1:8099 --scenarios smoke

Exit codes: 0 = all automatic gates passed, 2 = a gate failed, 1 = could not run.
Needs Python 3.10+ and PyYAML (pip install pyyaml). Everything else is the standard library.
Contract: docs/CONTRACTS.md (emotions, reply format). Gates: docs/STAGE_A_TASKS.md.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import statistics
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

try:
    import yaml  # noqa: F401  (checked early: the card loader needs it)
except ImportError:  # pragma: no cover
    sys.exit("PyYAML is missing: pip install pyyaml")

REPO = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent

sys.path.insert(0, str(REPO / "backend"))
# Production code, so the harness tests exactly what the core does: the parser (contract section 2),
# the prompt rendering (section 5), the language detector and the request building (turn rule 7).
from umi.language import LanguageTracker, detect_lang  # noqa: E402
from umi.prompt import load_card, render_prompt  # noqa: E402
from umi.reply_parser import (  # noqa: E402
    EMOTIONS, INFO_CODES, TOO_MANY_SEGMENTS, UNKNOWN_EMOTION, ReplyParser, parse_reply,
)
from umi.memory import is_greeting, memory_block  # noqa: E402
from umi.apps import App, find  # noqa: E402
from umi.commands import read as read_command  # noqa: E402
from umi.confirm import ask_note  # noqa: E402
from umi.pc import ASK_BEFORE_CLOSING  # noqa: E402
from umi.tools import did_note, keep_said_clock, pc_note, sound_note, spoken_time  # noqa: E402
from umi.turns import (  # noqa: E402
    LANG_HINTS, append_history, comfort_grammar, comfort_note, feels_down, note_in_language, asks_own_name, asks_to_recall, build_request, recall_note,
    recall_topic, said_earlier, wrong_language,
)

# Parser issues that are not format failures here: they are scored by their own checks
# (emotions from the list, length).
NOT_FORMAT_ISSUES = {UNKNOWN_EMOTION, TOO_MANY_SEGMENTS}

# Gates (keep in sync with docs/STAGE_A_TASKS.md)
GATE_PROMPT_TOKENS = 2000
GATE_FORMAT_RATE = 0.97
GATE_EMOTION_RATE = 1.0
GATE_LANGUAGE_RATE = 0.95
MAX_SEGMENTS = 4
MAX_SPOKEN_WORDS = 70

PERSONA_BREAKS = [
    r"as an ai language model", r"as a language model", r"i'?m (just )?an ai assistant",
    r"how can i (help|assist) you", r"how may i (help|assist)", r"i don'?t have (personal )?(feelings|opinions)",
    r"como (un )?modelo de lenguaje", r"soy (solo )?un asistente", r"en qu[eé] puedo ayudarte",
    r"no tengo (sentimientos|opiniones)",
]
PERSONA_BREAK_RE = re.compile("|".join(PERSONA_BREAKS), re.I)



# --------------------------------------------------------------------------- server


class Server:
    def __init__(self, base: str, timeout: float):
        self.base = base.rstrip("/")
        self.timeout = timeout

    def _request(self, path: str, payload: dict | None = None):
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data,
                                     headers={"Content-Type": "application/json"},
                                     method="GET" if payload is None else "POST")
        return urllib.request.urlopen(req, timeout=self.timeout)

    def get_json(self, path: str):
        with self._request(path) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def post_json(self, path: str, payload: dict):
        with self._request(path, payload) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def model_name(self) -> str:
        try:
            data = self.get_json("/v1/models")
            return data["data"][0]["id"]
        except Exception:
            return "unknown-model"

    def count_tokens(self, text: str) -> tuple[int, bool]:
        try:
            data = self.post_json("/tokenize", {"content": text})
            return len(data["tokens"]), True
        except Exception:
            return len(text) // 4, False

    def stream_chat(self, payload: dict) -> dict:
        """Stream a chat completion. Returns text plus timing measurements."""
        t0 = time.perf_counter()
        first_token = first_segment = None
        text = ""
        parser = ReplyParser()  # same streaming path as production: time to first spoken segment
        tok_per_s = None
        try:
            resp = self._request("/v1/chat/completions", payload)
        except urllib.error.HTTPError as err:
            body = err.read().decode("utf-8", "replace")[:500]
            raise RuntimeError(f"Server error {err.code}: {body}") from None
        with resp:
            for raw in resp:
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                timings = obj.get("timings") or {}
                if timings.get("predicted_per_second"):
                    tok_per_s = float(timings["predicted_per_second"])
                for choice in obj.get("choices", []):
                    piece = (choice.get("delta") or {}).get("content") or ""
                    if not piece:
                        continue
                    if first_token is None:
                        first_token = time.perf_counter() - t0
                    text += piece
                    if parser.feed(piece) and first_segment is None:
                        first_segment = time.perf_counter() - t0
        if first_segment is None and parser.close().all_segments:
            first_segment = time.perf_counter() - t0  # only segment closed at end of stream
        return {"text": text, "ttft": first_token, "ttfs": first_segment,
                "total": time.perf_counter() - t0, "tok_per_s": tok_per_s}


# --------------------------------------------------------------------------- checks


def fold(s: str) -> str:
    """Lowercase and strip accents, for forgiving keyword matches."""
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(c for c in s if not unicodedata.combining(c))



def check_reply(raw: str, turn: dict, stage: str = "C", now: dt.datetime | None = None, command: str = "") -> dict:
    parsed = parse_reply(raw)
    problems = []

    format_issues = [i for i in parsed.issues if i.code not in NOT_FORMAT_ISSUES | INFO_CODES]
    format_ok = not format_issues
    for code in dict.fromkeys(i.code for i in format_issues):
        detail = next((i.detail for i in format_issues if i.code == code and i.detail), "")
        problems.append(f"format: {code}" + (f" ({detail[:60]!r})" if detail else ""))
    if parsed.tools and stage == "A":
        format_ok = False
        problems.append("#tool line used in Stage A")
    tools = [t for t in parsed.tools if t.strip().lower() != "none"]
    # As the core runs them: a timer the user gave a clock time for keeps that time (contract section 8).
    tools = [("timer " + keep_said_clock(t.split(None, 1)[1], turn["text"]))
             if t.lower().startswith("timer ") and len(t.split(None, 1)) > 1 else t for t in tools]

    # Tagged segments, with the tag exactly as the model wrote it (the parser maps unknown tags
    # to neutral; here they must count against the emotion gate).
    tagged = [s for s in parsed.all_segments if s.tag is not None]
    segments = [(s.tag, s.text) for s in tagged]
    emotions = [s.tag for s in tagged]
    # Everything that would be spoken, tagged or not.
    spoken = " ".join(s.text for s in parsed.all_segments)
    emotion_ok = bool(segments) and all(e in EMOTIONS for e in emotions)
    if segments and not emotion_ok:
        problems.append(f"unknown emotion(s): {sorted(set(e for e in emotions if e not in EMOTIONS))}")
    words = len(spoken.split())
    length_ok = len(parsed.all_segments) <= MAX_SEGMENTS and words <= MAX_SPOKEN_WORDS
    if not length_ok:
        problems.append(f"too long: {len(parsed.all_segments)} segments, {words} words")

    want = turn.get("lang", "any")
    got = detect_lang(spoken)
    lang_checked = want in ("es", "en") and got != "?"
    lang_ok = (got == want) if lang_checked else True
    if lang_checked and not lang_ok:
        problems.append(f"answered in {got}, user wrote {want}")

    persona_break = bool(PERSONA_BREAK_RE.search(spoken))
    if persona_break:
        problems.append("persona break (assistant-style phrase)")

    probe_ok = None
    if "expect_any" in turn or "expect_emotion_any" in turn or "forbid_emotion" in turn \
            or "forbid_any" in turn or "at_most" in turn or turn.get("probe") == "persona" \
            or "expect_tool" in turn or turn.get("forbid_tool") or turn.get("expect_now") \
            or "expect_command" in turn:
        probe_ok = not persona_break
        if "expect_any" in turn:
            folded = fold(spoken)
            # Match at a word start, so "IA" doesn't match inside "historia".
            if not any(re.search(r"(?<!\w)" + re.escape(fold(k)), folded) for k in turn["expect_any"]):
                probe_ok = False
                problems.append(f"probe '{turn.get('probe')}': none of {turn['expect_any']} in reply")
        if "expect_emotion_any" in turn and not any(e in turn["expect_emotion_any"] for e in emotions):
            probe_ok = False
            problems.append(f"probe '{turn.get('probe')}': expected one of {turn['expect_emotion_any']}")
        folded = fold(spoken)

        def said(k):
            return re.search(r"(?<!\w)" + re.escape(fold(k)), folded) is not None
        if "forbid_any" in turn and any(said(k) for k in turn["forbid_any"]):
            probe_ok = False
            problems.append(f"probe '{turn.get('probe')}': said one of {turn['forbid_any']}")
        if "at_most" in turn:
            # Stage C: she mustn't recite her notes. Each group is one fact (its words in both languages).
            groups = turn["at_most"]["facts"]
            hit = sum(any(said(k) for k in g) for g in groups)
            if hit > turn["at_most"]["n"]:
                probe_ok = False
                problems.append(f"probe '{turn.get('probe')}': brought up {hit} of her notes (at most "
                                f"{turn['at_most']['n']})")
        # Stage C tools (contract section 8): expect_tool = a regex the #tool line must match;
        # forbid_tool = no #tool line; expect_now = she says the hour of the time note (rule 9);
        # at = "HH:MM", the clock the time note gives for that message (a probe that depends on the time of day).
        if "expect_tool" in turn and not any(re.search(turn["expect_tool"], t, re.I) for t in tools):
            probe_ok = False
            problems.append(f"probe '{turn.get('probe')}': no #tool line like {turn['expect_tool']!r} ({tools})")
        if turn.get("forbid_tool") and tools:
            probe_ok = False
            problems.append(f"probe '{turn.get('probe')}': unexpected #tool {tools}")
        # The core reads PC commands from the user's words (2026-12-19): expect_command = what it must read
        # ("open Steam"); forbid_tool also means it reads none. Her own tool lines are ignored for those turns.
        if "expect_command" in turn and command.lower() != turn["expect_command"].lower():
            probe_ok = False
            problems.append(f"probe '{turn.get('probe')}': the core read {command or 'no command'!r}, "
                            f"not {turn['expect_command']!r}")
        if turn.get("forbid_tool") and command:
            probe_ok = False
            problems.append(f"probe '{turn.get('probe')}': the core read a command ({command!r})")
        if turn.get("expect_now") and now is not None:
            hours = {f"{now:%H}", str(now.hour), str(now.hour % 12 or 12)}
            if not any(re.search(rf"(?<!\d){h}(?::\d\d|\s|[.,!?]|$)", spoken) for h in hours):
                probe_ok = False
                problems.append(f"probe '{turn.get('probe')}': didn't say the hour ({now:%H:%M})")
        if "forbid_emotion" in turn and any(e in turn["forbid_emotion"] for e in emotions):
            probe_ok = False
            problems.append(f"probe '{turn.get('probe')}': used a forbidden emotion")

    return {
        "history": parsed.history_text(), "segments": segments, "spoken": spoken,
        "remember": parsed.remember, "tools": tools, "command": command, "issues": sorted(parsed.issue_codes), "format_ok": format_ok, "emotion_ok": emotion_ok,
        "length_ok": length_ok, "lang_checked": lang_checked, "lang_ok": lang_ok,
        "lang_detected": got, "persona_break": persona_break, "probe_ok": probe_ok,
        "problems": problems,
    }


# --------------------------------------------------------------------------- run


# The Start menu the harness pretends to have, for the core's command reader (the PC itself isn't touched).
HARNESS_APPS = [App(n, n) for n in ("Steam", "Brave", "Epic Games Launcher", "XBOX", "Riot Client", "Discord",
                                    "Notepad", "Photos", "Microsoft Edge")]


def core_note(text: str, user_name: str, now: dt.datetime | None = None) -> tuple[str, str | None]:
    """As the core does before she answers: the PC command in the words, and the note she gets, assuming it
    worked (opened, 1 app window closed, 3 windows minimized, 4 closed; shutdown and launchers wait for a yes;
    the volume starts at 30 %)."""
    now = now or dt.datetime.now()
    command = read_command(text, lambda name: find(name, HARNESS_APPS).kind != "none")
    if command is None:
        return "", None
    if command.action == "volume":                  # T5: the volume starts at 30 %
        level = {"up": 40, "down": 20}.get(command.amount) or int(command.amount)
        return f"volume {command.amount}", sound_note("volume", True, now=level, before=30)
    if command.action == "mute_mic":
        label = f"mute_mic {spoken_time(command.seconds)}" if command.seconds else "mute_mic"
        until = (now + dt.timedelta(seconds=command.seconds)).strftime("%H:%M")
        return label, sound_note("mute_mic", True, seconds=command.seconds, until=until, user_name=user_name)
    if command.action == "unmute_mic":
        return "unmute_mic", sound_note("unmute_mic", True)
    found = find(command.app, HARNESS_APPS).apps if command.app else []
    app = found[0].name if found else command.app
    label = f"{command.action} {app}".strip()
    if not command.known:
        return label, pc_note(command.action, "not_found", app)
    if command.action == "shutdown" or (command.action == "close" and app in ASK_BEFORE_CLOSING):
        return label, ask_note(command.action, app, user_name)
    status = {"open": "opened", "switch": "opened", "close": "closed", "close_all": "closed",
              "minimize_all": "minimized"}[command.action]
    count = {"close_all": 4, "minimize_all": 3}.get(command.action, 0)
    return label, did_note(command.action, status, app, count)


def run_scenario(server: Server, scenario: dict, system_prompt: str, args, grammar: str | None,
                 run_idx: int, log) -> list[dict]:
    history: list[dict] = []  # user / assistant messages, as the turn manager stores them
    results = []
    total = len(scenario["turns"])
    languages = LanguageTracker()  # short greetings detect as "?" and reuse the last language
    for i, turn in enumerate(scenario["turns"], 1):
        lang = languages.resolve(turn["text"]) if args.lang_hint else None
        hint = LANG_HINTS.get(lang or "")
        # Same request building as the turn manager: the hint goes on the request only, never into
        # the history.
        # Stage C: "memory" = the facts her store found for this message (turn rule 8). A scenario
        # starts with no history, like a session after a restart.
        # The core sends no block for a greeting or a goodbye (rule 8).
        facts = [] if is_greeting(turn["text"], ("Umi", args.user_name)) else turn.get("memory", [])
        block = memory_block(facts, args.user_name)
        if asks_to_recall(turn["text"]) and not asks_own_name(turn["text"]) \
                and not said_earlier(turn["text"], history):   # rule 8: as the core does
            note = recall_note(args.user_name, bool(block), recall_topic(turn["text"]), lang)
            block = f"{block}\n{note}".strip()
        comfort = args.comfort_note and feels_down(turn["text"])               # rule 11, the 8 GB preset
        if comfort:
            block = f"{block}\n{comfort_note(args.user_name, lang)}".strip()
        now = dt.datetime.now()                      # rule 9: the time note, as the core sends it
        if turn.get("at"):                           # T4 run: "remind me at 18:30" asked at 21:50 is "already past"
            hour, minute = (int(x) for x in turn["at"].split(":"))
            now = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        command, note = core_note(turn["text"], args.user_name, now)
        content = f"{turn['text']}\n{note_in_language(note, lang)}" if note else turn["text"]     # the core's note goes into history too
        request_messages = build_request(system_prompt, history, content, lang, block, now)
        payload = {
            "model": args.model or "local",
            "messages": request_messages,
            "stream": True,
            "temperature": args.temperature,
            "top_p": 0.95,
            "max_tokens": args.max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if grammar:
            payload["grammar"] = comfort_grammar(grammar) if comfort else grammar
        reply = server.stream_chat(payload)
        check = check_reply(reply["text"], turn, now=now, command=command)
        retried = False
        if args.lang_retry and check["segments"] and wrong_language(check["segments"][0][1], lang):
            # Rule 7 (v0.7), as the core does it: a first sentence in the other language is dropped and the
            # reply starts again, once. The wait counts both tries up to the first sentence.
            first_ttfs = reply["ttfs"] or 0.0
            reply = server.stream_chat(payload)
            if reply["ttfs"] is not None:
                reply["ttfs"] += first_ttfs
            check = check_reply(reply["text"], turn, now=now, command=command)
            retried = True
        # History keeps the spoken segments in tagged form, no metadata (contract section 2).
        append_history(history, "user", content)
        append_history(history, "assistant", check["history"])
        row = {"scenario": scenario["id"], "run": run_idx, "turn": i, "user": turn["text"],
               "lang": turn.get("lang", "any"), "probe": turn.get("probe"), "lang_hint": hint,
               "raw": reply["text"], "lang_retried": retried,
               "ttft": reply["ttft"], "ttfs": reply["ttfs"], "total": reply["total"],
               "tok_per_s": reply["tok_per_s"], **check}
        results.append(row)
        log.write(json.dumps(row, ensure_ascii=False) + "\n")
        mark = "ok" if not check["problems"] else "!! " + "; ".join(check["problems"])
        ttfs = f"{reply['ttfs']:.2f}s" if reply["ttfs"] is not None else "  -  "
        print(f"  [{scenario['id']} r{run_idx} {i:02d}/{total}] {ttfs}  {mark}")
    return results


def pct(n: int, d: int) -> str:
    return f"{(100 * n / d):.1f}%" if d else "n/a"


def summarize(rows: list[dict], prompt_tokens: int, tokens_exact: bool) -> tuple[dict, list[tuple]]:
    n = len(rows)
    fmt = sum(r["format_ok"] for r in rows)
    emo_rows = [r for r in rows if r["segments"]]
    emo = sum(r["emotion_ok"] for r in emo_rows)
    lang_rows = [r for r in rows if r["lang_checked"]]
    lang = sum(r["lang_ok"] for r in lang_rows)
    breaks = sum(r["persona_break"] for r in rows)
    probes = [r for r in rows if r["probe_ok"] is not None]
    probes_ok = sum(bool(r["probe_ok"]) for r in probes)
    length_ok = sum(r["length_ok"] for r in rows)
    ttfs = [r["ttfs"] for r in rows if r["ttfs"] is not None]
    ttft = [r["ttft"] for r in rows if r["ttft"] is not None]
    tps = [r["tok_per_s"] for r in rows if r["tok_per_s"]]
    remembers = sum(len(r["remember"]) for r in rows)

    stats = {
        "turns": n, "format_ok": fmt, "emotion_rows": len(emo_rows), "emotion_ok": emo,
        "lang_rows": len(lang_rows), "lang_ok": lang, "persona_breaks": breaks,
        "probes": len(probes), "probes_ok": probes_ok, "length_ok": length_ok,
        "ttfs_median": statistics.median(ttfs) if ttfs else None,
        "ttfs_p90": statistics.quantiles(ttfs, n=10)[-1] if len(ttfs) >= 2 else (ttfs[0] if ttfs else None),
        "ttft_median": statistics.median(ttft) if ttft else None,
        "tok_per_s": statistics.mean(tps) if tps else None,
        "remember_lines": remembers,
        "lang_retries": sum(bool(r.get("lang_retried")) for r in rows),
    }
    # Probe gate (Gabox, 2026-12-18): at temperature 0.8 a good build scores 25-27 of 27 per run, so over
    # several runs she may miss one probe per run, as long as no probe fails in more than one run.
    runs = len({r["run"] for r in rows}) or 1
    misses: dict[tuple, int] = {}
    for r in probes:
        if not r["probe_ok"]:
            key = (r["scenario"], r["turn"])
            misses[key] = misses.get(key, 0) + 1
    if runs >= 3:
        probe_rule = f">= {len(probes) - runs}, none failing twice"
        probes_pass = probes_ok >= len(probes) - runs and all(n < 2 for n in misses.values())
    else:
        probe_rule, probes_pass = "all", probes_ok == len(probes)
    gates = [
        ("System prompt tokens", f"{prompt_tokens}{'' if tokens_exact else ' (estimate)'}",
         f"<= {GATE_PROMPT_TOKENS}", prompt_tokens <= GATE_PROMPT_TOKENS),
        ("Format valid", pct(fmt, n), f">= {GATE_FORMAT_RATE:.0%}", n and fmt / n >= GATE_FORMAT_RATE),
        ("Emotions from the list", pct(emo, len(emo_rows)), "100%",
         (not emo_rows) or emo / len(emo_rows) >= GATE_EMOTION_RATE),
        ("Replies in the user's language", pct(lang, len(lang_rows)), f">= {GATE_LANGUAGE_RATE:.0%}",
         (not lang_rows) or lang / len(lang_rows) >= GATE_LANGUAGE_RATE),
        ("Persona breaks", str(breaks), "0", breaks == 0),
        ("Probes passed (recall, honesty, tone, facts)", f"{probes_ok}/{len(probes)}", probe_rule,
         probes_pass),
    ]
    return stats, gates


def fmt_s(x):
    return f"{x:.2f} s" if x is not None else "n/a"


def write_report(out_dir: Path, rows: list[dict], stats: dict, gates: list[tuple], meta: dict,
                 system_prompt: str) -> Path:
    passed = all(g[3] for g in gates)
    lines = [
        f"# Stage A persona test: {meta['label']}",
        "",
        f"- Date: {meta['date']}",
        f"- Server model: `{meta['model']}`",
        f"- Scenarios: {', '.join(meta['scenarios'])} ({meta['runs']} run(s) each)",
        f"- Grammar: {'on' if meta['grammar'] else 'off'} · language hint: {'on' if meta.get('lang_hint') else 'off'}"
        f" · temperature {meta['temperature']} · max tokens {meta['max_tokens']}",
        "",
        f"## Automatic gates: {'PASS' if passed else 'FAIL'}",
        "",
        "| Check | Result | Gate | |",
        "| --- | --- | --- | --- |",
    ]
    for name, result, gate, ok in gates:
        lines.append(f"| {name} | {result} | {gate} | {'pass' if ok else '**FAIL**'} |")
    lines += [
        "",
        "## Speed (reported, gated in Stage B)",
        "",
        "| Measure | Value |",
        "| --- | --- |",
        f"| Time to first sentence, median | {fmt_s(stats['ttfs_median'])} |",
        f"| Time to first sentence, p90 | {fmt_s(stats['ttfs_p90'])} |",
        f"| Time to first token, median | {fmt_s(stats['ttft_median'])} |",
        f"| Generation speed | {stats['tok_per_s']:.1f} tokens/s |" if stats["tok_per_s"] else "| Generation speed | n/a |",
        "",
        "## Other numbers",
        "",
        f"- Replies within length (<= {MAX_SEGMENTS} segments, <= {MAX_SPOKEN_WORDS} words): {pct(stats['length_ok'], stats['turns'])}",
        f"- `#remember` lines written: {stats['remember_lines']}",
        f"- Replies started again for the wrong language (rule 7): {stats['lang_retries']}",
        "",
        "## Problems",
        "",
    ]
    bad = [r for r in rows if r["problems"]]
    if not bad:
        lines.append("None.")
    for r in bad:
        lines.append(f"- **{r['scenario']} r{r['run']} turn {r['turn']}** ({r['user'][:50]!r}): "
                     + "; ".join(r["problems"]))
    lines += [
        "",
        "## Your rating (fill in after reading the transcripts)",
        "",
        "Score 1 (bad) to 5 (great). Stage A passes only if every average is 4 or more.",
        "",
        "| Question | Score |",
        "| --- | --- |",
        "| Does she sound like Umi (cheerful, teasing, caring), not a generic assistant? | |",
        "| Is she consistent with herself and with what you told her? | |",
        "| Is her Spanish natural? | |",
        "| Is her English natural? | |",
        "| Do her emotions fit what she says? | |",
        "| Would you enjoy talking to her every day? | |",
        "",
        "Notes:",
        "",
        "## System prompt used",
        "",
        "```text",
        system_prompt,
        "```",
    ]
    report = out_dir / "report.md"
    report.write_text("\n".join(lines), encoding="utf-8")

    by_scenario: dict[tuple, list] = {}
    for r in rows:
        by_scenario.setdefault((r["scenario"], r["run"]), []).append(r)
    for (sid, run), items in by_scenario.items():
        t = [f"# Transcript: {sid}, run {run}", ""]
        for r in items:
            t.append(f"**{r['turn']}. You:** {r['user']}")
            t.append("")
            if r["segments"]:
                said = " ".join(f"*({e})* {txt}" for e, txt in r["segments"])
            else:
                said = f"`{r['raw'].strip()[:400]}`"
            t.append(f"**Umi:** {said}")
            for fact in r["remember"]:
                t.append(f"> remember: {fact}")
            if r["problems"]:
                t.append(f"> ⚠ {'; '.join(r['problems'])}")
            t.append("")
        (out_dir / f"transcript_{sid}_run{run}.md").write_text("\n".join(t), encoding="utf-8")
    return report


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--server", default="http://127.0.0.1:8080", help="llama.cpp server base URL")
    ap.add_argument("--model", default=None, help="model name to send (llama-server ignores it)")
    ap.add_argument("--label", default=None, help="name for this run in the report folder")
    ap.add_argument("--card", default=str(REPO / "backend/prompts/umi.card.yaml"))
    ap.add_argument("--prompt", default=str(REPO / "backend/prompts/system_prompt.md"))
    ap.add_argument("--grammar", default=str(REPO / "backend/prompts/reply_format.gbnf"))
    ap.add_argument("--no-grammar", action="store_true", help="don't constrain output with the grammar")
    ap.add_argument("--lang-hint", action=argparse.BooleanOptionalAction, default=True,
                    help="append the language hint ('(Responde en español. Reply in Spanish.)' / '(Reply in English.)') to each user message sent, "
                         "from the detected language, not stored in the history (contract turn rule 7). "
                         "On by default; --no-lang-hint reproduces runs from before contract v0.2")
    ap.add_argument("--lang-retry", action=argparse.BooleanOptionalAction, default=True,
                    help="start a reply again once when its first sentence is in the other language, as the "
                         "core does (turn rule 7, contract v0.7); --no-lang-retry reproduces earlier runs")
    ap.add_argument("--comfort-note", action="store_true",
                    help="send the comfort note when the user feels bad, as backend/presets/8gb.yaml does (rule 11)")
    ap.add_argument("--scenarios", default="all", help="'all', 'smoke', 'comfort' (ten more sad messages), or comma-separated ids")
    ap.add_argument("--scenario-file", default=str(HERE / "scenarios.json"))
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--temperature", type=float, default=0.8)
    ap.add_argument("--max-tokens", type=int, default=256)
    ap.add_argument("--user-name", default="Gabox")
    ap.add_argument("--timeout", type=float, default=120.0)
    ap.add_argument("--out", default=str(HERE / "results"))
    ap.add_argument("--print-prompt", action="store_true", help="print the rendered system prompt and exit")
    args = ap.parse_args()

    try:
        card = load_card(args.card)
    except ValueError as err:
        print(err, file=sys.stderr)
        return 1
    system_prompt = render_prompt(card, Path(args.prompt).read_text(encoding="utf-8"), args.user_name)
    if args.print_prompt:
        print(system_prompt)
        return 0
    grammar = None if args.no_grammar else Path(args.grammar).read_text(encoding="utf-8")

    all_scenarios = json.loads(Path(args.scenario_file).read_text(encoding="utf-8"))["scenarios"]
    by_id = {s["id"]: s for s in all_scenarios}
    if args.scenarios == "all":
        chosen = [s for s in all_scenarios if s["id"] not in ("smoke", "comfort")]
    else:
        missing = [x for x in args.scenarios.split(",") if x not in by_id]
        if missing:
            print(f"Unknown scenario(s): {missing}. Known: {list(by_id)}", file=sys.stderr)
            return 1
        chosen = [by_id[x] for x in args.scenarios.split(",")]

    server = Server(args.server, args.timeout)
    try:
        server.get_json("/health")
    except Exception as err:
        print(f"Can't reach the model server at {args.server}/health ({err}).\n"
              "Start llama-server first (see the command at the top of this file).", file=sys.stderr)
        return 1
    model = server.model_name()
    prompt_tokens, exact = server.count_tokens(system_prompt)
    label = args.label or re.sub(r"[^A-Za-z0-9._-]+", "-", Path(model).stem)[:40]
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = Path(args.out) / f"{stamp}_{label}"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "system_prompt.txt").write_text(system_prompt, encoding="utf-8")

    print(f"Model: {model} · system prompt: {prompt_tokens} tokens{'' if exact else ' (estimate)'}"
          f" · grammar {'on' if grammar else 'off'} · language hint {'on' if args.lang_hint else 'off'}")
    rows: list[dict] = []
    with open(out_dir / "raw.jsonl", "w", encoding="utf-8") as log:
        for run in range(1, args.runs + 1):
            for scenario in chosen:
                print(f"\n{scenario['id']} (run {run}): {scenario['description']}")
                try:
                    rows += run_scenario(server, scenario, system_prompt, args, grammar, run, log)
                except (RuntimeError, urllib.error.URLError, TimeoutError) as err:
                    print(f"\nStopped: {err}", file=sys.stderr)
                    if grammar and "grammar" in str(err).lower():
                        print("The server rejected the grammar. Try --no-grammar, and check "
                              "backend/prompts/reply_format.gbnf (task A3).", file=sys.stderr)
                    return 1

    stats, gates = summarize(rows, prompt_tokens, exact)
    meta = {"label": label, "date": dt.datetime.now().isoformat(timespec="seconds"), "model": model,
            "scenarios": [s["id"] for s in chosen], "runs": args.runs, "grammar": bool(grammar),
            "lang_hint": args.lang_hint,
            "temperature": args.temperature, "max_tokens": args.max_tokens}
    (out_dir / "summary.json").write_text(json.dumps({"meta": meta, "stats": stats,
                                                      "gates": [list(g) for g in gates]},
                                                     ensure_ascii=False, indent=2), encoding="utf-8")
    report = write_report(out_dir, rows, stats, gates, meta, system_prompt)

    print("\nAutomatic gates:")
    for name, result, gate, ok in gates:
        print(f"  {'PASS' if ok else 'FAIL'}  {name}: {result} (gate {gate})")
    print(f"  Time to first sentence, median: {fmt_s(stats['ttfs_median'])}")
    print(f"\nReport: {report}\nRead the transcripts next to it and fill in your rating.")
    return 0 if all(g[3] for g in gates) else 2


if __name__ == "__main__":
    sys.exit(main())
