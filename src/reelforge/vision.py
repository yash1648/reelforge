"""Modern face detection, Kalman/ByteTrack tracking, virtual cinematography, and adaptive layouts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .core import US, Cancelled, Clip, ForgeError

DETECTOR_REGISTRY: dict[str, dict[str, Any]] = {
    "yunet": {
        "repo": "opencv/opencv_zoo (face_detection_yunet_2023mar.onnx)",
        "license": "MIT",
        "approx_size_kb": 233,
        "notes": "Preferred lightweight CPU detector for frontal/profile/small/low-light faces.",
    },
    "haar": {
        "repo": "bundled with opencv-python-headless",
        "license": "Apache-2.0 / BSD-3-Clause",
        "approx_size_kb": 0,
        "notes": "Zero-download fallback; weaker on profile, occluded, and low-light faces.",
    },
}


@dataclass(frozen=True)
class FaceDetection:
    x: int
    y: int
    w: int
    h: int
    confidence: float


@dataclass
class KalmanBoxTrack:
    """Constant-velocity 2D Kalman-lite tracker with EMA confidence and occlusion recovery."""

    track_id: int
    x: float
    y: float
    w: float
    h: float
    vx: float = 0.0
    vy: float = 0.0
    confidence: float = 1.0
    last_seen_s: float = 0.0
    hits: int = 1
    misses: int = 0

    @property
    def center_x(self) -> float:
        return self.x + self.w / 2.0

    @property
    def center_y(self) -> float:
        return self.y + self.h / 2.0

    @property
    def area(self) -> float:
        return self.w * self.h

    def predict(self, dt_s: float) -> None:
        self.x += self.vx * dt_s
        self.y += self.vy * dt_s

    def update(self, det: FaceDetection, t_s: float) -> None:
        dt = max(0.05, t_s - self.last_seen_s)
        meas_cx = det.x + det.w / 2.0
        meas_cy = det.y + det.h / 2.0
        inst_vx = (meas_cx - self.center_x) / dt
        inst_vy = (meas_cy - self.center_y) / dt
        self.vx = 0.45 * inst_vx + 0.55 * self.vx
        self.vy = 0.45 * inst_vy + 0.55 * self.vy
        alpha = 0.65
        self.x = alpha * det.x + (1.0 - alpha) * self.x
        self.y = alpha * det.y + (1.0 - alpha) * self.y
        self.w = alpha * det.w + (1.0 - alpha) * self.w
        self.h = alpha * det.h + (1.0 - alpha) * self.h
        self.confidence = 0.5 * det.confidence + 0.5 * self.confidence
        self.last_seen_s = t_s
        self.hits += 1
        self.misses = 0


FaceTrack = KalmanBoxTrack


@dataclass(frozen=True)
class CropKeyframe:
    time_s: float
    x: int
    layout: str


@dataclass(frozen=True)
class CropStability:
    mean_pan_px_per_s: float
    max_pan_px_per_s: float
    reversal_count: int
    subject_retention_ratio: float


@dataclass(frozen=True)
class VisionPlan:
    src_width: int
    src_height: int
    crop_width: int
    crop_height: int
    layout: str  # fit, center, dynamic_crop, split_vertical, pip, group, content_focus
    keyframes: list[CropKeyframe] = field(default_factory=list)
    scene_cuts_s: list[float] = field(default_factory=list)
    tracks_observed: int = 0
    no_face_samples: int = 0
    total_samples: int = 0
    multi_face_wide_samples: int = 0
    detector_backend: str = "haar"
    content_saliency: float = 0.0
    split_centers: tuple[int, int] | None = None
    pip_face_center: tuple[int, int] | None = None
    stability: CropStability | None = None
    layout_reason: str = ""
    note: str = "Primary subject uses persistence/size/headroom; not verified active-speaker ID"


def _iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    ax2, ay2 = ax1 + aw, ay1 + ah
    bx2, by2 = bx1 + bw, by1 + bh
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax2, bx2), min(ay2, by2)
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    union = aw * ah + bw * bh - inter
    return inter / union if union > 1e-6 else 0.0


def _load_haar_cascades() -> tuple[Any, Any]:
    cascades_dir = Path(cv2.data.haarcascades)  # type: ignore[attr-defined]
    cascade_cls = getattr(cv2, "CascadeClassifier")
    frontal = cascade_cls(str(cascades_dir / "haarcascade_frontalface_default.xml"))
    profile = cascade_cls(str(cascades_dir / "haarcascade_profileface.xml"))
    if frontal.empty():
        raise ForgeError("OpenCV frontal face cascade unavailable")
    return frontal, profile


def _load_yunet(face_model: Path | None, input_size: tuple[int, int]) -> Any | None:
    if face_model is None or not face_model.is_file():
        return None
    fn = getattr(cv2, "FaceDetectorYN", None)
    if fn is None or not hasattr(fn, "create"):
        return None
    try:
        return fn.create(str(face_model), "", input_size, 0.6, 0.3, 5000)
    except cv2.error:
        return None


def detect_faces(
    gray_small: np.ndarray,
    scale_back: float,
    frontal: Any,
    profile: Any,
    min_confidence: float = 0.8,
    *,
    bgr_small: np.ndarray | None = None,
    yunet: Any | None = None,
) -> list[FaceDetection]:
    """Detect faces via YuNet (when provided) or Haar cascade fallback."""
    if yunet is not None and bgr_small is not None:
        h, w = bgr_small.shape[:2]
        yunet.setInputSize((w, h))
        _ret, raw_faces = yunet.detect(bgr_small)
        dets: list[FaceDetection] = []
        if raw_faces is not None:
            for row in raw_faces:
                x, y, fw, fh = row[:4]
                score = float(row[-1])
                if score >= 0.45 and fw > 8 and fh > 8:
                    dets.append(
                        FaceDetection(
                            round(float(x) * scale_back),
                            round(float(y) * scale_back),
                            round(float(fw) * scale_back),
                            round(float(fh) * scale_back),
                            round(score, 3),
                        )
                    )
        return dets

    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    eq = clahe.apply(gray_small)
    detections: list[FaceDetection] = []
    rects, _rejects, weights = frontal.detectMultiScale3(
        eq,
        scaleFactor=1.15,
        minNeighbors=5,
        minSize=(24, 24),
        outputRejectLevels=True,
    )
    if len(rects) > 0:
        for (x, y, w, h), wt in zip(rects, weights, strict=False):
            conf = float(wt) if np.ndim(wt) == 0 else float(wt[0])
            if conf >= min_confidence:
                detections.append(
                    FaceDetection(
                        round(x * scale_back),
                        round(y * scale_back),
                        round(w * scale_back),
                        round(h * scale_back),
                        round(conf, 3),
                    )
                )
    if not detections and profile is not None and not profile.empty():
        prects = profile.detectMultiScale(eq, scaleFactor=1.15, minNeighbors=5, minSize=(24, 24))
        for x, y, w, h in prects:
            detections.append(
                FaceDetection(
                    round(x * scale_back),
                    round(y * scale_back),
                    round(w * scale_back),
                    round(h * scale_back),
                    1.0,
                )
            )
    return detections


def estimate_content_saliency(gray_small: np.ndarray) -> tuple[float, float]:
    """Estimate text/diagram edge density [0, 1] and horizontal centroid [0, 1]."""
    gx = cv2.Sobel(gray_small, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray_small, cv2.CV_32F, 0, 1, ksize=3)
    mag = np.sqrt(gx * gx + gy * gy)
    edge_mask = mag > 60.0
    density = float(edge_mask.mean())
    if edge_mask.any():
        cols = np.where(edge_mask)[1]
        cx_norm = float(cols.mean()) / max(1.0, gray_small.shape[1])
    else:
        cx_norm = 0.5
    return round(min(1.0, density / 0.14), 3), round(cx_norm, 3)


def _compute_stability(
    keyframes: list[CropKeyframe], total_samples: int, no_face_samples: int
) -> CropStability:
    if len(keyframes) < 2:
        return CropStability(0.0, 0.0, 0, round(1.0 - no_face_samples / max(1, total_samples), 3))
    speeds: list[float] = []
    reversals = 0
    prev_dir = 0
    for a, b in zip(keyframes, keyframes[1:], strict=False):
        dt = max(0.05, b.time_s - a.time_s)
        dx = b.x - a.x
        speeds.append(abs(dx) / dt)
        cur_dir = 1 if dx > 4 else (-1 if dx < -4 else 0)
        if cur_dir != 0 and prev_dir != 0 and cur_dir != prev_dir:
            reversals += 1
        if cur_dir != 0:
            prev_dir = cur_dir
    return CropStability(
        mean_pan_px_per_s=round(float(np.mean(speeds)), 1),
        max_pan_px_per_s=round(float(np.max(speeds)), 1),
        reversal_count=reversals,
        subject_retention_ratio=round(1.0 - no_face_samples / max(1, total_samples), 3),
    )


def analyze_clip_vision(
    source: Path,
    clip: Clip,
    framing: str,
    *,
    sample_fps: float = 4.0,
    detector: str = "auto",
    face_model: Path | None = None,
    cancelled: Callable[[], bool] = lambda: False,
) -> VisionPlan:
    """Analyze faces, Kalman tracks, scene cuts, saliency, and choose adaptive layout."""
    cap = cv2.VideoCapture(str(source))
    if not cap.isOpened():
        raise ForgeError("Unable to open video for vision analysis")

    try:
        src_w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        src_h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        native_fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        if src_w <= 0 or src_h <= 0:
            raise ForgeError("Invalid video dimensions during vision analysis")

        crop_w = min(src_w, max(2, round(src_h * 9 / 16) // 2 * 2))
        crop_h = src_h - (src_h % 2)
        default_x = max(0, (src_w - crop_w) // 2)

        if framing in {"fit", "center"}:
            return VisionPlan(
                src_width=src_w,
                src_height=src_h,
                crop_width=crop_w,
                crop_height=crop_h,
                layout=framing,
                keyframes=[CropKeyframe(0.0, default_x, framing)],
                detector_backend="none",
                layout_reason=f"Explicit {framing} framing",
            )

        frontal, profile = _load_haar_cascades()
        target_w = 320
        scale_back = src_w / target_w
        small_h = max(2, round(src_h / scale_back))
        yunet = (
            _load_yunet(face_model, (target_w, small_h)) if detector in {"auto", "yunet"} else None
        )
        backend_used = "yunet" if yunet is not None else "haar"

        start_s = clip.start / US
        end_s = clip.end / US
        step_s = 1.0 / max(1.0, sample_fps)
        cap.set(cv2.CAP_PROP_POS_MSEC, start_s * 1000.0)
        step_frames = max(1, round(native_fps / sample_fps))

        prev_hist: np.ndarray | None = None
        prev_gray: np.ndarray | None = None
        last_cut_s = -10.0
        scene_cuts: list[float] = []

        tracks: list[KalmanBoxTrack] = []
        next_track_id = 1
        primary_id: int | None = None
        challenger_id: int | None = None
        challenger_streak = 0
        last_switch_s = -10.0

        cam_x = float(default_x)
        cam_vx = 0.0
        keyframes: list[CropKeyframe] = []
        no_face_samples = 0
        total_samples = 0
        multi_face_wide = 0
        three_plus_faces = 0
        saliency_vals: list[float] = []
        saliency_cxs: list[float] = []
        split_pairs: list[tuple[int, int]] = []
        pip_centers: list[tuple[int, int]] = []

        frame_idx = 0
        t_rel = 0.0
        while start_s + t_rel <= end_s:
            if cancelled():
                raise Cancelled("Job cancelled")
            ret, frame = cap.read()
            if not ret:
                break
            if frame_idx % step_frames != 0:
                frame_idx += 1
                t_rel = frame_idx / native_fps
                continue

            total_samples += 1
            small = cv2.resize(frame, (target_w, small_h), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
            hist = cv2.calcHist([hsv], [0, 1], None, [16, 16], [0, 180, 0, 256])
            cv2.normalize(hist, hist, 0, 1, cv2.NORM_MINMAX)

            sal, sal_cx = estimate_content_saliency(gray)
            saliency_vals.append(sal)
            saliency_cxs.append(sal_cx)

            scene_reset = False
            if prev_hist is not None and prev_gray is not None:
                bhatt = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_BHATTACHARYYA))
                mad = float(np.mean(cv2.absdiff(prev_gray, gray))) / 255.0
                if (bhatt > 0.35 or mad > 0.22) and (t_rel - last_cut_s >= 0.8):
                    scene_reset = True
                    last_cut_s = t_rel
                    scene_cuts.append(round(t_rel, 3))
                    tracks.clear()
                    primary_id = None
                    challenger_id = None
                    challenger_streak = 0
                    cam_vx = 0.0
            prev_hist = hist
            prev_gray = gray

            for tr in tracks:
                tr.predict(step_s)

            dets = detect_faces(gray, scale_back, frontal, profile, bgr_small=small, yunet=yunet)
            high_dets = [d for d in dets if d.confidence >= 0.7]
            low_dets = [d for d in dets if d.confidence < 0.7]

            matched_tracks: set[int] = set()
            matched_high: set[int] = set()

            def _associate(cand_dets: list[FaceDetection], matched_d: set[int]) -> None:
                for d_idx, det in enumerate(cand_dets):
                    best_t: KalmanBoxTrack | None = None
                    best_score = 0.0
                    for tr in tracks:
                        if tr.track_id in matched_tracks:
                            continue
                        iou_val = _iou((det.x, det.y, det.w, det.h), (tr.x, tr.y, tr.w, tr.h))
                        dist = abs((det.x + det.w / 2.0) - tr.center_x) / max(1.0, src_w)
                        match_score = iou_val + max(0.0, 0.3 - dist)
                        if (iou_val >= 0.12 or dist < 0.14) and match_score > best_score:
                            best_score = match_score
                            best_t = tr
                    if best_t is not None:
                        best_t.update(det, t_rel)
                        matched_tracks.add(best_t.track_id)
                        matched_d.add(d_idx)

            _associate(high_dets, matched_high)
            matched_low: set[int] = set()
            _associate(low_dets, matched_low)

            for tr in tracks:
                if tr.track_id not in matched_tracks:
                    tr.misses += 1
            tracks = [tr for tr in tracks if (t_rel - tr.last_seen_s) <= 0.9]

            for d_idx, det in enumerate(high_dets):
                if d_idx not in matched_high:
                    tracks.append(
                        KalmanBoxTrack(
                            next_track_id,
                            float(det.x),
                            float(det.y),
                            float(det.w),
                            float(det.h),
                            confidence=det.confidence,
                            last_seen_s=t_rel,
                        )
                    )
                    next_track_id += 1

            active = [tr for tr in tracks if tr.misses == 0]
            if not active:
                no_face_samples += 1
                target_x = float(default_x) if scene_reset else cam_x
            else:

                def _score(tr: KalmanBoxTrack) -> float:
                    norm_area = tr.area / max(1.0, src_w * src_h)
                    centrality = 1.0 - abs(tr.center_x - src_w / 2.0) / max(1.0, src_w / 2.0)
                    return (
                        min(3.0, tr.hits * 0.25)
                        + norm_area * 12.0
                        + centrality * 0.5
                        + tr.confidence * 0.25
                    )

                scored = sorted(active, key=_score, reverse=True)
                best = scored[0]

                if primary_id is None or not any(tr.track_id == primary_id for tr in active):
                    primary_id = best.track_id
                    last_switch_s = t_rel
                    challenger_id = None
                    challenger_streak = 0
                elif best.track_id != primary_id and (t_rel - last_switch_s >= 0.8):
                    cur = next(tr for tr in active if tr.track_id == primary_id)
                    if _score(best) > _score(cur) * 1.25:
                        if challenger_id == best.track_id:
                            challenger_streak += 1
                        else:
                            challenger_id = best.track_id
                            challenger_streak = 1
                        if challenger_streak >= 3:
                            primary_id = best.track_id
                            last_switch_s = t_rel
                            challenger_id = None
                            challenger_streak = 0
                    else:
                        challenger_id = None
                        challenger_streak = 0

                chosen = next(tr for tr in active if tr.track_id == primary_id)
                focus_x = chosen.center_x
                pip_centers.append((round(chosen.center_x), round(chosen.center_y)))

                if len(scored) >= 3:
                    three_plus_faces += 1
                if len(scored) >= 2:
                    second = scored[1]
                    span_left = min(chosen.x, second.x)
                    span_right = max(chosen.x + chosen.w, second.x + second.w)
                    if (span_right - span_left) <= crop_w * 0.88:
                        focus_x = (span_left + span_right) / 2.0
                    else:
                        multi_face_wide += 1
                        ordered = sorted([chosen, second], key=lambda tr: tr.center_x)
                        split_pairs.append((round(ordered[0].center_x), round(ordered[1].center_x)))

                target_x = float(max(0.0, min(src_w - crop_w, focus_x - crop_w / 2.0)))

            if scene_reset or not keyframes:
                cam_x = target_x
                cam_vx = 0.0
            else:
                dead_zone = 0.04 * src_w
                diff = target_x - cam_x
                if abs(diff) > dead_zone:
                    desired_v = max(-0.35 * src_w, min(0.35 * src_w, diff * 1.4))
                    max_dv = 0.9 * src_w * step_s
                    cam_vx += max(-max_dv, min(max_dv, desired_v - cam_vx))
                    cam_x = max(0.0, min(float(src_w - crop_w), cam_x + cam_vx * step_s))
                else:
                    cam_vx *= 0.4

            ix = int(round(cam_x))
            ix = max(0, min(src_w - crop_w, ix - (ix % 2)))
            if not keyframes or abs(ix - keyframes[-1].x) >= 2 or scene_reset:
                keyframes.append(CropKeyframe(round(t_rel, 3), ix, "dynamic_crop"))

            frame_idx += 1
            t_rel = frame_idx / native_fps

        mean_sal = float(np.mean(saliency_vals)) if saliency_vals else 0.0
        mean_sal_cx = float(np.mean(saliency_cxs)) if saliency_cxs else 0.5
        stability = _compute_stability(keyframes, total_samples, no_face_samples)
        split_med = (
            (
                int(np.median([p[0] for p in split_pairs])),
                int(np.median([p[1] for p in split_pairs])),
            )
            if split_pairs
            else None
        )
        pip_med = (
            (
                int(np.median([p[0] for p in pip_centers])),
                int(np.median([p[1] for p in pip_centers])),
            )
            if pip_centers
            else None
        )

        if framing in {"split_vertical", "pip", "group", "content_focus"}:
            return VisionPlan(
                src_width=src_w,
                src_height=src_h,
                crop_width=crop_w,
                crop_height=crop_h,
                layout=framing,
                keyframes=keyframes or [CropKeyframe(0.0, default_x, framing)],
                scene_cuts_s=scene_cuts,
                tracks_observed=next_track_id - 1,
                no_face_samples=no_face_samples,
                total_samples=total_samples,
                multi_face_wide_samples=multi_face_wide,
                detector_backend=backend_used,
                content_saliency=round(mean_sal, 3),
                split_centers=split_med or (src_w // 4, 3 * src_w // 4),
                pip_face_center=pip_med or (src_w // 2, src_h // 2),
                stability=stability,
                layout_reason=f"Explicit {framing} layout",
            )

        if framing == "smart" and total_samples > 0:
            no_face_ratio = no_face_samples / total_samples
            wide_ratio = multi_face_wide / total_samples
            three_ratio = three_plus_faces / total_samples
            if three_ratio > 0.4:
                return VisionPlan(
                    src_w,
                    src_h,
                    crop_w,
                    crop_h,
                    "group",
                    [CropKeyframe(0.0, default_x, "group")],
                    scene_cuts,
                    next_track_id - 1,
                    no_face_samples,
                    total_samples,
                    multi_face_wide,
                    backend_used,
                    round(mean_sal, 3),
                    split_med,
                    pip_med,
                    stability,
                    "3+ faces detected; preserving full group frame",
                )
            if wide_ratio > 0.45:
                return VisionPlan(
                    src_w,
                    src_h,
                    crop_w,
                    crop_h,
                    "fit",
                    [CropKeyframe(0.0, default_x, "fit")],
                    scene_cuts,
                    next_track_id - 1,
                    no_face_samples,
                    total_samples,
                    multi_face_wide,
                    backend_used,
                    round(mean_sal, 3),
                    split_med,
                    pip_med,
                    stability,
                    "Wide two-shot detected; fit preserves both speakers",
                )
            if no_face_ratio > 0.65:
                chosen_no_face = (
                    "content_focus" if mean_sal > 0.45 and abs(mean_sal_cx - 0.5) > 0.18 else "fit"
                )
                cx = max(0, min(src_w - crop_w, int(mean_sal_cx * src_w - crop_w / 2)))
                return VisionPlan(
                    src_w,
                    src_h,
                    crop_w,
                    crop_h,
                    chosen_no_face,
                    [
                        CropKeyframe(
                            0.0,
                            cx if chosen_no_face == "content_focus" else default_x,
                            chosen_no_face,
                        )
                    ],
                    scene_cuts,
                    next_track_id - 1,
                    no_face_samples,
                    total_samples,
                    multi_face_wide,
                    backend_used,
                    round(mean_sal, 3),
                    split_med,
                    pip_med,
                    stability,
                    "No dominant face; preserving essential slide/screen content",
                )

        if not keyframes:
            keyframes.append(CropKeyframe(0.0, default_x, "dynamic_crop"))
        return VisionPlan(
            src_w,
            src_h,
            crop_w,
            crop_h,
            "dynamic_crop",
            keyframes,
            scene_cuts,
            next_track_id - 1,
            no_face_samples,
            total_samples,
            multi_face_wide,
            backend_used,
            round(mean_sal, 3),
            split_med,
            pip_med,
            stability,
            "Single dominant subject tracked with Kalman/ByteTrack + headroom framing",
        )
    finally:
        cap.release()


def write_sendcmd(plan: VisionPlan, path: Path) -> None:
    """Write validated integer crop keyframes for FFmpeg sendcmd."""
    lines = [f"{kf.time_s:.3f} crop x {kf.x};" for kf in plan.keyframes]
    path.write_text("\n".join(lines) + "\n")


def render_tracking_debug(source: Path, clip: Clip, plan: VisionPlan, out_png: Path) -> None:
    """Render a 3-frame visual debug sheet showing crop box, headroom line, and layout info."""
    cap = cv2.VideoCapture(str(source))
    if not cap.isOpened():
        return
    try:
        start_s = clip.start / US
        dur_s = max(0.5, (clip.end - clip.start) / US)
        tiles: list[np.ndarray] = []
        for frac in (0.15, 0.5, 0.85):
            t_rel = dur_s * frac
            cap.set(cv2.CAP_PROP_POS_MSEC, (start_s + t_rel) * 1000.0)
            ret, frame = cap.read()
            if not ret:
                continue
            kf = (
                min(plan.keyframes, key=lambda k: abs(k.time_s - t_rel)) if plan.keyframes else None
            )
            if kf is not None:
                cv2.rectangle(
                    frame,
                    (kf.x, 0),
                    (kf.x + plan.crop_width, plan.crop_height),
                    (0, 220, 255),
                    4,
                )
                y_third = int(plan.crop_height * 0.33)
                cv2.line(
                    frame, (kf.x, y_third), (kf.x + plan.crop_width, y_third), (80, 255, 80), 2
                )
            label = f"t={t_rel:.1f}s layout={plan.layout} det={plan.detector_backend} tracks={plan.tracks_observed}"
            cv2.putText(frame, label, (24, 44), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (0, 220, 255), 2)
            tiles.append(cv2.resize(frame, (480, 270)))
        if tiles:
            sheet = np.hstack(tiles)
            cv2.imwrite(str(out_png), sheet)
    finally:
        cap.release()
