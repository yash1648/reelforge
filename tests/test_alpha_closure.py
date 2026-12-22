import ast
import errno
from pathlib import Path
from types import SimpleNamespace

import pytest

from reelforge import storage
from reelforge.core import ForgeError


def test_workspace_space_and_preservation(tmp_path, monkeypatch):
    source = tmp_path / "original.mp4"
    source.write_bytes(b"original")
    dest = tmp_path / "copy.mp4"
    monkeypatch.setattr(storage.shutil, "disk_usage", lambda _: SimpleNamespace(free=0))
    with pytest.raises(ForgeError, match="REELFORGE_WORKSPACE"):
        storage.snapshot(source, dest, 100)
    assert source.read_bytes() == b"original" and not dest.exists()


def test_snapshot_cow_or_copy_not_hardlink(tmp_path):
    source = tmp_path / "original.mp4"
    source.write_bytes(b"original")
    dest = tmp_path / "copy.mp4"
    storage.snapshot(source, dest, 100)
    assert source.stat().st_ino != dest.stat().st_ino
    source.write_bytes(b"changed!")
    assert dest.read_bytes() == b"original"


def test_snapshot_enospc_cleanup(tmp_path, monkeypatch):
    source = tmp_path / "original.mp4"
    source.write_bytes(b"original")
    dest = tmp_path / "copy.mp4"

    def full(*args):
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(storage.fcntl, "ioctl", full)
    with pytest.raises(ForgeError, match="Partial copy removed"):
        storage.snapshot(source, dest, 100)
    assert not dest.exists() and source.exists()


def test_no_pillow_image_math_attack_surface():
    # Pillow advisory is in ImageMath; application permits only local font metrics.
    for file in Path("src/reelforge").rglob("*.py"):
        for node in ast.walk(ast.parse(file.read_text())):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("PIL"):
                assert node.module == "PIL" and all(n.name == "ImageFont" for n in node.names)
            if isinstance(node, ast.Import):
                assert not any(n.name.startswith("PIL") for n in node.names)


def test_director_bounded_correction():
    import asyncio
    import json

    from reelforge.context_pack import build_intelligence_package
    from reelforge.core import US, Clip, Segment, Transcript
    from reelforge.director import run_director
    from reelforge.providers import InferenceResponse

    transcript = Transcript([Segment(0, 3 * US, "A complete thought.")])
    clips = [Clip(0, 3 * US, 1, [], "A complete thought.")]
    pkg = build_intelligence_package(
        meta={"duration": 3 * US, "video": {"width": 640, "height": 360}},
        transcript=transcript,
        clips=clips,
        vision_plans=[],
        topic="",
    )
    assert pkg.candidates[0]["candidate_id"] == 0

    class Provider:
        name = "fixture"
        calls = []

        async def infer(self, req):
            self.calls.append(req)
            assert req.json_schema["properties"]["selected_clips"]["items"]["properties"][
                "candidate_id"
            ]["enum"] == [0]
            data = {
                "selected_clips": [
                    {
                        "candidate_id": 99 if len(self.calls) == 1 else 0,
                        "evidence_segment_indices": [0],
                        "rationale": "Complete thought",
                    }
                ]
            }
            return InferenceResponse(json.dumps(data), data, "fixture", "unchanged-model", 1, {})

    p = Provider()
    plan, stats = asyncio.run(
        run_director(
            p,
            pkg,
            candidates=clips,
            transcript=transcript,
            duration_us=3 * US,
            default_framing="fit",
            default_preset="clean_minimal",
            quality="balanced",
            timeout=10,
            max_tokens=1024,
            allow_correction=True,
        )
    )
    assert len(p.calls) == 2 and sum(r.max_tokens for r in p.calls) == 1024
    assert p.calls[1].timeout <= 10 and stats["attempts"] == 2 and plan.clips[0].candidate_id == 0


def test_director_invalid_ids_still_rejected():
    from reelforge.core import US, Clip, Segment, Transcript
    from reelforge.director import validate_director_response

    kwargs = dict(
        candidates=[Clip(0, 3 * US, 1, [], "A thought.")],
        transcript=Transcript([Segment(0, 3 * US, "A thought.")]),
        duration_us=3 * US,
        default_framing="fit",
        default_preset="clean_minimal",
        provider_name="test",
        model_name="test",
    )
    for ids in [[9], [0, 0]]:
        with pytest.raises(ForgeError, match="unknown or duplicate"):
            validate_director_response(
                {
                    "selected_clips": [
                        {"candidate_id": i, "evidence_segment_indices": [0], "rationale": "test"}
                        for i in ids
                    ]
                },
                **kwargs,
            )
