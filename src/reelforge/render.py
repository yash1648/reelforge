from pathlib import Path

from .audio_dsp import build_audio_filter, measure_loudness
from .core import US, Clip, ForgeError
from .creative import CreativeTimeline
from .media import input_args, probe
from .process import run
from .vision import VisionPlan, write_sendcmd


def _fast_fit_filter() -> str:
    """Fast blurred background (16x fewer pixels blurred than full 1080x1920 boxblur)."""
    return (
        "[0:v]split[bg][fg];"
        "[bg]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
        "boxblur=8:2,scale=1080:1920:flags=bilinear[blur];"
        "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[front];"
        "[blur][front]overlay=(W-w)/2:(H-h)/2,setsar=1[v]"
    )


def build_layout_filter(
    framing: str,
    directory: Path,
    vision_plan: VisionPlan | None,
    length: float,
    dynamic_zoom: str = "none",
) -> str:
    """Build deterministic FFmpeg filtergraph for all 7 adaptive vertical layouts."""
    effective_layout = vision_plan.layout if vision_plan is not None else framing
    src_w = vision_plan.src_width if vision_plan is not None else 1280
    src_h = vision_plan.src_height if vision_plan is not None else 720

    if effective_layout == "dynamic_crop" and vision_plan is not None:
        write_sendcmd(vision_plan, directory / "crop_cmds.txt")
        init_x = vision_plan.keyframes[0].x if vision_plan.keyframes else 0
        visual = (
            f"[0:v]sendcmd=f=crop_cmds.txt,"
            f"crop={vision_plan.crop_width}:{vision_plan.crop_height}:{init_x}:0,"
            f"scale=1080:1920:flags=lanczos,setsar=1[v]"
        )
    elif effective_layout == "center":
        visual = (
            "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1[v]"
        )
    elif effective_layout in {"fit", "group"}:
        visual = _fast_fit_filter()
    elif effective_layout == "split_vertical":
        # Two-person stacked top/bottom 1080x960 panels with 4px dark divider.
        c1, c2 = (
            vision_plan.split_centers
            if (vision_plan is not None and vision_plan.split_centers is not None)
            else (src_w // 4, 3 * src_w // 4)
        )
        half_w = min(src_w, max(2, round(src_h * 1080 / 960) // 2 * 2))
        x1 = max(0, min(src_w - half_w, c1 - half_w // 2))
        x2 = max(0, min(src_w - half_w, c2 - half_w // 2))
        visual = (
            f"[0:v]split[t][b];"
            f"[t]crop={half_w}:{src_h - (src_h % 2)}:{x1}:0,scale=1080:958:flags=lanczos[top];"
            f"[b]crop={half_w}:{src_h - (src_h % 2)}:{x2}:0,scale=1080:958:flags=lanczos[bot];"
            f"color=c=#181818:s=1080x1920:d={max(0.5, length):.3f}[base];"
            f"[base][top]overlay=0:0[t1];[t1][bot]overlay=0:962,setsar=1[v]"
        )
    elif effective_layout == "pip":
        # Presenter PiP (320x320) over full content fit-over-blur in upper-right safe zone.
        px, py = (
            vision_plan.pip_face_center
            if (vision_plan is not None and vision_plan.pip_face_center is not None)
            else (src_w // 2, src_h // 2)
        )
        box = min(src_w, src_h, max(160, round(src_h * 0.55)))
        box -= box % 2
        cx = max(0, min(src_w - box, px - box // 2))
        cy = max(0, min(src_h - box, py - box // 2))
        visual = (
            f"[0:v]split=3[bg][fg][spk];"
            f"[bg]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
            f"boxblur=8:2,scale=1080:1920:flags=bilinear[blur];"
            f"[fg]scale=1080:1920:force_original_aspect_ratio=decrease[front];"
            f"[spk]crop={box}:{box}:{cx}:{cy},scale=300:300:flags=lanczos,"
            f"pad=308:308:4:4:color=white[pip];"
            f"[blur][front]overlay=(W-w)/2:(H-h)/2[mid];"
            f"[mid][pip]overlay=W-w-48:110,setsar=1[v]"
        )
    elif effective_layout == "content_focus":
        if vision_plan is not None and vision_plan.keyframes:
            cx = max(0, min(src_w - vision_plan.crop_width, vision_plan.keyframes[0].x))
            visual = (
                f"[0:v]crop={vision_plan.crop_width}:{vision_plan.crop_height}:{cx}:0,"
                f"scale=1080:1920:flags=lanczos,setsar=1[v]"
            )
        else:
            visual = _fast_fit_filter()
    else:
        raise ForgeError(f"Unknown framing strategy: {effective_layout}")

    if dynamic_zoom == "subtle_in" and effective_layout in {"center", "dynamic_crop"}:
        dur = max(0.5, length)
        visual += (
            f";[v]scale=w='trunc(iw*(1+0.05*min(1,t/{dur:.3f}))/2)*2':h=-2:eval=frame,"
            f"crop=1080:1920[vz]"
        )
        return visual + ";[vz]fps=30,ass=captions.ass[out]"
    return visual + ";[v]fps=30,ass=captions.ass[out]"


def render(
    source: Path,
    clip: Clip,
    directory: Path,
    framing: str,
    encoder: str,
    *,
    vision_plan: VisionPlan | None = None,
    dynamic_zoom: str = "none",
    creative: CreativeTimeline | None = None,
    verify_loudness: bool = False,
    overlay_assets: list[tuple[Path, str, float, float, float]] | None = None,
    music_track: tuple[Path, float] | None = None,
    sfx_events: list[tuple[Path, float, float]] | None = None,
    **kwargs,
) -> dict:
    """Render vertical reel with optional B-roll/image overlays, ducked music, SFX, and QC.

    overlay_assets: list of (path, kind['image'|'video'], start_s, end_s, opacity)
    music_track: (music_path, duck_db) — sidechain-compressed by voice track
    sfx_events: list of (sfx_path, start_s, linear_gain)
    """
    length = (clip.end - clip.start) / US
    filters = build_layout_filter(framing, directory, vision_plan, length, dynamic_zoom)
    extra_fx: list[str] = []
    if creative is not None:
        creative.validate()
        for ef in creative.effects:
            if ef.kind == "vignette":
                extra_fx.append(f"vignette=angle=PI/{max(3.5, 6.5 - ef.intensity * 2.5):.2f}")
            elif ef.kind == "color_grade":
                extra_fx.append(
                    f"eq=contrast={1.0 + 0.08 * ef.intensity:.2f}:saturation={1.0 + 0.12 * ef.intensity:.2f}"
                )
        for gl in creative.graphic_layers:
            if gl.kind == "progress_bar":
                hex_rgb = gl.color_hex.lstrip("#")
                extra_fx.append(
                    f"drawbox=x=0:y=ih-10:w='iw*min(1,t/{max(0.2, length):.3f})':h=10:"
                    f"color=0x{hex_rgb}@{gl.intensity:.2f}:t=fill"
                )
        if creative.transition_in.kind == "fade_black" and creative.transition_in.duration_us > 0:
            d_in = creative.transition_in.duration_us / US
            extra_fx.append(f"fade=t=in:st=0:d={d_in:.3f}")
        if (
            creative.transition_out.kind == "fade_black"
            and creative.transition_out.duration_us > 0
            and length > creative.transition_out.duration_us / US + 0.2
        ):
            d_out = creative.transition_out.duration_us / US
            extra_fx.append(f"fade=t=out:st={max(0.0, length - d_out):.3f}:d={d_out:.3f}")

    # Additional media inputs for overlays, music, and SFX (validated local files only).
    extra_inputs: list[str] = []
    input_idx = 1
    current_v = "[out]"

    if overlay_assets:
        for ov_idx, (ov_path, ov_kind, s_s, e_s, opacity) in enumerate(overlay_assets):
            if ov_kind == "image":
                extra_inputs.extend(["-loop", "1", "-t", f"{length:.3f}", "-i", str(ov_path)])
            else:
                extra_inputs.extend(
                    ["-stream_loop", "-1", "-t", f"{length:.3f}", "-i", str(ov_path)]
                )
            op = max(0.05, min(1.0, float(opacity)))
            ov_lbl = f"[ov{ov_idx}]"
            next_v = f"[vov{ov_idx}]"
            filters += (
                f";[{input_idx}:v]scale=1080:1920:force_original_aspect_ratio=decrease,"
                f"format=rgba,colorchannelmixer=aa={op:.2f}{ov_lbl}"
                f";{current_v}{ov_lbl}overlay=(W-w)/2:(H-h)/2:"
                f"enable='between(t,{max(0.0, s_s):.3f},{min(length, e_s):.3f})'{next_v}"
            )
            current_v = next_v
            input_idx += 1

    if extra_fx:
        filters += f";{current_v}" + ",".join(extra_fx) + "[vfinal]"
        current_v = "[vfinal]"

    audio_af = (
        build_audio_filter(creative.audio, length)
        if creative is not None
        else "aresample=async=1:first_pts=0"
    )
    audio_map = "0:a:0"
    audio_args: list[str] = ["-af", audio_af]

    # When music or SFX are present, build unified audio graph with sidechain ducking.
    if music_track is not None or sfx_events:
        audio_args = []
        a_parts: list[str] = [f"[0:a:0]{audio_af}[voice]"]
        mix_labels: list[str] = []
        if music_track is not None:
            m_path, duck_db = music_track
            extra_inputs.extend(["-stream_loop", "-1", "-t", f"{length:.3f}", "-i", str(m_path)])
            m_gain = max(0.02, min(0.6, 10 ** (max(-30.0, min(-6.0, duck_db)) / 20.0)))
            a_parts.append("[voice]asplit=2[v_main][v_sc]")
            a_parts.append(f"[{input_idx}:a]aresample=48000,volume={m_gain:.3f}[mus_raw]")
            a_parts.append(
                "[mus_raw][v_sc]sidechaincompress=threshold=0.03:ratio=6:attack=25:release=250[mus_duck]"
            )
            mix_labels.extend(["[v_main]", "[mus_duck]"])
            input_idx += 1
        else:
            mix_labels.append("[voice]")

        for s_idx, (s_path, s_start, s_gain) in enumerate(sfx_events or ()):
            extra_inputs.extend(["-i", str(s_path)])
            delay_ms = max(0, round(s_start * 1000))
            gain = max(0.05, min(1.5, float(s_gain)))
            s_lbl = f"[sfx{s_idx}]"
            a_parts.append(
                f"[{input_idx}:a]aresample=48000,volume={gain:.2f},adelay={delay_ms}|{delay_ms}{s_lbl}"
            )
            mix_labels.append(s_lbl)
            input_idx += 1

        a_parts.append(
            f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:duration=first:normalize=0,"
            f"alimiter=limit=0.79:level=0:attack=5:release=50[afinal]"
        )
        filters += ";" + ";".join(a_parts)
        audio_map = "[afinal]"

    attempts: list[str] = []
    plan_steps: list[tuple[str, list[str]]] = []
    if encoder == "h264_nvenc":
        plan_steps.append(("h264_nvenc", ["-hwaccel", "cuda"]))
        plan_steps.append(("h264_nvenc", []))
    elif encoder != "libx264":
        plan_steps.append((encoder, []))
    plan_steps.append(("libx264", []))

    for codec, hw_decode_args in plan_steps:
        try:
            options = (
                ["-preset", "medium", "-crf", "18"]
                if codec == "libx264"
                else ["-preset", "p5", "-cq", "18", "-b:v", "0"]
            )
            run(
                [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "warning",
                    "-nostdin",
                    "-y",
                    "-threads",
                    "4",
                    *hw_decode_args,
                    "-ss",
                    str(clip.start / US),
                    "-t",
                    str(length),
                    *input_args(source),
                    *extra_inputs,
                    "-filter_complex_threads",
                    "2",
                    "-filter_complex",
                    filters,
                    "-map",
                    current_v,
                    "-map",
                    audio_map,
                    "-t",
                    str(length),
                    "-c:v",
                    codec,
                    *options,
                    "-threads",
                    "4",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-ar",
                    "48000",
                    *audio_args,
                    "-map_metadata",
                    "-1",
                    "-movflags",
                    "+faststart",
                    "-fs",
                    "2147483648",
                    "partial.mp4",
                ],
                cwd=directory,
                timeout=1800,
                **kwargs,
            )
            meta = probe(
                directory / "partial.mp4", cancelled=kwargs.get("cancelled", lambda: False)
            )
            if (meta["video"]["width"], meta["video"]["height"]) != (1080, 1920):
                raise ForgeError("Unexpected output geometry")
            if abs(meta["duration"] / US - length) > 0.12:
                raise ForgeError("Unexpected output duration")
            video, audio = meta["video"], meta["audio"]
            if video["codec_name"] != "h264" or audio["codec_name"] != "aac":
                raise ForgeError("Unexpected output codecs")
            if abs(float(video.get("start_time", 0)) - float(audio.get("start_time", 0))) > 0.08:
                raise ForgeError("Output A/V start offset exceeds tolerance")
            if abs(float(video["duration"]) - float(audio["duration"])) > 0.12:
                raise ForgeError("Output A/V duration mismatch")
            (directory / "partial.mp4").replace(directory / "reel.mp4")
            result_info: dict = {"encoder": codec, "failed_encoders": attempts, "output": meta}
            if verify_loudness and creative is not None:
                try:
                    lr = measure_loudness(
                        directory / "reel.mp4", target_lufs=creative.audio.target_lufs
                    )
                    result_info["loudness"] = lr.__dict__
                except ForgeError:
                    result_info["loudness"] = None
            return result_info
        except ForgeError as exc:
            from .core import Cancelled

            if isinstance(exc, Cancelled) or codec == "libx264":
                raise
            attempts.append(codec)
    raise ForgeError("No working encoder")


def render_multiclip_xfade(
    clip_a: Path,
    clip_b: Path,
    out_path: Path,
    *,
    transition: str = "fade",
    transition_s: float = 0.4,
    encoder: str = "libx264",
) -> dict:
    """Join two rendered 1080x1920 clips with frame-accurate xfade + acrossfade."""
    allowed_xfade = {"fade", "fadeblack", "slideleft", "slideright", "wipeleft"}
    if transition not in allowed_xfade:
        raise ForgeError(f"Unsupported xfade transition: {transition}")
    meta_a = probe(clip_a)
    meta_b = probe(clip_b)
    dur_a = meta_a["duration"] / US
    dur_b = meta_b["duration"] / US
    t_s = max(0.1, min(1.0, float(transition_s), dur_a * 0.4, dur_b * 0.4))
    offset = max(0.0, dur_a - t_s)
    expected_dur = dur_a + dur_b - t_s
    filt = (
        f"[0:v][1:v]xfade=transition={transition}:duration={t_s:.3f}:offset={offset:.3f}[vout];"
        f"[0:a][1:a]acrossfade=d={t_s:.3f}[aout]"
    )
    opts = (
        ["-preset", "medium", "-crf", "18"]
        if encoder == "libx264"
        else ["-preset", "p5", "-cq", "18", "-b:v", "0"]
    )
    run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "warning",
            "-nostdin",
            "-y",
            "-i",
            str(clip_a),
            "-i",
            str(clip_b),
            "-filter_complex",
            filt,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            encoder,
            *opts,
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            str(out_path),
        ],
        timeout=300,
    )
    meta_out = probe(out_path)
    return {
        "transition": transition,
        "transition_s": round(t_s, 3),
        "expected_duration_s": round(expected_dur, 3),
        "actual_duration_s": round(meta_out["duration"] / US, 3),
        "encoder": encoder,
    }
