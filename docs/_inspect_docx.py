# -*- coding: utf-8 -*-
import json
from pathlib import Path
from zipfile import ZipFile
import xml.etree.ElementTree as ET

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"

docx = Path(r"C:\Users\dell\Desktop\文字文稿1.docx")
extract = Path(r"c:\Users\dell\Desktop\Ai office\aioffice-system\docs\_docx_extract")
extract.mkdir(parents=True, exist_ok=True)

with ZipFile(docx) as z:
    for name in z.namelist():
        if name.startswith("word/media/") and not name.endswith("/"):
            dest = extract / Path(name).name
            dest.write_bytes(z.read(name))

    rels = ET.fromstring(z.read("word/_rels/document.xml.rels"))
    rel_map = {rel.get("Id"): rel.get("Target") for rel in rels if rel.get("Id")}

    root = ET.fromstring(z.read("word/document.xml"))
    body = root.find(f"{W}body")
    blocks = []
    for child in body:
        tag = child.tag.split("}")[-1]
        if tag == "p":
            texts = [t.text or "" for t in child.iter(f"{W}t")]
            line = "".join(texts).strip()
            imgs = []
            for blip in child.iter(f"{A}blip"):
                rid = blip.get(f"{R}embed")
                if rid and rid in rel_map:
                    target = rel_map[rid].replace("media/", "")
                    imgs.append(target)
            if line or imgs:
                blocks.append({"kind": "image" if imgs and not line else "text" if line and not imgs else "mixed", "text": line, "images": imgs})
        elif tag == "tbl":
            rows = []
            for tr in child.iter(f"{W}tr"):
                cells = []
                for tc in tr.findall(f"{W}tc"):
                    cells.append("".join(t.text or "" for t in tc.iter(f"{W}t")).strip())
                if any(cells):
                    rows.append(cells)
            if rows:
                blocks.append({"kind": "table", "rows": rows})

out = extract / "blocks.json"
out.write_text(json.dumps(blocks, ensure_ascii=False, indent=2), encoding="utf-8")
print("blocks", len(blocks), "->", out)
