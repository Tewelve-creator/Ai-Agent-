"""人脸特征与判定：SFace 方案（同人应通过，异人应拒绝）。

注意：SFace 相关用例依赖 backend/models/face_recognition_sface_2021dec.onnx，
模型缺失时自动跳过（跳过 ≠ 通过，部署时须确认模型就绪）。
"""

from __future__ import annotations

import io
import math
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from app.services.biometric_service import (
    DEFAULT_FACE_THRESHOLD,
    MIN_FACE_THRESHOLD,
    MODEL_PATH_DEFAULT,
    BiometricService,
    FaceBox,
    _cosine,
    _filter_plausible_faces,
    analyze_faces,
    decide_face_match,
    extract_face_feature,
    quality_check,
)

_MODEL_PATH = MODEL_PATH_DEFAULT
_model_ready = _MODEL_PATH.is_file()
requires_model = pytest.mark.skipif(
    not _model_ready, reason=f"SFace 模型缺失: {_MODEL_PATH}"
)


def _synthetic_face(seed: int, size: int = 160) -> bytes:
    import random

    rng = random.Random(seed)
    img = Image.new("RGB", (size, size), (rng.randint(160, 230), rng.randint(140, 200), rng.randint(120, 180)))
    d = ImageDraw.Draw(img)
    for _ in range(40):
        x0, y0 = rng.randint(0, size), rng.randint(0, size)
        d.line((x0, y0, x0 + rng.randint(-40, 40), y0 + rng.randint(-40, 40)), fill=(rng.randint(0, 255),) * 3)
    skin = (rng.randint(90, 220), rng.randint(70, 180), rng.randint(50, 150))
    d.ellipse((10 + seed % 20, 5, size - 10 - seed % 15, size - 5), fill=skin)
    for ex in (35 + seed % 25, 95 + (seed * 3) % 30):
        ey = 40 + (seed * 5) % 40
        ew, eh = 8 + seed % 12, 6 + seed % 10
        d.ellipse((ex, ey, ex + ew, ey + eh), fill=(rng.randint(0, 40),) * 3)
    d.polygon(
        [(80, 70 + seed % 20), (70, 100 + seed % 15), (90, 100 + seed % 15)],
        fill=(skin[0] // 2, skin[1] // 2, skin[2] // 2),
    )
    d.arc((50, 100 + seed % 25, 110, 140 + seed % 20), 20, 160, fill=(60, 20, 20), width=2 + seed % 4)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return buf.getvalue()


def _reencode(jpg: bytes, quality: int) -> bytes:
    """模拟小程序 wx.compressImage 与摄像头二次成像。"""
    buf = io.BytesIO()
    Image.open(io.BytesIO(jpg)).save(buf, format="JPEG", quality=quality)
    return buf.getvalue()


def test_same_crop_high_similarity() -> None:
    a = _synthetic_face(1)
    assert _cosine(extract_face_feature(a), extract_face_feature(a)) >= 0.999


@requires_model
def test_same_face_recompressed_matches() -> None:
    """同一人照片重新压缩后必须仍通过（v4 线上 bug 的回归用例）。"""
    a = _synthetic_face(7)
    va = extract_face_feature(a)
    vb = extract_face_feature(_reencode(a, 70))
    score = _cosine(va, vb)
    assert decide_face_match(
        score, score, feat_thr=DEFAULT_FACE_THRESHOLD, pixel_thr=0.55
    ), f"同人重压缩后 cosine={score} 不应低于阈值"


@requires_model
def test_same_face_brighter_matches() -> None:
    """同人光照变化（变亮）后仍应通过。"""
    a = _synthetic_face(7)
    from PIL import ImageEnhance

    img = ImageEnhance.Brightness(Image.open(io.BytesIO(a))).enhance(1.35)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    score = _cosine(extract_face_feature(a), extract_face_feature(buf.getvalue()))
    assert decide_face_match(
        score, score, feat_thr=DEFAULT_FACE_THRESHOLD, pixel_thr=0.55
    ), f"同人变亮后 cosine={score} 不应低于阈值"


@requires_model
def test_different_faces_rejected() -> None:
    """异人（人脸 vs 无结构噪声纹理）不应通过。"""
    import numpy as np

    rng = np.random.RandomState(99)
    noise = (rng.rand(160, 160, 3) * 255).astype("uint8")
    buf = io.BytesIO()
    Image.fromarray(noise).save(buf, format="JPEG", quality=92)
    score = _cosine(extract_face_feature(_synthetic_face(1)), extract_face_feature(buf.getvalue()))
    assert not decide_face_match(
        score, score, feat_thr=DEFAULT_FACE_THRESHOLD, pixel_thr=0.55
    ), f"异人不应通过 cosine={score}"


def test_decide_gate() -> None:
    assert decide_face_match(0.40, 0.10, feat_thr=0.33, pixel_thr=0.55)
    assert not decide_face_match(0.30, 0.90, feat_thr=0.33, pixel_thr=0.55)


def test_filter_drops_tiny_false_faces() -> None:
    """主脸旁的小误检框不应触发 multi_face（过滤后只剩主脸）。"""
    primary = FaceBox(80, 60, 200, 220)
    clutter = FaceBox(20, 20, 48, 52)  # 相对主脸过小
    kept = _filter_plausible_faces([primary, clutter], 480, 640)
    assert len(kept) == 1
    assert kept[0].area == primary.area


def test_enroll_ignores_background_false_face() -> None:
    """整图上主脸 + 角落小椭圆误检：录入应成功而非 multi_face。"""
    import random

    rng = random.Random(42)
    img = Image.new("RGB", (480, 640), (210, 205, 195))
    d = ImageDraw.Draw(img)
    # 主脸（居中大）
    d.ellipse((140, 160, 340, 400), fill=(200, 160, 130))
    d.ellipse((185, 230, 215, 255), fill=(30, 30, 30))
    d.ellipse((265, 230, 295, 255), fill=(30, 30, 30))
    d.arc((200, 300, 280, 360), 20, 160, fill=(80, 40, 40), width=3)
    # 角落噪声斑块（易被松弛 Haar 误检）
    for _ in range(8):
        x0, y0 = rng.randint(0, 80), rng.randint(0, 80)
        d.ellipse((x0, y0, x0 + 28, y0 + 32), fill=(rng.randint(40, 90),) * 3)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    # 即便检测出多余框，过滤后 enroll 不应因小误检报 multi_face
    # 这里直接测 filter + analyze：若 cascade 只检出主脸亦 OK
    result = analyze_faces(buf.getvalue(), mode="enroll")
    assert result.reason != "multi_face", result
    # 合成图未必总能检出人脸；若检出则必须成功
    if result.ok:
        assert result.crop_bytes


def test_dark_image_rejected() -> None:
    img = Image.new("RGB", (200, 200), (8, 8, 8))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    q = quality_check(buf.getvalue())
    assert not q.ok
    assert q.reason == "too_dark"


def test_threshold_floor(monkeypatch) -> None:
    class Fake:
        attendance_face_threshold = 0.1
        attendance_face_pixel_threshold = 0.1

    monkeypatch.setattr("app.services.biometric_service.get_settings", lambda: Fake())
    svc = BiometricService(db=None)  # type: ignore[arg-type]
    assert svc._threshold() >= MIN_FACE_THRESHOLD


def test_threshold_clamps_legacy_high(monkeypatch) -> None:
    """0.78 等旧版阈值必须回落到 SFace 默认，否则本人打卡全失败。"""

    class Fake:
        attendance_face_threshold = 0.78
        attendance_face_pixel_threshold = 0.55

    monkeypatch.setattr("app.services.biometric_service.get_settings", lambda: Fake())
    svc = BiometricService(db=None)  # type: ignore[arg-type]
    assert abs(svc._threshold() - DEFAULT_FACE_THRESHOLD) < 1e-6


@requires_model
def test_feature_dim_stable() -> None:
    v = extract_face_feature(_synthetic_face(3))
    assert len(v) == 128
    assert math.isclose(math.sqrt(sum(x * x for x in v)), 1.0, rel_tol=1e-5)
