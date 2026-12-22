"""Versioned Creative Timeline IR v2 with validated layers, keyframes, easing, and effects."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from .core import FPS, SUPPORTED_FRAMINGS, US, ForgeError

MAX_LAYERS = 16
MAX_EFFECTS = 8
MAX_KEYFRAMES = 32
EASING_CURVES = frozenset({"linear", "ease_out", "ease_in_out", "back_out"})
TRANSITIONS = frozenset({"hard_cut", "crossfade", "fade_black", "slide", "subtle_zoom"})
EFFECT_TYPES = frozenset(
    {"punch_in", "subtle_zoom_out", "vignette", "color_grade", "freeze_emphasis"}
)
TEXT_ROLES = frozenset(
    {"hook_title", "lower_third", "speaker_label", "callout", "section_label", "closing_card"}
)
GRAPHIC_KINDS = frozenset({"progress_bar", "highlight_box", "accent_divider"})
_FORBIDDEN_EXPR_RE = re.compile(
    r"(ffmpeg|ffprobe|\$\(|`|\brm\s+-|\bsh\b|\bbash\b|filter_complex|\{|\}|\\)", re.IGNORECASE
)


def ease(kind: str, t: float) -> float:
    """Deterministic easing curve mapping normalized t in [0, 1] -> eased progress."""
    if kind not in EASING_CURVES:
        raise ForgeError(f"Unsupported easing curve: {kind}")
    x = max(0.0, min(1.0, float(t)))
    if kind == "linear":
        return x
    if kind == "ease_out":
        return 1.0 - (1.0 - x) ** 3
    if kind == "ease_in_out":
        return 4.0 * x**3 if x < 0.5 else 1.0 - ((-2.0 * x + 2.0) ** 3) / 2.0
    # back_out (subtle overshoot <= 1.10)
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * ((x - 1.0) ** 3) + c1 * ((x - 1.0) ** 2)


def _check_finite(val: float, name: str, lo: float, hi: float) -> None:
    if isinstance(val, bool) or not isinstance(val, int | float) or not math.isfinite(float(val)):
        raise ForgeError(f"Non-finite {name}")
    if not (lo <= float(val) <= hi):
        raise ForgeError(f"{name} out of safe range [{lo}, {hi}]")


def _check_text(text: str, limit: int = 120) -> None:
    if len(text) > limit or _FORBIDDEN_EXPR_RE.search(text):
        raise ForgeError("Unsafe or oversized creative layer text")


@dataclass(frozen=True)
class TransformKeyframe:
    time_us: int
    x: float = 540.0
    y: float = 960.0
    scale: float = 1.0
    opacity: float = 1.0
    rotation_deg: float = 0.0
    easing: str = "ease_out"

    def validate(self, duration_us: int) -> None:
        if type(self.time_us) is not int or not (0 <= self.time_us <= duration_us):
            raise ForgeError("Keyframe time_us out of clip bounds")
        _check_finite(self.x, "x", 0.0, 1080.0)
        _check_finite(self.y, "y", 0.0, 1920.0)
        _check_finite(self.scale, "scale", 0.1, 2.0)
        _check_finite(self.opacity, "opacity", 0.0, 1.0)
        _check_finite(self.rotation_deg, "rotation_deg", -45.0, 45.0)
        if self.easing not in EASING_CURVES:
            raise ForgeError(f"Unsupported easing: {self.easing}")


@dataclass(frozen=True)
class TextLayer:
    role: str
    text: str
    start_us: int
    end_us: int
    z_index: int = 10
    color_hex: str = "#FFFFFF"
    keyframes: list[TransformKeyframe] = field(default_factory=list)

    def validate(self, duration_us: int) -> None:
        if self.role not in TEXT_ROLES:
            raise ForgeError(f"Unsupported text layer role: {self.role}")
        _check_text(self.text)
        if type(self.start_us) is not int or type(self.end_us) is not int:
            raise ForgeError("Layer times must be integer microseconds")
        if not (0 <= self.start_us < self.end_us <= duration_us):
            raise ForgeError("Text layer times exceed clip duration")
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", self.color_hex):
            raise ForgeError("Invalid layer hex color")
        if len(self.keyframes) > MAX_KEYFRAMES:
            raise ForgeError("Too many keyframes on text layer")
        for kf in self.keyframes:
            kf.validate(duration_us)


@dataclass(frozen=True)
class GraphicLayer:
    kind: str
    start_us: int
    end_us: int
    color_hex: str = "#FFD700"
    z_index: int = 5
    intensity: float = 1.0

    def validate(self, duration_us: int) -> None:
        if self.kind not in GRAPHIC_KINDS:
            raise ForgeError(f"Unsupported graphic layer kind: {self.kind}")
        if type(self.start_us) is not int or type(self.end_us) is not int:
            raise ForgeError("Graphic layer times must be integer microseconds")
        if not (0 <= self.start_us < self.end_us <= duration_us):
            raise ForgeError("Graphic layer times exceed clip duration")
        if not re.fullmatch(r"#[0-9A-Fa-f]{6}", self.color_hex):
            raise ForgeError("Invalid graphic hex color")
        _check_finite(self.intensity, "intensity", 0.0, 1.0)


@dataclass(frozen=True)
class OverlayLayer:
    asset_id: str
    start_us: int
    end_us: int
    opacity: float = 0.9
    scale: float = 1.0
    z_index: int = 4

    def validate(self, duration_us: int) -> None:
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", self.asset_id):
            raise ForgeError("Invalid overlay asset_id")
        if type(self.start_us) is not int or type(self.end_us) is not int:
            raise ForgeError("Overlay times must be integer microseconds")
        if not (0 <= self.start_us < self.end_us <= duration_us):
            raise ForgeError("Overlay times exceed clip duration")
        _check_finite(self.opacity, "opacity", 0.0, 1.0)
        _check_finite(self.scale, "scale", 0.1, 1.5)


@dataclass(frozen=True)
class EffectEvent:
    kind: str
    start_us: int
    end_us: int
    intensity: float = 0.5

    def validate(self, duration_us: int) -> None:
        if self.kind not in EFFECT_TYPES:
            raise ForgeError(f"Unsupported effect: {self.kind}")
        if type(self.start_us) is not int or type(self.end_us) is not int:
            raise ForgeError("Effect times must be integer microseconds")
        if not (0 <= self.start_us < self.end_us <= duration_us):
            raise ForgeError("Effect times exceed clip duration")
        _check_finite(self.intensity, "intensity", 0.0, 1.0)


@dataclass(frozen=True)
class TransitionEvent:
    kind: str = "hard_cut"
    duration_us: int = 0

    def validate(self) -> None:
        if self.kind not in TRANSITIONS:
            raise ForgeError(f"Unsupported transition: {self.kind}")
        if type(self.duration_us) is not int or not (0 <= self.duration_us <= 1_000_000):
            raise ForgeError("Transition duration must be in [0, 1s]")


@dataclass(frozen=True)
class AudioTreatment:
    target_lufs: float = -14.0
    true_peak_dbtp: float = -1.0
    highpass_hz: int = 80
    compress: bool = True
    denoise: bool = False
    fade_in_ms: int = 60
    fade_out_ms: int = 120
    music_asset_id: str | None = None
    music_duck_db: float = -16.0

    def validate(self) -> None:
        _check_finite(self.target_lufs, "target_lufs", -30.0, -9.0)
        _check_finite(self.true_peak_dbtp, "true_peak_dbtp", -6.0, -0.1)
        if not (0 <= self.highpass_hz <= 200):
            raise ForgeError("highpass_hz out of range [0, 200]")
        if not (0 <= self.fade_in_ms <= 2000) or not (0 <= self.fade_out_ms <= 2000):
            raise ForgeError("fade_in_ms/fade_out_ms out of range [0, 2000]")
        if self.music_asset_id is not None and not re.fullmatch(
            r"[a-zA-Z0-9_-]{1,64}", self.music_asset_id
        ):
            raise ForgeError("Invalid music_asset_id")
        _check_finite(self.music_duck_db, "music_duck_db", -40.0, -3.0)


@dataclass
class CreativeTimeline:
    duration_us: int
    framing: str = "smart"
    caption_preset: str = "clean_minimal"
    editing_intensity: str = "balanced"  # minimal, balanced, dynamic
    reduced_motion: bool = False
    text_layers: list[TextLayer] = field(default_factory=list)
    graphic_layers: list[GraphicLayer] = field(default_factory=list)
    overlay_layers: list[OverlayLayer] = field(default_factory=list)
    effects: list[EffectEvent] = field(default_factory=list)
    transition_in: TransitionEvent = field(default_factory=TransitionEvent)
    transition_out: TransitionEvent = field(default_factory=TransitionEvent)
    audio: AudioTreatment = field(default_factory=AudioTreatment)
    version: int = 2
    width: int = 1080
    height: int = 1920
    fps: int = FPS

    def validate(self) -> None:
        if self.version != 2 or (self.width, self.height, self.fps) != (1080, 1920, 30):
            raise ForgeError("Unsupported creative timeline version or geometry")
        if self.framing not in SUPPORTED_FRAMINGS:
            raise ForgeError(f"Unsupported framing: {self.framing}")
        if self.editing_intensity not in {"minimal", "balanced", "dynamic"}:
            raise ForgeError(f"Unsupported editing_intensity: {self.editing_intensity}")
        if type(self.duration_us) is not int or not (US <= self.duration_us <= 600 * US):
            raise ForgeError("Creative clip duration out of bounds")
        total_layers = len(self.text_layers) + len(self.graphic_layers) + len(self.overlay_layers)
        if total_layers > MAX_LAYERS:
            raise ForgeError(f"Exceeded maximum creative layers ({MAX_LAYERS})")
        if len(self.effects) > MAX_EFFECTS:
            raise ForgeError(f"Exceeded maximum effects ({MAX_EFFECTS})")
        for tl in self.text_layers:
            tl.validate(self.duration_us)
        for gl in self.graphic_layers:
            gl.validate(self.duration_us)
        for ol in self.overlay_layers:
            ol.validate(self.duration_us)
        for ef in self.effects:
            ef.validate(self.duration_us)
        self.transition_in.validate()
        self.transition_out.validate()
        self.audio.validate()


def build_default_creative(
    duration_us: int,
    *,
    framing: str,
    caption_preset: str,
    intensity: str = "balanced",
    hook_title: str = "",
    reduced_motion: bool = False,
) -> CreativeTimeline:
    """Create deterministic creative timeline defaults respecting editing intensity."""
    text_layers: list[TextLayer] = []
    graphic_layers: list[GraphicLayer] = []
    effects: list[EffectEvent] = []
    trans_in = TransitionEvent("hard_cut", 0)
    trans_out = TransitionEvent("hard_cut", 0)

    if intensity in {"balanced", "dynamic"}:
        graphic_layers.append(
            GraphicLayer("progress_bar", 0, duration_us, color_hex="#FFD700", intensity=0.9)
        )
        if hook_title.strip():
            safe_title = re.sub(r"[{}|\\$`\x00-\x1f]", " ", hook_title.strip())[:70]
            if safe_title and not _FORBIDDEN_EXPR_RE.search(safe_title):
                text_layers.append(
                    TextLayer(
                        "hook_title",
                        safe_title,
                        0,
                        min(duration_us, 2_800_000),
                        color_hex="#FFFFFF",
                    )
                )
    if intensity == "dynamic":
        effects.append(EffectEvent("vignette", 0, duration_us, intensity=0.35))
        if not reduced_motion:
            trans_in = TransitionEvent("fade_black", 250_000)
            trans_out = TransitionEvent("fade_black", 300_000)

    ct = CreativeTimeline(
        duration_us=duration_us,
        framing=framing,
        caption_preset=caption_preset,
        editing_intensity=intensity,
        reduced_motion=reduced_motion,
        text_layers=text_layers,
        graphic_layers=graphic_layers,
        effects=effects,
        transition_in=trans_in,
        transition_out=trans_out,
    )
    ct.validate()
    return ct
