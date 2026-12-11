import re
import uuid
from datetime import datetime
from pathlib import Path

from docx import Document
from docx.shared import Pt, RGBColor
from docx.enum.text import WD_PARAGRAPH_ALIGNMENT

from app.services import llm_service, minio_service


def _parse_markdown_to_docx(content: str, doc: Document) -> None:
    """将 Markdown 格式内容解析为 docx 段落"""
    lines = content.split("\n")
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue

        # 标题
        if stripped.startswith("## "):
            p = doc.add_heading(stripped[3:], level=2)
        elif stripped.startswith("### "):
            p = doc.add_heading(stripped[4:], level=3)
        elif stripped.startswith("# "):
            p = doc.add_heading(stripped[2:], level=1)
        # 有序列表
        elif re.match(r"^\d+\.\s", stripped):
            text = re.sub(r"^\d+\.\s", "", stripped)
            p = doc.add_paragraph(text, style="List Number")
        # 无序列表
        elif stripped.startswith("- ") or stripped.startswith("* "):
            text = stripped[2:]
            p = doc.add_paragraph(text, style="List Bullet")
        # 加粗文本
        elif stripped.startswith("**") and stripped.endswith("**"):
            p = doc.add_paragraph()
            run = p.add_run(stripped[2:-2])
            run.bold = True
        # 普通段落
        else:
            # 处理行内加粗
            p = doc.add_paragraph()
            parts = re.split(r"(\*\*.*?\*\*)", stripped)
            for part in parts:
                if part.startswith("**") and part.endswith("**"):
                    run = p.add_run(part[2:-2])
                    run.bold = True
                else:
                    p.add_run(part)


def build_docx_from_content(title: str, content: str) -> Path:
    """将 AI 生成的 Markdown 内容转换为 Word 文档"""
    output_dir = Path("generated")
    output_dir.mkdir(parents=True, exist_ok=True)
    file_id = str(uuid.uuid4())[:8]
    filename = f"docx_{file_id}.docx"
    output = output_dir / filename

    doc = Document()

    # 设置默认字体
    style = doc.styles["Normal"]
    font = style.font
    font.name = "微软雅黑"
    font.size = Pt(11)

    # 添加标题
    doc.add_heading(title, level=1)

    # 添加生成时间
    p = doc.add_paragraph()
    p.alignment = WD_PARAGRAPH_ALIGNMENT.RIGHT
    run = p.add_run(f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M')}")
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(0x99, 0x99, 0x99)

    # 解析内容
    _parse_markdown_to_docx(content, doc)

    doc.save(output)
    return output


def upload_docx_artifact(path: Path) -> dict:
    """上传 docx 到 MinIO 并返回元数据"""
    data = path.read_bytes()
    size = len(data)
    object_key = f"docx/{path.name}"
    minio_service.upload_bytes(
        object_key=object_key,
        data=data,
        content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    )
    return {
        "name": path.name,
        "size": size,
        "url": f"/api/v1/assistant/docx/download/{path.name}",
        "object_key": object_key,
    }


def generate_docx_from_ai(title: str, content: str) -> dict:
    """从 AI 生成的内容创建 docx 并上传"""
    path = build_docx_from_content(title, content)
    artifact = upload_docx_artifact(path)
    return artifact
