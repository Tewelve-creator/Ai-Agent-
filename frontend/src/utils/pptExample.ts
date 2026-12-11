/** 内置参考示例：供「生成记录」只读查看，不作为默认编辑内容 */
import type { PptWorkspaceSlide } from "./pptWorkspace";

/** 示例一：AI 大模型（科技蓝） */
export const PPT_EXAMPLE_ID = "ppt-ref-example";
export const PPT_EXAMPLE_TITLE = "AI 大模型在企业数字化转型中的应用与实践";
export const PPT_EXAMPLE_SUBTITLE = "驱动智能创新，加速业务增长";

export const PPT_EXAMPLE_SLIDES: PptWorkspaceSlide[] = [
  {
    page: 1,
    layout: "cover",
    title: PPT_EXAMPLE_TITLE,
    bullets: ["汇报人：Admin", "2026 / 08 / 21", "企业数字化专题"],
    notes:
      "开场 30 秒：欢迎 + 点题。本 PPT 围绕 AI 大模型在企业数字化转型中的趋势、场景、架构、落地方法、价值与风险展开，最后给出行动建议。"
  },
  {
    page: 2,
    layout: "toc",
    title: "目录 CONTENTS",
    bullets: [
      "背景与趋势：大模型能力跃升与转型深水区",
      "核心应用场景：知识、流程、决策与协同",
      "技术架构路径：数据 · 模型 · 应用三层落地",
      "落地实施方法：试点到规模化的四步法",
      "价值与评估：效率、成本与质量指标",
      "风险与治理：安全合规与可控生成",
      "总结与展望：从工具到生产力系统",
      "Q & A：讨论与下一步行动"
    ]
  },
  {
    page: 3,
    layout: "kpi-trend",
    title: "背景与趋势",
    content: "大模型正在从「可用」走向「可规模化生产」",
    bullets: [
      "3×｜知识检索效率提升｜问答 / 文档理解",
      "40%｜流程处理成本下降｜审批 / 工单 / 报告",
      "24/7｜智能服务在线覆盖｜客服与内部助手",
      "90%+｜试点满意度目标｜业务侧可感知",
      "1｜能力持续跃升｜多模态、长上下文、工具调用使 Agent 可执行复杂任务",
      "2｜转型进入深水区｜企业需要的不只是 Demo，而是可审计、可治理的生产系统",
      "3｜办公自动化爆发｜文档、会议、分析、协作正被大模型重新定义"
    ],
    notes:
      "先讲趋势：大模型从 Demo 进入生产。再用 4 个 KPI 建立可信度，下方 3 条洞察展开论述。"
  },
  {
    page: 4,
    layout: "card-grid",
    title: "核心应用场景",
    bullets: [
      "知识问答与文档理解：制度、合同、研报秒级检索；多文档对比与要点抽取，减少「找资料」成本。",
      "数据分析与报告生成：自然语言问数、自动制表制图、周报/经营分析草稿一键生成。",
      "流程编排与 Agent 协同：多 Agent 分工：解析 → 决策建议 → 起草 → 审核，嵌入现有审批流。",
      "员工助手与客户服务：统一入口完成咨询、工单初判、话术建议，7×24 稳定响应。"
    ],
    notes:
      "四个场景对应企业四大痛点：找知识慢、做分析累、跑流程长、服务响应差。每点讲 30 秒，用一句话价值主张收尾。"
  },
  {
    page: 5,
    layout: "layers",
    title: "技术架构路径",
    content: "数据层 → 模型层 → 应用层，层层可观测、可替换",
    bullets: [
      "数据层｜企业知识库 / RAG｜权限与脱敏｜向量检索与缓存",
      "模型层｜通用大模型接入｜领域微调 / Prompt｜Tool Calling / Agent",
      "应用层｜办公助手 / PPT / 文档｜流程嵌入与审批｜监控、审计、回放"
    ],
    notes:
      "三层架构层层可观测、可替换。数据层重治理，模型层重能力，应用层重体验。强调数据与治理必须同步建设。"
  },
  {
    page: 6,
    layout: "timeline",
    title: "落地实施方法",
    content: "试点到规模化：投入产出节奏示意",
    bullets: [
      "01｜选型试点｜选 1–2 个高频场景，定义成功指标",
      "02｜数据就绪｜清洗权限、构建知识库与评测集",
      "03｜流程嵌入｜接入现有系统，人工在环审核",
      "04｜规模推广｜模板化复制，建立运营与治理"
    ],
    notes:
      "四步法按时间线讲解。强调不要一开始做平台，而是从一个高频痛点跑通闭环，再规模化复制。"
  },
  {
    page: 7,
    layout: "comparison",
    title: "价值评估与风险治理",
    bullets: [
      "价值｜效率｜文档处理与报告撰写人时显著下降",
      "价值｜质量｜统一话术与模板，减少信息遗漏",
      "价值｜体验｜员工/客户自助解决率提升",
      "价值｜创新｜业务人员可快速试错新流程",
      "风险｜幻觉与事实性｜关键输出强制引用源 + 人工复核",
      "风险｜数据安全｜脱敏、租户隔离、操作审计",
      "风险｜合规与版权｜提示词与输出策略分级管控",
      "风险｜成本失控｜缓存、路由小模型、配额与监控"
    ],
    notes:
      "左右对比结构：左侧价值建立投入信心，右侧风险与治理展示成熟度。强调 AI 落地不是只追效率，更要可控。"
  },
  {
    page: 8,
    layout: "closing",
    title: "总结与展望",
    content: "从「会用大模型」到「建成可运营的智能生产力系统」",
    bullets: [
      "场景驱动：先高频痛点，再谈平台",
      "架构先行：数据与治理同步建设",
      "人机协同：Agent + 人工在环闭环"
    ],
    notes:
      "30 秒收束：重复 3 个核心结论，给出下一步行动建议，如「建议从客服知识库场景启动试点」。"
  }
];

/** 示例二：地球命运共同体（流光深空）——对齐用户满意的生成稿结构 */
export const PPT_EXAMPLE_EARTH_ID = "ppt-ref-earth";
export const PPT_EXAMPLE_EARTH_TITLE = "地球命运共同体";
export const PPT_EXAMPLE_EARTH_SUBTITLE = "全球治理与人类可持续发展新愿景";

export const PPT_EXAMPLE_EARTH_SLIDES: PptWorkspaceSlide[] = [
  {
    page: 1,
    layout: "cover",
    title: "构建地球命运共同体：共迎挑战，共创未来",
    bullets: ["汇报人：Admin", "2026 / 08 / 24", "全球治理专题"],
    notes: "开场点题：人类面临共同挑战，需以命运共同体理念推进全球协同。"
  },
  {
    page: 2,
    layout: "toc",
    title: "目录 CONTENTS",
    bullets: [
      "时代背景：全球挑战与命运共同体",
      "核心理念：开放包容 · 共商共建",
      "政治维度：相互尊重的国际关系",
      "经济维度：绿色低碳可持续发展",
      "生态维度：共建清洁美丽的世界",
      "中国担当：从理念倡导到务实行动",
      "实践路径：绿色转型与科技向善",
      "结语：同舟共济，共创未来"
    ]
  },
  {
    page: 3,
    layout: "kpi-trend",
    title: "时代背景：全球挑战与命运共同体",
    content: "气候变化、公共卫生、发展失衡等跨国挑战，要求各国从「各自为政」转向「协同治理」。",
    bullets: [
      "1.5℃｜气候温升警戒线｜《巴黎协定》核心目标",
      "80亿｜全球人口规模｜发展与资源压力并存",
      "30+｜跨国议题领域｜气候、卫生、安全、数字",
      "UN｜多边治理框架｜需更具行动力的合作机制",
      "1｜挑战高度互联｜一国危机易演变为全球冲击",
      "2｜治理赤字显现｜规则供给跟不上风险扩散",
      "3｜共同体应运而生｜以共商共建共享凝聚行动"
    ]
  },
  {
    page: 4,
    layout: "card-grid",
    title: "核心理念：开放包容 · 共商共建",
    bullets: [
      "开放包容：尊重文明多样性，反对零和博弈与封闭对抗。",
      "共商共建：大小国家平等参与规则制定与公共产品供给。",
      "合作共赢：以共同利益为导向，扩大发展机遇的蛋糕。",
      "公平正义：照顾发展中国家诉求，缩小南北发展鸿沟。"
    ]
  },
  {
    page: 5,
    layout: "content",
    title: "政治维度：构建相互尊重的国际关系",
    bullets: [
      "坚持主权平等，反对霸权与干涉",
      "通过对话协商化解分歧与冲突",
      "完善多边机制，提升全球治理效能",
      "推动国际关系民主化与法治化"
    ],
    content:
      "政治互信是命运共同体的基石。应以联合国宪章宗旨为遵循，坚持真正的多边主义，让各国在相互尊重中形成稳定、可预期的国际秩序。"
  },
  {
    page: 6,
    layout: "content",
    title: "经济维度：推动绿色低碳的可持续发展",
    bullets: [
      "加速可再生能源替代，构建清洁能源体系",
      "推进产业转型升级，发展循环经济模式",
      "完善碳定价机制，引导资本流向绿色产业",
      "倡导绿色消费，形成全社会低碳生活方式"
    ],
    content:
      "绿色低碳是高质量发展的必由之路。需在供给端加快能源结构转型，在产业端培育循环经济，在金融端引导资本向绿色领域聚集，在消费端形成低碳生活方式。"
  },
  {
    page: 7,
    layout: "content",
    title: "生态维度：共建清洁美丽的世界",
    bullets: [
      "加强生物多样性保护与栖息地修复",
      "推进污染防治与跨境环境协同治理",
      "提升灾害预警与气候适应能力建设",
      "分享绿色技术，支持脆弱地区转型"
    ],
    content:
      "地球是人类唯一家园。应把生态保护置于全球议程优先位置，以科技赋能监测与修复，以合作为发展中国家提供资金与技术支持。"
  },
  {
    page: 8,
    layout: "content",
    title: "中国担当：从理念倡导到务实行动",
    bullets: [
      "提出双碳目标，制定详尽的减排时间表",
      "大规模植树造林，成为全球绿化增长主力",
      "深度参与国际环境公约谈判与履约",
      "设立气候变化南南合作基金，援助发展中国家"
    ],
    content:
      "中国不仅是地球命运共同体理念的倡导者，更是积极的实践者。通过明确双碳路径、扩大绿色投资、深化南南合作，为全球可持续发展贡献中国方案与中国力量。"
  },
  {
    page: 9,
    layout: "timeline",
    title: "实践路径：绿色转型与科技向善的双轮驱动",
    content:
      "面对生态危机与技术变革的双重挑战，需以绿色转型与科技向善为双轮，在《巴黎协定》框架下推动全球协同行动。",
    bullets: [
      "01｜绿色转型｜加速能源清洁化与碳中和路径落地",
      "02｜科技向善｜数字智能赋能生态保护与灾害预警",
      "03｜规则协同｜对接巴黎协定与多边气候治理框架",
      "04｜共商共建｜推动南北合作与绿色金融机制创新"
    ]
  },
  {
    page: 10,
    layout: "closing",
    title: "结语：同舟共济，共创未来",
    content: "人类是休戚与共的命运共同体，唯有携手才能开创可持续发展的明天。",
    bullets: [
      "共商：凝聚共识｜完善全球治理规则",
      "共建：务实行动｜推进绿色与数字合作",
      "共享：成果惠及｜让发展红利更多更公平"
    ]
  }
];

export type PptExampleMeta = {
  id: string;
  title: string;
  subtitle: string;
  style: string;
  slides: PptWorkspaceSlide[];
  label: string;
};

export const PPT_EXAMPLES: PptExampleMeta[] = [
  {
    id: PPT_EXAMPLE_ID,
    title: PPT_EXAMPLE_TITLE,
    subtitle: PPT_EXAMPLE_SUBTITLE,
    style: "科技蓝",
    slides: PPT_EXAMPLE_SLIDES,
    label: "📘 示例·AI大模型"
  },
  {
    id: PPT_EXAMPLE_EARTH_ID,
    title: PPT_EXAMPLE_EARTH_TITLE,
    subtitle: PPT_EXAMPLE_EARTH_SUBTITLE,
    style: "流光深空",
    slides: PPT_EXAMPLE_EARTH_SLIDES,
    label: "🌏 示例·命运共同体"
  }
];

export const PPT_EXAMPLE_IDS = PPT_EXAMPLES.map((e) => e.id);

export function isPptExampleId(id: string | null | undefined): boolean {
  return Boolean(id && PPT_EXAMPLE_IDS.includes(id));
}
