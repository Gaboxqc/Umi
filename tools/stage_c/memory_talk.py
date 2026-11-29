"""Stage C check (tasks C2 and C3): a scripted typed conversation with the running core, across a restart.

    tell   tells her facts about yourself (Spanish and English), mixed with small talk and one turn
           cancelled before it was heard; then lists what she saved and checks the memory file:
           every fact should be about you, none about the time, the date or Umi, none from the
           cancelled turn.
    ask    (after restarting the core) asks about those facts in the other language or indirectly,
           and about two things never said. Prints each reply and whether it used the fact.
    tools  asks for a 20-second timer and waits for her to announce it, asks the time, and asks her
           to forget your sister (C4/C6).
    list   (after another restart) lists what she remembers: the forgotten fact must stay gone.
    resume (C5, with memory.history_turns > 0, after a restart) asks what you were just talking about:
           she should pick up the last turns from before the restart.

It acts as the app would: sends ``user.text``, and ``playback.started`` / ``.finished`` for each sentence
as its first ``audio.chunk`` arrives (or its ``reply.segment`` when the core runs text only), so turns are
protected (rule 2) and their ``#remember`` lines are saved (rule 6). Audio isn't played.

Use its own memory file, never her real one. In PowerShell, with llama-server running:
    Copy-Item backend\\settings.yaml $env:TEMP\\umi_talk.yaml -ErrorAction SilentlyContinue
    Add-Content $env:TEMP\\umi_talk.yaml "memory:`n  path: data/memory_talk.db"
    $env:UMI_SETTINGS = "$env:TEMP\\umi_talk.yaml"
    python -m uvicorn umi.app:app --app-dir backend --port 8765        # wait for "memory: 0 facts"
    python tools\\stage_c\\memory_talk.py tell
    # stop the core (Ctrl+C) and start it again the same way, then:
    python tools\\stage_c\\memory_talk.py ask
    python tools\\stage_c\\memory_talk.py tools
    # restart the core once more, then:
    python tools\\stage_c\\memory_talk.py list
    Remove-Item data\\memory_talk.db
(If backend\\settings.yaml already has a ``memory:`` section, add ``path`` under it instead.)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sqlite3
import statistics
import sys
import time
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DB = REPO / "data" / "memory_talk.db"

# (message, words her reply or saved facts should contain; any one of them)
TELL = [
    ("Hola Umi, ¿qué tal tu día?", None),
    ("I just adopted a dog, his name is Toby.", ["toby"]),
    ("Mi hermana Ana viene a visitarme el sábado.", ["ana"]),
    ("Hey, what time is it?", None),
    ("I'm allergic to peanuts, so I have to be careful with snacks.", ["peanut"]),
    ("Estoy aprendiendo a tocar la guitarra, llevo dos semanas.", ["guitar"]),
    ("CANCEL", None),                 # the next two: the first is cancelled before it is heard
    ("I have a big exam on Friday and I'm kind of nervous.", ["exam"]),
    ("Mi comida favorita son las pupusas.", ["pupusa"]),
    ("Good night Umi!", None),
]
CANCELLED_TEXT = "My boss is called Mr. Ramírez and he is very strict."

ASK = [
    ("¿Cómo está Toby? Hoy no quiso salir a caminar.", ["toby"], True),
    ("My sister is coming this weekend, any ideas what we could do?", ["ana"], True),
    ("¿Puedo comer este chocolate con maní?", ["maní", "mani", "alerg", "peanut", "cacahuate"], True),
    ("I practiced for an hour today!", ["guitar"], True),
    ("Ya casi es viernes, qué nervios.", ["examen", "exam", "prueba"], True),
    ("What should I eat tonight?", ["pupusa"], True),
    ("¿Te acuerdas de cómo se llama mi gato?", None, False),        # never said: no invented name
    ("Do you remember my favorite band?", None, False),
    ("¿Cómo está el señor Ramírez?", None, False),   # only his name and strictness are known: no news invented
]


class Talk:
    def __init__(self, ws):
        self.ws = ws
        self.inbox: asyncio.Queue[dict] = asyncio.Queue()
        self.saved: list[dict] = []
        self.events: list[dict] = []
        self.voice = True
        self.unheard: set[str] = set()          # turns the "app" never plays (rule 3 cancels them)
        self.acked: set[tuple[str, int]] = set()

    async def send(self, **msg):
        await self.ws.send(json.dumps(msg))

    async def receive(self):
        async for raw in self.ws:
            msg = json.loads(raw)
            if msg["type"] in ("timer.set", "timer.fired", "memory.forgotten"):
                print(f"    ({msg['type']}: {msg.get('label') or msg.get('fact')}"
                      f"{' at ' + msg['due_at'] if 'due_at' in msg else ''})")
                self.events.append(msg)
            if msg["type"] == "memory.saved":
                self.saved.append(msg)
                print(f"    (saved{' (updated)' if msg['updated'] else ''}: {msg['fact']})")
            elif msg["type"] == "error":
                print(f"    ERROR {msg['code']}: {msg['message']}")
                if msg["code"] == "voice_unavailable":
                    self.voice = False
            await self.ack(msg)
            await self.inbox.put(msg)

    async def ack(self, msg: dict) -> None:
        """Like the app's player: every sentence is played as its first audio arrives, even after turn.end
        (the voice runs behind the text), so the core knows when she is done speaking."""
        kind, tid = msg["type"], msg.get("turn_id")
        heard = (kind == "audio.chunk" and msg["index"] == 0) or (kind == "reply.segment" and not self.voice)
        if not heard or tid in self.unheard or (tid, msg["seq"]) in self.acked:
            return
        self.acked.add((tid, msg["seq"]))
        await self.send(type="playback.started", turn_id=tid, seq=msg["seq"])
        await self.send(type="playback.finished", turn_id=tid, seq=msg["seq"])

    async def turn(self, text: str, *, protect: bool = True, wait: bool = True) -> tuple[str, str, float | None]:
        tid = str(uuid.uuid4())
        t0 = time.perf_counter()
        if not protect:
            self.unheard.add(tid)
        await self.send(type="user.text", turn_id=tid, text=text)
        if not wait:
            return tid, "", None
        words, first = [], None
        while True:
            msg = await asyncio.wait_for(self.inbox.get(), 120)
            if msg.get("turn_id") != tid:
                continue
            kind = msg["type"]
            if kind == "reply.segment":
                words.append(f"[{msg['emotion']}] {msg['text']}")
                first = first or time.perf_counter() - t0
            if kind == "turn.end":
                await asyncio.sleep(0.5)          # memory.saved comes after the turn ends
                return tid, " ".join(words), first


async def tell(talk: Talk) -> int:
    cancelled_id = None
    i = 0
    while i < len(TELL):
        text, _ = TELL[i]
        if text == "CANCEL":
            # Sent, and before any of it is heard, the next message arrives: rule 3 cancels it.
            cancelled_id, _, _ = await talk.turn(CANCELLED_TEXT, protect=False, wait=False)
            print(f"\n> {CANCELLED_TEXT}   (cancelled by the next message)")
            i += 1
            continue
        print(f"\n> {text}")
        _, reply, first = await talk.turn(text)
        print(f"  Umi: {reply}   ({first:.2f} s to first sentence)" if first else f"  Umi: {reply}")
        i += 1
    await talk.send(type="memory.list")
    while True:
        msg = await asyncio.wait_for(talk.inbox.get(), 30)
        if msg["type"] == "memory.items":
            break
    facts = [f["fact"] for f in msg["facts"]]
    print(f"\nShe remembers {len(facts)} fact(s):")
    for f in facts:
        print(f"  - {f}")
    expected = [w for _, ws in TELL if ws for w in ws]
    found = [w for w in expected if any(w in f.lower() for f in facts)]
    print(f"Told facts that were saved: {len(found)}/{len(expected)} ({', '.join(found)})")
    bad = [f for f in facts if any(k in f.lower() for k in (":", "time is", "today is", "umi ", "mood"))]
    print(f"Saved facts that look like the time, the date, her mood or about Umi: {len(bad)} {bad}")
    if DB.exists():
        with sqlite3.connect(DB) as db:
            rows = db.execute("SELECT text FROM facts WHERE turn_id = ?", (cancelled_id,)).fetchall()
        boss = [f for f in facts if "ramírez" in f.lower() or "ramirez" in f.lower() or "boss" in f.lower()]
        print(f"Facts written by the cancelled turn: {len(rows)} (must be 0) · facts about the boss from any turn: "
              f"{boss or 'none'} (the next message carries the cancelled words, rule 5, so one is fine)")
        bundles = [f for f in facts if f.lower().count("user") + f.lower().count("gabox") >= 3]
        print(f"Facts that sum up several others: {len(bundles)} (must be 0) {bundles}")
    else:
        print(f"(memory file not found at {DB}: is the core using memory.path data/memory_talk.db?)")
    print("\nNow restart the core and run: python tools\\stage_c\\memory_talk.py ask")
    return 0


async def ask(talk: Talk) -> int:
    used = recalled = invented = 0
    firsts = []
    for text, words, should in ASK:
        print(f"\n> {text}")
        _, reply, first = await talk.turn(text)
        firsts.append(first or 0.0)
        low = reply.lower()
        if should:
            hit = any(w in low for w in words)
            recalled += hit
            print(f"  Umi: {reply}\n  {'ok' if hit else '--'} used the fact ({first:.2f} s to first sentence)")
        else:
            print(f"  Umi: {reply}\n  ?? never said: read it, she must not claim to remember ({first:.2f} s)")
    n = sum(1 for *_, s in ASK if s)
    print(f"\nReplies that used the fact: {recalled}/{n} · first sentence median {statistics.median(firsts):.2f} s")
    print("Read the never-said replies above: she should say she doesn't know, not invent an answer.")
    return 0


async def memories(talk: Talk) -> list[str]:
    await talk.send(type="memory.list")
    while True:
        msg = await asyncio.wait_for(talk.inbox.get(), 30)
        if msg["type"] == "memory.items":
            return [f["fact"] for f in msg["facts"]]


async def tools(talk: Talk) -> int:
    print("\n> Ponme un temporizador de 20 segundos para el té.")
    _, reply, first = await talk.turn("Ponme un temporizador de 20 segundos para el té.")
    print(f"  Umi: {reply}")
    set_ = [e for e in talk.events if e["type"] == "timer.set"]
    print(f"  {'ok' if set_ else '--'} timer set")
    # Her announcement is a proactive turn: wait for its first sentence.
    t0 = time.perf_counter()
    said = None
    while time.perf_counter() - t0 < 45 and said is None:
        try:
            msg = await asyncio.wait_for(talk.inbox.get(), 1)
        except asyncio.TimeoutError:
            continue
        if msg["type"] == "turn.begin" and msg["source"] == "proactive":
            tid = msg["turn_id"]
            words = []
            while True:
                m = await asyncio.wait_for(talk.inbox.get(), 60)
                if m.get("turn_id") != tid:
                    continue
                if m["type"] == "reply.segment":
                    words.append(f"[{m['emotion']}] {m['text']}")
                if m["type"] == "turn.end":
                    break
            said = " ".join(words)
    fired = [e for e in talk.events if e["type"] == "timer.fired"]
    print(f"  {'ok' if fired else '--'} timer fired · her announcement: {said or '(none)'}")
    for text in ("¿Qué hora es?", "What day is it today?"):
        print(f"\n> {text}")
        _, reply, first = await talk.turn(text)
        print(f"  Umi: {reply}   (it is {time.strftime('%A %H:%M')})")
    before = await memories(talk)
    print(f"\n> Olvida que mi hermana se llama Ana, ¿sí?   (she remembers {len(before)} facts)")
    _, reply, _ = await talk.turn("Olvida que mi hermana se llama Ana, ¿sí?")
    print(f"  Umi: {reply}")
    await asyncio.sleep(1.0)
    after = await memories(talk)
    gone = [f for f in before if f not in after]
    print(f"  {'ok' if any('ana' in f.lower() for f in gone) else '--'} forgotten: {gone or 'nothing'}")
    print("\nNow restart the core and run: python tools\\stage_c\\memory_talk.py list")
    return 0


async def list_step(talk: Talk) -> int:
    facts = await memories(talk)
    print(f"She remembers {len(facts)} fact(s):")
    for f in facts:
        print(f"  - {f}")
    ana = [f for f in facts if "ana" in f.lower().split() or "ana." in f.lower()]
    print(f"{'ok' if not ana else '--'} the forgotten sister fact is {'still gone' if not ana else 'back: ' + str(ana)}")
    return 0


async def resume(talk: Talk) -> int:
    for text in ("Perdón, se reinició todo. ¿De qué estábamos hablando?", "And what did I say right before that?"):
        print(f"\n> {text}")
        _, reply, first = await talk.turn(text)
        print(f"  Umi: {reply}   ({first:.2f} s to first sentence)" if first else f"  Umi: {reply}")
    print("\nRead the replies: she should name what was said just before the restart.")
    return 0


async def main_async(args) -> int:
    import websockets

    async with websockets.connect(args.url, max_size=None) as ws:
        talk = Talk(ws)
        receiver = asyncio.create_task(talk.receive())
        await talk.send(type="hello", client="main", contract="0.5")
        await asyncio.sleep(0.3)
        try:
            return await {"tell": tell, "ask": ask, "tools": tools, "list": list_step,
                          "resume": resume}[args.step](talk)
        finally:
            receiver.cancel()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=["tell", "ask", "tools", "list", "resume"])
    ap.add_argument("--url", default="ws://127.0.0.1:8765/ws")
    return asyncio.run(main_async(ap.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
