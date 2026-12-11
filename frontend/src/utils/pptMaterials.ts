/** PPT Agent：本页素材推荐（版式 / 图表 / 配图关键词） */

export type SlideLayoutKind =
  | "cover"
  | "toc"
  | "content"
  | "comparison"
  | "chart"
  | "summary"
  | "closing"
  | "card-grid"
  | "layers"
  | "timeline"
  | "kpi-trend";

export type LayoutRecommendation = {
  layout: SlideLayoutKind;
  label: string;
  reason: string;
  score: number;
};

export type ChartKind = "bar" | "line" | "pie" | "radar";

export type ChartRecommendation = {
  kind: ChartKind;
  label: string;
  reason: string;
  score: number;
};

export type ImageMaterialRecommendation = {
  category: string;
  keyword: string;
  searchHint: string;
  icon: string;
};

export type IconAccentRecommendation = {
  icon: string;
  label: string;
};

type SlideLike = {
  title?: string;
  bullets?: string[];
  content?: string;
  layout?: string;
};

const LAYOUT_RULES: { layout: SlideLayoutKind; label: string; keys: string[]; indexHint?: "first" | "last" }[] = [
  { layout: "cover", label: "标题页", keys: ["封面", "主题", "汇报"], indexHint: "first" },
  { layout: "toc", label: "目录页", keys: ["目录", "议程", "大纲", "contents"] },
  { layout: "kpi-trend", label: "指标卡", keys: ["指标", "kpi", "数据", "增长", "效率", "提升", "下降", "%"] },
  { layout: "timeline", label: "步骤时间线", keys: ["路径", "步骤", "阶段", "落地", "实施", "规划", "路线"] },
  { layout: "layers", label: "架构分层", keys: ["架构", "体系", "平台", "分层", "技术栈", "系统"] },
  { layout: "comparison", label: "左右对比", keys: ["对比", "比较", "优劣", "价值", "风险", "差异", "方案"] },
  { layout: "chart", label: "数据图表", keys: ["数据", "统计", "趋势", "图表", "占比", "分析", "看板"] },
  { layout: "card-grid", label: "卡片网格", keys: ["场景", "能力", "模块", "维度", "要点", "实践", "应用"] },
  { layout: "summary", label: "总结页", keys: ["总结", "回顾", "要点回顾"] },
  { layout: "closing", label: "结尾页", keys: ["谢谢", "致谢", "q&a", "结语", "展望"], indexHint: "last" },
  { layout: "content", label: "要点列表", keys: ["内容", "说明", "介绍", "背景"] }
];

const CHART_RULES: { kind: ChartKind; label: string; keys: string[] }[] = [
  { kind: "bar", label: "柱状图", keys: ["对比", "排名", "规模", "数量", "销量", "营收", "指标"] },
  { kind: "line", label: "折线图", keys: ["趋势", "增长", "变化", "走势", "演进", "时间", "年度"] },
  { kind: "pie", label: "饼图", keys: ["占比", "构成", "分布", "结构", "份额", "比例"] },
  { kind: "radar", label: "雷达图", keys: ["能力", "维度", "评估", "综合", "画像", "协同"] }
];

const IMAGE_CATEGORIES: { keys: string[]; category: string; keyword: string; icon: string }[] = [
  { keys: ["工地", "施工", "建筑", "基建", "工程", "塔吊"], category: "工程建设", keyword: "construction site building", icon: "🏗" },
  { keys: ["监控", "摄像", "传感", "巡检"], category: "监控传感", keyword: "surveillance monitoring sensors", icon: "📹" },
  { keys: ["生态", "环境", "绿色", "气候", "能源", "地球"], category: "生态环保", keyword: "ecology sustainability earth", icon: "🌍" },
  { keys: ["全球", "国际", "命运", "共同体", "合作", "多边"], category: "全球协同", keyword: "global cooperation unity", icon: "🤝" },
  { keys: ["架构", "技术", "系统", "平台", "云", "智能"], category: "技术架构", keyword: "technology architecture cloud", icon: "🏗" },
  { keys: ["数据", "分析", "统计", "图表", "指标", "看板"], category: "数据分析", keyword: "analytics dashboard data", icon: "📊" },
  { keys: ["安全", "风险", "合规", "治理"], category: "安全治理", keyword: "cybersecurity governance", icon: "🛡" },
  { keys: ["团队", "协同", "组织", "人才"], category: "团队协作", keyword: "team collaboration", icon: "👥" },
  { keys: ["流程", "办公", "自动化", "落地", "实施"], category: "流程落地", keyword: "workflow automation office", icon: "⚙" },
  { keys: ["价值", "效益", "roi", "增长", "创新"], category: "业务价值", keyword: "business growth innovation", icon: "📈" },
  { keys: ["ai", "智能", "模型", "大模型", "agent"], category: "智能能力", keyword: "artificial intelligence neural", icon: "🤖" }
];

const ICON_ACCENTS = ["💡", "🌱", "🔗", "🎯", "✨", "🚀", "📌", "🧭", "🌐", "⚡"];

function slideText(slide: SlideLike | undefined): string {
  if (!slide) return "";
  return [slide.title, slide.content, ...(slide.bullets || [])].filter(Boolean).join(" ").toLowerCase();
}

function scoreKeys(text: string, keys: string[]): number {
  let score = 0;
  for (const k of keys) {
    const kl = k.toLowerCase();
    if (text.includes(kl)) score += kl.length >= 4 ? 3 : 2;
  }
  return score;
}

export function recommendLayouts(
  slide: SlideLike | undefined,
  index: number,
  total: number
): LayoutRecommendation[] {
  const text = slideText(slide);
  const current = (slide?.layout || "") as SlideLayoutKind;
  const scored = LAYOUT_RULES.map((rule) => {
    let score = scoreKeys(text, rule.keys);
    if (rule.indexHint === "first" && index === 0) score += 8;
    if (rule.indexHint === "last" && index === total - 1 && total > 1) score += 8;
    if (index === 0 && rule.layout === "cover") score += 6;
    if (index === 1 && rule.layout === "toc") score += 4;
    if (current === rule.layout) score += 1;
    return { layout: rule.layout, label: rule.label, reason: `匹配「${rule.label}」场景`, score };
  })
    .filter((r) => r.score > 0)
    .sort((a, b) => b.score - a.score);

  const top = scored.slice(0, 4);
  if (!top.length) {
    return [
      { layout: "content", label: "要点列表", reason: "通用内容页，适合条目化表达", score: 1 },
      { layout: "card-grid", label: "卡片网格", reason: "要点较少时可卡片化展示", score: 0.9 }
    ];
  }
  return top;
}

export function recommendCharts(slide: SlideLike | undefined): ChartRecommendation[] {
  const text = slideText(slide);
  const scored = CHART_RULES.map((rule) => ({
    kind: rule.kind,
    label: rule.label,
    reason: `适合展示${rule.label.replace("图", "")}类数据关系`,
    score: scoreKeys(text, rule.keys)
  }))
    .filter((r) => r.score > 0)
    .sort((a, b) => b.score - a.score);

  if (!scored.length) {
    return [
      { kind: "bar", label: "柱状图", reason: "默认推荐：适合对比多项指标", score: 1 },
      { kind: "line", label: "折线图", reason: "适合展示趋势变化", score: 0.8 }
    ];
  }
  return scored.slice(0, 4);
}

export function recommendImageMaterial(
  slide: SlideLike | undefined,
  deckTitle?: string
): ImageMaterialRecommendation {
  const text = [deckTitle, slideText(slide)].filter(Boolean).join(" ");
  let best = { category: "商务科技", keyword: "modern business technology presentation", icon: "🖼", score: 0 };
  for (const row of IMAGE_CATEGORIES) {
    const score = scoreKeys(text, row.keys);
    if (score > best.score) {
      best = { category: row.category, keyword: row.keyword, icon: row.icon, score };
    }
  }
  const title = (slide?.title || deckTitle || "本页").slice(0, 24);
  const deckHint = deckTitle ? `${deckTitle.slice(0, 16)} · ` : "";
  return {
    category: best.category,
    keyword: `${best.keyword} ${title}`.trim(),
    searchHint: `${deckHint}${best.category} · ${title}`,
    icon: best.icon
  };
}

export function recommendIconAccents(slide: SlideLike | undefined): IconAccentRecommendation[] {
  const bullets = (slide?.bullets || []).slice(0, 4);
  if (!bullets.length) {
    return ICON_ACCENTS.slice(0, 4).map((icon) => ({ icon, label: "点缀图标" }));
  }
  return bullets.map((b, i) => ({
    icon: ICON_ACCENTS[i % ICON_ACCENTS.length],
    label: b.slice(0, 12) || `要点 ${i + 1}`
  }));
}

export type SampleChartData = {
  kind: ChartKind;
  title: string;
  categories: string[];
  series: { name: string; values: number[]; color?: string }[];
};

/** 从要点中抽取数字生成示例图表数据 */
export function buildSampleChart(kind: ChartKind, slide: SlideLike | undefined): SampleChartData {
  const bullets = slide?.bullets || [];
  const categories: string[] = [];
  const values: number[] = [];
  for (const b of bullets.slice(0, 5)) {
    const num = b.match(/(\d+(?:\.\d+)?)\s*%?/)?.[1];
    const label = b.replace(/\d+(?:\.\d+)?%?/g, "").replace(/[｜|：:]/g, " ").trim().slice(0, 8) || `项${categories.length + 1}`;
    categories.push(label || `项${categories.length + 1}`);
    values.push(num ? Number(num) : 40 + categories.length * 12);
  }
  while (categories.length < 3) {
    categories.push(`Q${categories.length + 1}`);
    values.push(30 + categories.length * 15);
  }
  const palette = ["#246BFE", "#00E5CC", "#34D399", "#FB923C", "#A78BFA"];
  const cats = categories.slice(0, 5);
  const vals = values.slice(0, 5);
  const kindLabel =
    kind === "pie" ? "饼图" : kind === "radar" ? "雷达图" : kind === "line" ? "折线图" : "柱状图";
  const baseTitle = slide?.title ? `${slide.title} · ${kindLabel}` : kindLabel;

  if (kind === "pie") {
    return {
      kind,
      title: baseTitle,
      categories: cats,
      series: [{ name: "占比", values: vals, color: palette[0] }]
    };
  }
  if (kind === "radar") {
    return {
      kind,
      title: baseTitle,
      categories: cats,
      series: [
        { name: "当前", values: vals, color: palette[0] },
        {
          name: "目标",
          values: vals.map((v) => Math.min(100, Math.round(v * 1.15 + 8))),
          color: palette[1]
        }
      ]
    };
  }
  return {
    kind,
    title: baseTitle,
    categories: cats,
    series: [
      {
        name: kind === "line" ? "趋势" : "指标",
        values: vals,
        color: palette[0]
      }
    ]
  };
}

export function canIllustrateSlide(index: number, slide: SlideLike | undefined, total: number): boolean {
  if (index === 0 || index === total - 1) return false;
  const title = slide?.title || "";
  if (/目录|议程|大纲|contents/i.test(title)) return false;
  return true;
}
