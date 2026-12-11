# -*- coding: utf-8 -*-
"""生成工作流 / 多 Agent 模块演示测试文件包。运行：python generate_demo_files.py"""
from __future__ import annotations

import json
import zipfile
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import format_datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
EMAILS = ROOT / "01-邮件-eml"
RAG_PRICING = ROOT / "02-知识库-报价-pricing"
RAG_POLICY = ROOT / "02-知识库-制度-policy"
RAG_DEFAULT = ROOT / "02-知识库-通用-default"
EXCEL_DIR = ROOT / "03-Excel表格"


def write_eml(path: Path, *, subject: str, from_addr: str, to_addr: str, body: str) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = to_addr
    msg["Date"] = format_datetime(datetime.now(timezone.utc))
    msg.set_content(body.strip(), charset="utf-8")
    path.write_bytes(msg.as_bytes())


def main() -> None:
    for d in (EMAILS, RAG_PRICING, RAG_POLICY, RAG_DEFAULT, EXCEL_DIR):
        d.mkdir(parents=True, exist_ok=True)

    # ── 邮件 .eml ──
    write_eml(
        EMAILS / "01-询价-标准版30席.eml",
        subject="【询价】标准版30席报价与交付周期咨询",
        from_addr="采购部 李婷 <liting@xinghe-tech.com>",
        to_addr="sales@your-company.com",
        body="""王经理您好，

我司计划采购 AI 办公系统标准版约 30 个席位，想确认：
1）当前标准版按席位年费报价及 30 席折扣；
2）合同签署后交付开通周期；
3）华东区域是否有足够实施与培训资源支持本月内上线。

请回复正式报价单与可承诺的交付时间。谢谢！

顺祝商祺
深圳星河科技有限公司
采购部 李婷""",
    )

    write_eml(
        EMAILS / "02-UAT上线准入确认.eml",
        subject="智办Agent平台《V1.2 UAT测试清单》缺陷修复与上线准入确认，请签字",
        from_addr="测试经理 陈敏 <chenmin@huaxin-tech.com>",
        to_addr="xuhongzhuo@your-company.com",
        body="""徐宏卓、张博洋、周生栋、王瑞、梁孟帅，各位好：

V1.2 版本 UAT 测试已进行两轮，请确认以下事项：
1）邮件 Agent、日程 Agent、OA 协同增强相关 P0/P1 缺陷是否已全部关闭；
2）工作流人工审核暂停/恢复/幂等续跑是否验证通过；
3）RAG 在制度/FAQ 知识库抽样 20 问命中率是否 ≥ 80%；
4）是否同意按 2026-08-28 22:00–24:00 维护窗口上线。

请在 UAT 清单上签字并回复本邮件。若需调整上线窗口，请说明期望时间。

谢谢！
陈敏
测试管理部""",
    )

    write_eml(
        EMAILS / "03-通用客户咨询.eml",
        subject="咨询：AI 办公系统是否支持多 Agent 协同？",
        from_addr="IT 负责人 王磊 <wanglei@example.com>",
        to_addr="support@your-company.com",
        body="""您好，

我司正在评估 AI 办公系统，想了解：
1）标准版是否包含工作流画布与多 Agent 协同？
2）是否支持对接企业微信 / 钉钉？
3）知识库是否支持私有化部署？

请提供简要说明或安排产品演示。谢谢！

王磊
某某科技 IT 部""",
    )

    write_eml(
        EMAILS / "04-产品报价FAQ咨询.eml",
        subject="Re: 标准版年费与30席折扣咨询",
        from_addr="财务 赵静 <zhaojing@client.com>",
        to_addr="sales@your-company.com",
        body="""销售同事好，

上次电话沟通后，我们还需要书面确认：
- 标准版 1280 元/席/年是否含 RAG 知识库？
- 30 席 88 折后年费是否约 33792 元？
- 合同签署后几个工作日可以开通？
- 报价有效期多久？

请按 FAQ 口径回复正式邮件。谢谢！""",
    )

    # ── RAG 知识库文档 ──
    (RAG_PRICING / "标准版席位年费报价.txt").write_text(
        """AI Agent 智能办公系统 · 标准版席位报价（2026）

标准版单价：1,280 元 / 席位 / 年；最少 5 席。
30 席及以上适用 88 折，参考年费约 33,792 元 / 年。
包含：邮件 Agent、日程、OA、工作流、RAG 知识库（单库 5GB）。
合同签署后 5～10 个工作日开通租户；报价 30 日内有效。""",
        encoding="utf-8",
    )
    (RAG_PRICING / "交付与服务条款.txt").write_text(
        """交付与服务条款（摘录）

1. 标准版含远程实施培训 2 次，每次 2 小时。
2. 华东区域为优先交付区域，但具体排期以商务确认为准。
3. 客户承诺的「本月内上线」需结合实施资源与客户材料准备情况评估。""",
        encoding="utf-8",
    )
    (RAG_PRICING / "报价邮件回复话术.txt").write_text(
        """报价咨询回复要点

对客户询问「标准版年费」「30 席折扣」时，应明确：
1. 标准版单价 1280 元/席/年
2. 30 席适用 88 折，年费约 33792 元
3. 含远程培训，交付 5～10 工作日
4. 报价 30 天有效，正式以合同为准""",
        encoding="utf-8",
    )

    (RAG_POLICY / "V1.2_UAT测试清单.txt").write_text(
        """智办Agent平台 V1.2 UAT测试清单

发布目标：2026年8月28日前完成 V1.2 上线。
核心路径：邮件入库→理解→回复草稿→人工审核→归档。
工作流人工审核节点暂停/恢复/幂等续跑验证通过。
RAG 检索在制度/FAQ 知识库命中率 ≥ 80%（抽样 20 问）。""",
        encoding="utf-8",
    )
    (RAG_POLICY / "上线准入标准.txt").write_text(
        """上线准入标准（制度摘要）

P0/P1 缺陷必须全部关闭。
核心路径全流程至少 3 次成功。
计划上线日：2026-08-28 22:00–24:00。
四方签字（产品/研发/测试/运维）后方可提交变更单。""",
        encoding="utf-8",
    )
    (RAG_POLICY / "对外回复合规要求.txt").write_text(
        """对外回复合规要求

涉及上线时间、缺陷状态、合同承诺的对外邮件：
1. 必须经人工审核后再发送，禁止自动外发。
2. 不得承诺未在 UAT 清单签字确认的功能。
3. 驳回时需填写驳回原因并归档留痕。""",
        encoding="utf-8",
    )

    (RAG_DEFAULT / "产品FAQ-通用.txt").write_text(
        """AI 办公系统通用 FAQ

Q：是否支持多 Agent 协同？
A：标准版含工作流画布；多 Agent 协同为高级编排能力，详见商务方案。

Q：是否支持企业微信/钉钉？
A：标准版提供 API 对接指引；深度集成需企业版。

Q：知识库是否支持私有化？
A：标准版 SaaS 部署；私有化见企业版报价。""",
        encoding="utf-8",
    )

    # ── Excel ──
    df_inquiry = pd.DataFrame(
        {
            "区域": ["华东", "华南", "华北", "西南", "华东"],
            "产品": ["标准版", "专业版", "标准版", "专业版", "企业版"],
            "销售额": [128000, 256000, 98000, 186000, 420000],
            "可售库存_席": [18, 42, 25, 30, 12],
            "本月已签约_席": [12, 8, 6, 5, 3],
            "月份": ["2026-08"] * 5,
        }
    )
    df_inquiry.to_excel(EXCEL_DIR / "销售库存_202608_询价演示.xlsx", index=False, sheet_name="销售与库存")

    df_sales = pd.DataFrame(
        {
            "月份": ["2026-05", "2026-06", "2026-07", "2026-08"],
            "华东_标准版": [45, 52, 48, 60],
            "华南_专业版": [30, 28, 35, 40],
            "华北_标准版": [22, 25, 20, 28],
            "合计签约_席": [97, 105, 103, 128],
        }
    )
    df_sales.to_excel(EXCEL_DIR / "区域销售签约统计_2026Q3.xlsx", index=False, sheet_name="区域业绩")

    manifest = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "modules": ["workflow", "multi-agent"],
        "files": {
            "emails": [p.name for p in sorted(EMAILS.glob("*.eml"))],
            "rag_pricing": [p.name for p in sorted(RAG_PRICING.glob("*.txt"))],
            "rag_policy": [p.name for p in sorted(RAG_POLICY.glob("*.txt"))],
            "rag_default": [p.name for p in sorted(RAG_DEFAULT.glob("*.txt"))],
            "excel": [p.name for p in sorted(EXCEL_DIR.glob("*.xlsx"))],
        },
    }
    (ROOT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    zip_path = ROOT.parent / "demo-data-工作流与多Agent测试包.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for fp in ROOT.rglob("*"):
            if fp.is_file() and fp.name != "generate_demo_files.py":
                zf.write(fp, arcname=str(fp.relative_to(ROOT.parent)))

    desktop_zip = Path.home() / "Desktop" / "demo-data-工作流与多Agent测试包.zip"
    desktop_zip.write_bytes(zip_path.read_bytes())

    print(f"Generated: {ROOT}")
    print(f"Zip: {zip_path}")
    print(f"Desktop: {desktop_zip}")


if __name__ == "__main__":
    main()
