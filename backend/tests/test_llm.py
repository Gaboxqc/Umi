"""Tests for backend/umi/engines/llm.py (docs/CONTRACTS.md section 6, task B1)."""
from __future__ import annotations

import asyncio
import importlib.util
import json
import socket
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

from umi.engines.llm import LLMError, LlamaServerLLM
from umi.reply_parser import ReplyParser
from umi.settings import LLMSettings

REPO = Path(__file__).resolve().parents[2]
MESSAGES = [{"role": "system", "content": "sys"}, {"role": "user", "content": "Hey, how are you?"}]


def run(coro, timeout: float = 10):
    """Run a test coroutine; a turn that hangs fails the test instead of the whole run."""
    return asyncio.run(asyncio.wait_for(coro, timeout))


def sse(*pieces: str, done: bool = True) -> bytes:
    lines = [f"data: {json.dumps({'choices': [{'index': 0, 'delta': {'content': p}}]})}\n\n" for p in pieces]
    if done:
        lines.append("data: [DONE]\n\n")
    return "".join(lines).encode("utf-8")


def transport_for(body: bytes = b"", status: int = 200, seen: list | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, content=body, headers={"Content-Type": "text/event-stream"})
    return httpx.MockTransport(handler)


async def collect(llm, *, cancel=None, grammar=None, max_tokens=64):
    cancel = cancel or asyncio.Event()
    return [t async for t in llm.stream_chat(MESSAGES, grammar=grammar, max_tokens=max_tokens, cancel=cancel)]


# --------------------------------------------------------------------------- request payload


def test_payload_turns_thinking_off_and_sends_grammar():
    seen: list[httpx.Request] = []

    async def go():
        async with LlamaServerLLM(LLMSettings(temperature=0.7, top_p=0.9),
                                  transport=transport_for(sse("x"), seen=seen)) as llm:
            await collect(llm, grammar="root ::= \"x\"", max_tokens=99)

    run(go())
    body = json.loads(seen[0].content)
    assert seen[0].url.path == "/v1/chat/completions"
    assert body["chat_template_kwargs"] == {"enable_thinking": False}
    assert body["grammar"] == 'root ::= "x"'
    assert body["stream"] is True
    assert (body["temperature"], body["top_p"], body["max_tokens"]) == (0.7, 0.9, 99)
    assert body["messages"] == MESSAGES


def test_payload_without_grammar():
    llm = LlamaServerLLM()
    assert "grammar" not in llm.build_payload(MESSAGES, grammar=None, max_tokens=10)
    run(llm.aclose())


def test_default_settings_match_stage_a():
    s = LLMSettings()
    assert (s.url, s.temperature, s.top_p, s.max_tokens) == ("http://127.0.0.1:8080", 0.8, 0.95, 256)


# --------------------------------------------------------------------------- streaming


def test_streams_pieces_in_order():
    async def go():
        async with LlamaServerLLM(transport=transport_for(sse('[happy]"Hi', ' there!"'))) as llm:
            return await collect(llm)

    assert "".join(run(go())) == '[happy]"Hi there!"'


def test_strips_think_block_split_across_chunks():
    async def go():
        body = sse("<thi", "nk>I should be ", "cute.</th", 'ink>[happy]"Hi!"')
        async with LlamaServerLLM(transport=transport_for(body)) as llm:
            return await collect(llm)

    assert "".join(run(go())) == '[happy]"Hi!"'


def test_ignores_comments_keepalives_and_bad_json():
    body = b": keep-alive\n\ndata: not json\n\n" + sse('[neutral]"Ok."')
    async def go():
        async with LlamaServerLLM(transport=transport_for(body)) as llm:
            return await collect(llm)

    assert "".join(run(go())) == '[neutral]"Ok."'


def test_stream_without_done_marker_still_ends():
    async def go():
        async with LlamaServerLLM(transport=transport_for(sse('[happy]"Yo."', done=False))) as llm:
            return await collect(llm)

    assert "".join(run(go())) == '[happy]"Yo."'


# --------------------------------------------------------------------------- errors


def test_http_error_raises_llm_error():
    async def go():
        async with LlamaServerLLM(transport=transport_for(b'{"error":"grammar parse"}', status=400)) as llm:
            await collect(llm)

    with pytest.raises(LLMError, match="HTTP 400.*grammar parse"):
        run(go())


def test_error_event_in_stream_raises():
    body = sse('[happy]"Hi', done=False) + b'data: {"error": {"message": "context full"}}\n\n'

    async def go():
        async with LlamaServerLLM(transport=transport_for(body)) as llm:
            await collect(llm)

    with pytest.raises(LLMError, match="context full"):
        run(go())


def test_connection_refused_raises_llm_error():
    with socket.socket() as s:  # a free port with nothing listening
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]

    async def go():
        async with LlamaServerLLM(LLMSettings(url=f"http://127.0.0.1:{port}", connect_timeout_s=1)) as llm:
            await collect(llm)

    # Linux refuses at once; Windows retries for ~2 s, so there the 1 s connect timeout fires.
    # Both must read as "can't reach".
    with pytest.raises(LLMError, match="Can't reach"):
        run(go())


def test_connect_timeout_reads_as_cant_reach():
    def handler(request):
        raise httpx.ConnectTimeout("slow", request=request)

    async def go():
        async with LlamaServerLLM(transport=httpx.MockTransport(handler)) as llm:
            await collect(llm)

    with pytest.raises(LLMError, match="Can't reach.*connect timed out"):
        run(go())


def test_read_timeout_raises_llm_error():
    def handler(request):
        raise httpx.ReadTimeout("no data", request=request)

    async def go():
        async with LlamaServerLLM(transport=httpx.MockTransport(handler)) as llm:
            await collect(llm)

    with pytest.raises(LLMError, match="timed out"):
        run(go())


# --------------------------------------------------------------------------- cancel


def test_cancel_before_start_sends_nothing():
    seen: list[httpx.Request] = []

    async def go():
        cancel = asyncio.Event()
        cancel.set()
        async with LlamaServerLLM(transport=transport_for(sse("x"), seen=seen)) as llm:
            return await collect(llm, cancel=cancel)

    assert run(go()) == [] and seen == []


def test_cancel_stops_a_silent_stream_at_once():
    """The server sends one piece and then goes quiet: cancel must not wait for it."""
    async def body():
        yield sse('[happy]"Hel', done=False)
        await asyncio.sleep(30)
        yield sse('lo"')

    def handler(request):
        return httpx.Response(200, content=body())

    async def go():
        cancel = asyncio.Event()
        got = []
        async with LlamaServerLLM(transport=httpx.MockTransport(handler)) as llm:
            t0 = time.perf_counter()
            async for piece in llm.stream_chat(MESSAGES, grammar=None, max_tokens=10, cancel=cancel):
                got.append(piece)
                asyncio.get_running_loop().call_later(0.05, cancel.set)
            return got, time.perf_counter() - t0

    got, elapsed = run(go())
    assert got == ['[happy]"Hel']
    assert elapsed < 2


# --------------------------------------------------------------------------- against the Stage A mock server


@pytest.fixture(scope="module")
def mock_server():
    spec = importlib.util.spec_from_file_location("mock_llama_server",
                                                  REPO / "tools/stage_a/mock_llama_server.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    server = ThreadingHTTPServer(("127.0.0.1", 0), mod.Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}", mod
    server.shutdown()
    server.server_close()


def test_mock_server_reply_streams_through_the_parser(mock_server):
    url, mod = mock_server

    async def go():
        parser, segments_per_chunk = ReplyParser(), []
        async with LlamaServerLLM(LLMSettings(url=url)) as llm:
            assert await llm.health()
            async for piece in llm.stream_chat(MESSAGES, grammar=None, max_tokens=64,
                                               cancel=asyncio.Event()):
                segments_per_chunk.append(parser.feed(piece))
        return segments_per_chunk, parser.close()

    per_chunk, end = run(go())
    assert len(per_chunk) > 3  # really streamed, not one blob
    first = next(i for i, segs in enumerate(per_chunk) if segs)
    assert first < len(per_chunk) - 1  # the first segment came out before the stream ended
    assert [(s.emotion, s.text) for s in end.all_segments] == [
        ("happy", "Hey, it's good to see you!"), ("teasing", "Did you miss me, or were you just bored?")]


def test_mock_server_cancel_mid_stream(mock_server):
    url, mod = mock_server

    async def go():
        cancel, got = asyncio.Event(), []
        async with LlamaServerLLM(LLMSettings(url=url)) as llm:
            async for piece in llm.stream_chat(MESSAGES, grammar=None, max_tokens=64, cancel=cancel):
                got.append(piece)
                if len(got) == 2:
                    cancel.set()
        return got

    got = run(go())
    assert len(got) == 2
    assert "".join(got) != mod.REPLIES["en"]


def test_mock_server_wrong_path_is_an_error(mock_server):
    url, _ = mock_server

    async def go():
        async with LlamaServerLLM(LLMSettings(url=url + "/nope")) as llm:
            assert not await llm.health()
            await collect(llm)

    with pytest.raises(LLMError, match="HTTP 404"):
        run(go())
