"""Memory store (task C1) with a fake embedder: words that mean the same thing in Spanish and English
share a dimension, every other word gets a hashed one."""
from __future__ import annotations

import re
import threading
import zlib

import numpy as np
import pytest

from umi.engines.embed import HFEmbedder, download
from umi.memory import ANCHOR_MESSAGES, REFERENCE_FACTS, MemoryStore, memory_block
from umi.settings import MemorySettings, Settings

CONCEPTS = [
    {"dog", "dogs", "perro", "perrito", "toby"},
    {"sister", "hermana", "ana"},
    {"coffee", "café", "cafe"},
    {"exam", "examen", "test"},
    {"rain", "rainy", "rains", "lluvia", "lloviendo"},
    {"guitar", "guitarra"},
    {"cat", "gato", "luna"},
]
HASHED = 256


class FakeEmbedder:
    def __init__(self):
        self.calls: list[list[str]] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        out = []
        for text in texts:
            v = np.zeros(len(CONCEPTS) + HASHED)
            for w in re.findall(r"\w+", text.lower()):
                hit = [i for i, c in enumerate(CONCEPTS) if w in c]
                for i in hit:
                    v[i] += 3.0
                if not hit:
                    v[len(CONCEPTS) + zlib.crc32(w.encode()) % HASHED] += 1.0
            out.append(list(v))
        return out


class Clock:
    def __init__(self):
        self.n = 0

    def __call__(self) -> str:
        self.n += 1
        return f"2026-11-29T10:{self.n:02d}:00-06:00"


def settings(**kw) -> MemorySettings:
    return MemorySettings(**{"duplicate_threshold": 0.75, "floor": 0.28, "top_k": 3, **kw})


def store(tmp_path, embedder=None, clock=None, **kw) -> MemoryStore:
    return MemoryStore(settings(**kw), embedder or FakeEmbedder(), path=tmp_path / "memory.db",
                       clock=clock or Clock()).open()


def test_add_list_get_and_forget(tmp_path):
    s = store(tmp_path)
    a = s.add("User has a dog named Toby.", "t1")
    b = s.add("User's sister is called Ana.", "t2")
    assert not a.updated and not b.updated and a.fact.id != b.fact.id
    assert [f.text for f in s.list()] == ["User's sister is called Ana.", "User has a dog named Toby."]
    assert s.get(a.fact.id).turn_id == "t1" and s.get(a.fact.id).last_used_at is None
    assert len(s) == 2
    assert s.forget(a.fact.id).text == "User has a dog named Toby."
    assert s.forget(a.fact.id) is None
    assert [f.text for f in s.list()] == ["User's sister is called Ana."]


def test_facts_and_forgetting_survive_a_restart(tmp_path):
    s = store(tmp_path)
    toby = s.add("User has a dog named Toby.", "t1").fact
    ana = s.add("User's sister is called Ana.", "t2").fact
    s.forget(ana.id)
    s.close()
    again = store(tmp_path)
    assert [f.text for f in again.list()] == ["User has a dog named Toby."]
    assert [h.fact.id for h in again.search("¿Cómo está Toby?")] == [toby.id]
    assert again.search("Mi hermana vino") == []


def test_a_near_duplicate_rewrites_the_old_fact(tmp_path):
    s = store(tmp_path)
    old = s.add("User has a dog named Toby.", "t1").fact
    saved = s.add("User's dog is called Toby.", "t2")
    assert saved.updated and saved.fact.id == old.id and saved.similarity >= 0.75
    assert saved.replaced == "User has a dog named Toby."
    assert [f.text for f in s.list()] == ["User's dog is called Toby."]
    fact = s.get(old.id)
    assert fact.turn_id == "t2" and fact.saved_at == old.saved_at and fact.updated_at > old.updated_at


def test_the_same_fact_again_writes_nothing(tmp_path):
    s = store(tmp_path)
    old = s.add("User has a dog named Toby.", "t1").fact
    saved = s.add("  user has a dog named  Toby. ", "t2")
    assert saved.unchanged and not saved.updated and saved.fact.id == old.id
    fact = s.get(old.id)
    assert fact.text == "User has a dog named Toby." and fact.turn_id == "t1" and fact.updated_at == old.updated_at


def test_different_facts_stay_separate(tmp_path):
    s = store(tmp_path)
    s.add("User has a dog named Toby.")
    s.add("User has a cat called Luna.")
    s.add("User drinks coffee without sugar.")
    assert len(s.list()) == 3


def test_the_threshold_comes_from_settings(tmp_path):
    s = store(tmp_path, duplicate_threshold=0.999)
    s.add("User has a dog named Toby.")
    assert not s.add("User's dog is called Toby.").updated
    assert len(s) == 2


def test_search_finds_an_english_fact_from_spanish(tmp_path):
    s = store(tmp_path)
    s.add("User has a dog named Toby.")
    s.add("User's sister is called Ana.")
    s.add("User has an exam on Friday.")
    s.add("User likes rainy days.")
    hits = s.search("Estoy nervioso por el examen")
    assert hits[0].fact.text == "User has an exam on Friday."
    assert hits[0].score >= 0.28
    assert s.search("Está lloviendo muchísimo")[0].fact.text == "User likes rainy days."


def test_search_keeps_top_k_above_the_floor_best_first(tmp_path):
    s = store(tmp_path, duplicate_threshold=1.01)      # the fake would merge these dog facts
    for f in ("User has a dog named Toby.", "User's dog Toby likes the park.", "Toby the dog is old.",
              "User's dog sleeps a lot.", "User drinks coffee."):
        s.add(f)
    hits = s.search("How's my dog Toby?", top_k=2)
    assert len(hits) == 2
    assert hits[0].score >= hits[1].score
    assert all("og" in h.fact.text for h in hits)
    assert s.search("How's my dog Toby?", floor=2.0) == []
    assert s.search("How's my dog Toby?", top_k=0) == []


def test_nothing_comes_back_for_something_never_said(tmp_path):
    s = store(tmp_path)
    s.add("User has a dog named Toby.")
    s.add("User drinks coffee without sugar.")
    assert s.search("What's the capital of France?") == []
    assert s.search("   ") == []


def test_search_on_an_empty_store(tmp_path):
    assert store(tmp_path).search("¿Cómo está Toby?") == []


def test_search_sets_last_used_only_when_touching(tmp_path):
    s = store(tmp_path)
    toby = s.add("User has a dog named Toby.").fact
    s.search("Toby", touch=False)
    assert s.get(toby.id).last_used_at is None
    s.search("Toby")
    assert s.get(toby.id).last_used_at is not None


def test_scores_lists_every_fact_best_first(tmp_path):
    s = store(tmp_path)
    s.add("User has a dog named Toby.")
    s.add("User drinks coffee.")
    scores = s.scores("my dog")
    assert len(scores) == 2 and scores[0][1] > scores[1][1]


def test_update_by_id(tmp_path):
    s = store(tmp_path)
    exam = s.add("User has an exam on Friday.", "t1").fact
    assert s.update(exam.id, "User's exam moved to Monday.").text == "User's exam moved to Monday."
    assert s.get(exam.id).turn_id == "t1"
    assert s.update(999, "nothing") is None
    assert s.search("el examen")[0].fact.id == exam.id


def test_empty_facts_are_refused(tmp_path):
    s = store(tmp_path)
    with pytest.raises(ValueError):
        s.add("   ")
    with pytest.raises(ValueError):
        s.update(1, "")


def test_whitespace_in_a_fact_is_tidied(tmp_path):
    assert store(tmp_path).add("  User   likes\nrainy days. ").fact.text == "User likes rainy days."


def test_a_new_embedder_model_reembeds_the_stored_facts(tmp_path):
    s = store(tmp_path, embed_model="old-model")
    s.add("User has a dog named Toby.")
    s.close()
    emb = FakeEmbedder()
    again = store(tmp_path, embedder=emb, embed_model="new-model")
    assert ["User has a dog named Toby."] in emb.calls
    rows = again._conn().execute("SELECT DISTINCT model FROM facts").fetchall()
    assert rows == [("new-model",)]
    emb.calls.clear()
    again.close()
    store(tmp_path, embedder=emb, embed_model="new-model")
    assert ["User has a dog named Toby."] not in emb.calls


def test_the_centres_are_embedded_once_at_open(tmp_path):
    emb = FakeEmbedder()
    s = store(tmp_path, embedder=emb)
    assert emb.calls == [list(ANCHOR_MESSAGES), list(REFERENCE_FACTS)]
    s.add("User has a dog named Toby.")
    s.search("Toby")
    assert len(emb.calls) == 4


def test_using_a_closed_store_is_an_error(tmp_path):
    s = MemoryStore(settings(), FakeEmbedder(), path=tmp_path / "m.db")
    with pytest.raises(RuntimeError):
        s.list()


def test_relative_paths_are_under_the_repo(tmp_path):
    # conftest points the repo root at tmp_path, so tests never touch the real data/
    assert MemoryStore(MemorySettings()).path == tmp_path / "data" / "memory.db"


def test_item_matches_the_memory_items_message(tmp_path):
    fact = store(tmp_path).add("User has a dog named Toby.").fact
    assert fact.item() == {"id": fact.id, "fact": "User has a dog named Toby.",
                           "saved_at": fact.saved_at, "last_used_at": None}


def test_threads_can_share_the_store(tmp_path):
    s = store(tmp_path, duplicate_threshold=1.01)
    errors = []

    def work(n):
        try:
            for k in range(10):
                s.add(f"User fact number {n} {k}.")
                s.search("fact")
        except Exception as err:   # pragma: no cover - the test fails on it
            errors.append(err)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(4)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors and len(s) == 40 == len(s.list())


def test_memory_block_is_turn_rule_8():
    assert memory_block([], "Gabox") == ""
    assert memory_block(["User has a dog named Toby.", "User's sister is called Ana."], "Gabox") == (
        "(What you remember about Gabox; bring it up only if it fits:\n"
        "- User has a dog named Toby.\n"
        "- User's sister is called Ana.)")


def test_memory_settings_load_from_yaml(tmp_path):
    f = tmp_path / "settings.yaml"
    f.write_text("memory:\n  top_k: 5\n  floor: 0.3\n", encoding="utf-8")
    s = Settings.load(f)
    assert (s.memory.top_k, s.memory.floor, s.memory.enabled) == (5, 0.3, True)
    assert s.memory.embed_model == "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"


def test_the_embedder_needs_load():
    with pytest.raises(RuntimeError):
        HFEmbedder().embed(["hi"])


def test_download_skips_files_already_there(tmp_path):
    (tmp_path / "config.json").write_text("{}")
    (tmp_path / "model.safetensors").write_bytes(b"")
    assert download("some/repo", tmp_path) == tmp_path    # no network call: it would fail here


# ----------------------------------------------------------------------------- C2: what is kept

def check(text, prompt=""):
    from umi.memory import check_fact
    return check_fact(text, user_name="Gabox", assistant_name="Umi", system_prompt=prompt)


@pytest.mark.parametrize("fact", [
    "User has a dog named Toby.", "Gabox won three games.", "User's birthday is on March 14.",
    "User has an exam on Friday.", "User calls Umi every morning.", "User is building an AI companion app.",
    "User loves cold coffee.", "User is allergic to peanuts.", "User's dog Toby is 5 years old.",
    "User started a new job in October.", "User prefers Spanish.",
])
def test_facts_about_the_user_are_kept(fact):
    from umi.prompt import system_prompt
    assert check(fact, system_prompt()) is None


@pytest.mark.parametrize("fact, reason", [
    # B7: the model echoed the prompt's date, time, mood and the user's name into #remember
    ("Today is Sunday, November 29, 2026.", "about the time or date"),
    ("The time is 11:47.", "about the time or date"),
    ("It is Sunday.", "about the time or date"),
    ("Gabox's name is Gabox.", "the user's name"),
    ("User's mood is energetic.", "mood from the prompt"),
    ("User's warmth is 0.8", "mood from the prompt"),
    ("User said hello", "small talk"),
    ("User greeted Umi in Spanish.", "small talk"),
    ("Umi likes strawberry snacks.", "about Umi"),
    ("She is an AI who lives on the desktop.", "about Umi"),
    ("I love anime openings.", "about Umi"),
    ("User's cat name was forgotten by the AI", "about Umi"),          # C2 PC run
    ("User wants Umi to remember the cat's name.", "about her memory"),
    ("User told the assistant about work.", "about Umi"),
    ("User's favorite band is unknown", "not known"),                   # C2 PC rerun
    ("User has not mentioned their job yet.", "not known"),
    ("User likes rainy nights.", "copied from the system prompt"),   # her likes, from the card
    ("Gabox's boss is Mr. Ramírez, Gabox is learning guitar, Gabox has a peanut allergy", "several facts in one"),
    ("User has a dog, user likes tea and user studies law.", "several facts in one"),   # C6 PC run
    ("Hi", "too short"),
    ("User " + "really " * 40 + "likes tea.", "too long"),
])
def test_what_is_not_a_fact_about_the_user_is_dropped(fact, reason):
    from umi.prompt import system_prompt
    assert check(fact, system_prompt()) == reason


@pytest.mark.parametrize("text, greeting", [
    ("Hola Umi, ¿qué tal tu día?", True),
    ("Good night Umi!", True),
    ("Hey, how are you doing today?", True),
    ("Buenos días, Gabox ya volvió", True),
    ("¿Cómo está Toby? Hoy no quiso salir a caminar.", False),
    ("Ugh, today was such a long day at work.", False),
    ("Hola, ¿puedo comer este chocolate con maní?", False),
    ("", False),
])
def test_is_greeting(text, greeting):
    from umi.memory import is_greeting
    assert is_greeting(text, ("Umi", "Gabox")) is greeting


def test_a_weekday_the_user_never_said_came_from_the_time_note():
    from umi.memory import check_fact
    def kept(fact, said):
        return check_fact(fact, user_name="Gabox", assistant_name="Umi", said=said)
    # D gate run, on a Friday: "What did I tell you about my job?" → "#remember: User works on Fridays"
    assert kept("User works on Fridays", "What did I tell you about my job?") == "a day from the time note"
    assert kept("User has an exam on Friday.", "Tengo un examen el viernes") is None
    assert kept("User has an exam on Friday.", "I have an exam on Friday") is None
    assert kept("User has an exam on Friday.", None) is None              # words unknown: as before
    assert kept("Gabox tiene un examen el viernes", "Hoy estudié cálculo") == "a day from the time note"
    assert kept("User asked what to do this weekend in December 2026", "¿Qué hago este fin de semana?") \
        == "a date from the time note"
    assert kept("User's birthday is on March 14.", "Mi cumpleaños es el 14 de marzo") is None


@pytest.mark.parametrize("fact, kept", [
    ("Memo decided to close Windows to rest", False), ("User owns a DMR No. and plans to test it for 15 seconds", False),
    ("User asked to mute the microphone", False), ("User is turning off the PC", False),
    ("User builds an AI companion app.", True), ("User wants to close the shop on Sundays", True),
    ("User prefers Windows over Linux", True), ("User is opening a bakery in March", True),
])
def test_a_moment_at_the_pc_is_not_a_memory(fact, kept):
    assert (check(fact) is None) is kept          # the first two: friend's test, 2026-12-30
