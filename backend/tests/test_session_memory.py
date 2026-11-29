"""Her memory in the session (tasks C2 and C4's messages): turn rule 6 writes #remember facts that pass
the filter, a cancelled turn writes nothing, and the app can list and forget facts."""
from __future__ import annotations

import asyncio

from test_memory import FakeEmbedder
from test_session import Client
from test_turns import HOLD, run

from umi.memory import MemoryStore
from umi.settings import MemorySettings

REMEMBERING = ('[happy]"A dog named Toby? Cute!"\n'
               '#remember: User has a dog named Toby.\n'
               '#remember: The time is 11:47.\n'
               '#remember: Umi likes strawberry snacks.\n'
               '#remember: User said hello.')
SISTER = '[happy]"Say hi to Ana for me!"\n#remember: User\'s sister is called Ana.'


def with_memory(c: Client, tmp_path) -> MemoryStore:
    store = MemoryStore(MemorySettings(), FakeEmbedder(), path=tmp_path / "memory.db").open()
    c.session.engines.memory = store
    return store


def test_a_protected_turn_saves_only_real_facts(tmp_path):
    async def main():
        c = Client(REMEMBERING)
        store = with_memory(c, tmp_path)
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="I got a dog, his name is Toby")
        await c.session.drain()
        assert c.of("memory.saved") == []                 # not protected yet (rule 6)
        await c.say(type="playback.started", turn_id="t1", seq=0)
        await c.session.drain()
        saved, = c.of("memory.saved")
        assert saved == {"type": "memory.saved", "id": saved["id"], "fact": "User has a dog named Toby.",
                         "updated": False}
        assert [(f.text, f.turn_id) for f in store.list()] == [("User has a dog named Toby.", "t1")]
        await c.session.close()
    run(main())


def test_a_fact_she_already_has_word_for_word_sends_nothing(tmp_path):
    async def main():
        c = Client(SISTER, SISTER, voice=False, hearing=False)
        store = with_memory(c, tmp_path)
        await c.start()
        for tid in ("t1", "t2"):
            await c.say(type="user.text", turn_id=tid, text="My sister Ana is visiting this weekend")
            await c.session.drain()
        assert [m["fact"] for m in c.of("memory.saved")] == ["User's sister is called Ana."]
        assert [(f.text, f.turn_id) for f in store.list()] == [("User's sister is called Ana.", "t1")]
        await c.session.close()
    run(main())


def test_a_cancelled_turn_saves_nothing(tmp_path):
    async def main():
        c = Client(REMEMBERING, SISTER)
        store = with_memory(c, tmp_path)
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="I got a dog, his name is Toby")
        await c.session.drain()
        await c.say(type="user.text", turn_id="t2", text="Actually, my sister Ana is here")  # rule 3
        await c.session.drain()
        assert c.of("turn.end", turn_id="t1")[-1]["status"] == "cancelled"
        await c.say(type="playback.started", turn_id="t1", seq=0)      # too late: it's gone
        await c.say(type="playback.started", turn_id="t2", seq=0)
        await c.session.drain()
        assert [m["fact"] for m in c.of("memory.saved")] == ["User's sister is called Ana."]
        assert [f.text for f in store.list()] == ["User's sister is called Ana."]
        await c.session.close()
    run(main())


def test_a_turn_stopped_before_it_was_heard_saves_nothing(tmp_path):
    async def main():
        c = Client(['[happy]"A dog', HOLD, ' named Toby!"\n#remember: User has a dog named Toby.'])
        store = with_memory(c, tmp_path)
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="I got a dog, his name is Toby")
        await asyncio.wait_for(c.llm.holding.wait(), 5)    # mid-reply, nothing heard yet
        await c.say(type="interrupt")
        c.llm.release.set()
        await c.session.drain()
        assert c.of("turn.end", turn_id="t1")[-1]["status"] in ("cancelled", "interrupted")
        await c.say(type="playback.started", turn_id="t1", seq=0)
        await c.session.drain()
        assert c.of("memory.saved") == [] and store.list() == []
        await c.session.close()
    run(main())


def test_saying_it_again_rewrites_the_fact(tmp_path):
    async def main():
        c = Client(SISTER, '[happy]"Ana again!"\n#remember: User has a sister named Ana.')
        store = with_memory(c, tmp_path)
        await c.start()
        for tid in ("t1", "t2"):
            await c.say(type="user.text", turn_id=tid, text="My sister Ana")
            await c.session.drain()
            await c.say(type="playback.started", turn_id=tid, seq=0)
            await c.session.drain()
        first, second = c.of("memory.saved")
        assert first["id"] == second["id"] and (first["updated"], second["updated"]) == (False, True)
        assert [f.text for f in store.list()] == ["User has a sister named Ana."]
        await c.session.close()
    run(main())


def test_no_store_saves_nothing_and_says_why():
    async def main():
        c = Client(REMEMBERING)
        c.session.engines.memory_problem = "Umi's memory didn't load: test"
        await c.start()
        assert [e["code"] for e in c.of("error")] == ["memory_unavailable"]
        await c.say(type="user.text", turn_id="t1", text="I got a dog, his name is Toby")
        await c.session.drain()
        await c.say(type="playback.started", turn_id="t1", seq=0)
        await c.session.drain()
        assert c.of("memory.saved") == []
        await c.say(type="memory.list")
        assert c.of("error")[-1]["code"] == "memory_unavailable"
        await c.session.close()
    run(main())


def test_the_app_lists_and_forgets_memories(tmp_path):
    async def main():
        c = Client()
        store = with_memory(c, tmp_path)
        toby = store.add("User has a dog named Toby.", "t0").fact
        ana = store.add("User's sister is called Ana.", "t0").fact
        await c.start()
        await c.say(type="memory.list")
        items, = c.of("memory.items")
        assert [f["fact"] for f in items["facts"]] == ["User's sister is called Ana.", "User has a dog named Toby."]
        assert items["facts"][0] == {"id": ana.id, "fact": ana.text, "saved_at": ana.saved_at, "last_used_at": None}
        await c.say(type="memory.forget", id=toby.id)
        assert c.of("memory.forgotten") == [{"type": "memory.forgotten", "id": toby.id, "fact": toby.text}]
        assert [f.id for f in store.list()] == [ana.id]
        await c.say(type="memory.forget", id=toby.id)
        assert c.of("error")[-1]["code"] == "memory_not_found"
        await c.say(type="memory.forget", id="1")
        assert c.of("error")[-1]["code"] == "bad_message"
        await c.session.close()
    run(main())


def test_what_she_saved_comes_back_in_a_later_request(tmp_path):
    async def main():
        c = Client(REMEMBERING, '[happy]"Toby is the best boy!"')
        with_memory(c, tmp_path)
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="I got a dog, his name is Toby")
        await c.session.drain()
        await c.say(type="playback.started", turn_id="t1", seq=0)
        await c.session.drain()
        await c.say(type="user.text", turn_id="t2", text="¿Cómo está Toby?")
        await c.session.drain()
        last = c.llm.requests[-1][-1]["content"]
        assert last.startswith("(What you remember about Gabox; bring it up only if it fits:\n"
                               "- User has a dog named Toby.)\n\n¿Cómo está Toby?")
        assert all("What you remember" not in m["content"] for m in c.session.turns.history())
        await c.session.close()
    run(main())


def test_a_greeting_gets_no_memory_block(tmp_path):
    async def main():
        c = Client('[happy]"¡Hola!"', '[happy]"¿Toby?"', voice=False, hearing=False)
        store = with_memory(c, tmp_path)
        store.add("User has a dog named Toby.")
        await c.start()
        await c.say(type="user.text", turn_id="t1", text="Hola Umi, ¿qué tal tu día?")
        await c.session.drain()
        await c.say(type="user.text", turn_id="t2", text="¿Cómo está Toby? Hoy no quiso salir a caminar.")
        await c.session.drain()
        first, second = (r[-1]["content"] for r in c.llm.requests)
        assert not first.startswith("(What you remember") and second.startswith("(What you remember")
        await c.session.close()
    run(main())
