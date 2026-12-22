import asyncio
import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from reelforge.config import UserConfig, load_user_config, save_user_config
from reelforge.context_pack import InferenceCache, build_intelligence_package
from reelforge.core import US, Clip, ForgeError, Segment, Transcript
from reelforge.director import validate_director_response
from reelforge.pipeline import execute
from reelforge.providers import (
    CompatibleAPI,
    InferenceRequest,
    OllamaProvider,
    ProviderError,
    create_provider,
    list_provider_statuses,
)
from reelforge.store import Store


def _make_mock_server(handler_cls):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, server.server_address[1]


def test_provider_discovery_and_gated_cli_states():
    statuses = asyncio.run(list_provider_statuses())
    by_name = {s.name: s for s in statuses}
    assert by_name["baseline"].available is True
    assert by_name["baseline"].authorized is True
    assert by_name["baseline"].verified is True

    for gated in ("codex", "agy", "opencode"):
        assert by_name[gated].authorized is False
        assert by_name[gated].available is False
        assert by_name[gated].verified is False
        prov = create_provider(gated)
        with pytest.raises(ProviderError, match="unauthorized"):
            asyncio.run(prov.infer(InferenceRequest("sys", "usr")))


def test_ollama_loopback_contract_and_unavailable(monkeypatch):
    # Unavailable server on unused port -> status reports available=False cleanly
    down = OllamaProvider("http://127.0.0.1:19999", "qwen2.5:3b", timeout=1.0)
    st = asyncio.run(down.status())
    assert st.available is False
    assert "unavailable" in st.reason.lower()

    # Non-loopback Ollama rejected
    with pytest.raises(ProviderError, match="unsafe_endpoint"):
        OllamaProvider("https://example.com:11434", "qwen2.5:3b")

    # Mock loopback Ollama /api/tags and /api/chat
    class OllamaHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            if self.path == "/api/tags":
                body = json.dumps({"models": [{"name": "qwen2.5:3b"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            body = json.dumps(
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "version": 1,
                                "selected_clips": [
                                    {
                                        "candidate_id": 0,
                                        "evidence_segment_indices": [0],
                                        "caption_preset": "bold_kinetic",
                                        "emphasis_words": ["microseconds"],
                                        "framing": "fit",
                                        "dynamic_zoom": "none",
                                        "rationale": "Strong technical hook",
                                        "unsupported_suggestions": ["Add B-roll of timeline"],
                                    }
                                ],
                            }
                        )
                    },
                    "prompt_eval_count": 120,
                    "eval_count": 45,
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

    srv, port = _make_mock_server(OllamaHandler)
    try:
        ol = OllamaProvider(f"http://127.0.0.1:{port}", "qwen2.5:3b")
        models = asyncio.run(ol.list_models())
        assert [m.id for m in models] == ["qwen2.5:3b"]
        resp = asyncio.run(ol.infer(InferenceRequest("sys", "usr", json_schema={"type": "object"})))
        assert resp.usage["prompt_tokens"] == 120
        assert resp.parsed is not None
        assert resp.parsed["selected_clips"][0]["candidate_id"] == 0
    finally:
        srv.shutdown()


def test_compatible_api_errors_auth_quota_timeout_and_circuit_breaker():
    class ErrorHandler(BaseHTTPRequestHandler):
        status_code = 401

        def log_message(self, format, *args):
            return

        def do_POST(self):
            self.send_response(self.status_code)
            self.end_headers()

    srv, port = _make_mock_server(ErrorHandler)
    try:
        api = CompatibleAPI(f"http://127.0.0.1:{port}/v1", "m1", max_retries=0)
        ErrorHandler.status_code = 401
        with pytest.raises(ProviderError, match="authentication"):
            asyncio.run(api.infer(InferenceRequest("s", "u")))

        ErrorHandler.status_code = 402
        with pytest.raises(ProviderError, match="quota_exhausted"):
            asyncio.run(api.infer(InferenceRequest("s", "u")))

        ErrorHandler.status_code = 429
        with pytest.raises(ProviderError, match="rate_limit"):
            asyncio.run(api.infer(InferenceRequest("s", "u")))

        # 3 retryable failures open circuit breaker
        ErrorHandler.status_code = 503
        for _ in range(2):
            with pytest.raises(ProviderError, match="transport"):
                asyncio.run(api.infer(InferenceRequest("s", "u")))
        with pytest.raises(ProviderError, match="circuit_open"):
            asyncio.run(api.infer(InferenceRequest("s", "u")))
    finally:
        srv.shutdown()


def test_director_validation_rejects_hallucinations_and_code():
    transcript = Transcript(
        [
            Segment(0, 5 * US, "Why do microseconds prevent drift?"),
            Segment(5 * US, 10 * US, "Because integer math is exact."),
        ]
    )
    cands = [Clip(0, 10 * US, 4.0, ["hook"], "Why do microseconds prevent drift?")]

    # Unknown candidate ID
    with pytest.raises(ForgeError, match="unknown or duplicate"):
        validate_director_response(
            {
                "selected_clips": [
                    {"candidate_id": 99, "evidence_segment_indices": [0], "rationale": "x"}
                ]
            },
            candidates=cands,
            transcript=transcript,
            duration_us=10 * US,
            default_framing="fit",
            default_preset="clean_minimal",
            provider_name="mock",
            model_name="m",
        )

    # Hallucinated segment index
    with pytest.raises(ForgeError, match="out-of-range"):
        validate_director_response(
            {
                "selected_clips": [
                    {"candidate_id": 0, "evidence_segment_indices": [5], "rationale": "x"}
                ]
            },
            candidates=cands,
            transcript=transcript,
            duration_us=10 * US,
            default_framing="fit",
            default_preset="clean_minimal",
            provider_name="mock",
            model_name="m",
        )

    # Out-of-bounds timestamps
    with pytest.raises(ForgeError, match="safe candidate bounds"):
        validate_director_response(
            {
                "selected_clips": [
                    {
                        "candidate_id": 0,
                        "start_s": 5.0,
                        "end_s": 9.0,
                        "evidence_segment_indices": [1],
                        "rationale": "x",
                    }
                ]
            },
            candidates=cands,
            transcript=transcript,
            duration_us=10 * US,
            default_framing="fit",
            default_preset="clean_minimal",
            provider_name="mock",
            model_name="m",
        )

    # Forbidden ffmpeg/shell command in rationale/title
    with pytest.raises(ForgeError, match="forbidden executable"):
        validate_director_response(
            {
                "selected_clips": [
                    {
                        "candidate_id": 0,
                        "evidence_segment_indices": [0],
                        "title": "$(rm -rf /)",
                        "rationale": "ok",
                    }
                ]
            },
            candidates=cands,
            transcript=transcript,
            duration_us=10 * US,
            default_framing="fit",
            default_preset="clean_minimal",
            provider_name="mock",
            model_name="m",
        )


def test_context_compression_and_inference_cache(tmp_path):
    transcript = Transcript(
        [
            Segment(i * 5 * US, (i + 1) * 5 * US, f"Sentence number {i} with details.")
            for i in range(40)
        ]
    )
    cands = [Clip(10 * US, 20 * US, 3.5, ["complete"], "Sentence number 2 with details.")]
    pkg = build_intelligence_package(
        meta={"duration": 200 * US, "video": {"width": 1280, "height": 720}},
        transcript=transcript,
        clips=cands,
        vision_plans=[None],
        topic="details",
        max_chars=3000,
    )
    assert pkg.char_count < 4500
    assert pkg.candidates[0]["context_before"] != ""

    cache = InferenceCache(tmp_path)
    k = cache.key(provider="mock", model="m1", quality="balanced", payload={"a": 1})
    assert cache.get(k) is None
    cache.put(k, {"ok": True})
    assert cache.get(k) == {"ok": True}
    assert cache.hits == 1 and cache.misses == 1


def test_user_config_forbids_plaintext_secrets(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"api_key": "sk-secret-value"}))
    with pytest.raises(ForgeError, match="Plaintext API secrets"):
        load_user_config(bad)

    good = tmp_path / "good.json"
    save_user_config(UserConfig(provider="compatible", api_key_env="OPENAI_API_KEY"), good)
    loaded = load_user_config(good)
    assert loaded.api_key_env == "OPENAI_API_KEY"
    assert (good.stat().st_mode & 0o777) == 0o600


def test_director_e2e_render_and_fallback_policy(tmp_path):
    # Create tiny 2s test video
    source = tmp_path / "src.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=640x360:r=30",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000",
            "-t",
            "2",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(source),
        ],
        check=True,
    )
    transcript_path = tmp_path / "tr.json"
    transcript_path.write_text(
        json.dumps(
            {
                "segments": [
                    {
                        "start": 0,
                        "end": 1800000,
                        "text": "Why do captions work?",
                        "words": [
                            {"start": 0, "end": 400000, "text": "Why"},
                            {"start": 400000, "end": 700000, "text": "do"},
                            {"start": 700000, "end": 1300000, "text": "captions"},
                            {"start": 1300000, "end": 1800000, "text": "work?"},
                        ],
                    }
                ]
            }
        )
    )

    class DirectorHandler(BaseHTTPRequestHandler):
        calls = 0

        def log_message(self, format, *args):
            return

        def do_POST(self):
            DirectorHandler.calls += 1
            body = json.dumps(
                {
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "version": 1,
                                        "selected_clips": [
                                            {
                                                "candidate_id": 0,
                                                "evidence_segment_indices": [0],
                                                "caption_preset": "bold_kinetic",
                                                "emphasis_words": ["captions"],
                                                "framing": "center",
                                                "dynamic_zoom": "subtle_in",
                                                "rationale": "Clear question hook",
                                            }
                                        ],
                                    }
                                )
                            }
                        }
                    ],
                    "usage": {"prompt_tokens": 90, "completion_tokens": 40, "total_tokens": 130},
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

    srv, port = _make_mock_server(DirectorHandler)
    store = Store(tmp_path / "jobs")
    try:
        cfg = {
            "model": "unused",
            "device": "cpu",
            "transcript": str(transcript_path),
            "minimum": 1.0,
            "maximum": 2.0,
            "count": 1,
            "topic": "",
            "framing": "fit",
            "caption_preset": "clean_minimal",
            "ranking_mode": "semantic",
            "encoder": "libx264",
            "max_bytes": 100_000_000,
            "max_duration": 60.0,
            "memory_mb": 2048,
            "asr_timeout": 60.0,
            "provider": "compatible",
            "provider_url": f"http://127.0.0.1:{port}/v1",
            "provider_model": "mock-director",
            "quality": "balanced",
            "fallback_policy": "deterministic",
        }
        # Run 1 (cache miss)
        j1 = execute(store, str(source), cfg, analyze=False)
        assert store.get(j1)["state"] == "completed"
        assert (store.path(j1) / "director_plan.json").is_file()
        assert (store.path(j1) / "clip-01/reel.mp4").is_file()
        assert DirectorHandler.calls == 1

        # Run 2 (same input -> inference cache hit, no extra HTTP call)
        j2 = execute(store, str(source), cfg, analyze=False)
        assert store.get(j2)["state"] == "completed"
        assert DirectorHandler.calls == 1
        d2 = json.loads((store.path(j2) / "director_plan.json").read_text())
        assert d2["inference"]["cached"] is True
    finally:
        srv.shutdown()

    # Fallback policy: unreachable provider with deterministic fallback completes job
    cfg_down = {
        **cfg,
        "provider_url": "http://127.0.0.1:19998/v1",
        "provider_model": "mock-director-down",
        "fallback_policy": "deterministic",
    }
    j3 = execute(store, str(source), cfg_down, analyze=False)
    assert store.get(j3)["state"] == "completed"

    # Strict fallback policy fails job when provider unreachable
    cfg_strict = {**cfg_down, "fallback_policy": "strict"}
    j4 = execute(store, str(source), cfg_strict, analyze=False)
    assert store.get(j4)["state"] == "failed"
