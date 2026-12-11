import {
  isPptExampleId,
  PPT_EXAMPLE_ID,
  PPT_EXAMPLES,
  type PptExampleMeta
} from "./pptExample";

const STORAGE_KEY = "ai-agent-ppt-workspace";
const MAX_RECORDS = 30;

/** 旧主题名兼容 */
const PPT_STYLE_ALIASES: Record<string, string> = {
  极简白: "流光深空"
};

export function normalizePptStyle(style: string | undefined): string {
  const raw = (style || "").trim();
  return PPT_STYLE_ALIASES[raw] || raw;
}

export type PptWorkspaceSlide = {
  page?: number;
  title: string;
  content?: string;
  bullets?: string[];
  notes?: string;
  layout?: string;
  image?: {
    url?: string;
    filename?: string;
    keyword?: string;
    source?: string;
    provider?: string;
  };
  chart?: {
    kind?: "bar" | "line" | "pie" | "radar";
    title?: string;
    categories: string[];
    series: { name: string; values: number[]; color?: string }[];
  };
};

export type PptWorkspaceRecord = {
  id: string;
  title: string;
  subtitle: string;
  pages: number;
  style: string;
  slides: PptWorkspaceSlide[];
  detailedContent: boolean;
  withImages: boolean;
  updatedAt: number;
  isExample?: boolean;
  /** 生成记录列表展示名（示例用） */
  exampleLabel?: string;
};

export type PptWorkspaceState = {
  activeId: string | null;
  records: PptWorkspaceRecord[];
};

function newId() {
  return `ppt_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 8)}`;
}

function recordFromExample(meta: PptExampleMeta): PptWorkspaceRecord {
  return {
    id: meta.id,
    title: meta.title,
    subtitle: meta.subtitle,
    pages: meta.slides.length,
    style: meta.style,
    slides: JSON.parse(JSON.stringify(meta.slides)) as PptWorkspaceSlide[],
    detailedContent: true,
    withImages: true,
    updatedAt: 0,
    isExample: true,
    exampleLabel: meta.label
  };
}

export function createExampleRecord(): PptWorkspaceRecord {
  return recordFromExample(PPT_EXAMPLES[0]);
}

export function createAllExampleRecords(): PptWorkspaceRecord[] {
  return PPT_EXAMPLES.map(recordFromExample);
}

export function createEmptyRecord(): PptWorkspaceRecord {
  const title = "未命名演示文稿";
  return {
    id: newId(),
    title,
    subtitle: "",
    pages: 3,
    style: "科技蓝",
    slides: [
      { page: 1, layout: "cover", title, bullets: ["汇报人 · 日期"] },
      { page: 2, layout: "toc", title: "目录", bullets: ["章节一", "章节二", "章节三"] },
      { page: 3, layout: "content", title: "内容页", bullets: ["要点一", "要点二", "要点三"] }
    ],
    detailedContent: true,
    withImages: true,
    updatedAt: Date.now()
  };
}

function ensureExamples(records: PptWorkspaceRecord[]): PptWorkspaceRecord[] {
  const userRecords = records.filter((r) => !r.isExample && !isPptExampleId(r.id));
  const examples = createAllExampleRecords();
  // 用内置最新内容覆盖旧示例（用户不可编辑示例）
  return [...examples, ...userRecords];
}

export function loadWorkspaceState(): PptWorkspaceState {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) {
      return { activeId: null, records: createAllExampleRecords() };
    }
    const parsed = JSON.parse(raw) as PptWorkspaceState;
    const records = Array.isArray(parsed.records) ? parsed.records : [];
    return {
      activeId: parsed.activeId ?? null,
      records: ensureExamples(records)
    };
  } catch {
    return { activeId: null, records: createAllExampleRecords() };
  }
}

export function saveWorkspaceState(state: PptWorkspaceState) {
  try {
    const userRecords = state.records.filter((r) => !r.isExample && !isPptExampleId(r.id));
    const examples = createAllExampleRecords();
    const trimmed = [...userRecords]
      .sort((a, b) => b.updatedAt - a.updatedAt)
      .slice(0, MAX_RECORDS);
    const next: PptWorkspaceState = {
      activeId: state.activeId,
      records: [...examples, ...trimmed]
    };
    localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    return next;
  } catch {
    return state;
  }
}

export function upsertWorkspaceRecord(
  state: PptWorkspaceState,
  record: PptWorkspaceRecord
): PptWorkspaceState {
  if (isPptExampleId(record.id) || record.isExample) {
    return saveWorkspaceState(state);
  }
  const records = state.records.filter((r) => r.id !== record.id);
  records.push({ ...record, updatedAt: Date.now(), isExample: false });
  return saveWorkspaceState({ activeId: record.id, records });
}

export function removeWorkspaceRecord(state: PptWorkspaceState, id: string): PptWorkspaceState {
  if (isPptExampleId(id)) return state;
  const records = state.records.filter((r) => r.id !== id);
  const activeId = state.activeId === id ? null : state.activeId;
  return saveWorkspaceState({ activeId, records });
}

export function pickInitialRecord(state: PptWorkspaceState): PptWorkspaceRecord {
  const userRecords = state.records.filter((r) => !r.isExample && !isPptExampleId(r.id));
  const byActive = userRecords.find((r) => r.id === state.activeId);
  if (byActive) return byActive;
  if (userRecords.length) {
    return [...userRecords].sort((a, b) => b.updatedAt - a.updatedAt)[0];
  }
  return createEmptyRecord();
}

export function formatRecordTime(ts: number) {
  if (!ts) return "参考模板";
  const d = new Date(ts);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getMonth() + 1}/${d.getDate()} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export function cloneRecordAsNew(source: PptWorkspaceRecord): PptWorkspaceRecord {
  return {
    ...(JSON.parse(JSON.stringify(source)) as PptWorkspaceRecord),
    id: newId(),
    isExample: false,
    exampleLabel: undefined,
    updatedAt: Date.now()
  };
}

export { isPptExampleId, PPT_EXAMPLE_ID };
