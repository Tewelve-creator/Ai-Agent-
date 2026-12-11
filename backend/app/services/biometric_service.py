"""BiometricService：可复用生物认证（本阶段仅 face）。

特征存 MinIO，业务表只存元数据。
人脸策略：
- 录入：检测后人脸过滤误检，须仅剩 1 张主脸（背景小误检不报 multi_face）
- 打卡：允许多人脸，取「最大 + 最居中」主脸；探针做亮度增强取最高分再比对
- 比对：OpenCV Zoo SFace（128 维嵌入 + 余弦阈值，默认 0.33）。

为什么用 SFace 而不是手工特征（v4/v5 教训）：
- v4 的 DCT ±1 符号位对 JPEG 压缩极敏感，同一人图重压一次余弦即
  从 1.0 跌至 ~0.47，低于阈值导致所有用户 face_mismatch；
- v5 像素结构余弦虽让本人可通过，但 ORL 实测异人误通过 62.5%
  （同人 median 0.95 vs 异人 median 0.89，几乎不可分），安全不可接受；
- SFace（opencv>=4.6 原生 FaceRecognizerSF）同一协议实测：
  同人 96.3% 通过（median 0.70），异人误通过 0.5%（median 0.10）。
模型文件：backend/models/face_recognition_sface_2021dec.onnx（约 38MB），
来源 https://github.com/opencv/opencv_zoo（face_recognition_sface），
缺失时抛 model_missing，由接口层给出运维提示。
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import math
import threading
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.attendance import BiometricProfile
from app.services import minio_service

logger = logging.getLogger("app.biometric")

FEATURE_VERSION = "sface-crop-v2"
MODALITY_FACE = "face"
# SFace 嵌入余弦阈值：opencv_zoo 官方推荐 0.363（实验室正面照）。
# 真机自拍常有眼镜反光、压缩、轻微侧脸，同人分会落到 0.30–0.36；
# 默认略降至 0.33，仍高于实测异人 p95≈0.29。可用环境变量再调。
DEFAULT_FACE_THRESHOLD = 0.33
MIN_FACE_THRESHOLD = 0.28
# 兼容保留：v4/v5 时代的像素辅助门已废弃（对 SFace 无增益），不再参与判定
DEFAULT_PIXEL_THRESHOLD = 0.55
MIN_PIXEL_THRESHOLD = 0.45
# 录入时：次脸面积须达到主脸此比例才算「真·多张脸」，避免黑板/管道误检
MULTI_FACE_AREA_RATIO = 0.45
# 次脸相对整图过小则忽略
MIN_FACE_AREA_FRAC = 0.012
# 人脸宽高比合理区间（过扁/过长多为误检）
FACE_ASPECT_MIN = 0.55
FACE_ASPECT_MAX = 1.55

_SFACE_MODEL_FILENAME = "face_recognition_sface_2021dec.onnx"
# 默认模型路径（backend/models/）；本文件位于 app/services/，故取 parents[2]
MODEL_PATH_DEFAULT = Path(__file__).resolve().parents[2] / "models" / _SFACE_MODEL_FILENAME

# cv2.FaceRecognizerSF 底层是 cv::dnn::Net，不支持多线程并发 feature()。
# CPU 推理放入线程池后必须加锁串行化，否则偶发崩溃/脏特征。
_SFACE_LOCK = threading.Lock()


@lru_cache(maxsize=512)
def _cached_gallery_vector(object_key: str) -> tuple[float, ...]:
    """底库特征进程内缓存：裁剪图不变（换档案即换 object_key），缓存安全。

    打卡高频场景避免每次重新下载裁剪图 + 二次 SFace 推理。
    lru_cache 不缓存异常：下载/提取失败下次照常重试。
    """
    crop = minio_service.download_bytes(object_key)
    return tuple(extract_face_feature(crop))


@lru_cache(maxsize=1)
def _get_sface():
    """SFace 识别器单例；模型缺失/损坏时抛 model_missing（不缓存失败）。"""
    import cv2

    custom = str(getattr(get_settings(), "sface_model_path", "") or "").strip()
    path = custom or str(MODEL_PATH_DEFAULT)
    if not Path(path).is_file():
        logger.error("sface model missing: %s", path)
        raise ValueError("model_missing")
    try:
        return cv2.FaceRecognizerSF.create(path, "")
    except Exception as exc:  # noqa: BLE001
        logger.error("sface model load failed: %s", exc)
        raise ValueError("model_missing") from exc


@dataclass
class QualityResult:
    ok: bool
    reason: str = ""


@dataclass
class FaceBox:
    x: int
    y: int
    w: int
    h: int

    @property
    def area(self) -> int:
        return max(0, self.w) * max(0, self.h)

    def center(self) -> tuple[float, float]:
        return (self.x + self.w / 2.0, self.y + self.h / 2.0)


@dataclass
class DetectResult:
    ok: bool
    reason: str = ""
    faces: list[FaceBox] | None = None
    primary: FaceBox | None = None
    crop_bytes: bytes | None = None


@dataclass
class VerifyResult:
    ok: bool
    score: float
    threshold: float
    reason: str = ""
    face_object_key: str = ""
    face_count: int = 0


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 1e-9 or nb <= 1e-9:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def quality_check(image_bytes: bytes) -> QualityResult:
    if not image_bytes or len(image_bytes) < 512:
        return QualityResult(False, "quality_fail")
    if len(image_bytes) > 8 * 1024 * 1024:
        return QualityResult(False, "quality_fail")
    try:
        from PIL import Image
        import numpy as np

        # 防解压炸弹
        Image.MAX_IMAGE_PIXELS = 25_000_000
        img = Image.open(io.BytesIO(image_bytes))
        img.load()
        w, h = img.size
        if w < 64 or h < 64:
            return QualityResult(False, "quality_fail")
        if w > 8000 or h > 8000:
            return QualityResult(False, "quality_fail")
        gray = np.asarray(img.convert("L"), dtype=np.float32)
        mean = float(gray.mean())
        std = float(gray.std())
        # 整图过暗/无纹理：开发者工具乱拍天花板时常见，应明确提示而非 face_mismatch
        if mean < 28 or (mean < 45 and std < 12):
            return QualityResult(False, "too_dark")
    except Exception:  # noqa: BLE001
        return QualityResult(False, "quality_fail")
    return QualityResult(True)


def _crop_luma_ok(image_bytes: bytes) -> QualityResult:
    """裁剪后人脸区域亮度/对比度检查。"""
    try:
        from PIL import Image
        import numpy as np

        gray = np.asarray(Image.open(io.BytesIO(image_bytes)).convert("L"), dtype=np.float32)
        mean = float(gray.mean())
        std = float(gray.std())
        if mean < 32:
            return QualityResult(False, "too_dark")
        if std < 10:
            return QualityResult(False, "quality_fail")
    except Exception:  # noqa: BLE001
        return QualityResult(False, "quality_fail")
    return QualityResult(True)


def _load_bgr(image_bytes: bytes):
    """解码为 BGR，并按 EXIF 转正（手机自拍常带 Orientation，cv2.imdecode 会忽略）。"""
    import cv2
    import numpy as np
    from PIL import Image, ImageOps

    try:
        img = Image.open(io.BytesIO(image_bytes))
        img = ImageOps.exif_transpose(img)
        img = img.convert("RGB")
        rgb = np.asarray(img)
        if rgb.ndim != 3 or rgb.shape[2] != 3:
            raise ValueError("quality_fail")
        return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    except ValueError:
        raise
    except Exception:
        # 回退：部分损坏 EXIF 时仍尝试 OpenCV 直解
        arr = np.frombuffer(image_bytes, dtype=np.uint8)
        bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError("quality_fail") from None
        return bgr


def _detect_faces_bgr(bgr) -> list[FaceBox]:
    """多级 Haar 检测：优先稳妥参数，降低背景误检；再回退略松参数避免漏检。"""
    import cv2

    h0, w0 = bgr.shape[:2]
    # 检测用最长边约 960，既稳又快；框映射回原图坐标
    max_side = 960
    scale = 1.0
    work = bgr
    long_side = max(h0, w0)
    if long_side > max_side:
        scale = max_side / float(long_side)
        work = cv2.resize(
            bgr,
            (max(1, int(w0 * scale)), max(1, int(h0 * scale))),
            interpolation=cv2.INTER_AREA,
        )

    gray = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY)
    gray_eq = cv2.equalizeHist(gray)
    wh, ww = gray.shape[:2]
    min_side = max(36, int(min(wh, ww) * 0.06))

    cascades = [
        "haarcascade_frontalface_default.xml",
        "haarcascade_frontalface_alt2.xml",
    ]
    # 先严后松：minNeighbors=2 会把黑板图案/反光当成脸 → 误报 multi_face
    passes = [
        (gray_eq, 1.1, 5, min_side),
        (gray_eq, 1.08, 4, min_side),
        (gray, 1.1, 5, min_side),
        (gray_eq, 1.08, 3, max(28, min_side // 2)),
    ]
    rects: list[tuple[int, int, int, int]] = []
    for name in cascades:
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + name)
        if cascade.empty():
            logger.warning("face cascade missing: %s", name)
            continue
        for img, sf, mn, ms in passes:
            found = cascade.detectMultiScale(
                img,
                scaleFactor=sf,
                minNeighbors=mn,
                minSize=(ms, ms),
                flags=cv2.CASCADE_SCALE_IMAGE,
            )
            for x, y, fw, fh in found:
                rects.append((int(x), int(y), int(fw), int(fh)))
            if rects:
                break
        if rects:
            break

    faces: list[FaceBox] = []
    inv = 1.0 / scale if scale > 0 else 1.0
    for x, y, fw, fh in rects:
        faces.append(
            FaceBox(
                int(x * inv),
                int(y * inv),
                int(fw * inv),
                int(fh * inv),
            )
        )
    return _nms_faces(faces, iou_thresh=0.35)


def _face_aspect_ok(f: FaceBox) -> bool:
    if f.w <= 0 or f.h <= 0:
        return False
    ar = f.w / float(f.h)
    return FACE_ASPECT_MIN <= ar <= FACE_ASPECT_MAX


def _filter_plausible_faces(faces: list[FaceBox], image_w: int, image_h: int) -> list[FaceBox]:
    """去掉明显误检：畸形宽高比、相对整图过小、相对主脸过小的框。"""
    if not faces:
        return []
    img_area = float(max(1, image_w * image_h))
    plausible = [
        f
        for f in faces
        if _face_aspect_ok(f)
        and f.w >= 40
        and f.h >= 40
        and (f.area / img_area) >= MIN_FACE_AREA_FRAC
    ]
    if not plausible:
        # 全被滤掉时回退到面积最大的原始框，避免漏检成 no_face
        return [max(faces, key=lambda f: f.area)]
    max_area = max(f.area for f in plausible)
    # 相对主脸过小的视为背景误检（黑板小人头/反光）
    kept = [f for f in plausible if f.area >= max_area * MULTI_FACE_AREA_RATIO]
    return kept or [max(plausible, key=lambda f: f.area)]


def _iou(a: FaceBox, b: FaceBox) -> float:
    x1 = max(a.x, b.x)
    y1 = max(a.y, b.y)
    x2 = min(a.x + a.w, b.x + b.w)
    y2 = min(a.y + a.h, b.y + b.h)
    inter = max(0, x2 - x1) * max(0, y2 - y1)
    if inter <= 0:
        return 0.0
    union = a.area + b.area - inter
    return inter / union if union > 0 else 0.0


def _nms_faces(faces: list[FaceBox], iou_thresh: float = 0.35) -> list[FaceBox]:
    ordered = sorted(faces, key=lambda f: f.area, reverse=True)
    kept: list[FaceBox] = []
    for f in ordered:
        if any(_iou(f, k) >= iou_thresh for k in kept):
            continue
        kept.append(f)
    return kept


def pick_primary_face(faces: list[FaceBox], image_w: int, image_h: int) -> FaceBox:
    """打卡主脸：面积优先，其次更靠近画面中心。"""
    if not faces:
        raise ValueError("no_face")
    cx, cy = image_w / 2.0, image_h / 2.0
    diag = math.hypot(image_w, image_h) or 1.0

    def score(f: FaceBox) -> tuple[float, float]:
        fx, fy = f.center()
        dist = math.hypot(fx - cx, fy - cy) / diag
        # 面积越大越好，距离越小越好
        return (f.area / float(image_w * image_h + 1), -dist)

    return max(faces, key=score)


def _crop_face_jpeg(bgr, box: FaceBox, pad_ratio: float = 0.28) -> bytes:
    """裁剪主脸并尽量按双眼水平对齐，降低侧脸/歪头对同人比对的误杀。"""
    import cv2

    h, w = bgr.shape[:2]
    pad = int(max(box.w, box.h) * pad_ratio)
    x1 = max(0, box.x - pad)
    y1 = max(0, box.y - pad)
    x2 = min(w, box.x + box.w + pad)
    y2 = min(h, box.y + box.h + pad)
    crop = bgr[y1:y2, x1:x2]
    if crop.size == 0:
        raise ValueError("no_face")
    crop = _align_face_bgr(crop)
    ok, buf = cv2.imencode(".jpg", crop, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    if not ok:
        raise ValueError("quality_fail")
    return buf.tobytes()


def _align_face_bgr(crop):
    """若检测到双眼则旋转至水平；失败则原样返回。"""
    import cv2
    import numpy as np

    try:
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        eye_cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_eye.xml")
        if eye_cascade.empty():
            return crop
        ch, cw = gray.shape[:2]
        eyes = eye_cascade.detectMultiScale(
            gray,
            scaleFactor=1.1,
            minNeighbors=3,
            minSize=(max(12, cw // 12), max(12, ch // 14)),
        )
        if eyes is None or len(eyes) < 2:
            return crop
        # 取最上两只眼（避免嘴角误检）
        ordered = sorted(eyes, key=lambda e: (e[1], e[0]))[:4]
        ordered = sorted(ordered, key=lambda e: e[0])
        if len(ordered) < 2:
            return crop
        left, right = ordered[0], ordered[-1]
        if left[0] > right[0]:
            left, right = right, left
        lx, ly, lw, lh = left
        rx, ry, rw, rh = right
        p1 = (lx + lw / 2.0, ly + lh / 2.0)
        p2 = (rx + rw / 2.0, ry + rh / 2.0)
        dy = p2[1] - p1[1]
        dx = p2[0] - p1[0]
        if abs(dx) < 1e-3:
            return crop
        angle = math.degrees(math.atan2(dy, dx))
        if abs(angle) < 1.5 or abs(angle) > 35:
            return crop
        center = (cw / 2.0, ch / 2.0)
        m = cv2.getRotationMatrix2D(center, angle, 1.0)
        aligned = cv2.warpAffine(
            crop,
            m,
            (cw, ch),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )
        return aligned
    except Exception:  # noqa: BLE001
        return crop


def analyze_faces(image_bytes: bytes, *, mode: str) -> DetectResult:
    """mode=enroll → 主脸唯一（过滤背景误检后）；mode=verify → 取主脸。"""
    q = quality_check(image_bytes)
    if not q.ok:
        return DetectResult(False, q.reason or "quality_fail")

    try:
        bgr = _load_bgr(image_bytes)
        raw_faces = _detect_faces_bgr(bgr)
    except ValueError as exc:
        return DetectResult(False, str(exc) or "quality_fail")
    except ModuleNotFoundError as exc:
        # 常见：用系统 Python 起服务而 venv 里才有 opencv-python
        logger.error("face detect dependency missing: %s", exc)
        return DetectResult(False, "model_missing")
    except Exception as exc:  # noqa: BLE001
        logger.warning("face detect failed: %s", exc)
        return DetectResult(False, "quality_fail")

    h, w = bgr.shape[:2]
    faces = _filter_plausible_faces(raw_faces, w, h)
    if not faces:
        return DetectResult(False, "no_face", faces=[])

    if mode == "enroll":
        # 仅当存在「面积接近」的第二张真脸才拒绝；背景小误检已在 filter 去掉
        if len(faces) > 1:
            return DetectResult(False, "multi_face", faces=faces)
        primary = faces[0]
    else:
        primary = pick_primary_face(faces, w, h)

    # 过小脸视为不清晰（相对面积门槛放宽，避免高分辨率误杀）
    if primary.w < 48 or primary.h < 48 or primary.area < (w * h * 0.005):
        return DetectResult(False, "quality_fail", faces=faces, primary=primary)

    try:
        crop = _crop_face_jpeg(bgr, primary)
    except ValueError as exc:
        return DetectResult(False, str(exc) or "no_face", faces=faces, primary=primary)

    crop_q = _crop_luma_ok(crop)
    if not crop_q.ok:
        return DetectResult(False, crop_q.reason or "quality_fail", faces=faces, primary=primary)

    return DetectResult(True, "", faces=faces, primary=primary, crop_bytes=crop)


def _resize_112_letterbox(bgr, out_size: int = 112):
    """等比缩放 + 灰边填充到 out_size×out_size。

    裁剪脸因贴近图像边缘被裁切时宽高比不定，直接 resize 会产生
    随拍摄位置变化的几何畸变，拉低同人余弦；letterbox 保持纵横比。
    """
    import cv2
    import numpy as np

    h, w = bgr.shape[:2]
    scale = min(out_size / float(h), out_size / float(w))
    nw = max(1, int(round(w * scale)))
    nh = max(1, int(round(h * scale)))
    resized = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA)
    canvas = np.full((out_size, out_size, 3), 114, dtype=np.uint8)
    x0 = (out_size - nw) // 2
    y0 = (out_size - nh) // 2
    canvas[y0 : y0 + nh, x0 : x0 + nw] = resized
    return canvas


def extract_face_feature(image_bytes: bytes) -> list[float]:
    """对齐人脸裁剪 → letterbox 112×112 → SFace 128 维嵌入（L2 归一化）。

    录入与打卡共用本函数，保证同一套特征算法与参数；
    模型缺失时抛 model_missing，接口层提示运维部署。
    线程安全：SFace 推理由 _SFACE_LOCK 串行化（可在线程池中并发调用本函数）。
    """
    import cv2
    import numpy as np

    try:
        bgr = _load_bgr(image_bytes)
        face = _resize_112_letterbox(bgr)
        with _SFACE_LOCK:
            vec = _get_sface().feature(face).flatten()
        n = float(np.linalg.norm(vec))
        if not math.isfinite(n) or n <= 1e-9:
            raise ValueError("quality_fail")
        return (vec / n).astype(float).tolist()
    except ValueError:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.warning("sface feature failed: %s", exc)
        raise ValueError("quality_fail") from exc


def _augment_crop_bytes(image_bytes: bytes) -> list[bytes]:
    """打卡探针增强：亮度/对比微扰，取与底库最高余弦，缓解眼镜反光与环境光差。"""
    import cv2

    variants = [image_bytes]
    try:
        bgr = _load_bgr(image_bytes)
        for alpha, beta in ((1.12, 8), (0.9, -6), (1.05, 0)):
            adj = cv2.convertScaleAbs(bgr, alpha=alpha, beta=beta)
            ok, buf = cv2.imencode(".jpg", adj, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
            if ok:
                variants.append(buf.tobytes())
        # CLAHE 提升暗部细节（室内打卡常见）
        lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
        l, a, b = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(4, 4))
        l2 = clahe.apply(l)
        merged = cv2.merge((l2, a, b))
        enhanced = cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)
        ok, buf = cv2.imencode(".jpg", enhanced, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
        if ok:
            variants.append(buf.tobytes())
    except Exception as exc:  # noqa: BLE001
        logger.debug("probe augment skipped: %s", exc)
    # 去重保持顺序
    seen: set[int] = set()
    out: list[bytes] = []
    for item in variants:
        key = hash(item)
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out or [image_bytes]


def best_probe_score(gallery_vec: list[float], crop_bytes: bytes) -> tuple[float, list[float]]:
    """对探针裁剪做轻量增强，返回与底库的最高余弦及对应特征向量。"""
    best_score = -1.0
    best_vec: list[float] = []
    last_err: Exception | None = None
    for variant in _augment_crop_bytes(crop_bytes):
        try:
            vec = extract_face_feature(variant)
            score = _cosine(gallery_vec, vec)
            if score > best_score:
                best_score = score
                best_vec = vec
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            continue
    if not best_vec:
        if last_err is not None:
            raise last_err
        raise ValueError("quality_fail")
    return best_score, best_vec

def decide_face_match(
    feat_score: float,
    pixel_score: float,
    *,
    feat_thr: float,
    pixel_thr: float,
) -> bool:
    """SFace 余弦单门判定（阈值默认见 DEFAULT_FACE_THRESHOLD）。

    pixel_score 参数仅为兼容保留（v4/v5 像素辅助门已废弃，实测对
    SFace 无增益且异人像素分同样很高），不再参与判定，仅写入审计。
    """
    return feat_score >= feat_thr


def _feature_to_bytes(vec: list[float]) -> bytes:
    return json.dumps({"version": FEATURE_VERSION, "dim": len(vec), "values": vec}).encode("utf-8")


def _parse_feature_blob(data: bytes) -> tuple[str, list[float]]:
    try:
        obj = json.loads(data.decode("utf-8"))
        values = obj.get("values") or []
        if not isinstance(values, list) or not values:
            raise ValueError("empty feature")
        version = str(obj.get("version") or "")
        return version, [float(x) for x in values]
    except Exception as exc:  # noqa: BLE001
        raise ValueError("face_mismatch") from exc


def _feature_from_bytes(data: bytes) -> list[float]:
    _, values = _parse_feature_blob(data)
    return values


class BiometricService:
    def __init__(self, db: AsyncSession):
        self.db = db

    def _threshold(self) -> float:
        raw = float(
            getattr(get_settings(), "attendance_face_threshold", DEFAULT_FACE_THRESHOLD)
            or DEFAULT_FACE_THRESHOLD
        )
        # 旧版手工特征阈值约 0.75~0.82；误配到 SFace 会导致同人必败
        if raw >= 0.55:
            logger.warning(
                "attendance_face_threshold=%.3f 过高（疑似旧版 DCT 配置），已回落到 SFace 默认 %.3f",
                raw,
                DEFAULT_FACE_THRESHOLD,
            )
            raw = DEFAULT_FACE_THRESHOLD
        # 防止误配过低阈值把异人放行；环境变量可调高，不可低于安全下限
        return max(MIN_FACE_THRESHOLD, min(0.50, raw))

    async def get_active_profile(self, owner_id: str, modality: str = MODALITY_FACE) -> BiometricProfile | None:
        result = await self.db.execute(
            select(BiometricProfile)
            .where(
                BiometricProfile.owner_id == owner_id,
                BiometricProfile.modality == modality,
                BiometricProfile.status == "active",
            )
            .order_by(BiometricProfile.enrolled_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def status(self, owner_id: str) -> dict:
        profile = await self.get_active_profile(owner_id)
        return {
            "enrolled": profile is not None,
            "modality": MODALITY_FACE,
            "feature_version": profile.feature_version if profile else None,
            "enrolled_at": profile.enrolled_at.isoformat() if profile and profile.enrolled_at else None,
        }

    async def _load_gallery_vector(self, profile: BiometricProfile) -> tuple[list[float], bytes]:
        """返回 (特征, 裁剪字节)。优先走进程内缓存 + 现场重提，保证与探针同一算法。

        注意：录入时 _crop_face_jpeg 已做过双眼对齐，此处不再二次对齐——
        在紧裁剪上重检眼睛易误检（鼻翼/嘴角），会把底库脸随机旋转 ±30°，
        与探针对齐结果不一致，直接拉低同人余弦。
        特征回写仅在版本不一致时执行一次（避免每次打卡重复上传）。
        """
        if not profile.object_key:
            raise ValueError("feature_stale")
        try:
            vec = list(await asyncio.to_thread(_cached_gallery_vector, profile.object_key))
        except ValueError:
            # model_missing / quality_fail 需原样上抛，不得吞成 feature_stale
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("load gallery crop failed: %s", exc)
            # 回退：读旧特征向量
            try:
                stored = await asyncio.to_thread(
                    minio_service.download_bytes, profile.feature_object_key
                )
                version, values = _parse_feature_blob(stored)
                if version == FEATURE_VERSION and values:
                    return values, b""
            except Exception:  # noqa: BLE001
                pass
            raise ValueError("feature_stale") from exc

        # 版本升级后回写新特征（每档案仅一次；失败不影响本次比对）
        if profile.feature_version != FEATURE_VERSION:
            try:
                await asyncio.to_thread(
                    minio_service.upload_bytes,
                    object_key=profile.feature_object_key,
                    data=_feature_to_bytes(vec),
                    content_type="application/json",
                )
                profile.feature_version = FEATURE_VERSION
                await self.db.flush()
            except Exception as exc:  # noqa: BLE001
                logger.warning("rewrite gallery feature failed: %s", exc)
        return vec, b""

    async def enroll(
        self, *, owner_id: str, image_bytes: bytes, modality: str = MODALITY_FACE
    ) -> tuple[BiometricProfile, list[str]]:
        """录入人脸。返回 (新档案, 待清理旧对象 key 列表)。

        旧对象删除由调用方在事务 commit 成功后经 purge_objects 执行：
        若在 commit 前删除、事务回滚，DB 中旧档案仍 active 而对象已丢，
        该用户 verify 将永远 feature_stale。
        """
        detected = await asyncio.to_thread(analyze_faces, image_bytes, mode="enroll")
        if not detected.ok or not detected.crop_bytes:
            raise ValueError(detected.reason or "quality_fail")

        try:
            vec = await asyncio.to_thread(extract_face_feature, detected.crop_bytes)
        except ValueError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("enroll feature extract failed: %s", exc)
            raise ValueError("quality_fail") from exc

        uid = str(uuid4())
        image_key = f"biometric/{owner_id}/{modality}/{uid}.jpg"
        feature_key = f"biometric/{owner_id}/{modality}/{uid}.feat.json"

        try:
            minio_service.upload_bytes(
                object_key=image_key, data=detected.crop_bytes, content_type="image/jpeg"
            )
            minio_service.upload_bytes(
                object_key=feature_key,
                data=_feature_to_bytes(vec),
                content_type="application/json",
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("enroll minio upload failed: %s", exc)
            raise ValueError("storage_fail") from exc

        # P3：不长期留存录入原图，仅保留裁剪脸 + 特征

        # 行锁：串行化同一 owner 的 active 档案切换，配合部分唯一索引防双 active
        existing = await self.db.execute(
            select(BiometricProfile)
            .where(
                BiometricProfile.owner_id == owner_id,
                BiometricProfile.modality == modality,
                BiometricProfile.status == "active",
            )
            .with_for_update()
        )
        old_rows = list(existing.scalars().all())
        stale_keys: list[str] = []
        for row in old_rows:
            row.status = "inactive"
            for key in (
                row.object_key,
                row.feature_object_key,
                (row.object_key or "").replace(".jpg", ".raw.jpg") if row.object_key else "",
            ):
                if key:
                    stale_keys.append(key)

        profile = BiometricProfile(
            id=uid,
            owner_id=owner_id,
            modality=modality,
            object_key=image_key,
            feature_object_key=feature_key,
            feature_version=FEATURE_VERSION,
            status="active",
        )
        self.db.add(profile)
        await self.db.flush()

        # P3 隐私：旧对象由调用方 commit 成功后经 purge_objects 删除
        return profile, stale_keys

    async def purge_objects(self, keys: list[str]) -> None:
        """删除旧档案对象。必须在业务事务 commit 成功后调用（见 enroll 注释）。"""
        for key in keys or []:
            if not key:
                continue
            try:
                await asyncio.to_thread(minio_service.delete_object, key)
            except Exception as exc:  # noqa: BLE001
                logger.warning("cleanup old biometric object failed key=%s err=%s", key, exc)

    async def verify(
        self,
        *,
        owner_id: str,
        image_bytes: bytes,
        modality: str = MODALITY_FACE,
        store_probe: bool = True,
    ) -> VerifyResult:
        threshold = self._threshold()
        detected = await asyncio.to_thread(analyze_faces, image_bytes, mode="verify")
        face_count = len(detected.faces or [])
        if not detected.ok or not detected.crop_bytes:
            return VerifyResult(
                False,
                0.0,
                threshold,
                reason=detected.reason or "quality_fail",
                face_count=face_count,
            )

        profile = await self.get_active_profile(owner_id, modality=modality)
        if not profile:
            return VerifyResult(False, 0.0, threshold, reason="not_enrolled", face_count=face_count)

        try:
            base_vec, _gallery_crop = await self._load_gallery_vector(profile)
        except ValueError as exc:
            reason = str(exc) or "face_mismatch"
            if reason not in {"face_mismatch", "quality_fail", "feature_stale", "model_missing"}:
                reason = "face_mismatch"
            logger.warning("verify gallery load failed: %s", exc)
            return VerifyResult(False, 0.0, threshold, reason=reason, face_count=face_count)
        except Exception as exc:  # noqa: BLE001
            logger.warning("verify unexpected gallery error: %s", exc)
            return VerifyResult(False, 0.0, threshold, reason="face_mismatch", face_count=face_count)

        try:
            feat_score, probe_vec = await asyncio.to_thread(
                best_probe_score, base_vec, detected.crop_bytes
            )
        except ValueError as exc:
            reason = str(exc) or "quality_fail"
            if reason not in {"quality_fail", "model_missing"}:
                reason = "face_mismatch"
            return VerifyResult(False, 0.0, threshold, reason=reason, face_count=face_count)
        except Exception as exc:  # noqa: BLE001
            logger.warning("verify probe feature failed: %s", exc)
            return VerifyResult(False, 0.0, threshold, reason="face_mismatch", face_count=face_count)

        if len(base_vec) != len(probe_vec):
            return VerifyResult(False, 0.0, threshold, reason="feature_stale", face_count=face_count)

        matched = decide_face_match(
            feat_score,
            feat_score,
            feat_thr=threshold,
            pixel_thr=DEFAULT_PIXEL_THRESHOLD,
        )
        logger.info(
            "face verify owner=%s sface_cos=%.4f thr=%.4f matched=%s faces=%s",
            owner_id,
            feat_score,
            threshold,
            matched,
            face_count,
        )

        # P3：仅成功比对时保留探针裁剪；失败不落 MinIO，降低生物数据堆积
        face_key = ""
        if store_probe and matched:
            face_key = f"biometric/{owner_id}/probe/{uuid4()}.jpg"
            try:
                await asyncio.to_thread(
                    minio_service.upload_bytes,
                    object_key=face_key,
                    data=detected.crop_bytes,
                    content_type="image/jpeg",
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("store probe failed: %s", exc)
                face_key = ""

        if not matched:
            return VerifyResult(
                False,
                feat_score,
                threshold,
                reason="face_mismatch",
                face_object_key="",
                face_count=face_count,
            )
        return VerifyResult(
            True,
            feat_score,
            threshold,
            reason="",
            face_object_key=face_key,
            face_count=face_count,
        )
