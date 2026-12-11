"""一次性脚本：创建随机美容主题知识库并上传示例文档。"""
from __future__ import annotations

import random
import sys
from pathlib import Path

import httpx

BASE = "http://127.0.0.1:8000/api/v1/rag"

KB_NAMES = [
    "星悦焕颜美容智库",
    "花语肌肤护理百科",
    "臻美沙龙运营手册",
    "轻医美常见问题库",
    "四季护肤方案集",
]

KB_CATEGORIES = ["美容护肤", "轻医美", "门店运营", "客户FAQ", "产品说明"]

DOC_TEMPLATES = [
    (
        "基础护肤流程.txt",
        """一、清洁
建议使用氨基酸洁面，水温 32-35℃，早晚各一次。油性肌肤可晚间使用温和二次清洁。

二、保湿
洁面后 3 分钟内涂抹保湿水，再使用精华与乳液/面霜锁水。

三、防晒
日间务必使用 SPF30+ 广谱防晒，每 2-3 小时补涂一次，阴天亦不可省略。

四、注意事项
刷酸、光电类项目后 7 天内避免高温桑拿与剧烈运动，加强物理防晒。""",
    ),
    (
        "热门成分说明.txt",
        """烟酰胺：改善暗沉、控油，建议从 2% 浓度建立耐受。
透明质酸：强效补水，适合干敏肌叠加使用。
视黄醇：抗老明星成分，需夜间使用并严格防晒。
水杨酸：脂溶性酸类，适合闭口粉刺，每周 1-2 次为宜。
胜肽：促进胶原，适合熟龄肌抗老护理。""",
    ),
    (
        "门店项目价目参考.txt",
        """小气泡深层清洁：198 元/次，会员 168 元
水光补水护理：398 元/次，疗程 3 次 998 元
光子嫩肤（全脸）：880 元/次，新客体验 699 元
超声炮紧致提升：2980 元/次，需面诊评估
美甲单色+护理：88 元起，款式另计

以上价格含基础咨询，具体以到店皮肤检测为准。活动价不可与其他优惠叠加。""",
    ),
    (
        "术后护理FAQ.txt",
        """Q：做完水光针可以化妆吗？
A：建议 24 小时内避免彩妆，72 小时内使用医用修复面膜。

Q：光子嫩肤后为什么会反黑？
A：多为暂时性色沉，严格防晒 2-4 周通常可缓解，请按医嘱复诊。

Q：敏感肌可以做项目吗？
A：需先进行皮肤屏障评估，急性期以修复为主，稳定后再考虑轻医美。

Q：家用射频仪与院线有何区别？
A：家用能量较低，适合日常维护；院线设备参数更高，需专业人员操作。""",
    ),
    (
        "季节护肤建议.txt",
        """春季：防花粉过敏，精简护肤步骤，加强屏障修复。
夏季：控油清爽，选择凝胶质地防晒，注意晒后舒缓。
秋季：换季易干燥脱屑，增加保湿油分，减少去角质频率。
冬季：使用更滋润面霜，室内加湿，避免过热洗澡损伤皮脂膜。

各季节均可搭配 1 次专业皮肤检测，调整护理方案。""",
    ),
]


def main() -> int:
    suffix = random.randint(1000, 9999)
    name = f"{random.choice(KB_NAMES)}·{suffix}"
    category = random.choice(KB_CATEGORIES)
    description = random.choice(
        [
            "自动生成的美容行业知识库，含护肤流程、成分说明与门店FAQ。",
            "用于 RAG 检索测试的随机美容主题文档集合。",
            "涵盖基础护理、轻医美与价目参考的示例知识库。",
        ]
    )

    with httpx.Client(timeout=120.0) as client:
        r = client.post(
            f"{BASE}/knowledge-bases",
            json={"name": name, "description": description, "category": category},
        )
        r.raise_for_status()
        kb = r.json()["data"]
        kb_id = kb["id"]
        print(f"Created KB: {name} ({kb_id})")

        picked = random.sample(DOC_TEMPLATES, k=random.randint(3, len(DOC_TEMPLATES)))
        for filename, content in picked:
            files = {"file": (filename, content.encode("utf-8"), "text/plain")}
            ur = client.post(f"{BASE}/knowledge-bases/{kb_id}/documents", files=files)
            ur.raise_for_status()
            doc = ur.json()["data"]
            print(f"  Uploaded: {filename} -> {doc['id']} ({doc['chunk_count']} chunks, {doc['status']})")

        sr = client.post(
            f"{BASE}/search",
            json={
                "question": random.choice(["水光针术后护理", "门店项目价格", "烟酰胺怎么用", "夏季防晒"]),
                "knowledge_base_id": kb_id,
                "top_k": 3,
            },
        )
        sr.raise_for_status()
        hits = sr.json()["data"]["items"]
        print(f"Sample search hits: {len(hits)}")
        for h in hits[:2]:
            print(f"  - [{h['score']}] {h['filename']}: {h['snippet'][:60]}...")

    print("\nDone. Refresh RAG page to see the new knowledge base.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
