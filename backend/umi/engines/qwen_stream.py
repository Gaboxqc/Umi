# Adapted from faster-qwen3-tts 0.5.4 faster_qwen3_tts/model.py, generate_voice_clone_streaming
# (MIT, (c) 2026 Andres Marafioti; see THIRD_PARTY_NOTICES.md)
"""Voice-clone streaming with a smaller first chunk (task B7).

The library yields every ``chunk_size`` codec steps for the whole sentence, so her first audio waits
for a full chunk (8 steps ≈ 0.64 s of audio; ~1.0 s in the core while the LLM shares the GPU).
Here the model runs step by step and the steps are grouped as ``first`` steps for the first chunk,
then ``rest`` steps per chunk, so the first audio comes out sooner at the same generation speed.

Each chunk is decoded with up to ``context`` codec frames of left context (the tail of the
reference codes, then the sentence's own frames), as the library does once it is calibrated. The
library's first chunks decode the whole reference plus everything so far instead, which costs more
the longer the clip.

Imports torch and faster-qwen3-tts: only ``QwenTTS`` loads this module, after the model is loaded.
"""
from __future__ import annotations

import logging
import time
from typing import Iterator

import torch
from faster_qwen3_tts.streaming import fast_generate_streaming

from umi.engines.tts import regroup

log = logging.getLogger("umi")


@torch.inference_mode()
def stream_voice_clone(model, *, text: str, language: str, ref_audio: str, ref_text: str,
                       max_new_tokens: int, first: int, rest: int, context: int = 25,
                       timings: dict | None = None) -> Iterator[tuple]:
    """Yield (audio float array, sample rate) per chunk. ``model`` is a loaded FasterQwen3TTS.
    Sampling settings are the library's defaults for generate_voice_clone_streaming."""
    t0 = time.perf_counter()
    m, talker, config, tie, tam, tth, tpe, ref_codes = model._prepare_generation(
        text=text, language=language, ref_audio=ref_audio, ref_text=ref_text,
        xvec_only=False, non_streaming_mode=False, append_silence=True)
    timings = timings if timings is not None else {}
    timings["prepare_s"] = time.perf_counter() - t0
    tokenizer = m.speech_tokenizer
    steps = fast_generate_streaming(
        talker=talker, talker_input_embeds=tie, attention_mask=tam, trailing_text_hiddens=tth,
        tts_pad_embed=tpe, config=config, max_new_tokens=max_new_tokens, min_new_tokens=2,
        temperature=0.9, top_k=50, top_p=1.0, do_sample=True, repetition_penalty=1.05,
        chunk_size=1, predictor_graph=model.predictor_graph, talker_graph=model.talker_graph)

    history = ref_codes[-context:] if ref_codes is not None else None
    frames = (codes[0] for codes, _ in steps)          # chunk_size=1: one [16] frame per step
    for i, group in enumerate(regroup(frames, first, rest)):
        t_dec = time.perf_counter()
        new = torch.stack(group)
        if history is not None:
            history = history.to(device=new.device, dtype=new.dtype)
        window = new if history is None else torch.cat([history, new], dim=0)
        n_ctx = window.shape[0] - new.shape[0]
        audio_list, sr = tokenizer.decode({"audio_codes": window.unsqueeze(0)})
        audio = audio_list[0]
        audio = audio.flatten().cpu().numpy() if hasattr(audio, "cpu") else audio.flatten()
        per_frame = len(audio) / window.shape[0]
        chunk = audio[int(round(n_ctx * per_frame)):]
        history = window[-context:]
        if i == 0:
            t = timings
            t["first_chunk_s"] = time.perf_counter() - t0
            t["first_decode_s"] = time.perf_counter() - t_dec
            log.info("tts first chunk %.2f s (prepare %.2f s, codec decode %.3f s, %d steps)",
                     t["first_chunk_s"], t.get("prepare_s", 0.0), t["first_decode_s"], len(group))
        yield chunk, sr
