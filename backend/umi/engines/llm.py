"""LLM engine: a streaming client for llama.cpp's OpenAI-compatible server.

Implements the ``LLM`` interface from docs/CONTRACTS.md section 6:

    llm = LlamaServerLLM(Settings.load().llm)
    cancel = asyncio.Event()
    async for text in llm.stream_chat(messages, grammar=grammar, max_tokens=256, cancel=cancel):
        for seg in parser.feed(text):
            ...

Every request turns Qwen3.5's thinking off (``chat_template_kwargs``), sends the reply grammar when
one is given (Stage A decision: per request, not ``--grammar-file``), and strips any
``<think>...</think>`` that still comes back. Setting ``cancel`` ends the stream at once, even while
the server is silent; the generator then simply returns. Server and connection failures raise
``LLMError``.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
from typing import AsyncIterator

import httpx

from umi.reply_parser import ThinkStripper
from umi.settings import LLMSettings

CHAT_PATH = "/v1/chat/completions"


class LLMError(RuntimeError):
    """The model server failed: unreachable, an HTTP error, an error event or a timeout."""


class LlamaServerLLM:
    def __init__(self, settings: LLMSettings | None = None, *,
                 transport: httpx.AsyncBaseTransport | None = None):
        self.settings = settings or LLMSettings()
        timeout = httpx.Timeout(self.settings.read_timeout_s, connect=self.settings.connect_timeout_s)
        # trust_env=False: the server is always local, so never route through a proxy from the
        # environment (and never send anything anywhere else).
        self._client = httpx.AsyncClient(base_url=self.settings.url.rstrip("/"), timeout=timeout,
                                         transport=transport, trust_env=False)

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "LlamaServerLLM":
        return self

    async def __aexit__(self, *exc) -> None:
        await self.aclose()

    async def health(self) -> bool:
        """True when llama-server answers /health with 200 (it answers 503 while loading)."""
        try:
            resp = await self._client.get("/health")
        except httpx.HTTPError:
            return False
        return resp.status_code == 200

    def build_payload(self, messages: list[dict], *, grammar: str | None, max_tokens: int) -> dict:
        payload = {
            "model": "local",  # llama-server ignores it
            "messages": messages,
            "stream": True,
            "temperature": self.settings.temperature,
            "top_p": self.settings.top_p,
            "max_tokens": max_tokens,
            "chat_template_kwargs": {"enable_thinking": False},
        }
        if grammar:
            payload["grammar"] = grammar
        return payload

    async def stream_chat(self, messages: list[dict], *, grammar: str | None,
                          max_tokens: int, cancel: asyncio.Event) -> AsyncIterator[str]:
        if cancel.is_set():
            return
        payload = self.build_payload(messages, grammar=grammar, max_tokens=max_tokens)
        think = ThinkStripper()
        cancelled = asyncio.ensure_future(cancel.wait())
        try:
            try:
                request = self._client.build_request("POST", CHAT_PATH, json=payload)
                response = await _until_cancel(self._client.send(request, stream=True), cancelled)
            except httpx.ConnectTimeout:
                # Windows retries a refused localhost connection for ~2 s, so a stopped server can
                # look like a timeout rather than a refusal.
                raise LLMError(f"Can't reach llama-server at {self.settings.url} (connect timed out "
                               f"after {self.settings.connect_timeout_s:.0f} s). Is it running?") from None
            except httpx.TimeoutException as err:
                raise LLMError(f"llama-server at {self.settings.url} timed out ({err!r})") from None
            except httpx.HTTPError as err:
                raise LLMError(f"Can't reach llama-server at {self.settings.url} ({err!r}). "
                               "Is it running?") from None
            if response is None:  # cancelled while connecting
                return
            try:
                if response.status_code != 200:
                    body = (await response.aread()).decode("utf-8", "replace")[:500]
                    raise LLMError(f"llama-server returned HTTP {response.status_code}: {body}")
                lines = response.aiter_lines()
                while True:
                    try:
                        line = await _until_cancel(anext(lines), cancelled)
                    except StopAsyncIteration:
                        break
                    except httpx.TimeoutException:
                        raise LLMError(f"llama-server sent nothing for "
                                       f"{self.settings.read_timeout_s:.0f} s") from None
                    except httpx.HTTPError as err:
                        raise LLMError(f"Stream from llama-server broke ({err!r})") from None
                    if line is None:  # cancelled
                        return
                    piece, done = _parse_sse_line(line)
                    if piece:
                        text = think.feed(piece)
                        if text and not cancel.is_set():
                            yield text
                    if done:
                        break
                rest = think.close()
                if rest and not cancel.is_set():
                    yield rest
            finally:
                await response.aclose()
        finally:
            cancelled.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await cancelled


async def _until_cancel(awaitable, cancelled: asyncio.Future):
    """Await ``awaitable`` unless ``cancelled`` finishes first; then return None."""
    task = asyncio.ensure_future(awaitable)
    if cancelled.done():
        task.cancel()
    else:
        await asyncio.wait({task, cancelled}, return_when=asyncio.FIRST_COMPLETED)
    if task.done() and not task.cancelled():
        return task.result()  # re-raises the task's exception, StopAsyncIteration included
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await task
    return None


def _parse_sse_line(line: str) -> tuple[str, bool]:
    """One server-sent-events line → (content text, stream finished)."""
    line = line.strip()
    if not line.startswith("data:"):
        return "", False
    data = line[5:].strip()
    if data == "[DONE]":
        return "", True
    try:
        obj = json.loads(data)
    except json.JSONDecodeError:
        return "", False
    if "error" in obj:
        err = obj["error"]
        message = err.get("message", err) if isinstance(err, dict) else err
        raise LLMError(f"llama-server error: {message}")
    text = []
    for choice in obj.get("choices") or []:
        text.append((choice.get("delta") or {}).get("content") or "")
    return "".join(text), False
