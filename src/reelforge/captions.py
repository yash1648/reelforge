"""Measured text layout, presets, safe zones, and glyph coverage before libass rendering."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from fontTools.ttLib import TTFont
from PIL import ImageFont

from .core import US, Clip, ForgeError, Transcript
from .process import run

SAFE_WIDTH_PX = 840  # 1080px canvas with 120px left/right safe margins


@dataclass(frozen=True)
class CaptionPreset:
    name: str
    font_size: int
    primary_colour: str
    secondary_colour: str
    outline_colour: str
    back_colour: str
    bold: int
    border_style: int
    outline: float
    shadow: float
    margin_v: int
    spacing: float = 0.0
    kinetic_pop: bool = False
    anim_style: str = "none"  # none, pop, bounce, fade, slide_up
    uppercase: bool = False


PRESETS: dict[str, CaptionPreset] = {
    "bold_kinetic": CaptionPreset(
        name="bold_kinetic",
        font_size=72,
        primary_colour="&H0000D7FF",
        secondary_colour="&H00FFFFFF",
        outline_colour="&H00121212",
        back_colour="&H80000000",
        bold=-1,
        border_style=1,
        outline=4.0,
        shadow=2.0,
        margin_v=340,
        kinetic_pop=True,
        anim_style="pop",
    ),
    "clean_minimal": CaptionPreset(
        name="clean_minimal",
        font_size=62,
        primary_colour="&H0000D7FF",
        secondary_colour="&H00FFFFFF",
        outline_colour="&H00202020",
        back_colour="&H80000000",
        bold=0,
        border_style=1,
        outline=3.0,
        shadow=1.0,
        margin_v=310,
        kinetic_pop=False,
        anim_style="none",
    ),
    "podcast_highlight": CaptionPreset(
        name="podcast_highlight",
        font_size=62,
        primary_colour="&H0048E5FF",
        secondary_colour="&H00FFFFFF",
        outline_colour="&H99101010",
        back_colour="&H99101010",
        bold=-1,
        border_style=3,
        outline=10.0,
        shadow=0.0,
        margin_v=320,
        kinetic_pop=False,
        anim_style="fade",
    ),
    "cinematic_minimal": CaptionPreset(
        name="cinematic_minimal",
        font_size=56,
        primary_colour="&H00A8E0F8",
        secondary_colour="&H00F2F2F2",
        outline_colour="&H00181818",
        back_colour="&H66000000",
        bold=0,
        border_style=1,
        outline=2.0,
        shadow=1.5,
        margin_v=290,
        spacing=2.0,
        kinetic_pop=False,
        anim_style="fade",
    ),
    "educational_highlight": CaptionPreset(
        name="educational_highlight",
        font_size=60,
        primary_colour="&H00FFD040",
        secondary_colour="&H00FFFFFF",
        outline_colour="&HCC162030",
        back_colour="&HCC162030",
        bold=-1,
        border_style=3,
        outline=12.0,
        shadow=0.0,
        margin_v=315,
        kinetic_pop=False,
        anim_style="fade",
    ),
    "documentary_clean": CaptionPreset(
        name="documentary_clean",
        font_size=58,
        primary_colour="&H0080D4FF",
        secondary_colour="&H00FAF7F0",
        outline_colour="&H001A1612",
        back_colour="&H70000000",
        bold=0,
        border_style=1,
        outline=2.5,
        shadow=2.5,
        margin_v=300,
        spacing=1.0,
        kinetic_pop=False,
        anim_style="fade",
    ),
    "creator_punch": CaptionPreset(
        name="creator_punch",
        font_size=74,
        primary_colour="&H0048FF88",
        secondary_colour="&H00FFFFFF",
        outline_colour="&H00101010",
        back_colour="&H90000000",
        bold=-1,
        border_style=1,
        outline=5.0,
        shadow=3.0,
        margin_v=350,
        kinetic_pop=True,
        anim_style="bounce",
        uppercase=True,
    ),
    "tech_neon": CaptionPreset(
        name="tech_neon",
        font_size=64,
        primary_colour="&H00FFFF30",
        secondary_colour="&H00F4FAFF",
        outline_colour="&H00281808",
        back_colour="&H88000000",
        bold=-1,
        border_style=1,
        outline=3.5,
        shadow=2.0,
        margin_v=330,
        spacing=1.5,
        kinetic_pop=False,
        anim_style="slide_up",
    ),
}


def _match_font(query: str) -> tuple[Path, str]:
    out = run(["fc-match", "-f", "%{file}|%{family}", query], timeout=10).strip()
    if "|" not in out:
        raise ForgeError("Install a font with caption glyph coverage")
    file_str, family = out.split("|", 1)
    path = Path(file_str)
    if not path.is_file():
        raise ForgeError("Install a font with caption glyph coverage")
    return path, family.split(",")[0].strip()


def _load_cmap(path: Path) -> set[int]:
    with TTFont(path, fontNumber=0) as font:
        cmap = font.getBestCmap()
        return set(cmap) if cmap else set()


def resolve_font_for_text(text: str) -> tuple[Path, str, set[int]]:
    """Find a host font covering all non-whitespace characters in text."""
    needed = {ord(c) for c in text if not c.isspace()}
    for candidate in ("Noto Sans", "DejaVu Sans"):
        try:
            path, family = _match_font(candidate)
            cov = _load_cmap(path)
            if needed <= cov:
                return path, family, cov
        except (ForgeError, OSError):
            continue

    # Query fontconfig by required codepoints for multilingual/script fallback
    if needed:
        hex_list = " ".join(f"{cp:x}" for cp in sorted(needed)[:16])
        try:
            path, family = _match_font(f":charset={hex_list}")
            cov = _load_cmap(path)
            if needed <= cov:
                return path, family, cov
        except (ForgeError, OSError):
            pass

    raise ForgeError("Unsupported caption glyph; configure a covering font before rendering")


def font_path() -> Path:
    path, _family = _match_font("DejaVu Sans")
    return path


def clean(text: str) -> str:
    return re.sub(r"[{}\\\x00-\x1f]", " ", text).strip()


def stamp(value: int, ass: bool = False) -> str:
    scale = 100 if ass else 1000
    units = round(value / US * scale)
    sec, sub = divmod(units, scale)
    minute, second = divmod(sec, 60)
    hour, minute = divmod(minute, 60)
    return (
        f"{hour}:{minute:02}:{second:02}.{sub:02}"
        if ass
        else f"{hour:02}:{minute:02}:{second:02},{sub:03}"
    )


def _is_emphasis_word(token: str) -> bool:
    stripped = re.sub(r"[^\w]", "", token)
    return len(stripped) >= 7 or any(ch.isdigit() for ch in stripped) or token.endswith("!")


def captions(
    transcript: Transcript,
    clip: Clip,
    directory: Path,
    preset_name: str = "clean_minimal",
    emphasis_words: list[str] | None = None,
    *,
    reduced_motion: bool = False,
    text_layers: list | None = None,
    speaker_color: str | None = None,
) -> list[str]:
    if preset_name not in PRESETS:
        raise ForgeError(f"Unknown caption preset: {preset_name}")
    preset = PRESETS[preset_name]

    # Collect all text in clip first to resolve a covering font across the whole clip.
    clip_texts: list[str] = []
    for segment in transcript.segments:
        if segment.end <= clip.start or segment.start >= clip.end:
            continue
        clip_texts.append(clean(segment.text))
    combined_chars = " ".join(clip_texts)
    path, font_family, coverage = resolve_font_for_text(combined_chars)
    face = ImageFont.truetype(str(path), preset.font_size)

    events: list[tuple[int, int, str, str]] = []
    warnings: list[str] = []

    for segment in transcript.segments:
        if segment.end <= clip.start or segment.start >= clip.end:
            continue
        text = clean(segment.text)
        if any(ord(c) not in coverage for c in text if not c.isspace()):
            raise ForgeError(
                "Unsupported caption glyph; configure a covering font before rendering"
            )
        if not segment.words:
            if segment.start < clip.start or segment.end > clip.end:
                continue
            tokens = text.split()
            line, lines = "", []
            for token in tokens:
                if face.getlength(token) > SAFE_WIDTH_PX:
                    raise ForgeError("Caption token too wide")
                if face.getlength((line + " " + token).strip()) > SAFE_WIDTH_PX:
                    lines.append(line)
                    line = token
                else:
                    line = (line + " " + token).strip()
            if line:
                lines.append(line)
            pages = [lines[i : i + 2] for i in range(0, len(lines), 2)]
            total_chars = max(1, sum(sum(len(ln) for ln in pg) for pg in pages))
            cursor = segment.start
            seg_dur = segment.end - segment.start
            for pg_idx, pg in enumerate(pages):
                pg_chars = max(1, sum(len(ln) for ln in pg))
                pg_end = (
                    segment.end
                    if pg_idx == len(pages) - 1
                    else min(segment.end, cursor + round(seg_dur * pg_chars / total_chars))
                )
                if pg_end > cursor:
                    events.append((cursor, pg_end, "\\N".join(pg), "\n".join(pg)))
                cursor = pg_end
            warnings.append("Segment captions: word emphasis unavailable")
            continue

        groups: list[list] = []
        group: list = []
        for word in segment.words:
            if word.start < clip.start or word.end > clip.end:
                continue
            token = clean(word.text)
            if face.getlength(token) > SAFE_WIDTH_PX:
                raise ForgeError("Caption token too wide")
            trial = " ".join(clean(w.text) for w in [*group, word])
            should_break = False
            if group:
                prev_tok = clean(group[-1].text)
                if (
                    face.getlength(trial) > SAFE_WIDTH_PX
                    or len(group) >= 5
                    or word.end - group[0].start > 2_800_000
                    or (len(group) >= 3 and prev_tok.endswith((",", ";", ":")))
                ):
                    should_break = True
            if should_break:
                groups.append(group)
                group = []
            group.append(word)
        if group:
            groups.append(group)

        for grp in groups:
            parts: list[str] = []
            if not reduced_motion:
                if preset.anim_style == "pop":
                    parts.append(r"{\fscx108\fscy108\t(0,80,\fscx100\fscy100)}")
                elif preset.anim_style == "bounce":
                    parts.append(
                        r"{\fscx114\fscy114\t(0,65,\fscx96\fscy96)\t(65,130,\fscx100\fscy100)}"
                    )
                elif preset.anim_style == "fade":
                    parts.append(r"{\fad(110,90)}")
                elif preset.anim_style == "slide_up":
                    parts.append(
                        rf"{{\fad(90,80)\move(540,{1920 - preset.margin_v + 28},540,{1920 - preset.margin_v},0,140)}}"
                    )
            if speaker_color and re.fullmatch(r"&H[0-9A-Fa-f]{8}", speaker_color):
                parts.append(rf"{{\1c{speaker_color}}}")
            cursor = grp[0].start
            emph_set = {w.lower() for w in (emphasis_words or ())}
            for word in grp:
                gap = round((word.start - cursor) / 10000)
                if gap > 0:
                    parts.append(f"{{\\k{gap}}}")
                dur_cs = max(1, round((word.end - word.start) / 10000))
                tok = clean(word.text)
                if preset.uppercase:
                    tok = tok.upper()
                tok_bare = re.sub(r"[^\w']", "", tok.lower())
                if (
                    preset.name in {"bold_kinetic", "creator_punch"} and _is_emphasis_word(tok)
                ) or (tok_bare and tok_bare in emph_set):
                    parts.append(f"{{\\kf{dur_cs}\\b1}}{tok} ")
                else:
                    parts.append(f"{{\\kf{dur_cs}}}{tok} ")
                cursor = word.end
            events.append(
                (
                    grp[0].start,
                    grp[-1].end,
                    "".join(parts).strip(),
                    " ".join(clean(w.text) for w in grp),
                )
            )

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_family},{preset.font_size},{preset.primary_colour},{preset.secondary_colour},{preset.outline_colour},{preset.back_colour},{preset.bold},0,0,0,100,100,{preset.spacing},0,{preset.border_style},{preset.outline},{preset.shadow},2,120,120,{preset.margin_v},1
Style: MotionTitle,{font_family},64,&H00FFFFFF,&H00FFFFFF,&HCC121418,&HCC121418,-1,0,0,0,100,100,1.0,0,3,14,0,8,100,100,160,1
Style: LowerThird,{font_family},46,&H0000D7FF,&H00FFFFFF,&HCC10141A,&HCC10141A,-1,0,0,0,100,100,0.5,0,3,10,0,1,110,110,540,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    srt: list[str] = []
    ass: list[str] = []
    for i, (a, b, decorated, plain) in enumerate(events, 1):
        start, end = max(0, a - clip.start), b - clip.start
        srt.append(f"{i}\n{stamp(start)} --> {stamp(end)}\n{plain}\n")
        ass.append(
            f"Dialogue: 0,{stamp(start, True)},{stamp(end, True)},Default,,0,0,0,,{decorated}"
        )
    # Deterministic motion-graphics text layers (hook_title, lower_third, section_label, closing_card)
    for tl in text_layers or ():
        txt = clean(tl.text)
        if not txt:
            continue
        style = (
            "MotionTitle"
            if tl.role in {"hook_title", "closing_card", "section_label"}
            else "LowerThird"
        )
        anim = "" if reduced_motion else r"{\fad(140,220)}"
        ass.append(
            f"Dialogue: 2,{stamp(tl.start_us, True)},{stamp(tl.end_us, True)},{style},,0,0,0,,{anim}{txt}"
        )
    (directory / "captions.srt").write_text("\n".join(srt))
    (directory / "captions.ass").write_text(header + "\n".join(ass) + "\n")
    return warnings
