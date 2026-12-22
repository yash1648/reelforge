import asyncio
import fcntl
import hashlib
import importlib.metadata
import json
import sys
import time
from dataclasses import replace
from pathlib import Path

from .bundles import write_job_manifest, write_reel_bundle
from .captions import captions
from .config import QUALITY_PROFILES
from .context_pack import InferenceCache, build_intelligence_package
from .core import Cancelled, ForgeError, Timeline, Transcript, dump, write_json
from .creative import CreativeTimeline, build_default_creative
from .director import (
    DirectorPlan,
    apply_director_to_timeline,
    enforce_visual_constraints,
    run_director,
)
from .discovery import candidates
from .effects import schedule_effects
from .media import encoder_works, ingest, input_args
from .multimodal import (
    extract_audio_features,
    extract_audio_features_from_wav,
    load_pcm16_window,
    probe_active_speaker_proxy,
    summarize_multimodal,
)
from .process import run
from .profiles import resolve_profile
from .providers import GatewayProvider, create_provider
from .qa import QualityPolicy, RepairAttempt, audit_job_reels, run_full_qa
from .qc import QCReport, pre_render_check
from .render import render
from .repair import plan_repairs
from .scheduler import choose_asr_device, release_stage_resources
from .semantic import EmbeddingCache
from .store import Store
from .vision import VisionPlan, analyze_clip_vision


def run_asr_worker(command: list[str], output: Path, timeout: float, options: dict) -> dict:
    retried = False
    started = time.monotonic()
    try:
        run(command, timeout=timeout, **options)
    except ForgeError as exc:
        # Native aborts cannot be caught inside Python. Retry only worker exit failures,
        # never cancellation, memory limits or deadline failures; retain total deadline.
        if command[-1] == "cpu" or "failed (exit" not in str(exc):
            raise
        remaining = timeout - (time.monotonic() - started)
        if remaining <= 0:
            raise ForgeError("ASR deadline exceeded") from exc
        run([*command[:-1], "cpu"], timeout=remaining, **options)
        retried = True
    raw = json.loads(output.read_text())
    if retried:
        raw.setdefault("warnings", []).append("ASR worker failed; retried same model on CPU")
    return raw


def execute(store: Store, source: str, config: dict, analyze: bool = False) -> str:
    provider_name = config.get("provider") or (
        "compatible" if config.get("provider_url") else "baseline"
    )
    quality = config.get("quality", "balanced")
    if quality not in QUALITY_PROFILES:
        raise ForgeError(f"Unsupported quality mode: {quality}")
    q_prof = QUALITY_PROFILES[quality]
    provider: GatewayProvider = create_provider(
        provider_name,
        url=config.get("provider_url") or "",
        model=config.get("provider_model") or "",
        api_key_env=config.get("api_key_env") or "",
        allow_remote_api=bool(config.get("allow_remote_api", False)),
        timeout=float(q_prof["provider_timeout"]),
    )
    ident = store.create(
        {
            **config,
            "source": str(Path(source).expanduser().absolute())
            if "://" not in source
            else "remote",
            "analyze": analyze,
        }
    )
    directory = store.path(ident)
    metrics: list = []
    started = time.monotonic()
    stage = "ingest"

    def cancelled():
        return store.cancelled(ident)

    options = {"cancelled": cancelled, "metrics": metrics, "memory_mb": config["memory_mb"]}
    # Held for entire job; another process can detect crash without PID reuse races.
    with (directory / "worker.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            media, digest, meta = ingest(
                source,
                directory,
                config["max_bytes"],
                config["max_duration"],
                allow_remote=bool(config.get("allow_remote", False)),
                cache_dir=store.root / "downloads",
                on_progress=lambda msg: store.update(ident, "running", msg),
                **options,
            )
            write_json(directory / "source.json", {"sha256": digest, **meta})
            stage = "transcribe"
            store.update(ident, "running", stage)
            if config.get("transcript"):
                transcript_path = Path(config["transcript"])
                if transcript_path.stat().st_size > 8_000_000:
                    raise ForgeError("Transcript size limit")
                raw = json.loads(transcript_path.read_text())
            else:
                model_path = Path(config["model"]).expanduser().resolve()
                if not model_path.is_dir():
                    raise ForgeError("Model must be a local directory; see README model setup")
                model_hash = hashlib.sha256()
                for file in sorted(model_path.iterdir()):
                    if file.is_file():
                        model_hash.update(file.name.encode())
                        with file.open("rb") as stream:
                            while chunk := stream.read(1024**2):
                                if cancelled():
                                    raise Cancelled("Job cancelled")
                                model_hash.update(chunk)
                key = hashlib.sha256(
                    json.dumps(
                        [
                            digest,
                            model_hash.hexdigest(),
                            config["device"],
                            importlib.metadata.version("faster-whisper"),
                            importlib.metadata.version("ctranslate2"),
                            "asr-v1:vad:beam5:temperature0:word",
                            1,
                        ]
                    ).encode()
                ).hexdigest()
                cache = store.root / "cache"
                cache.mkdir(exist_ok=True, mode=0o700)
                cache_path = cache / f"{key}.json"
                if cache_path.exists():
                    raw = json.loads(cache_path.read_text())
                else:
                    run(
                        [
                            "ffmpeg",
                            "-v",
                            "error",
                            "-nostdin",
                            "-y",
                            *input_args(media),
                            "-vn",
                            "-ac",
                            "1",
                            "-ar",
                            "16000",
                            "-c:a",
                            "pcm_s16le",
                            str(directory / "audio.wav"),
                        ],
                        timeout=600,
                        **options,
                    )
                    eff_device, sched_warn = choose_asr_device(config["device"])
                    command = [
                        sys.executable,
                        "-m",
                        "reelforge.asr",
                        str(directory / "audio.wav"),
                        str(directory / "transcript.raw.json"),
                        str(model_path),
                        eff_device,
                    ]
                    raw = run_asr_worker(
                        command, directory / "transcript.raw.json", config["asr_timeout"], options
                    )
                    if sched_warn:
                        raw.setdefault("warnings", []).append(sched_warn)
                    release_stage_resources()
                    validated = Transcript.parse(raw, meta["duration"])
                    # Unique temp per job avoids concurrent cache writers clobbering temp files.
                    temporary = cache / f"{key}.{ident}"
                    write_json(temporary, dump(validated))
                    temporary.replace(cache_path)
            transcript = Transcript.parse(raw, meta["duration"])
            write_json(directory / "transcript.json", dump(transcript))
            # Ensure normalized 16kHz PCM audio exists on BOTH cached ASR and imported-transcript
            # paths so multimodal audio features and ranking stay strictly consistent.
            audio_wav = directory / "audio.wav"
            if not audio_wav.is_file():
                try:
                    run(
                        [
                            "ffmpeg",
                            "-v",
                            "error",
                            "-nostdin",
                            "-y",
                            *input_args(media),
                            "-vn",
                            "-ac",
                            "1",
                            "-ar",
                            "16000",
                            "-c:a",
                            "pcm_s16le",
                            str(audio_wav),
                        ],
                        timeout=600,
                        **options,
                    )
                except ForgeError:
                    pass
            stage = "discover"
            store.update(ident, "running", stage)
            embed_model = Path(config["embed_model"]) if config.get("embed_model") else None
            embed_cache = EmbeddingCache(store.root)
            audio_fn = None
            if audio_wav.is_file():

                def _af(s_us: int, e_us: int):
                    return extract_audio_features_from_wav(audio_wav, s_us, e_us)

                audio_fn = _af
            clips = candidates(
                transcript,
                meta["duration"],
                config["minimum"],
                config["maximum"],
                config["count"],
                config["topic"],
                mode=config.get("ranking_mode", "semantic"),
                embed_model=embed_model,
                embed_cache=embed_cache,
                audio_features_fn=audio_fn,
            )
            if not clips:
                raise ForgeError("No complete spoken candidates meet duration limits")
            caption_preset = config.get("caption_preset", "clean_minimal")
            sample_fps = float(q_prof["sample_fps"])
            pre_vision: list[VisionPlan | None] = []
            if config["framing"] in {"smart", "face"}:
                for clip in clips:
                    if cancelled():
                        raise Cancelled("Job cancelled")
                    vp = analyze_clip_vision(
                        media, clip, config["framing"], sample_fps=sample_fps, cancelled=cancelled
                    )
                    pre_vision.append(vp)
            else:
                pre_vision = [None] * len(clips)

            director_plan: DirectorPlan | None = None
            director_warnings: list[str] = []
            use_director = bool(config.get("director", q_prof["director_enabled"]))
            if use_director and provider.name != "baseline":
                if getattr(provider, "name", "") == "ollama" and config["encoder"] != "libx264":
                    setattr(provider, "unload_after_infer", True)
                pkg = build_intelligence_package(
                    meta=meta,
                    transcript=transcript,
                    clips=clips,
                    vision_plans=pre_vision,
                    topic=config.get("topic", ""),
                    max_chars=int(q_prof["max_context_chars"]),
                )
                write_json(directory / "intelligence_package.json", dump(pkg))
                inf_cache = InferenceCache(store.root)

                async def _direct() -> tuple[DirectorPlan, dict]:
                    task = asyncio.create_task(
                        run_director(
                            provider,
                            pkg,
                            candidates=clips,
                            transcript=transcript,
                            duration_us=meta["duration"],
                            default_framing=config["framing"],
                            default_preset=caption_preset,
                            quality=quality,
                            timeout=float(q_prof["provider_timeout"]),
                            max_tokens=int(q_prof["max_tokens"]),
                            allow_correction=bool(config.get("director_correction", False)),
                            cache=inf_cache,
                            model_name=config.get("provider_model") or "",
                        )
                    )
                    while not task.done():
                        if cancelled():
                            task.cancel()
                            try:
                                await task
                            except asyncio.CancelledError:
                                pass
                            raise Cancelled("Job cancelled")
                        await asyncio.sleep(0.1)
                    return await task

                try:
                    director_plan, inf_meta = asyncio.run(_direct())
                    director_plan = enforce_visual_constraints(director_plan, pre_vision)
                    write_json(
                        directory / "director_plan.json",
                        {**dump(director_plan), "inference": inf_meta},
                    )
                    timeline = apply_director_to_timeline(
                        director_plan, clips, digest, meta["duration"]
                    )
                    clips = timeline.clips
                except ForgeError as exc:
                    if config.get("fallback_policy", "deterministic") == "strict":
                        raise
                    director_warnings.append(f"Director fallback to deterministic: {exc}")
                    timeline = Timeline(
                        digest,
                        meta["duration"],
                        clips,
                        config["framing"],
                        caption_preset=caption_preset,
                    )
            else:
                timeline = Timeline(
                    digest,
                    meta["duration"],
                    clips,
                    config["framing"],
                    caption_preset=caption_preset,
                )

            timeline.validate()
            write_json(directory / "timeline.json", dump(timeline))
            write_json(
                directory / "review_queue.json",
                {
                    "schema_version": 1,
                    "job_id": ident,
                    "human_review_status": "pending",
                    "note": "Scores are editorial heuristics/semantic indicators, NOT virality probabilities.",
                    "candidates": [
                        {
                            "candidate_idx": i,
                            "start_s": round(c.start / 1_000_000, 3),
                            "end_s": round(c.end / 1_000_000, 3),
                            "score": c.score,
                            "reasons": c.reasons,
                            "text": c.text,
                            "decision": None,
                        }
                        for i, c in enumerate(clips)
                    ],
                },
            )
            release_stage_resources()
            if not analyze:
                stage = "render"
                store.update(ident, "running", stage)
                encoder = config["encoder"]
                if encoder == "auto":
                    encoder = "h264_nvenc" if encoder_works("h264_nvenc") else "libx264"
                results = []
                bundles = []
                profile, profile_reason = resolve_profile(
                    str(config.get("profile", "auto")), transcript, pre_vision
                )
                for number, clip in enumerate(clips):
                    if cancelled():
                        raise Cancelled("Job cancelled")
                    output = directory / f"clip-{number + 1:02}"
                    output.mkdir()

                    dc = director_plan.clips[number] if director_plan is not None else None
                    clip_framing = dc.framing if dc is not None else config["framing"]
                    clip_preset = dc.caption_preset if dc is not None else caption_preset
                    clip_emph = dc.emphasis_words if dc is not None else None
                    clip_zoom = dc.dynamic_zoom if dc is not None else "none"

                    vision_plan: VisionPlan | None = (
                        pre_vision[dc.candidate_id]
                        if (dc is not None and clip_framing == config["framing"])
                        else None
                    )
                    if clip_framing in {"smart", "face"} and vision_plan is None:
                        vision_started = time.monotonic()
                        vision_plan = analyze_clip_vision(
                            media, clip, clip_framing, sample_fps=sample_fps, cancelled=cancelled
                        )
                        metrics.append(
                            {
                                "executable": "reelforge.vision",
                                "wall_seconds": time.monotonic() - vision_started,
                                "layout": vision_plan.layout,
                                "scene_cuts": len(vision_plan.scene_cuts_s),
                                "tracks_observed": vision_plan.tracks_observed,
                            }
                        )
                    if vision_plan is not None:
                        write_json(output / "vision.json", dump(vision_plan))

                    af_clip = None
                    asd_probe = None
                    if audio_wav.is_file():
                        try:
                            clip_samples, clip_sr = load_pcm16_window(
                                audio_wav, clip.start, clip.end
                            )
                            af_clip = extract_audio_features(
                                clip_samples, clip_sr, 0, round(len(clip_samples) / clip_sr * 1e6)
                            )
                            if vision_plan is not None:
                                asd_probe = probe_active_speaker_proxy(
                                    media,
                                    clip_samples,
                                    clip_sr,
                                    clip,
                                    audio_offset_s=clip.start / 1_000_000,
                                )
                        except (OSError, ValueError):
                            af_clip = None
                    mm = summarize_multimodal(af_clip, vision_plan, active_speaker_probe=asd_probe)
                    write_json(output / "multimodal.json", dump(mm))

                    raw_creative = build_default_creative(
                        clip.end - clip.start,
                        framing=clip_framing,
                        caption_preset=clip_preset,
                        intensity=str(config.get("intensity", profile.editing_intensity)),
                        hook_title=str(config.get("hook_title") or (dc.title if dc else "")),
                        reduced_motion=bool(config.get("reduced_motion", False)),
                    )
                    sched = schedule_effects(
                        duration_us=raw_creative.duration_us,
                        intensity=raw_creative.editing_intensity,
                        max_effects=profile.max_effects_per_clip,
                        proposed_effects=raw_creative.effects,
                        proposed_overlays=raw_creative.overlay_layers,
                        proposed_text=raw_creative.text_layers,
                        proposed_graphics=raw_creative.graphic_layers,
                    )
                    creative = CreativeTimeline(
                        duration_us=raw_creative.duration_us,
                        framing=raw_creative.framing,
                        caption_preset=raw_creative.caption_preset,
                        editing_intensity=raw_creative.editing_intensity,
                        reduced_motion=raw_creative.reduced_motion,
                        text_layers=sched.accepted_text,
                        graphic_layers=sched.accepted_graphics,
                        overlay_layers=sched.accepted_overlays,
                        effects=sched.accepted_effects,
                        transition_in=raw_creative.transition_in,
                        transition_out=raw_creative.transition_out,
                        audio=raw_creative.audio,
                    )
                    pre_issues = pre_render_check(creative, (clip.end - clip.start) / 1_000_000)
                    write_json(
                        output / "creative.json",
                        {
                            **dump(creative),
                            "schedule_report": dump(sched),
                            "pre_issues": pre_issues,
                        },
                    )

                    warnings = captions(
                        transcript,
                        clip,
                        output,
                        preset_name=clip_preset,
                        emphasis_words=clip_emph,
                        reduced_motion=creative.reduced_motion,
                        text_layers=creative.text_layers,
                    )
                    warnings.extend(director_warnings)
                    result = render(
                        media,
                        clip,
                        output,
                        clip_framing,
                        encoder,
                        vision_plan=vision_plan,
                        dynamic_zoom=clip_zoom,
                        creative=creative,
                        verify_loudness=False,
                        **options,
                    )
                    qa_policy = QualityPolicy(target_lufs=creative.audio.target_lufs)
                    repair_hist: list[RepairAttempt] = []
                    qa_rep = run_full_qa(
                        output / "reel.mp4",
                        expected_duration_s=(clip.end - clip.start) / 1_000_000,
                        clip=clip,
                        srt_path=output / "captions.srt",
                        ass_path=output / "captions.ass",
                        vision_plan=vision_plan,
                        creative=creative,
                        transcript=transcript,
                        policy=qa_policy,
                        deep_decode=bool(config.get("deep_qa", True)),
                    )
                    if qa_rep.classification in {"human_review_required", "rejected"}:
                        repaired_creative, actions = plan_repairs(qa_rep.findings, creative)
                        if actions:
                            before_ids = [
                                f.check_id for f in qa_rep.findings if f.status == "failed"
                            ]
                            warnings_r = captions(
                                transcript,
                                clip,
                                output,
                                preset_name=repaired_creative.caption_preset,
                                emphasis_words=clip_emph,
                                reduced_motion=repaired_creative.reduced_motion,
                                text_layers=repaired_creative.text_layers,
                            )
                            warnings.extend(warnings_r)
                            result = render(
                                media,
                                clip,
                                output,
                                repaired_creative.framing,
                                encoder,
                                vision_plan=vision_plan,
                                dynamic_zoom="none",
                                creative=repaired_creative,
                                verify_loudness=False,
                                **options,
                            )
                            after_rep = run_full_qa(
                                output / "reel.mp4",
                                expected_duration_s=(clip.end - clip.start) / 1_000_000,
                                clip=clip,
                                srt_path=output / "captions.srt",
                                ass_path=output / "captions.ass",
                                vision_plan=vision_plan,
                                creative=repaired_creative,
                                transcript=transcript,
                                policy=qa_policy,
                                deep_decode=bool(config.get("deep_qa", True)),
                            )
                            after_ids = [
                                f.check_id for f in after_rep.findings if f.status == "failed"
                            ]
                            repair_hist.append(
                                RepairAttempt(
                                    attempt=1,
                                    actions=actions,
                                    resolved_findings=[x for x in before_ids if x not in after_ids],
                                    remaining_findings=after_ids,
                                )
                            )
                            final_class = after_rep.classification
                            if final_class in {"human_review_required", "rejected"}:
                                final_class = "repair_failed"
                            qa_rep = replace(
                                after_rep,
                                repair_history=repair_hist,
                                classification=final_class,
                            )
                    audio_chk = next((c for c in qa_rep.checks if c.id == "audio"), None)
                    tech_chk = next((c for c in qa_rep.checks if c.id == "technical"), None)
                    if audio_chk is not None and audio_chk.evidence:
                        result["loudness"] = audio_chk.evidence
                    qc_rep = QCReport(
                        passed=qa_rep.classification in {"verified", "verified_with_warnings"},
                        checks={
                            **(tech_chk.evidence if tech_chk else {}),
                            "loudness": audio_chk.evidence if audio_chk else None,
                        },
                        issues=[f.check_id for f in qa_rep.findings if f.status == "failed"],
                        repair_applied=(
                            ",".join(a.action for a in repair_hist[0].actions)
                            if repair_hist
                            else None
                        ),
                    )
                    write_json(output / "quality_report.json", dump(qa_rep))
                    bundle = write_reel_bundle(
                        output,
                        reel_index=number + 1,
                        clip=clip,
                        profile_name=profile.name,
                        title=dc.title if dc else "",
                        description=dc.description if dc else "",
                        director_decisions=dump(dc) if dc else None,
                        asset_provenance=[],
                        qc_report=dump(qc_rep),
                        quality_report=dump(qa_rep),
                    )
                    bundles.append(bundle)
                    results.append(
                        {
                            "artifact": f"clip-{number + 1:02}/reel.mp4",
                            "bundle": f"clip-{number + 1:02}/bundle.json",
                            "qc_passed": qc_rep.passed,
                            "classification": qa_rep.classification,
                            "quality_index": qa_rep.quality_index,
                            "warnings": warnings,
                            **result,
                        }
                    )
                write_json(directory / "outputs.json", results)
                job_qa_issues = audit_job_reels(clips, bundles)
                write_job_manifest(
                    directory,
                    job_id=ident,
                    profile_name=profile.name,
                    profile_reason=profile_reason,
                    bundles=bundles,
                    job_qa_issues=job_qa_issues,
                )
            if cancelled():
                raise Cancelled("Job cancelled")
            store.update(ident, "completed", "complete")
        except (KeyboardInterrupt, Cancelled):
            store.update(ident, "cancelled", stage, "Cancellation requested")
        except Exception as exc:
            # Never persist external text, tracebacks, URLs, or secrets.
            diag = getattr(exc, "diagnostic", "")
            if diag:
                write_json(
                    directory / "ingest_diagnostics.json",
                    {"error": str(exc), "diagnostic": diag},
                )
            message = str(exc) if isinstance(exc, ForgeError) else type(exc).__name__
            store.update(ident, "failed", stage, message)
        finally:
            write_json(
                directory / "metrics.json",
                {
                    "wall_seconds": time.monotonic() - started,
                    "processes": metrics,
                    "gpu_utilization": None,
                    "measurement": "50ms sampled process-tree RSS and CPU; GPU not sampled",
                },
            )
    return ident


def recover(store: Store, ident: str) -> None:
    job = store.get(ident)
    if job["state"] != "running":
        raise ForgeError("Only interrupted running jobs need recovery")
    with (store.path(ident) / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ForgeError("Worker still active") from exc
        store.update(ident, "interrupted", job["stage"], "Worker absent; restart creates a new job")
