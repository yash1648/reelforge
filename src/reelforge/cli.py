import argparse
import asyncio
import json
import os
import shutil
import sys
from dataclasses import asdict
from pathlib import Path

from .assets import AssetLibrary
from .cache_mgr import inspect_caches, prune_caches
from .config import UserConfig, load_user_config, save_user_config
from .core import SUPPORTED_CAPTION_PRESETS, ForgeError, Transcript
from .feedback import FeedbackStore
from .hardware import discover_hardware, format_hardware_dict
from .media import encoder_works
from .models_mgr import model_registry_summary, remove_local_model, verify_model_integrity
from .pipeline import execute, recover
from .process import run
from .providers import (
    GTX1650TI_RECOMMENDED_MODELS,
    CompatibleAPI,
    create_provider,
    list_provider_statuses,
)
from .semantic import EMBED_MODEL_REGISTRY, search_segments
from .store import Store


def _packaged_studio_dist() -> Path | None:
    """Locate the built Studio SPA in a wheel install or a source checkout."""
    candidates: list[Path] = []
    try:
        from importlib.resources import files

        candidates.append(Path(str(files("reelforge").joinpath("studio_dist"))))
    except Exception:  # pragma: no cover - only when resources are unavailable
        pass
    # Editable/source install: <project>/src/reelforge/cli.py -> <project>/studio/dist
    candidates.append(Path(__file__).resolve().parents[2] / "studio" / "dist")
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


def doctor() -> dict:
    result = {
        "executables": {
            x: shutil.which(x)
            for x in [
                "ffmpeg",
                "ffprobe",
                "nvidia-smi",
                "vainfo",
                "nvcc",
                "codex",
                "agy",
                "opencode",
                "ollama",
                "yt-dlp",
                "node",
                "deno",
            ]
        },
        "encoders": {x: encoder_works(x) for x in ["libx264", "h264_nvenc"]},
        "vaapi_devices": [str(x) for x in Path("/dev/dri").glob("renderD*")],
    }
    from .ingest_remote import check_youtube_runtime

    result["youtube_runtime"] = check_youtube_runtime()
    for name, command in {
        "ffmpeg": ["ffmpeg", "-version"],
        "gpu": [
            "nvidia-smi",
            "--query-gpu=name,memory.total,driver_version",
            "--format=csv,noheader",
        ],
        "memory": ["free", "-b"],
    }.items():
        try:
            result[name] = run(command, timeout=10).splitlines()[:3]  # type: ignore[assignment]
        except ForgeError:
            result[name] = "unavailable"  # type: ignore[assignment]
    return result


def main() -> None:
    os.umask(0o077)
    parser = argparse.ArgumentParser(prog="reelforge")
    parser.add_argument(
        "--root", type=Path, default=Path(os.environ.get("REELFORGE_WORKSPACE", ".reelforge"))
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("doctor")
    hw_cmd = commands.add_parser("hardware")
    hw_cmd.add_argument("--no-smoke", action="store_true")
    cache_cmd = commands.add_parser("cache")
    cache_sub = cache_cmd.add_subparsers(dest="cache_cmd", required=True)
    cache_sub.add_parser("status")
    cache_prune = cache_sub.add_parser("prune")
    cache_prune.add_argument("--max-mb", type=float)
    cache_prune.add_argument("--max-age-days", type=float)
    cache_prune.add_argument("--dry-run", action="store_true")
    studio_cmd = commands.add_parser("studio")
    studio_cmd.add_argument("--host", default="127.0.0.1")
    studio_cmd.add_argument("--port", type=int, default=8765)
    studio_cmd.add_argument("--no-open", action="store_true")
    studio_cmd.add_argument("--static-dir", type=Path, default=Path("studio/dist"))
    commands.add_parser("jobs")
    providers = commands.add_parser("providers")
    providers.add_argument("--url")
    providers.add_argument("--model", default="")
    providers_sub = providers.add_subparsers(dest="providers_cmd")
    providers_sub.add_parser("list")
    providers_sub.add_parser("doctor")
    p_models = providers_sub.add_parser("models")
    p_models.add_argument("provider_name")
    p_models.add_argument("--url", default="")
    p_test = providers_sub.add_parser("test")
    p_test.add_argument("provider_name")
    p_test.add_argument("--url", default="")
    p_test.add_argument("--model", default="")
    p_test.add_argument("--api-key-env", default="")
    p_test.add_argument("--allow-remote-api", action="store_true")

    cfg_cmd = commands.add_parser("config")
    cfg_sub = cfg_cmd.add_subparsers(dest="config_cmd", required=True)
    cfg_sub.add_parser("show")
    cfg_set = cfg_sub.add_parser("set")
    cfg_set.add_argument("--provider")
    cfg_set.add_argument("--provider-url")
    cfg_set.add_argument("--provider-model")
    cfg_set.add_argument("--api-key-env")
    cfg_set.add_argument("--quality", choices=["fast", "balanced", "maximum"])
    cfg_set.add_argument("--fallback-policy", choices=["deterministic", "strict"])

    models_cmd = commands.add_parser("models")
    models_sub = models_cmd.add_subparsers(dest="models_cmd", required=True)
    models_sub.add_parser("list")
    models_status = models_sub.add_parser("status")
    models_status.add_argument("--models-root", type=Path, default=Path("evidence/models"))
    models_verify = models_sub.add_parser("verify")
    models_verify.add_argument("path", type=Path)
    models_verify.add_argument("--sha256")
    models_rm = models_sub.add_parser("remove")
    models_rm.add_argument("model_name")
    models_rm.add_argument("--models-root", type=Path, default=Path("evidence/models"))

    assets_cmd = commands.add_parser("assets")
    assets_sub = assets_cmd.add_subparsers(dest="assets_cmd", required=True)
    assets_reg = assets_sub.add_parser("register")
    assets_reg.add_argument("path")
    assets_reg.add_argument("--kind", choices=["image", "video", "music", "sfx"], required=True)
    assets_reg.add_argument("--license", required=True)
    assets_reg.add_argument("--provenance", default="user-provided")
    assets_reg.add_argument("--tags", default="")
    assets_list = assets_sub.add_parser("list")
    assets_list.add_argument("--kind")
    assets_search = assets_sub.add_parser("search")
    assets_search.add_argument("query")

    search_cmd = commands.add_parser("search")
    search_cmd.add_argument("job_id")
    search_cmd.add_argument("query")
    search_cmd.add_argument("--top-k", type=int, default=5)
    search_cmd.add_argument("--embed-model", default="")

    fb_cmd = commands.add_parser("feedback")
    fb_sub = fb_cmd.add_subparsers(dest="feedback_cmd", required=True)
    fb_add = fb_sub.add_parser("add")
    fb_add.add_argument("job_id")
    fb_add.add_argument("candidate_idx", type=int)
    fb_add.add_argument("decision", choices=["accept", "reject"])
    fb_add.add_argument("--preferred-start-us", type=int)
    fb_add.add_argument("--preferred-end-us", type=int)
    fb_add.add_argument("--preferred-over-idx", type=int)
    fb_add.add_argument("--hook-rating", type=int)
    fb_add.add_argument("--completeness-rating", type=int)
    fb_add.add_argument("--framing-rating", type=int)
    fb_add.add_argument("--caption-rating", type=int)
    fb_add.add_argument("--reason", default="")
    fb_add.add_argument("--notes", default="")
    fb_list = fb_sub.add_parser("list")
    fb_list.add_argument("--job-id")
    fb_exp = fb_sub.add_parser("export")
    fb_exp.add_argument("--format", choices=["jsonl", "json"], default="jsonl")
    for name in ["inspect", "cancel", "recover", "restart"]:
        cmd = commands.add_parser(name)
        cmd.add_argument("job_id")
    for name in ["analyze", "generate", "benchmark"]:
        cmd = commands.add_parser(name)
        cmd.add_argument("source")
        cmd.add_argument("--model", default="models/small.en")
        cmd.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
        cmd.add_argument("--transcript", help="Validated microsecond JSON; skips ASR explicitly")
        cmd.add_argument("--minimum", type=float, default=15)
        cmd.add_argument("--maximum", type=float, default=60)
        cmd.add_argument("--count", type=int, default=3)
        cmd.add_argument("--topic", default="")
        cmd.add_argument(
            "--framing",
            choices=[
                "fit",
                "center",
                "smart",
                "face",
                "split_vertical",
                "pip",
                "group",
                "content_focus",
            ],
            default="fit",
        )
        cmd.add_argument("--detector", choices=["auto", "haar", "yunet"], default="auto")
        cmd.add_argument("--face-model", help="Optional local YuNet ONNX face detector model")
        cmd.add_argument(
            "--caption-preset",
            choices=sorted(SUPPORTED_CAPTION_PRESETS),
            default="clean_minimal",
        )
        cmd.add_argument(
            "--profile",
            choices=[
                "auto",
                "podcast",
                "interview",
                "educational",
                "storytelling",
                "creator",
                "cinematic",
                "tutorial",
            ],
            default="auto",
        )
        cmd.add_argument(
            "--intensity", choices=["minimal", "balanced", "dynamic"], default="balanced"
        )
        cmd.add_argument("--reduced-motion", action="store_true")
        cmd.add_argument("--hook-title", default="")
        cmd.add_argument("--ranking-mode", choices=["semantic", "lexical"], default="semantic")
        cmd.add_argument("--embed-model", help="Optional local ONNX embedding model directory")
        cmd.add_argument("--encoder", choices=["auto", "libx264", "h264_nvenc"], default="auto")
        cmd.add_argument("--max-bytes", type=int, default=4 * 1024**3)
        cmd.add_argument("--max-duration", type=float, default=7200)
        cmd.add_argument("--memory-mb", type=int, default=6144)
        cmd.add_argument("--asr-timeout", type=float, default=3600)
        cmd.add_argument("--provider", default=None)
        cmd.add_argument("--provider-url")
        cmd.add_argument("--provider-model", default="")
        cmd.add_argument("--api-key-env", default="")
        cmd.add_argument("--allow-remote-api", action="store_true")
        cmd.add_argument("--quality", choices=["fast", "balanced", "maximum"], default=None)
        cmd.add_argument("--fallback-policy", choices=["deterministic", "strict"], default=None)
        cmd.add_argument(
            "--director-correction",
            action="store_true",
            help="Allow one corrective attempt within the same total time/token budget",
        )
        cmd.add_argument("--no-director", action="store_true", help="Disable AI Director stage")
        cmd.add_argument(
            "--allow-remote",
            action="store_true",
            help="Allow authorized YouTube URL ingestion via isolated egress proxy",
        )
    args = parser.parse_args()
    result: dict | list
    try:
        if args.command == "doctor":
            result = doctor()
        elif args.command == "hardware":
            result = format_hardware_dict(discover_hardware(run_smoke_tests=not args.no_smoke))
        elif args.command == "cache":
            if args.cache_cmd == "status":
                result = inspect_caches(args.root)
            else:
                max_bytes = int(args.max_mb * 1024 * 1024) if args.max_mb is not None else None
                result = prune_caches(
                    args.root,
                    max_total_bytes=max_bytes,
                    max_age_days=args.max_age_days,
                    dry_run=bool(args.dry_run),
                )
        elif args.command == "studio":
            if args.host not in {"127.0.0.1", "localhost", "::1"}:
                raise ForgeError("Studio API binds strictly to loopback hosts by default")
            import tempfile

            scratch = args.root.expanduser().resolve() / "tmp"
            if scratch.is_symlink():
                raise ForgeError("Workspace tmp directory must not be a symlink")
            scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
            tempfile.tempdir = str(scratch)
            try:
                import uvicorn

                from .server import create_app
            except ImportError as exc:
                raise ForgeError(
                    "Studio dependencies missing; run: uv sync --extra studio"
                ) from exc
            static_dir = args.static_dir if args.static_dir.is_dir() else None
            if static_dir is None and args.static_dir == Path("studio/dist"):
                static_dir = _packaged_studio_dist()
            app = create_app(args.root, static_dir=static_dir)
            url = f"http://{args.host}:{args.port}/"
            print(
                json.dumps(
                    {
                        "studio_url": url,
                        "session_token": app.state.session_token,
                        "static_dir": str(static_dir) if static_dir else None,
                    }
                ),
                flush=True,
            )
            if not args.no_open and static_dir is not None:
                import webbrowser

                webbrowser.open(url)
            uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
            return
        elif args.command == "providers":
            sub = getattr(args, "providers_cmd", None)
            if sub in {"list", "doctor"}:
                statuses = asyncio.run(
                    list_provider_statuses(
                        compatible_url=args.url or "", compatible_model=args.model or ""
                    )
                )
                result = [asdict(s) for s in statuses]
            elif sub == "models":
                prov = create_provider(args.provider_name, url=args.url)
                models = asyncio.run(prov.list_models())
                result = [asdict(m) for m in models]
            elif sub == "test":
                prov = create_provider(
                    args.provider_name,
                    url=args.url,
                    model=args.model,
                    api_key_env=args.api_key_env,
                    allow_remote_api=bool(args.allow_remote_api),
                )
                result = asdict(asyncio.run(prov.status()))
            else:
                result = {
                    "baseline": "available; no network",
                    "compatible-local": "opt-in /v1 API",
                    "ollama": "loopback /api/chat (opt-in)",
                    "codex": "experimental-disabled",
                    "agy": "experimental-disabled",
                    "opencode": "experimental-disabled",
                }
                if args.url:
                    result["probe"] = asyncio.run(
                        CompatibleAPI(args.url, args.model).capabilities()
                    )
        elif args.command == "config":
            user_cfg = load_user_config()
            if args.config_cmd == "show":
                result = asdict(user_cfg)
            else:
                updated = UserConfig(
                    provider=args.provider or user_cfg.provider,
                    provider_url=args.provider_url
                    if args.provider_url is not None
                    else user_cfg.provider_url,
                    provider_model=args.provider_model
                    if args.provider_model is not None
                    else user_cfg.provider_model,
                    api_key_env=args.api_key_env
                    if args.api_key_env is not None
                    else user_cfg.api_key_env,
                    quality=args.quality or user_cfg.quality,
                    fallback_policy=args.fallback_policy or user_cfg.fallback_policy,
                    allow_remote_api=user_cfg.allow_remote_api,
                    default_framing=user_cfg.default_framing,
                    default_caption_preset=user_cfg.default_caption_preset,
                    default_ranking_mode=user_cfg.default_ranking_mode,
                )
                saved_to = save_user_config(updated)
                result = {"saved": str(saved_to), "config": asdict(updated)}
        elif args.command == "models":
            if args.models_cmd == "status":
                result = model_registry_summary(args.models_root)
            elif args.models_cmd == "verify":
                result = verify_model_integrity(args.path, expected_sha256=args.sha256)
            elif args.models_cmd == "remove":
                removed = remove_local_model(args.models_root, args.model_name)
                result = {"removed": removed, "model": args.model_name}
            else:
                result = {
                    "embedding_models": EMBED_MODEL_REGISTRY,
                    "ollama_recommended_4gb_vram": list(GTX1650TI_RECOMMENDED_MODELS),
                    "note": "No models are downloaded automatically at runtime.",
                }
        elif args.command == "assets":
            lib = AssetLibrary(args.root)
            if args.assets_cmd == "register":
                tags = [t.strip() for t in args.tags.split(",") if t.strip()]
                rec = lib.register(
                    args.path,
                    kind=args.kind,
                    license_name=args.license,
                    provenance=args.provenance,
                    tags=tags,
                )
                result = asdict(rec)
            elif args.assets_cmd == "list":
                result = [asdict(r) for r in lib.list_assets(kind=args.kind)]
            else:
                result = [asdict(r) for r in lib.search(args.query)]
        elif args.command == "feedback":
            fb = FeedbackStore(args.root)
            if args.feedback_cmd == "add":
                fb_id = fb.add(
                    job_id=args.job_id,
                    candidate_idx=args.candidate_idx,
                    decision=args.decision,
                    preferred_start_us=args.preferred_start_us,
                    preferred_end_us=args.preferred_end_us,
                    preferred_over_idx=args.preferred_over_idx,
                    hook_rating=args.hook_rating,
                    completeness_rating=args.completeness_rating,
                    framing_rating=args.framing_rating,
                    caption_rating=args.caption_rating,
                    rejection_reason=args.reason,
                    notes=args.notes,
                )
                result = {"id": fb_id, "saved": True}
            elif args.feedback_cmd == "list":
                result = fb.list_all(job_id=args.job_id)
            else:
                print(fb.export(args.format))
                return
        elif args.command == "search":
            store = Store(args.root)
            jdir = store.path(args.job_id)
            src_meta = json.loads((jdir / "source.json").read_text())
            tr = Transcript.parse(
                json.loads((jdir / "transcript.json").read_text()), src_meta["duration"]
            )
            em = Path(args.embed_model).expanduser().resolve() if args.embed_model else None
            result = search_segments(args.query, tr, top_k=args.top_k, embed_model=em)
        else:
            store = Store(args.root)
            if args.command == "jobs":
                result = store.jobs()
            elif args.command in {"inspect", "cancel", "recover", "restart"}:
                if args.command == "cancel":
                    store.cancel(args.job_id)
                if args.command == "recover":
                    recover(store, args.job_id)
                if args.command == "restart":
                    old = store.get(args.job_id)
                    if old["state"] == "running":
                        raise ForgeError("Recover interrupted job before restarting")
                    config = json.loads(old["config"])
                    ident = execute(
                        store, config.pop("source"), config, config.pop("analyze", False)
                    )
                    result = store.get(ident)
                else:
                    result = store.get(args.job_id)
            else:
                if (
                    not 1 <= args.minimum <= args.maximum <= 180
                    or not 1 <= args.count <= 20
                    or not 1 <= args.max_duration <= 86400
                    or args.max_bytes <= 0
                    or not 256 <= args.memory_mb <= 32768
                    or not 1 <= args.asr_timeout <= 86400
                ):
                    raise ForgeError("Invalid resource or clip limits")
                user_cfg = load_user_config()
                config = vars(args).copy()
                config.pop("root")
                config.pop("command")
                config.pop("source")
                no_director = bool(config.pop("no_director", False))
                if config.get("provider") is None:
                    config["provider"] = (
                        "compatible" if config.get("provider_url") else user_cfg.provider
                    )
                if not config.get("provider_url") and user_cfg.provider_url:
                    config["provider_url"] = user_cfg.provider_url
                if not config.get("provider_model") and user_cfg.provider_model:
                    config["provider_model"] = user_cfg.provider_model
                if not config.get("api_key_env") and user_cfg.api_key_env:
                    config["api_key_env"] = user_cfg.api_key_env
                if config.get("quality") is None:
                    config["quality"] = user_cfg.quality
                if config.get("fallback_policy") is None:
                    config["fallback_policy"] = user_cfg.fallback_policy
                if no_director:
                    config["director"] = False
                if config.get("transcript"):
                    config["transcript"] = str(Path(config["transcript"]).resolve())
                if config.get("embed_model"):
                    config["embed_model"] = str(Path(config["embed_model"]).expanduser().resolve())
                config["model"] = str(Path(config["model"]).expanduser().resolve())
                ident = execute(store, args.source, config, args.command == "analyze")
                result = store.get(ident)
            print(json.dumps(result, indent=2))
            if isinstance(result, dict) and result.get("state") in {"failed", "cancelled"}:
                sys.exit(1)
            return
        print(json.dumps(result, indent=2))
    except (ForgeError, OSError, ValueError) as exc:
        print(
            json.dumps({"error": str(exc) if isinstance(exc, ForgeError) else type(exc).__name__}),
            file=sys.stderr,
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
