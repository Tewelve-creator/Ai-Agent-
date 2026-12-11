"""Intent Recognition（意图识别）。

三级识别策略：
1. 规则快速路径 —— 关键词/正则命中直接返回，省一次 LLM 调用（低延迟、零成本）
2. LLM 语义识别 —— 处理复杂/隐含意图（"帮我把刚才的会议内容整理一下" → summary）
3. 降级兜底 —— JSON 解析失败或 LLM 异常时回退 chat_tool，保证可用性

识别结果统一为 IntentResult，供 Orchestrator 路由到对应 Tool。
"""

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from app.core.config import settings
from app.services import llm_service

logger = logging.getLogger(__name__)

TOOL_NAMES = (
    "chat_tool",
    "summary_tool",
    "translate_tool",
    "ppt_tool",
    "document_tool",
    "image_gen_tool",
    "rag_tool",
    "browser_tool",
    "excel_tool",
    "attendance_tool",
    "agent_router_tool",
)


class IntentType(str, Enum):
    """意图枚举：与 Tool 一一对应，保证路由映射。"""

    CHAT = "chat_tool"
    SUMMARY = "summary_tool"
    TRANSLATE = "translate_tool"
    PPT = "ppt_tool"
    DOCUMENT = "document_tool"
    IMAGE_GEN = "image_gen_tool"
    RAG = "rag_tool"
    BROWSER = "browser_tool"
    EXCEL = "excel_tool"
    ATTENDANCE = "attendance_tool"
    AGENT_ROUTER = "agent_router_tool"

@dataclass
class IntentResult:
    intent: IntentType
    params: dict[str, Any] = field(default_factory=dict)
    source: str = "llm"  # rule | llm | fallback

    @property
    def tool_name(self) -> str:
        return self.intent.value


INTENT_SYSTEM = (
    "你是任务意图识别器。根据用户最新消息与历史上下文，判断用户意图，"
    "只输出JSON，禁止Markdown、禁止解释。格式："
    '{"intent":"chat_tool|summary_tool|translate_tool|ppt_tool|document_tool|image_gen_tool|rag_tool|browser_tool|excel_tool|attendance_tool|agent_router_tool","params":{...}}\n'
    "规则：\n"
    "- 总结会议纪要、总结长文本、提炼要点 → intent=summary_tool，params.text=待总结内容\n"
    "- 翻译、润色、多语种互译 → intent=translate_tool，params.text=待翻译内容，params.target_lang=目标语言（未指定时默认中文）\n"
    "- 生成PPT、制作幻灯片、PPT大纲、做成PPT → intent=ppt_tool，params.title=PPT主题，params.pages=页数（默认8），"
    "params.style=文案风格（默认科技蓝），params.reference_text=参考资料（若有）\n"
    "- 用户同时要求「分析/理解文件」且「做PPT/幻灯片」→ 优先 intent=ppt_tool（不要只走 document_tool），"
    "params.title=主题，params.reference_text=可引用文件要点（若上下文有）\n"
    "- 上文刚完成 Excel/数据分析，用户说「做成PPT/生成PPT/出幻灯片」→ intent=ppt_tool，"
    "params.reference_text=可引用上文分析要点\n"
    "- 画图、生成图片、文生图、图生图、改图、出一张图、插画、海报、配图（非PPT）→ intent=image_gen_tool，"
    "params.prompt=生图描述（用户原文）\n"
    "- 用户上传了图片并要求改成/改为某人某物、加文字/配文、风格迁移 → intent=image_gen_tool，"
    "params.prompt=用户原文（禁止走 chat_tool 并禁止编造 img_ 文件名）\n"
    "- 仅分析/理解用户上传的文档、文件、PDF、Word（且未要求做PPT/生图）→ intent=document_tool，params.file_ids=文件ID列表\n"
    "- 企业知识库问答：查询制度、政策、公司资料 → intent=rag_tool，params.question=问题，params.knowledge_base_id=知识库ID（可选）\n"
    "- 需要上网搜索、查公开新闻/资料、浏览器检索 → intent=browser_tool，params.query=检索词\n"
    "- 分析 Excel/表格数据 → intent=excel_tool，params.file_ids=已上传文件ID列表\n"
    "- 考勤/打卡/签到签退/迟到早退/工时/本月考勤/补卡/出勤洞察/团队出勤/为什么打卡失败 → intent=attendance_tool，"
    "params.question=用户原话；权限硬约束：员工仅本人，部门经理可团队今日/本月，HR与管理员可可见范围全员；"
    "勿与 OA 审批/请假混淆；查「考勤制度」仍走 rag_tool；补卡仅引导不自动创建\n"
    "- 复杂综合任务、需要任务拆解与多 Agent 协同 → intent=agent_router_tool，params.task=任务描述\n"
    "- 写周报、问答、写作等 → intent=chat_tool\n"
    "直接输出JSON结果。"
)

_PAGES_RE = re.compile(r"(\d{1,2})\s*页")


def _parse_pages(text: str) -> int:
    m = _PAGES_RE.search(text)
    if m:
        return max(1, min(int(m.group(1)), 30))
    return 8


# 用户未点名目标语言时默认中文；优先识别「译成/翻译成 …」等明确指向
_EXPLICIT_TARGET_RE = re.compile(
    r"(?:翻译成|译成|翻成|译为|翻译为|转成|转为|用)\s*"
    r"(英文|英语|English|日文|日语|Japanese|韩文|韩语|朝鲜语|Korean|"
    r"法文|法语|French|德文|德语|German|西班牙文|西班牙语|Spanish|"
    r"俄文|俄语|Russian|葡萄牙文|葡萄牙语|Portuguese|中文|汉语|普通话|Chinese)",
    re.I,
)
_TARGET_LANG_ALIASES: dict[str, str] = {
    "英文": "英语",
    "英语": "英语",
    "english": "英语",
    "日文": "日语",
    "日语": "日语",
    "japanese": "日语",
    "韩文": "韩语",
    "韩语": "韩语",
    "朝鲜语": "韩语",
    "korean": "韩语",
    "法文": "法语",
    "法语": "法语",
    "french": "法语",
    "德文": "德语",
    "德语": "德语",
    "german": "德语",
    "西班牙文": "西班牙语",
    "西班牙语": "西班牙语",
    "spanish": "西班牙语",
    "俄文": "俄语",
    "俄语": "俄语",
    "russian": "俄语",
    "葡萄牙文": "葡萄牙语",
    "葡萄牙语": "葡萄牙语",
    "portuguese": "葡萄牙语",
    "中文": "中文",
    "汉语": "中文",
    "普通话": "中文",
    "chinese": "中文",
}
_ENGLISH_HOWTO_RE = re.compile(r"(英文怎么说|用英语|用英文|英语怎么说)", re.I)


def _infer_target_lang(text: str) -> str:
    """从用户话术推断翻译目标语言；未指定时默认中文。"""
    raw = text or ""
    m = _EXPLICIT_TARGET_RE.search(raw)
    if m:
        return _TARGET_LANG_ALIASES.get(m.group(1).lower(), m.group(1))
    if _ENGLISH_HOWTO_RE.search(raw):
        return "英语"
    return "中文"


# 规则快速路径：(正则, 意图, 参数抽取函数)
# PPT / 生图规则必须在 DOCUMENT 之前：复合句优先出 PPT 或生图
_RULES: list[tuple[re.Pattern, IntentType, callable]] = [
    (
        re.compile(
            r"(生成|制作|做成|做个|做一份|帮我做|帮我生成|来一份|要一份|并.{0,8}生成|并.{0,8}做).{0,24}"
            r"(PPT|ppt|幻灯片|演示文稿|课件)"
            r"|根据.{0,20}(文档|文件|附件|材料).{0,16}(PPT|ppt|幻灯片)"
            r"|PPT大纲|做PPT|出一份PPT|走\s*PPT|做成\s*PPT",
            re.I,
        ),
        IntentType.PPT,
        lambda m, text: {"title": text, "pages": _parse_pages(text), "style": "科技蓝"},
    ),
    (
        re.compile(
            r"(文生图|图生图|生成图片|生成一张图|画一张|画个|画一幅|帮我画|出一张图|做一张图|"
            r"改图|AI\s*绘图|image\s*gen|生图)"
            # 「改为/改成」不必再带「风格」；覆盖「把这张图改为孔子」等口语
            r"|(把|将)?.{0,16}(图片|插画|海报|壁纸|照片|这张图|原图|参考图)"
            r".{0,20}(改成|改为|变成|换成|修改为|改成)"
            r"|(生成|制作).{0,8}(图片|插画|海报|壁纸)",
            re.I,
        ),
        IntentType.IMAGE_GEN,
        lambda m, text: {"prompt": text},
    ),
    (
        re.compile(r"(分析|统计|计算|处理|看看|汇总).{0,8}(Excel|表格|xlsx|数据表)|Excel.{0,6}(分析|统计|汇总)", re.I),
        IntentType.EXCEL,
        lambda m, text: {"file_ids": []},
    ),
    (
        re.compile(r"(分析|理解|解读|看看).{0,6}(文档|文件|PDF|Word|Excel|附件)|这个(文档|文件).{0,8}(讲|说|内容)|上传的(文档|文件|附件)", re.I),
        IntentType.DOCUMENT,
        lambda m, text: {"file_ids": []},
    ),
    (
        re.compile(r"(查一下|查询|检索|搜一下).{0,8}(制度|政策|规定|资料|知识|文档)|知识库|公司制度|企业知识|考勤制度", re.I),
        IntentType.RAG,
        lambda m, text: {"question": text},
    ),
    (
        # 放在「考勤制度→RAG」之后；排除制度词，避免误入 OA/审批
        re.compile(
            r"出勤洞察|"
            # 产品词「标准进/晚进/早进」可单独命中；弱同义须贴计数或团队/考勤语境
            r"标准进|晚进|早进|"
            r"(准时|早到|正点|准点).{0,12}(多少|几人|人数|打卡|考勤|出勤)|"
            r"(多少|几人|人数).{0,16}(标准进|晚进|早进|迟到|准时|早到|正点)|"
            r"(团队|部门|全员|下属).{0,24}(标准进|晚进|早进|准时|早到|正点|准点|迟到)|"
            r"(今日|今天|本月|这个月).{0,8}(打卡|考勤|出勤)|"
            r"(查|看|了解|查询).{0,8}(打卡|出勤|迟到|早退|工时)|"
            r"(团队|部门|全员|下属).{0,8}(打卡|考勤|出勤|迟到|准时)|"
            r"考勤(?!制度)|打卡记录|补卡|签到|签退|打卡失败",
            re.I,
        ),
        IntentType.ATTENDANCE,
        lambda m, text: {"question": text},
    ),
    (
        re.compile(
            r"(上网|网上|浏览器|搜索一下|搜一下|查一下网上|公开信息|百度一下|谷歌一下|DuckDuckGo|web\s*search)"
            r"|搜索.{0,12}(新闻|资讯|资料|官网)",
            re.I,
        ),
        IntentType.BROWSER,
        lambda m, text: {"query": text},
    ),
    (
        re.compile(r"(任务拆解|多Agent|多智能体|Agent协同|综合办公任务|自动办公工作流)", re.I),
        IntentType.AGENT_ROUTER,
        lambda m, text: {"task": text},
    ),
    (
        re.compile(r"(总结|回顾|看看).{0,4}(今天的?|本周|这周|刚才的?|最近).{0,4}会议|今天的?会议|今天.{0,4}开会|今日会议", re.I),
        IntentType.SUMMARY,
        lambda m, text: {"text": text, "fetch_calendar": True},
    ),
    (
        re.compile(r"(总结一下|帮我总结|帮忙总结|请总结|总结出|概括|归纳|提炼|整理一下|会议纪要|会议总结|要点提取|内容要点|写个总结)", re.I),
        IntentType.SUMMARY,
        lambda m, text: {"text": text},
    ),
    (
        re.compile(r"(翻译|译成|翻译成|翻一下|翻译一下|英文怎么说|用英语|用英文|润色)", re.I),
        IntentType.TRANSLATE,
        lambda m, text: {"text": text, "target_lang": _infer_target_lang(text)},
    ),
]


class IntentRecognizer:
    """意图识别器：规则快速路径 → LLM 语义识别 → 降级兜底。"""

    def __init__(self, history: list[dict[str, str]] | None = None) -> None:
        self.history = history or []

    # ── 1. 规则快速路径 ──
    def _match_rule(self, message: str) -> IntentResult | None:
        for pattern, intent, extract in _RULES:
            if pattern.search(message):
                return IntentResult(
                    intent=intent, params=extract(pattern, message), source="rule"
                )
        return None

    # ── 2. LLM 语义识别 ──
    async def _recognize_llm(self, message: str) -> IntentResult | None:
        recent = (self.history or [])[-6:]
        prompt = json.dumps(
            [{"role": item["role"], "content": item["content"]} for item in recent],
            ensure_ascii=False,
        )
        if recent and recent[-1].get("content") != message:
            prompt += f"\n最新用户消息：{message}"
        # 流式收集而非非流式 ainvoke：火山方舟等 OpenAI 兼容服务对 stream=true
        # 的首字节明显更快（同一段意图 JSON 实测 1.6s vs 4.5s）。意图输出很短，
        # 整段收集完仍远快于非流式，直接把「首字」前的串行等待压到 2s 内。
        parts: list[str] = []
        async for piece in llm_service.chat_stream(prompt, system=INTENT_SYSTEM):
            parts.append(piece)
        raw = "".join(parts)
        text = raw.strip()
        if text.startswith("```"):
            text = text.strip("`").lstrip("json").strip()
        data = json.loads(text)
        intent = data.get("intent", IntentType.CHAT.value)
        if intent not in TOOL_NAMES:
            intent = IntentType.CHAT.value
        params = data.get("params") or {}
        # 防御 LLM 返回非对象 params（如字符串/数组），回落空参数
        if not isinstance(params, dict):
            params = {}
        return IntentResult(
            intent=IntentType(intent), params=params, source="llm"
        )

    # ── 3. 降级兜底 ──
    @staticmethod
    def _fallback() -> IntentResult:
        return IntentResult(intent=IntentType.CHAT, source="fallback")

    # ── 对外主入口 ──
    async def recognize(self, message: str) -> IntentResult:
        # 1. 规则快速路径
        rule_hit = self._match_rule(message)
        if rule_hit is not None:
            return rule_hit
        # 2. LLM 语义识别：按首字 SLA 设硬超时，超时立即降级 chat_tool，
        #    绝不让用户为「选哪个工具」等待一次完整的模型生成。
        budget = float(settings.assistant_intent_timeout_seconds)
        try:
            llm_hit = await asyncio.wait_for(self._recognize_llm(message), timeout=budget)
            if llm_hit is not None:
                return llm_hit
        except asyncio.TimeoutError:
            logger.info("[intent] LLM 意图识别超过 %.1fs，降级 chat_tool 以保证首字 SLA", budget)
        except Exception as exc:  # noqa: BLE001
            logger.info("[intent] LLM 意图识别失败，降级 chat_tool: %s", type(exc).__name__)
        # 3. 降级
        return self._fallback()


# 开启「上网功能」时仍走意图识别；仅当识别为通用对话/联网检索时才强制 browser_tool
WEB_SEARCH_COMPATIBLE_INTENTS = frozenset({IntentType.CHAT, IntentType.BROWSER})

# 前端工具选择器展示文案
TOOL_UI_META: dict[str, dict[str, str]] = {
    "chat_tool": {"label": "通用对话", "hint": "写周报、问答、写作等"},
    "summary_tool": {"label": "总结纪要", "hint": "提炼要点与待办事项"},
    "translate_tool": {"label": "翻译润色", "hint": "多语种互译（默认译为中文）"},
    "ppt_tool": {"label": "生成 PPT", "hint": "生成大纲并导出幻灯片"},
    "document_tool": {"label": "分析文档", "hint": "理解 PDF / Word 等上传文件"},
    "image_gen_tool": {"label": "生成图片", "hint": "文生图 / 图生图；多张参考图分别出图（单次最多 3 张）"},
    "rag_tool": {"label": "知识库问答", "hint": "检索企业制度与内部资料"},
    "browser_tool": {"label": "联网搜索", "hint": "检索公开新闻与网页资料"},
    "excel_tool": {"label": "Excel 分析", "hint": "解析表格并输出数据洞察"},
    "attendance_tool": {"label": "出勤洞察", "hint": "按权限查本人/团队/全员出勤，引导补卡"},
    "agent_router_tool": {"label": "多 Agent 协同", "hint": "复杂任务拆解与协同执行"},
}


def intent_from_force_tool(tool_name: str, message: str) -> IntentResult | None:
    """用户手动指定工具时构造 IntentResult（跳过 LLM 意图识别）。"""
    name = (tool_name or "").strip()
    if name not in TOOL_NAMES:
        return None
    try:
        intent = IntentType(name)
    except ValueError:
        return None

    params: dict[str, Any] = {}
    if intent == IntentType.SUMMARY:
        params = {"text": message}
    elif intent == IntentType.TRANSLATE:
        params = {"text": message, "target_lang": _infer_target_lang(message)}
    elif intent == IntentType.PPT:
        params = {"title": message, "pages": _parse_pages(message), "style": "科技蓝"}
    elif intent == IntentType.IMAGE_GEN:
        params = {"prompt": message}
    elif intent == IntentType.RAG:
        params = {"question": message}
    elif intent == IntentType.BROWSER:
        params = {"query": message}
    elif intent == IntentType.ATTENDANCE:
        # 只锁定工具；具体查本人/团队由 Facade 按登录角色 + 用户原话路由
        params = {"question": message}
    elif intent == IntentType.AGENT_ROUTER:
        params = {"task": message}
    return IntentResult(intent=intent, params=params, source="force")