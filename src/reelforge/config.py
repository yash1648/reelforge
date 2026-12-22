"""Persistent user configuration, quality modes, and secret-free fallback policies."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .core import SUPPORTED_CAPTION_PRESETS, ForgeError, write_json

QUALITY_PROFILES: dict[str, dict[str, Any]] = {
    "fast": {
        "max_context_chars": 6000,
        "sample_fps": 2.0,
        "director_enabled": False,
        "provider_timeout": 20.0,
        "max_tokens": 512,
    },
    "balanced": {
        "max_context_chars": 12000,
        "sample_fps": 4.0,
        "director_enabled": True,
        "provider_timeout": 35.0,
        "max_tokens": 1024,
    },
    "maximum": {
        "max_context_chars": 24000,
        "sample_fps": 6.0,
        "director_enabled": True,
        "provider_timeout": 60.0,
        "max_tokens": 1536,
    },
}

_FORBIDDEN_SECRET_KEYS = frozenset({"api_key", "token", "secret", "password", "authorization"})


@dataclass
class UserConfig:
    provider: str = "baseline"
    provider_url: str = ""
    provider_model: str = ""
    api_key_env: str = ""
    allow_remote_api: bool = False
    quality: str = "balanced"
    fallback_policy: str = "deterministic"  # "deterministic" or "strict"
    default_framing: str = "smart"
    default_caption_preset: str = "clean_minimal"
    default_ranking_mode: str = "semantic"

    def validate(self) -> None:
        if self.quality not in QUALITY_PROFILES:
            raise ForgeError(f"Unsupported quality mode: {self.quality}")
        if self.fallback_policy not in {"deterministic", "strict"}:
            raise ForgeError(f"Unsupported fallback policy: {self.fallback_policy}")
        if self.default_framing not in {"fit", "center", "smart", "face"}:
            raise ForgeError(f"Unsupported default framing: {self.default_framing}")
        if self.default_caption_preset not in SUPPORTED_CAPTION_PRESETS:
            raise ForgeError(f"Unsupported default caption preset: {self.default_caption_preset}")


def default_config_path() -> Path:
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg) if xdg else Path.home() / ".config"
    return base / "reelforge" / "config.json"


def load_user_config(path: Path | None = None) -> UserConfig:
    target = path or default_config_path()
    if not target.is_file():
        return UserConfig()
    try:
        raw = json.loads(target.read_text())
    except (OSError, ValueError) as exc:
        raise ForgeError("Malformed user configuration file") from exc
    if not isinstance(raw, dict):
        raise ForgeError("User configuration must be a JSON object")
    if any(k.lower() in _FORBIDDEN_SECRET_KEYS for k in raw):
        raise ForgeError("Plaintext API secrets are forbidden in config; use api_key_env")
    valid_fields = set(UserConfig.__dataclass_fields__)
    filtered = {k: v for k, v in raw.items() if k in valid_fields}
    cfg = UserConfig(**filtered)
    cfg.validate()
    return cfg


def save_user_config(cfg: UserConfig, path: Path | None = None) -> Path:
    cfg.validate()
    target = path or default_config_path()
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_json(target, asdict(cfg))
    os.chmod(target, 0o600)
    return target
