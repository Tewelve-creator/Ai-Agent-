"""生成物目录安全路径解析。"""

import re
from pathlib import Path

# 固定到 backend/，避免 uvicorn 工作目录不同导致 generated/ 读写不一致
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
GENERATED_DIR = _BACKEND_ROOT / "generated"
# 仅允许 uuid 风格或 ppt_/docx_/img_ 前缀的安全文件名
SAFE_ARTIFACT_NAME = re.compile(
    r"^(?:(?:ppt)_[a-f0-9-]{8,36}\.pptx|(?:docx)_[a-f0-9-]{8,36}\.docx|(?:img)_[a-f0-9-]{8,36}\.(?:png|jpg|jpeg|webp|gif))$",
    re.I,
)
# H-07：注入 LLM 前净化文件名（去路径分隔/控制字符、限长）
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


def sanitize_filename(name: str, max_len: int = 120) -> str:
    """净化用户提供的文件名：取末段、去控制字符、限长；结果仅用于展示/注入，非路径拼接。"""
    if not name:
        return "unnamed"
    base = str(name).replace("\\", "/").split("/")[-1]
    cleaned = _CONTROL_CHARS.sub("", base).strip()
    cleaned = cleaned[:max_len].strip()
    return cleaned or "unnamed"


def ensure_generated_dir() -> Path:
    GENERATED_DIR.mkdir(parents=True, exist_ok=True)
    return GENERATED_DIR.resolve()


def safe_generated_path(filename: str) -> Path:
    """解析并校验 generated/ 下的产物路径，防止目录穿越与符号链接逃逸。"""
    name = (filename or "").strip().replace("\\", "/").split("/")[-1]
    if not name or ".." in name or not SAFE_ARTIFACT_NAME.match(name):
        raise FileNotFoundError("invalid artifact name")
    base = ensure_generated_dir()
    path = (base / name).resolve()
    if not path.is_relative_to(base):
        raise FileNotFoundError("path outside generated dir")
    if not path.is_file():
        raise FileNotFoundError("artifact missing")
    return path
