"""Config loading: TOML file deep-merged over built-in defaults."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

DEFAULTS: dict[str, Any] = {
    "voice": {
        "name": "en-US-AriaNeural",
        "rate": "+0%",
        "volume": "+0%",
        "pitch": "+0Hz",
        "speak_title": True,
        "dialogue": {"name": "", "rate": "+0%", "pitch": "+0Hz"},
    },
    "pacing": {
        "lead_in": 0.8,
        "sentence_pause": 0.28,
        "paragraph_pause": 0.70,
        "scene_break_pause": 1.70,
        "title_hold": 3.20,
        "outro_hold": 3.00,
        "tail": 1.20,
    },
    "card": {"max_chars": 190, "max_sentences": 2},
    "tts": {"concurrency": 3, "retries": 6},
    "video": {"width": 1920, "height": 1080, "fps": 30, "crf": 20, "preset": "medium"},
    "style": {
        "font": "Georgia",
        "font_size": 54,
        "title_font": "Georgia",
        "title_size": 100,
        "author_size": 42,
        "spoken_color": "FFFFFF",
        "unspoken_color": "7E848E",
        "dialogue_color": "FFD98A",
        "accent": "7AA2F7",
        "outline": 3,
        "shadow": 2,
        "margin_h": 260,
        "margin_v": 250,
        "line_spacing": 12,
    },
    "background": {
        "colors": ["0F0C29", "302B63", "24243E"],
        "speed": 0.006,
        "grain": 5,
        "vignette": True,
    },
    "waveform": {
        "enabled": True,
        "height": 90,
        "color": "7AA2F7",
        "opacity": 0.5,
        "margin": 70,
    },
    "audio": {"normalize": True, "target_lufs": -16, "peak_db": -1.5},
    "progress": {"enabled": True, "height": 4, "color": "", "alpha": 0x30},
    "music": {"enabled": False, "path": "", "gain_db": -26, "duck": True},
}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


class Config(dict):
    """Dict with attribute-ish section access and dotted lookup."""

    def __getattr__(self, name: str) -> Any:
        try:
            value = self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc
        return Config(value) if isinstance(value, dict) else value

    def get_path(self, dotted: str, default: Any = None) -> Any:
        node: Any = self
        for part in dotted.split("."):
            if not isinstance(node, dict) or part not in node:
                return default
            node = node[part]
        return node


def load(path: str | Path | None) -> Config:
    data = DEFAULTS
    if path:
        p = Path(path)
        if p.is_file():
            with p.open("rb") as fh:
                data = _merge(DEFAULTS, tomllib.load(fh))
        else:
            raise FileNotFoundError(f"config not found: {p}")
    return Config(data)
