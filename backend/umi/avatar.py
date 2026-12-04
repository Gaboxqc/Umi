# Adapted from OpenAmika speech/api.py (avatar registry, banks and model files) (MIT, (c) 2026 MekaHime Inc.)
"""Her Live2D model for the app (docs/CONTRACTS.md sections 1, 3 and 5; Stage D).

    model = AvatarModel.from_card(card)        # None if the card's model folder has no *.model3.json
    model.summary()                            # GET /avatar
    model.file("Amika.model3.json")            # GET /avatar/files/<path>: (path, document or None)

Banks map her ten emotions and the four states to expressions and motions. An emotion ``banks.json``
doesn't have falls back to its OpenAmika key's entry there (contract section 1), then to motions named
after the emotion, then after the OpenAmika key; a state to motions starting with idle / listen / think /
sleep.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from umi.prompt import EMOTIONS

log = logging.getLogger("umi.avatar")

REPO_DIR = Path(__file__).resolve().parents[2]

# Contract section 1, the "OpenAmika key" column: lets a model made for OpenAmika play her emotions.
OPENAMIKA_KEYS = {
    "neutral": "casual_neutral", "happy": "casual_happy", "excited": "casual_very_happy",
    "teasing": "casual_playful", "affectionate": "intimate_caring", "flustered": "casual_embarrassed",
    "surprised": "casual_surprise", "sad": "casual_sad", "worried": "casual_worried",
    "annoyed": "casual_frustrated",
}
# State key -> motion-name prefixes to look for when banks.json has no entry.
STATES = {"__idle__": ("idle",), "__listening__": ("listen",), "__thinking__": ("think",),
          "__sleeping__": ("sleep",)}
MOTION, EXPRESSION = ".motion3.json", ".exp3.json"


class AvatarError(ValueError):
    pass


def _stem(path: Path, suffix: str) -> str:
    return path.name[: -len(suffix)]


def _named(stems: list[str], key: str) -> list[str]:
    """Motions named after ``key``: ``key`` itself and ``key.2``, ``key.3``… (OpenAmika's convention)."""
    return [s for s in stems if s == key or s.startswith(key + ".")]


def _entries(names: list[str]) -> list[dict]:
    return [{"name": n, "likelihood": 100} for n in names]


def _clean(entries) -> list[dict]:
    out = []
    for e in entries if isinstance(entries, list) else []:
        if isinstance(e, dict) and isinstance(e.get("name"), str) and e["name"].strip():
            like = e.get("likelihood", 100)
            like = float(like) if isinstance(like, (int, float)) and not isinstance(like, bool) else 100.0
            out.append({"name": e["name"].strip(), "likelihood": max(0.0, min(100.0, like))})
    return out


@dataclass
class AvatarModel:
    folder: Path
    model3: Path
    banks_path: Path
    motions: list[str] = field(default_factory=list)
    expressions: list[str] = field(default_factory=list)

    @classmethod
    def from_card(cls, card: dict, repo_dir: Path | None = None) -> "AvatarModel":
        """The card's model. AvatarError says why there is none (the app shows it)."""
        repo = repo_dir or REPO_DIR
        spec = card.get("avatar") or {}
        if spec.get("type", "live2d") != "live2d":
            raise AvatarError(f"avatar type {spec.get('type')!r} isn't supported (only live2d)")
        if not spec.get("model"):
            raise AvatarError("the card names no avatar model")
        path = Path(spec["model"])
        path = path if path.is_absolute() else repo / path
        if path.is_file() and path.name.endswith(".model3.json"):
            folder, model3 = path.parent, path
        elif path.is_dir():
            hits = sorted(path.glob("*.model3.json")) or sorted(path.rglob("*.model3.json"))
            if not hits:
                raise AvatarError(f"no *.model3.json in {path}")
            if len({h.parent for h in hits}) > 1 or len(hits) > 1:
                log.warning("avatar: %d model3.json files in %s, using %s", len(hits), path, hits[0].name)
            folder, model3 = path, hits[0]
        else:
            raise AvatarError(f"no avatar model at {path} (run tools\\stage_d\\setup_avatar.py)")
        banks = Path(spec["banks"]) if spec.get("banks") else folder / "banks.json"
        banks = banks if banks.is_absolute() else repo / banks
        model = cls(folder.resolve(), model3.resolve(), banks.resolve())
        model.motions = sorted(_stem(p, MOTION) for p in model.folder.rglob("*" + MOTION))
        model.expressions = sorted(_stem(p, EXPRESSION) for p in model.folder.rglob("*" + EXPRESSION))
        return model

    # ------------------------------------------------------------------ banks (contract section 1)

    @staticmethod
    def _read_banks(path: Path) -> tuple[dict, dict]:
        if not path.is_file():
            return {}, {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            log.warning("avatar: unreadable %s, using motion names", path)
            return {}, {}
        if not isinstance(raw, dict):
            return {}, {}
        config = raw.get("config") if isinstance(raw.get("config"), dict) else {}
        banks = raw.get("banks") if isinstance(raw.get("banks"), dict) else {}
        return config, banks

    def banks_doc(self) -> dict:
        """The model's own ``banks.json``, then the card's banks file on top of it, key by key and field by
        field (contract section 1), then the fallbacks."""
        config, given = self._read_banks(self.folder / "banks.json")
        over_config, over = ({}, {}) if self.banks_path == self.folder / "banks.json" else self._read_banks(self.banks_path)
        doc = {"config": {**config, **over_config}, "banks": {}}
        banks = {}
        for emotion in EMOTIONS:
            entry = given.get(emotion)
            if not isinstance(entry, dict):
                entry = given.get(OPENAMIKA_KEYS[emotion])            # a banks.json made for OpenAmika
            if isinstance(entry, dict):
                banks[emotion] = {"emotes": _clean(entry.get("emotes")), "movements": _clean(entry.get("movements"))}
            else:
                moves = _named(self.motions, emotion) or _named(self.motions, OPENAMIKA_KEYS[emotion])
                banks[emotion] = {"emotes": [], "movements": _entries(moves)}
        for state, prefixes in STATES.items():
            entry = given.get(state)
            if isinstance(entry, dict):
                banks[state] = {"emotes": _clean(entry.get("emotes")), "movements": _clean(entry.get("movements"))}
                continue
            moves = [m for m in self.motions if m.lower().startswith(prefixes)]
            banks[state] = {"emotes": [], "movements": _entries(moves)}
        if not banks["__idle__"]["movements"]:
            banks["__idle__"]["movements"] = _entries(self.motions)      # no idle*: any motion
        for state in ("__listening__", "__thinking__", "__sleeping__"):
            if not banks[state]["movements"] and not banks[state]["emotes"]:
                banks[state] = {"emotes": [], "movements": list(banks["__idle__"]["movements"])}
        if not any(banks["neutral"].values()):
            banks["neutral"] = {"emotes": [], "movements": list(banks["__idle__"]["movements"])}
        for key, entry in over.items():                   # the card's file: only the fields it gives
            if key in banks and isinstance(entry, dict):
                for part in ("emotes", "movements"):
                    if part in entry:
                        banks[key][part] = _clean(entry[part])
        doc["banks"] = banks
        return doc

    def summary(self) -> dict:
        doc = self.banks_doc()
        rel = self.model3.relative_to(self.folder).as_posix()
        return {"ok": True, "name": doc["config"].get("display_name") or self.folder.name,
                "model3_url": f"/avatar/files/{rel}", "config": doc["config"], "banks": doc["banks"],
                "motions": self.motions, "expressions": self.expressions}

    # ------------------------------------------------------------------ files (contract section 3)

    def file(self, rel: str) -> tuple[Path, dict | None]:
        """The file at ``rel`` in the model folder, and for the model3.json the document to send instead."""
        try:
            target = (self.folder / rel).resolve()
        except (OSError, ValueError):
            raise AvatarError("bad path") from None
        if self.folder not in target.parents:
            raise PermissionError(rel)
        if not target.is_file():
            raise FileNotFoundError(rel)
        if target.name.endswith(".model3.json"):
            return target, self.model_document(target)
        return target, None

    def model_document(self, target: Path) -> dict | None:
        """pixi-live2d-display ignores motion files a model3.json doesn't list: add the folder's."""
        try:
            doc = json.loads(target.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            log.warning("avatar: unreadable %s, sending it as it is", target.name)
            return None
        refs = doc.setdefault("FileReferences", {})
        base = target.parent
        if not refs.get("Motions"):
            motions = [{"File": p.relative_to(base).as_posix(), "FadeInTime": 0.5, "FadeOutTime": 0.5}
                       for p in sorted(base.rglob("*" + MOTION))]
            if motions:
                refs["Motions"] = {"Idle": motions}
        if not refs.get("Expressions"):
            exps = [{"Name": _stem(p, EXPRESSION), "File": p.relative_to(base).as_posix()}
                    for p in sorted(base.rglob("*" + EXPRESSION))]
            if exps:
                refs["Expressions"] = exps
        return doc
