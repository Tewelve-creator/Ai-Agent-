/** 助手页 → PPT Agent 跳转时携带的草稿上下文 */
export const PPT_DRAFT_KEY = "ai-agent-ppt-draft";

export type PptDraftSlide = {
  title: string;
  bullets?: string[];
  content?: string;
  notes?: string;
  page?: number;
  layout?:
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
  chart?: {
    title?: string;
    categories: string[];
    series: { name: string; values: number[]; color?: string }[];
  };
};

export type PptAgentDraft = {
  title: string;
  subtitle?: string;
  reference_text?: string;
  pages?: number;
  style?: string;
  /** 已从助手回复解析出的大纲，优先用于预览，避免仍显示默认 mock */
  slides?: PptDraftSlide[];
  /** 助手侧已生成的 ppt 文件名，可直接下载 */
  filename?: string;
  conversation_id?: string;
};

/** 解析助手 PPT 流式回复中的大纲（主题/副标题/风格/分页要点） */
export function parseAssistantPptOutline(text: string): {
  title?: string;
  subtitle?: string;
  style?: string;
  pages?: number;
  slides: PptDraftSlide[];
} {
  const title = text.match(/PPT\s*主题[：:]\s*(.+)/)?.[1]?.trim();
  const subtitle = text.match(/副标题[：:]\s*(.+)/)?.[1]?.trim();
  const style = text.match(/风格[：:]\s*([^\s·•]+)/)?.[1]?.trim();
  const pagesMatch = text.match(/共\s*(\d+)\s*页/);
  const pages = pagesMatch ? Number(pagesMatch[1]) : undefined;

  const slides: PptDraftSlide[] = [];
  const lines = text.split(/\r?\n/);
  let current: PptDraftSlide | null = null;
  for (const line of lines) {
    const m = line.match(/第\s*(\d+)\s*页[：:]\s*(.+)/);
    if (m) {
      if (current) slides.push(current);
      current = { page: Number(m[1]), title: m[2].trim(), bullets: [] };
      continue;
    }
    if (!current) continue;
    const bullet = line.match(/^\s*[·•\-]\s*(.+)/)?.[1]?.trim();
    if (bullet) {
      current.bullets = [...(current.bullets || []), bullet];
      continue;
    }
    const indented = line.match(/^\s{2,}(.+)/)?.[1]?.trim();
    if (indented && !/^(PPT|副标题|风格)/.test(indented)) {
      current.bullets = [...(current.bullets || []), indented];
    }
  }
  if (current) slides.push(current);

  return { title, subtitle, style, pages, slides: slides.length ? normalizeSlideLayouts(slides) : slides };
}

/** 与 backend ppt_service._layout_for_slide 对齐，保证预览与导出版式一致 */
export function inferSlideLayout(
  slide: PptDraftSlide,
  index: number,
  total: number
): NonNullable<PptDraftSlide["layout"]> {
  if (index === 0) return "cover";
  const title = slide.title || "";
  const body = slide.content || "";
  if (/目录|议程|大纲|CONTENTS|TABLE OF/i.test(title)) return "toc";
  if (/对比|比较|优劣|差异|方案对比|竞品/i.test(title)) return "comparison";
  if (/数据|统计|趋势|增长|图表|占比|销量|营收|用户量|渗透率/i.test(`${title} ${body}`)) return "chart";
  if (/总结|展望|谢谢|Q&A|致谢|结语|CONCLUSION/i.test(title)) return "closing";
  return slide.layout || "content";
}

export function normalizeSlideLayouts(slides: PptDraftSlide[]): PptDraftSlide[] {
  const total = slides.length;
  return slides.map((s, i) => {
    const bullets = (s.bullets || [])
      .map((b) => softClampText(String(b || ""), 28))
      .filter(Boolean)
      .slice(0, 5);
    const content = softClampText(String(s.content || ""), 180);
    return {
      ...s,
      bullets,
      content: content || undefined,
      layout: s.layout || inferSlideLayout({ ...s, bullets, content }, i, total)
    };
  });
}

/** 按标点优先截断，保证预览/放映文字完整可读 */
export function softClampText(text: string, limit: number): string {
  const t = text.trim();
  if (!t || t.length <= limit) return t;
  let cut = limit;
  for (const sep of ["。", "；", "，", "、", "：", ".", ";", ",", " "]) {
    const idx = t.lastIndexOf(sep, limit);
    if (idx >= Math.floor(limit * 0.45)) {
      cut = idx + (sep === "。" || sep === "." ? 1 : 0);
      break;
    }
  }
  return t.slice(0, cut).replace(/[，、；：,\s]+$/u, "") + "…";
}

/** 封面元信息：汇报人/日期等合并为一行，对齐 generate_template.pptx */
export function formatCoverMeta(bullets: string[] | undefined): string {
  return (bullets || []).filter(Boolean).slice(0, 3).join("  ·  ");
}

export function parseCoverMetaLine(line: string): string[] {
  const trimmed = line.trim();
  if (!trimmed) return [];
  return trimmed
    .split(/\s*[·•|]\s*|\s{2,}/)
    .map((s) => s.trim())
    .filter(Boolean)
    .slice(0, 3);
}

export function savePptDraft(draft: PptAgentDraft) {
  try {
    sessionStorage.setItem(PPT_DRAFT_KEY, JSON.stringify(draft));
  } catch {
    // ignore quota
  }
}

export function consumePptDraft(): PptAgentDraft | null {
  try {
    const raw = sessionStorage.getItem(PPT_DRAFT_KEY);
    if (!raw) return null;
    sessionStorage.removeItem(PPT_DRAFT_KEY);
    const parsed = JSON.parse(raw) as PptAgentDraft;
    if (!parsed || typeof parsed.title !== "string") return null;
    return parsed;
  } catch {
    return null;
  }
}
