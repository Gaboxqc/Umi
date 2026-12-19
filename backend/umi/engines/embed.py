"""Embedder engine for her memory (docs/CONTRACTS.md sections 6 and 7, task C1).

``paraphrase-multilingual-MiniLM-L12-v2`` (C0 decision): Spanish and English in one space, fp16 on
the GPU inside the core (~230 MB of VRAM, ~5 ms per message on the PC). Mean pooling over at most
128 tokens, unit-length vectors, through plain transformers (already in the voice venv; no
sentence-transformers needed).

    embedder = HFEmbedder(settings.memory)
    embedder.load()                 # downloads into models/embed/minilm once, then loads it
    embedder.embed(["User has a dog named Toby."])   # [[0.01, -0.03, ...]] (384 floats)

torch and transformers load only in ``load()``, so the rest of the backend and its tests run without
them. Embedding is blocking: the core calls it from a worker thread.
"""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from umi.settings import REPO_DIR, MemorySettings

MAX_TOKENS = 128
WEIGHT_FILES = ("model.safetensors", "pytorch_model.bin")
TOKENIZER_FILES = ("config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json",
                   "sentencepiece.bpe.model")


def model_dir(settings: MemorySettings) -> Path:
    p = Path(settings.embed_path)
    return p if p.is_absolute() else REPO_DIR / p


def download(repo: str, dest: Path) -> Path:
    """The model files into ``dest`` (inside the app folder: CLAUDE.md gotcha), once."""
    if (dest / "config.json").exists() and any((dest / w).exists() for w in WEIGHT_FILES):
        return dest
    from huggingface_hub import HfApi, snapshot_download

    files = HfApi().list_repo_files(repo)
    weights = [w for w in WEIGHT_FILES if w in files][:1]
    snapshot_download(repo, local_dir=str(dest), allow_patterns=[*TOKENIZER_FILES, *weights])
    return dest


class HFEmbedder:
    """The ``Embedder`` interface (contract section 6) on a Hugging Face encoder, mean pooled."""

    def __init__(self, settings: MemorySettings | None = None):
        self.settings = settings or MemorySettings()
        self._model: Any = None         # transformers objects, loaded in load()
        self._tok: Any = None
        self._lock = threading.Lock()
        self.dim = 0

    @property
    def name(self) -> str:
        return self.settings.embed_model

    def load(self) -> None:
        if self._model is not None:
            return
        import torch
        from transformers import AutoModel, AutoTokenizer

        path = download(self.settings.embed_model, model_dir(self.settings))
        device = self.settings.device
        if device == "cuda" and not torch.cuda.is_available():
            raise RuntimeError("CUDA isn't available for the embedder (the CPU only with Gabox's OK)")
        dtype = torch.float16 if device == "cuda" else torch.float32
        self._tok = AutoTokenizer.from_pretrained(str(path))
        self._model = AutoModel.from_pretrained(str(path), dtype=dtype).to(device).eval()
        self.dim = len(self.embed(["warm up"])[0])

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self._model is None:
            raise RuntimeError("HFEmbedder.load() wasn't called")
        if not texts:
            return []
        import torch

        with self._lock, torch.inference_mode():
            batch = self._tok(list(texts), padding=True, truncation=True, max_length=MAX_TOKENS,
                              return_tensors="pt")
            batch = {k: v.to(self.settings.device) for k, v in batch.items()}
            hidden = self._model(**batch).last_hidden_state
            mask = batch["attention_mask"].unsqueeze(-1).to(hidden.dtype)
            vec = (hidden * mask).sum(1) / mask.sum(1).clamp(min=1)
            vec = torch.nn.functional.normalize(vec.float(), dim=-1)
        return vec.cpu().tolist()
