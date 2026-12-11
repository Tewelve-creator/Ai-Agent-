"""文件解析：按扩展名提取文本内容（Python 负责确定性解析，LLM 只负责理解）。

支持类型：
- 文本类：txt / md / csv / json
- Word：docx（python-docx）
- Excel：xlsx（openpyxl，单元格扁平化）
- PPT：pptx（python-pptx，逐页提取）
- PDF：pdf（pymupdf）

原则：文件本体 → MinIO；解析出的文本只用于 LLM 上下文，不落库大文件。

安全修复（M-05）：在 zip 类解析器（docx/xlsx/pptx）增加解压体积上限，
防止恶意小文件解压后撑爆内存（Zip 炸弹）。
"""

import io
import zipfile
from pathlib import Path

from app.services.minio_service import download_bytes

# 单文件提取文本上限（防止超长 token 拖慢响应）
MAX_EXTRACT_CHARS = 8000
# M-05：解压后总字节数上限（100MB），超过即拒绝
MAX_DECOMPRESSED_BYTES = 100 * 1024 * 1024


class DocumentParseError(Exception):
    """文件解析失败。"""


def _check_zip_bomb(data: bytes) -> None:
    """检测 zip 类载荷（docx/xlsx/pptx 本质是 zip）的解压后体积，防止 Zip 炸弹。"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            total = sum(info.file_size for info in zf.infolist())
            # 单文件解压后超过 50MB 或总和超过 100MB 直接拒绝
            if any(info.file_size > 50 * 1024 * 1024 for info in zf.infolist()):
                raise DocumentParseError("单文件解压后体积过大，疑似 Zip 炸弹")
            if total > MAX_DECOMPRESSED_BYTES:
                raise DocumentParseError(
                    f"解压后总体积超限（{total // 1024 // 1024}MB > {MAX_DECOMPRESSED_BYTES // 1024 // 1024}MB）"
                )
    except zipfile.BadZipFile:
        # 非 zip 容器（如老式 .doc 二进制），跳过炸弹检测
        pass


def _clip(text: str) -> str:
    return text.strip()[:MAX_EXTRACT_CHARS]


def _parse_txt(data: bytes) -> str:
    for encoding in ("utf-8", "gb18030"):
        try:
            return _clip(data.decode(encoding))
        except (UnicodeDecodeError, LookupError):
            continue
    raise DocumentParseError("文本编码无法识别")


def _parse_docx(data: bytes) -> str:
    import io

    from docx import Document

    _check_zip_bomb(data)  # M-05：防止 Zip 炸弹
    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise DocumentParseError(f"docx 解析失败: {exc}") from exc
    parts: list[str] = []
    for para in doc.paragraphs:
        if para.text.strip():
            parts.append(para.text.strip())
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            parts.append(" | ".join(cells))
    return _clip("\n".join(parts))


def _parse_xlsx(data: bytes) -> str:
    import io

    from openpyxl import load_workbook

    _check_zip_bomb(data)  # M-05：防止 Zip 炸弹
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise DocumentParseError(f"xlsx 解析失败: {exc}") from exc
    parts: list[str] = []
    for sheet in wb.worksheets:
        parts.append(f"【工作表：{sheet.title}】")
        for i, row in enumerate(sheet.iter_rows(values_only=True)):
            if i >= 200:  # 只取前 200 行，防止超大表格
                parts.append("（表格行数过多，已截断）")
                break
            values = [str(v) if v is not None else "" for v in row]
            if any(values):
                parts.append(" | ".join(values))
    wb.close()
    return _clip("\n".join(parts))


def _parse_pptx(data: bytes) -> str:
    import io

    from pptx import Presentation

    _check_zip_bomb(data)  # M-05：防止 Zip 炸弹
    try:
        prs = Presentation(io.BytesIO(data))
    except Exception as exc:
        raise DocumentParseError(f"pptx 解析失败: {exc}") from exc
    parts: list[str] = []
    for idx, slide in enumerate(prs.slides, start=1):
        texts: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                t = shape.text_frame.text.strip()
                if t:
                    texts.append(t)
        if texts:
            parts.append(f"【第 {idx} 页】" + " ".join(texts))
    return _clip("\n".join(parts))


def _parse_pdf(data: bytes) -> str:
    import pymupdf

    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise DocumentParseError(f"pdf 解析失败: {exc}") from exc
    parts: list[str] = []
    for page in doc:
        parts.append(page.get_text("text"))
    doc.close()
    return _clip("\n".join(parts))


def _parse_image(data: bytes) -> str:
    return _clip("【图片文件】当前阶段不支持图片 OCR，请结合文件名与上下文理解意图。")


def _parse_audio(data: bytes) -> str:
    size_kb = max(1, len(data) // 1024) if data else 0
    return _clip(
        f"【音频文件】约 {size_kb} KB。"
        "当前「分析文档」不会转写音频内容；本附件仅可作为文件名与指令上下文参考。"
    )


_PARSERS: dict[str, callable] = {
    ".txt": _parse_txt,
    ".md": _parse_txt,
    ".csv": _parse_txt,
    ".json": _parse_txt,
    ".doc": lambda d: _parse_txt(d),  # 老式 .doc 按二进制文本尽力提取
    ".docx": _parse_docx,
    ".xls": lambda d: _parse_txt(d),
    ".xlsx": _parse_xlsx,
    ".ppt": lambda d: _parse_txt(d),
    ".pptx": _parse_pptx,
    ".pdf": _parse_pdf,
    ".png": _parse_image,
    ".jpg": _parse_image,
    ".jpeg": _parse_image,
    ".gif": _parse_image,
    ".webp": _parse_image,
    ".svg": _parse_image,
    ".mp3": _parse_audio,
    ".wav": _parse_audio,
    ".m4a": _parse_audio,
    ".aac": _parse_audio,
    ".flac": _parse_audio,
    ".ogg": _parse_audio,
    ".opus": _parse_audio,
    ".amr": _parse_audio,
    ".wma": _parse_audio,
    ".webm": _parse_audio,
}


def extract_text(filename: str, data: bytes) -> str:
    """按扩展名提取文本内容。不支持的扩展名返回占位说明。"""
    ext = Path(filename).suffix.lower()
    parser = _PARSERS.get(ext)
    if parser is None:
        return f"【{filename}】暂不支持解析该文件类型，仅提供文件名与大小。"
    try:
        return parser(data)
    except DocumentParseError:
        raise
    except Exception as exc:
        raise DocumentParseError(f"{filename} 解析异常: {exc}") from exc


def extract_text_from_storage(filename: str, object_key: str) -> str:
    """从 MinIO 下载并按扩展名提取文本（同步；解析为 CPU 密集，建议调用方放线程池）。"""
    data = download_bytes(object_key)
    return extract_text(filename, data)